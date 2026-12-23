const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),http=require('node:http'),path=require('node:path');
const {chromium}=require('playwright-core');

function browserOptions(){
  if(process.env.JARVIS_BROWSER_EXECUTABLE)return {executablePath:process.env.JARVIS_BROWSER_EXECUTABLE};
  for(const root of [process.env.ProgramFiles,process.env['ProgramFiles(x86)'],process.env.LOCALAPPDATA].filter(Boolean))
    for(const name of ['Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe']){
      const executablePath=path.join(root,name);if(fs.existsSync(executablePath))return {executablePath};
    }
  return {};
}
async function waitFor(predicate){
  const until=Date.now()+10000;
  while(!predicate()){if(Date.now()>until)throw Error('Timed out');await new Promise(r=>setTimeout(r,30));}
}

test('phone Freefall accepts another voice turn while a task runs',async()=>{
  const root=path.resolve(__dirname,'..'),tasks=[];let transcript=0,played=0,events=[];
  const files={'/':['jarvis_ui.html','text/html'],'/app.js':['jarvis_react.js','text/javascript'],
    '/app.css':['jarvis_react.css','text/css'],'/favicon.svg':['jarvis_favicon.svg','image/svg+xml']};
  const server=http.createServer(async(req,res)=>{
    const url=new URL(req.url,'http://localhost');
    if(url.pathname.startsWith('/api/')){
      let raw='';for await(const part of req)raw+=part;
      const body=raw?JSON.parse(raw):{};
      let data={ok:true};
      if(url.pathname==='/api/events')data={engine:'ready',voice:'off',freefall:true,busy:tasks.length>0,
        mobile_access:true,mobile_mic_available:true,events,last_id:events.length};
      if(url.pathname==='/api/phone/transcribe')data={text:++transcript===1?'Build a game':'After that open GitHub'};
      if(url.pathname==='/api/task')tasks.push(body);
      if(url.pathname==='/api/speech-audio'){played++;data={audio:'AA=='};}
      res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data));return;
    }
    const file=files[url.pathname];if(!file){res.writeHead(404);res.end();return;}
    res.writeHead(200,{'Content-Type':file[1]});
    res.end(fs.readFileSync(path.join(root,file[0]),'utf8').replace('__JARVIS_TOKEN__','test'));
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  let browser;
  try{
    browser=await chromium.launch({...browserOptions(),headless:true});
    const page=await browser.newPage({viewport:{width:390,height:844}});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(()=>{
      const track={enabled:true,stop(){}};
      Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async()=>
        ({getAudioTracks:()=>[track],getTracks:()=>[track]})}});
      const node=()=>({connect(){},disconnect(){},gain:{value:0}});
      window.AudioContext=class{
        constructor(){this.sampleRate=16000;this.state='running';this.destination=node();}
        async resume(){} async close(){} async decodeAudioData(){return {};}
        createMediaStreamSource(){return node();}
        createGain(){return node();}
        createScriptProcessor(){
          const n=node();window.feedVoice=()=>{
            for(let i=0;i<20;i++)n.onaudioprocess({inputBuffer:{getChannelData:()=>new Float32Array(1024).fill(i<5 ? .05 : 0)}});
          };return n;
        }
        createBufferSource(){return {...node(),start(){setTimeout(()=>this.onended?.(),10);},stop(){this.onended?.();}};}
      };
    });
    await page.goto('http://127.0.0.1:'+server.address().port);
    await page.getByRole('button',{name:'Start voice conversation'}).click();
    await page.waitForFunction(()=>!!window.feedVoice);
    await page.evaluate(()=>window.feedVoice());await waitFor(()=>tasks.length===1);
    await page.getByText('Listening',{exact:true}).waitFor();
    await page.evaluate(()=>window.feedVoice());await waitFor(()=>tasks.length===2);
    assert.equal(tasks[1].text,'After that open GitHub');
    events=[{id:1,kind:'answer',data:{source:'phone',request_id:tasks[0].request_id,text:'Done.'}}];
    await waitFor(()=>played>0);
    await page.getByText('Listening',{exact:true}).waitFor();
    assert.deepEqual(errors,[]);
  }finally{
    if(browser)await browser.close();
    await new Promise(resolve=>server.close(resolve));
  }
});
