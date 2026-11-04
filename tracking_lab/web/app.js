'use strict';
const el = id => document.getElementById(id);
const byKind = {assignment:'Назначение',impression:'Показ',click:'Клик',order:'Заказ'};
const arms = {control:'Контроль',treatment:'Тест'};
let profiles, visit, observer, selected;
let auditRequest = 0;

async function request(url, body) {
  const options = body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {};
  let response;
  try { response = await fetch(url, options); }
  catch { response = await fetch(url, options); } // Same idempotency key after a lost response.
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Ошибка запроса');
  return data;
}
function reportError(error) { el('status').textContent = error.message; }
function table(id, headers, rows) {
  const node = document.createElement('table');
  const head = node.createTHead().insertRow();
  for (const label of headers) {
    const cell = document.createElement('th'); cell.scope='col'; cell.textContent=label; head.appendChild(cell);
  }
  const body = node.createTBody();
  for (const {values,issue} of rows) {
    const tr = body.insertRow();
    if (issue) tr.className='issue';
    for (const value of values) tr.insertCell().textContent=value;
  }
  if (!rows.length) {
    const cell = body.insertRow().insertCell(); cell.colSpan=headers.length; cell.textContent='Пока нет событий';
  }
  el(id).replaceChildren(node);
}
async function audit() {
  const revision = ++auditRequest;
  const data = await request('/api/audit?run='+el('run').value);
  if (revision!==auditRequest) return;
  table('groups',['Вариант','Назначены','Покупатели','Покупатели по эталону','Дозрели','Покупка за 7 дней'],
    data.groups.map(r=>({values:[arms[r.variant],r.assigned,r.buyers,r.source_buyers,r.mature,r.mature ? (100*r.mature_buyers/r.mature).toFixed(1)+'%' : 'Окно открыто']})));
  table('quality',['Событие','Эталон','Доставки','Уникальные','Потери','Лишние копии'],
    data.by_kind.map(r=>({issue:r.missing||r.extra,values:[byKind[r.kind],r.emitted,r.delivered,r.unique_received,r.missing,r.extra]})));
  table('trace',['UTC','Профиль','Вариант','Событие','Товар','Доставки','Ключ'],
    data.events.map(r=>({issue:r.copies!==1,values:[new Date(r.at_ms).toISOString(),r.visitor,arms[r.variant],byKind[r.kind],r.item,r.copies,r.event_id]})));
}
async function enter() {
  observer?.disconnect();
  const current = {visitor:profiles[el('profile').value]};
  visit=current; selected=null;
  el('block').hidden=true; el('selection').hidden=true; el('common').disabled=true;
  const assigned=await request('/api/entry',{visitor:current.visitor});
  if (visit!==current) return;
  el('identity').textContent='Профиль '+current.visitor+' · '+arms[assigned.variant];
  el('status').textContent='Назначение закреплено за профилем';
  el('common').disabled=false; el('run').value='manual';
  if (assigned.variant==='treatment') {
    el('block').hidden=false;
    for (const button of el('block').querySelectorAll('button')) button.disabled=true;
    observer=new IntersectionObserver(entries=>{
      if (!entries.some(e=>e.isIntersecting && e.intersectionRatio>=0.5) || visit!==current) return;
      observer.disconnect();
      const fault=el('drop').checked?'drop':'none';
      el('drop').checked=false;
      request('/api/event',{visitor:current.visitor,kind:'impression',item:'lamp-0',token:crypto.randomUUID(),fault})
        .then(async result=>{
          if (visit!==current) return;
          current.impression=result.event_id;
          for (const button of el('block').querySelectorAll('button')) button.disabled=false;
          el('status').textContent=fault==='drop'?'Блок виден. Его показ потерян при доставке.':'Показ видимого блока записан';
          await audit();
        }).catch(reportError);
    },{threshold:[0.5]});
    observer.observe(el('block'));
  }
  await audit();
}
async function action(button,kind,item,parent) {
  const current=visit;
  button.disabled=true;
  try {
    const fault=el('duplicate').checked?'duplicate':'none';
    el('duplicate').checked=false;
    const result=await request('/api/event',{visitor:current.visitor,kind,item,parent,token:crypto.randomUUID(),fault});
    if (visit!==current) return;
    if (kind==='click') {
      selected={item,parent:result.event_id}; el('chosen').textContent='Выбран товар '+item;
      el('selection').hidden=false;
    }
    el('status').textContent=byKind[kind]+' записан'+(fault==='duplicate'?' с повторной доставкой':'');
    el('run').value='manual';
    await audit();
  } finally { button.disabled=false; }
}
for (const button of el('block').querySelectorAll('button')) {
  button.onclick=()=>action(button,'click',button.dataset.item,visit.impression).catch(reportError);
}
el('order').onclick=()=>action(el('order'),'order',selected.item,selected.parent).catch(reportError);
el('common').onclick=()=>action(el('common'),'order','mug-1',null).catch(reportError);
el('replay').onclick=async()=>{
  el('replay').disabled=true;
  try {
    await request('/api/replay',{}); el('run').value='faults';
    el('result').textContent='SQL-проверки прошли. Сравните журналы без сбоев и со сбоями.';
    await audit();
  } catch (e) {el('result').textContent=e.message;} finally {el('replay').disabled=false;}
};
el('run').onchange=()=>audit().catch(reportError);
el('profile').onchange=el('visit').onclick=()=>enter().catch(reportError);
el('visit').disabled=el('profile').disabled=el('common').disabled=true;
request('/api/profiles').then(async data=>{
  profiles=data; el('visit').disabled=el('profile').disabled=false; await enter();
}).catch(reportError);
