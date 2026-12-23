"""A borderless, transparent text overlay for an active Freefall session."""
import json
import os
from pathlib import Path
import queue
import sys
import threading


def window(state_path):
    import tkinter as tk

    root=tk.Tk()
    root.withdraw()
    root.title('Freefall response')
    root.overrideredirect(True)
    root.attributes('-topmost',True)
    key='#010203'
    transparent=False
    if os.name=='nt':
        try:
            root.attributes('-transparentcolor',key)
            transparent=True
        except tk.TclError:pass
    background=key if transparent else '#182433'
    root.configure(bg=background)
    if os.name=='nt':
        try:
            import ctypes
            from ctypes import wintypes
            root.update_idletasks()
            user=ctypes.windll.user32
            user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
            user.GetAncestor.restype=wintypes.HWND
            hwnd=user.GetAncestor(root.winfo_id(),2)
            user.GetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int]
            user.SetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int,ctypes.c_long]
            style=user.GetWindowLongW(hwnd,-20)
            user.SetWindowLongW(hwnd,-20,style | 0x08000000 | 0x00000080)
            user.SetWindowDisplayAffinity.argtypes=[wintypes.HWND,wintypes.DWORD]
            user.SetWindowDisplayAffinity(hwnd,0x11)
        except (AttributeError,OSError,ValueError):pass

    state_path=Path(state_path)
    try:position=json.loads(state_path.read_text(encoding='utf8')).get('position')
    except (OSError,ValueError,AttributeError):position=None
    state={'freefall':False,'voice':False,'mic_muted':False,'busy':False}
    pending=None
    response=''
    activation_id=0
    activating=False
    queued_response=None
    drag={}
    canvas=tk.Canvas(root,bg=background,highlightthickness=0,bd=0)
    canvas.pack(fill='both',expand=True)
    if not transparent:
        try:root.attributes('-alpha',.94)
        except tk.TclError:pass

    def send(row):
        print(json.dumps(row,ensure_ascii=True),flush=True)

    def decide(allowed):
        nonlocal pending
        if pending:
            send({'kind':'decision','id':pending,'allowed':allowed})
            pending=None

    def copy_text():
        root.clipboard_clear()
        root.clipboard_append(response)

    menu=tk.Menu(root,tearoff=False)
    def menu_at(event):
        menu.delete(0,'end')
        if pending:
            menu.add_command(label='Approve action',command=lambda:decide(True))
            menu.add_command(label='Deny action',command=lambda:decide(False))
            menu.add_separator()
        menu.add_command(label='Turn voice off' if state['voice'] else 'Turn voice on',
                         command=lambda:send({'kind':'voice','enabled':not state['voice']}))
        menu.add_command(label='Unmute microphone' if state['mic_muted'] else 'Mute microphone',
                         command=lambda:send({'kind':'mic','muted':not state['mic_muted']}))
        menu.add_command(label='Copy response',command=copy_text)
        if state['busy']:menu.add_command(label='Stop task',command=lambda:send({'kind':'stop'}))
        menu.add_separator()
        menu.add_command(label='Turn Freefall off',command=lambda:send({'kind':'mode','enabled':False}))
        try:menu.tk_popup(event.x_root,event.y_root)
        finally:menu.grab_release()

    def begin(event):
        drag.update(x=event.x_root-root.winfo_x(),y=event.y_root-root.winfo_y())

    def move(event):
        nonlocal position
        if not drag:return
        x=max(0,min(root.winfo_screenwidth()-root.winfo_width(),event.x_root-drag['x']))
        y=max(0,min(root.winfo_screenheight()-root.winfo_height(),event.y_root-drag['y']))
        position=(x,y)
        root.geometry(f'+{x}+{y}')

    def save(event=None):
        if position:
            try:
                state_path.parent.mkdir(parents=True,exist_ok=True)
                state_path.write_text(json.dumps({'position':position}),encoding='utf8')
            except OSError:pass
        drag.clear()

    canvas.bind('<ButtonPress-1>',begin)
    canvas.bind('<B1-Motion>',move)
    canvas.bind('<ButtonRelease-1>',save)
    canvas.bind('<Button-3>',menu_at)
    canvas.bind('<MouseWheel>',lambda e:canvas.yview_scroll(-int(e.delta/120),'units'))

    def display(text, *, activation=False):
        nonlocal response
        response=text
        canvas.delete('all')
        pad=7
        wrap=max(200,min(570,int(root.winfo_screenwidth()*.55)))
        font=('Segoe UI',15)
        # A small shadow keeps the text readable over light and dark windows.
        for dx,dy in ((-1,0),(1,0),(0,-1),(0,1),(1,2)):
            canvas.create_text(pad+dx,pad+dy,text=text,anchor='nw',width=wrap,
                               font=font,fill='#16283a')
        canvas.create_text(pad,pad,text=text,anchor='nw',width=wrap,
                           font=font,fill='#e6f3ff' if transparent else '#ffffff')
        bounds=canvas.bbox('all') or (0,0,220,30)
        width=max(80,min(wrap+2*pad,bounds[2]+pad))
        full_height=max(32,bounds[3]+pad)+(32 if activation else 0)
        height=min(full_height,max(100,min(550,int(root.winfo_screenheight()*.55))))
        canvas.configure(width=width,height=height,scrollregion=(0,0,width,full_height))
        canvas.yview_moveto(0)
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        if isinstance(position,(tuple,list)) and len(position)==2:
            try:x,y=map(int,position)
            except (TypeError,ValueError):x,y=sw-width-32,sh-height-90
        else:x,y=sw-width-32,sh-height-90
        x=max(0,min(sw-width,x));y=max(0,min(sh-height,y))
        root.geometry(f'{width}x{height}+{x}+{y}')
        root.deiconify()
        root.attributes('-topmost',True)

    def mode_animation(ident,step=0):
        nonlocal activating,queued_response
        if not state['freefall'] or ident!=activation_id:return
        canvas.delete('mode_accent')
        width=max(1,canvas.winfo_width())
        progress=min(1.,step/42)
        y=max(12,canvas.winfo_height()-16)
        import math
        # Expanding blue rings and a wave make activation visible on the
        # desktop even when the browser command center is minimized.
        for offset in (0, .33, .66):
            phase=(progress*2+offset)%1
            radius=2+10*phase
            canvas.create_oval(18-radius,y-radius,18+radius,y+radius,
                outline='#%02x%02xff'%(int(40+40*(1-phase)),int(120+70*(1-phase))),
                width=2,tags='mode_accent')
        points=[]
        for x in range(36,max(37,width-7),3):
            amplitude=7*math.sin(math.pi*progress)
            points.extend((x,y+amplitude*math.sin(x*.075-progress*math.tau*3)))
        if len(points)>=4:
            canvas.create_line(*points,fill='#245cae',width=4,smooth=True,tags='mode_accent')
            canvas.create_line(*points,fill='#79c4ff',width=2,smooth=True,tags='mode_accent')
        if step<42:root.after(25,lambda:mode_animation(ident,step+1))
        else:
            activating=False
            text,queued_response=queued_response,None
            display(text if text is not None else response)
            send({'kind':'animation_finished'})

    incoming=queue.Queue()
    def read():
        try:
            for line in sys.stdin:
                try:incoming.put(json.loads(line))
                except ValueError:continue
        finally:incoming.put({'kind':'close'})
    threading.Thread(target=read,daemon=True).start()

    def poll():
        nonlocal pending,activation_id,activating,queued_response
        try:
            while True:
                row=incoming.get_nowait()
                kind=row.get('kind')
                if kind=='close':root.destroy();return
                for key in state:
                    if key in row:state[key]=bool(row[key])
                if kind=='hide' or not state['freefall']:
                    pending=None;activation_id+=1;activating=False;queued_response=None
                    root.withdraw()
                elif kind=='mode_on':
                    activation_id+=1;activating=True;queued_response=None
                    display('Jarvis is in Freefall mode.'+(' Microphone is muted.' if state['mic_muted'] else ' Conversation is active.'),activation=True)
                    ident=activation_id
                    root.after(40,lambda ident=ident:mode_animation(ident))
                elif kind=='response':
                    pending=None
                    text=str(row.get('text',''))
                    if activating:queued_response=text
                    else:display(text)
                elif kind=='confirm':
                    activation_id+=1;activating=False;queued_response=None
                    request=row['request'];pending=request['id']
                    details=request.get('arguments',{})
                    display('Approval required\n\n'+str(details.get('action',''))+'\n'+
                            str(details.get('reason',''))+'\n\nSay yes or no, or right-click to decide.')
                elif kind=='clear_confirm' and pending==row.get('id'):
                    pending=None
                    root.withdraw()
        except queue.Empty:pass
        root.after(30,poll)
    root.after(30,poll)
    root.after(0,lambda:send({'kind':'ready'}))
    root.mainloop()
