import contextlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import engine
from jarvis import JarvisAgent, session_loop
from jarvis_chats import ChatStore, chat_messages
from jarvis_tools import JarvisWorkspace
from jarvis_ui import Hub, LocalServer, handler_for


class ChatTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=ChatStore(self.root/'state')

    def add(self, chat, q, a):
        turn=self.store.begin(chat,q)
        self.store.finish(turn,{'answer':a,'status':'completed_unverified'})
        return turn

    def test_persistence_isolation_and_pagination(self):
        first=self.store.active()
        a=self.add(first,'First question','First answer')
        b=self.add(first,'Follow up','Second answer')
        second=self.store.new();self.add(second,'Other chat','Private to second')
        restored=ChatStore(self.root/'state')
        self.assertEqual(restored.active(),second)
        restored.select(first)
        self.assertEqual([x['request'] for x in restored.context(first)],['First question','Follow up'])
        page=restored.page(first,limit=1)
        self.assertEqual(page['items'][0]['id'],b)
        self.assertEqual(restored.page(first,page['before'],1)['items'][0]['id'],a)
        self.assertEqual(len(restored.list(limit=1)['items']),1)
        self.assertEqual(len(restored.list(restored.list(limit=1)['next'],1)['items']),1)
        with self.assertRaises(ValueError):restored.select('missing')

    def test_legacy_import_once_and_stale_recovery(self):
        state=self.root/'legacy';state.mkdir()
        events=[{'kind':'user','time':1,'data':{'text':'Hello'}},
                {'kind':'answer','time':2,'data':{'text':'Hi','status':'completed'}},
                {'kind':'user','time':3,'data':{'text':'Interrupted'}}]
        (state/'operations.jsonl').write_text('\n'.join(map(json.dumps,events)),encoding='utf8')
        store=ChatStore(state);ident=store.active()
        self.assertEqual([r['request'] for r in store.page(ident)['items']],['Hello','Interrupted'])
        self.assertEqual(len(ChatStore(state).list()['items']),1)
        turn=store.begin(ident,'A task')
        store.recover_stale()
        self.assertEqual(store.resume_turn('A task','checkpoint'),(ident,turn))
        store.mark_running(turn)
        self.assertEqual(store.page(ident)['items'][-1]['status'],'running')

    def test_visual_history_survives_reopen_and_deduplicates(self):
        chat=self.store.active();turn=self.add(chat,'Show a report','Done')
        visual={'kind':'document','title':'Report','path':'report.html','extension':'.html'}
        self.store.add_visual(turn,visual);self.store.add_visual(turn,visual)
        restored=ChatStore(self.root/'state').page(chat)['items'][0]['visuals']
        self.assertEqual(len(restored),1)
        self.assertEqual(restored[0]['path'],'report.html')

    def test_searches_older_turns_and_excludes_current(self):
        chat=self.store.active()
        self.add(chat,'Where is the archive?','The zirconium module stores it.')
        self.add(chat,'Unrelated','Unrelated answer')
        current=self.store.begin(chat,'Find zirconium')
        rows=self.store.context(chat,exclude=current,limit=1,query='zirconium')
        self.assertEqual([r['request'] for r in rows],['Where is the archive?','Unrelated'])

    def test_context_order_and_bounds(self):
        history=[{'request':'Question '+str(i),'answer':'Answer '+str(i),'status':'completed'}
                 for i in range(300)]
        messages=chat_messages(history,8192,'Question 2')
        self.assertEqual(messages[-2]['content'],'Question 299')
        self.assertEqual(messages[-1]['role'],'assistant')
        self.assertLess(len(messages),len(history)*2)
        huge=chat_messages([{'request':'x'*90000,'answer':'y'*90000}],8192)
        self.assertLess(sum(len(m['content']) for m in huge),16000)

    def test_agent_keeps_current_task_when_compacting_history(self):
        project=self.root/'project';project.mkdir()
        ws=JarvisWorkspace(project,self.root/'agent-state',False)
        self.addCleanup(ws.db.close);ws.context_size=8192
        agent=JarvisAgent(None,ws,'Explain the result',self.root/'checkpoint',5,
                          [{'request':'Old question','answer':'Old answer'}])
        self.assertEqual(agent.prefix[1]['content'],'Old question')
        self.assertEqual(agent.prefix[3]['content'],'Explain the result')
        agent.size=lambda p: 20000 if len(p['messages'])>2 else 100
        p=agent.compact()
        self.assertEqual(p['messages'][-1]['content'],'Explain the result')

    def test_hub_http_chat_lifecycle(self):
        hub=Hub();hub.attach_chats(self.root/'hub');hub.engine='ready'
        server=LocalServer(('127.0.0.1',0),handler_for(hub,None))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base='http://127.0.0.1:'+str(server.server_address[1])
        def request(path,data=None,auth=True):
            headers={'X-Jarvis-Token':hub.token} if auth else {}
            if data is not None:headers['Content-Type']='application/json'
            req=urllib.request.Request(base+path,headers=headers,
                data=json.dumps(data).encode() if data is not None else None)
            with urllib.request.urlopen(req,timeout=3) as response:return json.load(response)
        with self.assertRaises(urllib.error.HTTPError):request('/api/chats',auth=False)
        first=request('/api/chats')['active']
        request('/api/task',{'text':'First request'})
        job=hub.jobs.get_nowait()
        with self.assertRaises(urllib.error.HTTPError):request('/api/chats/new',{})
        hub.finish(job,{'status':'completed','answer':'First answer'})
        second=request('/api/chats/new',{})['id']
        request('/api/task',{'text':'Second request'})
        job=hub.jobs.get_nowait();self.assertEqual(job.history,[])
        hub.finish(job,{'status':'completed','answer':'Second answer'})
        request('/api/chats/select',{'id':first})
        request('/api/task',{'text':'Follow up'})
        job=hub.jobs.get_nowait()
        self.assertEqual(job.history[0]['answer'],'First answer')
        self.assertEqual(request('/api/chat?id='+second)['items'][0]['answer'],'Second answer')
        hub.finish(job,{'status':'completed','answer':'Follow up answer'})

    def test_console_reuses_selected_history(self):
        inputs=iter(['hello','follow up','/new','different','/quit']);seen=[]
        def run(q,h):
            seen.append((q,list(h)))
            return {'status':'completed','answer':'Reply '+q}
        with contextlib.redirect_stdout(io.StringIO()):
            session_loop(run,read=lambda _:next(inputs),chat_store=self.store)
        self.assertEqual(len(seen[1][1]),1)
        self.assertEqual(seen[2][1],[])


class ContextServerTests(unittest.TestCase):
    def test_allocation_fallback_only_at_startup(self):
        calls=[]
        @contextlib.contextmanager
        def fake(root,port,config=None,**kwargs):
            calls.append(config['--ctx-size'])
            if config['--ctx-size']=='16384':raise engine.ContextMemoryError('allocation')
            yield 'api'
        with patch.object(engine,'server',fake):
            with engine.context_server('root') as api:self.assertEqual(api,'api')
        self.assertEqual(calls,['16384','8192'])
        calls.clear()
        with patch.object(engine,'server',fake):
            with self.assertRaises(engine.ContextMemoryError):
                with engine.context_server('root',context_size='8192'):
                    raise engine.ContextMemoryError('during task')
        self.assertEqual(calls,['8192'])

    def test_no_fallback_for_unrelated_errors(self):
        @contextlib.contextmanager
        def fake(*args,**kwargs):
            raise RuntimeError('invalid flag')
            yield
        with patch.object(engine,'server',fake):
            with self.assertRaisesRegex(RuntimeError,'invalid flag'):
                with engine.context_server('root'):pass
        self.assertTrue(engine.memory_failure('CUDA out of memory'))
        self.assertFalse(engine.memory_failure('unknown option'))


if __name__=='__main__':unittest.main()
