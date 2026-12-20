import json
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from jarvis_research_mail import accepted, checkpoint_data, request_spec, run, save, MARKER

REQUEST='send to test@example.com an email about recent news regarding stocks and etfs'


class Workspace:
    web=True
    servers={'gmail':{'jarvis_builtin':True,'jarvis_send':True}}

    def __init__(self,send=None):
        self.calls=[]
        self.send=send or json.dumps({'content':[{'type':'text','text':'{"id":"123","labelIds":["SENT"]}'}]})

    def call(self,name,args):
        self.calls.append((name,args))
        if name=='web_search_many':
            item={'title':'Market update','url':'https://example.org/news',
                  'snippet':'A dated market report.','published_at':datetime.now(timezone.utc).isoformat()}
            return json.dumps({'searches':[{'results':[item]}]})
        if name=='web_fetch':return 'A dated market report. '*15
        if name=='send_email':return self.send
        raise AssertionError(name)


class Api:
    def request(self,path,payload,timeout):
        assert path=='/v1/chat/completions'
        return {'choices':[{'finish_reason':'stop','message':{'content':'A short update.'}}]}


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'task.json';self.cancel=threading.Event()

    def test_intent_and_followup(self):
        spec=request_spec(REQUEST)
        self.assertEqual(spec['to'],'test@example.com')
        self.assertEqual(spec['topic'],'stocks and etfs')
        self.assertIsNone(request_spec('Explain email security'))
        self.assertIsNone(request_spec("Don't send to test@example.com news about stocks"))
        self.assertIsNone(request_spec('Draft an email about news regarding stocks for test@example.com'))
        self.assertIsNone(request_spec('Can you explain how to send news about stocks to test@example.com'))
        self.assertIsNone(request_spec('Send to a@example.com and b@example.com news about AI'))
        history=[{'request':REQUEST,'status':'interrupted','answer':'Task paused.'}]
        self.assertTrue(request_spec('continue my last prompt',history)['uncertain'])
        history[0]['answer']='Would you like me to send this summary to test@example.com?'
        self.assertTrue(request_spec('yes',history)['uncertain'])
        history[0]['answer']='Would you like another market summary?'
        self.assertIsNone(request_spec('yes',history))

    def test_search_draft_send_once(self):
        ws=Workspace();result=run(Api(),ws,request_spec(REQUEST),self.path,self.cancel)
        self.assertIn('accepted',result['answer'])
        self.assertEqual([n for n,_ in ws.calls],['web_search_many','web_fetch','send_email'])
        email=ws.calls[-1][1]
        self.assertEqual(email['to'],'test@example.com')
        self.assertIn('https://example.org/news',email['body'])
        self.assertEqual(checkpoint_data(self.path)['stage'],'sent')
        run(Api(),ws,request_spec(REQUEST),self.path,self.cancel,resume=True)
        self.assertEqual(len(ws.calls),3)

    def test_denied_and_unknown_never_replay(self):
        for response,stage in [('Denied. External action was not approved.','not_sent'),
                               ('ERROR: connection lost','send_uncertain')]:
            ws=Workspace(response)
            result=run(Api(),ws,request_spec(REQUEST),self.path,self.cancel)
            self.assertEqual(result['status'],'incomplete')
            self.assertEqual(checkpoint_data(self.path)['stage'],stage)
            count=len(ws.calls)
            run(Api(),ws,request_spec(REQUEST),self.path,self.cancel,resume=True)
            self.assertEqual(len(ws.calls),count)

    def test_no_account_no_send(self):
        ws=Workspace();ws.servers={}
        result=run(Api(),ws,request_spec(REQUEST),self.path,self.cancel)
        self.assertIn('No send-enabled',result['answer'])
        self.assertNotIn('send_email',[n for n,_ in ws.calls])

    def test_no_results_no_send(self):
        ws=Workspace()
        ws.call=lambda n,a:'{"searches":[]}'
        result=run(Api(),ws,request_spec(REQUEST),self.path,self.cancel)
        self.assertIn('No dated',result['answer'])

    def test_cancel_and_resume_draft(self):
        save(self.path,{'workflow':MARKER,**request_spec(REQUEST),'stage':'draft',
                        'sources':[{'title':'Report','url':'https://example.org','published_at':'2026-12-18'}]})
        ws=Workspace();self.cancel.set()
        result=run(Api(),ws,None,self.path,self.cancel,resume=True)
        self.assertEqual(result['status'],'interrupted');self.assertFalse(ws.calls)
        self.cancel.clear()
        run(Api(),ws,None,self.path,self.cancel,resume=True)
        self.assertEqual([n for n,_ in ws.calls],['send_email'])

    def test_acceptance_requires_provider_evidence(self):
        self.assertFalse(accepted('{"isError":true,"content":[]}'))
        self.assertFalse(accepted('ERROR: timeout'))
        self.assertTrue(accepted('{"content":[{"type":"text","text":"{\\"accepted\\":true}"}]}'))

    def test_execute_task_routes_and_clears_journal(self):
        from jarvis import execute_task
        from jarvis_persistence import read_active
        root=self.path.parent/'project';root.mkdir()
        state=self.path.parent/'state';state.mkdir()
        ws=Workspace();ws.root=root
        ws.db=SimpleNamespace(close=lambda:None)
        with patch('jarvis.JarvisWorkspace',return_value=ws),patch('jarvis.TaskAPI',return_value=Api()):
            result=execute_task(SimpleNamespace(),root,state,REQUEST,[],commands=False,web=True,
                servers=ws.servers,read_only=False,verify=None,budget=60,steps=5,rounds=1)
        self.assertIn('accepted',result['answer'])
        self.assertIsNone(read_active(state))
        self.assertEqual([n for n,_ in ws.calls].count('send_email'),1)

    def test_provider_error_blocks_repeat_send(self):
        from jarvis_tools import JarvisWorkspace
        root=self.path.parent/'project';root.mkdir()
        ws=JarvisWorkspace(root,self.path.parent/'state',True,servers=Workspace.servers,
                           external_approval=lambda *args:True)
        self.addCleanup(ws.db.close)
        args={'to':'test@example.com','subject':'News','body':'Report'}
        with patch('jarvis_tools.mcp_request',side_effect=TimeoutError('lost response')) as send:
            self.assertIn('ERROR',ws.call('send_email',args))
            self.assertIn('uncertain',ws.call('send_email',args))
            self.assertEqual(send.call_count,1)

    def test_successful_send_deduplicates(self):
        from jarvis_tools import JarvisWorkspace
        root=self.path.parent/'project';root.mkdir()
        ws=JarvisWorkspace(root,self.path.parent/'state',True,servers=Workspace.servers,
                           external_approval=lambda *args:True)
        self.addCleanup(ws.db.close)
        response={'content':[{'type':'text','text':'{"id":"123"}'}]}
        args={'to':'test@example.com','subject':'News','body':'Report'}
        with patch('jarvis_tools.mcp_request',return_value=response) as send:
            ws.call('send_email',args)
            self.assertIn('already accepted',ws.call('send_email',args))
            self.assertEqual(send.call_count,1)

    def test_prior_uncertainty_is_visible_to_approver(self):
        from jarvis_tools import JarvisWorkspace
        root=self.path.parent/'project';root.mkdir()
        reviews=[]
        ws=JarvisWorkspace(root,self.path.parent/'state',True,servers=Workspace.servers,
                           external_approval=lambda p,t,a:reviews.append(a) or False)
        self.addCleanup(ws.db.close)
        ws.email_prior_uncertain=True
        result=ws.call('send_email',{'to':'test@example.com','subject':'News','body':'Report'})
        self.assertTrue(result.startswith('Denied'))
        self.assertIn('_previous_send_warning',reviews[0])

    def test_approval_is_visible_and_cancelable(self):
        from jarvis_ui import Hub
        hub=Hub();answers=[]
        worker=threading.Thread(target=lambda:answers.append(
            hub.approve_external('gmail','gmail_send',{'to':'test@example.com'},self.cancel)))
        worker.start()
        try:
            for _ in range(100):
                if hub.approval_request:break
                time.sleep(.01)
            self.assertIn('Waiting for approval',hub.stage)
            self.assertTrue(any(e['kind']=='notice' for e in hub.events))
        finally:
            self.cancel.set();worker.join(2)
        self.assertEqual(answers,[False])
        self.assertIsNone(hub.approval_request)


if __name__=='__main__':unittest.main()
