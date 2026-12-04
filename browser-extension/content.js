(() => {
'use strict';
const prefix = 'ROOMS:';
let active = null;
const defaultURL = 'https://';
const effectiveURL = value => /^https?:\/\/$/i.test(value.trim()) ? '' : value.trim();
const escapeField = value => value.replace(/\\/g,'\\\\').replace(/\|/g,'\\|');
const unescapeField = value => value.replace(/\\([\\|])/g,'$1');
function findLocation() {
 return [...document.querySelectorAll('input')].find(e => !e.closest('.church-locations') && e.getClientRects().length && /^(add location|location)$/i.test((e.getAttribute('aria-label') || e.placeholder || '').trim()));
}
function parse(value) {
 const m = value.match(/^ROOMS: (.*?) \| (ADDRESS|Address): (.*?) \| URL: (.*)$/);
 if (value === 'TBD') return {rooms:[],address:'',url:'',tbd:true};
 if (!m) return {rooms:[],address:value,url:''};
 try { return {rooms:[...new Set(m[1].split('; ').map(r=>['SANCTUARY N','SANCTUARY W','SANCTUARY COOL'].includes(r)?'Sanctuary':['GYM EAST','GYM WEST'].includes(r)?'Gym':r).filter(r=>CHURCH_ROOMS.includes(r)))],address:m[2]==='ADDRESS'?decodeURIComponent(m[3]):unescapeField(m[3]),url:m[2]==='ADDRESS'?decodeURIComponent(m[4]):unescapeField(m[4])}; } catch {return {rooms:[],address:value,url:''};}
}
function mount(input) {
 const panel=document.createElement('section'); panel.className='church-locations';
 const data=parse(input.value);
 const heading=document.createElement('strong'); heading.textContent='Church Event Locations'; panel.append(heading);
 const grid=document.createElement('div'); grid.className='church-room-grid'; panel.append(grid);
 const checks=CHURCH_ROOMS.map(room=>{const label=document.createElement('label');const c=document.createElement('input');c.type='checkbox';c.checked=data.rooms.includes(room);label.append(c,document.createTextNode(room));grid.append(label);return c;});
 function field(label,value,type){const l=document.createElement('label');l.className='church-field';l.textContent=label;const e=document.createElement('input');e.type=type;e.value=value;l.append(e);panel.append(l);return e;}
 const address=field('External address',data.address,'text'); const url=field('Online URL',data.url || defaultURL,'url');
 const tbdLabel=document.createElement('label'); const tbd=document.createElement('input'); tbd.type='checkbox'; tbd.checked=!!data.tbd; tbdLabel.append(tbd,document.createTextNode('Location TBD')); panel.append(tbdLabel);
 input.readOnly=true;
 const status=document.createElement('div');status.setAttribute('role','status');panel.append(status);
 function apply(){const enteredURL=effectiveURL(url.value);if(!tbd.checked && enteredURL && (!url.checkValidity() || !/^https?:\/\//i.test(url.value))){status.textContent='Enter a valid HTTP or HTTPS URL.';return;}
 const selected=CHURCH_ROOMS.filter((_,i)=>checks[i].checked);
 const value=tbd.checked?'TBD':selected.length||address.value.trim()||enteredURL ? `${prefix} ${selected.join('; ')} | Address: ${escapeField(address.value.trim())} | URL: ${escapeField(enteredURL)}` : '';
 if(input.value!==value){
 Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,value);
 input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));
 }
 status.textContent=value?'Location applied automatically.':'Select a room, enter an address or URL, or choose TBD.';
 }
 const buttons=document.createElement('div');buttons.className='church-buttons';panel.insertBefore(buttons,status);
 function refresh(){checks.forEach(c=>c.disabled=tbd.checked);address.disabled=url.disabled=tbd.checked;apply();}
 for(const [name,fn] of [['Select all',()=>{tbd.checked=false;checks.forEach(c=>c.checked=true);refresh();}],['Clear rooms',()=>{checks.forEach(c=>c.checked=false);refresh();}]]){const b=document.createElement('button');b.type='button';b.textContent=name;b.addEventListener('click',fn);buttons.append(b);}
 panel.addEventListener('input',refresh);
 tbd.addEventListener('change',()=>{if(tbd.checked){checks.forEach(c=>c.checked=false);address.value='';url.value=defaultURL;}refresh();});
 function valid(){return tbd.checked || ((checks.some(c=>c.checked)||address.value.trim()||effectiveURL(url.value)) && (!effectiveURL(url.value) || (url.checkValidity() && /^https?:\/\//i.test(url.value))));}
 function guard(e){if(!panel.isConnected)return;const button=e.target.closest?.('button,[role=button]');const save=button && /^save$/i.test((button.getAttribute('aria-label')||button.textContent||'').trim());const shortcut=e.type==='keydown' && (e.key==='Enter' && (e.ctrlKey||e.metaKey));if((save||shortcut||e.type==='submit')&&!valid()){e.preventDefault();e.stopImmediatePropagation();status.textContent='A valid location is required before saving.';status.scrollIntoView({block:'nearest'});}}
 for(const type of ['click','keydown','submit'])document.addEventListener(type,guard,true);
 // Keep editor controls outside Google's location autocomplete container.
 const anchor=input.closest('[role=combobox]') || input;
 let host=anchor;
 // Find the outer location widget, without leaving the event editor.
 for(let i=0;i<5 && host.parentElement;i++){
   const parent=host.parentElement;
   if(parent.querySelectorAll('input,textarea,[contenteditable=true]').length>1 || parent.matches('form,[role=dialog]')) break;
   host=parent;
 }
 // Prevent Google Calendar's delegated keyboard and pointer handlers from
 // treating our controls as interactions with its native location widget.
 for(const type of ['keydown','keypress','keyup','beforeinput','input','change','pointerdown','pointerup','mousedown','mouseup','click','focusin','focusout','compositionstart','compositionupdate','compositionend']){
   panel.addEventListener(type,e=>e.stopPropagation());
 }
 host.insertAdjacentElement('afterend',panel);active={input,panel,cleanup:()=>{input.readOnly=false;for(const type of ['click','keydown','submit'])document.removeEventListener(type,guard,true);}};refresh();
}
function scan(){const input=findLocation();if(active && (active.input!==input || !active.panel.isConnected)){active.cleanup();active.panel.remove();active=null;}if(input&&!active)mount(input);}
// Quick editor: require the full editor before saving. Use Google's own
// More options action so its event draft is preserved.
function buttonName(b){return (b.getAttribute('aria-label') || b.textContent || '').trim();}
function visibleButton(b){return b.getClientRects().length && !b.disabled && b.getAttribute('aria-disabled')!=='true';}
function quickEditor(target){
 const buttons='button,[role="button"]';
 for(let root=target;root && root!==document.body;root=root.parentElement){
   const candidates=[...root.querySelectorAll(buttons)].filter(visibleButton);
   const more=candidates.find(b=>/^more options$/i.test(buttonName(b)));
   const save=candidates.find(b=>/^save$/i.test(buttonName(b)));
   if(more && save)return {more,save};
 }
 return null;
}
function quickGuard(e){
 const target=e.target;
 if(!(target instanceof Element))return;
 const button=target.closest('button,[role="button"]');
 const click=e.type==='click' && button && /^save$/i.test(buttonName(button));
 const shortcut=e.type==='keydown' && e.key==='Enter' && (e.ctrlKey||e.metaKey);
 if(!click && !shortcut && e.type!=='submit')return;
 const quick=quickEditor(target);
 if(!quick || (click && button!==quick.save))return;
 e.preventDefault();e.stopImmediatePropagation();
 quick.more.click();
}
// Window capture runs before the existing full-editor document guard.
for(const type of ['click','keydown','submit'])window.addEventListener(type,quickGuard,true);
setInterval(scan,750);scan();
})();
