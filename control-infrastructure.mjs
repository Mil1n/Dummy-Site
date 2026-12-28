/* Infrastructure Studio is a manual diagram, not a network monitor. */
const PATH='/api/control/infrastructure', MAX_NODES=24,MAX_EDGES=60,MAX_REVISION=2147483647;
const TYPES=['compute','database','storage','network','service','other'];
const STATUSES=['unknown','planned','online','degraded','offline'];
const ID=/^[A-Za-z0-9_-]{1,64}$/;
export function emptyInfrastructure(){return {revision:0,nodes:[],edges:[]};}
const fail=code=>{throw new RangeError(code);};
const sameKeys=(value,keys)=>value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).length===keys.length&&keys.every(k=>Object.hasOwn(value,k));
function labelText(value,max,required=false){
  if(typeof value!=='string'||value.length>max||/[\x00-\x1f\x7f\uD800-\uDFFF]/u.test(value))fail('invalid_text');
  const text=value.trim();
  if(required&&!text)fail('invalid_text');
  // Conservative accidental-address/credential warning; server validates again.
  if(/(?:[a-z][a-z0-9+.-]*:\/\/|www\.)|(?:\b(?:password|passwd|token|api[_ -]?key|secret|пароль|токен)\s*[:=]|-----BEGIN [^-]+PRIVATE KEY-----)/iu.test(text)||
     /(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])/u.test(text))fail('sensitive_label');
  return text;
}
function coord(value){
  if(typeof value!=='number'||!Number.isFinite(value)||value<0||value>100)fail('invalid_coordinate');
  return Math.round(value*100)/100;
}
export function validateInfrastructure(raw){
  if(!sameKeys(raw,['revision','nodes','edges']))fail('invalid_snapshot');
  if(!Number.isInteger(raw.revision)||raw.revision<0||raw.revision>MAX_REVISION)fail('invalid_revision');
  if(!Array.isArray(raw.nodes)||raw.nodes.length>MAX_NODES)fail('node_limit');
  if(!Array.isArray(raw.edges)||raw.edges.length>MAX_EDGES)fail('edge_limit');
  const known=new Set(),nodes=[];
  for(const n of raw.nodes){
    if(!sameKeys(n,['id','name','region','type','status','x','y','notes'])||typeof n.id!=='string'||!ID.test(n.id))fail('invalid_node');
    if(known.has(n.id))fail('duplicate_node');known.add(n.id);
    if(!TYPES.includes(n.type)||!STATUSES.includes(n.status))fail('invalid_kind');
    nodes.push({id:n.id,name:labelText(n.name,60,true),region:labelText(n.region,40),type:n.type,status:n.status,x:coord(n.x),y:coord(n.y),notes:labelText(n.notes,300)});
  }
  const seen=new Set(),edges=[];
  for(const e of raw.edges){
    if(!sameKeys(e,['from','to'])||e.from===e.to||!known.has(e.from)||!known.has(e.to))fail('invalid_edge_endpoint');
    const key=[e.from,e.to].sort().join('|');if(seen.has(key))fail('duplicate_edge');seen.add(key);edges.push({from:e.from,to:e.to});
  }
  const snapshot={revision:raw.revision,nodes,edges};
  if(new TextEncoder().encode(JSON.stringify(snapshot)).length>32768)fail('snapshot_too_large');
  return snapshot;
}
const L={
 title:['Студия инфраструктуры','Infrastructure Studio'],intro:['Рисуйте логическую схему вручную: узлы, условные регионы и связи. Статусы задаются вами, а не измеряются.','Draw a logical map manually: nodes, region labels and links. Statuses are assigned by you, not measured.'],
 privacy:['Используйте условные названия. Не вводите IP-адреса, URL, логины, пароли, токены или ключи. Поля не используются для подключения или проверки доступности.','Use abstract labels. Do not enter IP addresses, URLs, usernames, passwords, tokens or keys. Fields are not used to connect to or probe nodes.'],
 demo:['Демо: только память этой вкладки, без серверного сохранения.','Demo: current tab memory only, no server save.'],
 owner:['Личная схема: загрузите сохранённую версию, затем явно сохраните изменения.','Personal diagram: load the saved revision, then explicitly save changes.'],
 revision:['Ревизия','Revision'],dirty:['Есть несохранённые изменения','Unsaved changes'],clean:['Изменения сохранены','Changes saved'],
 load:['Загрузить схему','Load diagram'],save:['Сохранить схему','Save diagram'],sample:['Пример схемы','Example diagram'],
 loadFirst:['Сначала загрузите свою сохранённую схему.','Load your saved diagram first.'],
 discard:['Загрузить сохранённую схему и отбросить несохранённые изменения?','Load saved diagram and discard unsaved changes?'],
 sampleConfirm:['Заменить текущий черновик демонстрационным примером?','Replace the current draft with a demonstration?'],
 loaded:['Схема загружена.','Diagram loaded.'],saved:['Схема сохранена.','Diagram saved.'],
 conflict:['Сохранённая версия изменилась. Черновик не перезаписан. Чтобы продолжить, загрузите актуальную схему; несохранённые изменения будут отброшены только с подтверждением.','The saved revision changed. Your draft was not overwritten. Load the latest diagram to continue; unsaved changes will be discarded only after confirmation.'],
 busy:['Подождите…','Please wait…'],map:['Логическая схема','Logical diagram'],empty:['Добавьте первый узел или откройте учебный пример.','Add the first node or open an example.'],
 node:['Узел','Node'],newNode:['Новый узел','New node'],name:['Название','Name'],region:['Условный регион','Region label'],type:['Тип','Type'],status:['Ручной статус','Manual status'],notes:['Заметка (без адресов и секретов)','Note (no addresses or secrets)'],
 x:['X (0–100)','X (0–100)'],y:['Y (0–100)','Y (0–100)'],apply:['Применить узел','Apply node'],remove:['Удалить узел','Delete node'],cancel:['Отмена','Cancel'],choose:['Выбрать узел для редактирования','Select a node to edit'],
 nodes:['Узлы','Nodes'],edges:['Связи','Links'],from:['От','From'],to:['К','To'],link:['Добавить связь','Add link'],unlink:['Удалить связь','Remove link'],
 undirected:['Связи без направления. Выберите два разных узла.','Undirected links. Select two different nodes.'],
 nodeRemoved:['Узел и связанные линии удалены.','Node and associated links removed.'],linkRemoved:['Связь удалена.','Link removed.'],nodeApplied:['Узел применён к черновику.','Node applied to the draft.'],edgeAdded:['Связь добавлена.','Link added.'],
 confirmNode:['Удалить узел и его связанные линии (','Delete this node and associated links ('],confirmEdge:['Удалить эту связь?','Remove this link?'],confirmForm:['Отбросить незавершённое редактирование узла?','Discard unfinished node edits?'],
 formPending:['Сначала примените или отмените редактирование узла.','Apply or cancel node edits first.'],
 compute:['Вычисления','Compute'],database:['База данных','Database'],storage:['Хранилище','Storage'],network:['Сеть','Network'],service:['Сервис','Service'],other:['Другое','Other'],
 unknown:['Неизвестно','Unknown'],planned:['Запланировано','Planned'],online:['Работает (вручную)','Online (manual)'],degraded:['Ограничено (вручную)','Degraded (manual)'],offline:['Отключено (вручную)','Offline (manual)'],
 invalid_text:['Проверьте длину и формат текста.','Check text length and format.'],sensitive_label:['Не вводите URL, IP-адреса или секреты. Используйте условное обозначение.','Do not enter URLs, IP addresses or secrets. Use an abstract label.'],
 invalid_coordinate:['Координаты должны быть от 0 до 100.','Coordinates must be from 0 to 100.'],node_limit:['Максимум 24 узла.','Maximum 24 nodes.'],edge_limit:['Максимум 60 связей.','Maximum 60 links.'],
 duplicate_edge:['Такая связь уже существует.','This link already exists.'],invalid_edge_endpoint:['Выберите два разных существующих узла.','Select two different existing nodes.'],snapshot_too_large:['Схема превышает допустимый размер.','The diagram exceeds the allowed size.'],
 error:['Не удалось выполнить действие. Проверьте данные или обновите сессию.','Could not complete the action. Check the data or refresh your session.'],
};
const sample=()=>({revision:0,nodes:[
  {id:'demo-a',name:'Compute A',region:'Region A',type:'compute',status:'planned',x:22,y:35,notes:''},
  {id:'demo-b',name:'Data B',region:'Region B',type:'database',status:'unknown',x:73,y:35,notes:''},
  {id:'demo-c',name:'Storage C',region:'Region B',type:'storage',status:'planned',x:52,y:78,notes:''}
],edges:[{from:'demo-a',to:'demo-b'},{from:'demo-b',to:'demo-c'}]});
export function mountInfrastructure(root,ctx){
  const doc=root.ownerDocument,win=doc.defaultView,t=k=>(L[k]||L.error)[ctx.lang==='en'?1:0];
  const el=(tag,text,cls)=>{const a=doc.createElement(tag);if(text!==undefined)a.textContent=text;if(cls)a.className=cls;return a;};
  const btn=(title,fn,cls='infra-button')=>{const b=el('button',title,cls);b.type='button';b.addEventListener('click',fn);return b;};
  const label=(title,node)=>{const a=el('label',title);node.setAttribute('aria-label',title);a.append(node);return a;};
  const svg=(tag,attrs,text)=>{const a=doc.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs||{}))a.setAttribute(k,String(v));if(text!==undefined)a.textContent=text;return a;};
  const panel=el('section',undefined,'infra-studio');
  let owner=null,draft=emptyInfrastructure(),loaded=false,dirty=false,conflict=false,busy=false,disposed=false,epoch=0;
  let selected=null,form=null,baseline=null,edgeFrom='',edgeTo='',message='',error=false;
  function account(){
    try{const session=ctx.getSession?.();return session?.backend&&typeof session.user==='string'&&session.user?session.user:'';}catch{return '';}
  }
  function blankForm(){
    const n=draft.nodes.length;
    return {name:'',region:'',type:'compute',status:'unknown',x:String(18+(n%4)*22),y:String(20+(Math.floor(n/4)%4)*20),notes:''};
  }
  function setForm(node=null){
    selected=node?.id||null;
    form=node?{name:node.name,region:node.region,type:node.type,status:node.status,x:String(node.x),y:String(node.y),notes:node.notes}:blankForm();
    baseline=JSON.stringify(form);
  }
  const pending=()=>JSON.stringify(form)!==baseline;
  const writable=()=>!busy&&(!owner||loaded);
  function syncSession(){
    const current=account();
    if(current!==owner){epoch++;owner=current;draft=emptyInfrastructure();loaded=!owner;dirty=false;conflict=false;busy=false;message='';error=false;edgeFrom=edgeTo='';setForm();}
  }
  function notify(key,isError=false){message=t(key);error=isError;render();}
  function handleError(e){
    const code=e?.data?.error||e?.message;
    if(e?.status===409||code==='revision_conflict'){conflict=true;notify('conflict',true);}
    else notify(L[code]?code:'error',true);
  }
  function confirmPending(){return !pending()||win.confirm(t('confirmForm'));}
  function applyDraft(next,key){
    try{draft=validateInfrastructure(next);dirty=true;notify(key);}catch(e){handleError(e);}
  }
  async function load(){
    if(!owner||busy)return;
    if((dirty||pending())&&!win.confirm(t('discard')))return;
    const who=owner,request=++epoch;busy=true;message=t('busy');error=false;render();
    try{
      const data=await ctx.api(PATH);
      if(disposed||request!==epoch||who!==account())return;
      draft=validateInfrastructure(data);loaded=true;dirty=false;conflict=false;edgeFrom=edgeTo='';setForm();message=t('loaded');
    }catch(e){if(!disposed&&request===epoch&&who===account()){message=t('error');error=true;}}
    finally{if(!disposed&&request===epoch){busy=false;render();}}
  }
  async function save(){
    if(!owner||!loaded||!dirty||busy||conflict)return;
    if(pending()){notify('formPending',true);return;}
    const who=owner,request=++epoch;busy=true;message=t('busy');error=false;render();
    try{
      const data=await ctx.api(PATH,{method:'POST',body:validateInfrastructure(draft)});
      if(disposed||request!==epoch||who!==account())return;
      draft=validateInfrastructure(data);dirty=false;conflict=false;message=t('saved');
      setForm(draft.nodes.find(n=>n.id===selected)||null);
    }catch(e){if(!disposed&&request===epoch&&who===account()){
      if(e?.status===409||e?.data?.error==='revision_conflict'){conflict=true;message=t('conflict');}
      else message=t(L[e?.data?.error]?e.data.error:'error');
      error=true;
    }}finally{if(!disposed&&request===epoch){busy=false;render();}}
  }
  function choose(node){if(!writable()||!confirmPending())return;setForm(node);message='';error=false;render();}
  function newNode(){if(!writable()||!confirmPending())return;setForm();render();}
  function applyNode(){
    if(!writable())return;
    try{
      if(!selected&&draft.nodes.length>=MAX_NODES)fail('node_limit');
      if(!form.x.trim()||!form.y.trim())fail('invalid_coordinate');
      let id=selected;
      if(!id){do{id='node-'+(win.crypto?.randomUUID?.()||Date.now().toString(36)+'-'+Math.random().toString(36).slice(2));}while(draft.nodes.some(n=>n.id===id));}
      const node={id,...form,x:Number(form.x),y:Number(form.y)};
      const next=validateInfrastructure({...draft,nodes:selected?draft.nodes.map(n=>n.id===id?node:n):[...draft.nodes,node]});
      draft=next;dirty=true;setForm(next.nodes.find(n=>n.id===id));notify('nodeApplied');
    }catch(e){handleError(e);}
  }
  function removeNode(){
    if(!selected||!writable())return;
    const id=selected,count=draft.edges.filter(e=>e.from===id||e.to===id).length;
    if(!win.confirm(t('confirmNode')+count+')?'))return;
    const next={...draft,nodes:draft.nodes.filter(n=>n.id!==id),edges:draft.edges.filter(e=>e.from!==id&&e.to!==id)};
    try{draft=validateInfrastructure(next);dirty=true;setForm();edgeFrom=edgeTo='';notify('nodeRemoved');}catch(e){handleError(e);}
  }
  function addEdge(){
    if(!writable())return;
    applyDraft({...draft,edges:[...draft.edges,{from:edgeFrom,to:edgeTo}]},'edgeAdded');
  }
  function removeEdge(index){
    if(!writable()||!win.confirm(t('confirmEdge')))return;
    applyDraft({...draft,edges:draft.edges.filter((_,i)=>i!==index)},'linkRemoved');
  }
  function drawMap(){
    const card=el('section',undefined,'infra-card');card.append(el('h3',t('map')));
    const map=svg('svg',{viewBox:'0 0 640 360',role:'group','aria-label':t('map'),class:'infra-map'});
    const pos=n=>[35+n.x*5.7,30+n.y*3];
    for(const edge of draft.edges){
      const a=draft.nodes.find(n=>n.id===edge.from),b=draft.nodes.find(n=>n.id===edge.to);if(!a||!b)continue;
      const [x1,y1]=pos(a),[x2,y2]=pos(b);
      map.append(svg('line',{x1,y1,x2,y2,class:'infra-edge'}));
    }
    for(const node of draft.nodes){
      const [x,y]=pos(node),group=svg('g',{class:'infra-dot infra-status-'+node.status+(selected===node.id?' infra-dot-active':''),tabindex:writable()?'0':'-1',role:'button','aria-label':node.name+' · '+t(node.status)});
      group.append(svg('title',{},node.name+' · '+t(node.status)),svg('circle',{cx:x,cy:y,r:13}),svg('text',{x,y:y+27,'text-anchor':'middle'},Array.from(node.name).slice(0,14).join('')));
      group.addEventListener('click',()=>choose(node));
      group.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(node);}});
      map.append(group);
    }
    card.append(map);
    if(!draft.nodes.length)card.append(el('p',t('empty'),'infra-hint'));
    card.append(el('p',t('choose'),'infra-hint'));
    return card;
  }
  function options(values,selectedValue){
    const select=el('select');for(const v of values){const option=el('option',t(v));option.value=v;select.append(option);}select.value=selectedValue;return select;
  }
  function render(){
    if(disposed)return;syncSession();
    const status=el('p',message,'infra-status-text'+(error?' infra-error':''));status.setAttribute('role',error?'alert':'status');
    const info=el('div',undefined,'infra-actions');
    info.append(el('strong',t(owner?'owner':'demo')));if(owner&&loaded)info.append(el('small',t('revision')+': '+draft.revision+' · '+t(dirty?'dirty':'clean')));
    const bar=el('div',undefined,'infra-actions');
    const loadButton=btn(t('load'),()=>{void load();}),saveButton=btn(t('save'),()=>{void save();},'infra-button infra-primary');
    loadButton.disabled=!owner||busy;saveButton.disabled=!owner||!loaded||!dirty||busy||conflict||pending();
    loadButton.hidden=saveButton.hidden=!owner;
    const example=btn(t('sample'),()=>{
      if(!writable())return;
      if((draft.nodes.length||dirty||pending())&&!win.confirm(t('sampleConfirm')))return;
      draft={...sample(),revision:draft.revision};dirty=true;setForm();edgeFrom=edgeTo='';render();
    });
    example.disabled=!writable();
    bar.append(loadButton,saveButton,example);
    const editor=el('section',undefined,'infra-card');
    const heading=el('div',undefined,'infra-actions');heading.append(el('h3',selected?t('node')+': '+(draft.nodes.find(n=>n.id===selected)?.name||''):t('newNode')));
    const newButton=btn(t('newNode'),newNode);newButton.disabled=!writable();heading.append(newButton);editor.append(heading);
    const formEl=el('form',undefined,'infra-fields');
    const refreshSave=()=>{saveButton.disabled=!owner||!loaded||!dirty||busy||conflict||pending();};
    function inputField(key,max,type='text'){
      const input=el('input');input.type=type;input.value=form[key];input.disabled=!writable();
      if(max)input.maxLength=max;
      if(type==='number'){input.min='0';input.max='100';input.step='0.1';input.required=true;}
      if(key==='name')input.required=true;
      input.addEventListener('input',()=>{form[key]=input.value;refreshSave();});
      formEl.append(label(t(key),input));
    }
    inputField('name',60);inputField('region',40);
    for(const [key,values] of [['type',TYPES],['status',STATUSES]]){
      const select=options(values,form[key]);select.disabled=!writable();select.addEventListener('change',()=>{form[key]=select.value;refreshSave();});formEl.append(label(t(key),select));
    }
    inputField('x',null,'number');inputField('y',null,'number');inputField('notes',300);
    const formActions=el('div',undefined,'infra-actions'),apply=el('button',t('apply'),'infra-button infra-primary');apply.type='submit';apply.disabled=!writable()||(!selected&&draft.nodes.length>=MAX_NODES);
    const cancel=btn(t('cancel'),()=>{setForm(draft.nodes.find(n=>n.id===selected)||null);render();});cancel.disabled=!writable();
    const remove=btn(t('remove'),removeNode,'infra-button infra-remove');remove.disabled=!writable()||!selected;
    formActions.append(apply,cancel,remove);formEl.append(formActions);formEl.addEventListener('submit',e=>{e.preventDefault();applyNode();});editor.append(formEl);
    const nodeList=el('section',undefined,'infra-card');nodeList.append(el('h3',t('nodes')+' '+draft.nodes.length+'/'+MAX_NODES));
    for(const node of draft.nodes){
      const button=btn(node.name+' · '+t(node.type)+' · '+t(node.status),()=>choose(node));
      button.setAttribute('aria-pressed',String(selected===node.id));button.disabled=!writable();nodeList.append(button);
    }
    const edgeCard=el('section',undefined,'infra-card');edgeCard.append(el('h3',t('edges')+' '+draft.edges.length+'/'+MAX_EDGES),el('p',t('undirected'),'infra-hint'));
    const nodeIds=new Set(draft.nodes.map(n=>n.id));
    if(!nodeIds.has(edgeFrom))edgeFrom=draft.nodes[0]?.id||'';
    if(!nodeIds.has(edgeTo)||edgeTo===edgeFrom)edgeTo=draft.nodes.find(n=>n.id!==edgeFrom)?.id||'';
    const makeEdgeSelect=(key,value,onChange)=>{
      const select=el('select');for(const n of draft.nodes){const o=el('option',n.name);o.value=n.id;select.append(o);}select.value=value;select.disabled=!writable()||draft.nodes.length<2;
      select.addEventListener('change',()=>onChange(select.value));return label(t(key),select);
    };
    const edgeFields=el('div',undefined,'infra-fields');
    edgeFields.append(makeEdgeSelect('from',edgeFrom,v=>{edgeFrom=v;}),makeEdgeSelect('to',edgeTo,v=>{edgeTo=v;}));
    const add=btn(t('link'),addEdge);add.disabled=!writable()||draft.nodes.length<2||draft.edges.length>=MAX_EDGES;edgeFields.append(add);edgeCard.append(edgeFields);
    for(const [index,edge] of draft.edges.entries()){
      const line=el('div',undefined,'infra-actions');
      line.append(el('span',(draft.nodes.find(n=>n.id===edge.from)?.name||'')+' ↔ '+(draft.nodes.find(n=>n.id===edge.to)?.name||'')));
      const remove=btn(t('unlink'),()=>removeEdge(index),'infra-button infra-remove');remove.disabled=!writable();line.append(remove);edgeCard.append(line);
    }
    const columns=el('div',undefined,'infra-layout');columns.append(drawMap(),editor,nodeList,edgeCard);
    panel.replaceChildren(el('h2',t('title')),el('p',t('intro'),'infra-hint'),el('p',t('privacy'),'infra-hint'),info,bar,status,columns);
    if(owner&&!loaded)panel.insertBefore(el('p',t('loadFirst'),'infra-hint'),columns);
  }
  syncSession();root.replaceChildren(panel);render();
  return {update:render,destroy(){disposed=true;epoch++;root.replaceChildren();}};
}
