import json
import unittest

from jarvis_json_contract import answer, extract, read_json, supported, valid


SCHEMA = {'type':'object','properties':{'name':{'type':'string','minLength':1},
          'count':{'type':'integer','minimum':0}},'required':['name','count'],'additionalProperties':False}
TASK = 'Return only JSON for a box named pens with count 3. JSON Schema: '+json.dumps(SCHEMA)


class JsonContractTests(unittest.TestCase):
    def test_extract_and_validate(self):
        self.assertEqual(extract(TASK),SCHEMA)
        self.assertTrue(valid({'name':'pens','count':3},SCHEMA))
        self.assertFalse(valid({'name':'pens','count':True},SCHEMA))
        self.assertFalse(valid({'name':'pens','count':3,'extra':1},SCHEMA))
        self.assertFalse(valid({'name':'','count':3},SCHEMA))
        self.assertIsNone(extract(TASK.replace('for a box','from a file')))
        self.assertIsNone(extract(TASK.replace('"type": "object"','"$ref": "other"')))
        self.assertFalse(supported({'type':'string','pattern':'.*'}))
        exact=read_json('0.0999999999999999999',precise=True)
        self.assertFalse(valid(exact,{'type':'number','minimum':0.1}))
        self.assertIsNone(extract('Return only JSON. JSON Schema: '
            '{"type":"object","properties":{"x":{"type":"number","minimum":0.100000000000000001}}}'))
        for text in ('{"x":1,"x":2}','{"x":NaN}','{"x":1e999}'):
            with self.assertRaises(ValueError):read_json(text)

    def test_native_schema_retry_and_failure(self):
        class API:
            def __init__(self, replies):self.replies=iter(replies);self.requests=[]
            def request(self, path, payload):
                self.requests.append(payload)
                return {'choices':[{'finish_reason':'stop','message':{'content':next(self.replies)}}]}
        api=API(['{"name":"pens","count":true}','{"name":"pens","count":3}'])
        result=answer(api,TASK)
        self.assertTrue(result['schema_checked'])
        self.assertEqual(json.loads(result['answer'])['count'],3)
        self.assertEqual(len(api.requests),2)
        self.assertEqual(api.requests[0]['response_format']['json_schema']['schema'],SCHEMA)
        self.assertEqual(answer(API(['{}','{}']),TASK)['status'],'incomplete')

    def test_external_actions_use_normal_agent(self):
        class NoModel:
            def request(self,*args,**kwargs):raise AssertionError('Unexpected request')
        self.assertIsNone(answer(NoModel(),TASK.replace('for a box','after reading a file')))

    def test_exact_ledger_uses_calculator_and_respects_schema(self):
        from jarvis_tuning_lab import CONTRACT_CASES
        prompt,schema,expected=CONTRACT_CASES['contract_ledger']
        class NoModel:
            def request(self,*args,**kwargs):raise AssertionError('Unexpected model request')
        task=prompt+' JSON Schema: '+json.dumps(schema)
        result=answer(NoModel(),task)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(json.loads(result['answer']),expected)
        other=task.replace('1250','10').replace('-299, +480, -125, +50','-3, +6, -2')
        self.assertEqual(json.loads(answer(NoModel(),other)['answer']),
                         {'balances':[7,13,11],'final':11,'debits':5})
        from jarvis_json_contract import calculate_ledger
        self.assertIsNone(calculate_ledger(task.replace('in order.','in reverse order.'),schema))
        constrained={**schema,'properties':{**schema['properties'],'final':{'type':'integer','maximum':10}}}
        self.assertIsNone(calculate_ledger(task,constrained))

    def test_jarvis_uses_exact_ledger_in_real_route(self):
        import tempfile
        from pathlib import Path
        from jarvis import execute_task
        from jarvis_tuning_lab import CONTRACT_CASES
        prompt,schema,expected=CONTRACT_CASES['contract_ledger']
        class NoModel:
            def request(self,*args,**kwargs):raise AssertionError('Unexpected model request')
        with tempfile.TemporaryDirectory() as folder:
            result=execute_task(NoModel(),Path(folder),Path(folder)/'state',prompt+' JSON Schema: '+json.dumps(schema),[],
                commands=False,web=False,servers={},read_only=True,verify=None,budget=10,steps=2,rounds=1)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(json.loads(result['answer']),expected)


if __name__=='__main__':unittest.main()
