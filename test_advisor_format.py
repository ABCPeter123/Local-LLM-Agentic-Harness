import tempfile
import unittest
from pathlib import Path
from agent import Agent,Workspace
from advisor import consult


class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);base=Path(t.name)
        root=base/'repo';root.mkdir();ws=Workspace(root,base/'state',True,approval=lambda _:False);self.addCleanup(ws.db.close)
        self.agent=Agent(None,ws,'Fix arithmetic',ws.state/'checkpoint.json',smart=True)

    def reply(self,message,finish='stop'):
        case=self
        class API:
            def request(self,path,data,timeout):
                case.assertEqual(data['max_tokens'],192)
                case.assertFalse(data['chat_template_kwargs']['enable_thinking'])
                case.assertNotIn('tools',data)
                case.assertEqual(data['response_format']['schema']['required'],['advice'])
                return {'choices':[{'message':message,'finish_reason':finish}],'usage':{'completion_tokens':8}}
        return consult(API(),self.agent)

    def test_valid(self):
        r=self.reply({'content':'{"advice":"Use integer floor division."}'})
        self.assertEqual(r['status'],'advised');self.assertEqual(r['advice'],'Use integer floor division.')

    def test_truncated(self):
        r=self.reply({'content':'{"advice":"partial','reasoning_content':'thinking'},'length')
        self.assertEqual(r['failure_kind'],'truncated');self.assertEqual(r['advice'],'');self.assertEqual(r['reasoning_chars'],8)

    def test_wrong_schema(self):
        for msg in ('{}','{"advice":2}','{"advice":"x","extra":1}','{"advice":" "}'):
            self.assertEqual(self.reply({'content':msg})['failure_kind'],'invalid_schema')

    def test_tools_and_plain_text_rejected(self):
        self.assertEqual(self.reply({'content':'plain text'})['failure_kind'],'invalid_json')
        self.assertEqual(self.reply({'content':'{"advice":"x"}','tool_calls':[{}]})['failure_kind'],'unexpected_tool_call')

if __name__=='__main__':unittest.main()
