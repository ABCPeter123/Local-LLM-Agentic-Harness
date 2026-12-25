"""A response-only desktop window for JARVIS."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading


class ResponseOverlay:
    def __init__(self, hub, state=None):
        self.hub = hub
        self.state = Path(state) if state is not None else hub.freefall.state
        self.lock = threading.RLock()
        self.process = None
        self.messages = None
        self.closed = False
        self.active = False
        self.ready = False

    def _send(self, data, *, create=False):
        with self.lock:
            if self.closed:return
            if not self.process or self.process.poll() is not None:
                if not create:return
                script = Path(__file__).resolve()
                state = self.state / 'freefall-text-position.json'
                flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                try:
                    state.parent.mkdir(parents=True, exist_ok=True)
                    with (state.parent/'overlay-errors.log').open('a',encoding='utf8') as errors:
                        proc = subprocess.Popen([sys.executable, '-B', '-u', str(script), '--window', str(state)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                            text=True, encoding='utf8', creationflags=flags)
                except OSError as exc:
                    threading.Thread(target=self._report_error,args=(str(exc),),daemon=True).start()
                    return
                messages = queue.Queue()
                self.process, self.messages = proc, messages
                self.ready = False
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
                if row.get('kind')=='ready':
                    with self.lock:
                        if self.process is proc:self.ready=True
                elif row.get('kind')=='decision' and type(row.get('allowed')) is bool:
                    try:self.hub.decide_external(row.get('id'),row['allowed'])
                    except ValueError:pass
                elif row.get('kind')=='voice':
                    answer=self.hub.freefall_control('voice on' if row.get('enabled') else 'voice off')
                    if answer:self.hub.present_control(answer)
                elif row.get('kind')=='mic' and type(row.get('muted')) is bool:
                    answer=self.hub.set_mic_muted(row['muted'])
                    if answer:self.hub.present_control(answer)
                elif row.get('kind')=='mode' and type(row.get('enabled')) is bool:
                    answer=self.hub.freefall_control('freefall on' if row['enabled'] else 'freefall off')
                    if answer:self.hub.present_control(answer)
                elif row.get('kind')=='stop':
                    try:self.hub.stop_task()
                    except ValueError:pass
                elif row.get('kind')=='prompt':
                    text=row.get('text')
                    if not isinstance(text,str) or not text.strip():continue
                    try:self.hub.submit(text.strip(),source='native')
                    except (ValueError,OSError) as exc:
                        if self.hub.response_overlay:self.hub.response_overlay.publish(str(exc))
                elif row.get('kind')=='quit':self.hub.shutdown()
        except (OSError, ValueError):pass
        finally:
            proc.stdout.close()
            try:proc.wait(timeout=1)
            except subprocess.TimeoutExpired:pass
            with self.lock:
                current=self.process is proc
                if current:self.ready=False
                report=current and self.active and not self.closed
            if report:self._report_error('The overlay exited. See overlay-errors.log in the Freefall state directory.')

    def _report_error(self,detail):
        message='The Jarvis response overlay could not start. '+detail
        print(message,flush=True)
        if callable(getattr(self.hub,'event',None)):self.hub.event('notice',{'text':message})

    def _state(self):
        return {'voice':bool(self.hub.speak_replies),
                'mic_muted':bool(self.hub.mic_muted),
                'freefall':bool(self.hub.freefall and self.hub.freefall.enabled),
                'listening':self.hub.voice in ('listening','waiting','hearing'),
                'busy':bool(self.hub.busy or getattr(self.hub,'background_jobs',{}))}

    def refresh(self):
        state=self._state()
        with self.lock:
            running=bool(self.process and self.process.poll() is None)
            activated=state['freefall'] and (not self.active or not running)
            deactivated=self.active and not state['freefall']
            self.active=state['freefall']
            if activated or running:
                self._send({'kind':'mode_on' if activated else 'mode_off' if deactivated else 'state',**state},
                           create=activated)

    def level(self,value):
        pass

    def begin_reply(self):
        self._send({'kind':'begin_reply'})

    def activity(self, stage, metrics):
        self._send({'kind':'activity','stage':str(stage)[:160],
                    'decode_tps':metrics.get('decode_tps'),
                    'estimated':metrics.get('decode_estimated') is not False,**self._state()},create=True)

    def publish(self, text):
        state=self._state()
        if text:
            self._send({'kind':'response','text':str(text)[:100000],**state},create=True)

    def confirm(self, request):
        state=self._state()
        self._send({'kind':'confirm','request':request,**state},create=True)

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


from jarvis_overlay_window import window


if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--window':
    window(sys.argv[2])
