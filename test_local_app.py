import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from local_app import Console, make_server, save_json
from project_runner import Project


class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.work=self.root/'work';self.work.mkdir();(self.work/'core.py').write_text('def f(): return 42\n')
        self.verifier=self.root/'check.py';self.verifier.write_text('from pathlib import Path\nassert "42" in Path("core.py").read_text()\n')
        self.manifest=self.root/'project.json';self.manifest.write_text(json.dumps({'tasks':[{'id':'core','objective':'Implement f <script>literal</script>','depends':[],'verify_python':'check.py'}]}))
        self.c=Console(self.root);self.key=self.c.register(str(self.work),str(self.manifest));self.addCleanup(self.c.wait)
    def payload(self,**kw):return {'project':self.key,'action':'run','authorized':True,'accept':True,'reuse':True,'regression':True,**kw}
    def test_registry_and_pinning(self):
        other=Console(self.root);self.assertEqual(other.project(self.key).workspace,self.work)
        self.verifier.write_text('pass')
        with self.assertRaisesRegex(ValueError,'contract changed'):other.project(self.key)
        with self.assertRaises(ValueError):other.register(str(self.work),str(self.manifest))
    def test_explicit_authorization_and_options(self):
        for update in ({'authorized':False},{'action':'shell'},{'max_tasks':True},{'budget':0},{'accept':False},{'retry':'core','action':'retry'}):
            with self.assertRaises(ValueError):self.c.start(self.payload(**update))
        self.assertFalse(self.c.job_file.exists())
    def test_real_adoption_and_log(self):
        self.c.start(self.payload());self.c.wait();s=self.c.snapshot(self.key)
        self.assertEqual(s['job']['exit'],0);self.assertEqual(s['selected']['tasks'][0]['status'],'verified');self.assertTrue(s['selected']['tasks'][0]['adopted'])
        self.assertEqual(s['selected']['tasks'][0]['model_calls'],0);self.assertIn('Existing-code verification',s['log'])
        self.assertEqual(s['selected']['audit']['status'],'passed');self.assertEqual(Console(self.root).snapshot(self.key)['job']['exit'],0)
    def test_unresolved_job_and_workspace_lock(self):
        p=self.c.project(self.key);lock=p.lock_state/'runner.lock';lock.write_text('123')
        with self.assertRaisesRegex(ValueError,'locked'):self.c.start(self.payload())
        lock.unlink();save_json(self.c.job_file,{'status':'running'});other=Console(self.root)
        with self.assertRaisesRegex(ValueError,'unresolved'):other.start(self.payload())
    def test_http_auth_origin_and_data(self):
        server,token=make_server(self.c,0,'test-secret');thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def request(method,path,headers=None,body=None):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                conn.request(method,path,body,headers or {});r=conn.getresponse();return r.status,r.read().decode(),r.getheaders()
            finally:conn.close()
        self.assertEqual(request('GET','/api/state')[0],403)
        auth={'X-LocalAI-Token':token};self.assertEqual(request('GET','/api/state',{'Host':'evil.invalid',**auth})[0],403)
        status,body,_=request('GET','/api/state?project='+self.key,auth);self.assertEqual(status,200);self.assertEqual(json.loads(body)['selected']['tasks'][0]['objective'],'Implement f <script>literal</script>')
        status,body,headers=request('GET','/');self.assertEqual(status,200);self.assertNotIn(token,body);self.assertIn('textContent',body);self.assertIn('frame-ancestors',dict(headers)['Content-Security-Policy'])
        h={**auth,'Content-Type':'application/json','Origin':'http://evil.invalid'}
        self.assertEqual(request('POST','/api/start',h,json.dumps(self.payload()))[0],403)
        h['Origin']='http://127.0.0.1:'+str(server.server_port)
        self.assertEqual(request('POST','/api/start',h,json.dumps(self.payload(authorized=False)))[0],400)
        self.assertEqual(request('POST','/api/register',h,json.dumps({'workspace':str(self.work),'manifest':str(self.manifest)}))[0],200)
        self.assertFalse(self.c.job_file.exists())

if __name__=='__main__':unittest.main()
