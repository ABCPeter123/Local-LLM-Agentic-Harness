"""Regression checks for search freshness, telemetry, research and audio recovery."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from jarvis_web_search import parse_date, rank_results, row, search, wants_fresh
from jarvis_audio_host import AudioDeviceError, with_microphone_retry, transcribe
from jarvis_subagents import ResearchAgents
from jarvis_ui import Hub
from jarvis_stream import stream_chat


class SearchTests(unittest.TestCase):
    def test_news_excludes_stale_undated_and_future_results(self):
        now=datetime(2026,12,18,tzinfo=timezone.utc)
        rows=[row('old','https://a.test/1',published='2024-12-16',provider='a'),
              row('unknown','https://a.test/2',provider='a'),
              row('recent','https://a.test/3',published='2026-12-17',provider='a'),
              row('future','https://a.test/4',published='2027-02-01',provider='a')]
        self.assertEqual([r['title'] for r in rank_results([rows],True,now)],['recent'])
        self.assertEqual(len(rank_results([rows],False,now)),4)
        self.assertTrue(wants_fresh('most recent news about AI'))
        self.assertEqual(parse_date('Fri, 18 Dec 2026 12:00:00 GMT').hour,12)

    def test_rank_fuses_duplicate_urls(self):
        a=row('A','https://example.com/story',provider='one')
        b=row('B','https://example.com/other',provider='one')
        c=row('A','https://www.example.com/story',snippet='details',provider='two')
        results=rank_results([[b,a],[c]],False)
        self.assertEqual(len(results),2)
        self.assertEqual(results[0]['snippet'],'details')

    def test_provider_failure_falls_back_and_never_fabricates(self):
        with patch('jarvis_web_search.brave',side_effect=OSError('offline')), \
             patch('jarvis_web_search.news_rss',return_value=[]), \
             patch('jarvis_web_search.bing_news',return_value=[]):
            result=search('latest news about AI',lambda q:[],environ={'BRAVE_SEARCH_API_KEY':'test'})
        self.assertEqual(result['results'],[])
        self.assertIn('brave',result['failed_providers'])
        self.assertEqual(result['freshness_days'],7)

    def test_general_fallback_and_input_validation(self):
        fallback=Mock(return_value=[row('Docs','https://example.com',provider='fallback')])
        self.assertEqual(search('Python documentation',fallback,environ={})['results'][0]['title'],'Docs')
        with self.assertRaises(ValueError):search('',fallback,environ={})

    def test_news_request_does_not_generate_when_sources_are_missing(self):
        from jarvis import execute_task
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir();state=Path(tmp)/'state';state.mkdir()
            events=[];api=SimpleNamespace(profile={})
            with patch('jarvis_web_search.search',return_value={'results':[]}):
                result=execute_task(api,root,state,'Find the latest news about AI',[],commands=False,
                    web=True,servers={},read_only=True,verify=None,budget=10,steps=3,rounds=1,
                    on_event=lambda k,d:events.append(k))
            self.assertIn('could not verify',result['answer'])
            self.assertIn('tool_start',events)


class TelemetryTests(unittest.TestCase):
    def test_counts_include_reads_and_last_rate_survives_turns(self):
        hub=Hub();hub.submit('test')
        hub.progress('model_start',{})
        self.assertEqual(hub.stage,'Processing prompt')
        hub.progress('model_metrics',{'tokens':9,'seconds':2,'decode_tps':7.5,'decode_estimated':True})
        hub.progress('tool_start',{'name':'read_file','target':'a.py'})
        self.assertFalse(any(e['kind']=='tool_start' for e in hub.snapshot(0,compact=True)['events']))
        hub.progress('model_start',{})
        hub.progress('subagent_start',{'index':0})
        hub.progress('subagent_model',{'index':0})
        hub.progress('subagent_tool',{'index':0,'name':'search'})
        hub.progress('subagent_done',{'index':0})
        snap=hub.snapshot(0)
        self.assertEqual((snap['tool_actions'],snap['model_calls'],snap['active_subagents']),(2,3,0))
        self.assertEqual(snap['last_decode']['value'],7.5)
        hub.finish(hub.current_job,{'status':'completed_unverified','answer':'Done'})
        hub.submit('again')
        self.assertEqual(hub.snapshot(0)['last_decode']['value'],7.5)

    def test_stream_heartbeat_can_cancel_a_slow_prompt(self):
        release=threading.Event()
        def slow(*args,**kwargs):release.wait(2);return {}
        def cancel(*args):
            if args[3].get('heartbeat'):raise RuntimeError('cancelled')
        with patch('jarvis_stream._stream_chat',side_effect=slow):
            start=time.monotonic()
            try:
                with self.assertRaisesRegex(RuntimeError,'cancelled'):
                    stream_chat(1,'key','/chat',{},on_delta=cancel)
                self.assertLess(time.monotonic()-start,1.5)
            finally:release.set()


class ResearchTests(unittest.TestCase):
    def test_read_only_agents_use_shared_serial_model_slot(self):
        active=0;maximum=0;lock=threading.Lock();events=[]
        class API:
            manual_thermal=True
            def request(self,path,data,timeout):
                nonlocal active,maximum
                with lock:active+=1;maximum=max(maximum,active)
                time.sleep(.02)
                with lock:active-=1
                names={t['function']['name'] for t in data['tools']}
                if 'edit_file' in names:raise AssertionError('Write tool exposed')
                if not any(m['role']=='tool' for m in data['messages']):
                    return {'choices':[{'message':{'tool_calls':[{'id':'1','function':{
                        'name':'read_file','arguments':'{\"path\":\"a.py\"}'}}]}}]}
                return {'choices':[{'message':{'content':'Found evidence.'}}]}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir();state=Path(tmp)/'state';state.mkdir()
            (root/'a.py').write_text('x=1',encoding='utf8')
            agents=ResearchAgents(API(),root,state,False,time.monotonic()+10,threading.Event(),
                                  lambda k,d:events.append(k))
            result=agents.run(['Inspect A','Inspect B','Inspect C'])
            self.assertEqual(len(result),3);self.assertEqual(maximum,1)
            self.assertEqual(events.count('subagent_done'),3)
            with self.assertRaises(ValueError):agents.run(['x']*4)
            agents.cancel.set()
            with self.assertRaisesRegex(RuntimeError,'cancelled'):agents.run(['x'])

    def test_write_calls_are_rejected(self):
        class API:
            manual_thermal=True
            def request(self,*args,**kwargs):
                return {'choices':[{'message':{'tool_calls':[{'id':'1','function':{
                    'name':'write_file','arguments':json.dumps({'path':'bad.txt','content':'bad'})}}]}}]}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir();state=Path(tmp)/'state';state.mkdir()
            agents=ResearchAgents(API(),root,state,False,time.monotonic()+10,threading.Event())
            result=agents.run(['Inspect'])
            self.assertFalse((root/'bad.txt').exists())
            self.assertIn('ERROR',result[0]['evidence'][0]['result'])


class AudioTests(unittest.TestCase):
    def test_reconnect_is_bounded_and_cancel_aware(self):
        operation=Mock(side_effect=[AudioDeviceError('lost'),AudioDeviceError('lost'),'ok'])
        cancel=Mock();cancel.is_set.return_value=False;cancel.wait.return_value=False
        emit=Mock()
        self.assertEqual(with_microphone_retry(operation,cancel,emit),'ok')
        self.assertEqual(operation.call_count,3);self.assertEqual(emit.call_count,2)
        operation=Mock(side_effect=AudioDeviceError('lost'))
        with self.assertRaises(AudioDeviceError):with_microphone_retry(operation,cancel,emit)
        self.assertEqual(operation.call_count,3)

    def test_transcription_stops_on_cancel(self):
        cancel=threading.Event();cancel.set()
        segment=Mock(text='hello',no_speech_prob=0,avg_logprob=0)
        model=Mock();model.transcribe.return_value=(iter([segment]),None)
        self.assertEqual(transcribe(model,[0],cancel=cancel),'')

    @unittest.skipUnless(importlib.util.find_spec('numpy'),'numpy required')
    def test_preview_close_does_not_wait_for_slow_decode(self):
        import numpy as np
        from jarvis_live_audio import LiveWhisper
        entered=threading.Event();release=threading.Event();display=Mock()
        def slow(*args,cancel=None):entered.set();release.wait(2);return 'late'
        live=LiveWhisper(None,slow,display)
        try:
            live.push([np.zeros(480,dtype='float32')]*30,.03)
            self.assertTrue(entered.wait(1));start=time.monotonic();live.close()
            self.assertLess(time.monotonic()-start,.8)
        finally:release.set();live.thread.join(2)
        display.assert_not_called()


if __name__=='__main__':unittest.main()
