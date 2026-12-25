import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jarvis_browser_workspace import (check_page, interactive_task, page_bundle, pages_for_changes,
                                     repair_page_request, requested_page, safe_file)


class BrowserWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.state_tmp.cleanup)
        self.state=Path(self.state_tmp.name)
        self.root=Path(self.tmp.name)
        self.folder=self.root/'app';self.folder.mkdir()
        self.page=self.folder/'index.html'
        self.page.write_text('<html><script type="module" src="main.js"></script><link rel="stylesheet" href="style.css"></html>',
                             encoding='utf8')
        (self.folder/'main.js').write_text("import './part.js';",encoding='utf8')
        (self.folder/'part.js').write_text('const x=1;',encoding='utf8')
        (self.folder/'style.css').write_text('body { color: red }',encoding='utf8')

    def test_bundle_scopes_assets_and_discovers_changed_dependencies(self):
        html,url,assets,files=page_bundle(self.root,self.page)
        self.assertEqual(url,'/app/index.html')
        self.assertEqual(set(assets),{'/app/main.js','/app/part.js','/app/style.css'})
        self.assertIn((self.folder/'part.js').resolve(),files)
        import time
        self.assertEqual(pages_for_changes(self.root,['app/part.js'],time.monotonic()+5),[self.page.resolve()])
        with self.assertRaises(ValueError):safe_file(self.root,self.root/'..'/'outside.js')

    def test_bundle_encodes_asset_urls(self):
        self.page.write_text('<script src="my script.js"></script>',encoding='utf8')
        (self.folder/'my script.js').write_text('window.ready=true;',encoding='utf8')
        _,_,assets,_=page_bundle(self.root,self.page)
        self.assertIn('/app/my%20script.js',assets)

    @unittest.skipUnless(os.name=='nt','Windows path aliases are Windows-only')
    def test_safe_file_accepts_short_and_long_workspace_paths(self):
        import ctypes
        get_short=ctypes.windll.kernel32.GetShortPathNameW
        get_short.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint]
        get_short.restype=ctypes.c_uint
        buffer=ctypes.create_unicode_buffer(32768)
        size=get_short(str(self.page),buffer,len(buffer))
        if not size or size>=len(buffer):self.skipTest('Windows short path unavailable')
        short_page=Path(buffer.value)
        if short_page==self.page.resolve():self.skipTest('No short path alias for this temp folder')
        self.assertEqual(safe_file(self.root.resolve(),short_page),self.page.resolve())

    def test_manifest_is_required_for_behavioral_evidence(self):
        with patch('jarvis_browser_workspace.run_checks',return_value={'cases':[{'passed':True}]}):
            report,behavioral,_=check_page(self.root,self.page)
            self.assertFalse(behavioral)
            self.assertTrue(report['cases'][0]['passed'])
            self.page.with_suffix('.browser.json').write_text(json.dumps([
                ['Click', [['click','#go'],['text','#result','ready']]]]),encoding='utf8')
            _,behavioral,files=check_page(self.root,self.page)
            self.assertTrue(behavioral)
            self.assertIn(self.page.with_suffix('.browser.json').resolve(),files)

    def test_references_and_followup_are_unambiguous(self):
        history=[{'answer':'Open app/index.html in your browser.'},{'answer':'Done.'}]
        self.assertIsNone(requested_page('yes run it',history))
        self.assertEqual(requested_page('yes run it',history[:1]),'app/index.html')
        self.assertEqual(requested_page('open app/index.html',[]),'app/index.html')
        self.assertEqual(repair_page_request("doesnt work, no cells are loaded",history),'app/index.html')
        self.assertIsNone(repair_page_request('not working',[{'answer':'a.html and b.html'}]))
        self.assertTrue(interactive_task('make a minesweeper game with ui'))
        self.assertFalse(interactive_task('build a tkinter game with ui'))

    def test_new_games_use_browser_checks_unless_a_platform_is_specified(self):
        from jarvis_intent import app_preview_request
        from jarvis_site import eligible
        request='make a minesweeper game with ui'
        self.assertTrue(app_preview_request(request))
        self.assertTrue(eligible(request,self.root,False,None))
        for request in ('make a tkinter game with ui','build a game with UI using pygame',
                        'modify the existing game with UI','make a game with UI in app.py'):
            self.assertFalse(eligible(request,self.root,False,None),request)

    def test_standard_minesweeper_plan_needs_no_model_call(self):
        from jarvis_app_check import minesweeper_checks, plan_app
        class NoModel:
            def request(self,*a,**kw):raise AssertionError('Unexpected model call')
        events=[]
        plan=plan_app(NoModel(),'make a minesweeper game with ui',lambda k,d:events.append((k,d)))
        self.assertEqual(plan,minesweeper_checks('make minesweeper'))
        self.assertEqual(len(plan),2)
        self.assertIsNone(minesweeper_checks('make minesweeper with a 12x12 board'))

    def test_reference_only_matches_standard_request(self):
        from jarvis_reference_apps import reference_page
        html=reference_page('make a minesweeper game with ui')
        self.assertIsNotNone(html)
        self.assertIn('<style>',html)
        self.assertIn('class Minefield',html)
        self.assertIsNone(reference_page('make a minesweeper game with a neon UI'))
        self.assertIsNone(reference_page('make a minesweeper game with ui and custom rules'))

    def test_open_existing_page_does_not_call_model(self):
        from jarvis import execute_task
        class NoModel:
            def request(self,*a,**kw):raise AssertionError('Unexpected model call')
        events=[]
        with patch('jarvis_browser_workspace.check_page',return_value=(
                {'cases':[{'passed':True}]},True,{self.page})):
            result=execute_task(NoModel(),self.root,self.state,'yes run it',
                [{'answer':'Open app/index.html'}],commands=False,web=False,servers={},read_only=True,
                verify=None,budget=20,steps=2,rounds=1,on_event=lambda k,d:events.append((k,d)))
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['preview_path'],'app/index.html')
        self.assertEqual(sum(k=='visual' for k,d in events),1)

    def test_verification_failure_never_opens_page(self):
        from jarvis import execute_task
        events=[]
        with patch('jarvis_browser_workspace.check_page',return_value=(
                {'cases':[{'passed':False,'error':'config is not defined'}]},True,{self.page})):
            result=execute_task(object(),self.root,self.state,'open app/index.html',[],
                commands=False,web=False,servers={},read_only=True,verify=None,budget=20,steps=2,rounds=1,
                on_event=lambda k,d:events.append((k,d)))
        self.assertEqual(result['status'],'incomplete')
        self.assertFalse(any(k=='visual' for k,d in events))

    def test_missing_behavioral_checks_prevent_completion(self):
        from jarvis import JarvisAgent
        agent=JarvisAgent.__new__(JarvisAgent)
        agent.ws=SimpleNamespace(changed={'app/index.html':True})
        agent.task='Build a game with UI';agent.repair_page=None
        agent.browser_evidence_nudges=0;agent.groups=[];agent.answer='Done'
        result={'output':'Behavioral checks unavailable for app/index.html'}
        self.assertEqual(agent.missing_evidence(result),'retry')
        self.assertEqual(agent.missing_evidence(result),'retry')
        self.assertEqual(agent.missing_evidence(result),'stop')
        self.assertEqual(agent.status,'incomplete')


@unittest.skipUnless(os.environ.get('JARVIS_BROWSER_TESTS')=='1','Set JARVIS_BROWSER_TESTS=1')
class BrowserWorkspaceIntegrationTests(unittest.TestCase):
    setUp=BrowserWorkspaceTests.setUp

    def test_real_browser_detects_startup_error(self):
        self.page.write_text('<html><script src="broken.js"></script></html>',encoding='utf8')
        (self.folder/'broken.js').write_text('config.mines;',encoding='utf8')
        report,_,_=check_page(self.root,self.page)
        self.assertIn('config is not defined',report['cases'][0]['error'])

    def test_real_browser_loads_external_assets(self):
        report,behavioral,_=check_page(self.root,self.page)
        self.assertFalse(behavioral)
        self.assertTrue(report['cases'][0]['passed'],report)

    def test_real_preview_server_runs_local_script(self):
        from jarvis_ui import Hub, LocalServer, handler_for
        self.page.write_text('<html><button id="go">Go</button><script type="module" src="main.mjs"></script></html>',encoding='utf8')
        (self.folder/'main.mjs').write_text("import {ready} from './part.mjs'; document.querySelector('#go').onclick=()=>document.querySelector('#go').textContent=ready;",encoding='utf8')
        (self.folder/'part.mjs').write_text("export const ready='Ready';",encoding='utf8')
        hub=Hub();hub.workspace=self.root
        server=LocalServer(('127.0.0.1',0),handler_for(hub,None))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            url=f'http://127.0.0.1:{server.server_port}/preview/{hub.preview_token}/app/index.html'
            script=r'''const {chromium}=require('playwright-core'),fs=require('fs'),path=require('path');
            (async()=>{let options={headless:true,chromiumSandbox:true};
            if(process.env.JARVIS_BROWSER_EXECUTABLE) options.executablePath=process.env.JARVIS_BROWSER_EXECUTABLE;
            else for(const root of [process.env.ProgramFiles,process.env['ProgramFiles(x86)'],process.env.LOCALAPPDATA].filter(Boolean))
              for(const exe of ['Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe'])
                if(fs.existsSync(path.join(root,exe))) options.executablePath=path.join(root,exe);
            const browser=await chromium.launch(options);try {const page=await browser.newPage(),errors=[];
            page.on('pageerror',e=>errors.push(e.message));await page.goto(process.env.TEST_PREVIEW_URL);
            await page.locator('#go').click();if(await page.locator('#go').innerText()!=='Ready'||errors.length)
              throw Error('Preview failed '+errors.join(', '));}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});'''
            result=subprocess.run(['node','-e',script],cwd=Path(__file__).with_name('jarvis-web'),
                env={**os.environ,'TEST_PREVIEW_URL':url},capture_output=True,text=True,timeout=25)
            self.assertEqual(result.returncode,0,result.stderr)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)

    def test_standard_minesweeper_end_to_end(self):
        from jarvis import execute_task, detect_verifier
        class NoModel:
            def request(self,*a,**kw):raise AssertionError('Unexpected model call')
        events=[]
        result=execute_task(NoModel(),self.root,self.state,'make a minesweeper game with ui',[],
            commands=True,web=False,servers={},read_only=False,verify=detect_verifier(self.root),
            budget=60,steps=20,rounds=3,on_event=lambda k,d:events.append((k,d)))
        self.assertEqual(result['status'],'verified',result)
        self.assertEqual(result['browser_checks']['passed'],2)
        page=self.root/result['preview_path']
        self.assertTrue(page.is_file())
        self.assertTrue(page.with_suffix('.browser.json').is_file())
        self.assertTrue(any(k=='visual' for k,d in events))
        again=execute_task(NoModel(),self.root,self.state,
            'test and open existing browser app '+result['preview_path'],[],commands=True,web=False,
            servers={},read_only=False,verify=detect_verifier(self.root),budget=60,steps=20,rounds=3,
            on_event=lambda k,d:events.append((k,d)))
        self.assertEqual(again['status'],'verified',again)
        self.assertEqual(again['preview_path'],result['preview_path'])


if __name__=='__main__':unittest.main()
