"""Regression tests for ordered Freefall tool execution and browser reuse."""
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jarvis import JarvisAgent
from jarvis_freefall import FreefallMode
from jarvis_freefall_browser import BrowserLauncher, browser_request, navigation_url
from jarvis_freefall_plan import linearize, run_plan
from jarvis_freefall_tools import workspace_result
from jarvis_tools import JarvisWorkspace, tools_for


def job(text):
    return SimpleNamespace(id='task',text=text,history=[],cancel=threading.Event())


class AgenticTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)/'workspace';self.root.mkdir()
        self.state=Path(self.temp.name)/'state'
        self.mode=FreefallMode(self.root)
        self.hub=SimpleNamespace(freefall=self.mode,stop=threading.Event(),progress=Mock())

    def tearDown(self):
        self.temp.cleanup()

    def test_lichess_and_google_speech_variants(self):
        for text in ('open lichess','open lichess.org','open lichess on gogole',
                     'open lichess in google chrome'):
            with self.subTest(text=text):
                self.assertEqual(browser_request(text)['url'],'https://lichess.org/')
        self.assertEqual(linearize('open lichess on gogole and play a game on it'),
                         ['open lichess on gogole','play a game on it'])
        self.assertEqual(linearize('research cats and dogs'),['research cats and dogs'])

    def test_plan_stops_on_failure_and_carries_context(self):
        calls=[]
        def step(api,current,hub):
            calls.append(current)
            return {'status':'completed' if len(calls)==1 else 'incomplete','answer':'Result '+str(len(calls))}
        result=run_plan(self.mode,None,job('test'),self.hub,['open lichess','click button','send email'],step)
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[1].history[-1]['request'],'open lichess')
        self.assertTrue(calls[1].browser_opened)
        self.assertEqual(result['status'],'incomplete')
        phases=[json.loads(s)['phase'] for s in (self.mode.state/'task-events.jsonl').read_text().splitlines()]
        self.assertEqual(phases[:5],['understanding','acknowledged','performing','monitoring','step_completed'])

    def test_open_then_play_lichess_does_not_open_extra_tabs(self):
        self.mode.browser=SimpleNamespace(run=Mock(return_value={'status':'completed_unverified','answer':'Opened.'}))
        self.mode.tool_runner=Mock(return_value={'status':'incomplete','answer':'Could not verify completion.'})
        result=self.mode.run(None,job('open lichess on gogole and play a game on it'),self.hub)
        self.mode.browser.run.assert_called_once()
        self.assertEqual(result['status'],'incomplete')
        self.mode.tool_runner.assert_called_once()
        self.assertIn('Could not verify',result['answer'])

    def test_agent_route_uses_jarvis_tools(self):
        self.mode.tool_runner=Mock(return_value={'status':'completed','answer':'Checked.'})
        result=self.mode.run(None,job('click the search button on the current browser page'),self.hub)
        self.assertEqual(result['answer'],'Checked.')
        self.mode.tool_runner.assert_called_once()
        self.assertFalse(self.mode.desktop.lock.locked())

    def test_saved_route_skips_agent_and_requires_route_evidence(self):
        self.mode.browser=SimpleNamespace(run=Mock(return_value={'status':'completed_unverified'}))
        self.mode.tool_runner=Mock()
        controls=[{'type':'Edit','name':'Starting point Home'},
                  {'type':'Edit','name':'Destination Work'}]
        view={'window':'Google Maps - Google Chrome','controls':controls}
        with patch('jarvis_desktop.semantic',return_value=view), patch.object(threading.Event,'wait',return_value=False):
            for request in ('go to google maps and directfrom home to work',
                            'go on google map and setup from my home to my work',
                            'on google maps give me direction from my home to my work',
                            'direct from my home to my work'):
                with self.subTest(request=request):
                    controls[:]=[{'type':'Edit','name':'Starting point Home'},
                                 {'type':'Edit','name':'Destination Work'}]
                    result=self.mode.run(None,job(request),self.hub)
                    self.assertEqual(result['status'],'completed_unverified')
                    controls.append({'type':'Button','name':'25 min (12 km)'})
                    result=self.mode.run(None,job(request),self.hub)
                    self.assertEqual(result['status'],'completed')
                    self.assertIn('25 min',result['answer'])
        self.mode.tool_runner.assert_not_called()
        self.assertEqual(self.mode.browser.run.call_args.args[0]['url'],
                         'https://www.google.com/maps/dir/?api=1&origin=home&destination=work')

    def test_explicit_saved_route_bypasses_chat_intent_classification(self):
        self.mode.browser=SimpleNamespace(run=Mock(return_value={'status':'completed_unverified'}))
        self.mode.tool_runner=Mock(side_effect=AssertionError('direct route fell through to agent'))
        request='go to google maps and give me the direction from home to work'
        with patch('jarvis_freefall_plan.semantic_route', return_value='chat'), \
             patch('jarvis_desktop.semantic', return_value={'window':'Google Maps - Chrome','controls':[]}):
            result=self.mode.run(None,job(request),self.hub)
        self.mode.browser.run.assert_called_once()
        self.assertEqual(self.mode.browser.run.call_args.args[0]['route_places'],('home','work'))
        self.mode.tool_runner.assert_not_called()
        self.assertEqual(result['status'],'completed_unverified')

    def test_maps_navigation_reaches_agent_as_complete_request(self):
        self.mode.browser=SimpleNamespace(run=Mock(side_effect=AssertionError('navigation bypassed agent')))
        self.mode.tool_runner=Mock(return_value={'status':'incomplete','answer':'Destination needs checking.'})
        for request in ('go to google map and direct to work from my current location',
                        'open google maps and navigate to the place I mentioned from here',
                        'go on google maps and direct to 33 dunfield in toronto'):
            with self.subTest(request=request):
                self.mode.tool_runner.reset_mock()
                result=self.mode.run(None,job(request),self.hub)
                self.assertEqual(result['status'],'incomplete')
                self.mode.tool_runner.assert_called_once()
                self.assertIn(request, str(self.mode.tool_runner.call_args))
        self.mode.browser.run.assert_not_called()

    def test_saved_route_verification_reads_paginated_combobox_values(self):
        from jarvis_freefall_browser import verify_maps_route
        pages={0:{'window':'Google Maps - Google Chrome','controls':[
            {'type':'ComboBox','name':'Choose starting point','value':'Home'},
            {'type':'ComboBox','name':'Choose destination','value':'Work'}], 'next_offset':2},
            2:{'window':'Google Maps - Google Chrome','controls':[
                {'type':'Button','name':'25 min (12 km)'}], 'next_offset':None}}
        def query(_op,args,_cancel):return pages[args['offset']]
        with patch('jarvis_desktop.semantic',side_effect=query), patch.object(threading.Event,'wait',return_value=False):
            request={'route_places':('home','work')}
            self.assertEqual(verify_maps_route(request,threading.Event())['status'],'completed')
            pages[0]['controls'][1]['value']='Home'
            self.assertEqual(verify_maps_route(request,threading.Event())['status'],'completed_unverified')
            pages[0]['controls'][1]['value']='Work'
            pages[2]['controls']=[]
            self.assertEqual(verify_maps_route(request,threading.Event())['status'],'completed_unverified')

    def test_maps_agent_success_claim_without_route_evidence_is_not_reported(self):
        self.mode.tool_runner=Mock(return_value={'status':'completed_unverified',
            'answer':'I can see the directions have been set up. The task is complete.'})
        result=self.mode.run(None,job('open google maps and navigate to the place I mentioned from here'),self.hub)
        self.assertEqual(result['status'],'incomplete')
        self.assertIn('could not independently confirm',result['answer'])
        self.assertNotIn('task is complete',result['answer'])

    def test_phone_capability_uses_live_setup_not_model_guess(self):
        self.mode.tool_runner=Mock(side_effect=AssertionError('model should not guess phone capabilities'))
        with patch('jarvis_phone.get_phone_status_info', return_value={
            'credentials_set':False, 'from_number_set':False, 'allowed_numbers':[], 'configured':False}), \
             patch.dict('os.environ', {'JARVIS_TWILIO_TWIML_URL':''}):
            result=self.mode.run(None,job('can you make phone calls now'),self.hub)
        self.assertEqual(result['status'],'incomplete')
        self.assertIn('not ready',result['answer'])
        self.assertIn('calling provider credentials',result['answer'])
        self.assertIn('real call has not been verified',result['answer'])
        self.mode.tool_runner.assert_not_called()

    def test_phone_action_exposes_phone_tools_to_the_agent(self):
        from jarvis_tool_routing import suggested_groups
        self.assertIn('phone', suggested_groups('call my phone'))
        self.assertIn('phone', suggested_groups('hang up the call'))
        self.assertNotIn('phone', suggested_groups('call the Python function'))
        ws=JarvisWorkspace(self.root,self.state,True,desktop=False)
        try:
            agent=JarvisAgent(Mock(),ws,'call my phone',self.state/'phone.json',4)
            names={t['function']['name'] for t in agent.tools}
            self.assertIn('start_phone_call',names)
            self.assertIn('phone_call_status',names)
        finally:ws.db.close()

    def test_repeated_urls_and_existing_tab_navigation(self):
        opener=Mock(return_value=True)
        browser=BrowserLauncher(open_url=opener)
        cancel=threading.Event()
        browser.run({'url':'https://lichess.org/','video':False},cancel)
        browser.run({'url':'https://lichess.org/','video':False,'browser':'chrome'},cancel)
        opener.assert_called_once()
        ws=JarvisWorkspace(self.root,self.state,True,desktop=True)
        ws.freefall=True;ws.freefall_browser_opened=True;ws.cancel=cancel
        try:
            with patch('jarvis_desktop.navigate',return_value={'ok':True}) as navigate:
                self.assertIn('existing browser tab',ws.call('open_url',{'url':'https://lichess.org/'}))
                self.assertTrue(ws.call('open_url',{'url':'https://lichess.org/'}).startswith('Repeated'))
                navigate.assert_called_once_with('https://lichess.org/')
            self.assertTrue(ws.desktop_needs_check)
            with patch('jarvis_desktop.inspect',return_value={'window':'Browser'}):
                ws.call('desktop_inspect',{})
            self.assertFalse(ws.desktop_needs_check)
        finally:ws.db.close()

    def test_browser_reuses_session_after_deduplication_window(self):
        clock=Mock(side_effect=[0,0,100,100])
        opener=Mock(return_value=True)
        browser=BrowserLauncher(open_url=opener,clock=clock)
        cancel=threading.Event()
        with patch('jarvis_desktop.navigate',return_value={'ok':True}) as navigate:
            browser.run({'url':'https://lichess.org/','video':False,'reuse':True},cancel)
            browser.run({'url':'https://example.com/','video':False,'reuse':True},cancel)
            opener.assert_called_once()
            navigate.assert_called_once_with('https://example.com/')

    def test_research_uses_jarvis_and_requires_web_evidence(self):
        self.mode.tool_options={'web':True}
        self.mode.tool_runner=Mock(return_value={'status':'completed','answer':'Sources found.'})
        self.assertEqual(self.mode.run(None,job('Research Lichess'),self.hub)['answer'],'Sources found.')
        self.mode.tool_runner.assert_called_once()
        success={'status':'completed_unverified','answer':'Done.'}
        self.assertEqual(workspace_result(success,{},'Research Lichess')['status'],'incomplete')

    def test_visual_inspection_uses_shared_vision(self):
        ws=JarvisWorkspace(self.root,self.state,True,desktop=True)
        ws.freefall=True;ws.cancel=threading.Event()
        ws.vision_api=SimpleNamespace(stream_chat=Mock(return_value={
            'choices':[{'message':{'content':'A browser is open.'}}]}))
        try:
            with patch('jarvis_desktop.snapshot',return_value='data:image/jpeg;base64,abc'):
                result=ws.call('desktop_look',{'question':'What is open?'})
            self.assertEqual(result,'A browser is open.')
            payload=ws.vision_api.stream_chat.call_args.args[1]
            self.assertEqual(payload['messages'][1]['content'][0]['image_url']['url'],'data:image/jpeg;base64,abc')
        finally:ws.db.close()

    def test_browser_tabs_list_switch_and_verify(self):
        ws=JarvisWorkspace(self.root,self.state,True,desktop=True)
        ws.freefall=True
        try:
            with patch('jarvis_desktop.tabs',side_effect=[{'tabs':[{'title':'Application','window':'Chrome'}]},
                    {'selected':'Application','verified':False}]) as tabs:
                self.assertIn('Application',ws.call('browser_tabs',{}))
                self.assertFalse(getattr(ws,'desktop_needs_check',False))
                self.assertIn('Application',ws.call('browser_tabs',{'title':'Application','window':'Chrome'}))
                self.assertTrue(ws.desktop_needs_check)
                tabs.assert_any_call('Application','Chrome')
        finally:ws.db.close()

    def test_fill_field_uses_accessible_name_and_requires_inspection(self):
        ws=JarvisWorkspace(self.root,self.state,True,desktop=True)
        ws.freefall=True
        try:
            with patch('jarvis_desktop.form_field',return_value={'field':'School','verified':True}) as fill:
                self.assertIn('true',ws.call('desktop_fill_field',{'name':'School','value':'Waterloo'}))
                fill.assert_called_once_with('School','Waterloo')
                self.assertTrue(ws.desktop_needs_check)
            success={'status':'completed_unverified','answer':'Done.'}
            self.assertEqual(workspace_result(success,{'desktop_fill_field':'{"verified":true}'},'Fill in the form'),success)
        finally:ws.db.close()

    def test_public_search_reports_provider_failure(self):
        from jarvis_tools import search_links
        from jarvis_web_search import search
        with patch('jarvis_tools.fetch',side_effect=OSError('DNS unavailable')):
            result=search('Lichess',search_links,environ={})
        self.assertIn('public_fallback',result['failed_providers'])

    def test_desktop_repeated_actions_do_not_fire(self):
        ws=JarvisWorkspace(self.root,self.state,True,desktop=True)
        ws.freefall=True
        try:
            with patch('jarvis_desktop.snapshot',return_value='same frame'), \
                    patch('jarvis_desktop.action',return_value={'ok':True}) as action:
                click={'op':'click','x':10,'y':20}
                self.assertIn('true',ws.call('desktop_action',click))
                self.assertTrue(ws.call('desktop_action',click).startswith('Repeated'))
                self.assertTrue(ws.call('desktop_action',{'op':'hotkey','keys':['ctrl','t']}).startswith('Repeated'))
                action.assert_called_once()
        finally:ws.db.close()

    def test_tool_selection_and_no_fake_action_success(self):
        names={t['function']['name'] for t in tools_for(web=True,desktop=True)}
        self.assertTrue({'web_search','web_fetch','desktop_action','desktop_look','open_url'}<=names)
        success={'status':'completed_unverified','answer':'Done.'}
        self.assertEqual(workspace_result(success,{},'Click the button')['status'],'incomplete')
        self.assertEqual(workspace_result(success,{'desktop_action':'{"ok": true}'},'Click the button'),success)
        for url in ('file:///tmp/a','https://user:pass@example.com','https://example.com/ bad'):
            with self.assertRaises(ValueError):navigation_url(url)

    def test_agent_selects_tools_and_runs_one_call_per_turn(self):
        class Model:
            def __init__(self):self.turn=0
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'test'}
                if path=='/tokenize':return {'tokens':[1]}
                self.turn+=1
                def call(name,args):
                    return {'id':str(self.turn)+name,'type':'function',
                            'function':{'name':name,'arguments':json.dumps(args)}}
                if self.turn==1: calls=[call('desktop_inspect',{}),call('desktop_action',{'op':'click','x':1,'y':1})]
                elif self.turn==2:
                    return {'choices':[{'message':{'content':'You need to click it. The goal is now complete.'},'finish_reason':'stop'}]}
                elif self.turn==3:calls=[call('desktop_action',{'op':'click','x':1,'y':1})]
                elif self.turn==4:calls=[call('desktop_inspect',{})]
                else:return {'choices':[{'message':{'content':'The button was clicked.'},'finish_reason':'stop'}]}
                return {'choices':[{'message':{'content':'','tool_calls':calls},'finish_reason':'tool_calls'}]}
        ws=JarvisWorkspace(self.root,self.state,True,web=True,desktop=True)
        ws.freefall=True
        seen=[]
        def dispatch(name,args):
            seen.append(name)
            return '{"ok":true}'
        try:
            with patch.object(ws,'_dispatch',side_effect=dispatch):
                agent=JarvisAgent(Model(),ws,'Click the search button on the browser page',self.state/'task.json',8)
                self.assertIn('web_search',{t['function']['name'] for t in agent.tools})
                result=agent.run()
            self.assertEqual(seen,['desktop_inspect','desktop_action','desktop_inspect'])
            self.assertEqual(result['status'],'completed_unverified')
        finally:ws.db.close()

    def test_existing_browser_is_inspected_before_search(self):
        class Model:
            def __init__(self):self.turn=0;self.offered=[]
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'test'}
                if path=='/tokenize':return {'tokens':[1]}
                self.offered.append({t['function']['name'] for t in data['tools']})
                self.turn+=1
                if self.turn==1:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'inspect','type':'function',
                        'function':{'name':'desktop_inspect','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                return {'choices':[{'message':{'content':'I could not find the requested page.'},'finish_reason':'stop'}]}
        ws=JarvisWorkspace(self.root,self.state,True,web=True,desktop=True);ws.freefall=True
        model=Model()
        try:
            with patch.object(ws,'_dispatch',return_value='{"window":"Browser","controls":[]}'):
                agent=JarvisAgent(model,ws,'Inspect my browser page',self.state/'task.json',4)
                agent.inspect_existing_page=True
                agent.run()
            self.assertIn('desktop_inspect',model.offered[0])
            self.assertNotIn('web_search',model.offered[0])
            self.assertIn('web_search',model.offered[1])
        finally:ws.db.close()

    def test_google_maps_direct_and_single_segment_dir_guard(self):
        from jarvis_freefall_browser import maps_dir_url_error
        from jarvis_freefall_intent import desktop_intent
        from jarvis_desktop_cycle import compact_view
        req=browser_request('go on google maps and direct to 33 dunfield in toronto')
        self.assertIsNotNone(req)
        self.assertIn('api=1',req['url'])
        self.assertIn('destination=33+dunfield+in+toronto',req['url'])
        self.assertNotIn('origin=',req['url'])
        self.assertTrue(desktop_intent('go on google maps and direct to 33 dunfield in toronto'))
        bad='https://www.google.com/maps/dir/33+Dunfield+Ave,+Toronto,+ON'
        err=maps_dir_url_error(bad)
        self.assertIn('STARTING point',err)
        self.assertIn('api=1&destination=',err)
        self.assertEqual(maps_dir_url_error(req['url']),'')
        self.assertEqual(maps_dir_url_error('https://www.google.com/maps/dir//33+Dunfield+Ave'),'')
        self.assertEqual(maps_dir_url_error('https://www.google.com/maps/dir/Union+Station/CN+Tower'),'')
        ws=JarvisWorkspace(self.root,self.state,True,desktop=True)
        ws.freefall=True;ws.cancel=threading.Event()
        try:
            with patch('jarvis_freefall_browser.shared_browser') as sb:
                out=ws.call('open_url',{'url':bad})
                self.assertTrue(out.startswith('ERROR:'))
                self.assertIn('destination=',out)
                sb.assert_not_called()
        finally:ws.db.close()
        view=json.loads(compact_view({'window':'Google Maps','scope':'content','controls':[
            {'name':'Choose starting point','type':'ComboBox','x':100,'y':100,'value':'33 Dunfield Ave'},
            {'name':'Choose destination','type':'ComboBox','x':100,'y':150,'value':''}]}))
        self.assertEqual(view['controls'][0][4]['value'],'33 Dunfield Ave')
        self.assertEqual(view['controls'][1][4]['value'],'')
        class MapsCorrectionModel:
            def __init__(self):
                self.calls=[]
                self.turn=0
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'test'}
                if path=='/tokenize':return {'tokens':[1]}
                self.turn+=1
                if self.turn==1:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m1','type':'function',
                        'function':{'name':'desktop_inspect','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                if self.turn==2:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m2','type':'function',
                        'function':{'name':'desktop_fill_fields','arguments':json.dumps({'fields':[{'name':'Choose starting point','value':''},{'name':'Choose destination','value':'33 Dunfield Ave'}]})}}]},'finish_reason':'tool_calls'}]}
                if self.turn==3:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m3','type':'function',
                        'function':{'name':'desktop_inspect','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                return {'choices':[{'message':{'content':'Corrected destination to 33 Dunfield Ave and verified on screen.'},'finish_reason':'stop'}]}
        ws2=JarvisWorkspace(self.root,self.state,True,web=True,desktop=True);ws2.freefall=True
        ws2.cancel=threading.Event()
        inspects=[
            json.dumps({'window':'Google Maps','scope':'content','controls':[
                {'name':'Choose starting point','type':'ComboBox','x':100,'y':100,'value':'33 Dunfield Ave'},
                {'name':'Choose destination','type':'ComboBox','x':100,'y':150,'value':''}]}),
            json.dumps({'complete':True,'fields':[{'name':'Choose starting point','verified':True},{'name':'Choose destination','verified':True}]}),
            json.dumps({'window':'Google Maps','scope':'content','controls':[
                {'name':'Choose starting point','type':'ComboBox','x':100,'y':100,'value':''},
                {'name':'Choose destination','type':'ComboBox','x':100,'y':150,'value':'33 Dunfield Ave'}]}),
        ]
        try:
            with patch.object(ws2,'_dispatch',side_effect=inspects) as disp:
                model=MapsCorrectionModel()
                agent=JarvisAgent(model,ws2,'Inspect the browser page and enter the destination',self.state/'task_maps.json',6)
                agent.inspect_existing_page=True
                out=agent.run()
            self.assertEqual(model.turn,4,out)
            self.assertEqual(disp.call_count,3)
            self.assertEqual(disp.call_args_list[1].args[0], 'desktop_fill_fields')
            self.assertEqual(disp.call_args_list[1].args[1]['fields'][1]['value'], '33 Dunfield Ave')
            self.assertIn('33 Dunfield Ave',out['answer'])
        finally:ws2.db.close()

    def test_google_maps_misplaced_origin_prompts_correction_and_reverification(self):
        class MisplacedMapsModel:
            def __init__(self):
                self.turn=0
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'test'}
                if path=='/tokenize':return {'tokens':[1]}
                self.turn+=1
                if self.turn==1:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m1','type':'function',
                        'function':{'name':'desktop_inspect','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                if self.turn==2:
                    return {'choices':[{'message':{'content':'Entered 33 Dunfield Ave.'},'finish_reason':'stop'}]}
                if self.turn==3:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m2','type':'function',
                        'function':{'name':'desktop_fill_fields','arguments':json.dumps({'fields':[{'name':'Choose starting point','value':''},{'name':'Choose destination','value':'33 Dunfield Ave'}]})}}]},'finish_reason':'tool_calls'}]}
                if self.turn==4:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m3','type':'function',
                        'function':{'name':'desktop_look','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                if self.turn==5:
                    return {'choices':[{'message':{'content':'Done.'},'finish_reason':'stop'}]}
                if self.turn==6:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m4','type':'function',
                        'function':{'name':'desktop_inspect','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                return {'choices':[{'message':{'content':'Corrected destination to 33 Dunfield Ave and verified.'},'finish_reason':'stop'}]}
        ws=JarvisWorkspace(self.root,self.state,True,web=True,desktop=True);ws.freefall=True
        ws.cancel=threading.Event()
        responses=[
            json.dumps({'window':'Google Maps','scope':'content','controls':[
                {'name':'Choose starting point','type':'ComboBox','x':100,'y':100,'value':'33 Dunfield Ave'},
                {'name':'Choose destination','type':'ComboBox','x':100,'y':150,'value':''}]}),
            json.dumps({'complete':True,'fields':[{'name':'Choose starting point','verified':True},{'name':'Choose destination','verified':True}]}),
            json.dumps({'description':'Google Maps window'}),
            json.dumps({'window':'Google Maps','scope':'content','controls':[
                {'name':'Choose starting point','type':'ComboBox','x':100,'y':100,'value':''},
                {'name':'Choose destination','type':'ComboBox','x':100,'y':150,'value':'33 Dunfield Ave'}]}),
        ]
        try:
            with patch.object(ws,'_dispatch',side_effect=responses) as disp:
                model=MisplacedMapsModel()
                agent=JarvisAgent(model,ws,'Inspect the browser page and enter the destination 33 Dunfield Ave',self.state/'task_maps_misplaced.json',10)
                agent.inspect_existing_page=True
                out=agent.run()
            self.assertEqual(out['status'],'completed_unverified',out)
            self.assertEqual(model.turn,7,out)
            self.assertEqual(disp.call_count,4)
            self.assertIn('33 Dunfield Ave',out['answer'])
        finally:ws.db.close()

    def test_password_field_value_never_reaches_observation(self):
        from types import SimpleNamespace
        from jarvis_desktop_semantic import query
        class FakeChild:
            def __init__(self,name,ctype,is_pw,val,raise_pw=False):
                self._name=name;self._ctype=ctype;self._is_pw=is_pw;self._val=val;self._raise_pw=raise_pw
                self.element_info=SimpleNamespace(name=name,control_type=ctype,
                    element=self)
            @property
            def CurrentIsPassword(self):
                if self._raise_pw:raise RuntimeError('COM failure')
                return self._is_pw
            def is_visible(self):return True
            def is_enabled(self):return True
            def rectangle(self):return SimpleNamespace(left=10,top=10,right=110,bottom=40,width=lambda:100,height=lambda:30)
            def get_value(self):return self._val
        class FakeWindow:
            def window_text(self):return 'Login'
            def descendants(self):
                return [
                    FakeChild('Username','Edit',False,'alice'),
                    FakeChild('Password','Edit',True,'super-secret-pw'),
                    FakeChild('PIN','Edit',False,'9999',raise_pw=True),
                ]
        res=query(None,lambda _ui:FakeWindow())
        names={r['name']:r for r in res['controls']}
        self.assertEqual(names['Username'].get('value'),'alice')
        self.assertNotIn('Password',names)
        self.assertNotIn('PIN',names)
        self.assertNotIn('super-secret-pw',json.dumps(res))
        self.assertNotIn('9999',json.dumps(res))

    def test_google_maps_trailing_origin_and_personal_destination_delegate_to_agent(self):
        self.assertIsNone(browser_request('go to google map and direct to work from my current location'))
        self.assertIsNone(browser_request('open google maps and navigate to my office from here'))
        req=browser_request('go to google map and direct to 33 dunfield ave from my current location')
        self.assertIsNotNone(req)
        self.assertIn('destination=33+dunfield+ave',req['url'])
        self.assertNotIn('origin=',req['url'])
        req2=browser_request('go to google map and direct to union station from 33 dunfield ave')
        self.assertIsNotNone(req2)
        self.assertIn('destination=union+station',req2['url'])
        self.assertIn('origin=33+dunfield+ave',req2['url'])

        class ResolvedWorkModel:
            def __init__(self):
                self.turn=0
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'test'}
                if path=='/tokenize':return {'tokens':[1]}
                self.turn+=1
                if self.turn==1:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'w1','type':'function',
                        'function':{'name':'open_url','arguments':json.dumps({'url':'https://www.google.com/maps/dir/?api=1&destination=100+King+St+W,+Toronto'})}}]},'finish_reason':'tool_calls'}]}
                if self.turn==2:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'w2','type':'function',
                        'function':{'name':'desktop_query','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                return {'choices':[{'message':{'content':'Directions set from your current location to 100 King St W, Toronto.'},'finish_reason':'stop'}]}

        ws=JarvisWorkspace(self.root,self.state,True,web=True,desktop=True)
        ws.freefall=True;ws.cancel=threading.Event()
        query_out=json.dumps({'window':'Google Maps','scope':'content','controls':[
            {'name':'Choose starting point','type':'ComboBox','x':100,'y':100,'value':''},
            {'name':'Choose destination','type':'ComboBox','x':100,'y':150,'value':'100 King St W, Toronto'}]})
        try:
            with patch('jarvis_freefall_browser.shared_browser') as sb, patch.object(ws,'_dispatch',return_value=query_out):
                sb.return_value.run.return_value={'status':'completed_unverified','answer':'Opened the page in your browser.'}
                model=ResolvedWorkModel()
                agent=JarvisAgent(model,ws,'go to google map and direct to work from my current location',self.state/'work_task.json',6)
                agent.run()
            self.assertEqual(agent.status,'completed_unverified',agent.answer)
            self.assertEqual(model.turn,3,agent.answer)
        finally:ws.db.close()

    def test_repeated_desktop_windows_call_is_suppressed_and_stopped(self):
        class LoopDesktopWindowsModel:
            def __init__(self):
                self.turn=0;self.tool_sets=[]
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'test'}
                if path=='/tokenize':return {'tokens':[1]}
                self.turn+=1
                self.tool_sets.append([t['function']['name'] for t in (data or {}).get('tools',[])])
                return {'choices':[{'message':{'content':'','tool_calls':[{'id':f'dw{self.turn}','type':'function',
                    'function':{'name':'desktop_windows','arguments':'{"op":"list"}'}}]},'finish_reason':'tool_calls'}]}

        ws=JarvisWorkspace(self.root,self.state,True,web=True,desktop=True)
        ws.freefall=True;ws.cancel=threading.Event()
        listing=json.dumps({'windows':[{'handle':11,'title':'J.A.R.V.I.S. V31 | Command Center'}],'foreground_handle':11,'next_offset':None})
        try:
            with patch.object(ws,'_dispatch',return_value=listing):
                model=LoopDesktopWindowsModel()
                agent=JarvisAgent(model,ws,'go to my google maps',self.state/'dw_loop.json',20)
                agent.run()
            self.assertEqual(agent.status,'incomplete')
            self.assertIn('Stopped repeated tool calls',agent.answer)
            self.assertLessEqual(model.turn,6)
            self.assertNotIn('desktop_windows',model.tool_sets[3])
        finally:ws.db.close()

    def test_multi_action_direct_requests_linearize_without_dropping_steps(self):
        import jarvis_freefall_tools as jft
        vol={'pct':50,'muted':False}
        def fake_read():return vol['pct'],vol['muted']
        def fake_write(*,percent=None,mute=None):
            if percent is not None:vol['pct']=percent
            if mute is not None:vol['muted']=mute
        with patch('jarvis_freefall_plan.semantic_route',return_value='native'), \
             patch.object(jft,'_read_system_volume',side_effect=fake_read), \
             patch.object(jft,'_write_system_volume',side_effect=fake_write), \
             patch.object(jft,'launch_app',return_value={'status':'completed_unverified','answer':'Requested Windows to open notepad.'}) as launch:
            res=self.mode.run(None,job('Turn the volume down a bit and open notepad'),self.hub)
            self.assertEqual(vol['pct'],40)
            self.assertIn('40%',res['answer'])
            launch.assert_called_once()
            res2=self.mode.run(None,job('Turn the volume down a bit and tell me my battery level'),self.hub)
            self.assertEqual(vol['pct'],30)
            self.assertIn('30%',res2['answer'])
            self.assertRegex(res2['answer'],r'(?i)battery')

    def test_non_action_chat_guards_and_direct_request_safety(self):
        import jarvis_freefall_tools as jft
        from jarvis_fast_math import answer as fast_math
        with patch('jarvis_freefall_chat.answer',return_value={'status':'completed','answer':'Info.'}) as chat_answer, \
             patch('jarvis_freefall_plan.semantic_route',return_value='native'), \
             patch.object(jft,'_write_system_volume') as vol_write:
            for prompt in (
                'can you tell me how to set volume to 50',
                'explain how to mute the speakers',
                'never search youtube',
                'stop opening chrome',
                'why is my battery draining fast?',
                'how to rename a file in windows',
            ):
                with self.subTest(prompt=prompt):
                    res=self.mode.run(None,job(prompt),self.hub)
                    self.assertEqual(res['status'],'completed')
            vol_write.assert_not_called()
            self.assertEqual(chat_answer.call_count,6)

        # Dates, ratios, code filenames, and multi-action tails must not be hijacked by direct_request.
        for prompt in (
            'what is 2026-01-01?',
            'what is 24/7?',
            'what is 50/50?',
            'check why battery.py fails',
            'calculate 15*12 and enter it into the open google doc',
            'find the 5 largest files in C:\\tmp and delete them',
            'rename a.txt to b.txt and open b.txt',
            'delete old.txt and open notepad',
        ):
            with self.subTest(direct_guard=prompt):
                self.assertIsNone(jft.direct_request(self.mode,None,job(prompt),self.hub))

        # Fast math handles comma-grouped percentages.
        res=fast_math("What's 18% of 2,450, plus 37")
        self.assertIsNotNone(res)
        self.assertEqual(res['status'],'verified')
        self.assertIn('478',res['answer'])

    def test_natural_volume_unquoted_desktop_file_and_app_request_guards(self):
        import jarvis_freefall_tools as jft
        vol={'pct':50,'muted':False}
        def fake_read():return vol['pct'],vol['muted']
        def fake_write(*,percent=None,mute=None):
            if percent is not None:vol['pct']=percent
            if mute is not None:vol['muted']=mute
        with patch.object(jft,'_read_system_volume',side_effect=fake_read), \
             patch.object(jft,'_write_system_volume',side_effect=fake_write):
            res=jft.direct_request(self.mode,None,job('turn off the sound'),self.hub)
            self.assertEqual(res['status'],'completed');self.assertTrue(vol['muted'])
            res=jft.direct_request(self.mode,None,job('turn on the sound'),self.hub)
            self.assertEqual(res['status'],'completed');self.assertFalse(vol['muted'])
            res=jft.direct_request(self.mode,None,job('silence the audio'),self.hub)
            self.assertEqual(res['status'],'completed');self.assertTrue(vol['muted'])
            res=jft.direct_request(self.mode,None,job('set volume to 35% and unmute'),self.hub)
            self.assertEqual(res['status'],'completed');self.assertEqual(vol['pct'],35);self.assertFalse(vol['muted'])
            res=jft.direct_request(self.mode,None,job('turn volume down and mute'),self.hub)
            self.assertEqual(res['status'],'completed');self.assertEqual(vol['pct'],20);self.assertTrue(vol['muted'])

        # Unquoted desktop file creation writes exact text into sandboxed USERPROFILE/Desktop.
        with tempfile.TemporaryDirectory() as tmp:
            desktop=Path(tmp)/'Desktop';desktop.mkdir()
            with patch.dict('os.environ',{'USERPROFILE':tmp}), \
                 patch.object(jft,'reveal_changed_paths',return_value=[]):
                res=jft.direct_request(self.mode,None,job('create a file notes.txt on my desktop saying hi there'),self.hub)
                self.assertEqual(res['status'],'completed')
                self.assertEqual((desktop/'notes.txt').read_text(encoding='utf-8'),'hi there')

        # app_request handles aliases/filler and rejects non-app/multi-clause prompts.
        self.assertEqual(jft.app_request('open vscode right now'),'vscode')
        self.assertEqual(jft.app_request('launch notepad please'),'notepad')
        for bad in ('run the unit tests','start a timer for 5 minutes','open notepad, then type hello','open the door'):
            with self.subTest(bad_app=bad):
                self.assertIsNone(jft.app_request(bad))

    def test_tool_request_recognizes_local_data_and_organization(self):
        from jarvis_freefall_tools import tool_request
        for prompt in (
            'check how many lines are in jarvis.py',
            'summarize the columns in report.csv',
            'organize the files in my downloads folder by file type',
            'move all pdf files into a pdfs subfolder',
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(tool_request(prompt),'workspace')
        for non_tool in ('how to rename a file','can you tell me how to check lines in a file'):
            with self.subTest(non_tool=non_tool):
                self.assertIsNone(tool_request(non_tool))


if __name__=='__main__':unittest.main()

