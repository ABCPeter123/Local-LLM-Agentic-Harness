import tempfile
import unittest
from pathlib import Path

from jarvis import JarvisAgent, TOOL_GROUPS
from jarvis_tool_routing import select_tools, suggested_groups
from jarvis_tools import JarvisWorkspace


class RoutingTests(unittest.TestCase):
    def test_groups_follow_request(self):
        self.assertEqual(suggested_groups('How is your day?'), [])
        self.assertIn('web', suggested_groups('Find the latest AI news'))
        self.assertNotIn('web', suggested_groups('Search the project files'))
        self.assertIn('accounts', suggested_groups('Send an email with Gmail'))
        self.assertIn('system', suggested_groups('How much GPU memory is installed?'))
        self.assertIn('workspace', suggested_groups('Fix the Python module'))
        self.assertIn('utility', suggested_groups('go to google map and direct to work from my current location'))
        self.assertNotIn('utility', suggested_groups('work on the Python module'))

    def test_selection_preserves_schema_order(self):
        tools = [{'function': {'name': n}} for n in
                 ('web_fetch', 'list_capabilities', 'web_search', 'send_email')]
        selected = select_tools(tools, ['web'], TOOL_GROUPS)
        self.assertEqual([t['function']['name'] for t in selected],
                         ['web_fetch', 'list_capabilities', 'web_search'])

    def test_agent_keeps_on_demand_access(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'project'
            root.mkdir()
            ws = JarvisWorkspace(root, Path(temp) / 'state', True, web=True)
            try:
                agent = JarvisAgent(None, ws, 'Find the latest AI news',
                                    Path(temp) / 'checkpoint.json', 8)
                names = {t['function']['name'] for t in agent.tools}
                self.assertIn('web_search', names)
                self.assertNotIn('read_file', names)
                agent.enable_tool_group('source')
                self.assertIn('read_file', {t['function']['name'] for t in agent.tools})
                agent.enable_tool_group('workspace')
                self.assertIn('write_files', {t['function']['name'] for t in agent.tools})
            finally:
                ws.db.close()


if __name__ == '__main__':
    unittest.main()
