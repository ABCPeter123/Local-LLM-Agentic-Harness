import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from jarvis_code_checks import check_source,api_outline
from jarvis_monitor import ResourceMonitor, file_tree, file_view, git_detail, parse_gpu, workspace_path
from jarvis_runtime import discover_python, failure_hint, resolve_argv, run
from jarvis_tools import JarvisWorkspace
from jarvis_ui import Hub


class RuntimeMonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.work=self.root/'project';self.work.mkdir()
        self.state=self.root/'state'

    def test_local_import_check_and_syntax(self):
        (self.work/'voice_assets.py').write_text('def voice_path(): pass\n')
        self.assertIn('does not exist',check_source(self.work,'audio.py','from voice_assets import get_model\n'))
        self.assertEqual('',check_source(self.work,'audio.py','from voice_assets import voice_path\n'))
        self.assertIn('syntax error',check_source(self.work,'audio.py','def ('))
        self.assertEqual('',check_source(self.work,'audio.py','from voice_assets import get_model\n',
                                         'from voice_assets import get_model\n'))

    def test_runtime_and_failed_commands(self):
        discover_python.cache_clear()
        rows,selected=discover_python(str(self.work))
        self.assertTrue(rows)
        if selected:
            self.assertEqual(resolve_argv(['pip','--version'],self.work),[selected['exe'],'-m','pip','--version'])
        self.assertIn('externally managed',failure_hint('externally-managed-environment'))
        code,out=run([sys.executable,'-c','print(42)'],self.work,5)
        self.assertEqual(code,0);self.assertIn('42',out)
        ws=JarvisWorkspace(self.work,self.state,True,commands=True)
        self.addCleanup(ws.db.close)
        args={'argv':[sys.executable,'-c','raise RuntimeError("failure")']}
        self.assertIn('exit=1',ws.call('run_command',args))
        self.assertIn('Same command already failed',ws.call('run_command',args))

    def test_plotly_failure_guidance(self):
        error="Figure.add_trace() got an unexpected keyword argument 'column'"
        self.assertIn('col, not column',failure_hint(error))
        self.assertIn('fig.print_grid()',failure_hint('The (row, col) pair sent is out of range.'))
        ws=JarvisWorkspace(self.work,self.state,True,commands=True)
        self.addCleanup(ws.db.close)
        args={'argv':[sys.executable,'-c',f'raise TypeError({error!r})']}
        result=ws.call('run_command',args)
        self.assertIn('exit=1',result)
        self.assertIn('Recovery: Plotly',result)
        self.assertIn('col, not column',ws.call('run_command',args))

    def test_edits_reject_invented_symbols(self):
        (self.work/'voice_assets.py').write_text('def voice_path(): pass\n')
        ws=JarvisWorkspace(self.work,self.state,True)
        self.addCleanup(ws.db.close)
        result=ws.call('write_file',{'path':'audio.py','content':'from voice_assets import get_model\n'})
        self.assertIn('does not exist',result)
        self.assertFalse((self.work/'audio.py').exists())
        self.assertIn('Written',ws.call('write_file',{'path':'audio.py','content':'from voice_assets import voice_path\n'}))

    def test_api_outline_and_encoded_powershell(self):
        import base64
        self.assertIn('f(a, b=2)',api_outline('def f(a, b=2): pass'))
        (self.work/'module.py').write_text('def outer():\n    def hidden(): pass\n')
        self.assertIn('does not exist',check_source(self.work,'a.py','from module import hidden'))
        ws=JarvisWorkspace(self.work,self.state,True,commands=True)
        self.addCleanup(ws.db.close)
        selected={'exe':sys.executable}
        with patch('shutil.which',return_value='powershell.exe'), \
             patch('jarvis_runtime.discover_python',return_value=([],selected)), \
             patch('jarvis_tools.run_local',return_value=(0,'ok')) as run_command:
            result=ws.call('run_powershell',{'script':'Get-Location','cwd':str(self.root)})
        self.assertIn('exit=0',result)
        argv,cwd,timeout,python_dir=run_command.call_args.args
        self.assertEqual(cwd,self.root.resolve())
        self.assertIn('-EncodedCommand',argv)
        self.assertIn('Get-Location',base64.b64decode(argv[-1]).decode('utf-16le'))

    def test_tree_and_file_access(self):
        (self.work/'main.py').write_text('print(1)')
        (self.work/'.env').write_text('secret')
        (self.work/'node_modules').mkdir()
        (self.work/'node_modules'/'x.js').write_text('secret')
        self.assertEqual([x['path'] for x in file_tree(self.work)['entries']],['main.py'])
        self.assertEqual(file_view(self.work,'main.py')['text'],'print(1)')
        for name in ('../outside','.env','node_modules/x.js'):
            with self.assertRaises(ValueError):workspace_path(self.work,name)
        if os.name!='nt':
            (self.work/'link').symlink_to(self.root,target_is_directory=True)
            with self.assertRaises(ValueError):workspace_path(self.work,'link/state')

    def test_gpu_and_monitor(self):
        row=parse_gpu('0, NVIDIA GPU, 65, 92, 50, 3200, 4096, 1200, 3500, 70.5, 75')[0]
        self.assertEqual(row['temperature'],65)
        self.assertEqual(row['memory_used'],3200)
        monitor=ResourceMonitor(self.work,interval=.05)
        with patch('jarvis_monitor.gpu_sample',return_value=[row]),patch('jarvis_monitor.git_info',return_value={'available':False}):
            monitor.start()
            try:
                monitor.snapshot(True)
                deadline=time.monotonic()+2
                while time.monotonic()<deadline and not monitor.snapshot(True).get('tree'):time.sleep(.02)
                snap=monitor.snapshot(True)
                self.assertTrue(snap['history']);self.assertIn('tree',snap)
            finally:monitor.close()
        with self.assertRaises(ValueError):git_detail(self.work,'--help')

    def test_session_tokens_do_not_double_count(self):
        hub=Hub();job=hub.submit('first')
        hub.progress('model_start',{})
        hub.progress('model_metrics',{'tokens':10,'decode_tps':4})
        hub.progress('model_metrics',{'tokens':8,'decode_tps':4})
        hub.progress('model_start',{})
        hub.progress('model_metrics',{'tokens':3,'decode_tps':5})
        self.assertEqual(hub.session_tokens,11)
        hub.finish(job,{'status':'completed_unverified','answer':'done'})
        hub.submit('next');hub.progress('model_start',{})
        hub.progress('model_metrics',{'tokens':2})
        self.assertEqual(hub.session_tokens,13)


if __name__=='__main__':unittest.main()
