'use strict';
const $ = id => document.getElementById(id);
const frames = window.DEMO, replay = !!frames;
const colors = ['#315eda', '#04a383', '#9262d6'];
let en = false, snap, busy = false, activeOnly = false, selected = '', frame = 0, player;
const t = (zh,eng) => en ? eng : zh;
const words = {
  infra:['基础设施监控','Infrastructure monitoring'], overview:['运行概览','Operations overview'],
  latency:['探测响应时间','Probe latency'], services:['服务健康状态','Service health'],
  host:['系统资源','System resources'], history:['事件工单','Incident tickets'], all:['全部','All'],
  active:['未关闭','Open'], trace:['事件时间线','Incident timeline'],
  up:['正常','Healthy'],suspect:['待确认','Suspect'],down:['故障','Down'],
  recovering:['恢复中','Recovering'],stale:['无新数据','Stale']
};
const word = id => t(...words[id]);
const dec = n => n==null ? '—' : n.toFixed(1);
const clock = ts => new Date(ts*1000).toTimeString().slice(0,8);
const stamp = ts => new Date(ts*1000).toLocaleDateString(en?'en-GB':'zh-CN')+' '+clock(ts);
const escapeHTML = s => String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const seconds = n => n == null ? '—' : dec(n)+' s';
const pct = h => h.length ? (100*h.filter(v=>v.ok).length/h.length).toFixed(1)+'%' : '—';
const icons = ['M2 12h5l3-7 4 14 3-7h5','M10 4L2 19h20L14 4Q12 1 10 4M12 9v4m0 3v.5','M4 12l5 5L20 6','M9 2h6m-3 5v5l4 2M21 13a9 9 0 1 1-18 0 9 9 0 0 1 18 0'];
const kpi=(i,label,value,hint,cls='')=>'<div class="kpi"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8"><path d="'+icons[i]+'"/></svg><div class="keytitle">'+label+'</div><div class="number '+cls+'">'+value+'</div><div class="muted">'+hint+'</div></div>';
function translate() {
  document.documentElement.lang=en?'en':'zh-CN';
  document.querySelectorAll('[data-t]').forEach(el=>el.textContent=word(el.dataset.t));
  $('lang').textContent=t('English','中文');
  $('metrics').hidden=replay;
  $('playback').hidden=!replay;
  $('mode').className='dot'+(replay?' recording':'');
  $('mode').textContent=replay?t('演练回放','Recorded drill'):t('实时监控','Live');
  $('drilltitle').textContent=replay?t('故障演练流程','Drill timeline'):t('故障演练','Incident drill');
  $('env').textContent=replay?t('实测记录','CAPTURED'):t('本机模拟','LOCAL LAB');
  if (snap) render(snap);
}
function drawChart() {
  if(!snap) return;
  const box=$('chart'), w=box.clientWidth, h=box.clientHeight;
  if(!w||!h)return;
  const services=snap.services, l=35, r=w-10, b=h-26, top=10;
  const n=Math.max(2,...services.map(s=>s.history.length));
  const x=i=>l+i*(r-l)/(n-1);
  const max=Math.max(80,...services.flatMap(s=>s.history.map(v=>v.ms)));
  const cap=Math.ceil(max/20)*20, y=v=>b-(b-top)*v/cap;
  let svg='';
  for(let i=0;i<=4;i++) {
    let value=i*cap/4, a=y(value);
    svg+='<path d="M'+l+' '+a+' H'+r+'" stroke="#e4ebf2" stroke-dasharray="3 4"/><text x="'+(l-9)+'" y="'+(a+4)+'" text-anchor="end">'+value+'</text>';
  }
  const axis=services.reduce((a,s)=>s.history.length>a.length?s.history:a,[]);
  const ticks=Math.min(n-1,w<425?2:5);
  if(axis.length>1)for(let i=0;i<=ticks;i++){
    const v=Math.round(i*(n-1)/ticks);
    svg+='<text x="'+x(v)+'" y="'+(h-4)+'" text-anchor="'+(i===0?'start':i===ticks?'end':'middle')+'">'+clock(axis[v].ts)+'</text>';
  }
  services.forEach((s,index)=>{
    const points = s.history.map((v,i)=>[x(n-s.history.length+i),y(v.ms),v]);
    if(!points.length)return;
    svg+='<polyline fill="none" stroke="'+colors[index]+'" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" points="'+points.map(p=>p[0]+','+p[1]).join(' ')+'"/>';
    points.forEach(([a,z,v],i)=>{
      if(!v.ok||i===points.length-1)svg+='<circle cx="'+a+'" cy="'+z+'" r="3.7" fill="'+(v.ok?colors[index]:'#dc4658')+'" stroke="white" stroke-width="1.3"/>';
    });
  });
  box.setAttribute('viewBox','0 0 '+w+' '+h);
  box.innerHTML='<g fill="#64768b" font-size="11">'+svg+'</g>';
  box.onpointermove=ev=>{
    let pos=ev.clientX-box.getBoundingClientRect().left;
    const i=Math.min(n-1,Math.max(0,Math.round((pos-l)/(r-l)*(n-1))));
    if(!axis[i])return;
    $('tip').innerHTML='<strong>'+clock(axis[i].ts)+'</strong>'+services.map(s=>{
      const v=s.history[i-n+s.history.length];
      return v?'<br>'+s.label+' &nbsp; '+dec(v.ms)+' ms · '+(v.http_code||'ERR'):'';
    }).join('');
    $('tip').hidden=false;
    $('tip').style.left=Math.max(0,Math.min(pos+8,w-$('tip').offsetWidth))+'px';
  };
  box.onpointerleave=()=>$('tip').hidden=true;
}
function lab(s) {
  const options=s.services.filter(v=>v.lab);
  if(!$('target').options.length) options.forEach(v=>$('target').add(new Option(v.label,v.name)));
  const name=replay?'dispatch':$('target').value;
  const svc=options.find(v=>v.name===name);
  $('controls').hidden=replay||!svc;
  if(!svc) {
    $('controlnote').textContent=t('自定义地址为只读监控，演练已禁用。','Drills are disabled for custom endpoints.');
    return;
  }
  const running=svc.lab.mode!=='normal', current=s.incidents.find(i=>i.service===name);
  const complete=!running && !!current?.closed && svc.state==='up';
  let stage=svc.state==='recovering'?2:svc.state==='down'?1:complete?3:0;
  if(replay){
    $('replayinfo').innerHTML='<strong>Dispatch API &nbsp; / &nbsp; '+word(svc.state)+'</strong>'+
      t('同一次中断只开一张工单。红点表示请求失败。','One ticket per outage. Red points indicate failed requests.');
    $('play').textContent=player?t('Ⅱ 暂停','Ⅱ Pause'):frame===frames.length-1?t('↻ 重播','↻ Replay'):t('▶ 播放','▶ Play');
    $('seek').value=frame;
    $('timecode').textContent=frame+' / '+(frames.length-1)+' s';
    $('story').textContent=complete?t('恢复已确认，工单关闭','Recovery confirmed. Ticket closed.'):
      svc.state==='up'?(running?t('故障已注入，等待检测','Waiting for next check'):t('三个服务均正常','All services healthy')):
      stage===0?t('等待第 3 次失败','Confirming failure') : stage===1?t('故障已确认，工单开启','Outage confirmed. Ticket open.'):t('等待再次确认恢复','Confirming recovery');
  }
  $('drill').textContent=svc.lab.mode==='drill'? t('剩余 ','Time left ')+svc.lab.left+' s':t('演练 ','Run ')+(6*s.interval)+t(' 秒','s drill');
  $('drill').disabled=busy||running||svc.state!=='up';
  $('manual').textContent=running?t('立即恢复','Restore'):t('持续故障','Hold 503');
  $('manual').disabled=busy;
  const steps=[t('连续 3 次失败后确认故障','Confirm after 3 failed checks'),
               t('自动开单，合并重复告警','Open one ticket per outage'),
               t('连续 2 次成功后关闭工单','Close after 2 successful checks')];
  $('steps').innerHTML=steps.map((v,i)=>{
    const status=stage===3||i<stage||(i===1&&stage===1)?'done':i===stage&&(running||svc.state!=='up')?'now':'';
    return '<div class="step '+status+'"><b>'+(status==='done'?'✓':i+1)+'</b>'+v+'</div>';
  }).join('');
  $('controlnote').textContent=replay?t('本机 HTTP 探测记录。拖动进度条查看各阶段。','Local HTTP capture. Scrub to inspect each stage.'):
    running?t('模拟端点正在返回 HTTP 503。','The local fixture is returning HTTP 503.'):
    t('仅影响本机模拟端点，可随时手动恢复。','Only local fixtures are affected. Restore at any time.');
}
function ticketState(c) {
  if(c.delivery==='local')return t('本地','Local');
  if(c.delivery==='pending')return c.last_error?t('待重试','Retrying'):t('队列中','Queued');
  return 'ServiceFlow #'+c.ticket;
}
function history(s) {
  $('columns').innerHTML='<tr>'+[t('事件编号','Incident ID'),t('服务','Service'),t('状态','Status'),t('确认时间','Opened'),t('持续时间','Duration'),t('同步','Delivery')].map(v=>'<th>'+v+'</th>').join('')+'</tr>';
  const rows=s.incidents.filter(c=>!activeOnly||!c.closed);
  $('tickets').innerHTML=rows.map(c=>'<tr><td><button data-id="'+c.code+'" class="incident-id">'+c.code+' ↗</button></td><td>'+s.services.find(v=>v.name===c.service).label+'</td><td><span class="state '+(c.closed?'resolved':'alarm')+'">'+(c.closed?t('已关闭','Closed'):t('处理中','Open'))+'</span></td><td>'+stamp(c.opened)+'</td><td>'+seconds((c.closed||s.ts)-c.opened)+'</td><td>'+ticketState(c)+'</td></tr>').join('');
  $('empty').hidden=!!rows.length;
  $('empty').textContent=activeOnly?t('当前没有未关闭的事件。','No active incidents.'):t('尚无事件。连续三次检查失败后，工单会出现在这里。','No incidents yet. Three consecutive failures will open a ticket here.');
  if($('detail').open)detail();
}
function detail(){
  const c=snap.incidents.find(v=>v.code===selected);
  if(!c){$('detail').close();return}
  const events=[[c.first_failure,t('首次探测失败','First failed probe')+' · '+(c.http_code?'HTTP '+c.http_code:'ERR')],
                [c.opened,t('确认故障并开单','Outage confirmed and ticket opened')]];
  if(c.closed)events.push([c.closed,t('连续两次成功，工单已关闭','Two successful probes. Ticket closed.')]);
  $('contents').innerHTML='<strong>'+c.code+' / '+c.service+'</strong><p>'+ticketState(c)+(c.last_error?' · '+escapeHTML(c.last_error)+' ('+c.attempts+')':'')+'</p>'+events.map(e=>'<div class="event"><div class="muted">'+stamp(e[0])+'</div>'+e[1]+'</div>').join('')+'<p>'+t('从开单到','From ticket creation to ')+(c.closed?t('关闭','closure'):t('现在','now'))+' &nbsp; <b>'+seconds((c.closed||snap.ts)-c.opened)+'</b></p>';
}
function render(s){
  snap=s;
  const ss=s.services, st=s.stats, healthy=ss.filter(v=>v.state==='up').length, open=st.total-st.resolved;
  $('clock').textContent=clock(s.ts);
  $('subtitle').textContent=t('每 '+s.interval+' 秒执行一次 HTTP 检查，连续 3 次失败开单，连续 2 次成功关单。','HTTP checks every '+s.interval+'s. Open after 3 failures, close after 2 successes.');
  $('db').textContent=s.database;
  $('ticketmode').textContent=s.integration==='Local'?t('本地工单','Local tickets'):'ServiceFlow · '+st.pending+t(' 待同步',' pending');
  $('stats').innerHTML=kpi(0,t('健康服务','Healthy services'),healthy+'<small>/ '+ss.length+'</small>',t('最近一次检查状态','Latest check status'),healthy===ss.length?'up':'alarm')+
    kpi(1,t('未关闭事件','Open incidents'),open,t('同一故障自动去重','Duplicates grouped'),open?'alarm':'')+
    kpi(2,t('已关闭事件','Closed incidents'),st.resolved,t('累计 '+st.total+' 个事件',st.total+(st.total===1?' incident in total':' incidents in total')))+
    kpi(3,t('平均恢复时间','Mean time to recovery'),dec(st.mttr)+(st.mttr==null?'':'<small>s</small>'),t('开单至确认恢复','From open to confirmed recovery'));
  $('legend').innerHTML=ss.map((v,i)=>'<span class="key"><i style="background:'+colors[i]+'"></i>'+v.label+'</span>').join('');
  const count=Math.max(...ss.map(v=>v.history.length));
  $('chartlabel').textContent=t('毫秒','ms')+'  /  '+count+t(' 个样本',' samples');
  $('window').textContent=t('最近 '+s.window+' 次检查，左旧右新','Last '+s.window+' probes, newest right');
  $('services').innerHTML=ss.map(v=>{
    const latest=v.history[v.history.length-1];
    return '<div class="svc"><b>'+v.label+'</b><div class="state '+v.state+'">'+word(v.state)+'</div><div class="spark" title="'+pct(v.history)+'">'+'<i></i>'.repeat(s.window-v.history.length)+v.history.map(h=>'<i title="'+clock(h.ts)+' · '+(h.http_code||'ERR')+'" class="'+(h.ok?'ok':'bad')+'"></i>').join('')+'</div><span class="mono">'+(latest?(latest.ok?Math.round(latest.ms)+' ms':latest.http_code||'ERR'):'—')+'</span><span class="count">'+pct(v.history)+'</span></div>';
  }).join('');
  $('hostlabel').textContent=replay?t('采集环境','Recorded host'):t('监控进程所在环境','Monitor environment');
  $('resources').innerHTML=['cpu','memory','disk'].map((name,i)=>{
    const value=s.resources[name];
    return '<div><div class="resname"><span>'+['CPU',t('内存','Memory'),t('磁盘','Disk')][i]+'</span><span class="mono">'+(value==null?'—':dec(value)+'%')+'</span></div><div class="track"><i style="width:'+(value||0)+'%;background:'+colors[i]+'"></i></div></div>';
  }).join('');
  lab(s);
  history(s);
  drawChart();
}
function showError(){
  $('error').hidden=false;$('error').textContent=t('无法连接监控进程。正在重试，以下为上次收到的记录。','Monitor unavailable. Retrying. Last known data shown.');
  $('mode').className='dot offline';$('mode').textContent=t('离线','Offline');
  $('manual').disabled=$('drill').disabled=true;
}
let latest=0;
async function refresh(){
  let seq=++latest;
  try{
    const response=await fetch('/api/state',{signal:AbortSignal.timeout ? AbortSignal.timeout(4000) : undefined});
    if(!response.ok)throw Error();
    const data=await response.json();
    if(seq!==latest)return;
    $('error').hidden=true;
    $('mode').className='dot';$('mode').textContent=t('实时监控','Live');
    render(data);
  }catch(e){if(seq===latest)showError()}
}
async function change(action){
  if(replay||busy||!snap)return;
  busy=true;lab(snap);
  try{
    const result=await fetch('/api/lab/'+$('target').value+'/'+action,{method:'POST',headers:{'X-Beacon-Lab':'1'},signal:AbortSignal.timeout ? AbortSignal.timeout(4000) : undefined});
    if(!result.ok)throw Error();
  }catch(e){showError()}
  finally{busy=false;await refresh()}
}
$('lang').onclick=()=>{en=!en;translate()};
$('target').onchange=()=>lab(snap);
$('drill').onclick=()=>change('drill');
$('manual').onclick=()=>change(snap.services.find(v=>v.name===$('target').value).lab.mode==='normal'?'fail':'restore');
for(const id of ['all','open'])$(id).onclick=()=>{
  activeOnly=id==='open';$('all').classList.toggle('chosen',!activeOnly);$('open').classList.toggle('chosen',activeOnly);if(snap)history(snap);
};
$('tickets').onclick=e=>{
  if(e.target.dataset.id){selected=e.target.dataset.id;detail();$('detail').showModal()}
};
$('close').onclick=()=>$('detail').close();
window.addEventListener('resize',drawChart);
function pause(){clearInterval(player);player=null}
function start(){
  if(frame>=frames.length-1)frame=0;
  player=setInterval(()=>{frame++;if(frame>=frames.length-1)pause();render(frames[frame])},1000);
  render(frames[frame]);
}
translate();
if(replay){
  $('seek').max=frames.length-1;
  $('seek').oninput=()=>{pause();frame=Number($('seek').value);render(frames[frame])};
  $('play').onclick=()=>{if(player){pause();render(frames[frame])}else start()};
  start();
}else{
  async function poll(){await refresh();setTimeout(poll,1000)}
  poll();
}
