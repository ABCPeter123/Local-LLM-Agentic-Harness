const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const http=require('node:http');
const path=require('node:path');
const {chromium}=require('playwright-core');

function browserOptions(){
  if(process.env.JARVIS_BROWSER_EXECUTABLE)return {executablePath:process.env.JARVIS_BROWSER_EXECUTABLE};
  for(const root of [process.env.ProgramFiles,process.env['ProgramFiles(x86)'],process.env.LOCALAPPDATA].filter(Boolean))
    for(const name of ['Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe']){
      const executablePath=path.join(root,name);
      if(fs.existsSync(executablePath))return {executablePath};
    }
  return {};
}

test('normal, Freefall, disconnected and reconnected views',async()=>{
  const root=path.resolve(__dirname,'..');
  let freefall=false,autonomous=false,online=true,busy=false,stage='',metrics={},last_decode=null;
  let queued_tasks=[],background_tasks=[],task_paused=false;
  const actions=[];
  const files={'/':['jarvis_ui.html','text/html'],'/app.js':['jarvis_react.js','text/javascript'],
    '/app.css':['jarvis_react.css','text/css'],'/favicon.svg':['jarvis_favicon.svg','image/svg+xml']};
  const server=http.createServer((req,res)=>{
    const url=new URL(req.url,'http://localhost');
    if(req.method==='POST'&&url.pathname.startsWith('/api/')){
      actions.push(url.pathname);
      if(url.pathname==='/api/freefall/control-mode'){
        let body='';req.on('data',chunk=>body+=chunk);req.on('end',()=>{
          autonomous=JSON.parse(body).mode==='autonomous';
          res.writeHead(200,{'Content-Type':'application/json'});res.end('{"ok":true}');
        });return;
      }
      if(url.pathname==='/api/task'){
        let body='';req.on('data',chunk=>body+=chunk);req.on('end',()=>{
          const text=JSON.parse(body).text.toLowerCase();
          if(text==='freefall on'||text==='open freefall')freefall=true;
          if(text==='freefall off'||text==='close freefall')freefall=false;
          res.writeHead(202,{'Content-Type':'application/json'});res.end('{"ok":true}');
        });return;
      }
      req.resume();
      if(url.pathname==='/api/stop'){busy=false;task_paused=true;}
      if(url.pathname==='/api/tasks/resume'){queued_tasks=[];task_paused=false;}
      if(url.pathname==='/api/tasks/cancel'){background_tasks=[];}
      res.writeHead(200,{'Content-Type':'application/json'});res.end('{"ok":true}');return;
    }
    if(url.pathname==='/api/events'){
      res.writeHead(online?200:503,{'Content-Type':'application/json'});
      res.end(JSON.stringify(online?{engine:'ready',voice:'off',events:[],last_id:0,
        freefall,freefall_autonomous:autonomous,freefall_control_available:true,busy,stage,metrics,last_decode,
        queued_tasks,background_tasks,task_paused,mobile_access:false,workspace:'E:/unchanged'}:{error:'Disconnected'}));return;
    }
    if(url.pathname==='/api/dev/logs'){
      res.writeHead(200,{'Content-Type':'application/json'});
      res.end(JSON.stringify({items:[{id:1,kind:'tool_result',time:1798174259,
        data:{name:'desktop_control',result:'ERROR: ValueError: Control missing or ambiguous.'}}],last_id:1,settings:{}}));return;
    }
    const file=files[url.pathname];
    if(!file){res.writeHead(404);res.end();return;}
    res.writeHead(200,{'Content-Type':file[1]});
    res.end(fs.readFileSync(path.join(root,file[0]),'utf8').replace('__JARVIS_TOKEN__','test'));
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  let browser;
  try{
    browser=await chromium.launch({...browserOptions(),headless:true});
    const page=await browser.newPage({viewport:{width:1200,height:800}});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(()=>{
      window.freefallAnimations=[];
      document.addEventListener('animationstart',e=>{
        if(e.animationName==='freefall-sweep')window.freefallAnimations.push(e.pseudoElement);
      });
    });
    await page.goto('http://127.0.0.1:'+server.address().port);
    await page.waitForFunction(()=>document.documentElement.dataset.jarvisMode==='normal');
    assert.equal(await page.locator('.command-dock').count(),1);
    await page.getByRole('button',{name:'Show windows'}).click();
    await page.getByRole('button',{name:'Developer console'}).click();
    const dev=page.locator('.orbit-window[aria-label="Developer console"]');
    await dev.locator('.dev-log-card .dev-log-message').getByText('Error: Control missing or ambiguous.',{exact:true}).waitFor({timeout:10000});
    assert.equal(await dev.locator('.dev-log-card.failed').count(),1);
    assert.equal(await dev.locator('.dev-raw[open]').count(),0);
    await dev.getByRole('button',{name:'Close Developer console'}).click();
    await page.getByRole('button',{name:'Toggle current chat'}).click();
    const chat=page.locator('.orbit-window[aria-label="Current chat"]');
    const head=chat.locator('.orbit-window-head');
    const headBox=await head.boundingBox();
    await page.mouse.move(headBox.x+80,headBox.y+15);
    await page.mouse.down();
    await page.mouse.move(headBox.x-20,headBox.y+65,{steps:8});
    await page.mouse.up();
    const position=await chat.boundingBox();
    const toggle=page.getByRole('button',{name:'Freefall mode'});
    assert.equal(await toggle.getAttribute('aria-pressed'),'false');
    await toggle.click();
    await page.waitForFunction(()=>document.documentElement.dataset.jarvisMode==='freefall');
    assert.equal(await toggle.getAttribute('aria-pressed'),'true');
    assert.ok(actions.includes('/api/task'));
    const switchedPosition=await chat.boundingBox();
    assert.equal(switchedPosition.x,position.x);
    assert.equal(switchedPosition.y,position.y);
    await page.waitForFunction(()=>window.freefallAnimations.length>0);
    assert.equal(await page.locator('.freefall-workspace').count(),1);
    await page.getByRole('button',{name:'Control · Supervised'}).click();
    await page.getByRole('button',{name:'Enable full autonomy'}).click();
    await page.getByRole('button',{name:'Control · Autonomous'}).waitFor({timeout:10000});
    await page.getByRole('button',{name:'Use supervised control'}).click();
    await page.getByRole('button',{name:'Control · Supervised'}).waitFor({timeout:10000});
    assert.equal(actions.filter(x=>x==='/api/freefall/control-mode').length,2);
    assert.equal(await page.evaluate(()=>getComputedStyle(document.documentElement)
      .getPropertyValue('--jarvis-accent').trim()),'#68aaff');
    assert.match(await page.locator('.orb-workspace').evaluate(el=>getComputedStyle(el).backgroundImage),/16, 44, 82/);
    await page.waitForFunction(()=>{
      const rgb=getComputedStyle(document.querySelector('.dock-input')).backgroundColor.match(/[\d.]+/g).map(Number);
      return rgb[2]>rgb[0];
    });
    await page.waitForTimeout(850);
    busy=true;stage='Processing prompt';
    await page.getByText('Waiting for tokens').waitFor({timeout:10000});
    stage='Generating response';metrics={decode_tps:33.2,decode_estimated:true};
    await page.getByText('Decode ~33.2 t/s').waitFor({timeout:10000});
    queued_tasks=[{id:'q',text:'Open GitHub'}];
    background_tasks=[{id:'b',text:'Read a file',stage:'Working'}];
    await page.getByRole('button',{name:'■ Stop current task'}).click();
    assert.ok(actions.includes('/api/stop'));
    await page.getByRole('button',{name:'Resume queue'}).click();
    await page.locator('.freefall-task-list summary').click();
    await page.locator('.freefall-task-list').getByRole('button',{name:'Stop'}).click();
    assert.ok(actions.includes('/api/tasks/resume'));
    assert.ok(actions.includes('/api/tasks/cancel'));
    busy=false;last_decode={value:33.2,estimated:true};
    await page.getByText('Last ~33.2 t/s').waitFor({timeout:10000});
    await toggle.click();
    await page.waitForFunction(()=>document.documentElement.dataset.jarvisMode==='normal');
    assert.equal(await toggle.getAttribute('aria-pressed'),'false');
    await page.getByRole('textbox',{name:'Message Jarvis'}).fill('open freefall');
    await page.getByRole('button',{name:'Send message'}).click();
    await page.waitForFunction(()=>document.documentElement.dataset.jarvisMode==='freefall');
    if(process.env.JARVIS_THEME_SCREENSHOTS)await page.screenshot({path:path.join(process.env.JARVIS_THEME_SCREENSHOTS,'freefall.png')});
    online=false;
    await page.locator('.offline-workspace').waitFor({timeout:10000});
    assert.equal(await page.locator('.command-dock,.orbit-window,.tethers').count(),0);
    assert.equal(await page.locator('.offline-stage canvas').count(),1);
    if(process.env.JARVIS_THEME_SCREENSHOTS)await page.screenshot({path:path.join(process.env.JARVIS_THEME_SCREENSHOTS,'offline.png')});
    online=true;freefall=false;
    await page.locator('.command-dock').waitFor({timeout:10000});
    await page.waitForFunction(()=>document.documentElement.dataset.jarvisMode==='normal');
    assert.deepEqual(errors,[]);
  }finally{
    if(browser)await browser.close();
    await new Promise(resolve=>server.close(resolve));
  }
});
