/* Security Center: own account only, no credential or history persistence. */
const TEXT={
  ru:{
    title:'Аккаунт и безопасность',intro:'Активные сессии принадлежат только вашему аккаунту. Срок жизни — не более 7 дней. Отображается время браузера. IP и сведения об устройствах не собираются.',
    signIn:'Войдите в аккаунт, чтобы открыть настройки безопасности.',sessions:'Активные сессии',logins:'Успешные входы',
    loginNote:'До 50 последних успешных входов с паролем. Регистрация и смена пароля не добавляются в этот журнал.',
    reload:'Обновить',created:'Создана',expires:'Истекает',current:'Текущая сессия',other:'Другая сессия',revoke:'Завершить сессию',logout:'Выйти здесь',
    askRevoke:'Завершить выбранную сессию? Вход в том браузере потребуется заново.',askLogout:'Выйти из этой сессии на текущем устройстве?',
    none:'Нет доступных записей.',loading:'Загружаю записи…',error:'Не удалось получить данные. Обновите раздел или войдите заново.',
    password:'Сменить пароль',old:'Текущий пароль',new:'Новый пароль (12–128 символов)',repeat:'Повторите новый пароль',change:'Сменить и завершить другие сессии',
    warning:'При успешной смене пароля текущая сессия обновится, все остальные будут завершены. Не используйте повторно старый пароль.',
    mismatch:'Проверьте длину паролей, совпадение новых полей и отличие нового пароля от текущего.',
    changed:'Пароль изменён, другие сессии завершены.',revoked:'Сессия завершена.',signedOut:'Вы вышли из аккаунта.',
    actionError:'Не удалось выполнить действие. Проверьте текущий пароль, вход и ограничения частоты, затем повторите позже.',
    actionBusy:'Выполняю…',unknown:'Неизвестно'
  },
  en:{
    title:'Account security',intro:'Active sessions belong only to your account. Their lifetime is at most 7 days. Times are shown in your browser’s local time. No IP addresses or device details are collected.',
    signIn:'Sign in to access security settings.',sessions:'Active sessions',logins:'Successful sign-ins',
    loginNote:'Up to 50 recent successful password logins. Registration and password changes are not added to this history.',
    reload:'Refresh',created:'Created',expires:'Expires',current:'Current session',other:'Other session',revoke:'Revoke session',logout:'Log out here',
    askRevoke:'Revoke the selected session? That browser will need to sign in again.',askLogout:'Log out of the current session on this device?',
    none:'No records available.',loading:'Loading records…',error:'Could not load data. Refresh or sign in again.',
    password:'Change password',old:'Current password',new:'New password (12–128 characters)',repeat:'Repeat new password',change:'Change and revoke other sessions',
    warning:'A successful password change rotates the current session and revokes all others. Do not reuse your old password.',
    mismatch:'Check password lengths, matching new fields and that the new password differs from the current one.',
    changed:'Password changed; other sessions revoked.',revoked:'Session revoked.',signedOut:'You are signed out.',
    actionError:'Could not complete the action. Check your password, session and rate limits, then try again later.',
    actionBusy:'Working…',unknown:'Unknown'
  }
};
const publicId=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{22}$/.test(value);
const timestamp=value=>Number.isSafeInteger(value)&&value>=0&&value<=253402300799;
function checkedSessions(value) {
  if(!Array.isArray(value)||value.length>20)throw new Error('sessions');
  const seen=new Set();
  for(const item of value){
    if(!item||!publicId(item.id)||seen.has(item.id)||!timestamp(item.created_at)||!timestamp(item.expires_at)||
      item.expires_at<=item.created_at||typeof item.current!=='boolean')throw new Error('sessions');
    seen.add(item.id);
  }
  return value;
}
function checkedLogins(value) {
  if(!Array.isArray(value)||value.length>50||value.some(item=>!item||!timestamp(item.created_at)))throw new Error('logins');
  return value;
}
export function mountAccount(root,ctx) {
  const t=TEXT[ctx.lang]||TEXT.ru,doc=root.ownerDocument||document;
  const el=(tag,cls='',text)=>{
    const node=doc.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;
  };
  const button=(text,handler,cls='control-account-button')=>{const b=el('button',cls,text);b.type='button';b.addEventListener('click',handler);return b;};
  const panel=el('section','control-account-panel');
  panel.append(el('h2','',t.title),el('p','control-account-note',t.intro));
  const status=el('p','control-account-status');status.setAttribute('role','status');
  const privateArea=el('div','control-account-private');
  const actions=el('div','control-account-actions'),refresh=button(t.reload,()=>update());actions.append(refresh);
  const sessions=el('div','control-account-list'),logins=el('div','control-account-list');
  const sessionCard=el('section','control-account-card'),loginCard=el('section','control-account-card');
  sessionCard.append(el('h3','',t.sessions),sessions);loginCard.append(el('h3','',t.logins),el('p','control-account-note',t.loginNote),logins);
  const form=el('form','control-account-card');form.autocomplete='off';
  const secret=(title)=>{const input=el('input');input.type='password';input.autocomplete='off';input.spellcheck=false;input.autocapitalize='none';input.maxLength=256;input.setAttribute('aria-label',title);return input;};
  const label=(title,node)=>{const l=el('label','control-account-field');l.append(el('span','',title),node);return l;};
  const old=secret(t.old),changed=secret(t.new),repeat=secret(t.repeat);
  const submit=el('button','control-account-button control-account-primary',t.change);submit.type='submit';
  form.append(el('h3','',t.password),el('p','control-account-note',t.warning),label(t.old,old),label(t.new,changed),label(t.repeat,repeat),submit);
  privateArea.append(actions,sessionCard,loginCard,form);
  panel.append(privateArea,status);root.append(panel);
  const sessionUser=()=>ctx.getSession?.()?.user||'';
  const sessionStamp=()=>{const s=ctx.getSession?.()||{};return String(s.user||'')+'\\x00'+String(s.csrf||'');};
  const showTime=seconds=>timestamp(seconds)?new Intl.DateTimeFormat(ctx.lang==='en'?'en-GB':'ru-RU',{dateStyle:'medium',timeStyle:'short'}).format(new Date(seconds*1000)):t.unknown;
  let disposed=false,generation=0,busy=false,seenUser='',sessionButtons=[];
  const clearPasswords=()=>{old.value=changed.value=repeat.value='';};
  function enable(){
    for(const node of [old,changed,repeat,submit,refresh,...sessionButtons])node.disabled=busy||disposed;
  }
  function renderSessions(rows){
    sessions.replaceChildren();sessionButtons=[];
    if(!rows.length){sessions.append(el('p','control-account-note',t.none));return;}
    for(const row of rows){
      const card=el('article','control-account-session');
      const info=el('div','control-account-session-info');
      info.append(el('strong','',row.current?t.current:t.other),el('small','',t.created+': '+showTime(row.created_at)),el('small','',t.expires+': '+showTime(row.expires_at)));
      const action=button(row.current?t.logout:t.revoke,()=>revoke(row),'control-account-button');
      sessionButtons.push(action);card.append(info,action);sessions.append(card);
    }
    enable();
  }
  function renderLogins(rows){
    logins.replaceChildren();
    if(!rows.length){logins.append(el('p','control-account-note',t.none));return;}
    const list=el('ul','control-account-login-list');
    for(const item of rows)list.append(el('li','',showTime(item.created_at)));
    logins.append(list);
  }
  async function update(){
    if(disposed)return;
    const user=sessionUser(),stamp=sessionStamp(),token=++generation;
    if(user!==seenUser){seenUser=user;clearPasswords();}
    privateArea.hidden=!user;
    sessions.replaceChildren();logins.replaceChildren();sessionButtons=[];
    if(!user){status.textContent=t.signIn;return;}
    status.textContent=t.loading;enable();
    try{
      const [a,b]=await Promise.all([
        ctx.api('/api/control/account/sessions'),ctx.api('/api/control/account/logins')
      ]);
      if(disposed||token!==generation||stamp!==sessionStamp())return;
      renderSessions(checkedSessions(a.sessions));renderLogins(checkedLogins(b.logins));status.textContent='';
    }catch{
      if(!disposed&&token===generation&&stamp===sessionStamp()){
        sessions.replaceChildren(el('p','control-account-note',t.error));logins.replaceChildren();status.textContent=t.error;
      }
    }
  }
  async function mutate(path,body,success,user){
    if(disposed||busy||!user||user!==sessionUser())return;
    busy=true;status.textContent=t.actionBusy;enable();
    try{
      await ctx.api(path,{method:'POST',body});
      if(disposed)return;
      await ctx.refreshSession();
      if(disposed)return;
      await update();
      if(!disposed&&(sessionUser()===user||(!sessionUser()&&success===t.signedOut)))status.textContent=success;
    }catch{
      if(!disposed){
        // A failed mutation may mean the session was revoked. Refresh without
        // ever showing another account's previously loaded activity.
        try{await ctx.refreshSession();}catch{}
        if(disposed)return;
        await update();
        if(!disposed&&sessionUser()===user)status.textContent=t.actionError;
      }
    }finally{busy=false;enable();}
  }
  function revoke(row){
    const user=sessionUser();
    if(busy||!user||!globalThis.confirm(row.current?t.askLogout:t.askRevoke))return;
    void mutate('/api/control/account/revoke',{id:row.id},row.current?t.signedOut:t.revoked,user);
  }
  form.addEventListener('submit',event=>{
    event.preventDefault();
    let previous=old.value,next=changed.value,confirmation=repeat.value;
    const valid=value=>typeof value==='string'&&[...value].length>=12&&[...value].length<=128;
    clearPasswords();
    if(!valid(previous)||!valid(next)||next!==confirmation||previous===next){status.textContent=t.mismatch;return;}
    const body={old_password:previous,new_password:next};
    previous=next=confirmation='';
    void mutate('/api/control/account/password',body,t.changed,sessionUser());
  });
  update();
  return {update,clear(){clearPasswords();},destroy(){disposed=true;generation++;clearPasswords();sessions.replaceChildren();logins.replaceChildren();panel.remove();}};
}
