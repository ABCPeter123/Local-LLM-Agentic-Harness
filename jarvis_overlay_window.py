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
    root.title('JARVIS floating replies')
    root.overrideredirect(True)
    root.attributes('-topmost',True)
    key='#010203'
    transparent=False
    hwnd=None
    if os.name=='nt':
        try:
            root.attributes('-transparentcolor',key)
            transparent=True
        except tk.TclError:pass
    background=key if transparent else '#182433'
    root.configure(bg=background)
    try:root.attributes('-alpha',.92)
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
            user.SetWindowLongW(hwnd,-20,(style & ~0x08000000) | 0x00000080)
        except (AttributeError,OSError,ValueError):pass

    state_path=Path(state_path)
    try:position=json.loads(state_path.read_text(encoding='utf8')).get('position')
    except (OSError,ValueError,AttributeError):position=None
    state={'freefall':False,'voice':False,'mic_muted':False,'busy':False}
    pending=None
    response=''
    has_reply=False
    speed=None
    speed_estimated=True
    activation_id=0
    activating=False
    queued_response=None
    drag={}
    scroll_offset=0
    activation_display=False
    dismissed=False
    content_height=visible_height=0
    canvas=tk.Canvas(root,bg=background,highlightthickness=0,bd=0)
    canvas.pack(fill='both',expand=True)
    if not transparent:
        try:root.attributes('-alpha',.94)
        except tk.TclError:pass

    def send(row):
        print(json.dumps(row,ensure_ascii=True),flush=True)

    def send_prompt():
        text=prompt.get().strip()
        if not text or text=='Message Jarvis':return
        send({'kind':'prompt','text':text[:12000]})
        prompt.delete(0,'end')

    prompt=tk.Entry(root,relief='flat',bd=0,bg='#172b3b',fg='#f4f8ff',
                    insertbackground='#f4f8ff',font=('Segoe UI',11),
                    highlightthickness=1,highlightbackground='#36516a',highlightcolor='#63b8ff')
    prompt.insert(0,'Message Jarvis')
    prompt.bind('<FocusIn>',lambda _event:prompt.delete(0,'end') if prompt.get()=='Message Jarvis' else None)
    prompt.bind('<Return>',lambda _event:send_prompt())
    prompt_button=tk.Button(root,text='Send',command=send_prompt,relief='flat',bd=0,
                            bg='#183951',fg='#c9e9ff',activebackground='#245b82',
                            activeforeground='#ffffff',font=('Segoe UI Semibold',10),cursor='hand2')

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
        if state['freefall']:
            menu.add_command(label='Turn Freefall off',command=lambda:send({'kind':'mode','enabled':False}))
        menu.add_command(label='Hide reply',command=hide)
        try:menu.tk_popup(event.x_root,event.y_root)
        finally:menu.grab_release()

    def begin(event):
        if 'stop_task' in canvas.gettags('current'):
            send({'kind':'stop'})
            return 'break'
        if 'close' in canvas.gettags('current'):
            hide()
            return 'break'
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

    def hide():
        nonlocal activation_id,activating,queued_response,dismissed
        activation_id+=1;activating=False;queued_response=None
        dismissed=True
        root.withdraw()

    def scroll(event):
        nonlocal scroll_offset
        scroll_offset=max(0,min(max(0,content_height-visible_height),scroll_offset-int(event.delta/120)*45))
        draw()

    canvas.bind('<MouseWheel>',scroll)

    def display(text, *, activation=False):
        nonlocal response,activation_display
        response=text
        activation_display=activation
        draw()

    def draw():
        nonlocal content_height,visible_height,scroll_offset
        canvas.delete('all')
        pad=15
        width=max(220,min(480,int(root.winfo_screenwidth()*.48)))
        font=('Segoe UI',14)
        measure=canvas.create_text(pad,0,text=response or ' ',anchor='nw',width=width-2*pad,font=font)
        bounds=canvas.bbox(measure) or (0,0,0,24)
        content_height=max(24,bounds[3])
        canvas.delete(measure)
        visible_height=min(content_height,max(80,min(380,int(root.winfo_screenheight()*.45))))
        scroll_offset=max(0,min(scroll_offset,content_height-visible_height))
        height=40+visible_height+pad+42+(28 if activation_display else 0)+(22 if content_height>visible_height else 0)
        accent='#63b8ff' if state['freefall'] else '#ffb34d'
        panel='#102538' if state['freefall'] else '#292015'
        # The keyed corners remain clear while the panel and text stay readable.
        r=12
        canvas.create_polygon(r,1,width-r,1,width-1,1,width-1,r,width-1,height-r,
            width-1,height-1,width-r,height-1,r,height-1,1,height-1,1,height-r,1,r,1,1,
            smooth=True,fill=panel,outline=accent,width=1)
        canvas.create_text(pad,40-scroll_offset,text=response,anchor='nw',width=width-2*pad,
                           font=font,fill='#f4f8ff')
        if content_height>visible_height:
            canvas.create_rectangle(5,40+visible_height,width-5,height-3,fill=panel,outline=panel)
        # Cover text when scrolled beneath the fixed header.
        canvas.create_rectangle(5,5,width-5,36,fill=panel,outline=panel)
        canvas.create_text(pad,19,text='JARVIS',anchor='w',font=('Segoe UI Semibold',10),fill=accent)
        if isinstance(speed,(int,float)) and speed>0:
            label=('~' if speed_estimated else '')+f'{speed:.1f} t/s'
            canvas.create_text(width-(102 if state['busy'] else 42),19,text=label,anchor='e',font=('Segoe UI',10),fill=accent)
        if state['busy']:
            canvas.create_rectangle(width-96,8,width-39,32,fill='#592d38',outline='#d36b75',tags='stop_task')
            canvas.create_text(width-67,20,text='Stop',font=('Segoe UI Semibold',10),fill='#ffdde0',tags='stop_task')
        canvas.create_rectangle(width-36,5,width-5,35,fill=panel,outline=panel,tags='close')
        canvas.create_text(width-20,19,text='×',font=('Segoe UI',16),fill='#e3edf7',tags='close')
        canvas.create_line(pad,35,width-pad,35,fill=accent,width=1)
        prompt_y=40+visible_height+7
        prompt.place(x=pad,y=prompt_y,width=width-2*pad-64,height=32)
        prompt_button.place(x=width-pad-56,y=prompt_y,width=56,height=32)
        if content_height>visible_height:
            canvas.create_text(width-pad,height-pad,text='Scroll for more',anchor='e',
                               font=('Segoe UI',9),fill=accent)
        canvas.configure(width=width,height=height)
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        if isinstance(position,(tuple,list)) and len(position)==2:
            try:x,y=map(int,position)
            except (TypeError,ValueError):x,y=sw-width-32,sh-height-90
        else:x,y=sw-width-32,sh-height-90
        x=max(0,min(sw-width,x));y=max(0,min(sh-height,y))
        root.geometry(f'{width}x{height}+{x}+{y}')
        if not root.winfo_viewable():
            previous=None
            if os.name=='nt':
                try:previous=ctypes.windll.user32.GetForegroundWindow()
                except (AttributeError,OSError):pass
            root.deiconify()
            root.attributes('-topmost',True)
            if previous and previous!=hwnd:
                try:ctypes.windll.user32.SetForegroundWindow(previous)
                except (AttributeError,OSError,NameError):pass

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
        nonlocal pending,activation_id,activating,queued_response,dismissed,scroll_offset,has_reply,speed,speed_estimated
        try:
            while True:
                row=incoming.get_nowait()
                kind=row.get('kind')
                if kind=='close':root.destroy();return
                for key in state:
                    if key in row:state[key]=bool(row[key])
                if kind=='begin_reply':
                    dismissed=False;scroll_offset=0;has_reply=False;speed=None
                elif kind=='state':
                    if not dismissed and root.winfo_viewable() and not activating:draw()
                elif kind=='activity':
                    if dismissed or pending:continue
                    speed=row.get('decode_tps');speed_estimated=bool(row.get('estimated',True))
                    if not activating:
                        if not has_reply:display(str(row.get('stage') or 'Working'))
                        else:draw()
                elif kind=='hide':
                    pending=None;activation_id+=1;activating=False;queued_response=None
                    root.withdraw()
                elif kind=='mode_off':
                    activation_id+=1;activating=False;queued_response=None
                    if activation_display:hide()
                    elif response:display(response)
                elif kind=='mode_on':
                    dismissed=False;has_reply=False;speed=None
                    activation_id+=1;activating=True;queued_response=None
                    display('Jarvis is in Freefall mode.'+(' Microphone is muted.' if state['mic_muted'] else ' Conversation is active.'),activation=True)
                    ident=activation_id
                    root.after(40,lambda ident=ident:mode_animation(ident))
                elif kind=='response':
                    pending=None
                    if dismissed:continue
                    has_reply=True
                    text=str(row.get('text',''))
                    if activating:queued_response=text
                    else:display(text)
                elif kind=='confirm':
                    dismissed=False
                    activation_id+=1;activating=False;queued_response=None
                    request=row['request'];pending=request['id']
                    details=request.get('arguments',{})
                    display('Approval required\n\n'+str(details.get('action',''))+'\n'+
                            str(details.get('reason',''))+'\n\nSay yes or no, or right-click to decide.')
                elif kind=='clear_confirm' and pending==row.get('id'):
                    pending=None
                    root.withdraw()
                elif kind=='probe':
                    # Used by the desktop integration test to check the real Tk window.
                    def report(expected=row.get('expected')):
                        send({'kind':'probe','mapped':bool(root.winfo_viewable()),
                              'items':len(canvas.find_all()),'freefall':state['freefall'],
                              'matches':response==expected,'speed':speed,
                              'prompt_ready':bool(prompt.winfo_ismapped() and prompt_button.winfo_ismapped())})
                    root.after(100,report)
        except queue.Empty:pass
        root.after(30,poll)
    root.after(30,poll)
    root.after(0,lambda:send({'kind':'ready'}))
    root.mainloop()
