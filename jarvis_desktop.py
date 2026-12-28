"""Optional Windows desktop control. Install with install_jarvis_desktop.py."""
import json
import os
from pathlib import Path
import re
import time
import ctypes
import subprocess
import sys
import tempfile
import types

KEYS = {'enter','tab','esc','escape','backspace','delete','space','up','down','left','right',
        'home','end','pageup','pagedown','ctrl','shift','alt','win','f1','f2','f3','f4',
        'f5','f6','f7','f8','f9','f10','f11','f12',*'abcdefghijklmnopqrstuvwxyz0123456789'}

def normalize_keys(keys):
    aliases={'return':'enter','control':'ctrl','windows':'win','cmd':'win','escape':'esc',
             'del':'delete','pgup':'pageup','pgdn':'pagedown','spacebar':'space',
             'arrowup':'up','arrowdown':'down','arrowleft':'left','arrowright':'right'}
    if isinstance(keys,str):keys=keys.split('+')
    if not isinstance(keys,list):raise ValueError('Use keys such as ["enter"] or ["ctrl","l"].')
    normalized=[aliases.get(str(key).strip().lower(),str(key).strip().lower()) for key in keys]
    if not 1<=len(normalized)<=4 or any(k not in KEYS for k in normalized):
        raise ValueError('Use keys such as ["enter"], ["tab"], ["esc"], ["ctrl","l"], or ["down"].')
    return normalized


def configure_comtypes_cache():
    """Keep generated Windows automation modules in JARVIS's writable data folder."""
    if 'comtypes.client' in sys.modules:return
    folder=Path(os.environ.get('JARVIS_DATA_DIR') or tempfile.gettempdir())/'cache'/'desktop-comtypes'
    folder.mkdir(parents=True,exist_ok=True)
    import comtypes
    package=sys.modules.get('comtypes.gen')
    if package is None:
        package=types.ModuleType('comtypes.gen');package.__path__=[str(folder)]
        package.__package__='comtypes.gen'
        sys.modules['comtypes.gen']=package;comtypes.gen=package
    else:package.__path__=[str(folder),*package.__path__]


def libraries():
    if os.name != 'nt':
        raise ValueError('Desktop control currently requires Windows')
    try:
        configure_comtypes_cache()
        import pyautogui
        import pywinauto
        return pyautogui, pywinauto
    except ImportError:
        raise ValueError('Install desktop support with python install_jarvis_desktop.py') from None


def foreground_window(ui):
    from ctypes import wintypes
    foreground = ctypes.WinDLL('user32').GetForegroundWindow
    foreground.restype = wintypes.HWND
    handle = foreground()
    if not handle:
        raise ValueError('Windows has no foreground window. List desktop_windows and select the intended handle using op target.')
    return ui.Desktop(backend='uia').window(handle=handle).wrapper_object()


def target_window(ui,handle):
    """Resolve an explicitly selected live window, never guess a foreground window."""
    if type(handle) is not int or handle<=0:raise ValueError('Use a positive observed window handle')
    try:
        window=ui.Desktop(backend='uia').window(handle=handle).wrapper_object()
        if window.handle!=handle or not window.is_visible():raise ValueError('Window not visible')
    except Exception as exc:
        raise ValueError('Selected window is unavailable. List windows again.') from exc
    return window


def _tabs(title='', window=''):
    """List browser tab titles, or activate one unambiguous exact title."""
    _,ui=libraries()
    found=[]
    for item in ui.Desktop(backend='uia').windows():
        try:
            name=str(item.window_text())
            if not re.search(r'(?:Google Chrome|Microsoft Edge|Mozilla Firefox|Brave|Vivaldi|Opera)$',name,re.I):continue
            for tab in item.descendants(control_type='TabItem'):
                label=str(tab.element_info.name or '').strip()
                if label:found.append((name,label,item,tab))
        except Exception:continue
    if title:
        matches=[entry for entry in found if entry[1]==title and (not window or entry[0]==window)]
        if len(matches)!=1:raise ValueError('Tab title is missing or ambiguous. List tabs again.')
        name,label,item,tab=matches[0]
        # UIA tab selection may succeed even if the global foreground API
        # is unavailable. Do not substitute a random browser tab.
        try:item.set_focus()
        except Exception:pass
        tab.select()
        try:verified=bool(tab.is_selected())
        except Exception:verified=False
        return {'selected':label,'window':name,'handle':int(item.handle),'verified':verified}
    return {'tabs':[{'window':name,'title':label,'handle':int(item.handle)} for name,label,item,_ in found]}


def _form_field(name, value):
    """Set one uniquely named accessible text field in the foreground window."""
    if not isinstance(name,str) or not name.strip() or not isinstance(value,str) or len(value)>4000:
        raise ValueError('Provide a field name and text value of at most 4000 characters.')
    _,ui=libraries()
    window=foreground_window(ui)
    candidates=[]
    for child in window.descendants(control_type='Edit'):
        try:
            if not child.is_visible() or not child.is_enabled() or child.element_info.element.CurrentIsPassword:continue
            if str(child.element_info.name or '').strip().casefold()==name.strip().casefold():candidates.append(child)
        except Exception:continue
    if len(candidates)!=1:raise ValueError('Field was not found uniquely. Inspect the page and use its exact accessible name.')
    field=candidates[0]
    if foreground_window(ui).handle!=window.handle:raise ValueError('The foreground window changed.')
    field.set_edit_text(value)
    try:verified=field.get_value()==value
    except Exception:verified=False
    return {'field':name,'verified':verified}


def _inspect(state, target_handle=0, guard_self=False):
    mouse, ui = libraries()
    window = foreground_window(ui)
    if guard_self:
        from jarvis_desktop_tools import is_jarvis_window
        if target_handle and window.handle!=target_handle:
            target=target_window(ui,target_handle)
            try:target.set_focus()
            except Exception:pass
            window=foreground_window(ui)
            if window.handle!=target_handle:raise ValueError('Could not focus the selected window. Use semantic tools on that window.')
        if is_jarvis_window(window.window_text()):
            raise ValueError('JARVIS is foreground. Select the intended app or browser tab before inspecting.')
    if not window:
        raise ValueError('No active desktop window')
    rect = window.rectangle()
    controls = []
    for child in window.descendants()[:150]:
        try:
            element = child.element_info.element
            if element.CurrentIsPassword or not child.is_visible():
                continue
            r = child.rectangle()
            if r.width() < 2 or r.height() < 2:
                continue
            info = child.element_info
            controls.append({'name':str(info.name or '')[:100], 'type':str(info.control_type),
                             'x':(r.left+r.right)//2, 'y':(r.top+r.bottom)//2})
        except Exception:
            continue
    image = mouse.screenshot()
    path = Path(state)/'desktop.png'
    image.save(path,format='PNG')
    return {'window':str(window.window_text())[:160], 'bounds':[rect.left,rect.top,rect.right,rect.bottom],
            'screen':list(image.size), 'controls':controls[:100], 'screenshot':'desktop.png',
            'note':'Coordinates are screen pixels. Refresh after changing windows.'}


def type_unicode(text,mouse):
    """Send Unicode keyboard input without changing the clipboard."""
    from ctypes import wintypes as w
    class MouseInput(ctypes.Structure):
        _fields_=[('dx',w.LONG),('dy',w.LONG),('data',w.DWORD),('flags',w.DWORD),
                  ('time',w.DWORD),('extra',ctypes.c_size_t)]
    class KeyInput(ctypes.Structure):
        _fields_=[('vk',w.WORD),('scan',w.WORD),('flags',w.DWORD),
                  ('time',w.DWORD),('extra',ctypes.c_size_t)]
    class HardwareInput(ctypes.Structure):
        _fields_=[('msg',w.DWORD),('low',w.WORD),('high',w.WORD)]
    class Union(ctypes.Union):
        _fields_=[('mouse',MouseInput),('key',KeyInput),('hardware',HardwareInput)]
    class Input(ctypes.Structure):
        _fields_=[('type',w.DWORD),('value',Union)]
    send=ctypes.WinDLL('user32',use_last_error=True).SendInput
    send.argtypes=[w.UINT,ctypes.POINTER(Input),ctypes.c_int]
    send.restype=w.UINT
    for part in __import__('re').split(r'([\n\t])',text):
        if part in ('\n','\t'):
            mouse.press('enter' if part=='\n' else 'tab')
        elif part:
            raw=part.encode('utf-16-le')
            events=[]
            for i in range(0,len(raw),2):
                unit=int.from_bytes(raw[i:i+2],'little')
                for flags in (4,6):
                    item=Input();item.type=1;item.value.key=KeyInput(0,unit,flags,0,0)
                    events.append(item)
            arr=(Input*len(events))(*events)
            if send(len(events),arr,ctypes.sizeof(Input))!=len(events):
                raise OSError('Windows rejected keyboard input. Check the active window permissions.')

def tab_creation_control(ui,x,y):
    """Identify controls that create another tab or window."""
    try:
        element=ui.Desktop(backend='uia').from_point(x,y)
        for _ in range(4):
            name=str(element.element_info.name or '')
            if re.search(r'\b(?:new|open(?: a)?) (?:tab|window)\b',name,re.I):return True
            element=element.parent()
            if element is None:break
    except Exception:pass
    return False


def _action(op, x=None, y=None, text=None, keys=None, amount=None, guard_tabs=False, end_x=None, end_y=None, target_handle=0):
    mouse,ui = libraries()
    # Semantic targeting is not permission to inject input into another app.
    # Physical actions must operate on the real foreground window.
    if guard_tabs:
        active=foreground_window(ui)
        from jarvis_desktop_tools import is_jarvis_window
        if is_jarvis_window(active.window_text()):
            raise ValueError('JARVIS is foreground. Select the intended app before sending input.')
        if target_handle and active.handle!=target_handle:
            raise ValueError('Selected window is not foreground. Use semantic tools or focus it first.')
        if target_handle and op in ('click','move','double_click','right_click','drag'):
            rect=active.rectangle()
            points=[(x,y)]+([(end_x,end_y)] if op=='drag' else [])
            if any(type(px) is not int or type(py) is not int or
                   not (rect.left<=px<rect.right and rect.top<=py<rect.bottom) for px,py in points):
                raise ValueError('Coordinates are outside the selected foreground window.')
    # Keep PyAutoGUI's corner fail-safe enabled.
    if op in ('click','move','double_click','right_click','drag'):
        if type(x) is not int or type(y) is not int or not mouse.onScreen(x,y):
            raise ValueError('Use on-screen integer coordinates')
        if op in ('click','double_click','right_click'):
            if guard_tabs and tab_creation_control(ui,x,y):
                raise ValueError('New browser tabs are blocked in Freefall. Use open_url to reuse the current tab.')
            if op=='double_click':mouse.doubleClick(x,y,interval=.10)
            elif op=='right_click':mouse.rightClick(x,y)
            else:mouse.click(x,y)
        elif op=='drag':
            if type(end_x) is not int or type(end_y) is not int or not mouse.onScreen(end_x,end_y):
                raise ValueError('Use on-screen integer drag destination coordinates')
            mouse.moveTo(x,y,duration=.10);mouse.dragTo(end_x,end_y,duration=.35)
        else:
            mouse.moveTo(x,y,duration=.15)
    elif op == 'scroll':
        if type(amount) is not int or not -20 <= amount <= 20:
            raise ValueError('Scroll amount must be between -20 and 20')
        mouse.scroll(amount)
    elif op == 'type':
        if not isinstance(text,str) or len(text)>4000:
            raise ValueError('Provide text up to 4000 characters')
        if text.isascii():mouse.write(text,interval=.001)
        else:type_unicode(text,mouse)
    elif op in ('key','hotkey'):
        keys=normalize_keys(keys)
        if len(keys)==1:
            mouse.press(keys[0])
        else:
            mouse.hotkey(*keys)
    else:
        raise ValueError('Unknown desktop action')
    return {'ok':True}


def _navigate(url, lichess_only=False, target_handle=0):
    """Navigate only when the foreground window belongs to a browser."""
    from ctypes import wintypes as w
    from jarvis_freefall_browser import navigation_url
    url=navigation_url(url)
    mouse,ui=libraries()
    from jarvis_desktop_tools import is_jarvis_window,_BROWSER_TITLE
    try:active=foreground_window(ui)
    except ValueError:active=None
    if not target_handle and (active is None or is_jarvis_window(active.window_text())):
        candidates=[]
        for candidate in ui.Desktop(backend='uia').windows():
            try:
                title=candidate.window_text()
                if candidate.is_visible() and _BROWSER_TITLE.search(title):candidates.append(candidate)
            except Exception:continue
        if len(candidates)==1:target_handle=int(candidates[0].handle)
    if target_handle:
        target=target_window(ui,target_handle)
        if is_jarvis_window(target.window_text()):
            # Preserve the command center. A single new tab provides a usable
            # navigation target when JARVIS owns the selected browser tab.
            import webbrowser
            if not webbrowser.open(url,new=2):raise ValueError('Could not open a browser tab.')
            return {'ok':True,'verified':False,'new_tab':True}
        if active is None or active.handle!=target_handle:
            try:target.set_focus()
            except Exception:pass
        window=foreground_window(ui)
        if window.handle!=target_handle:raise ValueError('Selected browser is not foreground. Focus the intended browser before navigating.')
    else:window=foreground_window(ui)
    if not window:raise ValueError('No active browser window')
    if is_jarvis_window(window.window_text()):
        import webbrowser
        if not webbrowser.open(url,new=2):raise ValueError('Could not open a browser tab.')
        return {'ok':True,'verified':False,'new_tab':True}
    if lichess_only and 'lichess' not in window.window_text().lower():
        raise ValueError('The Lichess tab is no longer active.')
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenProcess.restype=w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)]
    kernel.QueryFullProcessImageNameW.restype=w.BOOL
    kernel.CloseHandle.argtypes=[w.HANDLE];kernel.CloseHandle.restype=w.BOOL
    handle=kernel.OpenProcess(0x1000,False,window.process_id())
    if not handle:raise ValueError('Cannot identify the active window')
    try:
        buffer=ctypes.create_unicode_buffer(32768);size=w.DWORD(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle,0,buffer,ctypes.byref(size)):
            raise ValueError('Cannot identify the active window')
    finally:kernel.CloseHandle(handle)
    if Path(buffer.value).name.lower() not in {
            'chrome.exe','msedge.exe','firefox.exe','brave.exe','vivaldi.exe','opera.exe'}:
        raise ValueError('The active window is not a supported browser. Inspect the desktop first.')
    if foreground_window(ui).handle != window.handle:
        raise ValueError('The foreground window changed during navigation.')
    mouse.hotkey('ctrl','l');type_unicode(url,mouse);mouse.press('enter')
    return {'ok':True,'verified':False}


def _snapshot():
    import base64
    import io
    from PIL import Image
    mouse,_=libraries()
    image=mouse.screenshot().convert('RGB')
    image.thumbnail((768,768),Image.Resampling.LANCZOS)
    data=io.BytesIO();image.save(data,'JPEG',quality=85)
    return {'image':'data:image/jpeg;base64,'+base64.b64encode(data.getvalue()).decode('ascii')}


def _worker(operation, arguments, cancel=None):
    from jarvis_desktop_session import current
    session=current()
    if session is not None:return session.call(operation,arguments,cancel)
    from jarvis_tool_runtime import tool_python
    runtime=tool_python()
    if not runtime.is_file():
        raise ValueError('Install desktop support with python install_jarvis_desktop.py')
    argv=[str(runtime),'-B',str(Path(__file__).resolve()),'--worker']
    payload=json.dumps({'operation':operation,'arguments':arguments})
    if cancel is None:
        result=subprocess.run(argv,input=payload,capture_output=True,text=True,encoding='utf8',timeout=45)
        stdout,stderr,code=result.stdout,result.stderr,result.returncode
    else:
        from jarvis_cancel import run_cancellable
        with tempfile.TemporaryFile() as out,tempfile.TemporaryFile() as err:
            result=run_cancellable(argv,cancel=cancel,input=payload.encode('utf8'),stdout=out,stderr=err,timeout=45)
            out.seek(0);err.seek(0)
            stdout,stderr,code=out.read().decode('utf8'),err.read().decode('utf8','replace'),result.returncode
    if code:
        lines=stderr.strip().splitlines()
        raise ValueError(lines[-1][:300] if lines else 'Desktop worker failed')
    return json.loads(stdout)


def task_session(cancel=None):
    from jarvis_desktop_session import task_session as session
    from jarvis_tool_runtime import tool_python
    runtime=tool_python()
    return session([str(runtime),'-B','-u',str(Path(__file__).resolve()),'--stream-worker'],cancel)


def semantic(operation,arguments,cancel=None):
    return _worker(operation,arguments,cancel)


def _semantic(operation,arguments):
    from jarvis_desktop_semantic import query,read_text,control,windows,wait_for,fill_fields
    _,ui=libraries()
    funcs={'query':query,'read_text':read_text,'control':control,'windows':windows,'wait_for':wait_for,'fill_fields':fill_fields}
    arguments=dict(arguments)
    handle=arguments.pop('window_handle',0)
    resolver=foreground_window
    if not handle and operation!='windows':
        from jarvis_desktop_tools import is_jarvis_window
        def resolver(ui):
            window=foreground_window(ui)
            if is_jarvis_window(window.window_text()):
                raise ValueError('JARVIS is foreground. List windows or browser tabs and select the intended app, or open the requested URL.')
            return window
    if handle:
        if operation=='windows':raise ValueError('Use handle for desktop_windows')
        resolver=lambda ui:target_window(ui,handle)
    result=funcs[operation](ui,resolver,**arguments)
    if handle and isinstance(result,dict):result['target_handle']=handle
    return result


def inspect(state, *, target_handle=0, guard_self=False):
    return _worker('inspect',{'state':str(state),'target_handle':target_handle,'guard_self':guard_self})


def action(**arguments):
    return _worker('action',arguments)


def navigate(url, *, lichess_only=False,target_handle=0):
    return _worker('navigate',{'url':url,'lichess_only':lichess_only,'target_handle':target_handle})


def tabs(title='',window=''):
    return _worker('tabs',{'title':title,'window':window})


def form_field(name,value):
    return _worker('form_field',{'name':name,'value':value})


def snapshot():
    # The JARVIS runtime already has Pillow. Capture in-process to avoid
    # starting the desktop automation environment for every screenshot.
    try:
        from jarvis_freefall_chat import screen_image
        return screen_image(1280)
    except ImportError:
        return _worker('snapshot',{})['image']


def dispatch(request):
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):
        if request['operation']=='inspect':result=_inspect(**request['arguments'])
        elif request['operation']=='action':result=_action(**request['arguments'])
        elif request['operation']=='navigate':result=_navigate(**request['arguments'])
        elif request['operation']=='snapshot':result=_snapshot()
        elif request['operation']=='tabs':result=_tabs(**request['arguments'])
        elif request['operation']=='form_field':result=_form_field(**request['arguments'])
        elif request['operation'] in ('query','read_text','control','windows','wait_for','fill_fields'):
            result=_semantic(request['operation'],request['arguments'])
        else:raise ValueError('Unknown operation')
    return result


if __name__=='__main__':
    if sys.argv[1:]==['--stream-worker']:
        for line in sys.stdin:
            try:response={'ok':True,'result':dispatch(json.loads(line))}
            except Exception as exc:response={'ok':False,'error':type(exc).__name__+': '+str(exc)[:300]}
            print(json.dumps(response,ensure_ascii=True),flush=True)
        raise SystemExit(0)
    try:
        if sys.argv[1:]!=['--worker']:raise ValueError('Expected --worker')
        result=dispatch(json.load(sys.stdin))
        print(json.dumps(result,ensure_ascii=True))
    except Exception as exc:
        print(type(exc).__name__+': '+str(exc)[:300],file=sys.stderr);raise SystemExit(2)
