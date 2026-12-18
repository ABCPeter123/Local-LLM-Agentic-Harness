"""Optional Windows desktop control. Install with install_jarvis_desktop.py."""
import json
import os
from pathlib import Path
import time
import ctypes
import subprocess
import sys

KEYS = {'enter','tab','esc','escape','backspace','delete','space','up','down','left','right',
        'home','end','pageup','pagedown','ctrl','shift','alt','win','f1','f2','f3','f4',
        'f5','f6','f7','f8','f9','f10','f11','f12',*'abcdefghijklmnopqrstuvwxyz0123456789'}


def libraries():
    if os.name != 'nt':
        raise ValueError('Desktop control currently requires Windows')
    try:
        import pyautogui
        import pywinauto
        return pyautogui, pywinauto
    except ImportError:
        raise ValueError('Install desktop support with python install_jarvis_desktop.py') from None


def _inspect(state):
    mouse, ui = libraries()
    window = ui.Desktop(backend='uia').active()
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

def _action(op, x=None, y=None, text=None, keys=None, amount=None):
    mouse,_ = libraries()
    # Keep PyAutoGUI's corner fail-safe enabled.
    if op in ('click','move'):
        if type(x) is not int or type(y) is not int or not mouse.onScreen(x,y):
            raise ValueError('Use on-screen integer coordinates')
        if op == 'click':
            mouse.click(x,y)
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
        if not isinstance(keys,list) or not 1<=len(keys)<=4 or any(k not in KEYS for k in keys):
            raise ValueError('Use supported key names')
        if len(keys)==1:
            mouse.press(keys[0])
        else:
            mouse.hotkey(*keys)
    else:
        raise ValueError('Unknown desktop action')
    return {'ok':True}


def _worker(operation, arguments):
    from jarvis_tool_runtime import tool_python
    runtime=tool_python()
    if not runtime.is_file():
        raise ValueError('Install desktop support with python install_jarvis_desktop.py')
    result=subprocess.run([str(runtime),str(Path(__file__).resolve()),'--worker'],
        input=json.dumps({'operation':operation,'arguments':arguments}),capture_output=True,
        text=True,encoding='utf8',timeout=45)
    if result.returncode:raise ValueError(result.stderr.strip()[:300] or 'Desktop worker failed')
    return json.loads(result.stdout)


def inspect(state):
    return _worker('inspect',{'state':str(state)})


def action(**arguments):
    return _worker('action',arguments)


if __name__=='__main__':
    try:
        if sys.argv[1:]!=['--worker']:raise ValueError('Expected --worker')
        request=json.load(sys.stdin)
        if request['operation']=='inspect':result=_inspect(**request['arguments'])
        elif request['operation']=='action':result=_action(**request['arguments'])
        else:raise ValueError('Unknown operation')
        print(json.dumps(result,ensure_ascii=True))
    except Exception as exc:
        print(str(exc)[:300],file=sys.stderr);raise SystemExit(2)
