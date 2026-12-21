import json
import tempfile
import unittest
from pathlib import Path

from jarvis_json_records import answer
from jarvis_tuning_lab import STRUCTURED


class JsonRecordTests(unittest.TestCase):
    def test_both_instruction_forms(self):
        for prompt, expected in STRUCTURED:
            with self.subTest(prompt=prompt):
                result=answer(prompt)
                self.assertEqual(result['status'],'verified')
                self.assertEqual(json.loads(result['answer']),expected)

    def test_other_fields_order_and_exact_decimals(self):
        task=('Filter active records and sort by cost ascending, then name descending for ties. '
              'Return only a JSON array of objects containing name and cost. Records '
              '[{"active":true,"name":"a","cost":0.100000000000000001},'
              '{"active":true,"name":"z","cost":0.100000000000000001},'
              '{"active":false,"name":"ignored","cost":0}]')
        from decimal import Decimal
        result=json.loads(answer(task)['answer'],parse_float=Decimal)
        self.assertEqual([v['name'] for v in result],['z','a'])
        self.assertEqual(result[0]['cost'],Decimal('0.100000000000000001'))

    def test_ambiguous_or_untrusted_shapes_fall_back(self):
        prompt=STRUCTURED[0][0]
        for task in (prompt+' Also reverse it.',prompt.replace('"active":true','"active":1'),
                     prompt.replace('"score":8','"score":null'),
                     prompt.replace('Records [','Records [{"active":true,"active":false},')):
            self.assertIsNone(answer(task))

    def test_real_route_needs_no_model(self):
        from jarvis import execute_task
        class NoModel:
            def request(self,*args,**kwargs):raise AssertionError('Unexpected model request')
        prompt,expected=STRUCTURED[0]
        with tempfile.TemporaryDirectory() as folder:
            result=execute_task(NoModel(),Path(folder),Path(folder)/'state',prompt,[],commands=False,
                web=False,servers={},read_only=True,verify=None,budget=10,steps=2,rounds=1)
        self.assertEqual(json.loads(result['answer']),expected)

    def test_saved_task_cannot_be_bypassed(self):
        from jarvis import execute_task
        from jarvis_persistence import write_active
        class NoModel:
            def request(self,*args,**kwargs):raise AssertionError('Unexpected model request')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);state=root/'state';state.mkdir()
            write_active(state,'An earlier task',state/'tasks'/'saved.json','permissions')
            with self.assertRaisesRegex(ValueError,'saved task'):
                execute_task(NoModel(),root,state,STRUCTURED[0][0],[],commands=False,
                    web=False,servers={},read_only=True,verify=None,budget=10,steps=2,rounds=1)


if __name__=='__main__':unittest.main()
