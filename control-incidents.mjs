/* Manual incident journal. No probes, automatic detection, telemetry or local storage. */
export const MAX_INCIDENTS=100;
export const MAX_INCIDENT_BYTES=128*1024;
export const SEVERITIES=['low','medium','high','critical'];
const FIELDS=['id','title','severity','status','start','end','notes'];
const UTC=/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const ID=/^[A-Za-z0-9_-]{1,64}$/;
export function canonicalUtc(value) {
  if(typeof value!=='string')return null;
  let normalized=value;
  if(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value))normalized=value+':00Z';
  else if(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(value))normalized=value+'Z';
  if(!UTC.test(normalized)||normalized.startsWith('0000-'))return null;
  const n=Date.parse(normalized);
  return Number.isFinite(n)&&new Date(n).toISOString().replace('.000Z','Z')===normalized?normalized:null;
}
export function normalizeIncident(raw) {
  if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).length!==FIELDS.length||FIELDS.some(k=>!Object.hasOwn(raw,k)))return null;
  if(typeof raw.id!=='string'||!ID.test(raw.id)||typeof raw.title!=='string'||!raw.title.trim()||[...raw.title].length>100||/[\x00-\x1f\x7f]/.test(raw.title)||
    typeof raw.notes!=='string'||[...raw.notes].length>800||/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(raw.notes)||!SEVERITIES.includes(raw.severity)||!['open','resolved'].includes(raw.status))return null;
  const start=canonicalUtc(raw.start),end=raw.end===null?null:canonicalUtc(raw.end);
  if(!start||start!==raw.start||raw.status==='open'&&raw.end!==null||
    raw.status==='resolved'&&(!end||end!==raw.end||end<start))return null;
  return {id:raw.id,title:raw.title.trim(),severity:raw.severity,status:raw.status,start,end,notes:raw.notes};
}
export function validateSnapshot(raw) {
  if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).length!==2||!Number.isSafeInteger(raw.revision)||raw.revision<0||
    !Array.isArray(raw.incidents)||raw.incidents.length>MAX_INCIDENTS)return null;
  const ids=new Set(),incidents=[];
  for(const entry of raw.incidents){const incident=normalizeIncident(entry);if(!incident||ids.has(incident.id))return null;ids.add(incident.id);incidents.push(incident);}
  const result={revision:raw.revision,incidents};
  return new TextEncoder().encode(JSON.stringify(result)).length<=MAX_INCIDENT_BYTES?result:null;
}
export function durationSeconds(incident) {
  if(incident?.status!=='resolved')return null;
  const start=canonicalUtc(incident.start),end=canonicalUtc(incident.end);
  if(!start||!end||end<start)return null;
  return (Date.parse(end)-Date.parse(start))/1000;
}
export function incidentSummary(incidents) {
  const resolved=incidents.filter(i=>i.status==='resolved'),open=incidents.filter(i=>i.status==='open');
  const durations=resolved.map(durationSeconds).filter(n=>n!==null);
  return {total:incidents.length,open:open.length,resolved:resolved.length,duration:durations.length?durations.reduce((a,b)=>a+b,0):null};
}
export function filterIncidents(incidents,{status='all',severity='all',sort='newest',query=''}={}) {
  const text=query.trim().toLowerCase();
  const list=incidents.filter(i=>(status==='all'||i.status===status)&&(severity==='all'||i.severity===severity)&&(!text||i.title.toLowerCase().includes(text)));
  const byTime=(a,b)=>b.start.localeCompare(a.start)||a.id.localeCompare(b.id);
  switch(sort){
    case 'oldest':return list.sort((a,b)=>a.start.localeCompare(b.start)||a.id.localeCompare(b.id));
    case 'severity':return list.sort((a,b)=>SEVERITIES.indexOf(b.severity)-SEVERITIES.indexOf(a.severity)||byTime(a,b));
    case 'duration':return list.sort((a,b)=>(durationSeconds(b)??-1)-(durationSeconds(a)??-1)||byTime(a,b));
    default:return list.sort(byTime);
  }
}
function blank(){return {id:'',title:'',severity:'medium',status:'open',start:'',end:'',notes:''};}
function newId(){try{return crypto.randomUUID();}catch{return 'manual-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,12);}}
const names={
  ru:{title:'Журнал инцидентов',intro:'Ручные записи о событиях: время, статус, важность и комментарий. Система не обнаруживает инциденты и не проверяет сервисы.',demo:'Демонстрация · только память этой вкладки. Используйте вымышленные данные. При перезагрузке или входе в аккаунт журнал очистится.',owner:'Личный журнал аккаунта. Изменения сохраняются только после явного нажатия «Сохранить».',privacy:'Не вводите пароли, ключи, IP-адреса, личные данные или иные секреты в название и комментарий.',scope:'Режим журнала',total:'Всего',open:'Открыт',resolved:'Закрыт',duration:'Записанная длительность',sum:'Сумма закрытых интервалов',durationNote:'Длительность считается между указанными вами UTC-датами. У открытых записей длительность не рассчитывается. Интервалы могут пересекаться; сумма не является временем простоя или SLA.',new:'Новый инцидент',edit:'Изменить инцидент',titleField:'Название',severity:'Важность',status:'Статус',low:'Низкая',medium:'Средняя',high:'Высокая',critical:'Критическая',start:'Начало (UTC)',end:'Окончание (UTC)',notes:'Комментарий (без секретов)',timeHelp:'Вводите время в UTC; это не автоматическое измерение. Секунды можно оставить нулевыми.',now:'Подставить текущее UTC',save:'Сохранить запись',cancel:'Отмена',list:'Записи',filterStatus:'Фильтр по статусу',filterSeverity:'Фильтр по важности',sort:'Сортировка',search:'Поиск по названию',all:'Все',newest:'Сначала новые',oldest:'Сначала старые',severitySort:'По важности',durationSort:'По записанной длительности',none:'Нет записей',noneFiltered:'Нет записей по выбранным фильтрам',editBtn:'Изменить',resolve:'Закрыть инцидент',remove:'Удалить',confirmRemove:'Удалить эту запись из журнала? Это нельзя отменить.',refresh:'Обновить журнал',loading:'Загружается личный журнал…',saving:'Сохраняется…',saved:'Запись сохранена.',deleted:'Запись удалена.',demoSaved:'Запись сохранена только в памяти вкладки.',conflict:'Журнал изменился в другой вкладке. Ваши поля не потеряны. Обновите список, проверьте изменения и повторите сохранение.',reloaded:'Журнал обновлён. Проверьте записи перед сохранением.',error:'Не удалось загрузить или сохранить журнал. Изменения не подтверждены.',invalid:'Проверьте обязательные поля, длину текста и UTC-время окончания (не раньше начала).',limit:'Максимум 100 записей или 128 КиБ на журнал. Сократите комментарии или удалите ненужные записи.',missing:'Редактируемая запись больше не существует. Отмените редактирование.',notReady:'Сначала загрузите журнал.',session:'Сессия изменена. Войдите в аккаунт снова.',noEnd:'Нет окончания',example:'Добавить вымышленный пример',exampleTitle:'Демонстрация: задержка ответа',exampleNote:'Вымышленная учебная запись. Не результат мониторинга.',day:'д',hour:'ч',minute:'мин',second:'с'},
  en:{title:'Incident journal',intro:'Manual event records: time, status, severity and notes. The system does not detect incidents or probe services.',demo:'Demo · current tab memory only. Use fictional data. Reloading or signing in clears the journal.',owner:'Private account journal. Changes are saved only after you explicitly click “Save record”.',privacy:'Do not enter passwords, keys, IP addresses, personal information or other secrets in titles or notes.',scope:'Journal mode',total:'Total',open:'Open',resolved:'Resolved',duration:'Recorded duration',sum:'Sum of resolved intervals',durationNote:'Duration is calculated between the UTC times you record. Open incidents have no recorded duration. Intervals may overlap; their sum is not downtime or SLA.',new:'New incident',edit:'Edit incident',titleField:'Title',severity:'Severity',status:'Status',low:'Low',medium:'Medium',high:'High',critical:'Critical',start:'Start (UTC)',end:'End (UTC)',notes:'Notes (no secrets)',timeHelp:'Enter UTC time; this is not automatic measurement. Seconds may be zero.',now:'Use current UTC',save:'Save record',cancel:'Cancel',list:'Records',filterStatus:'Filter by status',filterSeverity:'Filter by severity',sort:'Sort',search:'Search by title',all:'All',newest:'Newest first',oldest:'Oldest first',severitySort:'By severity',durationSort:'By recorded duration',none:'No records',noneFiltered:'No records match the filters',editBtn:'Edit',resolve:'Resolve incident',remove:'Delete',confirmRemove:'Delete this journal record? This cannot be undone.',refresh:'Reload journal',loading:'Loading your private journal…',saving:'Saving…',saved:'Record saved.',deleted:'Record deleted.',demoSaved:'Record saved only in tab memory.',conflict:'The journal changed in another tab. Your form fields are retained. Reload the list, review changes and save again.',reloaded:'Journal reloaded. Review records before saving.',error:'Could not load or save the journal. Changes were not confirmed.',invalid:'Check required fields, text length and UTC end time (not before start).',limit:'Up to 100 records or 128 KiB per journal. Shorten notes or delete unused records.',missing:'The record being edited no longer exists. Cancel editing.',notReady:'Load the journal first.',session:'Session changed. Sign in again.',noEnd:'No end recorded',example:'Add fictional example',exampleTitle:'Demo: response delay',exampleNote:'Fictional practice record. Not a monitoring result.',day:'d',hour:'h',minute:'min',second:'s'}
};
export function mountIncidents(root,ctx) {
  const d=root.ownerDocument||document;
  const lang=()=>ctx.lang==='en'?'en':'ru',t=key=>names[lang()][key];
  const el=(tag,cls,text)=>{const a=d.createElement(tag);if(cls)a.className=cls;if(text!==undefined)a.textContent=String(text);return a;};
  const btn=(label,fn,cls='ci-button')=>{const b=el('button',cls,label);b.type='button';b.addEventListener('click',fn);return b;};
  const owner=()=>{const s=ctx.getSession?.();return s?.backend&&typeof s.user==='string'&&s.user?s.user:'';};
  const key=()=>owner()?'owner:'+owner():'demo';
  let scope='',rows=[],revision=null,draft=blank(),editing=false,loading=false,saving=false,conflict=false,notice='',disposed=false,generation=0;
  let filters={status:'all',severity:'all',sort:'newest',query:''};
  const panel=el('section','ci-panel');root.replaceChildren(panel);
  const top=el('div','ci-card'),formBox=el('div','ci-card'),listBox=el('div','ci-card'),message=el('p','ci-message');
  message.setAttribute('role','status');panel.append(top,message,formBox,listBox);
  const isOwner=()=>scope.startsWith('owner:');
  const canWrite=()=>!loading&&!saving&&!conflict&&(!isOwner()||revision!==null);
  const utcNow=()=>new Date().toISOString().replace(/\.\d{3}Z$/,'Z').slice(0,-1);
  function showNotice(value){notice=value;message.textContent=value?t(value):'';}
  function duration(n){
    if(n===null)return '—';
    const day=Math.floor(n/86400),h=Math.floor(n%86400/3600),m=Math.floor(n%3600/60),s=n%60;
    return [day?day+' '+t('day'):'',h?h+' '+t('hour'):'',m?m+' '+t('minute'):'',s||!day&&!h&&!m?s+' '+t('second'):''].filter(Boolean).join(' ');
  }
  function time(value){return value?value.replace('T',' ').replace('Z',' UTC'):'—';}
  function select(options,value,onChange){
    const s=el('select');for(const [v,label] of options){const opt=el('option','',label);opt.value=v;s.append(opt);}s.value=value;s.addEventListener('change',()=>onChange(s.value));return s;
  }
  function label(text,input){const l=el('label','',text);l.append(input);return l;}
  function formFocus(){formBox.querySelector('[name=title]')?.focus({preventScroll:true});formBox.scrollIntoView({block:'start'});}
  function renderTop(){
    const stats=incidentSummary(rows),cards=el('div','ci-stats');
    for(const [label,value] of [[t('total'),stats.total],[t('open'),stats.open],[t('resolved'),stats.resolved],[t('sum'),duration(stats.duration)]]){
      const card=el('div','ci-stat');card.append(el('span','',label),el('strong','',value));cards.append(card);
    }
    const actions=el('div','ci-actions');
    const reload=btn(t('refresh'),()=>loadOwner(true));reload.disabled=loading||saving||!isOwner();actions.append(reload);
    if(!isOwner()){
      const example=btn(t('example'),()=>{
        if(rows.length>=MAX_INCIDENTS){showNotice('limit');return;}
        const end=new Date(),start=new Date(end.getTime()-15*60000);
        const exact=v=>v.toISOString().replace(/\.\d{3}Z$/,'Z');
        rows=[...rows,{id:newId(),title:t('exampleTitle'),severity:'low',status:'resolved',start:exact(start),end:exact(end),notes:t('exampleNote')}];
        showNotice('demoSaved');render();
      });actions.append(example);
    }
    top.replaceChildren(el('h3','',t('title')),el('p','ci-muted',t('intro')),el('p','ci-mode',t(isOwner()?'owner':'demo')),el('p','ci-muted',t('durationNote')),cards,actions);
  }
  function renderForm(){
    const form=el('form','ci-form');form.noValidate=true;
    const title=el('input');title.name='title';title.type='text';title.required=true;title.maxLength=100;title.value=draft.title;
    title.addEventListener('input',()=>{draft.title=title.value;});
    const severity=select(SEVERITIES.map(v=>[v,t(v)]),draft.severity,v=>draft.severity=v);
    const status=select(['open','resolved'].map(v=>[v,t(v)]),draft.status,v=>{draft.status=v;endWrap.hidden=v==='open';endInput.disabled=v==='open';});
    const start=el('input');start.type='datetime-local';start.step='1';start.name='start';start.value=draft.start;start.required=true;
    start.addEventListener('input',()=>draft.start=start.value);
    const endInput=el('input');endInput.type='datetime-local';endInput.step='1';endInput.name='end';endInput.value=draft.end;endInput.disabled=draft.status==='open';
    endInput.addEventListener('input',()=>draft.end=endInput.value);
    const timeLabel=(text,input,field)=>{
      const cell=el('div','ci-time-field');cell.append(label(text,input),btn(t('now'),()=>{input.value=utcNow();draft[field]=input.value;}));
      return cell;
    };
    const endWrap=timeLabel(t('end'),endInput,'end');endWrap.hidden=draft.status==='open';
    const fields=el('div','ci-fields');fields.append(label(t('severity'),severity),label(t('status'),status),timeLabel(t('start'),start,'start'),endWrap);
    const notes=el('textarea');notes.name='notes';notes.rows=3;notes.maxLength=800;notes.value=draft.notes;notes.addEventListener('input',()=>draft.notes=notes.value);
    const actions=el('div','ci-actions');
    const submit=el('button','ci-button ci-primary',t('save'));submit.type='submit';submit.disabled=!canWrite();
    const cancel=btn(t('cancel'),()=>{draft=blank();editing=false;showNotice('');renderForm();});
    actions.append(submit,cancel);form.append(label(t('titleField'),title),fields,el('p','ci-muted',t('timeHelp')),label(t('notes'),notes),el('p','ci-warning',t('privacy')),actions);
    form.onsubmit=event=>{
      event.preventDefault();if(!canWrite()){showNotice(conflict?'conflict':'notReady');return;}
      if(editing&&!rows.some(i=>i.id===draft.id)){showNotice('missing');return;}
      const startUtc=canonicalUtc(start.value),endUtc=draft.status==='resolved'?canonicalUtc(endInput.value):null;
      const raw={id:editing?draft.id:newId(),title:title.value.trim(),severity:draft.severity,status:draft.status,start:startUtc,end:endUtc,notes:notes.value};
      const valid=normalizeIncident(raw);
      if(!valid){showNotice('invalid');return;}
      const next=editing?rows.map(i=>i.id===draft.id?valid:i):[...rows,valid];
      void commit(next,'saved',true);
    };
    formBox.replaceChildren(el('h4','',t(editing?'edit':'new')),form);
  }
  function editRecord(row,resolve=false){
    draft={...row,start:row.start.slice(0,-1),end:row.end?row.end.slice(0,-1):''};
    editing=true;if(resolve){draft.status='resolved';draft.end='';}
    showNotice('');renderForm();formFocus();
  }
  function renderRows(){
    const records=filterIncidents(rows,filters),list=el('div','ci-records');
    if(!records.length)list.append(el('p','ci-muted',t(rows.length?'noneFiltered':'none')));
    for(const row of records){
      const card=el('article','ci-record'),head=el('div','ci-record-head'),badges=el('div','ci-badges');
      head.append(el('strong','ci-title',row.title));const severity=el('span','ci-pill ci-severity-'+row.severity,t(row.severity));
      const status=el('span','ci-pill',t(row.status));badges.append(severity,status);head.append(badges);card.append(head);
      const detail=el('dl','ci-details');
      for(const [k,v] of [['start',time(row.start)],['end',row.end?time(row.end):t('noEnd')],['duration',duration(durationSeconds(row))]]){
        const div=el('div');div.append(el('dt','',t(k)),el('dd','',v));detail.append(div);
      }
      card.append(detail);if(row.notes)card.append(el('p','ci-notes',row.notes));
      const actions=el('div','ci-actions');
      const edit=btn(t('editBtn'),()=>editRecord(row));edit.disabled=!canWrite();actions.append(edit);
      if(row.status==='open'){const close=btn(t('resolve'),()=>editRecord(row,true));close.disabled=!canWrite();actions.append(close);}
      const remove=btn(t('remove'),()=>{if(canWrite()&&window.confirm(t('confirmRemove')))void commit(rows.filter(i=>i.id!==row.id),'deleted',editing&&draft.id===row.id);});
      remove.disabled=!canWrite();actions.append(remove);card.append(actions);list.append(card);
    }
    listBox.querySelector('.ci-records')?.remove();listBox.append(list);
  }
  function renderList(){
    const fields=el('div','ci-fields'),status=select(['all','open','resolved'].map(v=>[v,t(v)]),filters.status,v=>{filters.status=v;renderRows();});
    const severity=select(['all',...SEVERITIES].map(v=>[v,t(v)]),filters.severity,v=>{filters.severity=v;renderRows();});
    const sort=select([['newest','newest'],['oldest','oldest'],['severity','severitySort'],['duration','durationSort']].map(([v,k])=>[v,t(k)]),filters.sort,v=>{filters.sort=v;renderRows();});
    const search=el('input');search.type='search';search.value=filters.query;search.maxLength=100;search.addEventListener('input',()=>{filters.query=search.value;renderRows();});
    fields.append(label(t('filterStatus'),status),label(t('filterSeverity'),severity),label(t('sort'),sort),label(t('search'),search));
    listBox.replaceChildren(el('h4','',t('list')),fields);renderRows();
  }
  function render(){if(disposed)return;renderTop();renderForm();renderList();message.textContent=notice?t(notice):'';}
  async function loadOwner(manual=false){
    if(disposed||!isOwner()||loading||saving)return;
    const gen=generation,expectedScope=scope;loading=true;showNotice('loading');render();
    try{
      const data=await ctx.api('/api/control/incidents');
      if(disposed||gen!==generation||scope!==expectedScope||key()!==scope)return;
      const validated=validateSnapshot(data);if(!validated)throw Error('Invalid snapshot');
      revision=validated.revision;rows=validated.incidents;conflict=false;showNotice(manual?'reloaded':'');
    }catch(error){if(!disposed&&gen===generation&&scope===expectedScope){showNotice(error.status===401?'session':'error');}}
    finally{if(!disposed&&gen===generation&&scope===expectedScope){loading=false;render();}}
  }
  async function commit(next,success,clearDraft){
    if(!canWrite())return;
    if(key()!==scope){update();return;}
    const snapshot=validateSnapshot({revision:revision??0,incidents:next});
    if(!snapshot){showNotice('limit');return;}
    if(!isOwner()){
      rows=snapshot.incidents;
      if(clearDraft){draft=blank();editing=false;}
      showNotice('demoSaved');render();return;
    }
    const gen=generation,expectedScope=scope;saving=true;showNotice('saving');render();
    try{
      const data=await ctx.api('/api/control/incidents',{method:'POST',body:snapshot});
      if(disposed||gen!==generation||scope!==expectedScope||key()!==scope)return;
      const validated=validateSnapshot(data);if(!validated)throw Error('Invalid snapshot');
      revision=validated.revision;rows=validated.incidents;conflict=false;
      if(clearDraft){draft=blank();editing=false;}
      showNotice(success);
    }catch(error){
      if(disposed||gen!==generation||scope!==expectedScope)return;
      if(error.status===409){conflict=true;showNotice('conflict');}
      else if(error.status===413)showNotice('limit');
      else if(error.status===400)showNotice('invalid');
      else if(error.status===401)showNotice('session');
      else showNotice('error');
    }finally{if(!disposed&&gen===generation&&scope===expectedScope){saving=false;render();}}
  }
  function update(){
    if(disposed)return;
    const next=key();
    if(next!==scope){
      generation++;scope=next;rows=[];revision=null;draft=blank();editing=false;loading=false;saving=false;conflict=false;notice='';
      filters={status:'all',severity:'all',sort:'newest',query:''};render();
      if(isOwner())void loadOwner();
    }else render();
  }
  update();
  return {update,destroy(){disposed=true;generation++;rows=[];draft=blank();revision=null;panel.remove();}};
}
