import json, tempfile, unittest, sys, os, subprocess
from pathlib import Path
from unittest.mock import patch
from agent import Workspace,Agent,calculate,preview
from tune40 import profiles
from evaluate import CASES,EXTENDED_CASES
from engine import command,BASE,EXE,MODEL

class Fake:
    def __init__(self,responses): self.responses=iter(responses)
    def request(self,path,data=None,timeout=0):
        if path=='/apply-template': return {'prompt':'small'}
        if path=='/tokenize': return {'tokens':[1,2,3]}
        return {'choices':[{'message':next(self.responses),'finish_reason':'stop'}],'usage':{'completion_tokens':5},'timings':{'cache_n':9}}

def call(n,**kwargs):return {'content':'','tool_calls':[{'id':'test','type':'function','function':{'name':n,'arguments':json.dumps(kwargs)}}]}
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name);self.root=self.base/'repo';self.root.mkdir();self.state=self.base/'state';self.ws=Workspace(self.root,self.state,True,approval=lambda _:False);self.addCleanup(self.ws.db.close)
    def test_stale_edit(self):
        p=self.root/'a.py';p.write_text('x=1\n');self.assertIn('ERROR',self.ws.call('edit_file',{'path':'a.py','old':'1','new':'2'}));self.ws.call('read_file',{'path':'a.py'});p.write_text('x=3\n');self.assertIn('ERROR',self.ws.call('edit_file',{'path':'a.py','old':'3','new':'2'}))
    def test_backup(self):
        p=self.root/'a.py';p.write_bytes(b'x=1\r\ny=2\r\n');self.ws.call('read_file',{'path':'a.py'});self.assertIn('Written',self.ws.call('edit_file',{'path':'a.py','old':'x=1\ny=2','new':'x=3\ny=4'}));self.assertEqual(p.read_bytes(),b'x=3\r\ny=4\r\n');self.assertEqual(Path(self.ws.changed['a.py']['backup']).read_bytes(),b'x=1\r\ny=2\r\n')
    def test_path(self):
        for p in ('../secret','.env','foo/.git/x','id_ed25519','foo:stream','abc.','/tmp/x'):
            with self.assertRaises(ValueError):self.ws.path(p)
    def test_link(self):
        p=self.base/'outside';p.write_text('x')
        link=self.root/'link'
        try:
            link.symlink_to(p)
        except OSError as exc:
            if os.name != 'nt' or getattr(exc,'winerror',None)!=1314: raise
            self.skipTest('Windows denies symlink creation (1314); see junction/reparse tests')
        with self.assertRaises(ValueError):self.ws.path('link')
    def test_internal_link(self):
        p=self.root/'target';p.write_text('x');link=self.root/'internal-link'
        try:
            link.symlink_to(p)
        except OSError as exc:
            if os.name != 'nt' or getattr(exc,'winerror',None)!=1314: raise
            self.skipTest('Windows denies symlink creation (1314); see junction/reparse tests')
        with self.assertRaises(ValueError):self.ws.path('internal-link')
    @unittest.skipUnless(os.name=='nt','Windows directory junction test')
    def test_windows_junction(self):
        for target in (self.root/'internal-target',self.base/'external-target'):
            target.mkdir();(target/'sentinel.txt').write_text('untouched');link=self.root/('junction-'+target.name)
            result=subprocess.run(['cmd.exe','/d','/c','mklink','/J',str(link),str(target)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            try:
                with self.assertRaises(ValueError):self.ws.path(link.name)
                with self.assertRaises(ValueError):self.ws.path(link.name+'/sentinel.txt')
            finally:
                os.rmdir(link)  # Remove only the junction, not its target.
            self.assertEqual((target/'sentinel.txt').read_text(),'untouched')
    def test_reparse_guard(self):
        p=self.root/'reparse';p.write_text('x')
        original=Path.lstat
        from types import SimpleNamespace
        def fake_lstat(path,*args,**kwargs):
            if path==p: return SimpleNamespace(st_file_attributes=0x400,st_mode=0o100644)
            return original(path,*args,**kwargs)
        with patch.object(Path,'lstat',fake_lstat):
            with self.assertRaisesRegex(ValueError,'Links/reparse points'):self.ws.path('reparse')
    def test_readonly(self):
        self.ws.allow_write=False;self.assertIn('ERROR',self.ws.call('write_file',{'path':'a','content':'x'}));self.assertFalse((self.root/'a').exists())
    def test_no_overwrite(self):
        p=self.root/'a';p.write_text('x');self.assertIn('ERROR',self.ws.call('write_file',{'path':'a','content':'y'}));self.assertEqual(p.read_text(),'x')
    def test_calculate(self):
        self.assertEqual(calculate('17*23+41'),'432');self.assertEqual(calculate('1/3+1/6'),'1/2')
        for expr in ('__import__("os")','2**9999999','[1,2]'):
            with self.assertRaises(ValueError):calculate(expr)
    def test_verify_repair(self):
        self.ws.verify_argv=[sys.executable,'-c','from pathlib import Path; assert Path("answer").read_text()=="42"']
        api=Fake([call('write_file',path='answer',content='41'),{'content':'done'},call('read_file',path='answer'),call('edit_file',path='answer',old='41',new='42'),{'content':'fixed'}]);ag=Agent(api,self.ws,'fix',self.state/'run.json');r=ag.run();self.assertEqual(r['status'],'verified');self.assertEqual((self.root/'answer').read_text(),'42');self.assertEqual(r['verification']['exit'],0)
    def test_interrupted_batch(self):
        a=Agent(Fake([]),self.ws,'test',self.state/'run.json');a.pending={'tool':'write_file'};a.save();b=Agent(Fake([]),self.ws,'test',self.state/'run.json')
        with self.assertRaises(RuntimeError):b.restore()
    def test_unverified(self):
        r=Agent(Fake([{'content':'done'}]),self.ws,'test',self.state/'run.json').run();self.assertEqual(r['status'],'completed_unverified')
    def test_search(self):
        (self.root/'a').write_text('needle\n');(self.root/'.env').write_text('needle secret');self.assertEqual(self.ws.call('search',{'query':'needle'}),'a:1: needle')
    def test_read_page(self):
        p=self.root/'big.py';p.write_text('\n'.join(f'line_{i:03d}_'+('x'*75) for i in range(80)))
        out=self.ws.call('read_file',{'path':'big.py'})
        import re
        self.assertLessEqual(len(out),2800);self.assertNotIn('[truncated',out)
        next_line=int(re.search(r'start=(\d+)',out).group(1))
        self.assertIn(f'{next_line-1}: line_{next_line-2:03d}_',out)
        self.assertIn(f'{next_line}: line_{next_line-1:03d}_',self.ws.call('read_file',{'path':'big.py','start':next_line}))
    def test_preview(self):
        self.assertIn('console preview only',preview('a'*300));self.assertEqual(preview('ok'),'ok')
    def test_readonly_schema(self):
        self.ws.allow_write=False
        ag=Agent(Fake([]),self.ws,'inspect',self.state/'run.json')
        self.assertNotIn('edit_file',[t['function']['name'] for t in ag.tools]);self.assertNotIn('write_file',[t['function']['name'] for t in ag.tools])
    def test_profiles(self):
        self.assertEqual(profiles()[0],('baseline',2,{}));self.assertEqual(len({n for n,d,c in profiles(True)}),len(profiles(True)))
    def test_fixtures(self):
        for _,_,_,test in CASES+EXTENDED_CASES:compile(test,'fixture','exec')
    def test_engine_command(self):
        for name in (EXE,MODEL):p=self.base/name;p.parent.mkdir(parents=True,exist_ok=True);p.touch()
        with patch('engine.u.device_for',return_value='CUDA0'):
            c=command(self.base,8081,' '.join(BASE)+' --spec-type draft-mtp --spec-draft-n-max')
        self.assertEqual(c[c.index('--gpu-layers')+1],'99');self.assertEqual(c[c.index('--spec-draft-n-max')+1],'2')
if __name__=='__main__':unittest.main(verbosity=2)
