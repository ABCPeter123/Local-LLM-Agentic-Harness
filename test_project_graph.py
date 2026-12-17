import os
import tempfile
import unittest
from pathlib import Path
from agent import Workspace
from project_graph import DependencyGraph, import_refs


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name);self.root=self.base/'repo';self.root.mkdir();self.state=self.base/'state'
        self.ws=Workspace(self.root,self.state,True,approval=lambda _:False);self.addCleanup(self.ws.db.close)

    def put(self,path,content):
        p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf8');return p

    def test_import_graph(self):
        self.put('pkg/__init__.py','');self.put('pkg/api.py','from . import calc\nfrom .calc import value\n');self.put('pkg/calc.py','def value(): return 1')
        self.put('main.py','from pkg.api import value');self.put('other.py','pass')
        graph=self.ws.repo_index().graph
        self.assertIn('pkg/calc.py',graph.outgoing['pkg/api.py']);self.assertIn('main.py',graph.incoming['pkg/api.py'])
        self.assertNotIn('other.py',graph.outgoing['pkg/api.py'])

    def test_reverse_and_forward_retrieval(self):
        self.put('service.py','from helper import work\ndef settle_invoice(): return work()')
        self.put('helper.py','def work(): return 1');self.put('caller.py','from service import settle_invoice as run')
        for i in range(20):self.put(f'noise{i}.py','def unrelated(): return 2')
        idx=self.ws.repo_index();rank=idx.rank('settle invoice service.py')
        self.assertEqual(rank[0][1],'service.py');self.assertIn('helper.py',[r[1] for r in rank[:3]])
        self.assertIn('used by caller.py',idx.overview('service.py'))

    def test_cache_reuse_and_content_invalidation(self):
        p=self.put('service.py','import helper\n');self.put('helper.py','x=1');self.put('second.py','x=2')
        idx=self.ws.repo_index();self.assertEqual(idx.cache_misses,3)
        ws2=Workspace(self.root,self.state,True,approval=lambda _:False);self.addCleanup(ws2.db.close)
        idx2=ws2.repo_index();self.assertEqual(idx2.cache_hits,3)
        st=p.stat();p.write_text('import second\n');os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
        idx2.refresh();self.assertEqual(idx2.cache_hits,2);self.assertEqual(idx2.graph.outgoing['service.py'],{'second.py'})
        (self.root/'second.py').unlink();idx2.refresh();self.assertEqual(idx2.graph.outgoing['service.py'],set())
        self.assertIsNone(ws2.db.execute('select path from repo_metadata_v1 where path=?',('second.py',)).fetchone())

    def test_js_relative_and_ambiguity(self):
        refs={p:import_refs(p,t) for p,t in {'src/api.ts':"import { x } from './helper';\nexport { y } from './util';\nimport '../../outside';",'src/helper.ts':'','src/util/index.ts':'','outside.ts':''}.items()}
        g=DependencyGraph(refs);self.assertEqual(g.outgoing['src/api.ts'],{'src/helper.ts','src/util/index.ts'})
        refs['src/helper.js']=[];self.assertNotIn('src/helper.ts',DependencyGraph(refs).outgoing['src/api.ts'])

    def test_secret_not_persisted(self):
        self.put('.env','VERY_SECRET_SENTINEL');self.put('main.py','import os')
        idx=self.ws.repo_index();self.assertNotIn('.env',idx.docs)
        self.assertNotIn('very_secret_sentinel',str(self.ws.db.execute('select * from repo_metadata_v1').fetchall()).lower())

    def test_partial_scan_removes_stale_edges(self):
        self.put('a.py','import b');self.put('b.py','x=1')
        idx=self.ws.repo_index();self.assertEqual(idx.graph.edge_count,1)
        idx.limit=1;idx.refresh();self.assertTrue(idx.partial);self.assertEqual(idx.graph.edge_count,0)

if __name__=='__main__':unittest.main()
