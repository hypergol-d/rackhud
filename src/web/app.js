import { $, h, svg, icon, btn, muted, intro, summary, qr, api, refresh, say, copyText, safeUrl } from './ui.js';
import { initKeyboard } from './keyboard.js';
import { dashboard, details, kind, status } from './dashboard.js';
import { modes, textInput, modeChoices, loginForm, networkForm, regionForm, displayForm, panelStatus, sideChoice, knobInfo } from './forms.js';

const guide='https://hyprmini.com/rackhud/start';
const main=$('main'), bottom=$('bottom'), actions=$('top-actions'), dialog=$('dialog');
const closeKeyboard=initKeyboard(()=>state?.local===true);
const wizNames={welcome:'Welcome',login:'Login',network:'Network',region:'Region',mode:'Display',join:'Add systems',page:'Page address',panel:'Small screen',done:'Finish'};
let state=null, step='welcome', selected=null, accountName=null, countryList=null, host=null;
let screen='', subpage='', lanTab='join', codeError=false, closingHash=false, panelUpdate=null, netUpdate=null, busy=false;
let awaitRestart=restoreRestart(), notice='', problem=false, stamp=0, clockAt=0, clockZone='';
let lab=null, labProblem=false, joins=null, joinedAt=0, scan=null, scanActive=false, refreshing=false, secondaryBusy=false, generation=0, holdAt=0;
let cursorTimer, lastGood=0;
function restoreRestart(){try{return JSON.parse(sessionStorage.getItem('rackhud-restart'));}catch{return null;}}
function saveRestart(value){awaitRestart=value;try{if(value)sessionStorage.setItem('rackhud-restart',JSON.stringify(value));else sessionStorage.removeItem('rackhud-restart');}catch{/* Storage is optional. */}}
const now=()=>Date.now();
const kioskMenu=()=>state?.local && location.hash==='#menu';
function showMenu(){if(!state?.local)return;subpage='';if(location.hash!=='#menu')location.hash='menu';paint(true);}
function hideMenu(){subpage='';history.replaceState(null,'',location.pathname+location.search);closingHash=true;paint(true);closingHash=false;}
function toast(message,tone='bad') {
  const node=$('notification');
  if (node) {node.textContent=message;node.className=`note wrap ${tone}`;}
  if(message)say(message);
}
function viewKey(){
  if(awaitRestart)return 'restart';
  if(!state)return codeError?'code':'loading';
  if(!state.local)return host?'lan-detail':`lan-${lanTab}`;
  if(kioskMenu())return `menu-${subpage}`;
  if(state.phase==='setup')return `setup-${step}`;
  if(state.display.mode==='url')return 'holding';
  if(state.display.mode==='desktop')return 'desktop';
  return host?'detail':'home';
}
function footer(left,right) {
  bottom.hidden=false;
  bottom.classList.toggle('message-only',!left&&!right);
  bottom.replaceChildren(left||h('span'),h('p',{id:'notification',class:'note wrap',role:'status'}),right||h('span'));
}
function header() {
  const local=state?.local;
  const menu=kioskMenu();
  actions.replaceChildren(...[
    h('span',{id:'connection',class:'status warn',hidden:!problem},'Reconnecting'),
    local&&state?.phase==='ready'&&!awaitRestart&&h('time',{id:'clock','aria-label':'Local time'}),
    local&&!awaitRestart&&state.phase==='ready'&&btn(menu?'Close menu':[icon('menu'),'Menu'],menu?hideMenu:showMenu,'',{'id':'menu-toggle'}),
    local&&menu&&state.phase==='setup'&&btn('Close menu',hideMenu),
    !local&&state&&h('span',{class:'muted'},'Local network')].filter(Boolean));
  updateClock();
}
function updateClock(){
  const node=$('clock');if(!node||!state)return;
  const date=new Date((clockAt||now())+(stamp?now()-stamp:0));
  if (clockZone!==state.time?.tz || !updateClock.format) {
    clockZone=state.time?.tz;
    try{updateClock.format=new Intl.DateTimeFormat('en-US',{hour:'numeric',minute:'2-digit',timeZone:clockZone});}
    catch{updateClock.format=new Intl.DateTimeFormat('en-US',{hour:'numeric',minute:'2-digit'});}
  }
  node.textContent=updateClock.format.format(date);
  node.dateTime=date.toISOString();
}
function focusTitle(){requestAnimationFrame(()=>$('screen-title')?.focus({preventScroll:true}));}
function bindPrimary(form,button){
  form.addEventListener('keydown',event=>{
    if (event.key==='Enter' && !event.defaultPrevented && event.target.matches('input:not(#page-url)') && !button.disabled) {event.preventDefault();button.click();}
  });
}
function runAction(button, task) {
  return async()=>{
    if(busy||button.disabled)return;
    busy=true;button.disabled=true;toast('');
    try{await task();}
    catch(error){toast(error.message);}
    finally{busy=false;if(button.isConnected)button.disabled=false;}
  };
}
function primary(label,task) {
  const button=h('button',{class:'primary',type:'button'},label);
  button.addEventListener('click',runAction(button,task));
  return button;
}
function sequence(){
  return ['welcome',...(state.account.needed||accountName?['login']:[]),'network','region','mode',...(selected==='monitor'?['join']:selected==='url'?['page']:[]),'panel','done'];
}
function go(next){step=next;paint(true);if(next==='region')loadCountries();}
function advance(){const steps=sequence();go(steps[Math.min(steps.length-1,steps.indexOf(step)+1)]);}
function back(){const steps=sequence(), i=steps.indexOf(step);if(i>0)go(steps[i-1]);}
function rail(title, content){return h('aside',{class:'rail'},h('p',{class:'eyebrow'},title),content);}
function welcome(){
  const rack=svg('svg',{viewBox:'0 0 172 131','aria-hidden':'true'},
    svg('path',{d:'M4 48h164v59H4zM14 57h88v40H14zM110 57h38v40h-38zM15 116h142M4 112v8m164-8v8',stroke:'#686673',fill:'none'}),
    svg('path',{d:'M20 81h17l8-12 11 21 10-15 6 6h22M115 79h7v8h4V70h5v17h4V74h7',stroke:'currentColor','stroke-width':2,fill:'none'}),
    svg('circle',{cx:157,cy:78,r:4,fill:'currentColor'}),svg('path',{d:'M4 41v-8h164v8M4 27v12m164-12v12M14 101h88',stroke:'#686673',fill:'none'}));
  return h('div',{class:'welcome'},h('div',{},h('p',{class:'eyebrow'},'First boot'),h('h1',{id:'screen-title',tabindex:'-1'},'Welcome to RackHUD'),h('p',{class:'lede'},'In a few short steps, you’ll connect this Pi and choose what the screen shows.'),h('p',{class:'muted footnote'},'Prefer your own OS? You can flash any OS to this card. See ',h('strong',{},'hyprmini.com/rackhud/start'),'.')),h('div',{class:'plate'},rack,h('p',{},'RackHUD · 1U console')));
}
function wizard(){
  const steps=sequence(), index=steps.indexOf(step);
  const list=h('ol',{},steps.map((s,i)=>h('li',{'aria-current':s===step?'step':null,class:i<index?'done':''},h('span',{'aria-hidden':'true'},i<index?'✓':String(i+1).padStart(2,'0')),wizNames[s])));
  const work=h('section',{class:'work'});
  main.replaceChildren(h('div',{class:'wizard'},rail(`Setup · ${index+1}/${steps.length}`,list),work));
  const enter=(label,action)=>{const button=primary(label,action);footer(index>0?btn('Back',back,'quiet'):null,button);return button;};
  const title=(label,description)=>intro(`Step ${String(index+1).padStart(2,'0')}`,label,description);
  if(step==='welcome'){work.append(welcome());enter('Start',advance);}
  if(step==='login'){
    const form=loginForm(accountName);
    work.append(title('Create a login','This is the login for this Pi. The password is also its administrator password. We can’t recover it.'),form.fields);
    bindPrimary(form.fields,enter('Continue',async()=>{const name=await form.save();if(name){accountName=name;advance();}}));
  }
  if(step==='network'){
    const form=networkForm(pollState,toast);netUpdate=form.update;
    work.append(title('Connect to a network'),form.node);
    const forward=enter(state.net.online?'Continue':'Continue offline',advance);
    netUpdate=(current)=>{form.update(current);forward.textContent=current.net.online?'Continue':'Continue offline';};netUpdate(state);
  }
  if(step==='region'){
    work.append(title('Set your region','Your country sets the Wi-Fi region. Your time zone sets the clock.'));
    renderRegion(work,()=>enter('Continue',async()=>{await regionAction();advance();await pollState();}));
  }
  if(step==='mode'){
    let choice=selected||state.display.mode;
    work.append(title('What should this screen show?'));
    const options=modeChoices(choice,value=>{choice=value;forward.disabled=false;});work.append(options);
    const forward=enter('Continue',async()=>{if(!choice)return;if(choice!=='url')await api('display',{mode:choice});selected=choice;advance();});forward.disabled=!choice;
  }
  if(step==='join'){
    work.classList.add('tight');
    work.append(title('Add your systems','Paste the command on each system you want to monitor. You can add more later from the menu.'),joinArea(false));
    enter('Continue',advance);updateJoin();
  }
  if(step==='page'){
    const form=displayForm(state.display,true);
    work.classList.add('tight');
    work.append(title('Set the page address','Enter a full web address. RackHUD can check it from the Pi.'),form.node);
    bindPrimary(form.node,enter('Continue',async()=>{await form.save();await pollState();advance();}));
  }
  if(step==='panel'){
    work.append(title('Set up the small screen'),panelArea(false),knobInfo());
    const forward=enter('Continue',async()=>{if(state.panel.busy)throw new Error('Wait for firmware installation to finish.');advance();});
    const update=panelUpdate;panelUpdate=(p)=>{update(p);forward.disabled=Boolean(p.busy);};panelUpdate(state.panel);
  }
  if(step==='done'){
    work.append(title('Review and finish',state.account.needed?'The Pi will restart. Keep it powered on.':'RackHUD will apply these settings without restarting.'),summary([
      ['Login',accountName||state.account.name],['Network',state.net.online?(state.net.ssid||'Wired connection'):'Offline'],['Time zone',state.time.tz],['SSH',state.ssh.enabled?'On':'Off'],['Display',modes[selected||state.display.mode]],...(selected==='url'?[['Page address',state.display.url]]:[]),['Small screen',state.panel.firmware?`Connected · Pi on the ${state.panel.side}`:'Not ready']
    ]));
    enter('Finish',async()=>{
      const needs=state.account.needed;
      try{
        const answer=await api('setup/finish',{});
        if(answer.reboot){saveRestart({at:now(),offline:false,confirmed:true});paint(true);}
      }catch(error){
        if(!error.transport||!needs)throw error;
        saveRestart({at:now(),offline:true,confirmed:false});paint(true);
      }
      await pollState();
    });
  }
}
let regionAction=null;
function renderRegion(work,putButton){
  if(!countryList){work.append(h('p',{id:'countries-message',class:'muted'},'Loading countries…'));putButton().disabled=true;loadCountries();return;}
  const form=regionForm(state,countryList);regionAction=form.save;work.append(form.node);putButton();
}
let gettingCountries=false;
async function loadCountries(){
  if(countryList||gettingCountries)return;
  gettingCountries=true;
  try{countryList=await api('countries');if(viewKey()==='setup-region'||viewKey()==='menu-network')paint(true);}
  catch(error){const node=$('countries-message');if(node)node.textContent=error.message;}
  finally{gettingCountries=false;}
}
function joinArea(remote){
  const live=h('div',{id:'join-command'});
  const activity=h('div',{id:'join-attempts',class:'attempts','data-scroll':true,tabindex:'0','aria-label':'Add attempts'});
  const connected=h('div',{id:'join-systems',class:'systems','data-scroll':true,tabindex:'0','aria-label':'Connected systems'});
  const found=h('div',{id:'scan-results',class:'systems','data-scroll':true});
  const scanButton=btn('Scan network',async()=>{
    scanButton.disabled=true;
    try{await api('lab/scan',{});scanActive=true;secondary();}
    catch(error){toast(error.message);}
    finally{scanButton.disabled=false;}
  },'','');
  const help=h('div',{class:'join-help'},[['Proxmox','Datacenter → your node → Shell'],['Linux','Any terminal'],['Unraid','The terminal icon'],['Synology','SSH'],['TrueNAS','uses an API key: hyprmini.com/rackhud/start#truenas']].map(([label,where])=>h('p',{},h('b',{},label),' · ',where)));
  const tracking=h('div',{class:'join-tracking'},
    h('section',{class:'join-track'},h('h3',{},'Add attempts'),activity),
    h('section',{class:'join-track'},h('h3',{},screen==='menu-join'?'Monitored systems':'Connected systems'),connected));
  const info=h('div',{class:'stack'},help,tracking,found,screen==='menu-join'&&scanButton);
  return h('div',{class:'stack join-body'},live,h('div',{class:'join-layout'},info,remote?null:h('div',{id:'join-qr',class:'qr-card'})));
}
function updateJoin(){
  const command=$('join-command');if(!command)return;
  const remote=!state.local;
  const valid=joins?.command && (!joins.expires||joins.expires*1000>now());
  refresh(command,[valid?joins.command:null,state.net.online,remote,problem,notice],()=>{
    const code=h('code',{},joins?.command);
    if(valid)return h('div',{class:'terminal'},code,remote&&btn('Copy',async ()=>{
      try{await copyText(joins.command);const b=command.querySelector('button');if(b)b.textContent='Copied';say('Command copied.');}
      catch(error){const range=document.createRange();range.selectNodeContents(code);window.getSelection().removeAllRanges();window.getSelection().addRange(range);toast(error.message);}
    },'',{'data-focus':'copy-command'}));
    if (!state.net.online) return h('p',{class:'callout muted'},'Connect RackHUD to a network to get an add command.');
    return h('div',{class:'stack'},h('p',{class:'callout muted'},notice||'Getting an add command…'),btn('Get add command',async()=>{joinedAt=0;await secondary();},'',{'data-focus':'join-retry'}));
  });
  const link=safeUrl(state.lan?.link), base=safeUrl(state.lan?.url);
  const canQr=state.net.online && state.lan?.open && (link||base) && (state.lan.code||joins?.code);
  refresh($('join-qr'),[canQr?link?.href||base?.href:null,canQr?state.lan.code||joins?.code:null],()=>{
    if(!canQr)return [h('strong',{},'Use another device'),muted('The network address and QR code will appear here.')];
    const code=state.lan.code||joins.code;
    const url=link||new URL(`/?c=${encodeURIComponent(code)}`,base);
    const shown=(base||url).origin.replace(/^http:\/\//,'');
    return [h('strong',{},'Use another device'),qr(url.href,'Scan to open RackHUD on another device'),h('code',{class:'wrap',title:(base||url).origin},shown),h('code',{class:'keycode','aria-label':`Access code ${code}`},code),muted('Scan, or enter the address and code.')];
  });
  const attempts=joins?.attempts||[];
  refresh($('join-attempts'),attempts,()=>[
    attempts.length?attempts.map(a=>h('div',{class:'line-item wrap'},h('div',{class:'row'},h('strong',{class:'wrap'},a.name||a.ip||'New system'),status(a.state)),a.detail&&muted(a.detail))):muted('No systems have tried to connect yet.')]);
  const systems=(lab?.hosts||[]).filter(x=>!x.self);
  refresh($('join-systems'),[systems,screen],()=>[
    systems.length?systems.map(item=>h('div',{class:'line-item row'},h('span',{class:'wrap'},h('strong',{},item.name),` · ${kind(item.kind)}`),
      screen==='menu-join'?btn('Remove',()=>confirmAction(`Remove ${item.name}?`,'RackHUD will stop monitoring this system. This does not uninstall anything on it.','Remove',async()=>{await api('lab/remove',{id:item.id});await pullLab();updateJoin();}), '', {'data-focus':`remove-${item.id}`,'aria-label':`Remove ${item.name}`}):null)):muted('No other systems added.')]);
  refresh($('scan-results'),scan,()=>scan?[h('h3',{},'Found on the network'),scan.running?muted('Scanning the network…'):scan.found?.length?scan.found.map(x=>h('div',{class:'line-item wrap'},`${x.name||x.ip} · ${kind(x.kind)}${x.added?' · Already added':''}`)):muted('No systems found.')]:[]);
}
function confirmAction(title,description,label,action,danger=true) {
  closeKeyboard();
  const form=h('form',{method:'dialog'},h('h2',{id:'dialog-title',class:'wrap'},title),muted(description));
  const error=h('p',{class:'inline-error wrap',role:'status'});
  const cancel=h('button',{autofocus:true,value:'cancel'},'Cancel');
  const accept=btn(label,async()=>{
    accept.disabled=cancel.disabled=true;error.textContent='';
    try{await action();dialog.close();}
    catch(e){error.textContent=e.message;}
    finally{accept.disabled=cancel.disabled=false;}
  },danger?'danger':'primary');
  form.append(error,h('div',{class:'row'},cancel,accept));
  dialog.replaceChildren(form);dialog.showModal();cancel.focus();
}
function panelArea(full){
  const live=h('div',{id:'panel-live'});
  const firmware=h('div',{class:'stack',id:'firmware-options'});
  const side=h('div',{class:'stack',id:'panel-side'});
  const pick=async(value)=>{try{await api('panel/side',{side:value});toast('');await pollState();}catch(error){toast(error.message);}};
  let catalog=null, fetching=false, flashing=false;
  const flash=(item)=>confirmAction('Install firmware?',`Install ${item.name} on the small screen? Keep both devices powered and connected.`,`Install firmware`,async()=>{
    await api('panel/flash',{firmware:item.id});
    toast('Firmware installation started.','neutral');
    await pollState();
  },false);
  async function list(){
    if(fetching)return;fetching=true;
    try{const answer=await api('panel');catalog=answer.firmwares||[];panelUpdate?.(state.panel);}
    catch(error){toast(error.message);}
    finally{fetching=false;}
  }
  panelUpdate=(panel)=>{
    if(flashing&&!panel.busy)toast('');
    flashing=Boolean(panel.busy);
    refresh(live,panel,()=>panelStatus(panel));
    refresh(side,[panel.side,Boolean(panel.firmware)],()=>sideChoice(panel,pick));
    refresh(firmware,[panel.connected,panel.firmware,Boolean(panel.busy),catalog],()=>{
      if(full) return catalog ? (catalog.length ? catalog.map(x=>h('div',{class:'line-item stack'},h('div',{class:'row'},h('strong',{class:'wrap'},`${x.name} · ${x.version}`),btn('Install',()=>flash(x),'',{disabled:!panel.connected||Boolean(panel.busy),'data-focus':`install-${x.id}`})),x.about&&muted(x.about))) : muted('No firmware is available.')) : btn('Load firmware list',list);
      if(panel.connected&&!panel.firmware&&!panel.busy)return btn('Install firmware',async()=>{
        if(!catalog)await list();const candidate=catalog?.find(x=>x.id==='status')||catalog?.[0];
        if(candidate)flash(candidate);else if(catalog)toast('No bundled firmware is available.');
      },'',{'data-focus':'install-bundled'});
      return [];
    });
  };
  panelUpdate(state.panel);if(full)list();
  return h('div',{class:'stack'},live,...(full?[side,firmware]:[firmware,side]));
}
function setting(page){subpage=page;paint(true);}
function settings(){
  const entries=[['join','Add or remove systems'],['display','What this screen shows'],['panel','Small screen'],['network','Network and region'],['update','Software update'],['admin','Full monitoring app'],['about','About']];
  const unfinished=state.phase==='setup';
  if(unfinished)subpage='';
  const sidebar=rail('RackHUD menu',subpage?btn('Back to menu',()=>setting(''),'quiet'):muted(unfinished?'Setup is not finished.':'Settings for this Pi.'));
  if(!subpage&&!unfinished&&state.factory)sidebar.append(h('a',{class:'button bench',href:'/factory.html'},'Bench',icon('arrow')));
  const work=h('section',{class:'work'});
  main.replaceChildren(h('div',{class:'settings'},sidebar,work));
  const put=(label,action)=>{const b=label?primary(label,action):null;footer(null,b);return b;};
  if(!subpage){
    const option=(label,action)=>btn([h('span',{},label),icon('arrow')],action);
    const power=[
      option('Restart',()=>confirmAction('Restart this Pi?','Monitoring on RackHUD will be interrupted for about half a minute.','Restart',async()=>{await api('power',{action:'reboot'});saveRestart({at:now(),offline:false,confirmed:true,setup:state.phase==='setup'});hideMenu();})),
      option('Shut down',()=>confirmAction('Shut down this Pi?','Once it has shut down, turn its power off and back on to start it again.','Shut down',async()=>{await api('power',{action:'poweroff'});put();main.replaceChildren(standby('Shutting down','Wait for the Pi to finish before disconnecting power.'));screen='poweroff';}))];
    if(unfinished){
      work.append(intro('On this Pi','Menu','Close the menu to continue setup.'),h('div',{class:'join-layout'},h('div',{class:'menu-grid'},power),h('div',{class:'qr-card'},h('strong',{},'Setup guide'),qr(guide,'Scan to open the HyprMini setup guide'),muted('hyprmini.com/rackhud/start'))));put();return;
    }
    work.append(intro('On this Pi','Menu'),h('div',{class:'menu-grid'},
      entries.map(([key,label])=>option(label,()=>setting(key))),
      option('Exit to desktop',async()=>{try{await api('kiosk',{action:'exit'});toast('Desktop requested.','ok');}catch(e){toast(e.message);}}),
      power));put();return;
  }
  if(subpage==='join'){work.append(intro('Systems','Add or remove systems','Paste the command on each system you want to monitor.'),joinArea(false));put();updateJoin();return;}
  if(subpage==='display'){
    let choice=state.display.mode;
    const page=displayForm(state.display,true);page.node.hidden=choice!=='url';
    const options=modeChoices(choice,value=>{choice=value;page.node.hidden=value!=='url';});
    work.append(intro('Display','What this screen shows'),h('div',{class:'stack'},options,page.node));
    bindPrimary(page.node,put('Save',async()=>{if(!choice)throw new Error('Choose what this screen should show.');if(choice==='url')await page.save();else await api('display',{mode:choice});selected=choice;await pollState();hideMenu();}));return;
  }
  if(subpage==='panel'){work.append(intro('Hardware','Small screen'),panelArea(true),knobInfo());put();return;}
  if(subpage==='network'){
    const network=networkForm(pollState,toast,true);netUpdate=network.update;netUpdate(state);
    work.append(intro('System','Network and region'),h('div',{class:'stack'},network.node,h('h2',{},'Region and SSH')));
    renderRegion(work,()=>put('Save region',async()=>{await regionAction();await pollState();toast('Region settings saved.','ok');}));return;
  }
  if(subpage==='update'){
    work.append(intro('System','Software update'),h('div',{id:'update-state',class:'stack'},status('working','Checking for updates')));put();checkUpdates();return;
  }
  if(subpage==='admin'){
    const box=h('div',{class:'stack'},muted('Loading the monitoring app address…'));
    async function load(){
      try{
        const data=await api('lab/admin');const url=safeUrl(data.url);
        const password=h('code',{class:'secret'},'Hidden');let revealed=false;
        const reveal=btn('Reveal password',()=>{revealed=!revealed;password.textContent=revealed?(data.password||'Not available'):'Hidden';reveal.textContent=revealed?'Hide password':'Reveal password';});
        const localAddress=url && ['127.0.0.1','localhost','[::1]'].includes(url.hostname);
        box.replaceChildren(localAddress?muted('This address works only on this Pi. Use Exit to desktop to open a browser.'):muted('Open this address on another device on your network.'),summary([['Address',url?h('code',{class:'wrap'},url.href):'Not available'],['User',data.user],['Password',password]]),reveal);
      }catch(error){box.replaceChildren(h('div',{class:'callout bad'},error.message),btn('Try again',load));}
    }
    work.append(intro('Monitoring','Full monitoring app'),box);put();load();return;
  }
  work.append(intro('System','About RackHUD'),h('div',{class:'join-layout'},summary([['Version',state.version],['Model',state.device.model],['Operating system',state.device.os],['Address',state.net.ip||'Not connected'],['Hostname',state.device.hostname]]),h('div',{class:'qr-card'},h('strong',{},'Setup guide'),qr(guide,'Scan to open the HyprMini setup guide'),muted('hyprmini.com/rackhud/start'))),muted('Monitoring uses Pulse. Fonts: Archivo and JetBrains Mono.','credits'));put();
}
function standby(title,description,extra=null){return h('div',{class:'standby'},h('p',{class:'eyebrow'},'RackHUD'),h('h1',{id:'screen-title',tabindex:'-1',class:'wrap'},title),h('p',{class:'wrap'},description),extra);}
function lan(){
  const body=h('div',{class:'lan-shell'});
  if(!state){
    const input=textInput('access-code',{maxlength:4,autocomplete:'off',autocapitalize:'characters',placeholder:'Code'});
    const error=h('p',{class:'inline-error',role:'status'});
    const form=h('form',{class:'lan-code stack',on:{submit:event=>{event.preventDefault();const code=input.value.trim().toUpperCase();if(!/^[23456789ABCDEFGHJKMNPQRSTVWXYZ]{4}$/.test(code)){error.textContent='Enter the four-character code shown on RackHUD.';input.focus();return;}location.assign(`/?c=${encodeURIComponent(code)}`);}}},intro('Local access','Enter the RackHUD code','It is on the RackHUD screen, under Add your systems. From the menu, choose Add or remove systems.'),h('label',{for:input.id},'Access code'),input,h('button',{class:'primary',type:'submit'},'Connect'),error);
    if(new URLSearchParams(location.search).has('c'))error.textContent='That code did not work. Check the screen for the current code.';
    body.append(form);
  } else {
    const tabs=[['join','Add systems'],['status','Status'],['page','Page URL']];
    body.append(h('nav',{class:'lan-nav','aria-label':'RackHUD'},tabs.map(([key,label])=>btn(label,()=>{host=null;lanTab=key;paint(true);},'',{'aria-pressed':String(lanTab===key)}))));
    const connection=h('p',{id:'lan-notice',class:'note wrap bad',role:'status'});
    if(host) body.append(btn('Back to status',()=>{host=null;lanTab='status';paint(true);},'quiet'),h('div',{id:'lab-view'}));
    else if(lanTab==='join')body.append(intro('Local network','Add your systems','Copy one command per system, then paste it into that system’s terminal.'),joinArea(true));
    else if(lanTab==='status')body.append(h('div',{id:'lab-view'}));
    else {
      const form=displayForm(state.display,false);
      const save=btn('Save page',async()=>{save.disabled=true;connection.textContent='';try{await form.save();connection.className='note wrap ok';connection.textContent='Page settings saved.';await pollState();}catch(error){connection.className='note wrap bad';connection.textContent=error.message;}finally{save.disabled=false;}},'primary');
      body.append(intro('Display','Choose a page','RackHUD will keep this page open on its screen.'),form.node,h('div',{class:'row'},save));bindPrimary(form.node,save);
    }
    connection.id='notification';body.append(connection);
  }
  main.replaceChildren(body);updateJoin();updateLab();
}
function updateLab(){
  const target=$('lab-view');if(!target)return;
  const stale=Boolean(lab && (labProblem||problem||!Number.isFinite(lab.at)||now()/1000-lab.at>35));
  const {at,...readings}=lab||{};
  refresh(target,[host,readings,stale],()=>host?details(lab,host,stale):dashboard(lab,{stale,local:state.local,open:id=>{host=id;paint(true);},add:()=>{if(state.local){subpage='join';location.hash='menu';paint(true);}else{lanTab='join';paint(true);}}}));
}
// The Pi never refreshes its package list by itself, so opening the page does.
async function checkUpdates(){
  const token=generation;
  try{await api('update/check',{});}catch{/* Already checking or installing: the page shows which. */}
  if(token===generation)await secondary();
}
function paint(focus=false){
  const next=viewKey();
  if(next===screen && !focus)return;
  if(screen==='poweroff')return;
  generation++;
  closeKeyboard();screen=next;notice='';panelUpdate=null;netUpdate=null;
  document.body.classList.toggle('local',state?.local===true||!state&&!codeError);
  document.body.classList.toggle('lan',state?.local===false||codeError);
  bottom.hidden=true;header();
  if(screen.startsWith('setup-'))wizard();
  else if(screen.startsWith('menu-'))settings();
  else if(screen==='code'||screen.startsWith('lan-'))lan();
  else if(screen==='loading')main.replaceChildren(standby('Connecting to the Pi','Waiting for the setup service.'));
  else if(screen==='restart')main.replaceChildren(standby('Restarting the Pi','This usually takes about half a minute. Keep it powered on.',status('working','Waiting for RackHUD to come back')));
  else if(screen==='holding') {
    const url=safeUrl(state.display.url);
    main.replaceChildren(standby(url?`Waiting for ${url.host}`:'Waiting for a page address',url?'RackHUD will open the page when it can reach it.':'Choose a page address from the menu.',h('div',{class:'stack'},h('code',{class:'mono wrap'},url?.href),h('p',{id:'hold-result',class:'wrap',role:'status'}))));
  } else if(screen==='desktop')main.replaceChildren(standby('Desktop selected','RackHUD is set to use the Raspberry Pi OS desktop.',h('div',{class:'row'},btn('Exit to desktop',async()=>{try{await api('kiosk',{action:'exit'});}catch(error){$('desktop-error').textContent=error.message;}},'primary'),h('p',{id:'desktop-error',class:'bad',role:'status'}))));
  else {
    main.replaceChildren(h('div',{id:'lab-view',class:host?'work':'lab-view'}));updateLab();
    if(host)footer(btn('Back to overview',()=>{host=null;paint(true);},'quiet'),null);
  }
  if(focus)focusTitle();
  queueMicrotask(secondary);
}
async function pollState(){
  if(refreshing)return;
  refreshing=true;
  try{
    const next=await api('state');
    const previous=state;
    if(previous&&previous.version!==next.version){location.reload();return;}  // updated: load the new pages
    state=next;lastGood=now();stamp=lastGood;clockAt=Number.isFinite(state.time?.now)?state.time.now*1000:stamp;
    problem=false;codeError=false;
    if(awaitRestart){
      const age=now()-awaitRestart.at;
      if (((state.phase==='ready'||awaitRestart.setup) && ((awaitRestart.offline && age>1500)||age>32000))||(!awaitRestart.confirmed && state.phase==='setup' && age>8500)) {
        const failed=state.phase==='setup'&&!awaitRestart.setup;saveRestart(null);paint(true);if(failed)toast('The Pi did not finish setup. Try Finish again.');
      }
    }
    if(previous?.phase==='setup' && state.phase==='ready'){host=null;accountName=null;}
    if(!selected)selected=state.display?.mode;
    paint();
    netUpdate?.(state);panelUpdate?.(state.panel);
    if(!countryList&&$('countries-message'))loadCountries();
    updateClock();updateJoin();updateLab();
  } catch(error){
    if(error.status===401&&error.message==='code') {state=null;codeError=true;lab=null;joins=null;paint();}
    else {
      if(awaitRestart && !awaitRestart.offline)saveRestart({...awaitRestart,offline:true});
      problem=true;
      if(now()-lastGood>2500)updateLab();
    }
  } finally {
    if($('connection'))$('connection').hidden=!problem || Boolean(awaitRestart);
    refreshing=false;
    secondary();
  }
}
async function pullLab(){
  try{lab=await api('lab');labProblem=false;}
  catch{labProblem=true;}
  updateLab();updateJoin();
}
async function secondary(){
  if(!state||secondaryBusy||problem||awaitRestart||screen==='poweroff')return;
  secondaryBusy=true;
  const token=generation;
  try{
    const jobs=[];
    if($('lab-view')||$('join-command'))jobs.push(pullLab());
    if($('join-command')&&state.net.online) jobs.push((async()=>{
      try{
        const renew=!joins?.command || !joinedAt || now()-joinedAt>45000 || (joins?.expires && joins.expires*1000-now()<20000);
        if (renew) {const started=await api('lab/join',{});joins={...joins,...started};joinedAt=now();if(state.local) {const next=await api('state');state={...state,lan:next.lan};}}
        const next=await api('lab/join');joins={...joins,...next};notice='';
      }catch(e){notice=e.message;}
      updateJoin();
    })());
    if($('scan-results')&&scanActive) jobs.push(api('lab/scan').then(answer=>{scan=answer;scanActive=Boolean(answer.running);updateJoin();}).catch(e=>toast(e.message)));
    if(screen==='menu-update')jobs.push(api('update').then(data=>{
      if(token!==generation)return;
      refresh($('update-state'),data,()=>[
        summary([['Installed',data.current],['Available',data.available||(data.checking||data.busy?'…':data.checked?'You have the latest version':'Not checked yet')]]),data.error&&h('p',{class:'callout bad'},data.error),data.busy?status('working','Installing update'):data.checking?status('working','Checking for updates'):data.available?btn('Install update',()=>confirmAction('Install the software update?','Keep the Pi powered on until the update finishes.','Install update',async()=>{await api('update',{});await secondary();},false),'primary',{'data-focus':'install-update'}):btn('Check again',checkUpdates,'',{'data-focus':'check-update'})]);
    }).catch(e=>{if(token===generation)refresh($('update-state'),e.message,()=>h('p',{class:'callout bad'},e.message));}));
    if(screen==='holding'&&now()-holdAt>4500){
      const url=safeUrl(state.display.url);holdAt=now();
      if(url)jobs.push(api('display/test',{url:url.href}).then(data=>{
        if(token!==generation)return;
        if(data.ok||(data.cert?.trusted!==false && [401,403].includes(Number(data.status))))location.assign(url.href);
        else if($('hold-result'))$('hold-result').textContent=data.cert?.trusted===false?'Certificate not trusted. Open the menu to review it.':data.error||'The page is not reachable yet.';
      }).catch(e=>{if(token===generation&&$('hold-result'))$('hold-result').textContent=e.message;}));
    }
    await Promise.all(jobs);
  } finally{secondaryBusy=false;if(token!==generation)queueMicrotask(secondary);}
}
window.addEventListener('hashchange',()=>{if(!kioskMenu())subpage='';if(!closingHash)paint();focusTitle();});
document.addEventListener('keydown',event=>{
  if(event.key!=='Escape'||event.defaultPrevented||dialog.open)return;
  if(kioskMenu()){if(subpage)setting('');else hideMenu();}
  else if(host){host=null;paint(true);}
  else if(screen.startsWith('setup-'))back();
});
function resetCursor(){document.body.classList.remove('cursor-hidden');clearTimeout(cursorTimer);if(state?.local)cursorTimer=setTimeout(()=>document.body.classList.add('cursor-hidden'),3500);}
document.addEventListener('pointermove',event=>{if(event.pointerType==='mouse')resetCursor();},{passive:true});
document.addEventListener('pointerdown',resetCursor,{passive:true});
paint();pollState().then(resetCursor);setInterval(pollState,2000);setInterval(updateClock,1000);
