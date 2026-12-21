"""Exercise a paired phone request through the agent, repair and preview."""
import contextlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest

from jarvis import execute_task
from jarvis_chats import ChatStore
from jarvis_mobile import MobileAccess
from jarvis_ui import Hub, LocalServer, handler_for


class ScriptedModel:
    manual_thermal=True

    def __init__(self, calls):
        self.calls=iter(calls)

    def request(self, path, data=None, timeout=300):
        if path!='/v1/chat/completions':raise ValueError('Unsupported endpoint')
        name,args=next(self.calls)
        if name:
            offered={tool['function']['name'] for tool in data['tools']}
            if name not in offered:raise AssertionError(f'{name} was not offered')
            message={'content':'','tool_calls':[{'id':'call_'+name,'type':'function',
                'function':{'name':name,'arguments':json.dumps(args)}}]}
        else:message={'content':args,'tool_calls':[]}
        return {'choices':[{'finish_reason':'tool_calls' if name else 'stop','message':message}]}


class PairedExecutionFlowTests(unittest.TestCase):
    def test_non_chart_json_can_get_its_own_dashboard_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'workspace';root.mkdir();state=base/'state';state.mkdir()
            (root/'services.json').write_text('{"services":["Search"]}',encoding='utf8')
            template=('<main><h1>Service board</h1></main>'
                      '<script type="application/json" id="dashboard-data">__JARVIS_DASHBOARD_DATA__</script>')
            model=ScriptedModel([
                ('write_file',{'path':'service-template.html','content':template}),
                ('show_visual',{'kind':'dashboard','title':'Service board',
                                'path':'services.json','template':'service-template.html'}),
            ])
            result=execute_task(model,root,state,'Build a dashboard from services.json',[],
                commands=False,web=False,servers={},read_only=False,verify=None,budget=30,
                steps=4,rounds=1,on_event=lambda *_:None)
            self.assertEqual(result['status'],'completed_unverified',result)
            self.assertEqual(result['model_calls'],2)
            self.assertIn('Search',(root/result['dashboard_path']).read_text(encoding='utf8'))
            self.assertEqual((root/'service-template.html').read_text(encoding='utf8'),template)

    def test_existing_dashboard_generator_can_complete_without_source_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'workspace';root.mkdir();state=base/'state';state.mkdir()
            script=root/'report.py'
            source="from pathlib import Path\nPath('report.html').write_text('<h1>Ready</h1>')\n"
            script.write_text(source,encoding='utf8')
            model=ScriptedModel([
                ('run_project',{'path':'report.py','display_path':'report.html'}),
            ])
            events=[]
            result=execute_task(model,root,state,
                'Build a dashboard. Use the existing report.py generator and show the result.',[],
                commands=True,web=False,servers={},read_only=False,verify=None,budget=30,
                steps=4,rounds=1,on_event=lambda kind,data:events.append((kind,data)))
            self.assertEqual(result['status'],'completed_unverified',result)
            self.assertEqual(result['model_calls'],1)
            self.assertEqual(result['dashboard_path'],'report.html')
            self.assertEqual(script.read_text(encoding='utf8'),source)
            self.assertTrue(any(kind=='visual' and data['path']=='report.html' for kind,data in events))

    def test_phone_request_repairs_and_opens_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'workspace';root.mkdir();state=base/'state';state.mkdir()
            hub=Hub();hub.workspace=root;hub.attach_chats(state)
            mobile=MobileAccess()
            server=LocalServer(('127.0.0.1',0),handler_for(hub,None,mobile=mobile))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            cookie=''

            def request(method,path,body=None):
                conn=http.client.HTTPConnection('127.0.0.1',server.server_address[1],timeout=10)
                try:
                    headers={'Cookie':cookie,'X-Jarvis-Token':hub.token}
                    conn.request(method,path,body=json.dumps(body) if body is not None else None,headers=headers)
                    response=conn.getresponse()
                    return response.status,dict(response.getheaders()),response.read()
                finally:conn.close()

            try:
                status,headers,_=request('GET','/?pair='+mobile.pending())
                self.assertEqual(status,303);cookie=headers['Set-Cookie'].split(';',1)[0]
                ident='b'*32
                task='Build a dashboard script and show the result.'
                self.assertEqual(request('POST','/api/task',{'text':task,'source':'phone','request_id':ident})[0],202)
                job=hub.jobs.get_nowait()
                model=ScriptedModel([
                    ('write_file',{'path':'report.py','content':"raise RuntimeError('broken')\n"}),
                    ('run_project',{'path':'report.py'}),
                    ('read_file',{'path':'report.py'}),
                    ('edit_file',{'path':'report.py','old':"raise RuntimeError('broken')",
                                  'new':"from pathlib import Path\nPath('report.html').write_text('<h1>Ready</h1>')"}),
                    ('run_project',{'path':'report.py','display_path':'report.html','title':'Report'}),
                    ('','The dashboard was generated and opened.'),
                ])
                events=[]
                def progress(kind,data):
                    events.append((kind,data));hub.progress(kind,data)
                with contextlib.redirect_stdout(io.StringIO()):
                    result=execute_task(model,root,state,job.text,job.history,commands=True,web=False,
                        servers={},read_only=False,verify=None,budget=60,steps=12,rounds=1,on_event=progress)
                hub.finish(job,result)
                self.assertEqual(result['status'],'completed_unverified',result)
                runs=[data['result'] for kind,data in events if kind=='tool_result' and data.get('name')=='run_project']
                self.assertEqual(len(runs),2,runs)
                self.assertTrue(runs[0].startswith('exit=1'),runs[0])
                self.assertTrue(runs[1].startswith('exit=0'),runs[1])
                status,_,body=request('GET','/api/events')
                self.assertEqual(status,200)
                snapshot=json.loads(body);visual=snapshot['visuals'][-1]
                self.assertEqual((visual['chat_id'],visual['turn_id']),(job.chat_id,job.turn_id))
                status,_,html=request('GET',visual['url'])
                self.assertEqual(status,200);self.assertIn(b'<h1>Ready</h1>',html)
                status,_,body=request('GET','/api/chat?id='+job.chat_id)
                self.assertEqual(status,200)
                turn=json.loads(body)['items'][-1]
                self.assertIn('generated',turn['answer'])
                self.assertEqual(turn['visuals'][0]['path'],'report.html')
                saved=ChatStore(state).page(job.chat_id)['items'][-1]['visuals']
                self.assertEqual(len(saved),1);self.assertNotIn('url',saved[0])
                old_url=turn['visuals'][0]['url']
                hub.preview_token='rotated-after-restart'
                status,_,body=request('GET','/api/chat?id='+job.chat_id)
                self.assertEqual(status,200)
                new_url=json.loads(body)['items'][-1]['visuals'][0]['url']
                self.assertNotEqual(old_url,new_url)
                self.assertEqual(request('GET',old_url)[0],403)
                self.assertEqual(request('GET',new_url)[0],200)
                self.assertTrue(any(e['kind']=='answer' and e['data'].get('request_id')==ident
                    and e['data']['dashboard_url']==visual['url'] for e in snapshot['events']))
            finally:
                server.shutdown();server.server_close();thread.join(timeout=3)


if __name__=='__main__':unittest.main()
