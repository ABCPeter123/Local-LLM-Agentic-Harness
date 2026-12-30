"""Capability contracts and simulated execution through the shared JARVIS registry."""
import json
import tempfile
import threading
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

from jarvis import JarvisAgent,TOOL_GROUPS
from jarvis_tools import JarvisWorkspace,tools_for
from jarvis_desktop_tools import SEMANTIC
from jarvis_desktop_semantic import query,read_text,control,windows,wait_for,fill_fields
from jarvis_freefall_tools import action_gap
from jarvis_freefall_chat import route


class Control:
    def __init__(self,name,kind='Button',enabled=True,password=False):
        self.element_info=SimpleNamespace(name=name,control_type=kind,
                                          element=SimpleNamespace(CurrentIsPassword=password))
        self.enabled=enabled;self.value='';self.invoked=0
        self.iface_toggle=SimpleNamespace(CurrentToggleState=0,Toggle=self.toggle)
    def rectangle(self):
        return SimpleNamespace(left=0,right=80,top=0,bottom=40,width=lambda:80,height=lambda:40)
    def is_visible(self):return True
    def is_enabled(self):return self.enabled
    def invoke(self):self.invoked+=1
    def toggle(self):self.iface_toggle.CurrentToggleState=1-self.iface_toggle.CurrentToggleState
    def set_edit_text(self,value):self.value=value
    def get_value(self):return self.value


class Window:
    def __init__(self,children,handle=10):
        self.children=children;self.handle=handle
    def window_text(self):return 'Fixture application'
    def descendants(self):return self.children


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.button=Control('Save')
        self.checkbox=Control('Notifications','CheckBox')
        self.name=Control('Name','Edit')
        self.city=Control('City','Edit')
        self.password=Control('Password','Edit',password=True)
        self.window=Window([self.button,self.checkbox,self.name,self.city,self.password,Control('Account ready','Text')])
        self.foreground=lambda ui:self.window

    def test_named_query_and_pagination(self):
        result=query(None,self.foreground,limit=2)
        self.assertEqual([r['name'] for r in result['controls']],['Save','Notifications'])
        self.assertEqual(result['next_offset'],2)
        second=query(None,self.foreground,offset=2)
        self.assertNotIn('Password',[r['name'] for r in second['controls']])
        self.assertEqual(query(None,self.foreground,'save','Button')['controls'][0]['name'],'Save')

    def test_read_text_does_not_read_input_values(self):
        self.name.value='PRIVATE';self.password.value='SECRET'
        text=read_text(None,self.foreground)['text']
        self.assertIn('Account ready',text)
        self.assertNotIn('PRIVATE',text);self.assertNotIn('SECRET',text)

    def test_browser_content_scope_ignores_toolbar(self):
        doc=Control('Page','Document');doc.descendants=lambda:[Control('Results','Text'),Control('Search','Button')]
        doc.rectangle=lambda:SimpleNamespace(width=lambda:1000,height=lambda:800)
        browser=Window([Control('Reload'),doc]);browser.window_text=lambda:'Search - Google Chrome'
        browser.descendants=lambda control_type=None:[doc] if control_type=='Document' else browser.children
        fg=lambda ui:browser
        self.assertEqual([r['name'] for r in query(None,fg,scope='content')['controls']],['Results','Search'])
        self.assertIn('Reload',[r['name'] for r in query(None,fg)['controls']])
        self.assertNotIn('Reload',read_text(None,fg)['text'])

    def test_query_pagination_stops_inspecting_after_page(self):
        controls=[Control(str(i)) for i in range(20)]
        for item in controls:item.is_visible=Mock(return_value=True)
        result=query(None,lambda ui:Window(controls),limit=3)
        self.assertEqual(result['next_offset'],3)
        self.assertEqual(sum(c.is_visible.call_count for c in controls),4)

    def test_key_aliases_and_tab_guard_normalization(self):
        from jarvis_desktop import normalize_keys
        self.assertEqual(normalize_keys(['Return']),['enter'])
        self.assertEqual(normalize_keys('Control+L'),['ctrl','l'])
        self.assertEqual(normalize_keys(['ArrowDown']),['down'])
        with self.assertRaisesRegex(ValueError,'enter'):normalize_keys(['Invalid'])

    def test_semantic_invoke_and_repeatable_checkbox_state(self):
        self.assertFalse(control(None,self.foreground,'Save','Button','invoke')['verified'])
        self.assertEqual(self.button.invoked,1)
        checked=control(None,self.foreground,'Notifications','CheckBox','check')
        self.assertTrue(checked['verified'])
        self.assertEqual(checked['toggle_state'],1)
        control(None,self.foreground,'Notifications','CheckBox','check')
        self.assertEqual(self.checkbox.iface_toggle.CurrentToggleState,1)
        self.assertEqual(query(None,self.foreground,'Notifications')['controls'][0]['toggle_state'],1)
        self.assertTrue(control(None,self.foreground,'Notifications','CheckBox','uncheck')['verified'])

    def test_ambiguous_or_disabled_targets_never_invoke(self):
        self.window.children.append(Control('Save'))
        with self.assertRaises(ValueError):control(None,self.foreground,'Save','Button','invoke')
        self.assertEqual(self.button.invoked,0)
        self.window.children=[self.button];self.button.enabled=False
        with self.assertRaises(ValueError):control(None,self.foreground,'Save','Button','invoke')

    def test_password_skipped_and_duplicate_fields_preflight(self):
        with self.assertRaises(ValueError):fill_fields(None,self.foreground,[{'name':'Name','value':'A'},{'name':'Password','value':'B'}])
        self.assertEqual(self.name.value,'')
        with self.assertRaises(ValueError):fill_fields(None,self.foreground,[{'name':'Name','value':'A'},{'name':'name','value':'B'}])
        self.assertEqual(self.name.value,'')

    def test_batch_fill_verified_and_no_submit(self):
        result=fill_fields(None,self.foreground,[{'name':'Name','value':'Alice'},{'name':'City','value':'Waterloo'}])
        self.assertTrue(result['complete'])
        self.assertEqual(self.city.value,'Waterloo')
        self.assertNotIn('Alice',json.dumps(result))
        self.assertEqual(self.button.invoked,0)

    def test_batch_fill_combo_fields_and_verify(self):
        start=Control('Starting point','ComboBox');start.value='33 Dunfield'
        end=Control('Destination','ComboBox')
        self.window.children.extend([start,end])
        result=fill_fields(None,self.foreground,[{'name':'Starting point','value':''},
                                                 {'name':'Destination','value':'33 Dunfield'}])
        self.assertTrue(result['complete'])
        self.assertEqual((start.value,end.value),('', '33 Dunfield'))

    def test_batch_partial_failure_reported(self):
        self.city.get_value=lambda:'unchanged'
        result=fill_fields(None,self.foreground,[{'name':'Name','value':'Alice'},{'name':'City','value':'Waterloo'}])
        self.assertFalse(result['complete'])
        self.assertTrue(result['fields'][0]['verified'])
        self.assertFalse(result['fields'][1]['verified'])

    def test_foreground_change_prevents_action(self):
        current=Mock(side_effect=[self.window,Window([],99)])
        with self.assertRaises(ValueError):control(None,current,'Save','Button','invoke')
        self.assertEqual(self.button.invoked,0)

    def test_wait_for_expected_state(self):
        result=wait_for(None,self.foreground,'Account ready','Text',1)
        self.assertTrue(result['found'])
        with patch('jarvis_desktop_semantic.time.monotonic',side_effect=[0,2]):
            with self.assertRaises(ValueError):wait_for(None,self.foreground,'Missing','Text',1)

    def test_targeted_uia_without_foreground(self):
        from jarvis_desktop import _semantic
        ui=Mock()
        self.window.is_visible=lambda:True
        ui.Desktop.return_value.window.return_value.wrapper_object.return_value=self.window
        with patch('jarvis_desktop.libraries',return_value=(Mock(),ui)),              patch('jarvis_desktop.foreground_window',side_effect=ValueError('Windows has no foreground window')) as fg:
            observed=_semantic('query',{'window_handle':10,'name':'Save'})
            self.assertEqual(observed['controls'][0]['name'],'Save')
            receipt=_semantic('control',{'window_handle':10,'name':'Save','control_type':'Button','op':'invoke'})
            self.assertEqual(receipt['target_handle'],10)
            self.assertEqual(self.button.invoked,1)
            fg.assert_not_called()

    def test_physical_input_refuses_wrong_window(self):
        from jarvis_desktop import _action
        mouse=Mock()
        with patch('jarvis_desktop.libraries',return_value=(mouse,Mock())),              patch('jarvis_desktop.foreground_window',return_value=self.window):
            with self.assertRaises(ValueError):_action('click',x=10,y=10,guard_tabs=True,target_handle=99)
            mouse.click.assert_not_called()

    def test_windows_list_and_verified_focus(self):
        window=Mock(handle=31)
        window.window_text.return_value='Other application';window.is_visible.return_value=True
        ui=Mock();ui.Desktop.return_value.windows.return_value=[window]
        result=windows(ui,lambda _:window)
        self.assertEqual(result['windows'][0]['handle'],31)
        self.assertTrue(windows(ui,lambda _:window,handle=31)['verified'])
        window.set_focus.assert_called_once()
        with self.assertRaises(ValueError):windows(ui,lambda _:window,handle=999)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'project';self.root.mkdir()
        self.state=Path(tmp.name)/'state'
        self.ws=JarvisWorkspace(self.root,self.state,True,commands=True,web=True,desktop=True)
        self.addCleanup(self.ws.db.close)

    def test_all_definitions_grouped_and_on_demand(self):
        names={t['function']['name'] for t in tools_for(True,True,{'fixture':{}},True,True)}
        self.assertLessEqual(names,set().union(*TOOL_GROUPS.values()))
        agent=JarvisAgent(None,self.ws,'Calculate 2+2',self.state/'task.json',8)
        agent.enable_tool_group('desktop_query')
        self.assertIn('desktop_query',{t['function']['name'] for t in agent.tools})
        agent.enable_tool_group('all')
        self.assertEqual({t['function']['name'] for t in agent.tools},
                         {t['function']['name'] for t in agent.available_tools}|{'enable_tool_group'})

    def test_permission_boundaries(self):
        self.ws.desktop=False;self.ws.allow_write=False;self.ws.web=False
        self.assertTrue(self.ws.call('desktop_query',{}).startswith('ERROR'))
        self.assertTrue(self.ws.call('workspace_mkdir',{'path':'test'}).startswith('ERROR'))
        self.assertTrue(self.ws.call('web_links',{'url':'https://example.com'}).startswith('ERROR'))
        definitions={t['function']['name'] for t in tools_for()}
        self.assertFalse(set(SEMANTIC)&definitions)
        self.assertNotIn('workspace_copy',definitions)

    def test_semantic_mutation_requires_observation_and_passes_cancellation(self):
        self.ws.freefall=True;self.ws.cancel=threading.Event()
        with patch('jarvis_desktop.semantic',return_value={'verified':False}) as mocked:
            self.ws.call('desktop_control',{'name':'Save','control_type':'Button','op':'invoke'})
            self.assertTrue(self.ws.desktop_needs_check)
            self.assertEqual(self.ws.desktop_revision,1)
            self.ws.call('desktop_query',{'name':'Saved'})
            self.assertFalse(self.ws.desktop_needs_check)
            self.assertIs(mocked.call_args.args[2],self.ws.cancel)
        self.ws.cancel.set()
        self.assertIn('stopped',self.ws.call('desktop_wait',{'name':'Saved'}).lower())

    def test_missing_foreground_auto_binds_unique_relevant_browser(self):
        self.ws.freefall=True;self.ws.task='Open the browser and interact with the map'
        listing={'windows':[{'handle':11,'title':'Other app'},{'handle':22,'title':'Map - Google Chrome'}],
                 'foreground_handle':None,'next_offset':None}
        with patch('jarvis_desktop.semantic',side_effect=[listing,{'controls':[{'name':'Zoom'}]},
                    {'operation':'invoke','verified':False}]) as mocked:
            result=json.loads(self.ws.call('desktop_windows',{}))
            self.assertEqual(result['target_handle'],22)
            self.ws.call('desktop_query',{'name':'Zoom'})
            self.ws.call('desktop_control',{'name':'Zoom','control_type':'Button','op':'invoke'})
            self.assertEqual(mocked.call_args_list[1].args[1]['window_handle'],22)
            self.assertEqual(mocked.call_args_list[2].args[1]['window_handle'],22)

    def test_target_choice_never_guesses_ambiguous_browser(self):
        from jarvis_desktop_tools import preferred_window
        rows=[{'handle':1,'title':'Maps - Google Chrome'},{'handle':2,'title':'Mail - Microsoft Edge'}]
        self.assertIsNone(preferred_window('Open my browser',rows))
        self.assertEqual(preferred_window('Open Maps in my browser',rows)['handle'],1)

    def test_jarvis_windows_are_never_implicitly_selected(self):
        from jarvis_desktop_tools import preferred_window,is_jarvis_window
        rows=[{'handle':1,'title':'JARVIS floating replies'},
              {'handle':2,'title':'J.A.R.V.I.S. V31 | Command Center - Google Chrome'}]
        self.assertTrue(all(is_jarvis_window(row['title']) for row in rows))
        self.assertIsNone(preferred_window('open google maps in my browser',rows))
        rows.append({'handle':3,'title':'Maps - Google Chrome'})
        self.assertEqual(preferred_window('open google maps in my browser',rows)['handle'],3)

    def test_dashboard_navigation_opens_a_tab_without_overwriting_jarvis(self):
        from jarvis_desktop import _navigate
        dashboard=Mock(handle=22);dashboard.window_text.return_value='J.A.R.V.I.S. V31 | Command Center - Google Chrome'
        mouse=Mock()
        with patch('jarvis_desktop.libraries',return_value=(mouse,Mock())), \
             patch('jarvis_desktop.foreground_window',return_value=dashboard), \
             patch('jarvis_desktop.target_window',return_value=dashboard), \
             patch('webbrowser.open',return_value=True) as opened:
            result=_navigate('https://example.com/',target_handle=22)
        self.assertTrue(result['new_tab'])
        opened.assert_called_once_with('https://example.com/',new=2)
        mouse.hotkey.assert_not_called()

    def test_foreground_jarvis_overlay_is_not_used_for_semantic_queries(self):
        from jarvis_desktop import _semantic
        overlay=Mock();overlay.window_text.return_value='JARVIS floating replies'
        with patch('jarvis_desktop.libraries',return_value=(Mock(),Mock())), \
             patch('jarvis_desktop.foreground_window',return_value=overlay):
            with self.assertRaisesRegex(ValueError,'JARVIS is foreground'):_semantic('query',{})

    def test_window_target_and_tab_selection_bind_future_calls(self):
        self.ws.freefall=True
        with patch('jarvis_desktop.semantic',side_effect=[{'handle':42,'operation':'target','verified':True},
                   {'controls':[]}]) as mocked:
            self.ws.call('desktop_windows',{'handle':42,'op':'target'})
            self.ws.call('desktop_query',{})
            self.assertEqual(mocked.call_args.args[1]['window_handle'],42)
        with patch('jarvis_desktop.tabs',return_value={'selected':'Map','handle':51,'verified':True}):
            self.ws.call('browser_tabs',{'title':'Map'})
        self.assertEqual(self.ws.desktop_target,51)
        self.assertTrue(action_gap('switch windows',{'desktop_windows':'{"operation":"target","verified":true}'},'Done'))

    def test_screen_failure_does_not_repeat_capture(self):
        self.ws.freefall=True
        with patch('jarvis_desktop.snapshot',side_effect=OSError('screen grab failed')) as snap:
            self.assertIn('semantic',self.ws.call('desktop_look',{'question':'What is visible?'}))
            self.assertIn('unavailable',self.ws.call('desktop_look',{'question':'Look again'}))
            self.assertIn('Physical input unavailable',self.ws.call('desktop_action',{'op':'click','x':10,'y':10}))
            snap.assert_called_once()

    def test_stale_target_recovers_and_unverified_tab_does_not_bind(self):
        self.ws.freefall=True;self.ws.desktop_target=42
        with patch('jarvis_desktop.semantic',side_effect=ValueError('Selected window is unavailable. List windows again.')):
            self.assertIn('unavailable',self.ws.call('desktop_query',{}))
        self.assertEqual(self.ws.desktop_target,0)
        self.assertTrue(self.ws.desktop_foreground_missing)
        with patch('jarvis_desktop.tabs',return_value={'selected':'Map','handle':51,'verified':False}):
            self.assertIn('not confirmed',self.ws.call('browser_tabs',{'title':'Map'}))
        self.assertEqual(self.ws.desktop_target,0)

    def test_receipts_do_not_treat_window_listing_as_action(self):
        self.assertTrue(action_gap('switch windows',{'desktop_windows':'{"windows":[]}'},'Done'))
        self.assertFalse(action_gap('switch windows',{'desktop_windows':'{"operation":"focus","verified":true}'},'Done'))
        self.assertTrue(action_gap('fill form',{'desktop_fill_fields':'{"complete":false}'},'Done'))

    def test_copy_and_table_preview(self):
        (self.root/'data.csv').write_text('city,value\nToronto,1\nWaterloo,2\n',encoding='utf8')
        self.assertIn('Directory exists',self.ws.call('workspace_mkdir',{'path':'reports'}))
        self.assertIn('verified copy',self.ws.call('workspace_copy',{'source':'data.csv','destination':'reports/data.csv'}))
        self.assertEqual((self.root/'reports/data.csv').read_bytes(),(self.root/'data.csv').read_bytes())
        self.assertTrue(self.ws.call('workspace_copy',{'source':'data.csv','destination':'reports/data.csv'}).startswith('ERROR'))
        self.assertTrue(self.ws.call('workspace_copy',{'source':'data.csv','destination':'../outside.csv'}).startswith('ERROR'))
        first=json.loads(self.ws.call('table_preview',{'path':'data.csv','limit':1}))
        self.assertEqual(first['rows'],[['Toronto','1']])
        second=json.loads(self.ws.call('table_preview',{'path':'data.csv','offset':first['next_offset']}))
        self.assertEqual(second['rows'],[['Waterloo','2']])

    def test_public_links_and_cache(self):
        html='<a href="/docs">Documentation</a><a href="javascript:alert(1)">bad</a><a href="https://u:p@example.com/">secret</a>'
        with patch('jarvis_tools.fetch',return_value=html) as fetch:
            self.assertIn('Documentation',self.ws.call('web_fetch',{'url':'https://example.com/'}))
            rows=json.loads(self.ws.call('web_links',{'url':'https://example.com/','query':'doc'}))
            self.assertEqual(rows['links'],[{'title':'Documentation','url':'https://example.com/docs'}])
            fetch.assert_called_once()

    def test_general_prompts_route_to_tools(self):
        for prompt in ('Copy my files','Expand the dropdown','Maximize the window','Fill the form',
                       'Extract data from the report','Upload the document','Toggle notifications'):
            with self.subTest(prompt=prompt):self.assertEqual(route(prompt),'agent')

    def test_desktop_request_switches_from_research_to_real_action(self):
        ws=self.ws;ws.freefall=True
        stages=[('desktop_query',{'name':'Search'}),('web_search',{'query':'unrelated result one'}),
                ('web_search',{'query':'unrelated result two'}),('desktop_control',{'name':'Search','control_type':'Button','op':'invoke'}),
                ('desktop_wait',{'name':'Results'})]
        class Model:
            def __init__(self):self.turn=0
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'fixture'}
                if path=='/tokenize':return {'tokens':[1]}
                if self.turn<len(stages):
                    names={t['function']['name'] for t in data['tools']}
                    if self.turn==0:assert 'web_search' not in names
                    if self.turn==3:assert 'web_search' not in names
                    n,a=stages[self.turn];self.turn+=1
                    assert n in names,n
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':str(self.turn),'type':'function',
                        'function':{'name':n,'arguments':json.dumps(a)}}]},'finish_reason':'tool_calls'}]}
                return {'choices':[{'message':{'content':'Search activated; results appeared.'},'finish_reason':'stop'}]}
        agent=JarvisAgent(Model(),ws,'Click the search button in my browser',self.state/'desktop-task.json',10)
        agent.desktop_goal=True;agent.inspect_existing_page=True
        with patch('jarvis_desktop.semantic',side_effect=[{'controls':[{'name':'Search','type':'Button'}]},
                   {'operation':'invoke','verified':False},{'found':True,'control':{'name':'Results'}}]) as mock,              patch('jarvis_web_search.search',return_value={'results':[]}):
            result=agent.run()
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual([c.args[0] for c in mock.call_args_list],['query','control','wait_for'])

    def test_model_uses_semantic_tools_and_monitors_after_click(self):
        ws=self.ws;ws.freefall=True
        stages=[('desktop_query',{'name':'Save'}),('desktop_control',{'name':'Save','control_type':'Button','op':'invoke'}),
                ('desktop_wait',{'name':'Saved'})]
        class Model:
            def __init__(self):self.turn=0
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'test'}
                if path=='/tokenize':return {'tokens':[1]}
                if self.turn<len(stages):
                    n,a=stages[self.turn];self.turn+=1
                    assert n in {t['function']['name'] for t in data['tools']},n
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':str(self.turn),'type':'function',
                            'function':{'name':n,'arguments':json.dumps(a)}}]},'finish_reason':'tool_calls'}]}
                return {'choices':[{'message':{'content':'The Save button was activated and Saved appeared.'},'finish_reason':'stop'}]}
        with patch('jarvis_desktop.semantic',side_effect=[{'controls':[{'name':'Save','type':'Button'}]},
                   {'operation':'invoke','verified':False},{'found':True,'control':{'name':'Saved'}}]) as mock:
            result=JarvisAgent(Model(),ws,'Click the Save button',self.state/'task.json',8).run()
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual([c.args[0] for c in mock.call_args_list],['query','control','wait_for'])
        self.assertFalse(ws.desktop_needs_check)

    def test_automatic_desktop_cycle_needs_only_action_and_final_model_turns(self):
        ws=self.ws;ws.freefall=True;ws.task='Click Save in my browser'
        class Model:
            def __init__(self):self.turns=0
            def request(self,path,data=None,timeout=300):
                if path=='/apply-template':return {'prompt':'fixture'}
                if path=='/tokenize':return {'tokens':[1]}
                self.turns+=1
                context=json.dumps(data['messages'])
                if self.turns==1:
                    assert 'Initial desktop observations' in context and 'Save' in context
                    return {'choices':[{'message':{'content':'','tool_calls':[{'id':'1','type':'function',
                        'function':{'name':'desktop_control','arguments':json.dumps({'name':'Save','control_type':'Button','op':'invoke'})}}]},'finish_reason':'tool_calls'}]}
                assert 'Automatic post-action desktop observations' in context and 'Saved' in context
                return {'choices':[{'message':{'content':'Saved.'},'finish_reason':'stop'}]}
        model=Model();agent=JarvisAgent(model,ws,ws.task,self.state/'automatic.json',8)
        agent.desktop_goal=True;agent.desktop_cycle=True;agent.inspect_existing_page=True
        with patch('jarvis_desktop.semantic',side_effect=[
            {'windows':[{'handle':22,'title':'Page - Google Chrome'}],'foreground_handle':None,'next_offset':None},
            {'controls':[{'name':'Save','type':'Button'}]},
            {'operation':'invoke','verified':False},
            {'controls':[{'name':'Saved','type':'Text'}]}]) as mock:
            result=agent.run()
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual(model.turns,2)
        self.assertEqual([call.args[0] for call in mock.call_args_list],['windows','query','control','query'])
        self.assertEqual(mock.call_args_list[-1].args[1]['window_handle'],22)
        self.assertFalse(ws.desktop_needs_check)

    def test_automatic_empty_observation_is_not_completion(self):
        from jarvis_desktop_cycle import after_action
        ws=self.ws;ws.freefall=True;ws.desktop_needs_check=True
        agent=JarvisAgent(None,ws,'Click Save in my browser',self.state/'empty.json',8)
        with patch('jarvis_desktop.semantic',return_value={'controls':[]}):
            result=after_action(agent,'desktop_control',{'op':'invoke'},'{"operation":"invoke"}')
        self.assertIn('Automatic post-action',result['content'])
        self.assertTrue(ws.desktop_needs_check)

    def test_unchanged_automatic_observation_requires_specific_verification(self):
        from jarvis_desktop_cycle import after_action
        ws=self.ws;ws.freefall=True;ws.desktop_needs_check=True
        agent=JarvisAgent(None,ws,'Click Save in my browser',self.state/'unchanged.json',8)
        agent.desktop_cycle_view={'controls':[{'name':'Save','type':'Button'}]}
        with patch('jarvis_desktop.semantic',return_value=agent.desktop_cycle_view):
            result=after_action(agent,'desktop_control',{'op':'invoke'},'{"operation":"invoke","verified":false}')
        self.assertIn('unchanged',result['content'])
        self.assertTrue(ws.desktop_needs_check)

    def test_unchanged_observation_does_not_repeat_full_controls(self):
        from jarvis_desktop_cycle import after_action,compact_view
        ws=self.ws;ws.freefall=True;ws.desktop_needs_check=True
        agent=JarvisAgent(None,ws,'Click Save in my browser',self.state/'small.json',8)
        agent.desktop_cycle_view={'controls':[{'name':'A long unchanged toolbar label','type':'Button','x':11,'y':22}]}
        self.assertIn('A long unchanged toolbar label',compact_view(agent.desktop_cycle_view))
        with patch('jarvis_desktop.semantic',return_value=agent.desktop_cycle_view):
            result=after_action(agent,'desktop_control',{'op':'invoke'},'{"verified":false}')
        self.assertNotIn('A long unchanged toolbar label',result['content'])
        self.assertTrue(ws.desktop_needs_check)

    def test_preflight_discovers_named_site_without_an_extra_model_turn(self):
        from jarvis_desktop_cycle import initial_observation
        ws=self.ws;ws.freefall=True;ws.web=True;ws.task='open example maps and play around with it'
        agent=JarvisAgent(None,ws,ws.task,self.state/'destination.json',8)
        agent.inspect_existing_page=True
        with patch('jarvis_desktop.semantic',side_effect=[
            {'windows':[{'handle':22,'title':'Search - Google Chrome'}],'foreground_handle':22,'next_offset':None},
            {'window':'Search - Google Chrome','controls':[{'name':'Search','type':'Edit'}]}]), \
             patch('jarvis_web_search.search',return_value={'results':[{'url':'https://example.com/maps'}]}) as search:
            initial_observation(agent)
        self.assertIn('Requested destination: example maps',agent.groups[-1][0]['content'])
        self.assertIn('https://example.com/maps',agent.groups[-1][0]['content'])
        search.assert_called_once()

    def test_named_target_is_preferred_over_unrelated_foreground(self):
        self.ws.freefall=True;self.ws.task='Click Save in my browser'
        listing={'windows':[{'handle':11,'title':'JARVIS'},{'handle':22,'title':'Page - Google Chrome'}],
                 'foreground_handle':11,'next_offset':None}
        with patch('jarvis_desktop.semantic',return_value=listing):
            result=json.loads(self.ws.call('desktop_windows',{}))
        self.assertEqual(result['target_handle'],22)
        self.assertEqual(result['foreground_handle'],11)

    def test_browser_reuse_passes_selected_window_to_navigation(self):
        ws=self.ws;ws.freefall=True;ws.freefall_browser_opened=True;ws.desktop_target=22
        with patch('jarvis_desktop.navigate',return_value={'ok':True}) as navigate:
            self.assertIn('existing browser tab',ws.call('open_url',{'url':'https://example.com/'}))
        navigate.assert_called_once_with('https://example.com/',target_handle=22)

    def test_window_inventory_does_not_erase_verified_action(self):
        from jarvis_desktop_tools import record_evidence
        events={'desktop_windows':'{"operation":"focus","verified":true}'}
        record_evidence(events,'desktop_windows','{"windows":[]}')
        self.assertFalse(action_gap('switch windows',events,'Switched.'))

    def test_foreground_jarvis_allows_navigation_on_first_turn(self):
        from jarvis_desktop_cycle import initial_observation
        ws=self.ws;ws.freefall=True;ws.web=True;ws.task='go to my google maps and direct from my location to my work'
        agent=JarvisAgent(None,ws,ws.task,self.state/'fg_jarvis.json',8)
        agent.inspect_existing_page=True
        listing={'windows':[{'handle':11,'title':'J.A.R.V.I.S. V31 | Command Center - Google Chrome'}],
                 'foreground_handle':11,'next_offset':None}
        with patch('jarvis_desktop.semantic',return_value=listing):
            initial_observation(agent)
        self.assertFalse(agent.inspect_existing_page)
        content=agent.groups[-1][0]['content']
        self.assertIn('JARVIS is in the foreground',content)
        self.assertIn('https://www.google.com/maps',content)


if __name__=='__main__':unittest.main()
