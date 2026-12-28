import { $, h, btn, icon, muted, field, select, summary, intro, api, safeUrl, refresh } from './ui.js';
import { status } from './dashboard.js';

export const modes={monitor:'Monitor my homelab',url:'A page I already have',desktop:'Just the desktop'};
export const textInput=(id,attrs={})=>h('input',{id,type:'text','data-osk':true,spellcheck:'false',autocapitalize:'off',...attrs});
export function modeChoices(selected,onPick) {
  const options=[['monitor','rack','See systems, guests, storage and alerts.'],['url','page','Keep a dashboard or other web page on screen.'],['desktop','desktop','Use Raspberry Pi OS without a full-screen app.']];
  const buttons=options.map(([value,symbol,description])=>btn([icon(symbol),h('span',{},h('b',{},modes[value]),h('small',{},description)),icon('arrow')],()=>{
    buttons.forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.value===value)));
    onPick(value);
  },'choice',{'aria-pressed':String(selected===value),'data-value':value}));
  return h('div',{class:'choices'},buttons);
}
export function loginForm(saved) {
  const name=textInput('login-name',{autocomplete:'off',value:saved||'',maxlength:32});
  const password=textInput('login-password',{type:'password',autocomplete:'new-password'});
  const repeat=textInput('login-repeat',{type:'password',autocomplete:'new-password'});
  const message=h('p',{class:'inline-error form-note',id:'account-error',role:'status'});
  for(const n of [name,password,repeat])n.addEventListener('input',()=>{
    if(n.hasAttribute('aria-invalid')) {n.removeAttribute('aria-invalid');n.removeAttribute('aria-describedby');message.textContent='';}
  });
  const fields=h('div',{class:'fields'},h('div',{class:'triple'},field('Username',name),field('Password',password),field('Repeat password',repeat)),message,muted(saved?'Leave both password fields blank to keep the login you already entered.':'Use 8 or more characters for the password.'));
  const save=async()=>{
    [name,password,repeat].forEach(n=>{n.removeAttribute('aria-invalid');n.removeAttribute('aria-describedby');});
    message.textContent='';
    function invalid(node,error) { node.setAttribute('aria-invalid','true');node.setAttribute('aria-describedby',message.id);message.textContent=error;node.focus();return null; }
    if (!/^[a-z][a-z0-9-]{0,31}$/.test(name.value)) return invalid(name,'Start the username with a lowercase letter. Use only lowercase letters, numbers and hyphens.');
    if (saved===name.value && !password.value && !repeat.value) return saved;
    if (Array.from(password.value).length<8) return invalid(password,'Use 8 or more characters for the password.');
    if (password.value!==repeat.value) return invalid(repeat,'The passwords do not match.');
    try {await api('setup/account',{name:name.value,password:password.value});}
    catch(error){return invalid(name,error.message);}
    password.value=repeat.value='';
    return name.value;
  };
  return {fields,save};
}
export function netStatus(net) {
  return net?.online ? h('div',{class:'stack'},status('up',net.kind==='wifi'?'Wi-Fi connected':'Wired connection ready'),summary([
    ['Address',h('code',{},net.ip||'—')],['Connection',net.kind==='wifi'?(net.ssid||'Wi-Fi'):'Ethernet'],['Link speed',net.speed?`${net.speed} Mb/s`:'Not reported']
  ]),net.internet===false&&muted('The local network is connected. Internet access is not available.')) : h('div',{class:'stack'},status('warn','Not connected'),muted('Check that the network cable is plugged in, or connect to Wi-Fi.'),muted('You can continue offline. You won’t be able to add systems, reach network pages or get updates until you reconnect.'));
}
export function networkForm(updateState,report,settings=false) {
  const net=h('div',{id:'net-summary'}), result=h('div',{id:'wifi-results',class:'stack'});
  let selected=null;
  function showConnect(ssid,secure) {
    selected=ssid;scan.hidden=true;node.classList.add('wifi-busy');
    const password=textInput('wifi-password',{type:'password',autocomplete:'off'});
    const connect=btn('Connect',async()=>{
      connect.disabled=true;report('Connecting to Wi-Fi…','neutral');
      try {await api('wifi',{ssid,password:secure?password.value:''});password.value='';result.replaceChildren();selected=null;node.classList.remove('wifi-busy');await updateState();report('Wi-Fi settings saved.','ok');}
      catch(error){report(error.message,'bad');}
      finally {connect.disabled=false;}
    },'primary');
    password.addEventListener('keydown',e=>{if(e.key==='Enter')connect.click();});
    result.replaceChildren(h('div',{class:'stack'},secure ? h('div',{class:'row'},field(`Password for ${ssid}`,password)) : muted(`Connect to ${ssid}? This network has no password.`),h('div',{class:'row'},btn('Back to networks',()=>scan.click()),connect)));
    (secure?password:connect).focus({preventScroll:true});
  }
  const scan=btn('Find Wi-Fi networks',async()=>{
    selected=null;scan.disabled=true;scan.hidden=false;report('Looking for Wi-Fi networks…','neutral');
    try {
      const reply=await api('wifi');
      const list=h('div',{class:'net-list',tabindex:'0','aria-label':'Wi-Fi networks'},reply.networks?.map(n=>btn([h('span',{class:'wrap'},n.ssid),h('span',{class:'muted'},`${n.active?'Connected · ':''}${n.secure?'Secured':'Open'} · ${n.signal}%`)],()=>showConnect(n.ssid,n.secure),'list-button')));
      result.replaceChildren(!reply.available?muted('Wi-Fi is not available on this Pi.'):reply.networks?.length?list:muted('No Wi-Fi networks found. Try scanning again.'));
      node.classList.add('wifi-busy');report('');
    } catch(error){report(error.message,'bad');}
    finally {scan.disabled=false;}
  });
  const update=(state)=>{
    const n=state.net;
    refresh(net,n,()=>netStatus(n));
    scan.hidden=Boolean(selected) || Boolean(n?.online && !settings);
  };
  const node=h('div',{class:'stack'},net,scan,result);
  return {node,update};
}
export function regionForm(state,countries) {
  const choices=countries||[];
  let current=choices.find(x=>x.code===state.time.country);
  const country=select('country',[['','Choose a country'],...choices.map(x=>[x.code,x.name])],current?.code||'');
  const timezone=select('timezone',[],'');
  function populate(preferred) {
    const zones=current?.zones||[];
    timezone.replaceChildren(...(zones.length===1?[]:[h('option',{value:''},'Choose a time zone')]),...zones.map(z=>h('option',{value:z},z.replaceAll('_',' '))));
    timezone.value=zones.includes(preferred)?preferred:zones.length===1?zones[0]:'';
  }
  populate(state.time.tz);
  country.addEventListener('change',()=>{current=choices.find(x=>x.code===country.value);populate('');});
  let ssh=Boolean(state.ssh.enabled);
  const off=btn('Off',()=>setSsh(false),'',{'aria-pressed':String(!ssh)});
  const on=btn('On',()=>setSsh(true),'',{'aria-pressed':String(ssh)});
  function setSsh(value){ssh=value;off.setAttribute('aria-pressed',String(!ssh));on.setAttribute('aria-pressed',String(ssh));}
  return {node:h('div',{class:'fields'},h('div',{class:'split'},field('Country',country),field('Time zone',timezone)),
    h('div',{class:'field'},h('h3',{id:'ssh-label'},'SSH'),muted('SSH lets you open a terminal on this Pi from another computer.'),h('div',{class:'segmented',role:'group','aria-labelledby':'ssh-label'},off,on))),
    save:()=>{
      if (!country.value || !timezone.value) {(!country.value?country:timezone).focus();throw new Error('Choose a country and time zone.');}
      return api('system',{country:country.value,timezone:timezone.value,ssh});
    }};
}
export function displayForm(display,local) {
  const address=textInput('page-url',{autocomplete:'url',placeholder:'https://example.com/dashboard',value:display.url||''});
  // Text inputs retain selection ranges for the local keyboard.
  const idle=textInput('idle-return',{value:display.idle_return??60});
  const zoom=select('page-zoom',[.5,.67,.75,.8,.9,1,1.1,1.25,1.5,1.75,2,...(![.5,.67,.75,.8,.9,1,1.1,1.25,1.5,1.75,2].includes(display.zoom)&&display.zoom?[display.zoom]:[])].sort((a,b)=>a-b).map(n=>[n,`${Math.round(n*100)}%`]),display.zoom??1);
  const result=h('div',{id:'page-result','aria-live':'polite'});
  const errorText=(message)=>h('p',{class:'callout bad'},message);
  const normalized=()=>safeUrl(address.value.trim());
  const test=btn('Test',async()=>{
    const url=normalized();
    if(!url) {result.replaceChildren(errorText('Enter a full http:// or https:// address.'));address.focus();return;}
    test.disabled=true;result.replaceChildren(h('p',{class:'callout muted'},'Checking the address from the Pi…'));
    const requested=address.value;
    try {
      const data=await api('display/test',{url:url.href});
      if(address.value!==requested) return;
      const cert=data.cert;
      if(cert?.trusted===false && !data.ok) {
        const trust=local && cert.sha256 ? btn('Trust this certificate',async()=>{
          try {await api('display/trust',{url:url.href,sha256:cert.sha256});if(address.value===requested)result.replaceChildren(h('p',{class:'callout ok'},'Certificate trusted for this address. Test it again to check the page.'));}
          catch(error){result.replaceChildren(errorText(error.message));}
        }) : null;
        result.replaceChildren(h('div',{class:'callout cert-result'},h('div',{class:'stack'},status('warn','Certificate not trusted'),muted('Verify this fingerprint before trusting it.'),cert.subject&&muted(cert.subject),h('code',{class:'wrap'},cert.sha256||'Fingerprint not available')),trust||(!local&&muted('Certificates can be trusted only on the RackHUD screen.'))));
      } else if ([401,403].includes(Number(data.status)) || /login|sign.in|log.in/i.test(String(data.title||'')+' '+String(data.final_url||'').split('?')[0])) {
        result.replaceChildren(h('div',{class:'callout stack'},status('warn','Sign-in likely'),muted('Open the page on RackHUD to sign in.')));
      } else if (data.ok) result.replaceChildren(h('div',{class:'callout stack'},status('up','Reachable'),data.title&&muted(data.title)));
      else result.replaceChildren(h('div',{class:'callout stack'},status('down','Not reachable'),muted(data.error||`The page did not respond${data.status?` (HTTP ${data.status})`:''}.`)));
    } catch(error) {if(address.value===requested)result.replaceChildren(errorText(error.message));}
    finally {test.disabled=false;}
  });
  address.addEventListener('input',()=>result.replaceChildren());
  address.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();test.click();}});
  return {node:h('div',{class:'fields page-fields'},h('div',{class:'page-options'},h('div',{class:'field'},h('label',{for:address.id},'Page address'),h('div',{class:'row'},address,test)),
      field('Idle return (seconds)',idle),field('Zoom',zoom)),h('p',{class:'muted'},'After this many idle seconds, RackHUD returns to the page.'),result),
    save:()=>{
      const url=normalized();
      if(!url) {address.focus();throw new Error('Enter a full http:// or https:// address.');}
      if(!/^\d+$/.test(idle.value.trim()) || !Number.isSafeInteger(Number(idle.value))) {idle.focus();throw new Error('Enter a whole number of seconds.');}
      return api('display',{mode:'url',url:url.href,idle_return:Number(idle.value),zoom:Number(zoom.value)});
    }};
}
export function panelStatus(panel) {
  if (panel.busy) return h('div',{class:'stack'},status('working',`Installing firmware · ${panel.busy.percent ?? 0}%`),h('progress',{max:100,value:panel.busy.percent??0,'aria-label':'Firmware installation progress'}),muted('Keep the Pi and the small screen connected.'));
  return h('div',{class:'stack'},panel.firmware ? status('up','Small screen connected') : panel.connected ? status('warn','Small screen is not answering') : status('unknown','No small screen detected'),
    panel.firmware ? muted(`Firmware: ${panel.firmware}${panel.version?` · ${panel.version}`:''}`) : panel.connected ? muted('Install the bundled firmware if the small screen is connected by USB.') : muted('You can continue without it. Units powered over USB-C have no data cable to the small screen.'),
    panel.error&&h('p',{class:'callout bad'},panel.error));
}
export function sideChoice(panel,onPick) {
  const side=(value,label)=>btn([h('span',{class:`side-art ${value}`,'aria-hidden':'true'},h('i'),h('i')),label],()=>onPick(value),'choice side',{'aria-pressed':String(panel.side===value),'data-focus':`side-${value}`});
  return [h('h3',{},'Facing the front, which side is the Pi on?'),h('div',{class:'side-choices'},side('left','Pi on the left'),side('right','Pi on the right')),
    muted(panel.firmware?'The small screen turns the right way up when you choose.':'If the small screen is upside down, hold the knob and K0 together for 2 seconds.')];
}
export function knobInfo() {
  return h('div',{class:'panel-controls'},
    h('div',{class:'knob-info'},icon('knob'),h('div',{},h('h3',{},'Knob'),muted('Turn to change pages. Press to open a list. Hold to open the menu here.'))),
    h('div',{class:'knob-info'},icon('page'),h('div',{},h('h3',{},'K0 key'),muted('Hold K0 to show the setup QR code on the small screen.'))));
}
