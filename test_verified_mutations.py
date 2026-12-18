import json
import tempfile
import time
import unittest
from pathlib import Path

from agent import digest
from coding_assessment import suite_id
from repair_search import find_verified, search
from verified_mutations import candidates


class Tests(unittest.TestCase):
    def test_scaled_integers_include_sign_and_large_values(self):
        source='def render(n):\n    return "-" + str(abs(n)/100) if n < 0 else str(n/100)\n'
        checks='assert render(-1)=="-0.01"\nassert render(100)=="1.00"\nassert render(10**40+1)=="100000000000000000000000000000000000000.01"'
        info, candidate=find_verified(source,checks,limit=8)
        self.assertEqual(info['status'],'verified')
        self.assertEqual(info['mutations'],['exact-scaled-strings'])
        ns={};exec(candidate,ns)
        self.assertEqual(ns['render'](-10**40-1),'-100000000000000000000000000000000000000.01')

    def test_recursion_guard_handles_shared_nodes_and_missing_keys(self):
        source='''def traverse(graph):
    seen=set()
    out=[]
    def visit(node):
        if node in seen: return
        seen.add(node)
        for child in graph.get(node,[]): visit(child)
        out.append(node)
    for node in graph: visit(node)
    return out
'''
        checks='''assert traverse({"a":["b","c"],"b":["c"],"c":[]})==["c","b","a"]
for graph in ({"a":["a"]},{"a":["missing"]}):
    try: traverse(graph)
    except ValueError: pass
    else: raise AssertionError("expected ValueError")
'''
        info, candidate=find_verified(source,checks,limit=4)
        self.assertEqual(info['status'],'verified')
        self.assertIn('missing-key',info['mutations'][0])

    def test_column_mutation_and_limits(self):
        source='def combine(a,b):\n    return [[sum(x*y for x,y in zip(row,col)) for col in b] for row in a]\n'
        checks='assert combine([[1,2]],[[3,4,5],[6,7,8]])==[[15,18,21]]'
        info,_=find_verified(source,checks,limit=10)
        self.assertEqual(info['status'],'verified')
        self.assertEqual(find_verified(source,checks,deadline=time.monotonic()-1)[0]['status'],'budget_exhausted')
        variants=list(candidates(source,limit=3))
        self.assertLessEqual(len(variants),3)
        self.assertEqual(len({s for _,s in variants}),len(variants))

    def test_index_bounds_use_the_indexed_dimension(self):
        source='''def product(a,b):
    rows=len(a)
    cols=len(b[0])
    return [[sum(a[i][k]*b[k][j] for k in range(cols))
             for j in range(cols)] for i in range(rows)]
'''
        checks='''assert product([[1,2,3],[4,5,6]],[[1,0],[0,1],[1,1]])==[[4,5],[10,11]]
assert product([[1,2],[3,4],[5,6]],[[1,2,3],[4,5,6]])==[[9,12,15],[19,26,33],[29,40,51]]
'''
        info, fixed=find_verified(source,checks,limit=1)
        self.assertEqual(info['status'],'verified')
        self.assertEqual(info['mutations'],['index-bounds-together'])
        self.assertIn('range(len(a[i]))',fixed)
        self.assertIn('range(len(b[0]))',fixed)

    def test_index_bounds_in_for_loops(self):
        source='''def totals(rows):
    out=[]
    for i in range(len(rows[0])):
        out.append(sum(rows[i]))
    return out
'''
        checks='assert totals([[1,2,3],[4,5,6]])==[6,15]'
        info,_=find_verified(source,checks,limit=4)
        self.assertEqual(info['status'],'verified')

    def test_offline_report_requires_authorization_and_matching_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);report=root/'result.json'
            report.write_text(json.dumps({'suite_sha256':suite_id(),'rows':[
                {'id':'rounding','status':'failed','attempts':[{'attempt':1,'answer_sha256':'bad'}]}]}))
            (root/'responses').mkdir()
            (root/'responses'/'rounding-1.txt').write_text('def money(cents): return str(cents/100)')
            with self.assertRaises(ValueError):search(report)
            out,result=search(report,authorized=True,budget=5)
            self.assertEqual(result['rows'][0]['status'],'no_saved_candidate')
            self.assertTrue((out/'search.json').is_file())
            self.assertFalse((out/'rounding.py').exists())
            self.assertEqual(digest(b'x'),digest(b'x'))

    def test_offline_search_saves_only_verified_code(self):
        from filewise import source_response
        source='def money(cents):\n    return str(cents / 100)\n'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'responses').mkdir()
            (root/'responses'/'rounding-1.txt').write_text(source)
            report=root/'result.json'
            report.write_text(json.dumps({'suite_sha256':suite_id(),'rows':[
                {'id':'rounding','status':'failed','attempts':[{'attempt':1,
                 'answer_sha256':digest(source_response(source).encode())}]}]}))
            out,result=search(report,authorized=True,budget=20,limit=12)
            self.assertEqual(result['passed'],1)
            self.assertEqual(result['model_calls'],0)
            self.assertTrue((out/'rounding.py').is_file())
            self.assertEqual(json.loads(report.read_text())['rows'][0]['status'],'failed')


if __name__=='__main__':unittest.main()
