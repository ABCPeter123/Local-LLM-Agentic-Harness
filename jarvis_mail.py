"""Prepare bounded workspace attachments and construct RFC email messages."""
import base64
from email.message import EmailMessage
from email.utils import getaddresses
import hashlib
import mimetypes
import re

MIB=1024*1024
LIMITS={'gmail':8*MIB,'outlook':2500*1024}


def attachments(ws,paths,provider):
    if not isinstance(paths,list) or len(paths)>5 or any(not isinstance(p,str) for p in paths):
        raise ValueError('Provide up to five workspace attachment paths')
    items=[];review=[];total=0;seen=set()
    for value in paths:
        path=ws.path(value)
        if not path.is_file() or path in seen:raise ValueError('Select distinct existing attachment files')
        seen.add(path)
        remaining=LIMITS[provider]-total
        if path.stat().st_size>remaining:raise ValueError('Attachments exceed the provider size limit')
        with path.open('rb') as stream:data=stream.read(remaining+1)
        total+=len(data)
        if total>LIMITS[provider]:raise ValueError('Attachments exceed the provider size limit')
        mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        items.append({'name':path.name,'content_type':mime,'data':base64.b64encode(data).decode('ascii')})
        review.append({'path':value,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
    return items,review


def decoded(items,provider):
    if not isinstance(items,list) or len(items)>5:raise ValueError('Invalid attachments')
    result=[];total=0
    for item in items:
        if not isinstance(item,dict) or set(item)!={'name','content_type','data'}:
            raise ValueError('Invalid attachment')
        name=item['name'];mime=item['content_type'];data=item['data']
        if (not isinstance(name,str) or not name or len(name)>255 or
                any(c in name for c in '/\\\r\n\0') or not isinstance(mime,str) or
                not re.fullmatch(r'[A-Za-z0-9.+-]+/[A-Za-z0-9.+-]+',mime) or
                not isinstance(data,str) or len(data)>4*((LIMITS[provider]+2)//3)):
            raise ValueError('Invalid attachment metadata')
        try:raw=base64.b64decode(data,validate=True)
        except (ValueError,TypeError):raise ValueError('Invalid attachment encoding') from None
        total+=len(raw)
        if total>LIMITS[provider]:raise ValueError('Attachments exceed the provider size limit')
        result.append((name,mime,raw))
    return result


def address(value):
    if not isinstance(value,str) or '\r' in value or '\n' in value:raise ValueError('Invalid reply address')
    addresses=getaddresses([value])
    if len(addresses)!=1 or not re.fullmatch(r'[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+',addresses[0][1]):
        raise ValueError('A single reply address is required')
    return addresses[0][1]


def message(to,subject,body,items,provider,reply_id=None,references=None):
    msg=EmailMessage()
    msg['To']=address(to);msg['Subject']=subject;msg.set_content(body)
    if reply_id:
        if not re.fullmatch(r'<[^<>\s]+@[^<>\s]+>',reply_id):raise ValueError('Invalid original Message-ID')
        msg['In-Reply-To']=reply_id
        refs=re.findall(r'<[^<>\s]+@[^<>\s]+>',references or '')[-20:]
        if reply_id not in refs:refs.append(reply_id)
        msg['References']=' '.join(refs)
    for name,mime,raw in decoded(items,provider):
        main,sub=mime.split('/',1)
        msg.add_attachment(raw,maintype=main,subtype=sub,filename=name)
    return msg
