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
            def request(self,*_a,**_kw):
                self.turn+=1
                if self.turn==1:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m1','type':'function',
                        'function':{'name':'desktop_inspect','arguments':'{}'}}]},'finish_reason':'tool_calls'}]}
                if self.turn==2:
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'m2','type':'function',
                        'function':{'name':'desktop_action','arguments':json.dumps({'action':'click','x':100,'y':150})}}]},'finish_reason':'tool_calls'}]}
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
            json.dumps({'ok':True}),
            json.dumps({'window':'Google Maps','scope':'content','controls':[
                {'name':'Choose starting point','type':'ComboBox','x':100,'y':100,'value':''},
                {'name':'Choose destination','type':'ComboBox','x':100,'y':150,'value':'33 Dunfield Ave'}]}),
        ]
        try:
            with patch.object(ws2,'_dispatch',side_effect=inspects) as disp:
                model=MapsCorrectionModel()
                agent=JarvisAgent(model,ws2,'Inspect Google Maps and fix the destination',self.state/'task_maps.json',6)
                agent.inspect_existing_page=True
                out=agent.run()
            self.assertEqual(model.turn,4,out)
            self.assertEqual(disp.call_count,3)
            self.assertIn('33 Dunfield Ave',out['answer'])
        finally:ws2.db.close()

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


if __name__=='__main__':unittest.main()
