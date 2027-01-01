import contextlib
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jarvis_freefall import FreefallMode, control_command
from jarvis_freefall_chat import answer
from jarvis_freefall_conversation import DirectedSpeech
from jarvis_freefall_tools import (app_request, research, retry_request, tool_request, script_request,
                                  workspace_result, workspace_task, relevant_sources, rewrite_query)
from jarvis_ui import Hub, run_engine


FAILED_REQUEST=('go and research how to setup a tradidng account and whats the best '
                'tradding account for personal use for an 18 year old')
CORRECTION='you are in freefall yes you can perform these actions'


def make_job(text,history=()):
    return SimpleNamespace(text=text,history=list(history),cancel=threading.Event(),checkpoint=None)


class FreefallToolTests(unittest.TestCase):
    def setUp(self):
        self.hub=Hub()
        self.mode=FreefallMode('.')
        self.hub.freefall=self.mode
        self.mode.control('Freefall on')
        self.mode.tool_options={'web':True,'commands':True,'write':True}

    def test_logged_failure_routes_to_research_and_correction_retries(self):
        history=[{'request':FAILED_REQUEST,'answer':'I cannot conduct live research.',
                  'status':'incomplete'}]
        self.assertEqual(tool_request(FAILED_REQUEST),'research')
        self.assertEqual(retry_request(CORRECTION,history),FAILED_REQUEST)
        with patch('jarvis_freefall_tools.research',return_value={'status':'completed','answer':'Sourced'}) as search:
            result=self.mode.run(SimpleNamespace(),make_job(CORRECTION,history),self.hub)
        self.assertEqual(result['answer'],'Sourced')
        self.assertEqual(search.call_args.args[1].text,FAILED_REQUEST)
        self.assertTrue(search.call_args.kwargs['enabled'])

    def test_mode_status_uses_runtime_state(self):
        for phrase in ('Are you in Freefall?', 'What mode are you in?', 'You are in Freefall'):
            self.assertEqual(control_command(phrase),'freefall_status')
            self.assertEqual(self.mode.control(phrase),'Freefall mode is on.')
        self.mode.control('Freefall off')
        self.assertEqual(self.mode.control('Are you in Freefall?'),'Freefall mode is off.')

    def test_capabilities_and_disabled_permissions_are_real(self):
        self.mode.tool_runner=Mock()
        result=self.mode.run(SimpleNamespace(),make_job('Can you run code?'),self.hub)
        self.assertIn('Freefall is active',result['answer'])
        self.assertIn('run workspace commands',result['answer'])
        self.mode.tool_options={'web':False,'commands':False,'write':False}
        self.assertIn('disabled',self.mode.run(SimpleNamespace(),make_job('Run my script'),self.hub)['answer'])
        self.assertIn('disabled',self.mode.run(SimpleNamespace(),make_job(FAILED_REQUEST),self.hub)['answer'])
        self.assertIn('disabled',self.mode.run(SimpleNamespace(),make_job('Create a Python app'),self.hub)['answer'])
        self.mode.tool_runner.assert_not_called()

    def test_search_uses_real_results_and_ignores_generated_links(self):
        job=make_job('Research Python documentation')
        search=Mock(return_value={'results':[{'title':'Python docs','url':'https://docs.python.org/',
                                              'snippet':'Python documentation'}]})
        synth=Mock(return_value={'status':'completed','answer':'Read https://invented.example/ for details.'})
        result=research(None,job,self.hub,enabled=True,answer=synth,search=search)
        search.assert_called_once_with('Python documentation')
        self.assertNotIn('invented.example',result['answer'])
        self.assertIn('https://docs.python.org/',result['answer'])
        self.assertEqual(synth.call_args.kwargs['evidence'][0]['title'],'Python docs')
        synth.reset_mock()
        result=research(None,job,self.hub,enabled=True,answer=synth,search=lambda _: {'results':[]})
        self.assertEqual(result['status'],'incomplete');synth.assert_not_called()

    def test_grounded_prompt_and_no_unverified_speech_stream(self):
        def stream(path,payload,timeout,on_delta):
            self.assertIn('ACTIVE',payload['messages'][0]['content'])
            self.assertIn('only the supplied search results',payload['messages'][0]['content'])
            self.assertIn('docs.python.org',str(payload['messages']))
            on_delta(2,1,'An unverified draft.',{})
            return {'choices':[{'message':{'content':'A grounded answer.'},'finish_reason':'stop'}]}
        with patch.object(self.hub,'progress') as progress:
            result=answer(SimpleNamespace(stream_chat=stream),make_job('Research Python'),self.hub,
                          evidence=[{'url':'https://docs.python.org/'}])
        self.assertEqual(result['answer'],'A grounded answer.')
        self.assertFalse(any(c.args[0]=='freefall_chat_delta' for c in progress.call_args_list))

    def test_search_rejects_unrelated_results_and_can_repair_typoes(self):
        rows=[{'title':'Welcome to Python.org','url':'https://python.org/','snippet':'Python downloads'},
              {'title':'pathlib Python documentation','url':'https://docs.python.org/pathlib','snippet':'Paths'}]
        self.assertEqual(relevant_sources('Python pathlib official documentation',rows),[rows[1]])
        def stream(path,payload,timeout,on_delta):
            return {'choices':[{'message':{'content':'trading account 18 Canada'}}]}
        result=rewrite_query(SimpleNamespace(stream_chat=stream),'tradidng account for 18 year old',
                             make_job('test'),self.hub)
        self.assertEqual(result,'trading account 18')

    def test_false_search_access_denial_uses_actual_excerpts(self):
        search=lambda _: {'results':[{'title':'Python pathlib','url':'https://docs.python.org/pathlib',
                                       'snippet':'Object-oriented filesystem paths.'}]}
        synth=lambda *a,**k: {'status':'completed','answer':'I cannot access the documentation.'}
        result=research(None,make_job('Research Python pathlib'),self.hub,enabled=True,answer=synth,search=search)
        self.assertIn('Object-oriented filesystem paths.',result['answer'])
        self.assertNotIn('cannot access',result['answer'])

    def test_comparison_requires_independent_sources(self):
        synth=Mock()
        search=lambda _: {'results':[{'title':'Trading account','url':'https://example.org/account',
                                       'snippet':'Trading account information'}]}
        result=research(None,make_job('Research the best trading account'),self.hub,
                        enabled=True,answer=synth,search=search)
        self.assertEqual(result['status'],'incomplete')
        self.assertIn('\n\nSources\n',result['answer'])
        synth.assert_not_called()

    def test_search_can_be_stopped_while_waiting(self):
        entered=threading.Event();release=threading.Event();job=make_job('Research Python pathlib')
        def search(_):
            entered.set();release.wait(3);return {'results':[]}
        errors=[]
        def run():
            try:research(None,job,self.hub,enabled=True,answer=Mock(),search=search)
            except InterruptedError:errors.append('stopped')
        thread=threading.Thread(target=run);thread.start()
        try:
            self.assertTrue(entered.wait(2));job.cancel.set();thread.join(2)
            self.assertEqual(errors,['stopped'])
        finally:release.set();thread.join(2)

    def test_execution_requires_a_tool_receipt(self):
        success={'status':'completed_unverified','answer':'Done'}
        self.assertEqual(workspace_result(success,{},'Run my script')['status'],'incomplete')
        self.assertEqual(workspace_result(success,{'run_project':'exit=1\nError'},'Run my script')['status'],'incomplete')
        self.assertEqual(workspace_result(success,{'run_project':'exit=0\n42'},'Run my script'),success)
        self.assertEqual(workspace_task('Please go and build a game'),'build a game')
        self.assertEqual(script_request('Run the Python script at "my file.py"'),'my file.py')

    def test_windows_app_launch_is_direct_and_respects_read_only(self):
        self.assertEqual(app_request('Open the calculator'),'calculator')
        self.mode.popen=Mock()
        result=self.mode.run(SimpleNamespace(),make_job('Open the calculator'),self.hub)
        self.assertEqual(result['status'],'completed_unverified')
        self.assertTrue(self.mode.popen.call_args.args[0][0].endswith('calc.exe'))
        self.mode.allow_control=False;self.mode.popen.reset_mock()
        self.assertEqual(self.mode.run(SimpleNamespace(),make_job('Open Notepad'),self.hub)['status'],'incomplete')
        self.mode.popen.assert_not_called()

    def test_no_implicit_retry_of_side_effects(self):
        history=[{'request':'Run my script','answer':'The command failed.','status':'incomplete'}]
        self.assertIsNone(retry_request(CORRECTION,history))
        self.assertEqual(retry_request('Try again',history),'Run my script')
        self.assertTrue(DirectedSpeech().accepts('go and research Python documentation'))

    def test_engine_wires_real_workspace_command(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'workspace';root.mkdir()
            state=Path(temp)/'state';state.mkdir()
            (root/'hello.py').write_text('print(6 * 7)\n',encoding='utf8')
            self.hub.prepared=(root,root,state,{},None)
            args=SimpleNamespace(port=1,allow_commands=True,allow_web=True,read_only=False,
                                 budget_min=1,steps=4,rounds=1,allow_desktop=False,allow_system_read=False)
            @contextlib.contextmanager
            def server(*_):
                self.hub.stop.set();yield SimpleNamespace(profile={})
            execute=Mock(return_value={'status':'completed_unverified','answer':'Done'})
            run_engine(self.hub,args,self.hub.prepared,execute,server,None)
            self.hub.stop.clear()
            result=self.mode.run(SimpleNamespace(),make_job('run hello.py'),self.hub)
            self.assertEqual(result['status'],'completed_unverified',result)
            self.assertIn('42',result['answer'])
            execute.assert_not_called()
            result=self.mode.run(SimpleNamespace(),make_job('run my script'),self.hub)
            self.assertEqual(result['status'],'incomplete')
            self.assertTrue(execute.call_args.kwargs['freefall'])

    def test_direct_calculator_returns_exact_result(self):
        from jarvis_freefall_tools import direct_request
        result=direct_request(self.mode,None,make_job('Open calculator and compute 17 * 23'),self.hub)
        self.assertEqual(result['answer'], '17 * 23 = 391')

    def test_largest_files_root_and_recursive(self):
        from jarvis_freefall_tools import direct_request
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'small.js').write_bytes(b'a')
            (root/'large.tmp').write_bytes(b'a'*30)
            (root/'sub').mkdir()
            (root/'sub'/'largest.css').write_bytes(b'a'*50)
            base=f'Find the 5 largest files in {root}'
            result=direct_request(self.mode,None,make_job(base),self.hub)
            self.assertIn('large.tmp: 30 bytes', result['answer'])
            self.assertNotIn('largest.css', result['answer'])
            result=direct_request(self.mode,None,make_job(base+' recursively'),self.hub)
            self.assertLess(result['answer'].index('largest.css'),result['answer'].index('large.tmp'))


    def test_safe_rename_and_delete_require_confirmation_and_verify(self):
        from jarvis_freefall_tools import direct_request
        with tempfile.TemporaryDirectory(dir=r'E:\workspace') as tmp:
            folder=Path(tmp)/'jarvis-test'
            folder.mkdir()
            notes=folder/'notes.txt'
            notes.write_text('hello',encoding='utf-8')
            renamed=folder/'notes_old.txt'

            res=direct_request(None,None,SimpleNamespace(text=f'rename {notes} to notes_old.txt'),None)
            self.assertEqual(res['status'],'completed')
            self.assertFalse(notes.exists())
            self.assertTrue(renamed.exists())

            unconfirmed=direct_request(None,None,SimpleNamespace(text=f'delete {folder}'),None)
            self.assertEqual(unconfirmed['status'],'incomplete')
            self.assertIn('Confirmation required',unconfirmed['answer'])
            self.assertTrue(folder.exists())

            confirmed=direct_request(None,None,SimpleNamespace(text=f'confirm delete {folder}'),None)
            self.assertEqual(confirmed['status'],'completed')
            self.assertFalse(folder.exists())

    def test_casual_volume_commands_adjust_and_verify_readback(self):
        import jarvis_freefall_tools as jft
        state = {'pct': 40, 'muted': False}
        def fake_read():
            return state['pct'], state['muted']
        def fake_write(*, percent=None, mute=None):
            if percent is not None: state['pct'] = percent
            if mute is not None: state['muted'] = mute
        with patch.object(jft, '_read_system_volume', side_effect=fake_read), \
             patch.object(jft, '_write_system_volume', side_effect=fake_write):
            res = jft.direct_request(None, None, SimpleNamespace(text='Turn the volume down a bit'), None)
            self.assertEqual(res['status'], 'completed')
            self.assertEqual(state['pct'], 30)
            self.assertIn('30%', res['answer'])

            res_up = jft.direct_request(None, None, SimpleNamespace(text='turn up the volume'), None)
            self.assertEqual(res_up['status'], 'completed')
            self.assertEqual(state['pct'], 45)

            res_q = jft.direct_request(None, None, SimpleNamespace(text="what's the volume level?"), None)
            self.assertEqual(res_q['status'], 'completed')
            self.assertIn('45%', res_q['answer'])

        # Mismatched read-back must report incomplete rather than claiming success
        with patch.object(jft, '_read_system_volume', side_effect=[(40, False), (40, False)]), \
             patch.object(jft, '_write_system_volume'):
            bad = jft.direct_request(None, None, SimpleNamespace(text='Turn the volume down a bit'), None)
            self.assertEqual(bad['status'], 'incomplete')

        with patch.object(jft, '_read_system_volume', side_effect=OSError('COM initialization denied')):
            failed = jft.direct_request(None, None, SimpleNamespace(text='turn volume up'), None)
        self.assertEqual(failed['status'], 'incomplete')
        self.assertIn('COM initialization denied', failed['answer'])

    def test_maps_route_verifier_requires_requested_endpoint_pair(self):
        from jarvis_freefall_browser import verify_maps_route
        controls = [
            {'type':'Edit','name':'Starting point','value':'Home'},
            {'type':'ComboBox','name':'Destination','value':'Wrong place'},
            {'type':'Text','name':'Walking, 12 min · 0.8 mi'},
        ]
        with patch('jarvis_desktop.semantic', return_value={'window':'Google Maps - Chrome','controls':controls}):
            result = verify_maps_route({'route_places':('Home','Work')}, threading.Event())
        self.assertEqual(result['status'], 'completed_unverified')

        controls[1]['value'] = 'Work'
        controls[2]['name'] = 'Walking, 12 min'
        with patch('jarvis_desktop.semantic', return_value={'window':'Google Maps - Chrome','controls':controls}):
            result = verify_maps_route({'route_places':('Home','Work')}, threading.Event())
        self.assertEqual(result['status'], 'completed_unverified')

        controls[2]['name'] = 'Walking, 12 min · 0.8 mi'
        with patch('jarvis_desktop.semantic', return_value={'window':'Google Maps - Chrome','controls':controls}):
            result = verify_maps_route({'route_places':('Home','Work')}, threading.Event())
        self.assertEqual(result['status'], 'completed')

    def test_maps_walking_directions_intent_and_route_verification(self):
        from jarvis_freefall_intent import desktop_intent
        from jarvis_freefall_tools import workspace_result
        req = 'Find a coffee shop near downtown on Google Maps and show me the walking directions'
        self.assertTrue(desktop_intent(req))
        # Unverified claim without route summary does not set maps_verified
        unverified = workspace_result(
            {'status': 'completed_unverified', 'answer': 'Opened Google Maps.'},
            {'desktop_action': '{"ok": true}', 'desktop_query': '{"window": "Google Maps - Chrome", "controls": []}'},
            req,
        )
        self.assertFalse(unverified.get('maps_verified'))
        # Verified route summary sets maps_verified
        verified = workspace_result(
            {'status': 'completed', 'answer': 'Walking directions take 12 min (0.9 km).'},
            {'desktop_action': '{"ok": true}',
             'desktop_query': '{"window": "Google Maps - Chrome", "controls": [{"name": "Walking, 12 min (0.9 km)", "type": "Button"}]}'},
            req,
        )
        self.assertTrue(verified.get('maps_verified'))
        wrong_mode = workspace_result(
            {'status': 'completed', 'answer': 'Driving route takes 12 min (0.9 km).'},
            {'desktop_query': '{"window": "Google Maps - Chrome", "controls": [{"name": "Driving, 12 min (0.9 km)", "type": "Button"}]}'},
            req,
        )
        self.assertFalse(wrong_mode.get('maps_verified'))

    def test_workspace_result_reveals_changed_files_when_enabled(self):
        from jarvis_freefall_tools import workspace_result
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'notes.txt'
            p.write_text('hello', encoding='utf-8')
            mock_popen = Mock()
            res = workspace_result(
                {'status': 'completed_unverified', 'answer': 'Created notes.txt.', 'changed_paths': [str(p)]},
                {'write_file': 'ok'},
                'Create notes.txt',
                reveal=True,
                popen=mock_popen,
            )
            mock_popen.assert_called_once_with(['explorer.exe', '/select,' + str(p.resolve())])
            self.assertEqual(res['revealed_paths'], [str(p.resolve())])
            self.assertIn('Opened File Explorer at', res['answer'])

    def test_research_stopping_to_ask_permission_is_incomplete(self):
        from jarvis_freefall_tools import workspace_result
        res = workspace_result(
            {'status': 'completed_unverified',
             'answer': 'Python 3.15.3 is latest. Would you like me to fetch the actual release notes page?'},
            {'web_search': '{"results": []}'},
            "Look up the latest stable Python version and summarize what's new.",
        )
        self.assertEqual(res['status'], 'incomplete')

    def test_find_files_falls_back_to_repo_root_for_system_read(self):
        from jarvis_tools import JarvisWorkspace
        with tempfile.TemporaryDirectory() as ws_tmp, tempfile.TemporaryDirectory() as st_tmp:
            ws = JarvisWorkspace(Path(ws_tmp), Path(st_tmp), system_read=True)
            try:
                hits = ws.call('find_files', {'query': 'PROJECT_GRAPH.md'})
                self.assertIn('PROJECT_GRAPH.md', hits)
            finally:
                ws.db.close()

    def test_named_place_directions_without_google_maps_word(self):
        from jarvis_freefall_browser import direct_maps_route, maps_navigation_request, verify_maps_route
        req = 'Jarvis, get directions from Central Park to Times Square'
        self.assertTrue(maps_navigation_request(req))
        route = direct_maps_route(req)
        self.assertIsNotNone(route)
        self.assertEqual(route['route_places'], ('Central Park', 'Times Square'))
        self.assertIn('destination=Times+Square', route['url'])
        self.assertIn('origin=Central+Park', route['url'])

        self.assertFalse(maps_navigation_request('How do I get directions from Central Park to Times Square?'))
        self.assertIsNone(direct_maps_route('How do I get directions from Central Park to Times Square?'))
        self.assertIsNone(direct_maps_route('get directions from Central Park to my house'))

        hw = direct_maps_route('get directions from home to work')
        self.assertEqual(hw['route_places'], ('home', 'work'))
        hw_the = direct_maps_route('go to google maps and give me the direction from home to work')
        self.assertIsNotNone(hw_the)
        self.assertEqual(hw_the['route_places'], ('home', 'work'))

        controls = [
            {'type': 'ComboBox', 'name': 'Choose starting point', 'value': 'Central Park, New York, NY'},
            {'type': 'ComboBox', 'name': 'Choose destination', 'value': 'Times Square, Manhattan, NY'},
            {'type': 'Button', 'name': 'Walking, 28 min (1.4 mi)'},
        ]
        with patch('jarvis_desktop.semantic', return_value={'window': 'Google Maps - Chrome', 'controls': controls}):
            self.assertEqual(verify_maps_route(route, threading.Event())['status'], 'completed')

        controls[1]['value'] = 'Bryant Park, New York, NY'
        with patch('jarvis_desktop.semantic', return_value={'window': 'Google Maps - Chrome', 'controls': controls}), \
             patch.object(threading.Event, 'wait', return_value=False):
            self.assertEqual(verify_maps_route(route, threading.Event())['status'], 'completed_unverified')

    def test_workspace_alias_resolution_and_missing_directory_reporting(self):
        from jarvis_freefall_tools import list_directory_request, workspace_result
        from jarvis_tools import JarvisWorkspace
        with tempfile.TemporaryDirectory() as ws_tmp, tempfile.TemporaryDirectory() as st_tmp:
            ws_root = Path(ws_tmp)
            state = Path(st_tmp)
            (ws_root / 'reverse_string.py').write_text('print(1)', encoding='utf-8')
            sub = ws_root / 'jarvis-test'
            sub.mkdir()
            (sub / 'notes.txt').write_text('ok', encoding='utf-8')

            ws = JarvisWorkspace(ws_root, state, system_read=True)
            try:
                self.assertIn('notes.txt', ws.call('list_files', {'path': '/workspace/jarvis-test'}))
                missing = ws.call('list_files', {'path': '/workspace/jarvis'})
                self.assertIn('Directory not found:', missing)
                self.assertIn(str((ws_root / 'jarvis').resolve()), missing)
            finally:
                ws.db.close()

            missing_res = list_directory_request(
                'Jarvis, list all files in the /workspace/jarvis directory',
                ws_root, state, system_read=True,
            )
            self.assertEqual(missing_res['status'], 'incomplete')
            self.assertIn(str((ws_root / 'jarvis').resolve()), missing_res['answer'])
            self.assertNotIn('reverse_string.py', missing_res['answer'])

            found_res = list_directory_request(
                'Jarvis, list all files in the /workspace/jarvis-test directory',
                ws_root, state, system_read=True,
            )
            self.assertEqual(found_res['status'], 'completed')
            self.assertIn('notes.txt', found_res['answer'])

            guarded = workspace_result(
                {'status': 'completed_unverified', 'answer': 'Here are the files in the workspace root: reverse_string.py'},
                {'list_files': f"ERROR: ValueError: Directory not found: {(ws_root / 'jarvis').resolve()}"},
                'Jarvis, list all files in the /workspace/jarvis directory',
            )
            self.assertEqual(guarded['status'], 'incomplete')
            self.assertNotIn('reverse_string.py', guarded['answer'])


if __name__=='__main__':unittest.main()
