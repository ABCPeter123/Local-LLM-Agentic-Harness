const {test}=require('node:test');
const assert=require('node:assert/strict');
const Module=require('node:module');
const path=require('node:path');
const {buildSync}=require('esbuild');

const bundle=buildSync({entryPoints:[path.join(__dirname,'phone_mic.jsx')],bundle:true,
  platform:'node',format:'cjs',external:['react'],write:false}).outputFiles[0].text;
const filename=path.join(__dirname,'phone_mic_test_bundle.cjs');
const compiled=new Module(filename,module);
compiled.paths=Module._nodeModulePaths(__dirname);
compiled._compile(bundle,filename);
const {SpeechTurn,turnWav,speechParts}=compiled.exports;
const frame=value=>new Float32Array(2048).fill(value);

test('speech ends after a pause and retains the start',()=>{
  const detector=new SpeechTurn(48000);
  for(let i=0;i<4;i++)detector.push(frame(0));
  for(let i=0;i<8;i++)detector.push(frame(.03));
  let result=null;
  for(let i=0;i<30&&!result;i++)result=detector.push(frame(0));
  assert.ok(result);assert.ok(result.some(f=>f[0]>.02));
  assert.equal(detector.started,false);
});
test('silence and short noise do not submit turns',()=>{
  const detector=new SpeechTurn(48000);
  for(let i=0;i<50;i++)assert.equal(detector.push(frame(0)),null);
  detector.push(frame(.03));detector.push(frame(.03));
  for(let i=0;i<30;i++)assert.equal(detector.push(frame(0)),null);
  assert.equal(detector.started,false);
});
test('recordings are encoded as mono 16 kHz WAV',async()=>{
  const wav=turnWav([frame(.1)],48000);
  const bytes=Buffer.from(await wav.arrayBuffer());
  assert.equal(bytes.toString('ascii',0,4),'RIFF');
  assert.equal(bytes.readUInt16LE(22),1);
  assert.equal(bytes.readUInt32LE(24),16000);
  assert.equal(bytes.readUInt32LE(40),bytes.length-44);
});

test('turn ends after a short pause and preserves pre-roll with smaller frames',()=>{
  const detector=new SpeechTurn(48000),small=v=>new Float32Array(1024).fill(v);
  for(let i=0;i<25;i++)detector.push(small(0));
  assert.ok(detector.preSamples>=48000*.32&&detector.preSamples<48000*.35);
  for(let i=0;i<12;i++)detector.push(small(.03));
  let turn=null,count=0;
  while(!turn&&count<60){turn=detector.push(small(0));count++;}
  assert.ok(turn);assert.ok(count*1024/48000>=.72&&count*1024/48000<.75);
});

test('speech uses short initial chunks for faster playback',()=>{
  const parts=speechParts('A quick first sentence. '+('More details are available. ').repeat(30));
  assert.ok(parts.length>1);assert.ok(parts[0].length<=120);
  assert.ok(parts.every(p=>p.length<=300));
});
