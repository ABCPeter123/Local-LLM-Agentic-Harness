"""Verify screen planner outcomes reach JARVIS and its task log."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jarvis_freefall import FreefallMode
from jarvis_inference import SharedModelAPI
from jarvis_persistence import TaskAPI, supervise


class PlannerOutcomeTests(unittest.TestCase):
    def run_planner(self, rows):
        class Process:
            def __init__(self):
                self.stdin = io.StringIO()
                self.stdout = io.StringIO(''.join(json.dumps(row) + '\n' for row in rows))
                self.exited = False

            def poll(self):
                return 0 if self.exited else None

            def wait(self, timeout=None):
                self.exited = True
                return 0

        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / 'checkout'
            (checkout / 'src' / 'freefall').mkdir(parents=True)
            mode = FreefallMode(tmp, popen=lambda *args, **kwargs: Process())
            hub = SimpleNamespace(stop=threading.Event(), freefall=mode)
            job = SimpleNamespace(id='task', text='Play chess', cancel=threading.Event(), history=[])
            api = SimpleNamespace(port=8081, key='local-key')
            env = {'JARVIS_FREEFALL_PYTHON': sys.executable, 'JARVIS_FREEFALL_CHECKOUT': str(checkout)}
            with patch.dict(os.environ, env):
                result = mode._run(api, job, hub)
            events = [json.loads(line) for line in (mode.state / 'task-events.jsonl').read_text().splitlines()]
            return result, events[-1]

    def test_timeout_and_step_limit_are_reported(self):
        for status, message in [('timeout', 'time limit'), ('max_turns', 'step limit')]:
            with self.subTest(status=status):
                result, event = self.run_planner([
                    {'kind': 'outcome', 'status': status}, {'kind': 'finished'}])
                self.assertEqual(result['status'], 'incomplete')
                self.assertIn(message, result['answer'])
                self.assertEqual(event['phase'], 'planner_outcome')
                self.assertEqual(event['action'], status)

    def test_missing_outcome_and_partial_reply(self):
        result, event = self.run_planner([{'kind': 'finished'}])
        self.assertIn('without reporting a result', result['answer'])
        self.assertEqual(event['action'], 'no_outcome')
        result, _ = self.run_planner([
            {'kind': 'reply', 'text': 'Opened the browser.'},
            {'kind': 'outcome', 'status': 'timeout'}, {'kind': 'finished'}])
        self.assertEqual(result['status'], 'incomplete')
        self.assertIn('time limit', result['answer'])
        self.assertIn('Opened the browser.', result['answer'])

    def test_worker_error_is_preserved(self):
        result, _ = self.run_planner([
            {'kind': 'outcome', 'status': 'error'},
            {'kind': 'error', 'text': 'Screen capture failed.'}, {'kind': 'finished'}])
        self.assertEqual(result, {'status': 'incomplete', 'answer': 'Screen capture failed.'})

    def test_completed_action_without_a_reply(self):
        result, _ = self.run_planner([
            {'kind':'executed'}, {'kind':'outcome','status':'done'}, {'kind':'finished'}])
        self.assertEqual(result, {'status':'completed', 'answer':'Done.'})
        result, _ = self.run_planner([
            {'kind':'outcome','status':'done'}, {'kind':'finished'}])
        self.assertEqual(result['status'],'incomplete')

    def test_unlimited_model_wait_can_be_stopped(self):
        api=SharedModelAPI(SimpleNamespace())
        cancel=threading.Event()
        stopped=threading.Event()
        def wait_for_model():
            try:
                with api.inference(None,cancel):self.fail('Model lock was already held')
            except InterruptedError:stopped.set()
        with api.inference(None) as remaining:
            self.assertIsNone(remaining)
            thread=threading.Thread(target=wait_for_model,daemon=True)
            thread.start()
            cancel.set()
            self.assertTrue(stopped.wait(2))
            thread.join(1)
        with api.inference(1):pass

    def test_workspace_supervision_continues_past_limits(self):
        ws=SimpleNamespace(snapshot=lambda:{},plan_completed=0,allow_write=False,changed={})
        calls=[]
        def run():
            calls.append(1)
            if len(calls)==6:return {'status':'completed_unverified','answer':'Finished.'}
            return {'status':'incomplete','answer':'Continue.'}
        agent=SimpleNamespace(ws=ws,task='inspect',receipts=[],turn=0,groups=[],
            checkpoint=Path('checkpoint.json'),run=run,save=lambda:None)
        result=supervise(agent,SimpleNamespace(),steps=1,rounds=1,budget=0,
                         cancel=threading.Event(),unlimited=True)
        self.assertEqual(result['answer'],'Finished.')
        self.assertEqual(len(calls),6)

    def test_freefall_workspace_model_has_no_request_deadline(self):
        raw=SimpleNamespace(manual_thermal=True,request=lambda path,data,timeout:timeout)
        api=TaskAPI(raw,float('inf'),threading.Event(),unlimited=True)
        self.assertIsNone(api.request('/v1/chat/completions',{},timeout=1))
        self.assertEqual(api.request('/tokenize',{},timeout=15),15)


if __name__ == '__main__':
    unittest.main()
