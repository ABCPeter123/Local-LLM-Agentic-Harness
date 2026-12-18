"""Regression tests for slot persistence, email access and command-view logging."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from jarvis_acceleration import GIB, SlotCache, slot_options, tuning
from jarvis_connectors import email_availability
from jarvis_tools import JarvisWorkspace, tools_for
from jarvis_ui import Hub
from agent import Agent, Workspace


class SlotTests(unittest.TestCase):
    def test_slot_configuration_is_versioned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);model=root/'m.gguf';runtime=root/'server.exe'
            model.write_bytes(b'GGUF');runtime.write_bytes(b'exe')
            with patch('jarvis_acceleration.shutil.disk_usage',return_value=Mock(free=8*GIB)):
                flags,first=slot_options('--slot-save-path PATH',root/'cache',model,'auto',{},runtime,99,2)
                _,same=slot_options('--slot-save-path PATH',root/'cache',model,'auto',{},runtime,99,2)
                _,other=slot_options('--slot-save-path PATH',root/'cache',model,'auto',{},runtime,99,0)
            self.assertEqual(flags[0],'--slot-save-path')
            self.assertEqual(first,same);self.assertNotEqual(first,other)
            self.assertEqual(slot_options('--cache-ram N',root,model,'auto',{},runtime,99,2),([],None))

    def test_save_restore_and_failed_save_preserves_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'slot.bin').write_bytes(b'old')
            def request(path,data,timeout):
                if 'restore' in path:return {'n_restored':12}
                (root/data['filename']).write_bytes(b'new')
                return {'n_saved':12}
            api=Mock(request=request);cache=SlotCache(api,root)
            self.assertTrue(cache.restore());self.assertTrue(cache.save())
            self.assertEqual((root/'slot.bin').read_bytes(),b'new')
            api.request=Mock(side_effect=OSError('offline'))
            self.assertFalse(cache.save());self.assertEqual((root/'slot.bin').read_bytes(),b'new')

    def test_auto_cache_uses_available_memory(self):
        self.assertGreater(int(tuning('auto',available=8*GIB,cpus=12)['settings']['--cache-ram']),4096)


class EmailAndLogTests(unittest.TestCase):
    def test_email_is_exposed_only_when_enabled_and_requires_approval(self):
        servers={'gmail':{'jarvis_builtin':True,'jarvis_send':True}}
        names=lambda configs:{x['function']['name'] for x in tools_for(servers=configs)}
        self.assertIn('send_email',names(servers));self.assertNotIn('send_email',names({}))
        self.assertTrue(email_availability(servers)['gmail']['send_enabled'])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir()
            approve=Mock(return_value=False)
            ws=JarvisWorkspace(root,Path(tmp)/'state',True,servers=servers,external_approval=approve)
            try:
                args={'to':'test@example.org','subject':'Test','body':'Hello'}
                with patch('jarvis_tools.mcp_request',return_value={'ok':True}) as send:
                    self.assertIn('Denied',ws.call('send_email',args));send.assert_not_called()
                    approve.return_value=True
                    self.assertIn('ok',ws.call('send_email',args))
                    self.assertEqual(send.call_args.args[2],'tools/call')
                    self.assertEqual(send.call_args.args[3]['name'],'gmail_send')
            finally:ws.db.close()

    def test_operational_log_retains_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub=Hub();hub.operation_log=Path(tmp)/'operations.jsonl'
            hub.event('tool_start',{'name':'read_file','target':'a.py'})
            hub.event('tool_result',{'name':'read_file','result':'source'})
            rows=[json.loads(line) for line in hub.operation_log.read_text(encoding='utf8').splitlines()]
            self.assertEqual([r['kind'] for r in rows],['tool_start','tool_result'])


class RepeatTests(unittest.TestCase):
    def test_repeated_reads_trigger_action_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir();(root/'a.py').write_text('x=1',encoding='utf8')
            ws=Workspace(root,Path(tmp)/'state',True)
            requests=[]
            class API:
                def request(self,path,payload,timeout):
                    if path!='/v1/chat/completions':raise NotImplementedError
                    requests.append(payload)
                    i=len(requests)
                    if i<=3:
                        name='read_file';args={'path':'a.py'}
                    elif i==4:
                        self_names={t['function']['name'] for t in payload['tools']}
                        if 'read_file' in self_names:raise AssertionError('Read tool was not restricted')
                        name='edit_file';args={'path':'a.py','old':'x=1','new':'x=2'}
                    else:return {'choices':[{'message':{'content':'Updated.'},'finish_reason':'stop'}]}
                    return {'choices':[{'message':{'tool_calls':[{'id':str(i),'function':{
                        'name':name,'arguments':json.dumps(args)}}]},'finish_reason':'tool_calls'}]}
            try:
                agent=Agent(API(),ws,'Update a.py',Path(tmp)/'checkpoint.json',steps=6)
                agent.repeat_guard=True;agent.repeat_streak=0
                result=agent.run()
                self.assertEqual(result['status'],'completed_unverified',result)
                self.assertEqual((root/'a.py').read_text(encoding='utf8'),'x=2')
            finally:ws.db.close()


if __name__=='__main__':unittest.main()
