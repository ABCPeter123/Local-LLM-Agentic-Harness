"""Real subprocess protocol tests without interacting with the desktop."""
import sys
import threading
import unittest
from jarvis_desktop_session import DesktopSession,task_session,current


FIXTURE='''import os,json,sys,time
for line in sys.stdin:
    row=json.loads(line)
    if row['operation']=='wait':time.sleep(20)
    if row['operation']=='bad':
        print(json.dumps({'ok':False,'error':'Control missing'}),flush=True)
    else:print(json.dumps({'ok':True,'result':{'pid':os.getpid(),'operation':row['operation']}}),flush=True)
'''


class DesktopSessionTests(unittest.TestCase):
    def test_worker_reuses_pid_and_survives_tool_error(self):
        with task_session([sys.executable,'-u','-c',FIXTURE]) as session:
            self.assertIs(current(),session)
            first=session.call('query',{})
            with self.assertRaisesRegex(ValueError,'Control missing'):session.call('bad',{})
            self.assertEqual(first['pid'],session.call('query',{})['pid'])
            proc=session.proc
        self.assertIsNotNone(proc.poll())
        self.assertIsNone(current())

    def test_cancellation_terminates_worker_without_replaying(self):
        cancel=threading.Event();session=DesktopSession([sys.executable,'-u','-c',FIXTURE],cancel)
        self.addCleanup(session.close)
        session.call('query',{});proc=session.proc
        timer=threading.Timer(.1,cancel.set);timer.start()
        try:
            with self.assertRaises(InterruptedError):session.call('wait',{})
        finally:timer.cancel()
        self.assertIsNotNone(proc.poll());self.assertIsNone(session.proc)

    def test_timeout_does_not_retry_operation(self):
        session=DesktopSession([sys.executable,'-u','-c',FIXTURE]);self.addCleanup(session.close)
        session.call('query',{});proc=session.proc
        with self.assertRaises(TimeoutError):session.call('wait',{},timeout=.1)
        self.assertIsNotNone(proc.poll())
