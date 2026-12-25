"""Run the same staged verification locally and in CI."""
import argparse
import ast
import compileall
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT=Path(__file__).resolve().parent
sys.dont_write_bytecode=True


def static():
    from jarvis_tools import tools_for
    tools=tools_for(commands=True,web=True,servers={'fixture':{}},desktop=True,write=True)
    names=[row['function']['name'] for row in tools]
    required={'web_search','web_fetch','desktop_inspect','desktop_look','desktop_action',
              'open_url','run_command','run_project','mcp_call','system_info','desktop_query',
              'desktop_control','desktop_wait','desktop_windows','desktop_read_text','desktop_fill_fields',
              'open_target','workspace_copy','workspace_mkdir','table_preview','web_links'}
    missing=required-set(names)
    if missing or len(names)!=len(set(names)):
        raise RuntimeError('Tool registration failed. Missing: '+str(sorted(missing)))
    for path in ROOT.glob('*.py'):
        ast.parse(path.read_bytes(),filename=str(path))
    import agent,jarvis,jarvis_ui,jarvis_freefall,jarvis_freefall_tools,jarvis_inference
    print(f'Parsed Python files and checked {len(names)} tool definitions.',flush=True)


def run_tests(names):
    suite=unittest.TestLoader().loadTestsFromNames(names)
    result=unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():raise RuntimeError('Verification failed')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('level',choices=['static','integration','prompts','full'])
    args=parser.parse_args()
    start=time.monotonic()
    print('Checking tool availability and Python syntax',flush=True)
    static()
    if args.level in ('integration','prompts','full'):
        print('Checking system coordination',flush=True)
        run_tests(['test_jarvis_execution','test_jarvis_latency','test_jarvis_freefall_tasks',
                   'test_jarvis_freefall_outcomes','test_jarvis_freefall_agentic','test_jarvis_toolkit','test_jarvis_desktop_session'])
    if args.level in ('prompts','full'):
        print('Checking simulated user prompts and mode transitions',flush=True)
        run_tests(['test_jarvis_freefall_conversation','test_jarvis_freefall_followups',
                   'test_jarvis_freefall_chat','test_jarvis_freefall_tools','test_jarvis_prompt_evals'])
    if args.level=='full':
        print('Running the complete Python regression suite',flush=True)
        suite=unittest.TestLoader().discover(str(ROOT),pattern='test_jarvis*.py')
        result=unittest.TextTestRunner(verbosity=1).run(suite)
        if not result.wasSuccessful():raise RuntimeError('Full regression suite failed')
        subprocess.run(['node','--test','jarvis-web/phone_voice.test.cjs',
                        'jarvis-web/phone_freefall.test.cjs','jarvis-web/freefall_theme.test.cjs'],
                       cwd=ROOT,check=True)
    print(f'{args.level} checks passed in {time.monotonic()-start:.1f}s.',flush=True)
    if args.level in ('prompts','full'):
        print('Prompt checks use simulated services. Real model, microphone, desktop and live web are not verified.',flush=True)


if __name__=='__main__':main()
