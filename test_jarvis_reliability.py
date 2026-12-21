import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from jarvis import detect_verifier
from jarvis_site import eligible, run
from jarvis_tools import JarvisWorkspace, broad_test_command
from jarvis_ui import Hub, LocalServer, NativeVoice, handler_for
from jarvis_verify import check
from jarvis_stream import stream_chat, speed_metrics


class Response(io.BytesIO):
    headers={'Content-Type':'text/event-stream'}


def event(delta=None,finish=None,**extra):
    return ('data: '+json.dumps({'choices':[{'index':0,'delta':delta or {},
                                           'finish_reason':finish}],**extra})+'\n\n').encode()


class Reliability(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name);self.root=self.base/'project';self.root.mkdir()
        self.state=self.base/'state';self.state.mkdir()

    def test_stream_assembles_tool_calls_and_never_exposes_reasoning(self):
        data=(event({'reasoning_content':'private'})+
              event({'tool_calls':[{'index':0,'id':'call_a','function':{'name':'read_file','arguments':'{"pa'}}]})+
              event({'tool_calls':[{'index':0,'function':{'arguments':'th":"a.py"}'}}]})+
              event({},'tool_calls',usage={'completion_tokens':12},
                    timings={'predicted_per_second':22,'prompt_per_second':77})+b'data: [DONE]\n')
        metrics=[]
        with patch('jarvis_stream.urllib.request.urlopen',return_value=Response(data)):
            result=stream_chat(1,'key','/v1/chat/completions',{},on_delta=lambda *a:metrics.append(a))
        msg=result['choices'][0]['message']
        self.assertEqual(msg['content'],'')
        self.assertEqual(msg['tool_calls'][0]['function'],{'name':'read_file','arguments':'{"path":"a.py"}'})
        self.assertEqual(metrics[-1][0],12);self.assertNotIn('private',str(metrics))
        self.assertEqual(metrics[-1][3]['decode_tps'],22)
        self.assertEqual(metrics[-1][3]['prefill_tps'],77)

    def test_incomplete_stream_is_not_success(self):
        with patch('jarvis_stream.urllib.request.urlopen',return_value=Response(event({'content':'partial'}))):
            with self.assertRaisesRegex(RuntimeError,'finish reason'):
                stream_chat(1,'key','/v1/chat/completions',{})

    def test_decode_speed_is_separate_from_request_latency(self):
        m=speed_metrics(100,10,{'predicted_per_second':25,'prompt_per_second':80})
        self.assertEqual(m['decode_tps'],25)
        self.assertEqual(m['request_tps'],10)
        self.assertEqual(m['prefill_tps'],80)
        self.assertFalse(m['decode_estimated'])
        live=speed_metrics(11,6,first_output=1)
        self.assertEqual(live['decode_tps'],2)
        self.assertTrue(live['decode_estimated'])

    def test_completed_speed_logs_are_local_and_exclude_content(self):
        from jarvis_speed_log import append_completed
        from jarvis_stream import completed_speed_metrics
        metrics=completed_speed_metrics(100,10,{'predicted_per_second':25,'prompt_per_second':80,
                                               'predicted_n':100,'draft_n':40})
        metrics['text']='private prompt'
        path=self.state/'speed-metrics.jsonl'
        self.assertFalse(append_completed(path,{'decode_tps':999}))
        self.assertTrue(append_completed(path,metrics,{'model':r'E:\\models\\test.gguf',
                                                       'mtp_depth':2,'prompt_lookup':True}))
        row=json.loads(path.read_text(encoding='utf8'))
        self.assertEqual(row['decode_tps'],25)
        self.assertEqual(row['model'],'test.gguf')
        self.assertEqual(row['draft_n'],40)
        self.assertFalse(row['decode_estimated'])
        self.assertNotIn('private',str(row))
        hub=Hub();hub.operation_log=self.state/'operations.jsonl';hub.profile={'prompt_lookup':True}
        hub.progress('model_metrics',metrics)
        self.assertTrue((self.state/'speed-metrics.jsonl').is_file())
        self.assertTrue(append_completed(path,metrics,{}))
        self.assertEqual(len(path.read_text(encoding='utf8').splitlines()),3)

    def test_scoped_checks_do_not_discover_unrelated_tests(self):
        (self.root/'a.py').write_text('value=1\n')
        (self.root/'test_a.py').write_text('import a\n')
        (self.root/'test_unrelated.py').write_text('raise Exception("never run")\n')
        with patch('jarvis_verify.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout='',stderr='')) as run_test:
            errors,notes=check(self.root,['a.py'])
        self.assertEqual(errors,[]);run_test.assert_called_once()
        self.assertIn('test_a',run_test.call_args.args[0])
        self.assertNotIn('discover',run_test.call_args.args[0])

    def test_broad_commands_require_a_test_request(self):
        self.assertTrue(broad_test_command([sys.executable,'-m','unittest','discover','-s','.']))
        self.assertTrue(broad_test_command([sys.executable,'-m','pytest','-q']))
        self.assertFalse(broad_test_command([sys.executable,'-m','unittest','test_a']))
        self.assertFalse(broad_test_command([sys.executable,'-m','pytest','tests/test_a.py']))
        ws=JarvisWorkspace(self.root,self.state,True,commands=True);self.addCleanup(ws.db.close)
        ws.task='Create a landing page'
        self.assertIn('whole test suite',ws.call('run_command',{'argv':[sys.executable,'-m','unittest','discover']}))

    def test_html_asset_check_and_path_escape(self):
        (self.root/'index.html').write_text('<html><script src="missing.js"></script></html>')
        errors,_=check(self.root,['index.html'])
        self.assertTrue(any('missing local asset' in x for x in errors))
        self.assertTrue(check(self.root,['../outside.py'])[0])

    def test_standalone_site_is_scoped_and_checked(self):
        verifier=detect_verifier(self.root)
        self.assertTrue(eligible('make like a slop website',self.root,False,verifier))
        self.assertFalse(eligible('update the existing website',self.root,False,verifier))
        self.assertFalse(eligible('make a React website',self.root,False,verifier))
        self.assertFalse(eligible('make a website',self.root,True,verifier))
        ws=JarvisWorkspace(self.root,self.state,True,verifier);self.addCleanup(ws.db.close)
        responses=iter([{'choices':[{'finish_reason':'length','message':{'content':'<html>'}}]},
                        {'choices':[{'finish_reason':'stop','message':{'content':
                         '<!doctype html><html><body><h1>Test</h1></body></html>'}}]}])
        api=SimpleNamespace(request=lambda *a,**kw:next(responses));events=[]
        result=run(api,ws,'make a website',lambda k,d:events.append((k,d)))
        self.assertEqual(result['status'],'completed_unverified')
        self.assertIn('behavioral checks',result['answer'])
        path=next(iter(ws.changed))
        self.assertTrue((self.root/path).is_file())
        self.assertTrue(any(k=='tool_result' and d.get('target')==path for k,d in events))
        (self.root/'index.html').touch()
        self.assertFalse(eligible('make a website',self.root,False,verifier))

    def test_standalone_app_completion_supplies_its_new_tab_url(self):
        from jarvis import execute_task
        task='Build and run a standalone browser app for sorting notes. Open it in a new tab.'
        self.assertTrue(eligible(task,self.root,False,None))
        self.assertTrue(eligible(task+' Include a large readout.',self.root,False,None))
        self.assertFalse(eligible('Build a standalone browser app with a backend',self.root,False,None))
        import json
        from unittest.mock import patch
        html='<!doctype html><html><body><button id="sort">Sort</button><output id="result">wrong</output></body></html>'
        plan=[['sorts',[['click','#sort'],['text','#result','sorted']]]]
        responses=iter([json.dumps(plan),html,json.dumps([['>wrong<','>sorted<']])])
        api=SimpleNamespace(manual_thermal=True,request=lambda *a,**k:{'choices':[{'finish_reason':'stop','message':{'content':next(responses)}}]})
        hub=Hub();hub.workspace=self.root;hub.attach_chats(self.state)
        job=hub.submit(task,request_id='a'*32)
        checks=[]
        def browser_trial(document,cases):
            self.assertEqual(cases,plan)
            self.assertFalse(hub.visuals,'App opened before its browser checks finished')
            checks.append(document)
            passed='>sorted<' in document
            return {'cases':[{'name':'sorts','passed':passed,'error':'wrong result'}]}
        with patch('jarvis_app_check.run_checks',side_effect=browser_trial):
            result=execute_task(api,self.root,self.state,task,[],commands=True,web=False,servers={},
                read_only=False,verify=None,budget=10,steps=5,rounds=1,on_event=hub.progress)
        self.assertEqual(result['status'],'verified',result)
        self.assertEqual(result['browser_checks'],{'passed':1,'repairs':1})
        self.assertEqual(len(checks),2)
        self.assertTrue(result['preview_path'].startswith('jarvis-apps/'))
        self.assertIn('>sorted<',(self.root/result['preview_path']).read_text())
        hub.finish(job,result)
        event=next(e for e in hub.events if e['kind']=='answer')['data']
        self.assertEqual(event['request_id'],'a'*32)
        self.assertEqual(event['preview_url'],hub.visuals[-1]['url'])
        self.assertIsNone(event['dashboard_url'])

    def test_browser_check_formats_require_an_interaction_and_outcome(self):
        from jarvis_app_check import apply_edits,check_plan,normalize_plan,repair_instructions
        plan=normalize_plan({'cases':[{'name':'Invalid input','steps':[
            {'op':'fill','selector':'#value','value':'0'},
            {'op':'valid','selector':'#value','value':'false'},
        ]}]})
        self.assertEqual(check_plan(plan),[['Invalid input',[['fill','#value','0'],['valid','#value',False]]]])
        with self.assertRaises(ValueError):
            check_plan([['No interaction',[['text','#result','ready'],['count','#result',1]]]])
        edits=repair_instructions('{"edits":[{"old":"wrong","new":"correct"},{"old":"partial')
        self.assertEqual(apply_edits('<output>wrong</output>',edits),'<output>correct</output>')
        edits={'edits':[{'start':3,'end':3,'text':'third'}, {'start':1,'end':1,'text':'first'}]}
        self.assertEqual(apply_edits('one\ntwo\nthree\n',edits),'first\ntwo\nthird\n')

    def test_new_app_routes_in_an_existing_workspace(self):
        (self.root/'index.html').write_text('Existing site',encoding='utf8')
        (self.root/'package.json').write_text('{}',encoding='utf8')
        task=('Build and open a standalone browser app. Leave existing files unchanged. '
              'Browser checks JSON: [["test",[["fill","#x","api/path"],["text","#out","existing"]]]]')
        self.assertTrue(eligible(task,self.root,False,None))
        self.assertTrue(eligible('Build a standalone web app in this existing workspace.',self.root,False,None))
        self.assertTrue(eligible('Build a standalone browser app. Test it and fix bugs.',self.root,False,None))
        for request in (
            'Build a standalone browser app using the existing project code.',
            'Build a standalone browser app and update the existing site.',
            'Build a standalone browser app and fix src.py.',
            'Build a standalone browser app and publish it.',
            'Build a standalone browser app with a backend.',
            'Update the existing website.',
            'Build a website.',
        ):
            with self.subTest(request=request):
                self.assertFalse(eligible(request,self.root,False,None))
        self.assertFalse(eligible(task,self.root,True,None))
        self.assertFalse(eligible(task,self.root,False,['custom','verify.py']))

    def test_browser_plan_checks_input_values_and_wcag_guidance(self):
        from jarvis_app_check import behavior_guidance,check_plan,normalize_plan
        plan=normalize_plan({'cases':[{'name':'Swap','steps':[
            {'op':'click','selector':'#swap'},
            {'op':'value','selector':'#foreground','value':'#000000'},
        ]}]})
        self.assertEqual(check_plan(plan),[['Swap',[
            ['click','#swap'],['value','#foreground','#000000']]]])
        self.assertIn('linearize',behavior_guidance('Build a WCAG contrast checker'))
        self.assertEqual(behavior_guidance('Build a timer'), '')
        for value in ('False', ' false ', False):
            with self.subTest(value=value):
                plan=normalize_plan({'cases':[{'name':'Invalid','steps':[
                    {'op':'fill','selector':'#count','value':'0'},
                    {'op':'valid','selector':'#count','value':value},
                ]}]})
                self.assertIs(plan[0][1][1][2],False)
        verdict=normalize_plan({'cases':[{'name':'Verdict','steps':[
            {'op':'click','selector':'#go'},
            {'op':'valid','selector':'#verdict','value':'PASS'},
            {'op':'check','selector':'#ratio','value':'21.00:1'},
        ]}]})
        self.assertEqual(verdict[0][1][1],['text','#verdict','PASS'])
        self.assertEqual(verdict[0][1][2],['text','#ratio','21.00:1'])

    def test_planning_retry_includes_the_previous_plan(self):
        from jarvis_app_check import plan_app
        invalid=json.dumps({'cases':[{'name':'Check','steps':[
            {'op':'click','selector':'#go'},
            {'op':'valid','selector':'#verdict'},
        ]}]})
        valid=json.dumps({'cases':[{'name':'Check','steps':[
            {'op':'click','selector':'#go'},
            {'op':'text','selector':'#verdict','value':'PASS'},
        ]}]})
        with patch('jarvis_app_check.ask',side_effect=[invalid,valid]) as ask:
            plan=plan_app(None,'Build a browser app',lambda *a:None)
        self.assertEqual(plan[0][1][1],['text','#verdict','PASS'])
        self.assertIn('Previous plan:',ask.call_args.args[2])
        self.assertIn('#verdict',ask.call_args.args[2])

    def test_generated_contrast_checks_use_requested_precision_and_reference_values(self):
        from jarvis_app_check import normalize_generated_checks
        plan=[
            ['Maximum',[['fill','#foreground','#000000'],['fill','#background','#ffffff'],
                        ['value','#ratio','21:1']]],
            ['Gray',[['fill','#foreground','#888888'],['fill','#background','#ffffff'],
                     ['value','#ratio','contains: 1.0']]],
            ['Other',[['click','#swap'],['text','#label','Ready']]],
        ]
        result=normalize_generated_checks(plan,'WCAG contrast. Display the ratio to two decimals followed by :1.')
        self.assertEqual(result[0][1][-1],['value','#ratio','21.00:1'])
        self.assertEqual(result[1][1][-1],['contains','#ratio','3.54:1'])
        self.assertEqual(result[2][1][-1],['text','#label','Ready'])

    def test_script_repairs_preserve_markup_and_best_tested_version(self):
        from jarvis_app_check import script_window,verify_and_repair
        html='<html><body><button id="go">Go</button><script>wrong()</script></body></html>'
        self.assertIsNotNone(script_window(html))
        self.assertIsNone(script_window('<script type="application/json">{}</script>'))
        cases=[['click',[['click','#go'],['text','#out','ok']]]]
        reports=[{'cases':[{'name':'click','passed':False,'error':'wrong'}]},
                 {'cases':[{'name':'click','passed':False,'error':'syntax'}],
                  'diagnostic':{'kind':'javascript-syntax','line':1}}]
        responses=iter(['broken(', 'stillWrong()'])
        api=SimpleNamespace(request=lambda *a,**kw:{'choices':[{'message':{'content':next(responses)}}]})
        with patch('jarvis_app_check.run_checks',side_effect=reports+reports[:1]) as checks:
            result=verify_and_repair(api,html,'Build an app',cases,lambda *a:None)
        self.assertIn('<button id="go">Go</button>',result['html'])
        self.assertNotIn('broken(',result['html'])
        self.assertIn('stillWrong()',result['html'])
        self.assertEqual(checks.call_count,3)

    def test_invalid_repair_does_not_repeat_browser_checks(self):
        from jarvis_app_check import verify_and_repair
        html='<html><body><script>wrong()</script></body></html>'
        cases=[['click',[['click','#go'],['text','#out','ok']]]]
        api=SimpleNamespace(request=lambda *a,**kw:{'choices':[{'message':{'content':'<script>bad</script>'}}]})
        with patch('jarvis_app_check.run_checks',return_value={'cases':[{'name':'click','passed':False,'error':'wrong'}]}) as checks:
            result=verify_and_repair(api,html,'Build an app',cases,lambda *a:None)
        self.assertEqual(result['html'],html)
        self.assertIn('error',result)
        checks.assert_called_once()

    def test_decimal_repair_requires_consistent_browser_evidence(self):
        from jarvis_app_check import decimal_format_repair,verify_and_repair
        html="<html><body><script>function money(n){return n.toFixed(2).replace('.', ',')}</script></body></html>"
        mismatch={'expected':'.','observed':','}
        failure={'name':'amount','passed':False,'error':'decimal','decimal_separator':mismatch}
        self.assertIsNone(decimal_format_repair(html,[failure,{'error':'wrong amount'}]))
        self.assertIsNone(decimal_format_repair(html,[{'decimal_separator':{'expected':',','observed':'.'}}]))
        fixed=decimal_format_repair(html,[failure])
        self.assertIn('toFixed(2)',fixed)
        self.assertNotIn('.replace(',fixed)
        def no_model(*a,**kw):self.fail('Formatting should not require a model call')
        reports=[{'cases':[failure]},{'cases':[{'name':'amount','passed':True}]}]
        with patch('jarvis_app_check.run_checks',side_effect=reports) as checks:
            result=verify_and_repair(SimpleNamespace(request=no_model),html,'Show an amount',
                                     [['amount',[['click','#go'],['text','#out','$8.50']]]],lambda *a:None)
        self.assertEqual(result['html'],fixed)
        self.assertEqual(result['passed'],1)
        self.assertEqual(checks.call_count,2)

    def test_percentage_repair_requires_observed_scale_and_unique_conversion(self):
        from jarvis_app_check import percent_scale_repair
        html=('<script>const ratePercentCents=Math.round(ratePercent*100);'
              'const amount=Math.round(baseCents * ratePercentCents / 100);</script>')
        failure={'numeric_scale':100}
        self.assertIn('/ 10000',percent_scale_repair(html,[failure,{'error':'other failure'}]))
        self.assertIsNone(percent_scale_repair(html,[{'numeric_scale':0.01}]))
        self.assertIn('/ 10000',percent_scale_repair(html,[failure]))
        repeated=percent_scale_repair(html.replace('</script>','* ratePercentCents / 100;</script>'),[failure])
        self.assertEqual(repeated.count('/ 10000'),2)
        ambiguous=html.replace('</script>','const otherPct=Math.round(other*100);x*otherPct/100;</script>')
        self.assertIsNone(percent_scale_repair(ambiguous,[failure]))

    def test_allocation_repair_requires_integer_remainder_distribution(self):
        from jarvis_app_check import allocation_rounding_repair
        html=('<script>const remainder=totalCents % people;const shares=[];'
              'shares.push(totalCents / people);if(i < remainder){shareCents++;}</script>')
        self.assertIsNone(allocation_rounding_repair(html,[{'error':'wrong'}]))
        fixed=allocation_rounding_repair(html,[{'allocation_rounding':True}])
        self.assertIn('Math.floor(totalCents / people)',fixed)
        self.assertIsNone(allocation_rounding_repair(fixed,[{'allocation_rounding':True}]))

    def test_preview_is_separate_from_api_and_blocks_traversal(self):
        (self.root/'index.html').write_text('<html><body>Hello</body></html>')
        (self.root/'style.css').write_text('body{color:red}')
        (self.root/'.env').write_text('secret')
        hub=Hub();hub.workspace=self.root
        server=LocalServer(('127.0.0.1',0),handler_for(hub,SimpleNamespace()))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base='http://127.0.0.1:'+str(server.server_address[1])
        prefix=base+'/preview/'+hub.preview_token+'/'
        with urllib.request.urlopen(prefix+'index.html') as r:
            self.assertIn(b'Hello',r.read())
            self.assertIn('sandbox allow-scripts',r.headers['Content-Security-Policy'])
        for url in (prefix+'%2e%2e/secret.html',prefix+'.env',base+'/preview/wrong/index.html',base+'/api/events'):
            with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(url)
        hub.progress('tool_result',{'name':'write_file','target':'index.html','result':'Written index.html'})
        self.assertIn(hub.preview_token,hub.snapshot(0)['preview']['url'])
        hub.progress('model_start',{'turn':1})
        hub.progress('model_metrics',{'tokens':20,'tps':12.5,'seconds':1.6})
        hub.progress('model_start',{'turn':2})
        hub.progress('model_metrics',{'tokens':5,'tps':10,'seconds':.5})
        self.assertEqual(hub.snapshot(0)['metrics']['tokens'],25)

    def test_switching_voice_modes_reuses_loaded_worker(self):
        started=threading.Event();interrupted=threading.Event();closed=[]
        class Voice:
            def start(self):return {'voice':'fake'}
            def listen(self,on_event=None):
                started.set();interrupted.wait(3);return ''
            def listen_once(self,on_event=None):return ''
            def interrupt(self):interrupted.set()
            def close(self):closed.append(True)
        v=Voice();factory=[]
        args=SimpleNamespace(wake_word='Hey Jarvis',culture='',voice_name='',confidence=.55,voice_required=False)
        hub=Hub();controller=NativeVoice(hub,args,lambda *a:factory.append(1) or v)
        self.addCleanup(controller.mode,False)
        controller.mode(True);self.assertTrue(started.wait(3))
        controller.mode(True,once=True)
        end=time.monotonic()+3
        while hub.voice!='off' and time.monotonic()<end:time.sleep(.01)
        self.assertEqual(hub.voice,'off');self.assertEqual(len(factory),1)

    def test_typed_requests_are_silent_by_default(self):
        hub=Hub()
        self.assertFalse(hub.speak_replies)
        job=hub.submit('hello','text');hub.finish(job,{'status':'completed_unverified','answer':'Hello'})
        answer=next(e for e in hub.snapshot(0)['events'] if e['kind']=='answer')
        self.assertEqual(answer['data']['source'],'text')
        script=Path(__file__).with_name('jarvis_ui.js').read_text()
        self.assertIn('d.source==="native" || d.source==="browser"',script)


if __name__=='__main__':unittest.main()
