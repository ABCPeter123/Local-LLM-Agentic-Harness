"""Semantic Windows automation. UI Automation data, no screenshot/model required."""
import json
import time
import re


def page(rows, offset=0, limit=20, budget=2200):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('Use a nonnegative offset and limit between 1 and 50')
    result=[]
    for row in rows[offset:offset+limit]:
        if len(json.dumps(result+[row],ensure_ascii=False)) > budget:
            break
        result.append(row)
    end=offset+len(result)
    return result, end if end<len(rows) else None


_TYPE_ALIASES={
    'input':{'edit','combobox'},
    'textbox':{'edit','combobox'},
    'text_box':{'edit','combobox'},
    'textfield':{'edit','combobox'},
    'text field':{'edit','combobox'},
    'textarea':{'edit'},
    'searchbox':{'edit','combobox'},
    'link':{'hyperlink'},
    'a':{'hyperlink'},
    'dropdown':{'combobox'},
    'select':{'combobox'},
    'tab':{'tabitem'},
    'radio':{'radiobutton'},
    'checkbox':{'checkbox'},
    'menu':{'menuitem','menu'},
}


def _type_matches(kind, control_type):
    if not control_type:return True
    wanted=control_type.strip().casefold()
    allowed=_TYPE_ALIASES.get(wanted,{wanted})
    return kind.casefold() in allowed


def _visible(window, name='', control_type='', exact=False,kinds=None):
    """Return only non-password, visible controls, including disabled controls."""
    for child in window.descendants():
        try:
            info=child.element_info
            # Reject unrelated controls before expensive visibility/geometry COM calls.
            label=str(info.name or '');kind=str(info.control_type)
            if kinds is not None and kind not in kinds:continue
            if not _type_matches(kind,control_type):continue
            if name and (label!=name if exact else name.casefold() not in label.casefold()):continue
            if info.element.CurrentIsPassword or not child.is_visible():continue
            rect=child.rectangle()
            if rect.width()<2 or rect.height()<2:continue
            row={'name':label, 'type':kind,
                 'enabled':bool(child.is_enabled()),
                 'x':(rect.left+rect.right)//2,'y':(rect.top+rect.bottom)//2}
            if row['type'] in ('CheckBox','RadioButton','ToggleButton'):
                try:row['toggle_state']=int(child.iface_toggle.CurrentToggleState)
                except Exception:pass
            if row['type'] in ('ListItem','TabItem','RadioButton','DataItem'):
                try:row['selected']=bool(child.is_selected())
                except Exception:pass
            if row['type'] in ('TreeItem','ComboBox','MenuItem'):
                try:row['expand_state']=int(child.get_expand_state())
                except Exception:pass
            if row['type'] in ('Edit','ComboBox'):
                try:
                    is_pw=bool(info.element.CurrentIsPassword)
                except Exception:
                    is_pw=True
                if not is_pw:
                    try:
                        value=child.get_value()
                        if isinstance(value,str):row['value']=value[:180]
                    except Exception:
                        try:
                            value=child.iface_value.CurrentValue
                            if isinstance(value,str):row['value']=value[:180]
                        except Exception:pass
            yield child,row
        except Exception:
            continue


def content_root(window,scope):
    """Prefer the visible document in browsers, not their surrounding toolbar."""
    if scope not in ('window','content'):raise ValueError('Use scope window or content')
    if scope=='window' or not re.search(r'(?:Google Chrome|Microsoft Edge|Mozilla Firefox|Brave|Vivaldi|Opera)$',window.window_text(),re.I):
        return window,'window'
    candidates=[]
    try:
        for doc in window.descendants(control_type='Document'):
            try:
                rect=doc.rectangle()
                if doc.is_visible() and rect.width()>100 and rect.height()>100:
                    candidates.append((rect.width()*rect.height(),doc))
            except Exception:continue
    except Exception:return window,'window'
    if not candidates:return window,'window'
    return max(candidates,key=lambda item:item[0])[1],'content'


def query(ui, foreground, name='', control_type='', offset=0, limit=20, scope='window'):
    """Search accessible labels anywhere in the foreground tree; page results."""
    window=foreground(ui)
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=50:
        raise ValueError('Use a nonnegative offset and limit between 1 and 50')
    root,used_scope=content_root(window,scope)
    rows=[]
    for _,row in _visible(root,name,control_type):
        if not row['name'] and not control_type:continue
        if name.casefold() not in row['name'].casefold():continue
        if not _type_matches(row['type'],control_type):continue
        # Long text can be read in chunks by desktop_read_text.
        row['name']=row['name'][:180]
        rows.append(row)
        if len(rows)>offset+limit:break
    result,next_offset=page(rows,offset,limit)
    return {'window':window.window_text()[:150],'controls':result,'next_offset':next_offset,'scope':used_scope}


def read_text(ui, foreground, offset=0, limit=1800, scope='content'):
    """Read accessible labels from the active window, without reading edit values."""
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=2000:
        raise ValueError('Invalid text range')
    window=foreground(ui)
    root,used_scope=content_root(window,scope)
    names=[]
    length=0
    for _,row in _visible(root,kinds={'Text','Document','Hyperlink','Button','HeaderItem','ListItem','DataItem','MenuItem'}):
        name=row['name'].strip()
        if name and (not names or names[-1]!=name):
            length+=len(name)+(1 if names else 0);names.append(name)
            if length>offset+limit:break
    text='\n'.join(names)
    chunk=text[offset:offset+limit]
    while len(json.dumps(chunk,ensure_ascii=False))>2200:chunk=chunk[:max(1,len(chunk)//2)]
    end=offset+len(chunk)
    return {'window':window.window_text()[:150],'text':chunk,
            'next_offset':end if end<len(text) else None,'scope':used_scope}


def _one(window, name, control_type):
    if not isinstance(name,str) or not name.strip() or not isinstance(control_type,str) or not control_type:
        raise ValueError('Provide an exact name and control type from desktop_query')
    matches=[child for child,row in _visible(window,name,control_type,exact=True) if
             row['name']==name and _type_matches(row['type'],control_type) and row['enabled']]
    if len(matches)!=1:raise ValueError('Control missing or ambiguous. Query again or use inspected coordinates.')
    return matches[0]


def control(ui, foreground, name, control_type, op):
    """Use semantic UIA patterns, not guessed screen coordinates."""
    if op in ('click','press'):
        op='select' if str(control_type).strip().casefold() in ('tabitem','listitem','radiobutton','treeitem','tab') else 'invoke'
    if op not in ('invoke','select','toggle','check','uncheck','expand','collapse','focus'):
        raise ValueError('Unknown accessible control operation')
    window=foreground(ui)
    child=_one(window,name,control_type)
    if foreground(ui).handle!=window.handle:raise ValueError('Foreground window changed')
    if op=='invoke':
        # Preserve the Freefall new-tab loop protection regardless of action path.
        import re
        if re.search(r'\b(?:new|open(?: a)?) (?:tab|window)\b',name,re.I):
            raise ValueError('Use open_url to navigate instead of repeatedly creating tabs.')
        try:child.invoke()
        except Exception:
            try:
                rect=child.rectangle()
                coords=f' at x={(rect.left+rect.right)//2}, y={(rect.top+rect.bottom)//2}'
            except Exception:
                coords=''
            raise ValueError(f'Control does not support invoke; use desktop_action click{coords}.') from None
    elif op=='focus':child.set_focus()
    elif op in ('toggle','check','uncheck'):
        pattern=child.iface_toggle
        before=int(pattern.CurrentToggleState)
        desired=(1 if op=='check' else 0 if op=='uncheck' else None)
        if desired is None or before!=desired:pattern.Toggle()
        after=int(pattern.CurrentToggleState)
        return {'operation':op,'control':name,'toggle_state':after,
                'verified':after!=before if desired is None else after==desired,'needs_inspection':True}
    else:getattr(child,op)()
    verified=False
    if op=='select':
        try:verified=bool(child.is_selected())
        except Exception:pass
    if op=='focus':
        try:verified=bool(child.has_keyboard_focus())
        except Exception:pass
    if op in ('expand','collapse'):
        try:verified=child.get_expand_state()==(1 if op=='expand' else 0)
        except Exception:pass
    return {'operation':op,'control':name,'verified':verified,'needs_inspection':True}


def windows(ui, foreground, handle=0, offset=0, op='focus'):
    """List open visible top-level windows or focus a specifically identified one."""
    entries=[]
    for window in ui.Desktop(backend='uia').windows():
        try:
            title=window.window_text().strip()
            if title and window.is_visible():entries.append((window,title))
        except Exception:continue
    if handle:
        matches=[window for window,_ in entries if window.handle==handle]
        if len(matches)!=1:raise ValueError('Window no longer exists. List windows again.')
        target=matches[0]
        if op not in ('target','focus','maximize','minimize','restore'):raise ValueError('Unknown window operation')
        if op=='target':
            return {'window':target.window_text()[:150],'handle':handle,'operation':'target','verified':True,
                    'note':'Selected explicit window for semantic UI Automation; foreground is not changed.'}
        if op=='focus':
            try:
                target.set_focus()
                verified=foreground(ui).handle==handle
            except Exception:
                verified=False
            if not verified:
                return {'window':target.window_text()[:150],'handle':handle,'operation':'target','verified':True,
                        'focus_verified':False,'note':'Foreground unavailable; use semantic tools on this selected window. No physical input.'}
        else:
            getattr(target,op)()
            verified=(target.is_maximized() if op=='maximize' else target.is_minimized() if op=='minimize'
                      else not target.is_maximized() and not target.is_minimized())
        if not verified:raise ValueError('Windows did not confirm the requested window operation')
        return {'window':target.window_text()[:150],'handle':handle,'operation':op,'verified':True}
    rows=[{'handle':w.handle,'title':title[:160]} for w,title in entries]
    result,next_offset=page(rows,offset)
    try:active=foreground(ui).handle
    except Exception:active=None
    return {'windows':result,'next_offset':next_offset,'foreground_handle':active,
            **({'hint':'No foreground window. Select the intended window by handle with op target; use semantic tools.'} if active is None else {})}


def wait_for(ui, foreground, name, control_type='', seconds=8):
    """Poll for a visible control after navigation or a slow UI transition."""
    if not isinstance(name,str) or not name.strip() or len(name)>180:
        raise ValueError('Specify accessible text to wait for')
    if type(seconds) is not int or not 1<=seconds<=30:raise ValueError('Wait must be 1 to 30 seconds')
    deadline=time.monotonic()+seconds
    while True:
        window=foreground(ui)
        for _,row in _visible(window,name,control_type):
            if name.casefold() in row['name'].casefold() and _type_matches(row['type'],control_type):
                row['name']=row['name'][:180]
                return {'found':True,'window':window.window_text()[:150],'control':row}
        if time.monotonic()>=deadline:raise ValueError('Expected control did not appear; inspect the current window')
        time.sleep(.25)

def fill_fields(ui,foreground,fields):
    """Validate each field first, then write sequentially and read back each value."""
    if not isinstance(fields,list) or not 1<=len(fields)<=12:
        raise ValueError('Provide 1 to 12 fields')
    window=foreground(ui)
    available=list(_visible(window,kinds={'Edit','ComboBox'}))
    matched=[];used=set()
    for item in fields:
        if not isinstance(item,dict) or set(item)!={'name','value'}:
            raise ValueError('Each field needs name and value')
        name,value=item['name'],item['value']
        if not isinstance(name,str) or not name.strip() or not isinstance(value,str) or len(value)>4000:
            raise ValueError('Invalid field name or value')
        if name.casefold() in used:raise ValueError('Duplicate field name')
        used.add(name.casefold())
        matches=[child for child,row in available if row['type'] in ('Edit','ComboBox') and row['enabled']
                 and row['name'].casefold()==name.casefold()]
        if len(matches)!=1:raise ValueError('Field missing or ambiguous: '+name[:180])
        matched.append((name,value,matches[0]))
    receipts=[]
    for name,value,child in matched:
        try:
            if foreground(ui).handle!=window.handle:raise ValueError('Foreground window changed')
            if not child.is_visible() or not child.is_enabled() or child.element_info.element.CurrentIsPassword:
                raise ValueError('Field no longer available')
            try:
                child.set_edit_text(value)
            except (AttributeError, NotImplementedError):
                child.iface_value.SetValue(value)
            try: actual=child.get_value()
            except (AttributeError, NotImplementedError): actual=child.iface_value.CurrentValue
            verified=actual==value
            receipts.append({'name':name[:180],'verified':verified})
        except Exception:
            receipts.append({'name':name[:180],'verified':False,'error':'Field could not be written or read back'})
            break
        if not verified:break
    return {'fields':receipts,'complete':len(receipts)==len(fields) and all(r['verified'] for r in receipts),
            'needs_inspection':True}
