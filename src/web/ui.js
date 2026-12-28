const SVG = 'http://www.w3.org/2000/svg';
export const $ = (id) => document.getElementById(id);
export function h(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key === 'class') node.className = value;
    else if (key === 'on') for (const [type, handler] of Object.entries(value)) node.addEventListener(type, handler);
    else if (value === true) node.setAttribute(key, '');
    else if (value !== false && value != null) node.setAttribute(key, String(value));
  }
  node.append(...children.flat(Infinity).filter(x => x != null && x !== false).map(x => x instanceof Node ? x : document.createTextNode(String(x))));
  return node;
}
export function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}
export const icon = (name) => svg('svg', {class:'icon', 'aria-hidden':'true'}, svg('use', {href:`/icons.svg#${name}`}));
export const btn = (label, fn, cls = '', props = {}) => h('button', {type:'button', class:cls, on:{click:fn}, ...props}, label);
export const muted = (text, cls = '') => h('p',{class:`muted wrap ${cls}`},text);
export const intro = (eyebrow, title, description) => h('div',{class:'intro'},h('p',{class:'eyebrow'},eyebrow),h('h1',{id:'screen-title',tabindex:'-1'},title),description && muted(description));
export const field = (label, input) => h('div',{class:'field'},h('label',{for:input.id},label),input);
export function select(id, options, value) {
  const node = h('select',{id},options.map(([v,label]) => h('option',{value:v},label)));
  node.value = value;
  return node;
}
export const summary = (rows) => h('dl',{class:'summary'},rows.flatMap(([label,value])=>[h('dt',{},label),h('dd',{},value ?? '—')]));
export const qr = (text, alt) => h('img',{src:`/api/qr.svg?text=${encodeURIComponent(text)}`,alt,width:104,height:104});
export function say(text) { $('announce').textContent = text; }
export async function api(path, data) {
  let response;
  try {
    response = await fetch(`/api/${path}`,{
      cache:'no-store', signal:AbortSignal.timeout(path === 'setup/finish' ? 480000 : data !== undefined || path === 'wifi' ? 120000 : 9000),
      ...(data === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-RackHUD':'1'},body:JSON.stringify(data)})
    });
  } catch {
    throw Object.assign(new Error('RackHUD is not responding. Try again when it reconnects.'),{transport:true});
  }
  const answer = await response.json().catch(()=>null);
  if (!response.ok || answer == null || (data !== undefined && answer.ok === false && path !== 'display/test')) {
    throw Object.assign(new Error(typeof answer?.error === 'string' ? answer.error : 'RackHUD could not complete this request.'),{status:response.status});
  }
  return answer;
}
export function refresh(node, value, build) {
  if (!node) return;
  const key = JSON.stringify(value);
  if (node.dataset.renderKey === key) return;
  node.dataset.renderKey = key;
  const previous = node.querySelectorAll('[data-scroll]');
  const scrolls = [...previous].map(x => x.scrollTop);
  const active = node.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
  const ownScroll = node.scrollTop;
  node.replaceChildren(...[build()].flat(Infinity).filter(Boolean));
  node.scrollTop = ownScroll;
  node.querySelectorAll('[data-scroll]').forEach((x,i)=>{ x.scrollTop = scrolls[i] || 0; });
  if (active) [...node.querySelectorAll('[data-focus]')].find(x => x.dataset.focus === active)?.focus({preventScroll:true});
}
export function copyText(text) {
  const box = h('textarea',{class:'clipboard',readonly:true,tabindex:'-1'});
  const active = document.activeElement;
  box.value = text;
  document.body.append(box);
  box.select();
  let copied = false;
  try { copied = document.execCommand('copy'); }
  catch { /* Clipboard API fallback below. */ }
  finally { box.remove(); active?.focus({preventScroll:true}); }
  if (copied) return Promise.resolve();
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  return Promise.reject(new Error('Select and copy the command manually.'));
}
export function safeUrl(value) {
  try { const url = new URL(value); if (['http:','https:'].includes(url.protocol) && !url.username && !url.password) return url; }
  catch { /* Invalid or non-HTTP address. */ }
  return null;
}
