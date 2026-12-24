"""User-facing prompt regressions using controlled tools and no real input."""
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from jarvis_freefall import FreefallMode
from jarvis_freefall_tools import action_gap


class PromptEvals(unittest.TestCase):
    def test_mode_switch_and_sequential_actions(self):
        with tempfile.TemporaryDirectory() as folder:
            mode=FreefallMode(folder)
            hub=SimpleNamespace(freefall=mode,stop=threading.Event(),progress=Mock())
            calls=[]
            mode.browser=SimpleNamespace(run=lambda request,cancel:
                calls.append(('open',request['url'])) or {'status':'completed_unverified','answer':'Page opened.'})
            mode.tool_runner=lambda api,job,hub: calls.append(('task',job.text)) or {
                'status':'completed','answer':'Selected the requested item.'}
            self.assertEqual(mode.control('Hey Jarvis turn on freefall mode'),'Freefall mode is on.')
            job=SimpleNamespace(id='eval',text='Open github and click the search button',history=[],cancel=threading.Event())
            result=mode.run(None,job,hub)
            self.assertEqual([call[0] for call in calls],['open','task'])
            self.assertIn(result['status'],('completed','completed_unverified','verified'))
            self.assertEqual(mode.control('freefall off'),'Freefall mode is off.')

    def test_partial_work_is_not_a_finished_action(self):
        self.assertTrue(action_gap('click the search button',{'open_url':'Opened.'},'Done.'))
        self.assertFalse(action_gap('click the search button',{'desktop_action':'{"ok": true}'},'Clicked.'))


if __name__=='__main__':unittest.main()
