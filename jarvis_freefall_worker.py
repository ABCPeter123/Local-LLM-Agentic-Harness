"""Run the upstream Freefall brain against a Windows screen and local Qwen."""
import argparse
import asyncio
import contextlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback

sys.dont_write_bytecode = True
CHECKOUT = Path(os.environ.get("JARVIS_FREEFALL_CHECKOUT", str(Path(__file__).resolve().parent / "vendor" / "freefall")))
STATE = Path(os.environ["JARVIS_FREEFALL_STATE"])
ALIAS = "local-agent"
sys.path.insert(0, str(CHECKOUT / "src"))
WIRE = sys.__stdout__
wire_lock = threading.Lock()


def emit(kind, **data):
    with wire_lock:
        WIRE.write(json.dumps({"kind": kind, **data}, ensure_ascii=True) + "\n")
        WIRE.flush()


async def run(request):
    from PIL import ImageGrab
    from freefall import brain, capture, cli, safety, telemetry
    from freefall.capture.gate import downscale
    from freefall.config import Config
    from freefall.brain import loop as brain_loop
    from freefall.providers.openai_compatible import OpenAICompatibleProvider
    from freefall.act.executor import Executor,ExecResult
    from jarvis_freefall import jarvis_system_prompt
    from jarvis_freefall_metrics import StreamSpeed

    # Distinguish multimodal prefill from the first generated text.
    original_stream=OpenAICompatibleProvider.stream
    async def reporting_stream(self,*args,**kwargs):
        emit('status',text='Freefall reading the screen and preparing the model')
        first=True
        speed=StreamSpeed()
        async for chunk in original_stream(self,*args,**kwargs):
            if first:
                first=False
                emit('status',text='Freefall generating a response')
            sample=speed.chunk(time.monotonic(),self.timing.request_start)
            if sample:emit('metrics',data=sample)
            yield chunk
        sample=speed.finish(self.timing)
        if sample:emit('metrics',data=sample)
    OpenAICompatibleProvider.stream=reporting_stream

    original_prompt=brain_loop.system_prompt
    def jarvis_prompt(*args,**kwargs):
        return jarvis_system_prompt(original_prompt(*args,**kwargs),autonomous=request.get('autonomous') is True)
    brain_loop.system_prompt=jarvis_prompt

    # The upstream local executor delegates opening apps to a separate client.
    # Supply that client after the normal Freefall gate has assessed the action.
    original_execute=Executor.execute
    async def windows_execute(self,cmd,frame):
        if cmd.verb!='open' or not self.live:
            res=await original_execute(self,cmd,frame)
            if res.injected and cmd.verb in ('move','click','double','drag','scroll','type','press','hold','release'):
                emit('executed',action=cmd.verb)
            elif res.error:emit('execution_error',text=str(res.error))
            return res
        res=ExecResult(cmd)
        if self.killswitch.stopped:
            res.error='Stopped by kill switch';return res
        try:
            from jarvis_freefall_tools import open_desktop_target
            kind,name=await asyncio.to_thread(open_desktop_target,cmd.args['text'])
            res.opened_kind=kind;res.opened_app=name if kind=='app' else None
            res.injected=True;res.posted_t=self.clock.now()
            emit('executed',action='open')
        except (OSError,ValueError,RuntimeError) as exc:
            res.error=str(exc);emit('execution_error',text=res.error)
        return res
    Executor.execute=windows_execute

    STATE.mkdir(exist_ok=True)
    os.environ["FREEFALL_LOCAL_KEY"] = request["api_key"]

    class WindowsCapture:
        name = "Pillow ImageGrab"

        def grab(self, display, max_edge):
            box = (int(display.x), int(display.y),
                   int(display.x + display.width_pt), int(display.y + display.height_pt))
            image = ImageGrab.grab(bbox=box, all_screens=True)
            return downscale(image.convert("RGB"), max_edge)

    # The upstream Windows backend requires mss. Pillow is already installed
    # on this laptop and implements the same grab interface.
    import freefall.capture.backends as capture_backends
    capture_backends.make_backend = lambda *a, **kw: WindowsCapture()

    class Replies(list):
        def append(self, value):
            super().append(value)
            emit("reply", text=value)

    OriginalBrain = brain.Brain

    class CompanionBrain(OriginalBrain):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.said = Replies()
            self.tab_opened = False
            self.open_failures = 0

        async def _dispatch(self, cmd, timing, frame, assessment=None, plan=None):
            keys={str(k).lower() for k in cmd.args.get('keys', [])} if cmd.verb=='press' else set()
            new_tab=bool(keys & {'ctrl','control','cmd','command','win','windows'} and 't' in keys)
            if new_tab and self.tab_opened:
                if assessment is not None:assessment.cancel()
                self._not_run(cmd)
                await self.gate.finalize(cmd,brain_loop.Verdict('deny','Repeated or unavailable browser action'))
                timing.dispatched_t=self.clock.now()
                timing.extra['verdict']='deny'
                self._finish_timing(timing)
                self.confirmed.append(f'{cmd.as_written} (skipped)')
                self.feedback.append('A new tab is already open. Use the existing tab. '
                                     'Do not repeat the new-tab action.')
                self.open_failures += 1
                if self.open_failures>=2:self.killswitch.trigger('Repeated browser open action')
                emit('step', phase='monitoring', action='Skipped repeated browser action')
                return
            if new_tab:self.tab_opened=True
            if cmd.verb in ('type','press') and not new_tab:
                self.tab_opened=False
            active=cmd.verb in ('click','double','move','drag','scroll','press','type','open',
                                'hold','release','inspect','point')
            if active:emit('step',phase='performing',action=cmd.verb)
            await super()._dispatch(cmd,timing,frame,assessment,plan)
            if active:emit('step',phase='monitoring',action=cmd.verb)

        async def run(self, task):
            history = request.get("history", [])
            if history:
                self.feedback.append("Previous conversation for context only: " +
                                     json.dumps(history, ensure_ascii=True))
            result = await super().run(task)
            emit("outcome", status=result.status)
            if result.error and not self.said:
                emit("error", text=str(result.error))
            if not self.said and result.summary and result.summary != "done":
                emit("summary", text=result.summary, status=result.status)
            return result

    brain.Brain = CompanionBrain

    class CompanionPrinter:
        def __init__(self, clock):
            pass

        def __call__(self, message):
            if message.lstrip().startswith('DENIED '):
                reason=message.partition(': ')[2].strip()
                emit('denied',text=reason or 'The action was denied by the safety rules.')
            if message.startswith(("provider=", "capture unavailable:", "warning:",
                                   "KILL SWITCH:", "result:")):
                emit("status", text=message)

        def raw(self, message):
            self(message)

    brain.Printer = CompanionPrinter
    OriginalTelemetry = telemetry.Telemetry
    telemetry.Telemetry = lambda runs, clock: OriginalTelemetry(runs, clock, enabled=False)
    loop = asyncio.get_running_loop()
    current = asyncio.current_task()
    pending = {}

    def receive():
        for line in sys.stdin:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if data.get("kind") == "cancel":
                loop.call_soon_threadsafe(current.cancel)
            elif data.get("kind") == "confirm":
                def resolve(data=data):
                    fut = pending.get(data.get("id"))
                    if fut and not fut.done():
                        fut.set_result(data.get("approved") is True)
                loop.call_soon_threadsafe(resolve)
        loop.call_soon_threadsafe(current.cancel)

    async def confirm(cmd, verdict):
        from freefall.commands import describe_command
        import uuid
        ident = uuid.uuid4().hex
        future = loop.create_future()
        pending[ident] = future
        emit("confirm", id=ident, text=describe_command(cmd), reason=verdict.reason)
        try:
            return await asyncio.wait_for(future, timeout=60)
        except asyncio.TimeoutError:
            return False
        finally:
            pending.pop(ident, None)

    safety.terminal_confirm = confirm
    threading.Thread(target=receive, daemon=True).start()
    port = int(request["port"])
    # Do not inherit API keys or remote model endpoints.
    cfg = Config(
        provider=f"openai-compatible:{ALIAS}", decider="local", stt="off",
        data_dir=str(STATE / "brain"), runs_dir=str(STATE / "runs"),
        app_notes=False, max_tokens=600, max_seconds=90, max_turns=5,
        max_edge=min(1280,max(512,int(request.get('max_edge',1280)))), fps=2.0, reasoning_effort="none",
        key_envs={"openai-compatible": ["FREEFALL_LOCAL_KEY"]},
    )
    cfg.base_urls["openai-compatible"] = f"http://127.0.0.1:{port}/v1"
    args = argparse.Namespace(live=bool(request.get("live")), no_tap=not bool(request.get("live")),
        quiet=True, text=request["text"], voice=False, voice_file=None,
        capture_backend="auto", no_confirm=False)
    # Upstream diagnostics can contain screen or task details. Keep the
    # structured output channel limited to the events above.
    with open(os.devnull, "w", encoding="utf-8") as null, contextlib.redirect_stdout(null):
        return await cli._run_async(args, cfg)


def main():
    try:
        request = json.loads(sys.stdin.readline())
        if request.get('pointer'):
            if not request.get('live'):raise RuntimeError('Mouse control is disabled.')
            cancel=threading.Event()
            def receive_cancel():
                try:
                    # Read the pipe without holding Python's buffered stdin lock at exit.
                    while os.read(sys.stdin.fileno(),4096):
                        if not hasattr(cancel,'reason'):cancel.reason='Stopped by JARVIS.'
                        cancel.set()
                except OSError:pass
                finally:cancel.set()
            threading.Thread(target=receive_cancel,daemon=True).start()
            from jarvis_freefall_pointer import windows_movement
            try:
                moved=windows_movement(request['pointer'],cancel)
            except (OSError,ValueError,RuntimeError) as exc:
                emit('error',text='Mouse movement failed. '+str(exc))
                emit('outcome',status='failed')
                code=1
            else:
                reason=getattr(cancel,'reason','Movement was interrupted.')
                emit('reply',text='Mouse movement completed.' if moved else 'Mouse movement stopped. '+reason)
                emit('outcome',status='done' if moved else 'stopped')
                code=0 if moved else 1
        else:
            code = asyncio.run(run(request))
        emit("finished", code=code)
        return code
    except (KeyboardInterrupt, asyncio.CancelledError):
        emit("finished", code=130)
        return 130
    except Exception as exc:
        STATE.mkdir(exist_ok=True)
        with (STATE / "worker-error.log").open("a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        emit("error", text=f"Freefall failed: {exc}. See state/worker-error.log.")
        emit("finished", code=1)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
