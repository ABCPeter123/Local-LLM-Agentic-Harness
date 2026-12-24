import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from jarvis_intent import requests_changes
from jarvis_mobile_transcribe import checked_audio
from jarvis_mobile_audio import MobileTranscriber
from jarvis_tools import JarvisWorkspace, tools_for


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        base=Path(self.temp.name)
        self.root=base/'workspace';self.root.mkdir()
        self.ws=JarvisWorkspace(self.root,base/'state',True,commands=True)
        self.events=[]
        self.ws.visual_event=lambda kind,item:self.events.append((kind,item))

    def tearDown(self):
        self.ws.db.close();self.temp.cleanup()

    def test_run_project_opens_generated_dashboard(self):
        (self.root/'dashboard.py').write_text(
            "from pathlib import Path\nPath('report.html').write_text('<h1>Ready</h1>')\n",encoding='utf8')
        result=self.ws.call('run_project',{'path':'dashboard.py'})
        self.assertTrue(result.startswith('exit=0'),result)
        self.assertEqual(self.events[0][0],'visual')
        self.assertEqual(self.events[0][1]['path'],'report.html')

    def test_failed_script_does_not_open_document(self):
        (self.root/'fail.py').write_text("raise RuntimeError('failed')\n",encoding='utf8')
        (self.root/'old.html').write_text('old',encoding='utf8')
        result=self.ws.call('run_project',{'path':'fail.py','display_path':'old.html'})
        self.assertTrue(result.startswith('exit=1'),result)
        self.assertEqual(self.events,[])

    def test_static_preview_when_browser_cannot_start(self):
        (self.root/'report.html').write_text('<h1>Report</h1>',encoding='utf8')
        unavailable=({'error':'Browser checks could not start. Check Chrome.'},False,set())
        with patch('jarvis_browser_workspace.check_page',return_value=unavailable):
            result=self.ws.call('show_visual',{'kind':'document','title':'Report','path':'report.html'})
            self.assertIn('preview only',result)
            self.assertEqual(self.events[0][0],'visual')
            self.assertFalse(self.ws.opened_page['behavioral'])
            self.ws.task='Build an interactive browser app'
            self.assertIn('Browser check failed',self.ws.call('show_visual',
                {'kind':'document','title':'Report','path':'report.html'}))
        failed=({'cases':[{'passed':False,'error':'Broken page'}]},False,set())
        with patch('jarvis_browser_workspace.check_page',return_value=failed):
            self.assertIn('Broken page',self.ws.call('show_visual',
                {'kind':'document','title':'Report','path':'report.html'}))

    def test_execution_requires_permission_and_workspace_path(self):
        self.ws.commands=False
        self.assertIn('disabled',self.ws.call('run_project',{'path':'a.py'}))
        self.ws.commands=True
        self.assertTrue(self.ws.call('run_project',{'path':'../outside.py'}).startswith('ERROR'))
        self.assertNotIn('run_project',{t['function']['name'] for t in tools_for(False)})
        self.assertIn('run_project',{t['function']['name'] for t in tools_for(True)})

    def test_dashboard_creation_is_routed_to_workspace(self):
        self.assertTrue(requests_changes('just want some dashboard that displays stock prices'))

    def test_dashboard_renders_workspace_json_without_running_code(self):
        self.ws.commands=False
        chart={'title':'</script><script>alert(1)</script>','labels':['Mon','Tue'],'values':[3,5]}
        (self.root/'metrics.json').write_text(json.dumps({'charts':[chart]}),encoding='utf8')
        result=self.ws.call('show_visual',{'kind':'dashboard','title':'Metrics','path':'metrics.json'})
        self.assertTrue(result.startswith('Opened floating display'),result)
        item=self.events[0][1]
        html=(self.root/item['path']).read_text(encoding='utf8')
        self.assertNotIn(chart['title'],html)
        self.assertIn('dashboard-data',html)
        self.assertEqual(item['extension'],'.html')
        error=self.ws.call('show_visual',{'kind':'dashboard','title':'Metrics','data_json':'{"charts":[]}'})
        self.assertIn('one to six charts',error)
        self.assertEqual(len(list((self.root/'jarvis-dashboards').iterdir())),1)

    def test_rerenders_a_custom_dashboard_template_with_new_data(self):
        from jarvis import execute_task
        layout=('<h1>Custom layout</h1><button>Filter</button>'
                '<script type="application/json" id="dashboard-data">__JARVIS_DASHBOARD_DATA__</script>')
        template=self.root/'custom.html'
        template.write_text(layout,encoding='utf8')
        values=self.root/'data.json'
        values.write_text(json.dumps({'custom':['First']}),encoding='utf8')
        first=self.ws.call('show_visual',{'kind':'dashboard','title':'Custom','path':'data.json','template':'custom.html'})
        self.assertTrue(first.startswith('Opened floating display'),first)
        first_file=self.root/self.events[0][1]['path']
        values.write_text(json.dumps({'custom':['Second </script>']}),encoding='utf8')
        result=execute_task(object(),self.root,self.ws.state,'Build a dashboard from data.json using custom.html',[],
            commands=False,web=False,servers={},read_only=False,verify=None,budget=5,steps=1,rounds=1)
        self.assertEqual(result['status'],'completed_unverified',result)
        updated=(self.root/result['dashboard_path']).read_text(encoding='utf8')
        self.assertIn('<button>Filter</button>',updated)
        self.assertIn(r'Second \u003c/script\u003e',updated)
        self.assertIn('First',first_file.read_text(encoding='utf8'))
        self.assertEqual(template.read_text(encoding='utf8'),layout)


class PhoneAudioTests(unittest.TestCase):
    def test_warmup_is_reused(self):
        with patch('jarvis_mobile_audio.installed',return_value=True),patch('jarvis_mobile_audio.WindowsVoice') as voice:
            worker=voice.return_value;worker._event.return_value={'event':'warmed'}
            mic=MobileTranscriber('.')
            mic.warm();mic.warm()
            worker._launch.assert_called_once()
            worker._send.assert_called_once_with('warm')
            mic.close()
            self.assertFalse(mic.warmed)

    def test_validates_phone_wav(self):
        output=io.BytesIO()
        with wave.open(output,'wb') as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000)
            audio.writeframes(b'\0\0'*1600)
        raw=output.getvalue()
        encode=lambda data:base64.b64encode(data).decode('ascii')
        self.assertEqual(checked_audio(encode(raw)).read(),raw)
        with self.assertRaises(ValueError):checked_audio(encode(raw[:-20]))
        with self.assertRaises(ValueError):checked_audio(encode(b'not a wav'))

    def test_malformed_wav_does_not_stop_the_worker(self):
        bad=bytes.fromhex('52494646a423000057415645666d7420100000004b01000100803e00007d0000022e100064617461800c0000')+bytes(2240)
        with patch('jarvis_mobile_audio.installed',return_value=True),patch('jarvis_mobile_audio.WindowsVoice') as voice:
            mic=MobileTranscriber('.')
            with self.assertRaises(ValueError):mic.transcribe(base64.b64encode(bad).decode('ascii'))
            voice.assert_not_called()


if __name__=='__main__':unittest.main()
