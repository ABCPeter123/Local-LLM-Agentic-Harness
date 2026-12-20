import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent import Agent, Workspace
from jarvis_intent import requests_changes
from jarvis_persistence import TaskAPI, TaskCancelled, progress_key


def reply(message, reason='stop'):
    return {'choices': [{'finish_reason': reason, 'message': message}]}


def call(name, args, ident='c'):
    return {'id': ident, 'type': 'function',
            'function': {'name': name, 'arguments': json.dumps(args)}}


class AgentFlowTests(unittest.TestCase):
    def test_compaction_uses_logarithmic_size_checks(self):
        agent=Agent.__new__(Agent)
        agent.groups=[[{'role': 'user', 'content': str(i)}] for i in range(100)]
        agent.ctx=4096;agent.smart=False;agent.compactions=0;agent.seen={};agent.receipts=[]
        agent.base_prefix=[];agent.ws=SimpleNamespace(changed={},plan=[],plan_completed=0)
        agent.payload=lambda: {'max_tokens':500,'count':len(agent.groups)*100}
        checks=[]
        def size(payload):
            checks.append(payload['count'])
            return payload['count']
        agent.size=size
        agent.compact()
        self.assertEqual(len(agent.groups),26)
        self.assertEqual(agent.groups[-1][0]['content'],'99')
        self.assertLessEqual(len(checks),12)

    def test_edit_intent_and_read_progress(self):
        self.assertTrue(requests_changes('I need you to make our model run faster.'))
        self.assertTrue(requests_changes('Please optimize inference speed.'))
        self.assertFalse(requests_changes('Please make sure the model is running.'))
        self.assertFalse(requests_changes('How does the audio system work?'))
        ws=SimpleNamespace(snapshot=lambda: {},plan_completed=0)
        agent=SimpleNamespace(ws=ws,require_changes=True,receipts=['read_file: A'])
        before=progress_key(agent)
        agent.receipts.append('read_file: B')
        self.assertEqual(before,progress_key(agent))

    def test_deadline_and_cancellation_cover_tokenization(self):
        calls=[]
        raw=SimpleNamespace(request=lambda *a,**kw: calls.append(kw) or {})
        cancel=threading.Event()
        api=TaskAPI(raw,time.monotonic()+2,cancel,cooling_factory=lambda a,d: SimpleNamespace(deadline=d,request=a.request))
        api.request('/tokenize',{},timeout=15)
        self.assertLessEqual(calls[0]['timeout'],2)
        api.deadline=time.monotonic()-1
        with self.assertRaises(TimeoutError):api.request('/tokenize',{})
        cancel.set()
        with self.assertRaises(TaskCancelled):api.request('/tokenize',{})
        self.assertEqual(len(calls),1)

    def test_blocked_web_search_forces_synthesis_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir()
            ws=Workspace(root,Path(tmp)/'state')
            guard=SimpleNamespace(exhausted=False)
            ws.research_guard=guard
            calls=[]
            def web_call(n,args):
                calls.append(n);guard.exhausted=True
                return 'Web limit reached.'
            ws.call=web_call
            payloads=[]
            answers=iter([reply({'tool_calls':[call('web_search',{'query':'news'})]}),
                          reply({'tool_calls':[call('web_search',{'query':'news'},'d')]}),
                          reply({'content':'Available results were limited.'})])
            def request(path,payload,**kw):
                payloads.append(payload)
                return next(answers)
            agent=Agent(SimpleNamespace(request=request),ws,'Find news',Path(tmp)/'checkpoint.json')
            agent.tools.append({'type':'function','function':{'name':'web_search'}})
            try:
                with patch.object(Agent,'compact',lambda a:a.payload()):result=agent.run()
                self.assertEqual(result['status'],'completed_unverified')
                self.assertEqual(calls,['web_search'])
                self.assertNotIn('web_search',[t['function']['name'] for t in payloads[1]['tools']])
                self.assertEqual(payloads[2]['tool_choice'],'none')
                self.assertEqual(payloads[2]['tools'],[])
            finally:ws.db.close()

    def test_batch_read_omits_overread_files_and_preserves_new_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir()
            ws=Workspace(root,Path(tmp)/'state',True)
            calls=[];original=ws.call
            def tool(n,args):
                if n=='read_files':
                    calls.append(args['paths'])
                    return 'Source: '+', '.join(args['paths'])
                return original(n,args)
            ws.call=tool
            reads=[call('read_files',{'paths':['common.py',f'{i}.py']},str(i)) for i in range(6)]
            reads.append(call('write_file',{'path':'app.py','content':'x=1\n'},'write'))
            answers=iter([reply({'tool_calls':reads}),reply({'content':'Created app.py.'})])
            agent=Agent(SimpleNamespace(request=lambda *a,**kw:next(answers)),ws,'Build a program',Path(tmp)/'checkpoint.json')
            agent.tools.append({'type':'function','function':{'name':'read_files'}})
            agent.require_changes=True
            try:
                with patch.object(Agent,'compact',lambda a:a.payload()):result=agent.run()
                self.assertEqual(result['status'],'completed_unverified')
                self.assertEqual(calls[-1],['5.py'])
                self.assertTrue((root/'app.py').exists())
                restored=Agent(None,ws,'Build a program',Path(tmp)/'checkpoint.json')
                restored.restore(allow_completed=True)
                self.assertEqual(restored.discovery_streak,agent.discovery_streak)
            finally:ws.db.close()


if __name__=='__main__':unittest.main()
