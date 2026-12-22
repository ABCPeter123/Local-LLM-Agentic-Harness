"""Floating response window and controls for JARVIS and Freefall."""
import json
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time


def window(state_path):
    import tkinter as tk
    from tkinter import messagebox

    root=tk.Tk()
    root.withdraw()
    root.title('JARVIS')
    root.overrideredirect(True)
    root.attributes('-topmost',True)
    try:root.attributes('-alpha',.95)
    except tk.TclError:pass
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
    try:position=json.loads(state_path.read_text(encoding='utf8')).get('position','')
    except (OSError,ValueError):position=''
    width,height=550,330
    if not position:
        position=f'+{max(0,root.winfo_screenwidth()-width-24)}+{max(0,root.winfo_screenheight()-height-70)}'
    try:root.geometry(f'{width}x{height}{position}')
    except tk.TclError:root.geometry(f'{width}x{height}+24+24')

    state={'freefall':False,'voice':False,'mic_muted':False,'listening':False,'busy':False}
    accent=[246,163,76]
    target=(246,163,76)
    transition_start=0.
    origin=accent[:]
    level=0.
    pending=None
    bg='#161b23'
    panel='#202936'
    fg='#e4e9f0'
    root.configure(bg=bg)
    border=tk.Frame(root,bg='#f6a34c',padx=1,pady=1)
    border.pack(fill='both',expand=True)
    inner=tk.Frame(border,bg=bg)
    inner.pack(fill='both',expand=True)
    header=tk.Frame(inner,bg=panel)
    header.pack(fill='x')
    title=tk.Label(header,text='JARVIS',fg='#f6a34c',bg=panel,
                   font=('Segoe UI',11,'bold'),padx=10,pady=8)
    title.pack(side='left')

    def send(row):
        print(json.dumps(row,ensure_ascii=True),flush=True)
    def hide():
        if pending:decision(False)
        root.withdraw()
    def toggle_mode():send({'kind':'mode','enabled':not state['freefall']})
    def toggle_voice():send({'kind':'voice','enabled':not state['voice']})
    def toggle_mic():send({'kind':'mic','muted':not state['mic_muted']})
    def button(text,command):
        widget=tk.Button(header,text=text,command=command,bg=panel,fg='#c6d0dc',
                         activebackground='#303c4c',activeforeground=fg,
                         relief='flat',takefocus=False,font=('Segoe UI',9),padx=5)
        widget.pack(side='left',padx=2)
        return widget
    mode=button('Freefall off',toggle_mode)
    voice=button('Voice off',toggle_voice)
    mic=button('Mic on',toggle_mic)
    close=tk.Button(header,text='×',command=hide,bg=panel,fg=fg,relief='flat',
                    font=('Segoe UI',14),activebackground='#303c4c',takefocus=False)
    close.pack(side='right',padx=5)
    menu=tk.Menu(root,tearoff=False)
    def quit_jarvis():
        if messagebox.askyesno('JARVIS','Quit JARVIS?',parent=root):send({'kind':'quit'})
    menu.add_command(label='Quit JARVIS',command=quit_jarvis)
    def show_menu(event):menu.tk_popup(event.x_root,event.y_root)
    header.bind('<Button-3>',show_menu)
    title.bind('<Button-3>',show_menu)
    drag={}
    def begin(event):drag.update(x=event.x_root-root.winfo_x(),y=event.y_root-root.winfo_y())
    def move(event):
        if drag:root.geometry(f'{event.x_root-drag["x"]:+d}{event.y_root-drag["y"]:+d}')
    def save(event=None):
        try:state_path.write_text(json.dumps({'position':f'{root.winfo_x():+d}{root.winfo_y():+d}'}),encoding='utf8')
        except OSError:pass
        drag.clear()
    for widget in (header,title):
        widget.bind('<ButtonPress-1>',begin)
        widget.bind('<B1-Motion>',move)
        widget.bind('<ButtonRelease-1>',save)

    statusbar=tk.Frame(inner,bg=bg)
    statusbar.pack(fill='x',padx=13,pady=(7,0))
    status=tk.Label(statusbar,text='Wake word',bg=bg,fg='#aab6c5',font=('Segoe UI',9))
    status.pack(side='left')
    meter=tk.Canvas(statusbar,width=78,height=18,bg=bg,highlightthickness=0)
    meter.pack(side='right')
    body=tk.Frame(inner,bg=bg)
    body.pack(fill='both',expand=True,padx=12,pady=8)
    scroll=tk.Scrollbar(body)
    scroll.pack(side='right',fill='y')
    content=tk.Text(body,wrap='word',bg=bg,fg=fg,insertbackground=fg,relief='flat',
                    font=('Segoe UI',11),padx=5,pady=4,yscrollcommand=scroll.set)
    content.pack(side='left',fill='both',expand=True)
    scroll.config(command=content.yview)
    actions=tk.Frame(inner,bg=panel)
    def display(text):
        content.config(state='normal')
        content.delete('1.0','end')
        content.insert('1.0',text)
        content.config(state='disabled')
        content.yview_moveto(0)
        root.deiconify()
        root.attributes('-topmost',True)
    def decision(allowed):
        nonlocal pending
        if pending:send({'kind':'decision','id':pending,'allowed':allowed})
        pending=None
        actions.pack_forget()
    tk.Button(actions,text='Approve',command=lambda:decision(True)).pack(side='right',padx=6,pady=5)
    tk.Button(actions,text='Deny',command=lambda:decision(False)).pack(side='right',padx=6,pady=5)

    def update_state(row):
        nonlocal target,origin,transition_start
        for key in state:
            if key in row:state[key]=bool(row[key])
        new_target=(76,164,255) if state['freefall'] else (246,163,76)
        if new_target!=target:
            origin=accent[:]
            target=new_target
            transition_start=time.monotonic()
        mode.config(text='Freefall on' if state['freefall'] else 'Freefall off')
        voice.config(text='Voice on' if state['voice'] else 'Voice off')
        mic.config(text='Mic off' if state['mic_muted'] else 'Mic on')
        label=('Conversation' if state['freefall'] else 'Wake word')
        label+=('  •  Mic muted' if state['mic_muted'] else '  •  Working' if state['busy']
                else '  •  Listening' if state['listening'] else '  •  Starting')
        status.config(text=label)
        title.config(text='JARVIS  /  FREEFALL' if state['freefall'] else 'JARVIS')

    incoming=queue.Queue()
    def read():
        try:
            for line in sys.stdin:
                try:incoming.put(json.loads(line))
                except ValueError:continue
        finally:incoming.put({'kind':'close'})
    threading.Thread(target=read,daemon=True).start()
    def poll():
        nonlocal pending,level,accent
        try:
            while True:
                row=incoming.get_nowait()
                kind=row.get('kind')
                if kind=='close':root.destroy();return
                if kind=='level':
                    level=max(0.,min(1.,float(row.get('level',0))))
                else:update_state(row)
                if kind=='response':
                    pending=None
                    actions.pack_forget()
                    display(row.get('text',''))
                elif kind=='confirm':
                    req=row['request']
                    pending=req['id']
                    details=req.get('arguments',{})
                    display('Approval required\n\n'+str(details.get('action',''))+'\n'+str(details.get('reason','')))
                    actions.pack(fill='x',side='bottom')
                elif kind=='clear_confirm' and pending==row.get('id'):
                    pending=None
                    actions.pack_forget()
        except queue.Empty:pass
        now=time.monotonic()
        t=min(1.,max(0.,(now-transition_start)/.42)) if transition_start else 1.
        t=t*t*(3-2*t)
        accent=[round(a+(b-a)*t) for a,b in zip(origin,target)]
        color='#%02x%02x%02x'%tuple(accent)
        border.config(bg=color)
        title.config(fg=color)
        meter.delete('all')
        for i in range(12):
            active=state['listening'] and not state['mic_muted']
            wave=(.25+.75*abs(math.sin(now*5+i*.65))) if active else .15
            amplitude=max(wave*.45,level*wave) if active else .15
            h=3+13*amplitude
            meter.create_rectangle(i*6+1,9-h/2,i*6+4,9+h/2,fill=color,outline='')
        level*=.90
        root.after(40,poll)
    root.bind('<Escape>',lambda event:hide())
    root.after(40,poll)
    root.mainloop()
