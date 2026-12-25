"""User-facing prompt regressions using controlled tools and no real input."""
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from jarvis_freefall import FreefallMode
from jarvis_freefall_tools import action_gap


class PromptEvals(unittest.TestCase):
    def test_application_request_uses_tools_and_never_invents_completion(self):
        from jarvis_freefall_chat import route
        text=('can you go to the HRT job application page on my google and  i give you some info '
              'to help you fill in that page: waterloo, 2nd year student,in CS, workedin CIBC, '
              '4.0 gpa, lots of project experience')
        self.assertEqual(route(text),'agent')
        self.assertTrue(action_gap(text,{},"I've navigated to the page and pre-filled the details."))
        self.assertTrue(action_gap(text,{'open_url':'Opened.'},"I filled the application."))
        self.assertTrue(action_gap(text,{'browser_tabs':'{"selected":"Application"}','desktop_action':'{"ok":true,"operation":"click"}'},"Done."))
        self.assertFalse(action_gap(text,{'desktop_fill_field':'{"verified":true}'},'Filled.'))
        with tempfile.TemporaryDirectory() as folder:
            mode=FreefallMode(folder)
            mode.tool_runner=Mock(return_value={'status':'incomplete','answer':'No action was completed.'})
            hub=SimpleNamespace(freefall=mode,stop=threading.Event(),progress=Mock())
            job=SimpleNamespace(id='application',text=text,history=[],cancel=threading.Event())
            result=mode.run(None,job,hub)
            self.assertEqual(result['status'],'incomplete')
            mode.tool_runner.assert_called_once()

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

    def test_logged_demonstration_and_affirmative_do_not_reopen_old_task(self):
        from jarvis_freefall_intent import resolve_continuation
        from jarvis_freefall_chat import route
        demo='demonstrate to me all of your capabilities'
        history=[{'request':'Fill the HRT job application page on my browser','answer':'Could not verify.','status':'incomplete'},
                 {'request':demo,'answer':'I can browse. Would you like me to demonstrate?','status':'completed'},
                 {'request':'yes','answer':"Let's begin by searching for jobs. I will open the browser.",'status':'completed'}]
        followup='just fucking do it stop asking me part by part'
        self.assertEqual(route(demo),'agent')
        self.assertEqual(resolve_continuation(followup,history),demo)
        self.assertEqual(resolve_continuation('yes',history[:-1]),demo)
        with tempfile.TemporaryDirectory() as folder:
            mode=FreefallMode(folder)
            mode.tool_runner=Mock(return_value={'status':'completed','answer':'Inspected your windows and system.'})
            hub=SimpleNamespace(freefall=mode,stop=threading.Event(),progress=Mock())
            job=SimpleNamespace(id='demo',text=followup,history=history,cancel=threading.Event())
            mode.run(None,job,hub)
            actual=mode.tool_runner.call_args.args[1]
            self.assertEqual(actual.text,demo)
            self.assertEqual(actual.history,[])
        self.assertTrue(action_gap(demo,{'web_search':'results'},'I can browse.'))
        self.assertTrue(action_gap(demo,{'desktop_query':'{"controls":[]}'},'I looked.'))
        self.assertFalse(action_gap(demo,{'desktop_query':'{"controls":[]}','system_info':'CPU info'},'Inspected.'))

    def test_desktop_intent_and_followup_never_treat_research_as_action(self):
        from jarvis_freefall_intent import desktop_intent,resolve_continuation
        from jarvis_freefall_chat import route
        for task in ('Pull up the application page','Click the blue square','Can you fill the form?',
                     'Bring up the next one','Take me to the browser'):
            self.assertEqual(route(task),'agent',task)
            self.assertTrue(desktop_intent(task),task)
            self.assertTrue(action_gap(task,{'web_search':'results'},'Done.'),task)
        self.assertIsNone(resolve_continuation('yes',[{'request':'Click submit','status':'verified','answer':'Submitted successfully.'}]))
        self.assertIsNone(resolve_continuation('yes',[{'request':'Explain gravity','status':'completed','answer':'Gravity attracts objects.'}]))
        self.assertEqual(resolve_continuation('go ahead',[{'request':'Fill the form','status':'incomplete','answer':'Could not inspect.'}]),'Fill the form')

    def test_vague_interaction_remains_attached_to_application(self):
        from jarvis_freefall_plan import linearize
        text='yo go on my browser and play around with it'
        self.assertEqual(linearize(text),[text])
        self.assertEqual(linearize('open the browser and click the button'),['open the browser','click the button'])

    def test_partial_work_is_not_a_finished_action(self):
        self.assertTrue(action_gap('click the search button',{'open_url':'Opened.'},'Done.'))
        self.assertFalse(action_gap('click the search button',{'desktop_action':'{"ok": true}'},'Clicked.'))

    def test_spoken_fillers_and_quoted_content_do_not_break_plan(self):
        from jarvis_freefall_plan import linearize
        self.assertEqual(linearize('yo go on my google and like go on google maps and play around with it'),
                         ['go on my google','go on google maps and play around with it'])
        self.assertEqual(linearize('Type "open and close the window" and then press enter'),
                         ['Type "open and close the window"','press enter'])
        self.assertTrue(action_gap('Open the browser and play around with it',{'open_url':'Opened.'},'Done.'))
        self.assertTrue(action_gap('Open the app and click Save',{'desktop_windows':'{"operation":"focus","verified":true}'},'Done.'))

    def test_verified_last_step_cannot_erase_unverified_earlier_step(self):
        from jarvis_freefall_plan import run_plan
        with tempfile.TemporaryDirectory() as folder:
            mode=FreefallMode(folder)
            hub=SimpleNamespace(freefall=mode,stop=threading.Event(),progress=Mock())
            job=SimpleNamespace(id='plan',text='Open and click',history=[],cancel=threading.Event())
            runner=Mock(side_effect=[{'status':'completed_unverified','answer':'Opened.'},
                                     {'status':'verified','answer':'Clicked.'}])
            self.assertEqual(run_plan(mode,None,job,hub,['Open the browser','Click Save'],runner)['status'],
                             'completed_unverified')

    def test_named_destination_must_be_actual_page_not_search_results(self):
        from jarvis_freefall_intent import named_destination,destination_matches
        task='open google maps and play around with it'
        self.assertEqual(named_destination(task),'google maps')
        self.assertFalse(destination_matches('google maps','Google Maps - Google Search - Google Chrome'))
        self.assertEqual(named_destination('open my application page and fill it'),'')
        evidence={'desktop_action':'{"ok":true}','desktop_query':'{"window":"Coffee shops - Google Search - Google Chrome"}'}
        self.assertTrue(action_gap(task,evidence,'Done.'))
        evidence['desktop_query']='{"window":"Waterloo - Google Maps - Google Chrome"}'
        self.assertFalse(action_gap(task,evidence,'Done.'))


if __name__=='__main__':unittest.main()
