import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jarvis_freefall import FreefallMode, control_command
from jarvis_freefall_tasks import BackgroundView
from jarvis_freefall_tools import open_desktop_target, relevant_sources
from jarvis_ui import Hub


class FreefallAutonomyTests(unittest.TestCase):
    def setUp(self):
        self.hub=Hub();self.mode=FreefallMode('.');self.hub.freefall=self.mode

    def test_opt_in_is_session_scoped_and_requires_control(self):
        self.assertFalse(self.mode.autonomous)
        with self.assertRaises(ValueError):self.hub.set_freefall_autonomous(True)
        self.mode.control('Freefall on');self.hub.set_freefall_autonomous(True)
        self.assertTrue(self.hub.snapshot(0)['freefall_autonomous'])
        self.mode.control('Freefall off')
        self.assertFalse(self.mode.autonomous)
        self.mode.control('Freefall on');self.assertFalse(self.mode.autonomous)
        self.mode.allow_control=False
        with self.assertRaises(ValueError):self.hub.set_freefall_autonomous(True)
        with self.assertRaises(ValueError):self.hub.set_freefall_autonomous('yes')

    def test_only_freefall_approvals_are_automatic(self):
        self.mode.control('Freefall on');self.hub.set_freefall_autonomous(True)
        cancel=threading.Event()
        self.assertTrue(self.hub.approve_freefall('Freefall','screen action',{},cancel))
        view=BackgroundView(self.hub,SimpleNamespace())
        self.assertTrue(view.approve_freefall('Freefall','screen action',{},cancel))
        cancel.set();self.assertFalse(self.hub.approve_freefall('Freefall','screen action',{},cancel))
        cancel.clear();result=[]
        thread=threading.Thread(target=lambda:result.append(self.hub.approve_external('mail','send',{},cancel,2)))
        thread.start()
        try:
            end=time.monotonic()+2
            while not self.hub.approval_request and time.monotonic()<end:time.sleep(.01)
            self.assertIsNotNone(self.hub.approval_request)
            self.hub.decide_external(self.hub.approval_request['public']['id'],False)
        finally:cancel.set();thread.join(3)
        self.assertEqual(result,[False])

    def test_enabling_autonomy_resolves_only_a_freefall_approval(self):
        self.mode.control('Freefall on');cancel=threading.Event();result=[]
        thread=threading.Thread(target=lambda:result.append(self.hub.approve_freefall('Freefall','screen action',{},cancel,3)))
        thread.start()
        try:
            end=time.monotonic()+2
            while not self.hub.approval_request and time.monotonic()<end:time.sleep(.01)
            self.assertIsNotNone(self.hub.approval_request)
            self.hub.set_freefall_autonomous(True);thread.join(2)
            self.assertEqual(result,[True])
        finally:cancel.set();thread.join(3)

    def test_open_target_uses_real_launch_interfaces_and_rejects_commands(self):
        popen=Mock();start=Mock()
        self.assertEqual(open_desktop_target('notepad',popen=popen,startfile=start),('app','notepad'))
        self.assertTrue(popen.call_args.args[0][0].endswith('notepad.exe'))
        self.assertEqual(open_desktop_target('https://example.com/',popen=popen,startfile=start)[0],'url')
        start.assert_called_once_with('https://example.com/')
        for value in ('file:///C:/Windows','https://user:pass@example.com/','cmd /c echo hi','notepad & calc'):
            with self.assertRaises(ValueError):open_desktop_target(value,popen=popen,startfile=start)
        self.assertEqual(popen.call_count,1)

    def test_mode_statement_cannot_trigger_desktop_actions(self):
        self.assertEqual(control_command('you have freefall open'),'freefall_status')
        self.assertEqual(self.hub.freefall_control('you have freefall open'),'Freefall mode is off.')
        self.mode.control('Freefall on')
        self.assertEqual(self.hub.freefall_control('you have freefall open'),'Freefall mode is on.')

    def test_stock_quote_is_not_account_setup_evidence(self):
        rows=[{'title':'Opendoor Technologies Inc. (OPEN) Stock Price','url':'https://finance.yahoo.com/quote/OPEN/',
               'snippet':'Trading account data and stock quotes'}]
        self.assertEqual(relevant_sources('how to open a trading account',rows),[])

    def test_planner_cannot_claim_unexecuted_action(self):
        class Proc:
            def __init__(self):
                rows=[{'kind':'reply','text':'Opened it.'},{'kind':'outcome','status':'done'},
                      {'kind':'finished','code':0}]
                self.stdout=io.StringIO(''.join(json.dumps(r)+'\n' for r in rows));self.stdin=io.StringIO();self.done=False
            def poll(self):return 0 if self.done else None
            def wait(self,timeout=None):self.done=True;return 0
        with tempfile.TemporaryDirectory() as tmp:
            checkout=Path(tmp)/'checkout';(checkout/'src'/'freefall').mkdir(parents=True)
            with patch.dict(os.environ,{'JARVIS_FREEFALL_PYTHON':sys.executable,'JARVIS_FREEFALL_CHECKOUT':str(checkout)}):
                mode=FreefallMode(tmp,popen=lambda *a,**kw:Proc())
                job=SimpleNamespace(text='Open something',cancel=threading.Event(),history=[])
                result=mode._run(SimpleNamespace(port=1,key='test'),job,self.hub)
        self.assertEqual(result['status'],'incomplete')
        self.assertIn('No desktop action was executed',result['answer'])


if __name__=='__main__':unittest.main()
