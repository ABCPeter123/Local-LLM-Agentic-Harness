"""Opt-in verification using the actual local Qwen server and isolated state."""
import argparse
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace

from engine import available_port, context_server
from jarvis import execute_task
from jarvis_freefall import FreefallMode
from jarvis_freefall_chat import answer


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parent/'jarvis-data')
    parser.add_argument('--cache',type=Path,default=Path(__file__).resolve().parent/'jarvis-data'/'verification')
    args=parser.parse_args()
    args.cache.mkdir(parents=True,exist_ok=True)
    os.environ['JARVIS_DATA_DIR']=str(args.cache)
    with tempfile.TemporaryDirectory(dir=args.cache) as folder:
        base=Path(folder);workspace=base/'workspace';workspace.mkdir();state=base/'state'
        with context_server(args.root,available_port(8097),context_size='8192',vision=True,thermal='manual') as api:
            cancel=threading.Event()
            events=[]
            result=execute_task(api,workspace,state,'Check the local CPU and RAM using system_info.',[],
                commands=False,web=False,servers={},read_only=True,verify=None,budget=600,steps=15,rounds=3,
                on_event=lambda kind,data:events.append((kind,data)),cancel=cancel,freefall=True)
            tools=[data.get('name') for kind,data in events if kind=='tool_result']
            if result.get('status') not in ('verified','completed_unverified') or not set(tools)&{'system_info','system_inventory'}:
                raise RuntimeError('JARVIS system prompt failed: '+str(result.get('answer',''))[:300])
            mode=FreefallMode(state)
            hub=SimpleNamespace(freefall=mode,stop=threading.Event(),progress=lambda *args:None)
            if mode.control('Hey Jarvis turn on freefall mode')!='Freefall mode is on.':
                raise RuntimeError('Freefall did not activate')
            for prompt in ('Say hello in one short sentence.','What is the capital of France?'):
                job=SimpleNamespace(text=prompt,history=[],cancel=cancel)
                reply=answer(api,job,hub)
                if reply.get('status')!='completed' or not reply.get('answer','').strip():
                    raise RuntimeError('Freefall response failed: '+prompt)
                print('PASS',prompt,flush=True)
            if mode.control('freefall off')!='Freefall mode is off.':raise RuntimeError('Freefall did not stop')
    print('Real Qwen and mode checks passed. Microphone, desktop actions and live web were not tested.')


if __name__=='__main__':main()
