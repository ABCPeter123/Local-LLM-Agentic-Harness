import React from 'react';

const duration=s=>{
  const n=Math.max(0,Math.floor(Number(s)||0));
  return Math.floor(n/60)+':'+String(n%60).padStart(2,'0');
};

const modelPhases=['prefill','decode'];
const toolPhases=['Reading source','Finding source','Writing changes','Checking changes','Researching','Using tools'];
const sum=(times,keys)=>keys.reduce((n,k)=>n+(Number(times[k])||0),0);
const phaseNames={prefill:'Processing prompt',decode:'Generating response',preparing:'Preparing',
  review:'Reviewing results',approval:'Waiting for approval',stopping:'Stopping',done:'Finished',idle:'Standing by'};

function RateChart({samples}){
  const values=(samples||[]).slice(-24).map(s=>s.decode).filter(n=>Number.isFinite(n)&&n>0);
  if(values.length<2)return null;
  const top=Math.max(...values)*1.08;
  const points=values.map((n,i)=>[i*160/(values.length-1),31-n/top*28].join(',')).join(' ');
  return <svg className="live-rate-chart" viewBox="0 0 160 34" preserveAspectRatio="none" aria-label="Recent decode speed" role="img">
    <path d={'M0 34 L'+points.replaceAll(' ',' L')+' L160 34 Z'} fill="currentColor" opacity=".12"/>
    <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.7" vectorEffect="non-scaling-stroke"/>
  </svg>;
}

export function LiveDashboard({state,act}){
  const live=state.live_dashboard||{},times=live.times||{},phase=live.phase||'idle';
  const running=live.status==='running',idle=!live.status||live.status==='idle';
  const model=sum(times,modelPhases),tools=sum(times,toolPhases),wait=Math.max(0,(live.elapsed||0)-model-tools);
  const total=model+tools+wait||1,rate=running?(state.metrics?.decode_tps??null):state.last_decode?.value;
  const estimated=state.metrics?.decode_tps!=null?state.metrics.decode_estimated:state.last_decode?.estimated;
  const title=phaseNames[phase]||phase;
  return <div className="live-dashboard">
    <div className="live-heading"><span className={'live-indicator '+(running?'active':'')}/>
      <div><small>{running?'Task running':idle?'Standing by':live.status}</small>
        <strong aria-live="polite">{running?title:idle?'No active task':'Task '+live.status}</strong></div>
      {!idle&&<time>{duration(live.elapsed)}</time>}
    </div>
    {running&&<div className="live-action"><span>Current action</span>
      <strong>{live.action||title}</strong>{live.target&&<code title={live.target}>{live.target}</code>}
      <small>{duration(live.phase_seconds)} in this phase</small></div>}
    <div className="live-stats"><div><span>Decode</span><strong>{typeof rate==='number'?rate.toFixed(1):'—'} <small>t/s</small></strong>
      <em>{typeof rate==='number'?(estimated?'Estimated':'Last measured'):'No sample yet'}</em></div>
      <div><span>Model calls</span><strong>{state.model_calls||0}</strong><em>{state.tool_actions||0} tool calls</em></div></div>
    <RateChart samples={state.speed_history}/>
    {!idle&&<div className="live-time"><span>Time spent</span>
      <div className="live-time-bar" aria-label="Time spent by activity">
        <i className="model" style={{width:100*model/total+'%'}}/><i className="tools" style={{width:100*tools/total+'%'}}/>
        <i className="other" style={{width:100*wait/total+'%'}}/></div>
      <div className="live-time-labels"><span>Model {duration(model)}</span><span>Tools {duration(tools)}</span><span>Other {duration(wait)}</span></div>
    </div>}
    {live.major&&<div className="live-major"><span>Latest milestone</span><strong>{live.major.label}</strong>
      {live.major.target&&<code title={live.major.target}>{live.major.target}</code>}</div>}
    {running&&<button className="live-stop" disabled={state.stopping} onClick={()=>act('/api/stop',{})}>{state.stopping?'Stopping':'Stop'}</button>}
  </div>;
}
