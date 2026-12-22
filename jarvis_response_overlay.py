"""A response-only desktop window for JARVIS."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading


class ResponseOverlay:
    def __init__(self, hub):
        self.hub = hub
        self.lock = threading.Lock()
        self.process = None
        self.messages = None
        self.closed = False

    def _send(self, data):
        with self.lock:
            if self.closed:return
            if not self.process or self.process.poll() is not None:
                script = Path(__file__).resolve()
                state = self.hub.freefall.state / 'overlay.json'
                state.parent.mkdir(parents=True, exist_ok=True)
                flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                try:
                    proc = subprocess.Popen([sys.executable, '-B', '-u', str(script), '--window', str(state)],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, encoding='utf8', creationflags=flags)
                except OSError:return
                messages = queue.Queue()
                self.process, self.messages = proc, messages
                threading.Thread(target=self._write, args=(proc,messages), daemon=True).start()
                threading.Thread(target=self._read, args=(proc,), daemon=True).start()
            self.messages.put(data)

    @staticmethod
    def _write(proc, messages):
        try:
            while True:
                row = messages.get()
                proc.stdin.write(json.dumps(row, ensure_ascii=True) + '\n')
                proc.stdin.flush()
                if row.get('kind') == 'close':return
        except (OSError, ValueError):pass
        finally:
            try:proc.stdin.close()
            except OSError:pass

    def _read(self, proc):
        try:
            for line in proc.stdout:
                try:row=json.loads(line)
                except ValueError:continue
                if row.get('kind')=='decision' and type(row.get('allowed')) is bool:
                    try:self.hub.decide_external(row.get('id'),row['allowed'])
                    except ValueError:pass
                elif row.get('kind')=='voice':
                    answer=self.hub.freefall_control('voice on' if row.get('enabled') else 'voice off')
                    if answer:self.hub.present_control(answer)
                elif row.get('kind')=='quit':self.hub.shutdown()
        except (OSError, ValueError):pass
        finally:proc.stdout.close()

    def publish(self, text):
        if text:self._send({'kind':'response','text':str(text)[:100000],
                            'voice':bool(self.hub.speak_replies)})

    def confirm(self, request):
        self._send({'kind':'confirm','request':request,'voice':bool(self.hub.speak_replies)})

    def clear_confirm(self, ident):
        self._send({'kind':'clear_confirm','id':ident})

    def close(self):
        with self.lock:
            self.closed=True
            proc=self.process
            if self.messages:self.messages.put({'kind':'close'})
        if proc:
            try:proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()


def window(state_path):
    import tkinter as tk
    from tkinter import ttk,messagebox

    root=tk.Tk()
    root.withdraw()
    root.title('JARVIS')
    root.overrideredirect(True)
    root.attributes('-topmost',True)
    root.configure(bg='#161b23')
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
    except (OSError, ValueError):position=''
    width,height=470,300
    if not position:
        position=f'+{max(0,root.winfo_screenwidth()-width-24)}+{max(0,root.winfo_screenheight()-height-70)}'
    try:root.geometry(f'{width}x{height}{position}')
    except tk.TclError:root.geometry(f'{width}x{height}+24+24')
    header=tk.Frame(root,bg='#202936');header.pack(fill='x')
    title=tk.Label(header,text='JARVIS',fg='#f6a34c',bg='#202936',font=('Segoe UI',11,'bold'),padx=12,pady=8)
    title.pack(side='left')
    voice_on=False
    pending=None
    def send(row):
        print(json.dumps(row,ensure_ascii=True),flush=True)
    def hide():
        if pending:decision(False)
        root.withdraw()
    close=tk.Button(header,text='×',command=hide,bg='#202936',fg='#e3e8ef',relief='flat',
                    font=('Segoe UI',14),activebackground='#303c4c',takefocus=False)
    close.pack(side='right',padx=5)
    def toggle_voice():send({'kind':'voice','enabled':not voice_on})
    voice=tk.Button(header,text='Voice off',command=toggle_voice,bg='#202936',fg='#c6d0dc',
                    relief='flat',activebackground='#303c4c',takefocus=False)
    voice.pack(side='right')
    menu=tk.Menu(root,tearoff=False)
    def quit_jarvis():
        if messagebox.askyesno('JARVIS','Quit JARVIS?',parent=root):send({'kind':'quit'})
    menu.add_command(label='Quit JARVIS',command=quit_jarvis)
    def show_menu(event):menu.tk_popup(event.x_root,event.y_root)
    header.bind('<Button-3>',show_menu);title.bind('<Button-3>',show_menu)
    drag={}
    def begin(event):drag.update(x=event.x_root-root.winfo_x(),y=event.y_root-root.winfo_y())
    def move(event):
        if drag:root.geometry(f'+{event.x_root-drag["x"]}+{event.y_root-drag["y"]}')
    def save(event=None):
        try:state_path.write_text(json.dumps({'position':f'{root.winfo_x():+d}{root.winfo_y():+d}'}),encoding='utf8')
        except OSError:pass
        drag.clear()
    for widget in (header,title):
        widget.bind('<ButtonPress-1>',begin);widget.bind('<B1-Motion>',move);widget.bind('<ButtonRelease-1>',save)
    body=tk.Frame(root,bg='#161b23');body.pack(fill='both',expand=True,padx=10,pady=10)
    scroll=ttk.Scrollbar(body);scroll.pack(side='right',fill='y')
    content=tk.Text(body,wrap='word',bg='#161b23',fg='#e4e9f0',insertbackground='#e4e9f0',
                    relief='flat',font=('Segoe UI',11),padx=5,pady=4,yscrollcommand=scroll.set)
    content.pack(side='left',fill='both',expand=True);scroll.config(command=content.yview)
    actions=tk.Frame(root,bg='#202936')
    def display(text):
        content.config(state='normal');content.delete('1.0','end');content.insert('1.0',text)
        content.config(state='disabled');content.yview_moveto(0)
        root.deiconify();root.attributes('-topmost',True)
    def decision(allowed):
        nonlocal pending
        if pending:send({'kind':'decision','id':pending,'allowed':allowed})
        pending=None;actions.pack_forget()
    tk.Button(actions,text='Approve',command=lambda:decision(True)).pack(side='right',padx=6,pady=5)
    tk.Button(actions,text='Deny',command=lambda:decision(False)).pack(side='right',padx=6,pady=5)
    incoming=queue.Queue()
    def read():
        try:
            for line in sys.stdin:
                try:incoming.put(json.loads(line))
                except ValueError:continue
        finally:incoming.put({'kind':'close'})
    threading.Thread(target=read,daemon=True).start()
    def poll():
        nonlocal voice_on,pending
        try:
            while True:
                row=incoming.get_nowait();kind=row.get('kind')
                if kind=='close':root.destroy();return
                if 'voice' in row:
                    voice_on=bool(row['voice']);voice.config(text='Voice on' if voice_on else 'Voice off')
                if kind=='response':
                    pending=None;actions.pack_forget();display(row.get('text',''))
                elif kind=='confirm':
                    req=row['request'];pending=req['id'];details=req.get('arguments',{})
                    display('Approval required\n\n'+str(details.get('action',''))+'\n'+str(details.get('reason','')))
                    actions.pack(fill='x',side='bottom')
                elif kind=='clear_confirm' and pending==row.get('id'):
                    pending=None;actions.pack_forget()
        except queue.Empty:pass
        root.after(40,poll)
    root.bind('<Escape>',lambda e:hide())
    root.after(40,poll)
    root.mainloop()


if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--window':
    window(sys.argv[2])
