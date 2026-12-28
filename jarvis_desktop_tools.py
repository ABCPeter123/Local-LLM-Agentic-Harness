"""Shared desktop tool classification, launch scope and evidence semantics."""
import os
import re
import json

SEMANTIC={'desktop_query':'query','desktop_read_text':'read_text','desktop_control':'control',
          'desktop_windows':'windows','desktop_wait':'wait_for','desktop_fill_fields':'fill_fields'}
OBSERVATIONS={'desktop_inspect','desktop_look','desktop_query','desktop_read_text','desktop_wait'}
MUTATIONS={'desktop_action','open_url','desktop_fill_field','desktop_control','open_target','desktop_fill_fields'}
DESKTOP_TOOLS=OBSERVATIONS|MUTATIONS|{'browser_tabs','desktop_windows'}

def is_mutation(name,args):
    return (name in MUTATIONS or (name=='browser_tabs' and bool(args.get('title'))) or
            (name=='desktop_windows' and bool(args.get('handle')) and args.get('op','focus')!='target'))


def record_evidence(events,name,result):
    """An inventory observation must not erase an earlier confirmed window/tab action."""
    if name in ('desktop_windows','browser_tabs') and name in events:
        try:
            previous=json.loads(events[name]);current=json.loads(result)
            if (isinstance(previous,dict) and previous.get('verified') and
                    isinstance(current,dict) and ('windows' in current or 'tabs' in current)):
                return
        except (ValueError,TypeError):pass
    events[name]=str(result)

def open_target(ws,target):
    from jarvis_freefall_tools import open_desktop_target,_APPS,_APP_LOCATIONS
    from jarvis_filesystem import read_path,DOCUMENTS,IMAGES
    if not isinstance(target,str) or not target.strip():raise ValueError('A target is required')
    if target.casefold() in (_APPS.keys()|_APP_LOCATIONS.keys()):
        kind,name=open_desktop_target(target)
    else:
        path=None
        try:path=read_path(ws,target)
        except ValueError:pass
        if path is not None and path.exists():
            if path.is_dir():kind,name=open_desktop_target(str(path))
            elif path.suffix.lower()=='.exe':
                if not ws.commands:raise ValueError('Command execution is disabled')
                kind,name=open_desktop_target(str(path))
            elif path.suffix.lower() in DOCUMENTS|IMAGES|{'.txt','.csv','.tsv','.md','.rtf','.html','.htm'}:
                os.startfile(str(path));kind,name='document',str(path)
            else:raise ValueError('Unsupported file type. Use an authorized app or command.')
        elif '/' not in target and '\\' not in target:
            try:kind,name=open_desktop_target(target)
            except ValueError:
                raise ValueError('Target does not exist as an installed app or workspace file. Use find_installed or find_files.') from None
        else:
            raise ValueError('Target does not exist. Use find_installed or find_files.')
    return {'opened':name,'kind':kind,'verified':False,'needs_inspection':True}


_BROWSER_TITLE=re.compile(r'(?:Google Chrome|Microsoft Edge|Mozilla Firefox|Brave|Vivaldi|Opera)$',re.I)

def is_jarvis_window(title):
    title=str(title or '').casefold()
    return 'jarvis floating replies' in title or bool(re.search(r'j\.?a\.?r\.?v\.?i\.?s\.?\s+v\d+\s*\|\s*command center',title))

def preferred_window(task,rows):
    """Select only a uniquely relevant observed app, not arbitrary tabs or windows."""
    phrase=str(task).casefold()
    visible=[row for row in rows if isinstance(row,dict) and type(row.get('handle')) is int
             and row['handle']>0 and isinstance(row.get('title'),str)
             and not is_jarvis_window(row['title'])]
    browser=[row for row in visible if _BROWSER_TITLE.search(row['title'])]
    browser_requested=bool(re.search(r'\b(?:browser|chrome|edge|firefox|brave|vivaldi|opera|google|website|web page|tab)\b|https?://',phrase))
    # Prefer a window whose actual page/application title is explicitly named.
    matches=[]
    for row in visible:
        title=_BROWSER_TITLE.sub('',row['title']).strip(' -|').casefold()
        if len(title)>=4 and title not in ('taskbar','program manager','jarvis floating replies') and title in phrase:
            matches.append(row)
    if len(matches)==1:return matches[0]
    if browser_requested and len(browser)==1:return browser[0]
    return None
