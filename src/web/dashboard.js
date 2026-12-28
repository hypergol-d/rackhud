import { h, svg, btn, muted, summary } from './ui.js';

const kinds = {rackhud:'This Pi',proxmox:'Proxmox',truenas:'TrueNAS',unraid:'Unraid',synology:'Synology',linux:'Linux',docker:'Docker',macos:'macOS',windows:'Windows',other:'Other',vm:'Virtual machine',lxc:'LXC',container:'Container'};
export const kind = (key) => kinds[key] || key || 'Unknown';
const tones={up:'ok',warn:'warn',down:'bad',unknown:'neutral',working:'neutral',connected:'ok',failed:'bad'};
const labels={up:'Up',warn:'Warning',down:'Down',unknown:'Unknown',working:'Working',connected:'Connected',failed:'Failed'};
export const status = (key,label) => h('span',{class:`status ${tones[key]||'neutral'}`},label||labels[key]||'Unknown');
const fraction = (used,total) => Number.isFinite(used) && Number.isFinite(total) && total>0 ? used/total : null;
const percent = (n) => Number.isFinite(n) ? `${Math.round(n*100)}%` : '—';
const degrees = (n) => Number.isFinite(n) ? `${Math.round(n)}°C` : '—';
function duration(n) {
  if (!Number.isFinite(n)) return '—';
  if (n>=86400) return `${Math.floor(n/86400)}d ${Math.floor(n%86400/3600)}h`;
  if (n>=3600) return `${Math.floor(n/3600)}h ${Math.floor(n%3600/60)}m`;
  return `${Math.floor(n/60)}m`;
}
function size(n) {
  if (!Number.isFinite(n)) return '—';
  let i=0;while(n>=1024 && i<4){n/=1024;i++;}
  return `${n.toFixed(i && n<10 ? 1:0)} ${['B','KiB','MiB','GiB','TiB'][i]}`;
}
function chart(values) {
  const data=(values||[]).slice(-60);
  if (data.filter(Number.isFinite).length<2) return h('small',{},'CPU');
  const path=data.map((n,i)=>!Number.isFinite(n)?'':`${i && Number.isFinite(data[i-1])?'L':'M'}${(i/(data.length-1)*98+1).toFixed(1)},${(18-Math.min(1,Math.max(n,0))*16).toFixed(1)}`).join(' ');
  return svg('svg',{viewBox:'0 0 100 20',preserveAspectRatio:'none',role:'img','aria-label':'Recent CPU history'},svg('path',{d:'M1 19H99',stroke:'#55535c',fill:'none'}),svg('path',{d:path,stroke:'currentColor','stroke-width':'2',fill:'none','vector-effect':'non-scaling-stroke'}));
}
const reading = (value,label,cls='',extra=null) => h('span',{class:`reading ${cls}`},h('b',{},value),h('small',{},label),extra);
const sectionTitle=(title,trailing)=>h('div',{class:'section-title'},h('h2',{},title),trailing==null?null:h('small',{},trailing));
function storageRow(item, hosts) {
  const used=fraction(item.used,item.total);
  return h('div',{class:'side-item'},h('div',{class:'row'},h('strong',{class:'wrap'},item.name),status(item.status)),
    h('small',{class:'wrap'},[hosts.get(item.host),item.health,`${percent(used)} used`].filter(Boolean).join(' · ')),
    used==null?null:h('meter',{min:0,max:1,low:.75,high:.9,optimum:0,value:Math.max(0,Math.min(1,used)),'aria-label':`${item.name} usage`}),
    h('small',{},`${size(item.used)} of ${size(item.total)}`));
}
function hostRow(item, open) {
  return btn([
    h('span',{},h('b',{class:'name one',title:item.name},item.name),h('small',{class:'detail one'},kind(item.kind)),status(item.status)),
    h('span',{class:'reading'},h('b',{},percent(item.cpu)),chart(item.cpu_hist)),
    reading(percent(fraction(item.mem?.used,item.mem?.total)),'Memory'),reading(degrees(item.temp),'Temp','temp'),
    h('span',{class:'extra reading'},h('b',{},item.guests ? `${item.guests.up ?? '—'}/${item.guests.total ?? '—'}` : '—'),h('small',{},'Guests'),h('small',{class:'one'},Number.isFinite(item.uptime)?`Up ${duration(item.uptime)}`:'Uptime —'))
  ],()=>open(item.id),'host',{'data-focus':`host-${item.id}`,'aria-label':`${item.name}, ${kind(item.kind)}, ${labels[item.status]||'Unknown'}. Open details`});
}
export function dashboard(lab, {stale, open, add, local}) {
  const hosts=lab?.hosts||[], guests=lab?.guests||[], alerts=lab?.alerts||[], storage=lab?.storage||[];
  const byId=new Map(hosts.map(item=>[item.id,item.name]));
  const down=hosts.filter(item=>item.status==='down').length;
  const warn=hosts.filter(item=>['warn','unknown'].includes(item.status)).length;
  const online=hosts.filter(item=>item.status==='up').length;
  let title='All systems normal', message='No active alerts', tone='ok';
  if (!lab || stale || lab.ok===false) {title=!lab?'Waiting for data':stale?'Monitoring data is stale':'Monitoring unavailable';message=lab?.ok===false && !stale ? 'Details are listed under Alerts.' : stale?'Showing the last available readings.':'RackHUD is checking your systems.';tone=lab?'warn':'neutral';}
  else if (down || warn || alerts.length) {title=down?`${down} ${down===1?'system':'systems'} down`:'Needs attention';message=alerts.length?`${alerts.length} active ${alerts.length===1?'alert':'alerts'}`:`${warn} ${warn===1?'system needs':'systems need'} a check`;tone=down?'bad':'warn';}
  const count=(n,label)=>h('div',{class:'count'},h('strong',{},lab?n:'—'),h('span',{},label));
  const alertsUI=[...alerts].sort((a,b)=>Number(b.level==='critical')-Number(a.level==='critical')).map(a=>{
    const label=byId.get(a.host)||a.host;
    return h('div',{class:'side-item'},status(a.level==='critical'?'down':'warn',a.level==='critical'?'Critical':'Warning'),h('strong',{class:'wrap'},a.title),label&&h('small',{class:'alert-host',title:label},label));
  });
  if (lab?.ok===false && !stale) alertsUI.unshift(h('div',{class:'side-item warn'},lab.error||'RackHUD could not reach the monitoring service.'));
  return h('div',{class:'dashboard'},
    h('div',{class:'dash-head'},h('div',{class:'health'},h('p',{class:'eyebrow'},'Lab overview'),h('h1',{class:tone,id:'screen-title',tabindex:'-1'},title),h('p',{class:'substatus muted one',title:message},message)),count(`${online}/${hosts.length}`,'Up'),count(guests.length,'Guests'),count(alerts.length,'Alerts')),
    h('div',{class:'dash-grid'},h('section',{class:'dash-column'},sectionTitle('Systems',hosts.length?'CPU · memory · temp':null),h('div',{class:'host-list','data-scroll':true},hosts.map(item=>hostRow(item,open)),
      lab?.ok && hosts.length===1 && hosts[0].self ? h('div',{class:'solo'},h('p',{},'This Pi is already monitored.'),btn('Add a system',add,'',{'data-focus':'add-solo'})) : null)),
      h('aside',{class:'dash-column'},h('section',{class:'side-section alerts'},sectionTitle('Alerts',alerts.length),h('div',{class:'side-list','data-scroll':true},alertsUI.length?alertsUI:muted(lab?'No alerts reported.':'Waiting for readings.','side-item'))),h('section',{class:'side-section'},sectionTitle('Storage',storage.length),h('div',{class:'side-list','data-scroll':true},storage.length?storage.map(item=>storageRow(item,byId)):muted(lab?'No storage reported.':'Waiting for readings.','side-item'))))));
}
export function details(lab,id,stale) {
  const item=lab?.hosts.find(x=>x.id===id);
  if (!item) return muted('This system is not in the current snapshot.');
  const guests=lab.guests.filter(x=>x.host===id), storage=lab.storage.filter(x=>x.host===id);
  return h('section',{class:'details'},h('div',{class:'detail-head'},h('div',{class:'wrap'},h('p',{class:'eyebrow'},`System detail · ${kind(item.kind)}`),h('h1',{id:'screen-title',tabindex:'-1',class:'one',title:item.name},item.name),item.note&&muted(item.note,'one')),stale||!lab.ok?status('warn','Readings may be stale'):status(item.status)),
    h('div',{class:'readings'},reading(percent(item.cpu),'CPU','',chart(item.cpu_hist)),reading(percent(fraction(item.mem?.used,item.mem?.total)),'Memory'),reading(degrees(item.temp),'Temperature'),reading(duration(item.uptime),'Uptime'),reading(item.guests?`${item.guests.up??'—'}/${item.guests.total??'—'}`:'—','Guests running')),
    h('div',{class:'dash-grid'},h('div',{class:'dash-column'},sectionTitle('Guests',guests.length),h('div',{class:'detail-list','data-scroll':true},guests.length?guests.map(x=>h('div',{class:'detail-row'},h('div',{class:'wrap'},h('strong',{},x.name),h('p',{class:'muted'},`${kind(x.kind)} · CPU ${percent(x.cpu)} · Memory ${percent(fraction(x.mem?.used,x.mem?.total))}`)),status(x.status))):muted('No guests reported.'))),h('div',{class:'dash-column'},sectionTitle('Storage',storage.length),h('div',{class:'detail-list','data-scroll':true},storage.length?storage.map(x=>storageRow(x,new Map())):muted('No storage reported.')))));
}
