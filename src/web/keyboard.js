import { $, btn, h } from './ui.js';

export function initKeyboard(isLocal) {
  const keyboard = $('keyboard');
  let target = null;
  let shift = false;
  let symbols = false;
  let password = null;
  let touchInput = null;
  let touchTime = 0;

  function close(restore = false) {
    if (password) password.type = 'password';
    if (target) target.removeAttribute('inputmode');
    if (restore && target?.isConnected) target.focus({preventScroll:true});
    target = null;
    password = null;
    keyboard.hidden = true;
    document.body.classList.remove('keyboard-open');
  }
  function key(label, fn, extra = '', aria = null) {
    return btn(label,fn,extra,{'aria-label':aria});
  }
  function insert(text, erase = false) {
    if (!target) return;
    const end = target.selectionEnd ?? target.value.length;
    const start = target.selectionStart ?? end;
    const eraseFrom = erase && start === end ? Math.max(0, start - Array.from(target.value.slice(0,start)).at(-1)?.length || 0) : start;
    target.setRangeText(text,eraseFrom,end,'end');
    target.dispatchEvent(new Event('input',{bubbles:true}));
    target.focus({preventScroll:true});
    if (shift && !erase && !symbols) { shift = false; paint(); }
  }
  function paint() {
    const str = symbols ? ['!@#$%^&*()','[]{}<>?+_=','~`|\\;\'"'] : ['1234567890','qwertyuiop','asdfghjkl','zxcvbnm'];
    const rows = str.map(line => Array.from(shift && !symbols ? line.toUpperCase() : line).map(c=>key(c,()=>insert(c))));
    rows.at(-1).unshift(key(symbols ? 'ABC' : (shift ? 'Shift on' : 'Shift'),()=>{if(symbols) symbols=false; else shift=!shift; paint();},'key-special'));
    rows.at(-1).push(key('Delete',()=>insert('',true),'key-special','Delete character'));
    rows.push([
      key(symbols?'Letters':'Symbols',()=>{symbols=!symbols;shift=false;paint();},'key-special'),
      ...Array.from('/.:-,').map(c=>key(c,()=>insert(c))),
      key('Space',()=>insert(' '),'key-space'),
      password && key(password.type==='password'?'Show':'Hide',()=>{const n=target.selectionStart,m=target.selectionEnd;password.type=password.type==='password'?'text':'password';target.setSelectionRange(n,m);paint();target.focus({preventScroll:true});},'key-special',password.type==='password'?'Show password':'Hide password'),
      key('Done',()=>close(true),'key-special keyboard-done')
    ]);
    keyboard.replaceChildren(...rows.map(row=>h('div',{class:'keys'},row)));
  }
  function open(input) {
    if (target !== input) {
      if (password) password.type='password';
      if (target) target.removeAttribute('inputmode');
      target=input;password=input.type==='password'?input:null;shift=false;symbols=false;
    }
    input.setAttribute('inputmode','none');
    keyboard.hidden=false;
    document.body.classList.add('keyboard-open');
    paint();
    requestAnimationFrame(()=>input.closest('.field')?.scrollIntoView({block:'nearest',inline:'nearest'}));
  }
  document.addEventListener('pointerdown',(event)=>{
    if (!isLocal()) return;
    const input=event.target.closest('input[data-osk]');
    if (event.pointerType==='touch' && input) {
      touchInput=input;touchTime=performance.now();
      input.setAttribute('inputmode','none');
    }
    if (target && !input && !keyboard.contains(event.target)) close();
  });
  document.addEventListener('click',(event)=>{
    if (isLocal() && event.target===touchInput && performance.now()-touchTime<1200) open(touchInput);
    touchInput=null;
  });
  keyboard.addEventListener('pointerdown',event=>event.preventDefault());
  document.addEventListener('keydown',event=>{
    if (!target) return;
    if (event.key==='Escape' || event.key==='Tab') close(event.key==='Escape');
    if (event.key==='Escape') {event.preventDefault();event.stopImmediatePropagation();}
  },true);
  return close;
}
