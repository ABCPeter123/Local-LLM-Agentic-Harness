"""Offline tests for threaded mail, attachments and floating displays."""
import base64
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

import jarvis_connectors as connectors
from jarvis_mail import attachments,decoded
from jarvis_tools import JarvisWorkspace,tools_for
from jarvis_visuals import visual


class MailAndVisualTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        root=self.base/'project';root.mkdir()
        self.reviews=[]
        self.ws=JarvisWorkspace(root,self.base/'state',True,
            servers={'gmail':{'jarvis_builtin':True,'jarvis_send':True}},
            external_approval=lambda p,t,a:self.reviews.append((p,t,a)) or True)
        self.addCleanup(self.ws.db.close)
        (root/'report.pdf').write_bytes(b'%PDF-test')

    def test_attachment_validation_and_size(self):
        items,review=attachments(self.ws,['report.pdf'],'gmail')
        self.assertEqual(decoded(items,'gmail'),[('report.pdf','application/pdf',b'%PDF-test')])
        self.assertEqual(review[0]['bytes'],9)
        with self.assertRaises(ValueError):attachments(self.ws,['../report.pdf'],'gmail')
        with self.assertRaises(ValueError):attachments(self.ws,['report.pdf','report.pdf'],'gmail')
        with self.assertRaises(ValueError):decoded([{**items[0],'data':'%%%'}],'gmail')
        with self.assertRaises(ValueError):decoded([{**items[0],'name':'bad\r\nname'}],'gmail')

    def test_changed_file_after_approval_is_not_sent(self):
        def approve(*_):
            (self.ws.root/'report.pdf').write_bytes(b'changed')
            return True
        self.ws.external_approval=approve
        with patch('jarvis_tools.mcp_request') as send:
            result=self.ws.call('send_email',{'to':'a@example.com','subject':'Report',
                'body':'Attached','attachments':['report.pdf']})
        self.assertIn('changed after approval',result)
        send.assert_not_called()

    def test_reply_resolves_before_approval_and_sends_once(self):
        context={'id':'abc','thread_id':'def','to':'sender@example.com','subject':'Report'}
        def request(servers,provider,method,params,root):
            if params['name']=='gmail_reply_context':
                return {'content':[{'type':'text','text':json.dumps(context)}]}
            self.assertEqual(params['name'],'gmail_reply')
            self.assertEqual(params['arguments']['id'],'abc')
            self.assertEqual(decoded(params['arguments']['attachments'],'gmail')[0][2],b'%PDF-test')
            return {'content':[{'type':'text','text':'{"id":"sent"}'}]}
        with patch('jarvis_tools.mcp_request',side_effect=request) as send:
            args={'thread_id':'def','body':'Thanks','attachments':['report.pdf']}
            self.assertNotIn('ERROR',self.ws.call('reply_email',args))
            self.assertIn('already accepted',self.ws.call('reply_email',args))
        self.assertEqual([c.args[3]['name'] for c in send.call_args_list],
                         ['gmail_reply_context','gmail_reply','gmail_reply_context'])
        self.assertEqual(self.reviews[0][2]['to'],'sender@example.com')
        self.assertEqual(self.reviews[0][2]['attachments'][0]['path'],'report.pdf')

    def test_gmail_thread_headers_and_attachment(self):
        files,_=attachments(self.ws,['report.pdf'],'gmail')
        calls=[]
        def api(url,provider,params=None,body=None,**kw):
            calls.append((url,body))
            if url.endswith('/threads/thread1'):
                return {'messages':[{'id':'old','internalDate':'1'},{'id':'new','internalDate':'2'}]}
            if url.endswith('/messages/new'):
                return {'id':'new','threadId':'thread1','payload':{'headers':[
                    {'name':'From','value':'Sender <sender@example.com>'},
                    {'name':'Subject','value':'Report'},
                    {'name':'Message-ID','value':'<new@example.com>'},
                    {'name':'References','value':'<old@example.com>'}]}}
            if url.endswith('/profile'):return {'emailAddress':'me@example.com'}
            if url.endswith('/messages/send'):return {'id':'sent'}
            self.fail(url)
        with patch.object(connectors,'settings',return_value={'gmail':{'send':True}}),patch.object(connectors,'api',side_effect=api):
            context=connectors.call('gmail','gmail_reply_context',{'thread_id':'thread1'})
            self.assertEqual(context['id'],'new')
            connectors.call('gmail','gmail_reply',{'id':'new','to':'sender@example.com',
                'body':'Reply','attachments':files})
        payload=calls[-1][1]
        self.assertEqual(payload['threadId'],'thread1')
        raw=base64.urlsafe_b64decode(payload['raw'])
        msg=BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(msg['In-Reply-To'],'<new@example.com>')
        self.assertEqual(msg['References'],'<old@example.com> <new@example.com>')
        self.assertEqual(next(msg.iter_attachments()).get_payload(decode=True),b'%PDF-test')

    def test_outlook_reply_uses_native_reply_endpoint(self):
        calls=[]
        def api(url,provider,params=None,body=None,**kw):
            calls.append((url,kw))
            if url.endswith('/messages/msg1'):
                return {'id':'msg1','subject':'Report','internetMessageId':'<a@example.com>',
                        'from':{'emailAddress':{'address':'sender@example.com'}}}
            if url.endswith('/mailFolders/sentitems'):return {'id':'sent'}
            if url.endswith('/messages/msg1/reply'):return {'accepted':True}
            self.fail(url)
        files,_=attachments(self.ws,['report.pdf'],'outlook')
        with patch.object(connectors,'settings',return_value={'outlook':{'send':True}}),patch.object(connectors,'api',side_effect=api):
            connectors.call('outlook','outlook_reply',{'id':'msg1','to':'sender@example.com',
                'body':'Reply','attachments':files})
        msg=BytesParser(policy=policy.default).parsebytes(calls[-1][1]['mime_body'])
        self.assertEqual(next(msg.iter_attachments()).get_filename(),'report.pdf')
        self.assertEqual(msg['In-Reply-To'],'<a@example.com>')

    def test_visual_validation_and_hub(self):
        from jarvis_ui import Hub
        events=[];self.ws.visual_event=lambda k,d:events.append((k,d))
        result=self.ws.call('show_visual',{'kind':'bar','title':'Sales',
            'data_json':'{"labels":["A","B"],"values":[2,-1]}'})
        self.assertIn('Opened',result)
        hub=Hub();hub.progress(*events[0])
        self.assertEqual(hub.snapshot(0)['visuals'][0]['values'],[2,-1])
        doc=visual(self.ws,'document','Report',path='report.pdf')
        hub.progress('visual',doc)
        self.assertIn('/preview/',hub.snapshot(0)['visuals'][-1]['url'])
        with self.assertRaises(ValueError):
            visual(self.ws,'line','Bad','{"labels":["A"],"values":[NaN]}')
        with self.assertRaises(ValueError):visual(self.ws,'document','Bad',path='../outside.pdf')

    def test_pdf_creation_is_tracked_and_never_overwrites(self):
        events=[];self.ws.visual_event=lambda k,d:events.append((k,d))
        args={'kind':'pdf','title':'Report','path':'reports/result.pdf',
              'data_json':json.dumps({'text':'First line (test)'+chr(10)+('Details'+chr(10))*60})}
        self.assertIn('Opened',self.ws.call('show_visual',args))
        data=(self.ws.root/'reports/result.pdf').read_bytes()
        self.assertTrue(data.startswith(b'%PDF-1.4'))
        self.assertIn(b'/Count 2',data)
        self.assertIn('reports/result.pdf',self.ws.changed)
        self.assertEqual(events[0][1]['extension'],'.pdf')
        self.assertIn('ERROR',self.ws.call('show_visual',args))
        self.assertEqual((self.ws.root/'reports/result.pdf').read_bytes(),data)
        self.ws.allow_write=False
        self.assertIn('write permission',self.ws.call('show_visual',{**args,'path':'other.pdf'}))

    def test_tool_exposure(self):
        names={t['function']['name'] for t in tools_for(servers=self.ws.servers)}
        self.assertTrue({'send_email','reply_email','show_visual'}<=names)
        self.assertNotIn('reply_email',{t['function']['name'] for t in tools_for()})

    def test_pdf_preview_is_inline_and_rejects_traversal(self):
        from jarvis_ui import Hub,LocalServer,handler_for
        hub=Hub();hub.workspace=self.ws.root
        server=LocalServer(('127.0.0.1',0),handler_for(hub,None))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base='http://127.0.0.1:'+str(server.server_address[1])+'/preview/'+hub.preview_token+'/'
        with urllib.request.urlopen(base+'report.pdf',timeout=3) as response:
            self.assertEqual(response.headers.get_content_type(),'application/pdf')
            self.assertEqual(response.headers['Content-Disposition'],'inline')
            self.assertEqual(response.read(),b'%PDF-test')
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(base+'%2E%2E/outside.pdf',timeout=3)


if __name__=='__main__':unittest.main()
