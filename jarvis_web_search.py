"""Search providers with dated results and an unauthenticated fallback."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


def wants_fresh(query):
    return bool(re.search(r'\b(news|headlines|latest|recent|today|this (?:week|month)|'
                          r'breaking|current events|yesterday)\b', query, re.I))


def configured_providers(environ=None):
    env=os.environ if environ is None else environ
    return [name for name,key in [('brave','BRAVE_SEARCH_API_KEY'),('tavily','TAVILY_API_KEY')]
            if env.get('JARVIS_'+key) or env.get(key)]


def parse_date(value):
    if not value or not isinstance(value,str):return None
    try:
        date=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:
        try:date=parsedate_to_datetime(value)
        except (ValueError,TypeError,OverflowError):return None
    if date.tzinfo is None:date=date.replace(tzinfo=timezone.utc)
    return date.astimezone(timezone.utc)


def request_json(url, payload=None, headers=None):
    headers={'User-Agent':'JarvisLocal/1.0','Accept':'application/json',**(headers or {})}
    if payload is not None:headers['Content-Type']='application/json'
    req=urllib.request.Request(url,data=json.dumps(payload).encode() if payload is not None else None,
                               headers=headers)
    with urllib.request.urlopen(req,timeout=12) as response:
        return json.loads(response.read(1_000_000).decode('utf8'))


def row(title,url,snippet='',published=None,provider=''):
    try:
        parts=urllib.parse.urlsplit(url)
        if parts.scheme not in ('http','https') or not parts.hostname or parts.username:return None
    except (TypeError,ValueError):return None
    date=parse_date(published)
    return {'title':str(title or '')[:240],'url':url[:2000],
            'snippet':' '.join(re.sub(r'<[^>]+>',' ',unescape(str(snippet or ''))).split())[:600],
            'published_at':date.isoformat() if date else None,'provider':provider}


def brave(query,fresh,key):
    params={'q':query,'count':10,'extra_snippets':'true'}
    if fresh:params['freshness']='pw'
    data=request_json('https://api.search.brave.com/res/v1/web/search?'+urllib.parse.urlencode(params),
                      headers={'X-Subscription-Token':key})
    return [row(r.get('title'),r.get('url'),r.get('description'),r.get('page_age'),'brave')
            for r in data.get('web',{}).get('results',[])]


def tavily(query,fresh,key):
    payload={'query':query,'search_depth':'advanced','max_results':10,
             'topic':'news' if fresh else 'general'}
    if fresh:payload.update(time_range='week',filter_by_published_date=True)
    data=request_json('https://api.tavily.com/search',payload,{'Authorization':'Bearer '+key})
    return [row(r.get('title'),r.get('url'),r.get('content'),r.get('published_date'),'tavily')
            for r in data.get('results',[])]


def news_rss(query,fresh,key=None):
    params=urllib.parse.urlencode({'q':query+' when:7d','hl':'en-US','gl':'US','ceid':'US:en'})
    req=urllib.request.Request('https://news.google.com/rss/search?'+params,
                               headers={'User-Agent':'JarvisLocal/1.0'})
    with urllib.request.urlopen(req,timeout=12) as response:root=ET.fromstring(response.read(1_000_000))
    return [row(i.findtext('title'),i.findtext('link'),i.findtext('description'),
                i.findtext('pubDate'),'google_news') for i in root.findall('.//item')[:15]]


def bing_news(query,fresh,key=None):
    params=urllib.parse.urlencode({'q':query,'format':'rss'})
    req=urllib.request.Request('https://www.bing.com/news/search?'+params,
                               headers={'User-Agent':'JarvisLocal/1.0'})
    with urllib.request.urlopen(req,timeout=12) as response:root=ET.fromstring(response.read(1_000_000))
    return [row(i.findtext('title'),i.findtext('link'),i.findtext('description'),
                i.findtext('pubDate'),'bing_news') for i in root.findall('.//item')[:15]]


def rank_results(lists, fresh, now=None):
    """Fuse ranks across providers and discard undated or stale news results."""
    now=now or datetime.now(timezone.utc)
    cutoff=now-timedelta(days=7)
    scores={};items={}
    for results in lists:
        for index,item in enumerate(results):
            if not item or not item['title']:continue
            date=parse_date(item.get('published_at'))
            if fresh and (not date or date<cutoff or date>now+timedelta(days=1)):continue
            parts=urllib.parse.urlsplit(item['url'])
            key=(parts.netloc.lower().removeprefix('www.'),parts.path.rstrip('/'),parts.query)
            scores[key]=scores.get(key,0)+1/(60+index+1)
            if key not in items or len(item['snippet'])>len(items[key]['snippet']):items[key]=item
    return [items[k] for k in sorted(scores,key=scores.get,reverse=True)[:10]]


def search(query, fallback, *, environ=None):
    if not isinstance(query,str) or not query.strip() or len(query)>300:
        raise ValueError('Search query must contain 1 to 300 characters')
    env=os.environ if environ is None else environ
    fresh=wants_fresh(query);providers=[]
    for name,fn,keyname in [('brave',brave,'BRAVE_SEARCH_API_KEY'),('tavily',tavily,'TAVILY_API_KEY')]:
        key=env.get('JARVIS_'+keyname) or env.get(keyname)
        if key:providers.append((name,fn,key))
    if fresh and not providers:
        providers.extend([('google_news',news_rss,None),('bing_news',bing_news,None)])
    lists=[];failed=[]
    if providers:
        with ThreadPoolExecutor(max_workers=len(providers)) as pool:
            futures={pool.submit(fn,query,fresh,key):name for name,fn,key in providers}
            collected={}
            for future in as_completed(futures):
                try:collected[futures[future]]=future.result()
                except (OSError,ValueError,TypeError,ET.ParseError):failed.append(futures[future])
            lists=[collected[name] for name,_,_ in providers if name in collected]
    results=rank_results(lists,fresh)
    if fresh and not results and not any(p[0]=='google_news' for p in providers):
        collected={}
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures={pool.submit(fn,query,True):name for name,fn in
                     [('google_news',news_rss),('bing_news',bing_news)]}
            for future in as_completed(futures):
                try:collected[futures[future]]=future.result()
                except (OSError,ValueError,TypeError,ET.ParseError):failed.append(futures[future])
        results=rank_results([collected[n] for n in ('google_news','bing_news') if n in collected],True)
    if not fresh and not results:
        try:results=rank_results([fallback(query)],False)
        except (OSError,ValueError):failed.append('public_fallback')
    return {'query':query,'searched_at':datetime.now().astimezone().isoformat(),
            'freshness_days':7 if fresh else None,'results':results,'failed_providers':sorted(failed),
            'note':('Only results with a recent publication date are included.' if fresh else
                    'Publication dates may be unavailable. Verify important claims with the source.')}
