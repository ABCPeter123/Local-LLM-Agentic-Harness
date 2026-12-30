import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis import JarvisAgent, spoken
from jarvis_capabilities import capability_report, discover_mcp
from jarvis_style import plain_response
from jarvis_tools import JarvisWorkspace


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name);self.root=self.base/'project';self.root.mkdir()

    def workspace(self):
        ws=JarvisWorkspace(self.root,self.base/'state',True,None,commands=True)
        self.addCleanup(ws.db.close)
        return ws

    def test_command_retains_read_receipts(self):
        path=self.root/'x.py';path.write_text('value=1\n',encoding='utf8')
        ws=self.workspace()
        self.assertIn('revision',ws.call('read_file',{'path':'x.py'}))
        result=ws.call('run_command',{'argv':[sys.executable,'-c','print(42)'],'timeout':5})
        self.assertIn('exit=0',result);self.assertIn('42',result)
        self.assertIn(str(path.resolve()),ws.read_hash)
        self.assertIn('Written',ws.call('edit_file',{'path':'x.py','old':'value=1','new':'value=2'}))

    def test_command_invalidates_changed_receipts(self):
        path=self.root/'x.py';path.write_text('value=1\n',encoding='utf8')
        ws=self.workspace();ws.call('read_file',{'path':'x.py'})
        result=ws.call('run_command',{'argv':[sys.executable,'-c',
            "from pathlib import Path; Path('x.py').write_text('value=2')"],'timeout':5})
        self.assertIn('exit=0',result)
        self.assertNotIn(str(path),ws.read_hash)
        self.assertIn('Read current file',ws.call('edit_file',{'path':'x.py','old':'value=2','new':'value=3'}))

    def test_invalid_python_has_actionable_feedback(self):
        ws=self.workspace()
        result=ws.call('run_command',{'argv':[sys.executable,'-c','with open(']})
        self.assertIn('syntax error',result)
        self.assertIn('edit_file',result)
        self.assertNotIn('UnboundLocalError',result)

    def test_tool_inventory_matches_agent(self):
        ws=self.workspace()
        from unittest.mock import Mock
        agent=JarvisAgent(Mock(),ws,'List capabilities',self.base/'task.json',5)
        actual={t['function']['name'] for t in agent.available_tools}|{'enable_tool_group'}
        report=capability_report(True,False,True,False,{})
        self.assertEqual(actual,{t['name'] for t in report['tools']})
        self.assertEqual(report['skills'],[])
        self.assertNotIn('web_search',actual)
        self.assertIn('list_capabilities',ws.call('list_capabilities',{}))
        self.assertIn('run_command',actual)
        self.assertNotIn('run_command',{t['function']['name'] for t in agent.tools})

    def test_mcp_discovery(self):
        with patch('jarvis_mcp.request',return_value={'tools':[{'name':'echo','description':'Echo'}]}) as req:
            result=discover_mcp({'local':{}},self.root)
        self.assertEqual(result['local']['tools'][0]['name'],'echo')
        self.assertTrue(req.call_args.kwargs['paginate'])
        with patch('jarvis_mcp.request',side_effect=TimeoutError('timeout')):
            self.assertIn('error',discover_mcp({'local':{}},self.root)['local'])

    def test_mcp_pagination_same_process(self):
        script=self.base/'server.py'
        script.write_text("""import json,sys
for line in sys.stdin:
    m=json.loads(line)
    if 'id' not in m:continue
    if m['method']=='initialize':r={}
    elif not m['params'].get('cursor'):r={'tools':[{'name':'one'}],'nextCursor':'next'}
    else:r={'tools':[{'name':'two'}]}
    print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r}),flush=True)
""",encoding='utf8')
        report=discover_mcp({'local':{'command':sys.executable,'args':[str(script)]}},self.root)
        self.assertEqual([t['name'] for t in report['local']['tools']],['one','two'])
        self.assertFalse(report['local']['truncated'])

    def test_mcp_list_paging_and_schema(self):
        ws=self.workspace();ws.servers={'local':{}}
        items=[{'name':f'tool_{i}','description':'Example','inputSchema':{'type':'object'}} for i in range(15)]
        with patch('jarvis_tools.mcp_request',return_value={'tools':items}):
            first=json.loads(ws.call('mcp_list',{'server':'local'}))
            self.assertEqual(len(first['tools']),12);self.assertEqual(first['next_offset'],12)
            second=json.loads(ws.call('mcp_list',{'server':'local','offset':12}))
            self.assertEqual(len(second['tools']),3);self.assertIsNone(second['next_offset'])
            schema=json.loads(ws.call('mcp_list',{'server':'local','tool':'tool_14'}))
            self.assertEqual(schema['inputSchema'],{'type':'object'})

    def test_prose_style_preserves_code(self):
        self.assertEqual(plain_response('Done.\n\n\U0001f680'), 'Done.')
        self.assertEqual(plain_response('Result \U0001f44d\U0001f3fd\n```python\nx="\U0001f600"\n```'),
                         'Result\n```python\nx="\U0001f600"\n```')
        self.assertNotIn('\U0001f680',spoken('Done. \U0001f680','verified'))

    def test_capability_reports_phone_calling(self):
        from jarvis_freefall_tools import capability_answer
        ans=capability_answer({'web':False,'write':True,'commands':False},False,True)
        self.assertIn('phone calling setup',ans['answer'])
        self.assertNotIn('make outbound phone calls',ans['answer'])
        report=capability_report(True,False,False,False,{})
        self.assertTrue(any('phone calling' in w.lower() for w in report['workflows']))
        self.assertIn('start_phone_call',{t['name'] for t in report['tools']})


if __name__=='__main__':unittest.main()
