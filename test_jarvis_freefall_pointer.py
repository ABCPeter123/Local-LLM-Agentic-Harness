import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jarvis_freefall import FreefallMode
from jarvis_freefall_pointer import contains, movement_path, perform_movement, pointer_request


class PointerTests(unittest.TestCase):
    def test_explicit_requests_only(self):
        for text in ('Move my mouse around', 'Hey Jarvis, can you move the cursor in a circle please?',
                     'Free fall, move my mouse around the screen', 'Um, move the mouse around for a bit',
                     'Circle the pointer', 'Wiggle my mouse'):
            self.assertEqual(pointer_request(text), {'kind':'circle'}, text)
        self.assertEqual(pointer_request('Move my cursor 100 pixels to the right'),
                         {'kind':'direction','direction':'right','distance':100})
        self.assertEqual(pointer_request('move mouse to (-30, 45)'), {'kind':'point','x':-30,'y':45})
        self.assertEqual(pointer_request('move the mouse to the center of the screen'), {'kind':'center'})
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


if __name__=='__main__':unittest.main()
