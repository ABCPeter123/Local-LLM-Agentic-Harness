"""Create small, dependency-free text PDFs in the workspace."""
import json
import textwrap


def pdf_bytes(title,text):
    if not isinstance(text,str) or not text.strip() or len(text)>20000:
        raise ValueError('Provide between 1 and 20000 characters of PDF text')
    title=str(title or 'Report')[:100]
    try:(title+text).encode('cp1252')
    except UnicodeEncodeError:
        raise ValueError('This PDF writer supports Western text. Use an HTML document for other scripts.') from None
    def escape(value):
        out=bytearray()
        for b in value.encode('cp1252'):
            if b in (40,41,92):out.extend(b'\\'+bytes([b]))
            elif b<32 or b>126:out.extend(('\\%03o'%b).encode('ascii'))
            else:out.append(b)
        return bytes(out)
    lines=[]
    for paragraph in text.splitlines():
        lines.extend(textwrap.wrap(paragraph,86) or [''])
    pages=[lines[i:i+44] for i in range(0,len(lines),44)] or [[]]
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'',
             b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>']
    page_ids=[]
    for index,page in enumerate(pages):
        page_id=len(objects)+1;stream_id=page_id+1;page_ids.append(page_id)
        objects.append(('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] '
                        '/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>'%stream_id).encode('ascii'))
        stream=(b'0.77 0.32 0.08 rg BT /F1 17 Tf 45 756 Td ('+escape(title)+b') Tj ET\n'
                b'0.77 0.32 0.08 RG 45 744 m 567 744 l S\n'
                b'0.12 0.10 0.08 rg BT /F1 11 Tf 15 TL 45 724 Td\n')
        for line in page:stream+=b'('+escape(line)+b') Tj T*\n'
        stream+=b'ET BT /F1 9 Tf 45 24 Td ('+escape('Page '+str(index+1))+b') Tj ET'
        objects.append(b'<< /Length '+str(len(stream)).encode('ascii')+b' >>\nstream\n'+stream+b'\nendstream')
    objects[1]=b'<< /Type /Pages /Count '+str(len(page_ids)).encode('ascii')+b' /Kids ['+b' '.join(
        str(i).encode('ascii')+b' 0 R' for i in page_ids)+b'] >>'
    data=bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n');offsets=[0]
    for i,obj in enumerate(objects,1):
        offsets.append(len(data));data.extend(str(i).encode('ascii')+b' 0 obj\n'+obj+b'\nendobj\n')
    start=len(data);data.extend(b'xref\n0 '+str(len(offsets)).encode('ascii')+b'\n0000000000 65535 f \n')
    for offset in offsets[1:]:data.extend(('%010d 00000 n \n'%offset).encode('ascii'))
    data.extend(b'trailer\n<< /Size '+str(len(offsets)).encode('ascii')+
                b' /Root 1 0 R >>\nstartxref\n'+str(start).encode('ascii')+b'\n%%EOF\n')
    return bytes(data)


def create_pdf(ws,title,data_json,path):
    if not ws.allow_write:raise ValueError('Creating a PDF requires workspace write permission')
    if not isinstance(data_json,str) or len(data_json)>25000:raise ValueError('PDF content exceeds the limit')
    data=json.loads(data_json)
    if not isinstance(data,dict):raise ValueError('Provide a JSON object with text')
    content=pdf_bytes(title,data.get('text'))
    file=ws.path(path)
    if file.suffix.lower()!='.pdf':raise ValueError('Choose a new workspace .pdf path')
    file.parent.mkdir(parents=True,exist_ok=True)
    with file.open('xb') as out:out.write(content)
    from agent import digest
    rel=file.relative_to(ws.root).as_posix()
    ws.changed[rel]={'before':None,'backup':None,'after':digest(content)}
    ws.read_hash[str(file)]=digest(content);ws.verified=None;ws.epoch+=1;ws.index_dirty=True
    return rel
