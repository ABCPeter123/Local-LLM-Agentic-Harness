"""Public web navigation helpers. Return actual linked URLs, never invented ones."""
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit
import json

class LinkParser(HTMLParser):
    def __init__(self,url):
        super().__init__();self.url=url;self.anchor=None;self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            href=dict(attrs).get('href','')
            try:
                url=urljoin(self.url,href)
                parts=urlsplit(url)
                if href and not href.startswith('#') and parts.scheme in ('https','http') and parts.hostname and not parts.username and not parts.password:
                    self.anchor=[url,[]]
                else:self.anchor=None
            except ValueError:self.anchor=None
    def handle_data(self,data):
        if self.anchor:self.anchor[1].append(data)
    def handle_endtag(self,tag):
        if tag=='a' and self.anchor:
            url,words=self.anchor
            title=' '.join(''.join(words).split())
            if title and len(url)<=1000:self.links.append({'title':title[:180],'url':url})
            self.anchor=None

def links(html,url,query='',offset=0):
    if type(offset) is not int or offset<0:raise ValueError('Invalid link offset')
    parser=LinkParser(url);parser.feed(html)
    found=[];seen=set()
    for row in parser.links:
        if row['url'] in seen or query.casefold() not in (row['title']+' '+row['url']).casefold():continue
        seen.add(row['url']);found.append(row)
    result=[]
    for row in found[offset:offset+15]:
        if len(json.dumps(result+[row],ensure_ascii=False))>2200:break
        result.append(row)
    end=offset+len(result)
    return json.dumps({'links':result,'next_offset':end if end<len(found) else None},ensure_ascii=False)
