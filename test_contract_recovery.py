import copy
import json
import tempfile
import unittest
from pathlib import Path
from project_contract import normalize_draft, propose, validate, review_contract


class API:
    def __init__(self, responses): self.responses=list(responses); self.requests=[]
    def request(self,path,data,timeout):
        self.requests.append(copy.deepcopy(data))
        msg=self.responses.pop(0)
        return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(msg)}}]}


class Tests(unittest.TestCase):
    def setUp(self):
        self.plan={'tasks':[{'id':'core-clamp','objective':'Clamp numbers','depends':[], 'module':'core','function':'clamp','cases':[
            {'args_json':'[-1,0,10]','expect_json':'0','raises':''}, {'args_json':'[5,0,10]','expect_json':'5','raises':''}]}]}

    def test_notation_normalization(self):
        p=copy.deepcopy(self.plan);p['tasks'][0].update(module='core.py',function='core.clamp')
        self.assertEqual(normalize_draft(p),self.plan);self.assertEqual(p['tasks'][0]['module'],'core.py')
        self.assertEqual(propose(API([p]),'Clamp',''),self.plan)

    def test_repair_invalid_identifier(self):
        p=copy.deepcopy(self.plan);p['tasks'][0]['function']='clamp(value, low, high)'
        api=API([p,self.plan]);self.assertEqual(propose(api,'Clamp',''),self.plan)
        self.assertEqual(len(api.requests),2);self.assertIn('Invalid function',api.requests[1]['messages'][-1]['content'])
        self.assertEqual(api.requests[1]['seed'],43)
        schema=api.requests[0]['response_format']['schema'];self.assertIn('pattern',schema['properties']['tasks']['items']['properties']['module'])

    def test_no_arbitrary_rewrite_or_unbounded_retry(self):
        p=copy.deepcopy(self.plan);p['tasks'][0]['module']='../core.py'
        api=API([p,p]);self.assertEqual(normalize_draft(p),p)
        with self.assertRaisesRegex(ValueError,'after two attempts'):propose(api,'Clamp','')
        self.assertEqual(len(api.requests),2)

    def test_independent_read_only_review(self):
        with tempfile.TemporaryDirectory() as t:
            workspace=Path(t);d={'workspace':str(workspace),'objective':'Clamp','plan':self.plan};before=copy.deepcopy(d)
            api=API([{'verdict':'revise','finding':'Add an upper-bound example.'}]);result=review_contract(api,d,workspace)
            self.assertEqual(result['verdict'],'revise');self.assertEqual(d,before);self.assertNotIn('tools',api.requests[0]);self.assertEqual(api.requests[0]['max_tokens'],256)
            with self.assertRaises(ValueError):review_contract(API([{'verdict':'approved','finding':'ok'}]),d,workspace)

    def test_reviewer_validates_before_model(self):
        with tempfile.TemporaryDirectory() as t:
            workspace=Path(t);api=API([])
            with self.assertRaises(ValueError):review_contract(api,{'workspace':'elsewhere','objective':'Clamp','plan':self.plan},workspace)
            self.assertFalse(api.requests)

if __name__=='__main__':unittest.main()
