"""Local MCP server for Google and Microsoft accounts. Credentials stay in the OS keyring."""
import argparse
import base64
from datetime import datetime, timezone
from email import policy
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

HOME = Path.home()/'.jarvis-local'
SERVICE = 'jarvis-local-connections'
PROVIDERS = ('gmail','outlook','google','youtube')
SCOPES = {
    'gmail':['https://www.googleapis.com/auth/gmail.readonly'],
    'google':['https://www.googleapis.com/auth/drive.readonly',
              'https://www.googleapis.com/auth/calendar.readonly'],
    'youtube':['https://www.googleapis.com/auth/youtube.readonly'],
    'outlook':['https://graph.microsoft.com/Mail.Read'],
}
SEND_SCOPES = {'gmail':'https://www.googleapis.com/auth/gmail.send',
               'outlook':'https://graph.microsoft.com/Mail.Send'}


def settings():
    try:
        data=json.loads((HOME/'connections.json').read_text(encoding='utf8'))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}


def save_settings(data):
    HOME.mkdir(parents=True,exist_ok=True)
    from agent import atomic
    atomic(HOME/'connections.json',json.dumps(data,indent=2).encode('utf8'))


def keyring_module():
    try:import keyring
    except ImportError:raise RuntimeError('Install account support with install_jarvis_connections.py') from None
    return keyring


def connection_config():
    config=settings()
    names=set(p for p in PROVIDERS if p in config or os.environ.get('JARVIS_'+p.upper()+'_TOKEN'))
    if os.environ.get('JARVIS_YOUTUBE_API_KEY'):names.add('youtube')
    from jarvis_tool_runtime import tool_python
    python=tool_python()
    executable=str(python) if python.is_file() else sys.executable
    return {p:{'command':executable,'args':[str(Path(__file__).resolve()),'serve',p],
               'jarvis_builtin':True,'jarvis_send':p in SEND_SCOPES and bool(
                   config.get(p,{}).get('send',False) or os.environ.get('JARVIS_'+p.upper()+'_ALLOW_SEND')=='1')}
            for p in sorted(names)}


def email_availability(servers):
    return {p:{'configured':True,'send_enabled':bool(cfg.get('jarvis_send'))}
            for p,cfg in servers.items() if p in SEND_SCOPES and cfg.get('jarvis_builtin')}


def builtin_readonly(config,tool):
    return bool(config.get('jarvis_builtin') and tool in {
        'gmail_search','gmail_get','gmail_reply_context','outlook_search','outlook_get','outlook_reply_context','drive_search',
        'calendar_events','drive_read','youtube_search'})


def token(provider):
    value=os.environ.get('JARVIS_'+provider.upper()+'_TOKEN')
    if value:return value
    keyring=keyring_module()
    saved=keyring.get_password(SERVICE,provider)
    if not saved:raise RuntimeError('Account is not connected. Run the login command.')
    config=settings().get(provider,{})
    if provider=='outlook':
        import msal
        cache=msal.SerializableTokenCache();cache.deserialize(saved)
        app=msal.PublicClientApplication(config['client_id'],
            authority='https://login.microsoftonline.com/'+config.get('tenant','common'),token_cache=cache)
        accounts=app.get_accounts()
        result=app.acquire_token_silent(scopes_for(provider,config.get('send',False)),account=accounts[0]) if accounts else None
        if cache.has_state_changed:keyring.set_password(SERVICE,provider,cache.serialize())
        if not result or 'access_token' not in result:raise RuntimeError('Outlook login expired. Run login again.')
        return result['access_token']
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    creds=Credentials.from_authorized_user_info(json.loads(saved),scopes_for(provider,config.get('send',False)))
    if not creds.valid:
        if not creds.refresh_token:raise RuntimeError('Google login expired. Run login again.')
        creds.refresh(Request())
        keyring.set_password(SERVICE,provider,creds.to_json())
    return creds.token


def scopes_for(provider,send=False):
    result=list(SCOPES[provider])
    if send and provider in SEND_SCOPES:result.append(SEND_SCOPES[provider])
    return result


def login(provider,client_secrets=None,client_id=None,tenant='common',send=False):
    keyring=keyring_module()
    if provider=='outlook':
        if not client_id:raise ValueError('Outlook requires --client-id')
        import msal
        cache=msal.SerializableTokenCache()
        app=msal.PublicClientApplication(client_id,
            authority='https://login.microsoftonline.com/'+tenant,token_cache=cache)
        flow=app.initiate_device_flow(scopes_for(provider,send))
        if 'user_code' not in flow:raise RuntimeError('Could not start Microsoft login')
        print(flow['message'],flush=True)
        result=app.acquire_token_by_device_flow(flow)
        if 'access_token' not in result:raise RuntimeError('Microsoft login failed')
        saved=cache.serialize();config={'client_id':client_id,'tenant':tenant,'send':send}
    else:
        if not client_secrets:raise ValueError('Google login requires --client-secrets')
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow=InstalledAppFlow.from_client_secrets_file(str(client_secrets),scopes_for(provider,send))
        creds=flow.run_local_server(port=0,open_browser=True)
        saved=creds.to_json();config={'send':send}
    keyring.set_password(SERVICE,provider,saved)
    data=settings();data[provider]=config;save_settings(data)
    print(provider+' connected in the OS keyring.',flush=True)


def api(url,provider,params=None,body=None,raw_text=False,mime_body=None):
    headers={'Accept':'application/json','User-Agent':'JarvisLocal/1.0'}
    if provider=='youtube' and os.environ.get('JARVIS_YOUTUBE_API_KEY'):
        params={**(params or {}),'key':os.environ['JARVIS_YOUTUBE_API_KEY']}
    else:
        headers['Authorization']='Bearer '+token(provider)
    if params:url+='?'+urllib.parse.urlencode(params)
    data=None
    if mime_body is not None:
        if body is not None:raise ValueError('Choose JSON or MIME')
        data=base64.b64encode(mime_body);headers['Content-Type']='text/plain'
    elif body is not None:
        data=json.dumps(body).encode('utf8');headers['Content-Type']='application/json'
    req=urllib.request.Request(url,data=data,headers=headers)
    try:
        # Do not forward authorization headers across redirects.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args):return None
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=25) as response:
            raw=response.read(256001)
            if len(raw)>256000:raise RuntimeError('Provider response exceeds limit')
            if raw_text:return raw.decode('utf8','replace')[:20000]
            return json.loads(raw) if raw else {'accepted':True}
    except urllib.error.HTTPError as exc:
        raise RuntimeError('Provider returned HTTP '+str(exc.code)) from None
    except urllib.error.URLError:
        raise RuntimeError('Provider connection failed') from None


def schema(name,description,properties,required=(),read=True):
    result={'name':name,'description':description,'inputSchema':{
        'type':'object','properties':{k:{'type':v} for k,v in properties.items()},
        'required':list(required),'additionalProperties':False},
        'annotations':{'readOnlyHint':read}}
    if 'attachments' in properties:
        result['inputSchema']['properties']['attachments']['items']={
            'type':'object','properties':{k:{'type':'string'} for k in ('name','content_type','data')},
            'required':['name','content_type','data'],'additionalProperties':False}
    return result


def definitions(provider):
    rows={
        'gmail':[schema('gmail_search','Search Gmail messages using Gmail query syntax.',
                        {'query':'string','limit':'integer'},('query',)),
                 schema('gmail_get','Read one Gmail message by ID.',{'id':'string'},('id',)),
                 schema('gmail_reply_context','Resolve a Gmail message or thread for a reply.',
                        {'id':'string','thread_id':'string'}),
                 schema('gmail_send','Send an email from Gmail.',
                        {'to':'string','subject':'string','body':'string','attachments':'array'},('to','subject','body'),False),
                 schema('gmail_reply','Reply to a specific Gmail message.',
                        {'id':'string','to':'string','body':'string','attachments':'array'},('id','to','body'),False)],
        'outlook':[schema('outlook_search','Search Outlook messages.',
                          {'query':'string','limit':'integer'}),
                   schema('outlook_get','Read an Outlook message by ID.',{'id':'string'},('id',)),
                   schema('outlook_reply_context','Resolve an Outlook message for a reply.',{'id':'string'},('id',)),
                   schema('outlook_send','Send an Outlook email.',
                          {'to':'string','subject':'string','body':'string','attachments':'array'},('to','subject','body'),False),
                   schema('outlook_reply','Reply to a specific Outlook message.',
                          {'id':'string','to':'string','body':'string','attachments':'array'},('id','to','body'),False)],
        'google':[schema('drive_search','Find Google Drive files by name.',
                         {'query':'string','limit':'integer'},('query',)),
                  schema('drive_read','Read a Google Doc, Sheet or text file by Drive ID.',
                         {'id':'string'},('id',)),
                  schema('calendar_events','List upcoming primary calendar events.',
                         {'limit':'integer'})],
        'youtube':[schema('youtube_search','Search public YouTube videos.',
                          {'query':'string','limit':'integer'},('query',))],
    }[provider]
    send=settings().get(provider,{}).get('send',False) or os.environ.get('JARVIS_'+provider.upper()+'_ALLOW_SEND')=='1'
    return [r for r in rows if r['annotations']['readOnlyHint'] or send]


def valid_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_+=-]{1,512}',value):
        raise ValueError('Invalid message or thread ID')
    return urllib.parse.quote(value,safe='')


def reply_context(provider,args):
    from jarvis_mail import address
    if provider=='gmail':
        base='https://gmail.googleapis.com/gmail/v1/users/me'
        ident=args.get('id')
        if bool(ident)==bool(args.get('thread_id')):raise ValueError('Provide one message ID or thread ID')
        if not ident:
            thread=api(base+'/threads/'+valid_id(args['thread_id']),provider,{'format':'metadata'})
            rows=thread.get('messages',[])
            if not rows:raise ValueError('Thread has no messages')
            ident=max(rows,key=lambda m:int(m.get('internalDate') or 0)).get('id')
        msg=api(base+'/messages/'+valid_id(ident),provider,{'format':'metadata'})
        headers={h.get('name','').lower():h.get('value','') for h in msg.get('payload',{}).get('headers',[])}
        own=api(base+'/profile',provider).get('emailAddress','').casefold()
        sender=address(headers.get('from',''))
        to=address(headers.get('to','')) if sender.casefold()==own else address(headers.get('reply-to') or headers.get('from',''))
        if not msg.get('threadId') or not headers.get('message-id'):raise ValueError('Original message lacks threading headers')
        return {'id':msg['id'],'thread_id':msg['threadId'],'to':to,'subject':headers.get('subject',''),
                'message_id':headers['message-id'],'references':headers.get('references','')}
    base='https://graph.microsoft.com/v1.0/me'
    msg=api(base+'/messages/'+valid_id(args.get('id')),provider)
    sent=api(base+'/mailFolders/sentitems',provider,{'$select':'id'})
    recipients=(msg.get('toRecipients') if msg.get('parentFolderId')==sent.get('id')
                else msg.get('replyTo') or [msg.get('from',{})]) or []
    if len(recipients)!=1:raise ValueError('A single reply recipient is required')
    to=address(recipients[0].get('emailAddress',{}).get('address',''))
    return {'id':msg['id'],'to':to,'subject':msg.get('subject',''),
            'message_id':msg.get('internetMessageId',''),'references':''}


def call(provider,name,args):
    allowed={d['name']:d for d in definitions(provider)}
    if name not in allowed or not isinstance(args,dict):raise ValueError('Unknown tool or invalid arguments')
    spec=allowed[name]['inputSchema']
    if set(args)-set(spec['properties']) or any(k not in args for k in spec['required']):
        raise ValueError('Invalid tool arguments')
    for k,v in args.items():
        expected=spec['properties'][k]['type']
        if (expected=='string' and (not isinstance(v,str) or len(v)>10000)) or (
                expected=='integer' and type(v) is not int) or (expected=='array' and not isinstance(v,list)):
            raise ValueError('Invalid argument '+k)
    limit=max(1,min(20,args.get('limit',10)))
    query=args.get('query','')
    ident=urllib.parse.quote(args.get('id',''),safe='')
    if name=='gmail_search':
        return api('https://gmail.googleapis.com/gmail/v1/users/me/messages',provider,
                   {'q':query,'maxResults':limit})
    if name=='gmail_get':
        message=api('https://gmail.googleapis.com/gmail/v1/users/me/messages/'+ident,provider,{'format':'full'})
        payload=message.get('payload',{});parts=[]
        def extract(part):
            if part.get('mimeType')=='text/plain' and part.get('body',{}).get('data'):
                data=part['body']['data']
                try:parts.append(base64.urlsafe_b64decode(data+'='*(-len(data)%4)).decode('utf8','replace'))
                except (ValueError,TypeError):pass
            for child in part.get('parts',[]):extract(child)
        extract(payload)
        headers={h.get('name','').lower():h.get('value','') for h in payload.get('headers',[])}
        return {'id':message.get('id'),'thread_id':message.get('threadId'),'from':headers.get('from'),'to':headers.get('to'),
                'subject':headers.get('subject'),'date':headers.get('date'),
                'snippet':message.get('snippet'),'body':'\n'.join(parts)[:16000]}
    if name in ('gmail_reply_context','outlook_reply_context'):
        return reply_context(provider,args)
    if name in ('gmail_send','gmail_reply','outlook_send','outlook_reply'):
        from jarvis_mail import address,decoded,message
        context=None
        if name.endswith('_reply'):
            context=reply_context(provider,{'id':args['id']})
            if address(args['to']).casefold()!=context['to'].casefold():
                raise ValueError('Reply recipient changed. Review the thread again.')
        subject=context['subject'] if context else args['subject']
        if provider=='outlook' and context and not subject.lower().startswith('re:'):subject='Re: '+subject
        items=args.get('attachments',[])
        msg=message(args['to'],subject,args['body'],items,provider,
                    context['message_id'] if context else None,context['references'] if context else None)
    if name in ('gmail_send','gmail_reply'):
        raw=base64.urlsafe_b64encode(msg.as_bytes(policy=policy.SMTP)).decode('ascii')
        body={'raw':raw}
        if context:body['threadId']=context['thread_id']
        return api('https://gmail.googleapis.com/gmail/v1/users/me/messages/send',provider,body=body)
    if name=='outlook_search':
        params={'$top':limit,'$select':'id,subject,from,receivedDateTime,bodyPreview'}
        if query:params['$search']='"'+query.replace('"','')+'"'
        return api('https://graph.microsoft.com/v1.0/me/messages',provider,params)
    if name=='outlook_get':
        return api('https://graph.microsoft.com/v1.0/me/messages/'+ident,provider)
    if name=='outlook_reply':
        return api('https://graph.microsoft.com/v1.0/me/messages/'+valid_id(args['id'])+'/reply',
                   provider,mime_body=msg.as_bytes(policy=policy.SMTP))
    if name=='outlook_send':
        from jarvis_mail import decoded
        files=[{'@odata.type':'#microsoft.graph.fileAttachment','name':n,
                'contentType':t,'contentBytes':base64.b64encode(b).decode('ascii')}
               for n,t,b in decoded(items,provider)]
        return api('https://graph.microsoft.com/v1.0/me/sendMail',provider,body={
            'message':{'subject':args['subject'],'body':{'contentType':'Text','content':args['body']},
            'toRecipients':[{'emailAddress':{'address':args['to']}}],'attachments':files},'saveToSentItems':True})
    if name=='drive_search':
        q="trashed = false and name contains '"+query.replace('\\','\\\\').replace("'","\\'")+"'"
        return api('https://www.googleapis.com/drive/v3/files',provider,
                   {'q':q,'pageSize':limit,'fields':'nextPageToken,files(id,name,mimeType,modifiedTime,webViewLink)'})
    if name=='drive_read':
        base='https://www.googleapis.com/drive/v3/files/'+ident
        info=api(base,provider,{'fields':'id,name,mimeType,webViewLink'})
        mime=info.get('mimeType','')
        if mime=='application/vnd.google-apps.document':params={'mimeType':'text/plain'};url=base+'/export'
        elif mime=='application/vnd.google-apps.spreadsheet':params={'mimeType':'text/csv'};url=base+'/export'
        elif mime.startswith('text/'):params={'alt':'media'};url=base
        else:raise ValueError('Only Google Docs, Sheets and text files are supported')
        return {'file':info,'text':api(url,provider,params,raw_text=True)}
    if name=='calendar_events':
        now=datetime.now(timezone.utc).isoformat()
        return api('https://www.googleapis.com/calendar/v3/calendars/primary/events',provider,
                   {'timeMin':now,'singleEvents':'true','orderBy':'startTime','maxResults':limit})
    if name=='youtube_search':
        return api('https://www.googleapis.com/youtube/v3/search',provider,
                   {'part':'snippet','type':'video','q':query,'maxResults':limit})
    raise ValueError('Unknown tool')


def serve(provider):
    for line in sys.stdin:
        request={}
        try:
            request=json.loads(line)
            if not isinstance(request,dict):continue
            if 'id' not in request:continue
            method=request.get('method');params=request.get('params') or {}
            if method=='initialize':
                result={'protocolVersion':'2024-11-05','capabilities':{'tools':{}},
                        'serverInfo':{'name':'jarvis-'+provider,'version':'1'}}
            elif method=='tools/list':result={'tools':definitions(provider)}
            elif method=='tools/call':
                try:
                    value=call(provider,params.get('name'),params.get('arguments',{}))
                    result={'content':[{'type':'text','text':json.dumps(value,ensure_ascii=False)}]}
                except Exception as exc:
                    result={'isError':True,'content':[{'type':'text','text':str(exc)[:300]}]}
            elif method=='ping':result={}
            else:
                print(json.dumps({'jsonrpc':'2.0','id':request['id'],
                                  'error':{'code':-32601,'message':'Method not found'}}),flush=True)
                continue
            print(json.dumps({'jsonrpc':'2.0','id':request['id'],'result':result}),flush=True)
        except (ValueError,TypeError,KeyError):
            if isinstance(request,dict) and 'id' in request:
                print(json.dumps({'jsonrpc':'2.0','id':request['id'],
                                  'error':{'code':-32602,'message':'Invalid request'}}),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='op',required=True)
    login_p=sub.add_parser('login');login_p.add_argument('provider',choices=PROVIDERS)
    login_p.add_argument('--client-secrets',type=Path);login_p.add_argument('--client-id')
    login_p.add_argument('--tenant',default='common');login_p.add_argument('--allow-send',action='store_true')
    serve_p=sub.add_parser('serve');serve_p.add_argument('provider',choices=PROVIDERS)
    sub.add_parser('status')
    remove=sub.add_parser('disconnect');remove.add_argument('provider',choices=PROVIDERS)
    a=p.parse_args()
    if a.op=='serve':serve(a.provider)
    elif a.op=='login':login(a.provider,a.client_secrets,a.client_id,a.tenant,a.allow_send)
    elif a.op=='status':print(json.dumps({'configured':sorted(connection_config())},indent=2))
    else:
        data=settings()
        if a.provider in data:
            keyring_module().delete_password(SERVICE,a.provider)
            del data[a.provider];save_settings(data)
        print('Disconnected '+a.provider+'. Environment tokens, if set, remain active.')


if __name__=='__main__':
    from jarvis_tool_runtime import tool_python
    runtime=tool_python()
    if runtime.is_file() and Path(sys.prefix).resolve()!=runtime.parent.parent.resolve():
        raise SystemExit(__import__('subprocess').call([str(runtime),str(Path(__file__).resolve()),*sys.argv[1:]]))
    try:main()
    except (OSError,ValueError,RuntimeError,ImportError) as exc:
        print('Connection error:',exc,file=sys.stderr);raise SystemExit(2)
