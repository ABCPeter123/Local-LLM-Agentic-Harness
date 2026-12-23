import threading
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jarvis_freefall import FreefallMode
from jarvis_freefall_pointer import contains, movement_path, perform_movement, pointer_request, stop_on_input


class PointerTests(unittest.TestCase):
    def test_explicit_requests_only(self):
        for text in ('Move my mouse around', 'Hey Jarvis, can you move the cursor in a circle please?',
                     'Free fall, move my mouse around the screen', 'Um, move the mouse around for a bit',
                     'Circle the pointer', 'Wiggle my mouse', 'move my mouse in a cirlce'):
            self.assertEqual(pointer_request(text), {'kind':'circle'}, text)
        self.assertEqual(pointer_request('Move my cursor 100 pixels to the right'),
                         {'kind':'direction','direction':'right','distance':100})
        self.assertEqual(pointer_request('move mouse to (-30, 45)'), {'kind':'point','x':-30,'y':45})
        self.assertEqual(pointer_request('move the mouse to the center of the screen'), {'kind':'center'})
        self.assertEqual(pointer_request('This is so tough. Alright, Jarvis bro, listen to me. '
            'I need you to try and move my mouse. Okay, move it across the screen.'),{'kind':'across'})
        for text in ('Do not move my mouse', 'How do I move the mouse?',
                     'Move my mouse to the blue button', 'Move my mouse and click',
                     'Freefall could not move my mouse around', 'Move mouse right 9999 pixels'):
            self.assertIsNone(pointer_request(text), text)

    def test_paths_respect_displays_and_return_after_circle(self):
        displays=[(0,0,1920,1080),(-1280,0,1280,1024)]
        origin=(-2,5)
        points,_=movement_path({'kind':'circle'},origin,displays)
        self.assertEqual(points[-1],origin)
        self.assertTrue(any(p!=origin for p in points))
        self.assertTrue(all(any(contains(d,p) for d in displays) for p in points))
        points,_=movement_path({'kind':'point','x':-100,'y':100},(100,100),displays)
        self.assertEqual(points[-1],(-100,100))
        with self.assertRaises(ValueError):movement_path({'kind':'point','x':3000,'y':0},(1,1),displays)
        points,_=movement_path({'kind':'across'},(100,100),displays)
        self.assertGreater(points[-1][0],1800)
        self.assertTrue(all(contains(displays[0],p) for p in points))

    def test_remote_move_events_do_not_stop_but_real_actions_do(self):
        cancel=threading.Event()
        stop_on_input(cancel,'mouse_move',None,0)
        self.assertFalse(cancel.is_set())
        stop_on_input(cancel,'mouse_down',None,0)
        self.assertTrue(cancel.is_set())
        self.assertIn('User input',cancel.reason)

    def test_independent_cursor_movement_stops(self):
        position=[(100,100)];posts=[]
        def post(event):
            posts.append(event);position[0]=event[1:]
            if len(posts)==1:position[0]=(200,200)
        # Simulate takeover after the first move was verified.
        cancel=Mock();cancel.is_set.return_value=False
        def wait(_):
            if len(posts)==1 and position[0]!=(105,100):position[0]=(105,100)
            return False
        cancel.wait.side_effect=wait
        calls=[0]
        def cursor():
            calls[0]+=1
            if calls[0]==3:position[0]=(200,200)
            return position[0]
        monitor=SimpleNamespace(killswitch=SimpleNamespace(stopped=False))
        self.assertFalse(perform_movement({'kind':'direction','direction':'right','distance':80},
            SimpleNamespace(post=post),cursor,[(0,0,500,500)],monitor,cancel,
            event_factory=lambda *event:event))
        self.assertEqual(len(posts),1)
        self.assertIn('independently',cancel.reason)

    def test_motion_is_verified_and_stops_on_user_input(self):
        position=[(100,100)]
        backend=SimpleNamespace(post=lambda event:position.__setitem__(0,event[1:]))
        monitor=SimpleNamespace(killswitch=SimpleNamespace(stopped=False))
        cancel=Mock();cancel.is_set.return_value=False;cancel.wait.return_value=False
        request={'kind':'direction','direction':'right','distance':80}
        factory=lambda *event:event
        self.assertTrue(perform_movement(request,backend,lambda:position[0],[(0,0,500,500)],
                                         monitor,cancel,event_factory=factory))
        self.assertEqual(position[0],(180,100))
        cancel.is_set.return_value=True
        self.assertFalse(perform_movement(request,backend,lambda:position[0],[(0,0,500,500)],
                                          monitor,cancel,event_factory=factory))
        cancel.is_set.return_value=False
        with self.assertRaisesRegex(RuntimeError,'did not move'):
            perform_movement(request,SimpleNamespace(post=lambda _:None),lambda:(100,100),
                             [(0,0,500,500)],monitor,cancel,event_factory=factory)

    def test_read_only_never_starts_worker(self):
        mode=FreefallMode('.',allow_control=False)
        with patch.object(mode,'_run') as worker:
            result=mode.run(SimpleNamespace(),SimpleNamespace(text='Move my mouse around'),None)
            self.assertEqual(result['status'],'incomplete')
            worker.assert_not_called()

    def test_direct_request_bypasses_screen_planner(self):
        mode=FreefallMode('.')
        with patch.object(mode,'_run',return_value={'status':'completed'}) as worker:
            job=SimpleNamespace(text='Move the mouse around')
            self.assertEqual(mode.run(SimpleNamespace(),job,None)['status'],'completed')
            self.assertEqual(worker.call_args.kwargs['pointer'],{'kind':'circle'})

    def test_denied_planner_reports_reason_and_logs_failure(self):
        class Proc:
            def __init__(self):
                rows=[{'kind':'denied','text':'Hold needs a prior move.'},
                      {'kind':'reply','text':'hold denied'},{'kind':'outcome','status':'done'},
                      {'kind':'finished','code':0}]
                self.stdout=io.StringIO(''.join(json.dumps(row)+'\n' for row in rows))
                self.stdin=io.StringIO();self.done=False
            def poll(self):return 0 if self.done else None
            def wait(self,timeout=None):self.done=True;return 0
        with tempfile.TemporaryDirectory() as tmp:
            checkout=Path(tmp)/'checkout';(checkout/'src'/'freefall').mkdir(parents=True)
            with patch.dict(os.environ,{'JARVIS_FREEFALL_PYTHON':sys.executable,
                                       'JARVIS_FREEFALL_CHECKOUT':str(checkout)}):
                mode=FreefallMode(tmp,popen=lambda *a,**kw:Proc())
                job=SimpleNamespace(text='Click a target',cancel=threading.Event(),history=[])
                hub=SimpleNamespace(stop=threading.Event(),response_overlay=None)
                result=mode._run(SimpleNamespace(port=1,key='test'),job,hub)
            self.assertEqual(result['status'],'incomplete')
            self.assertIn('Hold needs a prior move.',result['answer'])
            record=json.loads((Path(tmp)/'freefall'/'action-events.jsonl').read_text())
            self.assertEqual(record['status'],'denied')


if __name__=='__main__':unittest.main()
