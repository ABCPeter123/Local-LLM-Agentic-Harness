from developer_test_fixtures import maintenance_files
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from agent import Workspace
from developer_lab import CandidateWorkspace, changes, committed_files, run_trial, check, write_snapshot
from smart_context import prepare

HERE=Path(__file__).resolve().parent

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
    def test_exact_symbol_prefetch_and_stale_guard(self):
        work=self.root/'work';work.mkdir();p=work/'module.py';p.write_text('x=1\n'*80+'\ndef target(value):\n    return value+1\n')
        ws=Workspace(work,self.root/'state',True);self.addCleanup(ws.db.close)
        s,names=prepare(ws,'Fix module.target');self.assertEqual(names,['module.py']);self.assertIn('partial source; complete symbol target',s);self.assertNotIn('x=1',s)
        self.assertIn('Written',ws.call('edit_file',{'path':'module.py','old':'return value+1','new':'return value+2'}))
        p.write_text('changed');self.assertIn('ERROR',ws.call('edit_file',{'path':'module.py','old':'changed','new':'no'}))
    def test_relevant_unqualified_large_prefetch(self):
        work=self.root/'work';work.mkdir();(work/'module.py').write_text('x=1\n'*80+'\ndef target(): return 1\n')
        ws=Workspace(work,self.root/'state',True);self.addCleanup(ws.db.close)
        source,paths=prepare(ws,'Fix target');self.assertEqual(paths,['module.py'])
        self.assertIn('complete definition target',source);self.assertNotIn('x=1',source)
        self.assertIn(str(work/'module.py'),ws.read_hash)
    def test_edit_scope(self):
        work=self.root/'work';write_snapshot(work,{'a.py':b'x=1','test.py':b'pass'})
        ws=CandidateWorkspace(work,self.root/'state','a.py',None);self.addCleanup(ws.db.close)
        ws.call('read_file',{'path':'test.py'});self.assertIn('restricted',ws.call('edit_file',{'path':'test.py','old':'pass','new':'x=2'}));self.assertIn('no new',ws.call('write_file',{'path':'x.py','content':'pass'}))
        ws.call('read_file',{'path':'a.py'});self.assertIn('Written',ws.call('edit_file',{'path':'a.py','old':'x=1','new':'x=2'}));self.assertEqual(changes(work,{'a.py':b'x=1','test.py':b'pass'}),['a.py'])
    def test_committed_not_dirty(self):
        if not shutil.which('git'):self.skipTest('git unavailable')
        repo=self.root/'repo';repo.mkdir()
        def git(*a):subprocess.run(['git','-C',str(repo),*a],check=True,capture_output=True)
        git('init');git('config','user.email','lab@example.invalid');git('config','user.name','Lab test')
        names=['agent.py','memory_rank.py','project_graph.py','test_project_graph.py','test_project_upgrade.py','test_solution_memory.py','developer_checks.py']
        for name in names:(repo/name).write_text('original')
        git('add','.');git('commit','-m','initial');(repo/'agent.py').write_text('dirty');(repo/'private.txt').write_text('not committed')
        rev,files=committed_files(repo);self.assertEqual(files['agent.py'],b'original');self.assertNotIn('private.txt',files);self.assertEqual(len(rev),40)
    def test_baseline_rejects_and_independent_gate(self):
        files=maintenance_files(HERE);driver=self.root/'pinned.py';driver.write_bytes(files['developer_checks.py']);base=self.root/'baseline';write_snapshot(base,files)
        for case in ('memory-iterables','relative-imports'):self.assertEqual(check(driver,case,'acceptance',base)['exit'],1)
        self.assertEqual(check(driver,'memory-iterables','regression',base)['exit'],0)
        def runner(ws,task,cp,**kw):
            name='memory_rank.py';ws.call('read_file',{'path':name});r=ws.call('edit_file',{'path':name,'old':'    q=features(query)','new':'    documents=list(documents)\n    q=features(query)'})
            self.assertIn('Written',r);return {'status':'verified','model_calls':2,'tokens':100}
        result=run_trial(self.root,files,driver,'memory-iterables','fast',self.root,8081,10,runner=runner);self.assertEqual(result['status'],'proposal_ready',result);self.assertIn('documents=list(documents)',Path(result['patch']).read_text());self.assertEqual(changes(base,files),[])
        def false_pass(ws,task,cp,**kw):
            p=ws.root/'memory_rank.py';p.write_text(p.read_text()+'\n# nothing fixed\n');return {'status':'verified'}
        other=self.root/'other';other.mkdir();result=run_trial(other,files,driver,'memory-iterables','fast',self.root,8081,10,runner=false_pass);self.assertEqual(result['status'],'rejected');self.assertEqual(result['reason'],'Independent tests failed')

if __name__=='__main__':unittest.main()

