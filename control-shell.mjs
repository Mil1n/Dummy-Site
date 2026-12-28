import {mountMetrics} from './control-metrics.mjs';
import {mountInfrastructure} from './control-infrastructure.mjs';
import {mountMonitor} from './control-monitor.mjs';
import {mountIncidents} from './control-incidents.mjs';
import {mountAccount} from './control-account.mjs';

const messages={
  skip:['К содержимому','Skip to content'],language:['Язык','Language'],theme:['Тема','Theme'],
  dark:['Тёмная','Dark'],light:['Светлая','Light'],accountLink:['Кабинет ↗','Account ↗'],
  title:['Твоя инфраструктура под контролем.','Your infrastructure, under control.'],
  intro:['Локальные метрики, визуальная карта узлов, монитор доступности, журнал инцидентов и управление сеансами.','Local server metrics, node topology, availability history, incidents and session management.'],
  refresh:['Обновить сеанс','Refresh session'],
  notice:['Реальные метрики и монитор доступны только настроенному оператору. Карта содержит вручную заданные условные узлы, не проверяет адреса и не управляет серверами. В деморежиме не вводите конфиденциальную информацию: изменения остаются в текущей вкладке.','Real metrics and monitoring are available only to the configured operator. The topology contains manually entered nodes, does not probe addresses and does not control servers. Do not enter confidential data in demo mode: changes stay in this tab.'],
  back:['← Обзор MilinCloud','← MilinCloud overview'],metrics:['Сервер','Server'],infrastructure:['Карта','Topology'],
  monitor:['Мониторинг','Monitor'],incidents:['Инциденты','Incidents'],account:['Сеансы','Sessions'],
  footer:['Самонаблюдение приложения не заменяет независимый SLA-мониторинг. Проверки выполняются только для собственного сервера. Смена языка закрывает несохранённые формы деморежима.','App self-monitoring is not independent SLA monitoring. Probes target only this app. Changing language closes unsaved demo forms.'],
  connecting:['Проверка сеанса…','Checking session…'],demo:['Демо / статика','Demo / static'],
  demoNote:['Flask недоступен. Карта и инциденты демонстрационные; серверных данных и сохранения нет.','Flask unavailable. Topology and incidents are demo only; no server readings or saving.'],
  guest:['Гость','Guest'],guestNote:['Войдите через кабинет для собственных записей. Метрики доступны только оператору.','Sign in through the account page for your private records. Host metrics are operator-only.'],
  signed:['Личный кабинет','Signed in'],signedNote:['Карта и инциденты относятся только к вашему аккаунту. Метрики оператора недоступны.','Topology and incidents belong only to your account. Operator metrics unavailable.'],
  operator:['Режим оператора','Operator mode'],operatorNote:['Доступны метрики текущего хоста и история самонаблюдения.','Local host metrics and app self-monitoring history available.'],
  warning:['Раздел не смог загрузиться.','This section could not load.'],
};
const $=id=>document.getElementById(id);
let prefs={};
try{const raw=localStorage.getItem('milin');if(raw&&raw.length<4096)prefs=JSON.parse(raw)||{};}catch{}
let lang=prefs.lang==='en'?'en':'ru',theme=prefs.light===true?'light':'dark';prefs=null;
const tr=k=>messages[k][lang==='en'?1:0];
const names=['metrics','infrastructure','monitor','incidents','account'];
const mounts=[mountMetrics,mountInfrastructure,mountMonitor,mountIncidents,mountAccount];
const tabs=names.map(n=>$('cc-tab-'+n)),panels=names.map(n=>$('cc-'+n)),controllers=Array(5).fill(null);
let current=0,sessionInfo={backend:false,user:'',csrf:'',operator:false},connecting=true,sessionRevision=0;
const sessionCopy=()=>({...sessionInfo});

async function requestJson(path,{method='GET',body}={}){
  if(typeof path!=='string'||!/^\/api\/(?:session|control\/[a-z-]+(?:\/[a-z-]+)?(?:\?period=(?:1h|24h|7d))?)$/.test(path))throw Error('Invalid API path');
  if(!['GET','POST','DELETE','PATCH','PUT'].includes(method))throw Error('Invalid method');
  const url=new URL(path.slice(1),location.href);
  if(url.origin!==location.origin)throw Error('Invalid origin');
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),12000);
  try{
    const options={method,credentials:'same-origin',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer',signal:controller.signal,headers:{'Accept':'application/json'}};
    if(method!=='GET'){
      options.headers['Content-Type']='application/json';
      options.headers['X-CSRF-Token']=sessionInfo.csrf||'';
      options.body=JSON.stringify(body??{});
    }
    const response=await fetch(url,options);
    let data=null;
    try{if(response.headers.get('content-type')?.includes('application/json'))data=await response.json();}catch{}
    if(!response.ok||data===null){
      const error=Error(String(response.status));error.status=response.status;error.data=data;error.code=data?.error;throw error;
    }
    return data;
  }finally{clearTimeout(timeout);}
}
async function api(path,options){
  try{return await requestJson(path,options);}
  catch(error){
    if(error.status===401&&sessionInfo.user)void refreshSession();
    throw error;
  }
}
function context(){return {lang,getSession:sessionCopy,api,refreshSession};}
function renderSession(){
  const {backend,user,operator}=sessionInfo;
  $('cc-mode').textContent=tr(connecting?'connecting':!backend?'demo':!user?'guest':operator?'operator':'signed');
  $('cc-user').textContent=user||'—';
  $('cc-mode-info').textContent=connecting?'':tr(!backend?'demoNote':!user?'guestNote':operator?'operatorNote':'signedNote');
  $('cc-refresh').disabled=connecting;
}
async function refreshSession(){
  const revision=++sessionRevision;const before=sessionCopy();
  connecting=true;renderSession();
  let next={backend:false,user:'',csrf:'',operator:false};
  try{
    const data=await requestJson('/api/session');
    if(data&&typeof data.user==='string'&&data.user.length<=32){
      next={backend:true,user:data.user,csrf:typeof data.csrf==='string'?data.csrf:'',operator:data.operator===true&&!!data.user};
    }
  }catch{}
  if(revision!==sessionRevision)return sessionCopy();
  sessionInfo=next;connecting=false;renderSession();
  if(before.user!==next.user||before.backend!==next.backend||before.operator!==next.operator){
    destroyControllers();select(current,{route:false});
  }else if(!controllers[current])select(current,{route:false});
  return sessionCopy();
}
function renderAppearance(){
  document.documentElement.lang=lang;
  document.documentElement.classList.toggle('light',theme==='light');
  document.querySelectorAll('[data-cc]').forEach(n=>{n.textContent=tr(n.dataset.cc);});
  $('cc-lang').value=lang;$('cc-lang').setAttribute('aria-label',tr('language'));
  $('cc-theme').value=theme;$('cc-theme').setAttribute('aria-label',tr('theme'));
  renderSession();
}
function destroyControllers(){
  controllers.forEach((controller,i)=>{try{controller?.destroy?.();}catch{}controllers[i]=null;panels[i].replaceChildren();});
}
function select(index,{focus=false,route=true}={}){
  if(current!==index)try{controllers[current]?.clear?.();}catch{}
  current=index;
  tabs.forEach((tab,i)=>{tab.setAttribute('aria-selected',String(index===i));tab.tabIndex=i===index?0:-1;panels[i].hidden=i!==index;});
  if(!connecting){
    if(!controllers[index]){
      try{controllers[index]=mounts[index](panels[index],context())||{};}
      catch{panels[index].textContent=tr('warning');}
    }else controllers[index]?.update?.();
  }
  if(focus)tabs[index].focus();
  if(route)history.replaceState(null,'','#'+names[index]);
}
function fromHash(){const index=names.indexOf(location.hash.slice(1));select(index<0?0:index,{route:false});}
tabs.forEach((tab,index)=>{
  tab.addEventListener('click',()=>select(index));
  tab.addEventListener('keydown',event=>{const next={ArrowLeft:(index+4)%5,ArrowRight:(index+1)%5,Home:0,End:4};if(Object.hasOwn(next,event.key)){event.preventDefault();select(next[event.key],{focus:true});}});
});
window.addEventListener('hashchange',fromHash);
document.addEventListener('visibilitychange',()=>{if(document.hidden)controllers.forEach(controller=>{try{controller?.clear?.();}catch{}});});
window.addEventListener('pagehide',()=>controllers.forEach(controller=>{try{controller?.clear?.();}catch{}}));
$('cc-lang').addEventListener('change',()=>{lang=$('cc-lang').value==='en'?'en':'ru';destroyControllers();renderAppearance();select(current,{route:false});});
$('cc-theme').addEventListener('change',()=>{theme=$('cc-theme').value==='light'?'light':'dark';renderAppearance();});
$('cc-refresh').addEventListener('click',()=>void refreshSession());
renderAppearance();fromHash();void refreshSession();
