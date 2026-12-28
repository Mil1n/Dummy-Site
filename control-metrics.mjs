/* Operator-only, explicitly refreshed numeric overview. No background
   polling, target input, persistence, or identifying system details. */
const finite=n=>typeof n==='number'&&Number.isFinite(n);
const bytes=n=>Number.isSafeInteger(n)&&n>=0?n:null;
const ratio=(a,b)=>a!==null&&b!==null&&b>0?Math.max(0,Math.min(100,a/b*100)):null;
export function normalizeMetrics(raw){
  if(!raw||typeof raw!=='object'||!['linux-proc','unavailable'].includes(raw.scope))throw Error('metrics');
  const cpu=finite(raw.cpu_percent)&&raw.cpu_percent>=0&&raw.cpu_percent<=100?raw.cpu_percent:null;
  const total=bytes(raw.memory?.total_bytes),available=bytes(raw.memory?.available_bytes);
  const diskTotal=bytes(raw.disk?.total_bytes),diskFree=bytes(raw.disk?.free_bytes);
  const time=Number.isSafeInteger(raw.sampled_at)&&raw.sampled_at>=0&&raw.sampled_at<=8640000000000?raw.sampled_at:null;
  return {scope:raw.scope,sampled_at:time,cpu_percent:cpu,
    memory:{total_bytes:total&&total>0?total:null,available_bytes:total&&available!==null&&available<=total?available:null},
    uptime_seconds:Number.isSafeInteger(raw.uptime_seconds)&&raw.uptime_seconds>=0?raw.uptime_seconds:null,
    disk:{total_bytes:diskTotal&&diskTotal>0?diskTotal:null,free_bytes:diskTotal&&diskFree!==null&&diskFree<=diskTotal?diskFree:null}};
}
const text={
  ru:{
    title:'Ресурсы сервера',subtitle:'Только числовая сводка ресурсов по запросу оператора. Никаких команд или изменений сервера.',
    refresh:'Обновить показатели',loading:'Получаем показатели…',ready:'Снимок обновлён.',failed:'Не удалось получить показатели. Проверьте авторизацию или подключение.',
    denied:'Режим предварительного просмотра. Реальные показатели доступны только авторизованному оператору на сервере. Значения не подставляются.',
    initial:'Нажмите «Обновить показатели» для разового чтения. Автоматического опроса нет.',
    cpu:'Нагрузка CPU',cpuNote:'Разница счётчиков за короткий интервал (около 0,1 с).',memory:'Доступная память',memoryNote:'Доступно / всего по данным системы.',uptime:'Время работы системы',uptimeNote:'Значение /proc/uptime, не время работы приложения.',disk:'Свободное место',diskNote:'Свободно / ёмкость файловой системы каталога данных.',
    linux:'В Linux CPU, память и uptime берутся из /proc, видимого процессу. В контейнере это могут быть метрики узла, а не лимиты контейнера. Диск — файловая система каталога данных; пути и имена не отображаются.',
    unsupported:'На этой системе CPU, память и uptime из /proc недоступны. Если файловая система доступна, ёмкость и свободное место могут отображаться.',
    sample:'Время снимка: ',noData:'Недоступно',day:'д',hour:'ч',minute:'мин',second:'с',B:'Б',KiB:'КиБ',MiB:'МиБ',GiB:'ГиБ',TiB:'ТиБ',PiB:'ПиБ'
  },
  en:{
    title:'Server resources',subtitle:'Numeric resource summary on operator request only. No commands or server changes.',
    refresh:'Refresh metrics',loading:'Reading metrics…',ready:'Snapshot refreshed.',failed:'Unable to read metrics. Check authorization or connection.',
    denied:'Preview mode. Live values are available only to an authorized operator on the server. No simulated current values are shown.',
    initial:'Press “Refresh metrics” for a one-time read. There is no automatic polling.',
    cpu:'CPU utilization',cpuNote:'Counter difference over a brief interval (about 0.1 s).',memory:'Available memory',memoryNote:'Available / total as reported by the system.',uptime:'System uptime',uptimeNote:'Value from /proc/uptime, not application uptime.',disk:'Free disk space',diskNote:'Free / capacity of the data directory filesystem.',
    linux:'On Linux CPU, memory and uptime use /proc as seen by this process. In a container these may describe the host, not container quotas. Disk describes the filesystem containing the data directory; paths and names are not displayed.',
    unsupported:'CPU, memory and uptime from /proc are unavailable on this system. Filesystem capacity and free space may still be available.',
    sample:'Snapshot time: ',noData:'Unavailable',day:'d',hour:'h',minute:'min',second:'s',B:'B',KiB:'KiB',MiB:'MiB',GiB:'GiB',TiB:'TiB',PiB:'PiB'
  }
};
export function mountMetrics(root,ctx){
  const t=text[ctx.lang==='en'?'en':'ru'];
  const locale=ctx.lang==='en'?'en-US':'ru-RU';
  const el=(tag,caption='',cls='')=>{const node=document.createElement(tag);node.textContent=caption;node.className=cls;return node;};
  const panel=el('section','','control-metrics');
  let generation=0,busy=false,snapshot=null,identity='',destroyed=false;
  // Identity is used only in this closure to discard a stale result on account
  // switch. It is not rendered, transmitted by this module or persisted.
  function sessionKey(){
    const session=ctx.getSession?.();
    if(session?.operator!==true||!session.user)return '';
    const user=typeof session.user==='string'?session.user:session.user.id??session.user.name??session.user.username??'';
    return user?JSON.stringify([user,session.csrf??'']):'';
  }
  const header=el('div','','metrics-heading'),title=el('h3',t.title),intro=el('p',t.subtitle,'metrics-note');
  const refresh=el('button',t.refresh,'metrics-refresh');refresh.type='button';
  header.append(title,intro,refresh);
  const warning=el('p','','metrics-notice'),status=el('p','','metrics-status');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const grid=el('div','','metrics-grid');
  function tile(label,note,meter=false){
    const card=el('article','','metrics-tile'),name=el('span',label),value=el('strong','—'),description=el('p',note,'metrics-note');
    card.append(name,value);
    let progress=null;
    if(meter){progress=el('progress');progress.max=100;progress.hidden=true;progress.setAttribute('aria-label',label);card.append(progress);}
    card.append(description);grid.append(card);return {value,progress};
  }
  const cpu=tile(t.cpu,t.cpuNote,true),memory=tile(t.memory,t.memoryNote,true),
    uptime=tile(t.uptime,t.uptimeNote),disk=tile(t.disk,t.diskNote,true);
  const scope=el('p',t.linux,'metrics-note'),sample=el('p','','metrics-note');
  panel.append(header,warning,status,grid,scope,sample);root.replaceChildren(panel);
  const number=(n,max=1)=>n.toLocaleString(locale,{maximumFractionDigits:max});
  function size(value){
    if(value===null)return '—';
    let index=0,amount=value;
    while(amount>=1024&&index<5){amount/=1024;index++;}
    return number(amount,index===0?0:1)+' '+t[['B','KiB','MiB','GiB','TiB','PiB'][index]];
  }
  function duration(value){
    if(value===null)return '—';
    const days=Math.floor(value/86400),hours=Math.floor(value%86400/3600),mins=Math.floor(value%3600/60),seconds=value%60;
    return [days?days+' '+t.day:'',hours?hours+' '+t.hour:'',mins?mins+' '+t.minute:'',!days&&!hours&&!mins?seconds+' '+t.second:''].filter(Boolean).join(' ');
  }
  function present(tile,value,pct=null){
    tile.value.textContent=value;
    if(tile.progress){tile.progress.hidden=pct===null;if(pct!==null)tile.progress.value=pct;}
  }
  function render(){
    const operator=!!identity;
    warning.textContent=operator?'':t.denied;warning.hidden=operator;
    refresh.disabled=!operator||busy;
    if(!snapshot){
      for(const card of [cpu,memory,uptime,disk])present(card,'—');
      scope.textContent=t.linux;sample.textContent='';return;
    }
    const {cpu_percent,memory:m,uptime_seconds,disk:d}=snapshot;
    present(cpu,cpu_percent===null?t.noData:number(cpu_percent)+' %',cpu_percent);
    present(memory,m.available_bytes===null&&m.total_bytes===null?t.noData:size(m.available_bytes)+' / '+size(m.total_bytes),ratio(m.available_bytes,m.total_bytes));
    present(uptime,uptime_seconds===null?t.noData:duration(uptime_seconds));
    present(disk,d.free_bytes===null&&d.total_bytes===null?t.noData:size(d.free_bytes)+' / '+size(d.total_bytes),ratio(d.free_bytes,d.total_bytes));
    scope.textContent=snapshot.scope==='linux-proc'?t.linux:t.unsupported;
    sample.textContent=snapshot.sampled_at===null?'':t.sample+new Date(snapshot.sampled_at*1000).toLocaleString(locale);
  }
  function update(){
    const next=sessionKey();
    if(next!==identity){
      identity=next;generation++;busy=false;snapshot=null;
      status.textContent=identity?t.initial:'';
    }
    render();
  }
  refresh.addEventListener('click',async()=>{
    update();if(!identity||busy||destroyed)return;
    const requestedIdentity=identity,request=++generation;
    busy=true;snapshot=null;status.textContent=t.loading;render();
    try{
      // The server checks authorization before collecting. No automatic
      // session refresh or polling is started by this module.
      const raw=await ctx.api('/api/control/metrics',{method:'GET'});
      if(destroyed||request!==generation||sessionKey()!==requestedIdentity)return;
      snapshot=normalizeMetrics(raw);status.textContent=t.ready;
    }catch{
      if(!destroyed&&request===generation&&sessionKey()===requestedIdentity){
        snapshot=null;status.textContent=t.failed;
      }
    }finally{
      if(!destroyed&&request===generation){busy=false;update();}
    }
  });
  update();
  return {update,destroy(){destroyed=true;generation++;snapshot=null;root.replaceChildren();}};
}
