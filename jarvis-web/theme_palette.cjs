// Build-time palette conversion keeps application content and images untouched.
const colors = /#([0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{4}|[0-9a-f]{3})(?![0-9a-z_-])/gi;

function blue(value) {
  let hex=value.length<5?[...value].map(c=>c+c).join(''):value;
  const [r,g,b]=[0,2,4].map(i=>parseInt(hex.slice(i,i+2),16)/255);
  const hi=Math.max(r,g,b),lo=Math.min(r,g,b),d=hi-lo,l=(hi+lo)/2;
  if(!d)return null;
  const s=d/(1-Math.abs(2*l-1));
  const h=(hi===r?((g-b)/d)%6:hi===g?(b-r)/d+2:(r-g)/d+4)*60;
  const hue=(h+360)%360;
  if(hue<18||hue>55||s<.20)return null;
  const saturation=Math.max(.30,Math.min(.88,s)),c=(1-Math.abs(2*l-1))*saturation;
  const x=c*(1-Math.abs((214/60)%2-1)),m=l-c/2;
  const rgb=[0,x,c].map(v=>Math.round((v+m)*255).toString(16).padStart(2,'0')).join('');
  return '#'+rgb+hex.slice(6);
}

function createPalette(files) {
  const entries=new Map();
  for(const source of files)for(const match of source.matchAll(colors)){
    const value=match[1].toLowerCase(),alternate=blue(value);
    if(alternate)entries.set(value,alternate);
  }
  const transform=source=>source.replace(colors,(full,value)=>
    entries.has(value.toLowerCase())?'var(--jarvis-color-'+value.toLowerCase()+')':full);
  const declarations=alternate=>[...entries].map(([v,b])=>
    '--jarvis-color-'+v+':'+(alternate?b:'#'+v)+';').join('');
  const banner=':root{--jarvis-accent:#ff9b42;--jarvis-chart-1:#eaa058;--jarvis-chart-2:#f0c186;'+
    '--jarvis-chart-3:#f1d4a6;--jarvis-chart-4:#f3b968;'+declarations(false)+'}\n'+
    ':root[data-jarvis-mode="freefall"]{--jarvis-accent:#68aaff;--jarvis-chart-1:#609fff;'+
    '--jarvis-chart-2:#80b8ff;--jarvis-chart-3:#afd0ff;--jarvis-chart-4:#5597ed;'+declarations(true)+'}\n';
  return {transform,banner};
}

module.exports={blue,createPalette};
