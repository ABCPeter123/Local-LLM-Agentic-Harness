"""Offline integration tests for bounded research and final synthesis."""
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent import Agent
from jarvis_persistence import finish_research, progress_key, supervise
from jarvis_research_guard import ResearchGuard, WEB_TOOLS
from jarvis_tools import JarvisWorkspace, tools_for


def search_result(query, _links=None):
    slug=query.lower().replace(' ', '-')
    return {'results':[{'title':query,'url':'https://example.org/'+slug,
                        'snippet':'Evidence for '+query,'published_at':'2026-12-18',
                        'provider':'offline'}], 'failed_providers':[]}


def reply(message):
    return {'choices':[{'finish_reason':'stop','message':message}]}


def tool_call(name,args):
    return {'id':'call_1','type':'function','function':{'name':name,'arguments':json.dumps(args)}}


class ResearchCompletionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name);self.root=self.base/'project';self.root.mkdir()
        self.ws=JarvisWorkspace(self.root,self.base/'state',True,web=True)
        self.addCleanup(self.ws.db.close)

    def test_batch_search_caches_and_retains_dated_sources(self):
        with patch('jarvis_web_search.search',side_effect=search_result) as search:
            result=json.loads(self.ws.call('web_search_many',{'queries':['AI releases','AI chips','AI policy']}))
            again=json.loads(self.ws.call('web_search_many',{'queries':['AI releases']}))
        self.assertEqual(search.call_count,3)
        self.assertEqual(len(result['searches']),3)
        self.assertEqual(again['searches'][0]['results'][0]['published_at'],'2026-12-18')
        evidence=self.ws.research_guard.evidence()
        self.assertEqual(len(evidence),3)
        self.assertTrue(all(item['url'].startswith('https://example.org/') for item in evidence))

    def test_batch_obeys_budget_and_validates_before_search(self):
        self.ws.research_guard=ResearchGuard(searches=1)
        with patch('jarvis_web_search.search',side_effect=search_result) as search:
            bad=self.ws.call('web_search_many',{'queries':['AI releases','']})
            self.assertIn('ERROR',bad);search.assert_not_called()
            data=json.loads(self.ws.call('web_search_many',{'queries':['AI releases','AI chips','AI policy']}))
        self.assertEqual(search.call_count,1)
        self.assertTrue(self.ws.research_guard.exhausted)
        self.assertIn('notice',data['searches'][1])
        self.assertEqual(len(data['searches']),2)

    def test_progress_tracks_unique_evidence_but_not_duplicate_reads(self):
        agent=SimpleNamespace(ws=self.ws,require_changes=False,receipts=['read_file: A'])
        before=progress_key(agent)
        agent.receipts.append('read_file: A')
        self.assertEqual(before,progress_key(agent))
        with patch('jarvis_web_search.search',side_effect=search_result):
            self.ws.call('web_search',{'query':'AI releases'})
        self.assertNotEqual(before,progress_key(agent))
        agent.require_changes=True
        before=progress_key(agent);agent.receipts.append('read_file: B')
        self.assertEqual(before,progress_key(agent))

    def test_finish_uses_one_tool_free_call_with_sources(self):
        with patch('jarvis_web_search.search',side_effect=search_result):
            self.ws.call('web_search',{'query':'AI releases'})
        payloads=[]
        def request(path,payload,**kwargs):
            payloads.append(payload)
            return reply({'content':'A release was reported. https://example.org/ai-releases'})
        agent=Agent(SimpleNamespace(request=request),self.ws,'Find AI news',self.base/'checkpoint.json')
        agent.require_changes=False
        with patch.object(Agent,'compact',lambda a:a.payload()):
            result=finish_research(agent)
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual(len(payloads),1)
        self.assertEqual(payloads[0]['tools'],[]);self.assertEqual(payloads[0]['tool_choice'],'none')
        self.assertIn('https://example.org/ai-releases',json.dumps(payloads[0]['messages']))
        self.assertFalse(agent.final_answer_only)

    def test_final_synthesis_cannot_execute_model_tool_calls(self):
        with patch('jarvis_web_search.search',side_effect=search_result):
            self.ws.call('web_search',{'query':'AI releases'})
        def request(path,payload,**kwargs):
            self.assertEqual(payload['tool_choice'],'none')
            return reply({'tool_calls':[tool_call('write_file',{'path':'bad.py','content':'x=1'})]})
        agent=Agent(SimpleNamespace(request=request),self.ws,'Find AI news',self.base/'checkpoint.json')
        agent.require_changes=False
        with patch.object(Agent,'compact',lambda a:a.payload()):
            self.assertIsNone(finish_research(agent))
        self.assertFalse((self.root/'bad.py').exists())
        self.assertEqual(agent.status,'incomplete')
        self.assertFalse(agent.final_answer_only)

    def test_final_synthesis_rejects_textual_tool_markup(self):
        with patch('jarvis_web_search.search',side_effect=search_result):
            self.ws.call('web_search',{'query':'AI releases'})
        markup='<tool_call>'+json.dumps({'name':'write_file','arguments':{'path':'bad.py','content':'x=1'}})+'</tool_call>'
        agent=Agent(SimpleNamespace(request=lambda *a,**kw:reply({'content':markup})),
                    self.ws,'Find AI news',self.base/'checkpoint.json')
        agent.require_changes=False
        with patch.object(Agent,'compact',lambda a:a.payload()):
            self.assertIsNone(finish_research(agent))
        self.assertFalse((self.root/'bad.py').exists())
        self.assertEqual(agent.status,'incomplete')

    def test_finish_skips_coding_tasks_and_empty_evidence(self):
        agent=SimpleNamespace(ws=self.ws,require_changes=False)
        self.assertIsNone(finish_research(agent))
        with patch('jarvis_web_search.search',side_effect=search_result):
            self.ws.call('web_search',{'query':'AI releases'})
        agent.require_changes=True
        self.assertIsNone(finish_research(agent))

    def test_batch_web_tool_removed_after_limit(self):
        self.ws.research_guard=ResearchGuard(searches=1)
        payloads=[]
        def request(path,payload,**kwargs):
            payloads.append(payload)
            if len(payloads)==1:
                return reply({'tool_calls':[tool_call('web_search_many',{'queries':['AI releases','AI chips']})]})
            return reply({'content':'A release was reported. https://example.org/ai-releases'})
        agent=Agent(SimpleNamespace(request=request),self.ws,'Find AI news',self.base/'checkpoint.json')
        agent.tools.extend(t for t in tools_for(web=True) if t['function']['name'] in WEB_TOOLS)
        agent.require_changes=False
        with patch('jarvis_web_search.search',side_effect=search_result) as search, \
                patch.object(Agent,'compact',lambda a:a.payload()):
            result=agent.run()
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual(search.call_count,1)
        self.assertFalse(set(WEB_TOOLS) & {t['function']['name'] for t in payloads[1]['tools']})
        self.assertIn('Synthesize',payloads[1]['messages'][-1]['content'])

    def test_supervisor_synthesizes_after_stalled_research(self):
        payloads=[]
        def request(path,payload,**kwargs):
            payloads.append(payload)
            if payload['tool_choice']=='none':
                return reply({'content':'A release was reported. https://example.org/ai-releases'})
            return reply({'tool_calls':[tool_call('web_search',{'query':'AI releases'})]})
        agent=Agent(SimpleNamespace(request=request),self.ws,'Find AI news',self.base/'checkpoint.json')
        agent.tools.extend(t for t in tools_for(web=True) if t['function']['name'] in WEB_TOOLS)
        agent.require_changes=False
        with patch('jarvis_web_search.search',side_effect=search_result) as search, \
                patch.object(Agent,'compact',lambda a:a.payload()):
            result=supervise(agent,SimpleNamespace(deadline=None),steps=1,budget=30,
                             cancel=threading.Event(),rounds=4)
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual(search.call_count,1)
        self.assertEqual(payloads[-1]['tool_choice'],'none')
        self.assertIn('https://example.org/ai-releases',json.dumps(payloads[-1]['messages']))


if __name__=='__main__':unittest.main()
