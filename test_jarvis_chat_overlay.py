import unittest
from types import SimpleNamespace

from jarvis_chat_fast import answer
from jarvis_ui import Hub


class ChatOverlayTests(unittest.TestCase):
    def test_normal_chat_streams_only_assistant_text_and_restores_callback(self):
        events=[]
        previous=lambda *args:None
        api=SimpleNamespace(on_delta=previous)
        def request(path,payload,timeout):
            api.on_delta(0,.1,'',{'heartbeat':True})
            api.on_delta(3,.3,'Hello there.',{})
            return {'choices':[{'message':{'content':'Hello there.'},'finish_reason':'stop'}]}
        api.request=request
        result=answer(api,'Tell me a joke',[],lambda *event:events.append(event))
        self.assertEqual(result['answer'],'Hello there.')
        self.assertIn(('assistant_delta',{'text':'Hello there.'}),events)
        self.assertIs(api.on_delta,previous)

    def test_desktop_delta_goes_to_overlay_but_phone_does_not(self):
        sent=[]
        hub=Hub();hub.response_overlay=SimpleNamespace(publish=sent.append)
        hub.current_job=SimpleNamespace(source='browser',stop_requested=False)
        hub.progress('assistant_delta',{'text':'Hello'})
        hub.current_job.source='phone'
        hub.progress('assistant_delta',{'text':'Private phone reply'})
        self.assertEqual(sent,['Hello'])

    def test_stream_keeps_task_cancellation_checks(self):
        def cancelled(*args):raise InterruptedError('Stopped')
        api=SimpleNamespace(on_delta=cancelled)
        def request(*args,**kwargs):api.on_delta(1,.1,'Hello',{})
        api.request=request
        with self.assertRaises(InterruptedError):answer(api,'Tell me a joke',[],lambda *_:None)
        self.assertIs(api.on_delta,cancelled)

    def test_speed_activity_is_sent_only_to_desktop(self):
        sent=[];hub=Hub()
        hub.response_overlay=SimpleNamespace(activity=lambda *args:sent.append(args))
        hub.current_job=SimpleNamespace(source='browser',stop_requested=False)
        hub.progress('model_start',{})
        self.assertEqual(sent[-1][0],'Processing prompt')
        hub.progress('model_metrics',{'tokens':12,'decode_tps':32.5,'decode_estimated':True})
        self.assertEqual(sent[-1][0],'Generating response')
        self.assertEqual(sent[-1][1]['decode_tps'],32.5)
        hub.current_job.source='phone';count=len(sent)
        hub.progress('model_metrics',{'tokens':14,'decode_tps':33})
        self.assertEqual(len(sent),count)


if __name__=='__main__':unittest.main()
