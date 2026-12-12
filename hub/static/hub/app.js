(function app(){
"use strict";
const $ = selector => document.querySelector(selector);
const app = $("#app"), modal = $("#modal"), inside = $("#inside");
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const labels = ["Не начата","Играю","Сюжет пройден","🏆 Закрыта на 100%"];
const queues = ["В очереди","Следующая","Приоритет","Отложена","Кандидат"];
const namedPage = location.pathname.match(/^\/([^/]+)\/(calendar|library)\/?$/);
const token = namedPage?.[1] || location.pathname.match(/^\/s\/([\w-]+)\/$/)?.[1];
const platformCodes=new Map(Object.entries(JSON.parse($("#platform-codes")?.textContent||"{}")));
const platformKeys=new Map([...platformCodes].map(([code,label])=>[label,code]));
const calendarSelection = new Set(token ? new URLSearchParams(location.search).getAll("p").map(p=>platformCodes.get(p)||p.replace(/^~/,"")).filter(Boolean) : []);
let state, view="library", query="", platform="", queue="", authMode="login", month=new Date(), timer;
let pendingEmail="", resetLifetime="";
let resetParts=location.hash.match(/^#reset\/([A-Za-z0-9_-]+)\/([A-Za-z0-9-]+)$/);
if(resetParts)authMode="reset";
const sharedMonth=new URLSearchParams(location.search).get("month");
if(token && /^[1-9]\d{3}-(0[1-9]|1[0-2])$/.test(sharedMonth||""))month=new Date(sharedMonth+"-01T12:00:00");
const owner = () => state?.mode==="owner";
const btn = (label, action, arg="", cls="quiet") => `<button type="button" class="${cls}" data-action="${action}" data-arg="${esc(arg)}">${esc(label)}</button>`;
const img = (game, lazy=true) => game.cover ? `<img alt="" draggable="false" ${lazy?'loading="lazy"':''} decoding="async" referrerpolicy="no-referrer" src="${esc(game.cover)}">` : "";
const opt = (value, current) => `<option value="${esc(value)}"${value===current?" selected":""}>${esc(value)}</option>`;
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
const fmt = s => s ? new Intl.DateTimeFormat("ru",{day:"numeric",month:"short",year:"numeric"}).format(new Date(s+"T12:00:00")) : "";
const monthTitle = () => new Intl.DateTimeFormat("ru",{month:"long",year:"numeric"}).format(month);
function notice(text){$("#notice").textContent=text; clearTimeout(timer);timer=setTimeout(()=>$("#notice").textContent="",4500);}
async function api(path, body, queryParams){
  const options={credentials:"same-origin",headers:{Accept:"application/json"}};
  if(body!==undefined){
    const csrf=document.cookie.split("; ").find(x=>x.startsWith("csrftoken="))?.slice(10);
    options.method="POST";options.headers["Content-Type"]="application/json";options.headers["X-CSRFToken"]=csrf||"";options.body=JSON.stringify(body);
  }
  const res=await fetch("/api/"+path+"/"+(queryParams?"?"+new URLSearchParams(queryParams):""),options);
  const data=await res.json().catch(()=>({}));
  if(!res.ok) throw Error(data.error||`Запрос не выполнен (${res.status}). Обнови страницу и попробуй снова.`);
  return data;
}
async function refresh(){state=await api(namedPage?namedPage[2]+"/"+namedPage[1]:token?"shared/"+token:"state");if(token)view=state.mode==="calendar"?"calendar":"library";render();}
function open(title,html){
  inside.innerHTML=`<div class="dialoghead"><h2>${esc(title)}</h2>${btn("✕","close","","quiet close")}</div>${html}`;
  inside.querySelector(".close").setAttribute("aria-label","Закрыть");
  modal.setAttribute("aria-label",title);if(!modal.open)modal.showModal();
}
const profileIcons={
  settings:'<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 6 0 0 1 16 0v2"/>',
  connections:'<path d="M7 7h10c3 0 4 6 5 11 0 3-2 3-4 1l-3-3H9l-3 3c-2 2-4 2-4-1C3 13 4 7 7 7Zm-1 5h4m-2-2v4m7-3h.1m2.9 2h.1"/>',
  library:'<path d="M4 4v16m5-16v16m5-15 6 14"/>',
  calendar:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 11h18"/>',
  logout:'<path d="M10 4H4v16h6m-1-8h12m-4-4 4 4-4 4"/>'
};
const profileIcon=key=>`<svg aria-hidden="true" viewBox="0 0 24 24">${profileIcons[key]}</svg>`;
function accountMenu(){
  const entry=(key,label,action=key,arg="")=>`<button type="button" data-action="${action}" data-arg="${arg}">${profileIcon(key)}${label}</button>`;
  return `<button id="profileToggle" type="button" aria-label="Меню профиля · ${esc(state.username)}" aria-expanded="false" aria-controls="profileMenu"><i aria-hidden="true">${esc([...state.username][0].toUpperCase())}</i><b>${esc(state.username)}</b></button>
  <div id="profileMenu" hidden><div class="profile-list">
    ${entry("settings","Мой профиль")}${entry("connections","Игровые аккаунты")}
    <small>Поделиться</small>
    ${entry("library","Полкой","share","library")}${entry("calendar","Календарём","share","calendar")}
    ${entry("logout","Выйти")}
  </div></div>`;
}
function setupAccountMenu(){
  const host=$("#account"), toggle=$("#profileToggle"), menu=$("#profileMenu");
  let pinned=false, delay;
  function show(on){
    clearTimeout(delay);
    menu.hidden=!on;
    toggle.setAttribute("aria-expanded",String(on));
    if(!on)pinned=false;
  }
  host.onpointerenter=e=>{if(e.pointerType==="mouse"&&!modal.open)show(true);};
  host.onpointerleave=()=>{if(!pinned&&!menu.contains(document.activeElement))delay=setTimeout(()=>show(false),200);};
  toggle.onclick=()=>{pinned=!pinned;show(pinned);};
  menu.onclick=e=>{if(e.target.closest("button")){toggle.focus();show(false);}};

  host.onkeydown=e=>{
    if(!["ArrowDown","ArrowUp"].includes(e.key))return;
    e.preventDefault();show(true);
    const items=[...menu.querySelectorAll("button")], i=items.indexOf(e.target), down=e.key==="ArrowDown";
    items[i<0?(down?0:items.length-1):(i+(down?1:-1)+items.length)%items.length].focus();
  };
  host.hideProfile=()=>show(false);
}
for(const event of ["pointerdown","focusin"])document.addEventListener(event,e=>{if(!e.target.closest("#account"))$("#account").hideProfile?.();});
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"&&$("#profileMenu")?.hidden===false){
    if($("#account").contains(document.activeElement))$("#profileToggle").focus();
    $("#account").hideProfile();
  }
});
const pageNames={library:"Полка",calendar:"Календарь"};
function profileLinks(name,manage=false){
  return Object.entries(pageNames).map(([scope,label])=>{
    const share=state.shares.find(s=>s.scope===scope);
    const status=share?.named?"По нику":share?"Секретная ссылка":"Доступ закрыт";
    const content=`${profileIcon(scope)}<div><strong>${label}</strong>${manage?`<small>${status}</small>`:""}<div class="profile-url">${esc(location.host+"/"+name+"/"+scope)}</div></div>`;
    return manage?`<button class="profile-page" data-action="share" data-arg="${scope}">${content}<b aria-hidden="true">›</b></button>`:`<div class="profile-page">${content}</div>`;
  }).join("");
}
function profileSettings(){
  open("Мой профиль",`<div class="stack">
    <div class="profile-field"><div><small>Ник для входа и ссылок</small><strong>${esc(state.username)}</strong></div>${btn("Изменить","profileEdit","nickname")}</div>
    <div class="profile-field"><div><small>Почта для восстановления</small>${esc(state.email||"Не привязана")}</div>${state.email?"":btn("Привязать","mailSettings")}</div>
    ${btn("Сменить пароль","profileEdit","password")}
    <section class="profile-pages"><h3>Личные ссылки</h3>${profileLinks(state.username,true)}</section>
  </div>`);
}
function profileEdit(kind){
  const rename=kind==="nickname";
  const current='<label>Текущий пароль<input name="current" type="password" autocomplete="current-password" maxlength="256" required></label>';
  const controls=rename?`<label>Новый ник<input name="nickname" value="${esc(state.username)}" minlength="3" maxlength="48" autocomplete="nickname" required></label>
    <div id="profilePreview">${profileLinks(state.username)}</div>
    <p class="muted">Прежние адреса по нику перестанут работать. Доступ и секретные ссылки сохранятся. Старый ник можно вернуть.</p>${current}`:
    `${current}<label>Новый пароль<input name="password" type="password" autocomplete="new-password" minlength="10" maxlength="256" placeholder="От 10 символов" required></label>
    <label>Повтори новый пароль<input name="repeat" type="password" autocomplete="new-password" maxlength="256" required></label>
    <p class="muted">На других устройствах потребуется войти заново.</p>`;
  open(rename?"Изменить ник":"Сменить пароль",`<form id="profileEdit" data-kind="${kind}" class="stack">${controls}
    <p class="error" role="alert"></p><div class="actions"><button class="primary">Сохранить</button>${btn("Назад","settings")}</div></form>`);
  if(rename)$("#profileEdit [name=nickname]").oninput=e=>{
    $("#profilePreview").innerHTML=profileLinks(e.target.value.trim().normalize("NFKC").toLowerCase()||"…");
  };
}
function navigation(){
  if(owner()){
    return Object.entries(pageNames).map(([key,title])=>
      btn(title,"view",key,view===key?"active":"quiet")
    ).join("");
  }
  if(!namedPage || state.pages?.length!==2)return "";
  return Object.entries(pageNames).map(([key,title])=>{
    const current=view===key?'class="button active" aria-current="page"':'class="button quiet"';
    return `<a ${current} href="/${encodeURIComponent(state.username)}/${key}">${title}</a>`;
  }).join("");
}
function render(){
  const account=$("#account");
  account.hideProfile?.();
  account.hideProfile=account.onpointerenter=account.onpointerleave=account.onkeydown=null;
  document.title=(state.mode==="guest"?"Игровая полка":(view==="calendar"?"Календарь":"Полка")+" · "+state.username)+" | Game Hub";
  app.setAttribute("aria-busy","false");
  $("#nav").innerHTML=navigation();
  $("#account").innerHTML=owner()?accountMenu():token?'<a class="button" href="/">Мой Game Hub</a>':"";
  if(owner())setupAccountMenu();
  if(state.mode==="guest" || (resetParts && !token)){auth();return;}
  if(view==="calendar"){calendar();return;}
  library();
}
function auth(){
  const titles={login:"С возвращением",register:"Создать аккаунт",verify:"Подтверди почту",forgot:"Забыл пароль?",sent:"Проверь почту",reset:"Новый пароль",recover:"Вход по резервному коду"};
  const submitText={login:"Войти",register:"Получить код",verify:"Завершить регистрацию",forgot:"Получить ссылку",reset:"Сохранить пароль",recover:"Сменить пароль"};
  const emailField='<label>Электронная почта<input type="email" name="email" maxlength="254" autocomplete="email" required></label>';
  const loginField='<label>Почта или ник<input name="username" maxlength="254" autocomplete="username" required></label>';
  const passwordField=(isNew)=>`<label>${isNew?"Новый пароль":"Пароль"}<input name="password" type="password" autocomplete="${isNew?"new-password":"current-password"}" minlength="${isNew?10:1}" maxlength="256" placeholder="${isNew?"От 10 символов":""}" required></label>`;
  let fields="";
  if(authMode==="login")fields=loginField+passwordField(false);
  if(authMode==="register"||authMode==="forgot")fields=emailField;
  if(authMode==="verify")fields=`<p class="muted">Если адрес свободен, код придёт на ${esc(pendingEmail)}. Он действует 10 минут.</p>${codeField()}<label>Ник · по желанию<input name="nickname" minlength="3" maxlength="48" autocomplete="nickname" placeholder="По умолчанию — имя до @"></label>`+passwordField(true);
  if(authMode==="reset")fields=passwordField(true);
  if(authMode==="recover")fields=loginField+'<label>Резервный код<input name="code" required autocomplete="off"></label>'+passwordField(true);
  const links=authMode==="login"?btn("Создать аккаунт","auth","register","link")+btn("Забыл пароль","auth","forgot","link"):btn("Вернуться ко входу","auth","login","link")+(authMode==="forgot"?btn("У меня резервный код","auth","recover","link"):"")+(authMode==="verify"?btn("Получить новый код","resend","","link"):"");
  app.innerHTML=`<section class="auth"><div class="auth-art"><span class="credit">Hollow Knight · Team Cherry</span><h1>Твоя игровая полка</h1><p>Собери очередь игр, запланируй прохождение и отмечай каждую платину.</p></div><div class="auth-box"><h2>${titles[authMode]}</h2>${authMode==="sent"?`<p>Если для этой почты есть аккаунт, мы отправили ссылку. ${resetLifetime?"Срок действия — "+esc(resetLifetime)+". ":""}Проверь также папку «Спам».</p>`:`<form id="auth" class="stack">${fields}<p class="error" role="alert"></p><button class="primary">${submitText[authMode]}</button></form>`}<div class="actions">${links}</div></div></section>`;
}
function codeField(){
  return '<label>Код из письма<input name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" placeholder="6 цифр" required></label>';
}
function mailSettings(confirm=false){
  if(state.email){open("Почта аккаунта",`<p>${esc(state.email)} · подтверждена</p>`);return;}
  const fields=confirm?`<p>Код отправлен на ${esc(pendingEmail)}, если адрес свободен. Он действует 10 минут.</p>${codeField()}`:'<label>Почта для восстановления<input type="email" name="email" required autocomplete="email"></label><label>Текущий пароль<input type="password" name="password" required autocomplete="current-password"></label>';
  open("Привязать почту",`<form id="bindmail" data-confirm="${confirm}" class="stack">${fields}<p class="error" role="alert"></p><button class="primary">${confirm?"Подтвердить почту":"Получить код"}</button></form>`);
}
function gameStats(g){
  const sources={...(g.steam?{steam:g.steam}:{}),...g.services};
  const names={steam:"Steam",xbox:"Xbox",psn:"PlayStation"};
  return Object.entries(sources).map(([id,stats])=>{
    const source=esc(names[id]||id);
    const time=stats.minutes==null?"":" · "+(stats.minutes/60).toLocaleString("ru",{maximumFractionDigits:1})+" ч";
    if(!stats.total || stats.unlocked==null)return `<small class="muted">${source}${time}</small>`;
    const count=esc(stats.unlocked+"/"+stats.total);
    const complete=stats.total===stats.unlocked;
    return `<div class="game-stats${complete?" complete":""}">
      <small>${source}${time}</small>
      <small class="trophy" title="Достижения" aria-label="Достижения ${count}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4h10v5c0 8-10 8-10 0ZM7 6H3q0 6 5 6m9-6h4q0 6-5 6m-4 3v5m-4 0h8"/></svg>${count}
      </small>
      <progress aria-label="Достижения · ${source}" value="${esc(stats.unlocked)}" max="${esc(stats.total)}"></progress>
    </div>`;
  }).join("");
}
function accountRow(name, icon, account, action, pending=false){
  const status=account ? (account.handle || "Подключён") : (pending ? "Ожидает подтверждения" : "Не подключён");
  const detail=account && (account.error || account.sync_error || (account.updated
    ? "Обновлено "+new Date(account.updated).toLocaleString("ru",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"})
    : "В очереди на синхронизацию"));
  return `<section class="service-row" aria-label="${esc(name)}">
    <span class="service-logo"><svg aria-hidden="true" focusable="false" viewBox="0 0 24 24"><use href="${document.body.dataset.platformIcons}#${icon}"></use></svg></span>
    <div class="service-info"><h3>${esc(name)}</h3><span class="service-status${account?" connected":""}">${esc(status)}</span>
    ${detail?`<small>${esc(detail)}</small>`:""}</div><div class="service-actions">${action}</div></section>`;
}
async function connections(){
  const data=await api("connections");
  const ps=data.accounts.find(row=>row.provider==="psn");
  const xbox=data.accounts.find(row=>row.provider==="xbox");
  const rows=[accountRow("Steam","steam",data.steam,btn(data.steam?"Библиотека":"Подключить","steam"))];
  if(xbox || data.xbox_ready){
    const action=xbox ? btn("Обновить","xboxSync")+btn("Отключить","disconnectPlatform","xbox","link") : btn("Подключить","xboxStart");
    rows.push(accountRow("Xbox","xbox",xbox,action));
  }
  const pending=data.psn_pending_handle;
  const psAction=ps ? btn("Отключить","disconnectPlatform","psn") : btn(pending?"Продолжить":"Подключить","psnSetup",pending);
  rows.push(accountRow("PlayStation","playstation",ps,psAction,Boolean(pending)));
  open("Игровые аккаунты",`<div class="service-list">${rows.join("")}</div>`);
}
function psnSetup(handle){
  open("Подключение PlayStation",`<form id="psnStart" class="stack"><label>PSN Online ID<input name="handle" required maxlength="32" value="${esc(handle)}" autocomplete="off"></label>
    <small>Публичные трофеи по играм с полки через <a href="https://psray.net/" target="_blank" rel="noreferrer">PSRay</a>.</small>
    <button>${handle?"Продолжить подключение":"Получить код"}</button><p class="error"></p></form>`);
}
let steamPage=0,steamMatches=false,steamSequence=0,steamSearchTimer;
async function steamPanel(){
  steamPage=0;steamMatches=false;
  open("Steam",'<div id="steamBody" class="stack"><p>Загружаем…</p></div>');
  const body=$("#steamBody");
  try{
    const data=await api("steam/library");
    if(!body.isConnected||!modal.open)return;
    if(!data.connected){
      body.innerHTML=`<p>Подключи Steam, и на твоих карточках игр для ПК появятся часы и достижения. Новые карточки тоже будут синхронизироваться автоматически.</p>${btn("Подключить Steam","steamConnect","","primary")}`;
      return;
    }
    body.innerHTML=`<p><a class="steam-profile" rel="noreferrer" target="_blank" href="https://steamcommunity.com/profiles/${esc(data.steam_id)}/">Мой профиль Steam ↗</a></p><p id="steamStatus" class="muted" role="status"></p><div class="actions">${btn("Обновить библиотеку","steamSync")}${btn("Отключить","steamConfirmUnlink","","link")}</div><label>Поиск в библиотеке<input id="steamSearch" type="search" maxlength="220" placeholder="Название игры"></label><button type="button" class="chip" data-action="steamMatches" aria-pressed="false">Уже на моей полке</button><div id="steamRows" class="results"></div><div id="steamPages" class="actions"></div>`;
    showSteamRows(data);
  }catch(err){if(body.isConnected)body.textContent=err.message;}
}
function showSteamRows(data){
  const rows=$("#steamRows");if(!rows)return;
  $("#steamStatus").textContent=data.error || (data.updated?"Игр в Steam · "+data.count+" · Обновлено "+new Date(data.updated).toLocaleString("ru"):"Нажми «Обновить библиотеку». Игровая информация в Steam должна быть открыта.");
  rows.innerHTML=data.games.map(g=>`<div class="steam-row"><span>${esc(g.name)}${g.match?`<small>На полке · ${esc(g.match)}</small>`:""}</span>${g.linked?btn("Обновить прогресс","steamSelect",g.id,"link"):btn("На полку","steamSelect",g.id)}</div>`).join("") || (data.updated?"Совпадений нет.":"");
  $("#steamPages").innerHTML=(steamPage?btn("Назад","steamPage","-1"):"")+(data.found>(steamPage+1)*40?btn("Далее","steamPage","1"):"");
}
async function steamRows(){
  const field=$("#steamSearch");if(!field)return;
  const seq=++steamSequence;
  const data=await api("steam/library",undefined,{q:field.value,page:steamPage,matches:steamMatches?"1":"0"});
  if(field.isConnected&&seq===steamSequence)showSteamRows(data);
}
function shareCardButton(game){
  return `<button type="button" class="link share-card" data-action="share" data-arg="card:${esc(game.id)}" title="Поделиться" aria-label="Поделиться игрой ${esc(game.title)}">
    <svg aria-hidden="true" focusable="false" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 15V3m-4 4 4-4 4 4M7.5 10H5v11h14V10h-2.5"/></svg>
  </button>`;
}
function deadlineLabel(g){
  if(!g.deadline)return "";
  const start=g.automatic?.[0];
  const range=(start?fmt(start)+" — ":"До ")+fmt(g.deadline);
  const delta=(Date.parse(g.deadline)-Date.parse(dayKey(new Date())))/86400000;
  const urgent=delta<=3 && ["playing","waiting"].includes(laneOf(g));
  let label=range;
  if(urgent){
    const text=delta<0?"Срок прошёл":delta===0?"Сегодня":delta===1?"Завтра":"Через "+delta+" дня";
    label=text+" · "+fmt(g.deadline);
  }
  const content=`<span aria-hidden="true">⚑</span> ${esc(label)}`;
  const tone=urgent?(delta<0?"late":"soon"):"";
  if(!owner())return `<small class="deadline ${tone}">${content}</small>`;
  return `<button class="deadline ${tone}" data-action="jumpDeadline" data-arg="${g.id}"
    title="${esc(range)} · Открыть в календаре">${content}</button>`;
}
function card(g){
  const drag=owner()?'draggable="true" tabindex="0" aria-description="Перетащи карточку или нажми Alt и стрелку для перемещения"':"";
  const tag=visibleQueue(g);
  const release=/^\d/.test(g.release)?"Релиз · "+g.release:g.release;
  const slider=owner()?`<input type="range" min="0" max="3" step="1" value="${g.progress}"
    aria-label="Прогресс — ${esc(g.title)}" aria-valuetext="${labels[g.progress]}" data-slider="${g.id}">`:"";
  return `<article class="game s${g.progress}" data-game="${g.id}" ${drag}>
    <div class="art"><span aria-hidden="true">✦</span>${img(g)}</div>
    <div class="body">
      <div class="meta">${platformLabel(g.platform)}${tag&&tag!=="В очереди"?`<span class="queue">${esc(tag)}</span>`:""}</div>
      <h3>${esc(g.title)}</h3>
      ${g.release?`<small class="release">${esc(release)}</small>`:""}
      ${gameStats(g)}
      <div class="progress"><span>${labels[g.progress]}</span>${slider}</div>
      ${deadlineLabel(g)}
      <div class="actions">${btn(owner()?"Изменить":"Подробнее","edit",g.id)}${owner()?shareCardButton(g):""}</div>
    </div>
  </article>`;
}
const commonPlatforms=["ПК","ПК / VR","PS5","PS5 Pro","PS4","Xbox Series X|S","Xbox One","Switch","Switch 2","Steam Deck","macOS","Linux"];
const families={"PS5 Pro":"PS5","ПК / VR":"ПК","Xbox Series":"Xbox Series X|S"};
const uniq=values=>[...new Set(values.filter(Boolean))];
const lanes={finished:"Пройдено",playing:"Играю",waiting:"В очереди",paused:"Отложено"};
const laneOf=g=>g.queue==="Отложена"?"paused":["waiting","playing","finished","finished"][g.progress];
// Match both the shelf's short labels and longer catalog platform names.
const platformGlyphs=[
  ["vr", /\b(?:vr\d*|psvr\d*|vive|oculus|meta quest)\b|virtual reality/i],
  ["ps5-pro", /^(?:ps|playstation)\s*5\s*pro\b/i],
  ["ps5", /^(?:ps|playstation)\s*5\b/i],
  ["handheld", /steam\s*deck|\bpsp\b|\bvita\b|game\s*boy|nintendo\s*(?:[23]?ds)|rog ally|legion go/i],
  ["playstation", /playstation|^ps(?:[1-4x]|\b)/i],
  ["xbox", /xbox|^x(?:one|sxs|360)$/i],
  ["switch", /\bswitch\b|\bnsw2?\b/i],
  ["mac", /^(?:mac(?:os|intosh)?\b|mac os|os x|darwin)/i],
  ["linux", /\blinux\b|\bubuntu\b|\bsteamos\b/i],
  ["mobile", /android|\bios\b|ipados|iphone|mobile/i],
  ["pc", /^(?:пк|pc|windows|microsoft windows|win(?:32|64)|dos|ms-dos)(?:$|[\s(/])/i],
];
function platformLabel(label,all=false){
  if(!label)return "";
  const icon=all?"all":platformGlyphs.find(([,pattern])=>pattern.test(label.trim()))?.[0]||"gamepad";
  return `<span class="platform-label"><svg class="platform-icon icon-${icon}" aria-hidden="true" focusable="false"><use href="${document.body.dataset.platformIcons}#${icon}"></use></svg><span>${esc(label)}</span></span>`;
}
function chip(label,action,value,selected){
  return `<button type="button" class="chip" data-action="${action}" data-arg="${esc(value)}" aria-pressed="${selected}">${platformLabel(label,["filterPlatform","calendarFilter"].includes(action)&&value==="")}</button>`;
}
function library(){
  const solo=state.mode==="card";
  const title=owner()?"Моя полка":solo?"Карточка игры":"Полка · "+state.username;
  const platforms=uniq([...(state.platforms||[]),...state.games.map(g=>g.platform)]);
  if(!platforms.includes(platform))platform="";
  const filters=platforms.map(p=>chip(p,"filterPlatform",p,p===platform)).join("");
  app.innerHTML=`<div class="heading shelf-heading">
    <div><h1>${esc(title)}</h1><p class="sub">${solo?esc(state.username):"Игр в коллекции · "+state.games.length}</p></div>
    <div class="actions">${solo?"":`<button id="shuffle" data-action="shuffle" hidden>
      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="4" fill="none" stroke="currentColor" stroke-width="2"/>
      <circle cx="8" cy="8" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="16" cy="16" r="1.6"/></svg>Во что сыграть?</button>`}
    ${owner()&&state.games.length?btn("＋ Добавить игру","add","","primary"):""}</div></div>
    ${solo||!state.games.length?"":`<div class="shelf-tools">
      <div class="platformbar" aria-label="Фильтр по платформе">
        ${chip("Все","filterPlatform","",!platform)}${filters}
        ${owner()?btn("Мои платформы","platformSettings","","link"):""}
      </div>
      <div class="tools">
        <label class="shelf-search"><input type="search" id="search" aria-label="Поиск по полке" aria-keyshortcuts="/" placeholder="Найти игру…" value="${esc(query)}"><kbd>/</kbd></label>
        <select id="queue" aria-label="Показать игры"><option value="">Вся очередь</option>
          ${owner()?opt("На сегодня",queue):""}${queues.map(q=>opt(q,queue)).join("")}</select>
      </div>
    </div>`}
    <div id="list"></div>`;
  renderList();
  markCalendarDays();
}
function normalizeTitle(value){
  return value.toLocaleLowerCase().replace(/ё/g,"е").replace(/[^\p{L}\p{N}]+/gu,"");
}
function filteredShelf(){
  const text=normalizeTitle(query);
  const today=dayKey(new Date());
  return state.games.filter(g=>{
    if(platform && g.platform!==platform)return false;
    if(text && !normalizeTitle(g.title).includes(text))return false;
    if(queue==="На сегодня")return g.deadline===today || dayGamesFor(g,today);
    return !queue || visibleQueue(g)===queue;
  });
}
function playableQueue(games){
  const today=dayKey(new Date());
  return games.filter(g=>{
    if(laneOf(g)!=="waiting")return false;
    const release=(g.release||"").replace(/^Первый релиз\s*·\s*/i,"").trim();
    const date=/^(\d{2})\.(\d{2})\.(\d{4})$/.exec(release);
    if(date)return `${date[3]}-${date[2]}-${date[1]}`<=today;
    if(/^\d{4}(-\d{2}(-\d{2})?)?$/.test(release))return release<=today;
    return true;
  });
}
function chooseGame(previous){
  const pool=playableQueue(filteredShelf());
  const choices=pool.filter(g=>g.id!==previous);
  if(!choices.length)return;
  const pick=choices[Math.floor(Math.random()*choices.length)];
  open("Во что сыграть?",`<div class="stack suggestion">
    <div class="art"><span aria-hidden="true">✦</span>${img(pick,false)}</div>
    <div aria-live="polite">${platformLabel(pick.platform)}<h2>${esc(pick.title)}</h2></div>
    ${gameStats(pick)}${deadlineLabel(pick)}
    <div class="actions">${btn("Открыть карточку","edit",pick.id,"primary")}
      ${pool.length>1?btn("Ещё вариант","shuffle",pick.id):""}</div></div>`);
  if(previous)inside.querySelector('[data-action="shuffle"]')?.focus();
}
const visibleQueue=g=>g.progress===0 || g.queue==="Отложена" ? g.queue : "";
const sideLanes=["finished","paused"];
const openSides=new Map();
function sidePreference(){
  const key="gamehub.shelf.sides."+state.mode+"."+state.username;
  if(!openSides.has(key)){
    let saved=[];
    try{const value=JSON.parse(localStorage.getItem(key));if(Array.isArray(value))saved=value;}catch{}
    openSides.set(key,new Set(saved.filter(lane=>sideLanes.includes(lane))));
  }
  return {key,opened:openSides.get(key)};
}
function toggleLane(lane){
  if(!sideLanes.includes(lane))return;
  const {key,opened}=sidePreference();
  if(opened.has(lane))opened.delete(lane);else opened.add(lane);
  try{localStorage.setItem(key,JSON.stringify([...opened]));}catch{}
  renderList();
  $(`[data-action="toggleLane"][data-arg="${lane}"]`).focus({preventScroll:true});
}
function renderList(){
  const games=filteredShelf();
  if(state.mode==="card"){ $("#list").innerHTML=games.map(card).join("");return; }
  $("#shuffle").hidden=!playableQueue(games).length;
  if(!state.games.length){
    if(!owner()){
      $("#list").innerHTML='<div class="shelf-empty">На полке пока нет игр.</div>';
      return;
    }
    query=platform=queue="";
    $("#list").innerHTML=`<div class="shelf-empty">
      <h2>С какой игры начнём?</h2>
      <div class="actions">${btn("Найти игру","add","","primary")}${btn("Из библиотеки Steam","steam")}</div>
    </div>`;
    return;
  }
  const searching=!!(query.trim()||queue);
  if(!games.length && (searching||platform)){
    const empty=queue==="На сегодня"&&!platform&&!query?"На сегодня игр в календаре нет":"Совпадений нет";
    $("#list").innerHTML=`<div class="shelf-empty"><h2>${empty}</h2>${btn("Сбросить фильтры","resetShelf")}</div>`;
    return;
  }
  const {opened}=sidePreference();
  function section(key){
    const group=games.filter(g=>laneOf(g)===key);
    if(searching&&!group.length)return "";
    const side=!searching&&sideLanes.includes(key), collapsed=side&&!opened.has(key);
    const label=`<span class="lane-name">${lanes[key]}</span><small>${group.length}</small>`;
    const heading=side?`<button type="button" class="lane-toggle" data-action="toggleLane" data-arg="${key}" aria-expanded="${!collapsed}" aria-controls="cards-${key}">${label}<span class="chevron" aria-hidden="true"></span></button>`:label;
    return `<section class="lane lane-${key}${side?" side-lane":""}${collapsed?" folded":""}" data-lane="${key}"><h2>${heading}</h2><div id="cards-${key}" class="lane-content" ${collapsed?"hidden":""}>${collapsed?"":group.length?`<div class="lane-cards">${group.map(card).join("")}</div>`:'<p class="lane-empty">Пока пусто</p>'}</div></section>`;
  }
  if(searching){
    $("#list").innerHTML=`<div class="shelf-results">
      <div class="result-count"><span role="status">Найдено · ${games.length}</span>${btn("Сбросить фильтры","resetShelf","","link")}</div>
      ${["playing","waiting","finished","paused"].map(section).join("")}</div>`;
    return;
  }
  $("#list").innerHTML=`<div class="board">${section("finished")}<div class="board-center">${section("playing")}${section("waiting")}</div>${section("paused")}</div>`;
}
function platformSettings(){
  const owned=state.platforms||[],choices=uniq([...owned,...state.games.map(g=>g.platform),...commonPlatforms]);
  open("Мои платформы",`<form id="platformSettings" class="stack"><div id="ownedChoices" class="chips">${choices.map(p=>chip(p,"toggleOwned",p,owned.includes(p))).join("")}</div><label>Другая платформа<input id="extraOwned" maxlength="90" placeholder="Название платформы"></label><p class="error"></p><button class="primary">Сохранить выбор</button></form>`);
}
function editorPlatforms(form,g,info){
  const owned=state.platforms||[], supported=info.platforms||[], current=form.elements.platform.value;
  const matches=p=>supported.includes(p)||supported.includes(families[p]);
  const matching=owned.filter(p=>!supported.length||matches(p));
  const options=matching.length?matching:supported.length?supported:commonPlatforms;
  const suggestions=uniq([current,...options]);
  const selected=current || suggestions[0] || "";
  const lastPlatform=form.elements.platform.value;
  form.elements.platform.value=selected;
  if(lastPlatform!==selected)refreshPlanStart(form);
  form.querySelector(".edition-choices").innerHTML=suggestions.map(p=>chip(p,"edition",p,p===selected)).join("");
  form.querySelector(".other-editions").innerHTML=supported.filter(p=>!suggestions.includes(p)).map(p=>chip(p,"otherEdition",p,false)).join("");
  const source=form.querySelector(".edition-source");
  source.textContent=info.source?"По данным "+info.source:"";
}
function suggestedRelease(info,platform){
  return info.releases?.[families[platform]||platform] || (info.first_release?"Первый релиз · "+info.first_release:"");
}
function setEdition(form,value){
  form.elements.platform.value=value;
  refreshPlanStart(form);
  form.querySelectorAll('[data-action="edition"]').forEach(b=>b.setAttribute("aria-pressed",b.dataset.arg===value));
  const suggested=suggestedRelease(form.info,value);
  if(!form.releaseEdited){form.elements.release.value=(value===form.originalPlatform&&form.originalRelease)||suggested;form.querySelector(".release-field").open=!!form.elements.release.value;}
}
function refreshPlanStart(form){
  const field=form.elements.start_override,deadline=form.elements.deadline.value;
  clearTimeout(form.planTimer);
  const sequence=form.planSequence=(form.planSequence||0)+1;
  field.max=deadline;field.disabled=!deadline;
  if(!deadline){field.value="";form.manualStart=false;}
  form.querySelector(".reset-start").hidden=!form.manualStart;
  if(form.manualStart)return;
  field.value="";
  if(!deadline || !form.elements.platform.value)return;
  form.planTimer=setTimeout(async()=>{
    try{
      const data=await api("plan-start",{id:Number(form.dataset.id)||null,deadline,platform:form.elements.platform.value,queue:form.elements.queue.value});
      if(form.isConnected&&sequence===form.planSequence&&!form.manualStart)field.value=data.start;
    }catch(err){if(form.isConnected&&sequence===form.planSequence)notice(err.message);}
  },150);
}
function editor(g={}){
  if(!owner()){
    open(g.title,`<div class="stack"><div class="art">${img(g,false)}</div><p>${platformLabel(g.platform)} · ${labels[g.progress]}</p>${gameStats(g)}${g.release?`<p>Релиз · ${esc(g.release)}</p>`:""}${g.deadline?`<p>Пройти до ${fmt(g.deadline)}</p>`:""}</div>`);return;
  }
  open(g.id?"Карточка игры":"Новая карточка",`<form id="editor" class="stack"><label>Название<input name="title" maxlength="220" required value="${esc(g.title)}"></label>${gameStats(g)}<fieldset><legend>Платформа</legend><div class="edition-choices chips"></div><small class="edition-source muted"></small><details class="override"><summary>Другие платформы и ручной выбор</summary><div class="other-editions chips"></div><label>Название платформы<input id="customPlatform" maxlength="90" placeholder="Например, PS5 Pro"></label></details><input type="hidden" name="platform"></fieldset><details class="release-field" ${g.release?"open":""}><summary>Дата релиза</summary><input name="release" aria-label="Дата релиза" maxlength="100" value="${esc(g.release)}"></details><label>Очередь<select name="queue">${queues.map(q=>opt(q,g.queue||queues[0])).join("")}</select></label><div class="two"><label>Начать с<input type="date" name="start_override" max="${esc(g.deadline)}" value="${esc(g.start_override||g.automatic?.[0])}" ${g.deadline?"":"disabled"}></label><label>Пройти до<input type="date" name="deadline" value="${esc(g.deadline)}"></label></div><div><small class="muted">Старт считается по дедлайнам игр на этой платформе. Дату можно передвинуть вручную.</small> <button type="button" class="link reset-start" data-action="autoStart" ${g.start_override?"":"hidden"}>Вернуть автостарт</button></div><label>Личная заметка<textarea name="note" maxlength="1200">${esc(g.note)}</textarea></label>${g.periods?.length?`<details><summary>Сохранённые игровые дни</summary><div id="periods" class="stack"></div></details>`:""}<p class="error" role="alert"></p><div class="actions"><button class="primary">Сохранить</button>${g.id?btn("Удалить игру","confirmDelete",g.id,"link danger"):""}</div></form>`);
  const form=$("#editor");
  form.dataset.id=g.id||"";form.dataset.cover=g.cover||"";form.dataset.source=g.source_id||"";
  form.manualStart=!!g.start_override;
  form.originalTitle=g.title||"";form.info=g.catalog_info||{};form.originalPlatform=g.platform||"";form.originalRelease=g.release||"";
  const family=state.platforms?.find(p=>(families[p]||p)===g.platform);
  form.elements.platform.value=g.id?g.platform:(family||g.platform||"");
  editorPlatforms(form,g,form.info);
  (g.periods||[]).forEach(([a,b])=>addPeriod(a,b));
  if(!g.title)return;
  async function fill(){
    if(!form.info.source || !form.info.platforms?.length){
      try{
        const res=await fetch("/api/metadata/?"+new URLSearchParams({title:g.title,source:g.source_id||""}));
        const data=await res.json();
        if(!form.isConnected||form.elements.title.value!==g.title)return;
        if(data.info?.platforms?.length){form.info=data.info;
          if(!g.id&&!form.platformEdited){const p=state.platforms.find(p=>data.info.platforms.includes(families[p]||p));form.elements.platform.value=p||g.platform||"";}
          editorPlatforms(form,g,form.info);refreshPlanStart(form);}
      }catch{/* Manual entry remains available while the catalog is offline. */}
    }
    const value=suggestedRelease(form.info,form.elements.platform.value);
    if(value&&(!form.elements.release.value||(!g.id&&form.elements.platform.value!==g.platform))&&!form.releaseEdited){
      form.elements.release.value=value;form.querySelector(".release-field").open=true;
    }
  }
  fill();
}
function addPeriod(a="",b=""){
  const row=document.createElement("div");row.className="period";row.innerHTML=`<label>С<input type="date" required value="${esc(a)}"></label><label>По включительно<input type="date" value="${esc(b)}"></label>${btn("×","dropPeriod")}`;row.lastElementChild.setAttribute("aria-label","Убрать период");$("#periods").append(row);
}
let hits=[],catalogSeq=0,catalogTimer;
const catalogName=g=>g.catalog_info?.source || ({steam:"Steam",wiki:"Wikidata",igdb:"IGDB"}[g.source_id?.split(":")[0]]||"Каталог");
function add(){
  open("Добавить игру",`<div class="stack"><label>Поиск игр<input type="search" id="lookup" maxlength="100" placeholder="Название игры…" autofocus></label><strong id="resultsTitle">Ближайшие релизы</strong><div id="results" class="results" aria-live="polite"></div><div class="actions">${btn("Добавить вручную","manual")}</div><small class="muted" id="catalogCredit">Данные и обложки · IGDB / Steam</small></div>`);
  searchCatalog();
}
async function searchCatalog(){
  const field=$("#lookup");if(!field)return;
  const term=field.value.trim(),seq=++catalogSeq;
  $("#resultsTitle").textContent=term?"Результаты":"Ближайшие релизы";$("#results").textContent="Загружаем…";
  try{
    const res=await fetch("/api/catalog/?q="+encodeURIComponent(term));const data=await res.json();
    if(seq!==catalogSeq||!$("#results")||field.value.trim()!==term)return;
    hits=data.results||[];
    $("#catalogCredit").textContent=uniq(hits.map(catalogName)).join(" · ");
    $("#results").innerHTML=hits.map((g,i)=>`<button type="button" class="result" data-action="pick" data-arg="${i}"><span class="thumb">${img(g)}</span><span>${esc(g.title)}<small>${platformLabel(g.platform)}${g.release?" · "+esc(g.release):""} · ${catalogName(g)}</small></span></button>`).join("");
    if(!hits.length)$("#results").textContent=data.error|| (data.unavailable?"Каталог временно недоступен. Игру можно добавить вручную.":"Совпадений пока нет.");
  }catch{if(seq===catalogSeq&&$("#results"))$("#results").textContent="Не удалось загрузить каталог.";}
}
async function sharing(arg){
  const [scope,id]=arg.split(":"), game_id=Number(id)||null;
  const item=state.shares.find(s=>s.scope===scope && s.game_id===game_id);
  const scopeName={card:"Карточка",...pageNames}[scope];
  const info={card:"Друг увидит прогресс игры, срок прохождения, а также часы и достижения из подключённых аккаунтов, если они доступны.",library:"Друг увидит игры, очередь, платформы, релизы, прогресс и сроки всей коллекции.",calendar:"Друг увидит запланированные игры и сроки прохождения по дням."}[scope];
  const isCalendar=scope==="calendar", canName=isCalendar||scope==="library", named=canName&&item?.named;
  const path="/"+encodeURIComponent(state.username)+"/"+scope;
  const options=canName?`<p class="muted">По адресу ${esc(path)} любой, кто знает ник, сможет открыть ${isCalendar?"весь календарь. Фильтр можно переключить.":"всю полку."}</p>${btn(named?"Скрыть адрес по нику":"Включить адрес по нику","namedShare",scope+":"+(named?"off":"on"),named?"quiet":"primary")}`:"";
  const base=item?location.origin+(named?path:"/s/"+item.token+"/"):"";
  let monthQuery=isCalendar?calendarQuery(true):"";
  if(item&&scope==="calendar"){
    const response=await fetch(base+monthQuery,{method:"HEAD",cache:"no-store"});
    if(!response.ok)throw Error("Не удалось загрузить превью календаря.");
    const version=response.headers.get("X-Calendar-Version");
    if(version)monthQuery+="&v="+encodeURIComponent(version);
  }
  const url=base+monthQuery;
  open("Поделиться · "+scopeName,`<div class="stack"><p>${info}</p><p class="muted">Просмотр по ссылке без регистрации. Личные заметки скрыты.</p>${options}${item?`${scope==="calendar"?`<img class="share-preview" alt="Превью календаря для мессенджеров" src="${esc(base+(named?"/":"")+"preview.png"+monthQuery)}">`:""}<label>Ссылка для просмотра<input readonly id="shareurl" value="${esc(url)}"></label><div class="actions">${btn("Скопировать","copy","","primary")}<a class="button" rel="noreferrer" target="_blank" href="${esc(url)}">Посмотреть</a>${btn(canName?"Закрыть доступ":"Отключить","disable",arg,"link danger")}</div>`:btn(canName?"Создать секретную ссылку":"Включить ссылку","enable",arg,canName?"quiet":"primary")}</div>`);
}
function dayGamesFor(g,key){return (g.automatic && g.automatic[0]<=key && (!g.automatic[1]||key<=g.automatic[1])) || g.periods?.some(([a,b])=>a<=key&&b>=key);}
function calendarQuery(pinMonth=false){
  const params=new URLSearchParams(), key=dayKey(month).slice(0,7);
  if(pinMonth || key!==dayKey(new Date()).slice(0,7))params.set("month",key);
  for(const p of [...calendarSelection].sort())params.append("p",platformKeys.get(p)||(platformCodes.has(p)||p.startsWith("~")?"~"+p:p));
  return params.toString()?"?"+params.toString():"";
}
function calendarGames(){
  return calendarSelection.size?state.games.filter(g=>calendarSelection.has(g.platform)):state.games;
}
function calendarFilters(){
  const choices=uniq([...(state.platforms||[]),...state.games.map(g=>g.platform)]);
  const absent=[...calendarSelection].filter(p=>!choices.includes(p));
  return `<div class="calendar-filters" role="group" aria-label="Платформы календаря">${chip("Все","calendarFilter","",!calendarSelection.size)}
    <div class="calendar-choices">${choices.map(p=>chip(p,"calendarFilter",p,calendarSelection.has(p))).join("")}
    ${absent.length?btn("Нет игр · сбросить","calendarFilter"):""}</div></div>`;
}
let calendarMidnightTimer;
function markCalendarDays(){
  clearTimeout(calendarMidnightTimer);
  const cells=app.querySelectorAll(".month .day");
  if(!cells.length && !$("#search"))return;
  const now=new Date(), today=dayKey(now);
  for(const cell of cells){
    const date=cell.dataset.arg;
    cell.classList.toggle("past",date<today);
    if(date===today)cell.setAttribute("aria-current","date");
    else cell.removeAttribute("aria-current");
  }
  const midnight=new Date(now.getFullYear(),now.getMonth(),now.getDate()+1);
  calendarMidnightTimer=setTimeout(()=>{
    if($("#search"))renderList();
    markCalendarDays();
  },midnight-now);
}
document.addEventListener("visibilitychange",()=>{
  if(!document.hidden)markCalendarDays();
});
function chooseMonth(year,focusDirection=0){
  const games=calendarGames();
  const names=new Intl.DateTimeFormat("ru",{month:"long"});
  const yearButton=(step,label)=>`<button data-action="chooseYear" data-arg="${year+step}" data-step="${step}"
    aria-label="${label}" ${year+step<1000||year+step>9999?"disabled":""}>${step<0?"‹":"›"}</button>`;
  const months=Array.from({length:12},(_,i)=>{
    const start=new Date(year,i,1);
    const first=dayKey(start), last=dayKey(new Date(year,i+1,0));
    const overlaps=([a,b])=>a<=last&&(!b||b>=first);
    const count=games.filter(g=>(g.deadline>=first&&g.deadline<=last) ||
      (g.automatic&&overlaps(g.automatic)) || g.periods?.some(overlaps)).length;
    const selected=year===month.getFullYear()&&i===month.getMonth();
    return `<button data-action="goMonth" data-arg="${first}" aria-pressed="${selected}">
      ${names.format(start)}<small>${count?"Игр · "+count:"Свободно"}</small></button>`;
  }).join("");
  open("Выбрать месяц",`<div class="month-year">${yearButton(-1,"Предыдущий год")}
    <strong aria-live="polite">${year}</strong>${yearButton(1,"Следующий год")}</div>
    <div class="month-options">${months}</div>`);
  const focus=focusDirection?inside.querySelector(`[data-arg="${year+focusDirection}"]`):inside.querySelector('[aria-pressed="true"]');
  focus?.focus();
}
function showMonth(date){
  if(date.getFullYear()<1000||date.getFullYear()>9999)return;
  month=date;
  if(token)history.replaceState(null,"",location.pathname+calendarQuery());
  calendar();
}
function calendar(){
  const y=month.getFullYear(),m=month.getMonth(), first=new Date(y,m,1), length=new Date(y,m+1,0).getDate();
  const visible=calendarGames(), scroll=$(".calendar-choices")?.scrollLeft||0;
  const leading=(first.getDay()+6)%7, weeks=Math.ceil((leading+length)/7);
  let cells='<div class="pad"></div>'.repeat(leading);
  for(let n=1;n<=length;n++){
    const key=dayKey(new Date(y,m,n)), games=visible.filter(g=>dayGamesFor(g,key)), deadlines=visible.filter(g=>g.deadline===key);
    const tiles=[...new Map([...games,...deadlines].map(g=>[g.id,g])).values()];
    const artwork=tiles.slice(0,3).map(g=>{
      const due=g.deadline===key;
      return `<span class="date-art${g.cover?"":" no-cover"}" title="${esc(g.title)} · ${esc(g.platform)}${due?" · срок прохождения":""}">${img(g)}<span class="date-caption">${due?'<b aria-label="Срок прохождения">⚑</b> ':""}${esc(g.title)}</span></span>`;
    }).join("");
    cells+=`<button class="day" aria-label="${esc(fmt(key))}, игр: ${games.length}, сроков: ${deadlines.length}" data-action="day" data-arg="${key}"><span class="num">${n}${deadlines.length?' <b class="due" title="Срок прохождения">⚑</b>':""}</span>${tiles.length?`<span class="deck">${artwork}</span>`:""}${tiles.length>3?`<span class="more">+${tiles.length-3}</span>`:""}</button>`;
  }
  cells+='<div class="pad"></div>'.repeat(weeks*7-leading-length);
  app.innerHTML=`<div class="calendar-head"><div><span class="calendar-label">Календарь · ${esc(state.username)}</span><h1><button class="month-title" data-action="chooseMonth" aria-haspopup="dialog" title="Выбрать месяц">${esc(monthTitle())}</button></h1></div><div class="actions">${btn("‹","month","-1")}${btn("Сегодня","month","0")}${btn("›","month","1")}</div></div>${calendarFilters()}<div class="week">${["Пн","Вт","Ср","Чт","Пт","Сб","Вс"].map(x=>`<div>${x}</div>`).join("")}</div><div class="month weeks-${weeks}">${cells}</div>`;
  markCalendarDays();
  const choices=$(".calendar-choices");
  choices.scrollLeft=scroll;
  choices.onwheel=e=>{
    if(!e.ctrlKey && !e.deltaX && choices.scrollWidth>choices.clientWidth)choices.scrollLeft+=e.deltaY;
  };
  $('[data-action="month"][data-arg="-1"]').setAttribute("aria-label","Предыдущий месяц");
  $('[data-action="month"][data-arg="1"]').setAttribute("aria-label","Следующий месяц");
}
function day(key){
  const visible=calendarGames(), games=visible.filter(g=>g.deadline===key||dayGamesFor(g,key));
  const row=g=>{const content=`<span class="day-thumb">${img(g,false)}</span><span>${esc(g.title)}<small>${platformLabel(g.platform)}${g.deadline===key?" · ⚑ Срок прохождения":""}</small></span>`;
    return owner()?`<button class="day-row" data-action="edit" data-arg="${g.id}">${content}</button>`:`<div class="day-row">${content}</div>`;
  };
  open(fmt(key),`<div class="stack">${games.length?games.map(row).join(""):calendarSelection.size?"<p>На выбранных платформах день свободен.</p>":"<p>Свободный игровой день.</p>"}${owner()&&visible.length?`<form id="schedule" class="stack" data-day="${key}"><label>Запланировать игру<select name="game">${visible.map(g=>`<option value="${g.id}">${esc(g.title)} · ${esc(g.platform)}</option>`).join("")}</select></label><p class="error"></p><button class="primary">Добавить на этот день</button></form>`:""}</div>`);
}
document.addEventListener("error",event=>{if(event.target.tagName==="IMG")event.target.classList.add("missing");},true);
document.addEventListener("input",e=>{
  if(e.target.id==="steamSearch"){steamPage=0;clearTimeout(steamSearchTimer);steamSearchTimer=setTimeout(()=>steamRows().catch(err=>notice(err.message)),200);}
  if(e.target.id==="search"){query=e.target.value;renderList();}
  if(e.target.name==="start_override"){
    const f=e.target.form;f.manualStart=!!e.target.value;
    if(f.manualStart)f.querySelector(".reset-start").hidden=false;else refreshPlanStart(f);
  }
  if(e.target.name==="release"&&e.target.form)e.target.form.releaseEdited=true;
  if(e.target.id==="customPlatform"){const f=e.target.form;f.platformEdited=true;setEdition(f,e.target.value.trim());}
  if(e.target.id==="lookup"){clearTimeout(catalogTimer);catalogTimer=setTimeout(searchCatalog,300);}
  if(e.target.dataset.slider){const card=e.target.closest(".game");card.className="game s"+e.target.value;card.querySelector(".progress span").textContent=labels[e.target.value];e.target.setAttribute("aria-valuetext",labels[e.target.value]);}
});
document.addEventListener("change",async e=>{
  if(e.target.form?.id==="editor"&&["deadline","queue"].includes(e.target.name))refreshPlanStart(e.target.form);
  if(e.target.id==="platform"){platform=e.target.value;renderList();}
  if(e.target.id==="queue"){queue=e.target.value;renderList();}
  if(e.target.dataset.slider){
    const slider=e.target, id=Number(slider.dataset.slider), value=Number(slider.value);
    slider.disabled=true;
    try{await api("games/"+id,{progress:value});await refresh();document.querySelector(`[data-slider="${id}"]`)?.focus();}catch(err){notice(err.message);render();}
  }
});
document.addEventListener("submit",async e=>{
  e.preventDefault();const form=e.target,submit=e.submitter;if(submit)submit.disabled=true;
  const fields=Object.fromEntries(new FormData(form));
  try{
    if(form.id==="psnStart"){
      const info=await api("psn/start",fields);
      open("Подключение PlayStation", `<form id="psnVerify" class="stack">
        <ol class="psn-steps">
          <li><strong>Добавь код в профиль Sony</strong>
            <p><a href="https://www.playstation.com/acct/management" target="_blank" rel="noreferrer">Открыть настройки Sony ↗</a> → Profile → About (О себе) → Edit. Добавь код в конец описания и сохрани.</p>
            <div class="actions"><input id="psnCode" aria-label="Код для профиля Sony" readonly value="${esc(info.marker)}">${btn("Скопировать код","copyPsn")}</div>
          </li>
          <li><strong>Обнови трофеи в PSRay</strong>
            <p><a href="https://psray.net/sync?lang=en" target="_blank" rel="noreferrer">Открыть синхронизацию ↗</a>. В поле PSN ID введи <b>${esc(info.handle)}</b>, нажми <b>Submit</b> и дождись <b>Completed</b>.</p>
          </li>
          <li><strong>Вернись сюда</strong><p>После подтверждения код можно убрать из профиля Sony.</p>
            <button class="primary">Проверить код</button>
          </li>
        </ol>
        <p class="error" role="status"></p></form>`);
    }
    if(form.id==="psnVerify"){await api("psn/confirm",{});await connections();notice("Профиль PlayStation подключён");}
    if(form.id==="auth"){
      if(authMode==="reset" && resetParts){fields.uid=resetParts[1];fields.token=resetParts[2];}
      const data=await api("account/"+authMode,fields);
      if(authMode==="register"){pendingEmail=fields.email;authMode="verify";auth();return;}
      if(authMode==="forgot"){resetLifetime=data.lifetime||"";authMode="sent";auth();return;}
      if(authMode==="reset"){resetParts=null;history.replaceState(null,"",location.pathname);notice("Пароль обновлён");}
      pendingEmail="";authMode="login";await refresh();
      if(data.recovery)open("Сохрани резервный код",`<div class="stack"><p>Он понадобится для восстановления без почты. Сохрани его отдельно от пароля.</p><code class="recovery">${esc(data.recovery)}</code>${btn("Сохранил","close","","primary")}</div>`);
    }
    if(form.id==="profileEdit"){
      const kind=form.dataset.kind;
      await api("account/"+kind,fields);
      form.reset();await refresh();profileSettings();
      notice(kind==="nickname"?"Ник сохранён":"Пароль изменён");
    }
    if(form.id==="bindmail"){
      const confirm=form.dataset.confirm==="true"; await api("account/"+(confirm?"bind-verify":"bind"),fields);
      if(confirm){modal.close();pendingEmail="";await refresh();notice("Почта подтверждена");}
      else{pendingEmail=fields.email;mailSettings(true);}
    }
    if(form.id==="editor"){
      fields.start_override=fields.deadline&&form.manualStart?form.elements.start_override.value:"";
      if(form.querySelector("#periods"))fields.periods=[...form.querySelectorAll(".period")].map(r=>{const [a,b]=r.querySelectorAll("input");return [a.value,b.value||a.value];});
      fields.metadata=!!form.info.qid && fields.title===form.originalTitle;
      if(form.info.platforms&&fields.title===form.originalTitle)fields.edition_platforms=form.info.platforms;
      if(!fields.platform)throw Error("Выбери платформу.");
      if(!form.dataset.id){fields.cover=form.dataset.cover;fields.source_id=form.dataset.source;}
      await api("games"+(form.dataset.id?"/"+form.dataset.id:""),fields);modal.close();await refresh();notice("Карточка сохранена");
    }
    if(form.id==="platformSettings"){
      const selected=[...form.querySelectorAll('[aria-pressed="true"]')].map(b=>b.dataset.arg);
      await api("platforms",{platforms:uniq([...selected,$("#extraOwned").value.trim()])});
      modal.close();await refresh();
    }
    if(form.id==="schedule"){
      const g=state.games.find(g=>g.id===Number(fields.game)), key=form.dataset.day;
      await api("games/"+g.id+"/schedule",{day:key});
      await refresh();day(key);
    }
  }catch(err){const box=form.querySelector(".error");if(box)box.textContent=err.message;else notice(err.message);}
  finally{if(submit)submit.disabled=false;}
});
document.addEventListener("click",async e=>{
 const target=e.target.closest("[data-action]");if(!target)return;
 const action=target.dataset.action, arg=target.dataset.arg, game=()=>state.games.find(g=>g.id===Number(arg));
 try{
  switch(action){
    case "auth":if(resetParts){resetParts=null;history.replaceState(null,"",location.pathname);}authMode=arg;if(owner() && arg==="login")render();else auth();break;
    case "copyPsn":{
      const input=$("#psnCode");
      try { await navigator.clipboard.writeText(input.value); target.textContent="Скопировано"; }
      catch { input.focus(); input.select(); target.textContent="Скопируй выделенный код"; }
      break;
    }
    case "psnSetup":psnSetup(arg);break;
    case "connections":await connections();break;
    case "xboxSync":await api("xbox/sync",{});await connections();notice("Обновление в очереди");break;
    case "xboxStart":{const data=await api("xbox/start",{});location.assign(data.url);break;}
    case "xboxConfirm":await api("xbox/confirm",{confirmation:arg});await connections();break;
    case "disconnectPlatform":open("Отключить профиль?",`<p>Данные источника исчезнут из карточек. Сами игры останутся на полке.</p>${btn("Отмена","connections")}${btn("Отключить","disconnectConfirmed",arg,"danger")}`);break;
    case "disconnectConfirmed":await api("connections/"+arg+"/unlink",{});await refresh();await connections();break;
    case "steam":await steamPanel();break;
    case "steamConnect":{target.disabled=true;try{const data=await api("steam/start",{});location.assign(data.url);}finally{target.disabled=false;}break;}
    case "steamSync":{
      target.disabled=true;$("#steamStatus").textContent="Запрашиваем библиотеку Steam…";
      try{await api("steam/sync",{});await refresh();await steamRows();}
      catch(err){if($("#steamStatus"))$("#steamStatus").textContent=err.message;}
      finally{target.disabled=false;}break;}
    case "steamMatches":steamMatches=!steamMatches;steamPage=0;target.setAttribute("aria-pressed",steamMatches);await steamRows();break;
    case "steamPage":steamPage=Math.max(0,steamPage+Number(arg));await steamRows();break;
    case "steamSelect":{target.disabled=true;try{const data=await api("steam/select",{app_id:Number(arg)});await refresh();await steamRows();notice(data.warning||"Данные Steam сохранены");}finally{target.disabled=false;}break;}
    case "steamConfirmUnlink":open("Отключить Steam?",`<div class="stack"><p>Синхронизация остановится. Игры останутся на полке, импортированные часы и достижения будут удалены.</p><div class="actions">${btn("Оставить","steam")}${btn("Отключить Steam","steamUnlink","","danger")}</div></div>`);break;
    case "steamUnlink":await api("steam/unlink",{});modal.close();await refresh();notice("Steam отключён");break;
    case "settings":profileSettings();break;
    case "profileEdit":profileEdit(arg);break;
    case "mailSettings":mailSettings();break;
    case "resend":await api("account/register",{email:pendingEmail});notice("Проверь почту");break;
    case "logout":calendarSelection.clear();await api("account/logout",{});query=platform=queue="";view="library";authMode="login";await refresh();break;
    case "close":modal.close();break;
    case "view":view=arg;render();break;
    case "calendarFilter":{
      if(!arg)calendarSelection.clear();
      else if(!calendarSelection.delete(arg))calendarSelection.add(arg);
      if(token)history.replaceState(null,"",location.pathname+calendarQuery());
      calendar();
      [...document.querySelectorAll('[data-action="calendarFilter"]')].find(b=>b.dataset.arg===arg)?.focus({preventScroll:true});
      break;}
    case "chooseMonth":chooseMonth(month.getFullYear());break;
    case "chooseYear":{
      const year=Number(arg);
      chooseMonth(year,Number(target.dataset.step));
      break;
    }
    case "goMonth":
      modal.close();
      showMonth(new Date(arg+"T12:00:00"));
      $(".month-title").focus({preventScroll:true});
      break;
    case "month":
      showMonth(arg==="0"?new Date():new Date(month.getFullYear(),month.getMonth()+Number(arg),1));
      if(e.detail===0)app.querySelector(`[data-action="month"][data-arg="${arg}"]`).focus({preventScroll:true});
      break;
    case "day":day(arg);break;
    case "add":add();break;
    case "manual":editor({title:$("#lookup")?.value||""});break;
    case "pick":{
      const hit=hits[Number(arg)];
      const siblings=hit.source_id.startsWith("igdb:")?hits.filter(x=>x.source_id.split(":").slice(0,2).join(":")===hit.source_id.split(":").slice(0,2).join(":")):[hit];
      editor({...hit,catalog_info:hit.catalog_info||{platforms:uniq(siblings.map(x=>x.platform)),releases:Object.fromEntries(siblings.filter(x=>x.release).map(x=>[x.platform,x.release]))}});
      break;}
    case "edit":editor(game());break;
    case "autoStart":target.form.manualStart=false;refreshPlanStart(target.form);break;
    case "platformSettings":platformSettings();break;
    case "toggleLane":toggleLane(arg);break;
    case "shuffle":chooseGame(Number(arg));break;
    case "resetShelf":platform=query=queue="";library();$("#search").focus();break;
    case "jumpDeadline":{
      const selected=game();
      month=new Date(selected.deadline+"T12:00:00");
      if(calendarSelection.size)calendarSelection.add(selected.platform);
      modal.close();
      view="calendar";
      render();
      const cell=app.querySelector(`.day[data-arg="${selected.deadline}"]`);
      cell?.focus({preventScroll:true});
      day(selected.deadline);
      break;
    }
    case "filterPlatform":{
      platform=arg;
      const scroll=target.parentElement.scrollLeft;
      library();
      $(".platformbar").scrollLeft=scroll;
      if(e.detail===0)$(".platformbar [aria-pressed=true]").focus();
      break;
    }
    case "toggleOwned":target.setAttribute("aria-pressed",target.getAttribute("aria-pressed")!=="true");break;
    case "otherEdition":{const f=target.form;f.platformEdited=true;f.elements.platform.value=arg;editorPlatforms(f,{},f.info);$("#customPlatform").value="";setEdition(f,arg);break;}
    case "edition":{const f=target.form;f.platformEdited=true;$("#customPlatform").value="";setEdition(f,arg);break;}
    case "period":addPeriod();break;
    case "dropPeriod":target.closest(".period").remove();break;
    case "namedShare":{
      const [scope,choice]=arg.split(":");
      await api("sharing",{scope,enabled:true,named:choice==="on"});await refresh();await sharing(scope);break;}
    case "share":await sharing(arg);break;
    case "enable":case "disable":{
      const [scope,id]=arg.split(":");await api("sharing",{scope,game_id:Number(id)||null,enabled:action==="enable"});await refresh();await sharing(arg);break;}
    case "copy":{
      const input=$("#shareurl");input.select();try{await navigator.clipboard.writeText(input.value);notice("Ссылка скопирована");}catch{notice("Ссылка выделена для копирования");}break;}
    case "confirmDelete":open("Удалить игру?",`<div class="stack"><p>${esc(game().title)} исчезнет с полки и из календаря. Её ссылка перестанет работать.</p><div class="actions">${btn("Оставить","edit",arg)}${btn("Удалить","delete",arg,"danger")}</div></div>`);break;
    case "delete":await api("games/"+arg+"/delete",{});modal.close();await refresh();break;
  }
 }catch(err){notice(err.message);}
});
let dragged=null,dropHint=null,touchDrag=null,holdTimer;
const controls="button,input,textarea,select,a,summary,label";
function clearHint(){
  if(dropHint)dropHint.node.classList.remove(dropHint.marker);
  dropHint=null;
}
function endDrag(){
  clearTimeout(holdTimer);pressedCard=null;clearHint();
  dragged?.classList.remove("dragging");dragged=null;touchDrag=null;
}
function locateDrop(node,x,y){
  const lane=node?.closest("[data-lane]");
  if(!lane||!dragged){clearHint();return;}
  let anchor=node.closest("[data-game]");
  // The gutter between two cards belongs to their nearest edge.
  if(!anchor&&node.matches(".lane-cards")){
    let nearest=Infinity;
    for(const card of node.children){
      const r=card.getBoundingClientRect();
      const distance=Math.hypot(Math.max(r.left-x,0,x-r.right),Math.max(r.top-y,0,y-r.bottom));
      if(distance<nearest){nearest=distance;anchor=card;}
    }
  }
  if(anchor===dragged){clearHint();return;}
  let edge="lane";
  if(anchor){
    const r=anchor.getBoundingClientRect();
    const dx=(x-r.left)/r.width-.5,dy=(y-r.top)/r.height-.5;
    edge=Math.abs(dx)>=Math.abs(dy)?(dx<0?"left":"right"):(dy<0?"top":"bottom");
  }
  const target=anchor||lane,marker="drop-"+edge;
  if(dropHint?.node===target&&dropHint.marker===marker)return;
  clearHint();
  dropHint={node:target,marker,lane:lane.dataset.lane,anchor:anchor?Number(anchor.dataset.game):null,after:edge==="right"||edge==="bottom"};
  target.classList.add(marker);
}
async function moveCard(id,target){
  try{await api("games/"+id+"/move",{lane:target.lane,anchor:target.anchor,after:target.after});await refresh();
    const card=$(`[data-game="${id}"]`);
    if(!card)notice("Перемещено в «"+lanes[target.lane]+"»");
    (card||$(`[data-action="toggleLane"][data-arg="${target.lane}"]`))?.focus({preventScroll:true});
  }catch(err){notice(err.message);await refresh();}
}
function finishDrop(){
  const target=dropHint,id=dragged?.dataset.game;
  endDrag();if(target&&id)moveCard(id,target);
}
let pressedCard=null;
document.addEventListener("pointerdown",e=>{pressedCard=e.target.closest(controls)?null:e.target.closest("[data-game]");});
document.addEventListener("dragstart",e=>{
  const card=pressedCard;
  if(!owner()||!card?.isConnected){e.preventDefault();return;}
  dragged=card;card.classList.add("dragging");e.dataTransfer.effectAllowed="move";
  e.dataTransfer.setData("text/plain",card.dataset.game);
});
document.addEventListener("dragover",e=>{
  if(!dragged)return;
  if(!e.target.closest("[data-lane]")){clearHint();return;}
  e.preventDefault();locateDrop(e.target,e.clientX,e.clientY);
});
document.addEventListener("drop",e=>{if(dragged){e.preventDefault();locateDrop(e.target,e.clientX,e.clientY);finishDrop();}});
document.addEventListener("dragend",endDrag);
document.addEventListener("touchstart",e=>{
  if(!owner()||e.touches.length!==1||e.target.closest(controls))return;
  const card=e.target.closest("[data-game]");if(!card)return;
  const t=e.touches[0];touchDrag={x:t.clientX,y:t.clientY};
  holdTimer=setTimeout(()=>{dragged=card;card.classList.add("dragging");},350);
},{passive:true});
document.addEventListener("touchmove",e=>{
  if(!touchDrag)return;
  const t=e.touches[0];
  if(!dragged){if(Math.hypot(t.clientX-touchDrag.x,t.clientY-touchDrag.y)>9)endDrag();return;}
  e.preventDefault();
  if(t.clientY<65||t.clientY>innerHeight-65)window.scrollBy(0,t.clientY<65?-22:22);
  locateDrop(document.elementFromPoint(t.clientX,t.clientY),t.clientX,t.clientY);
},{passive:false});
document.addEventListener("touchend",e=>{
  if(!dragged){endDrag();return;}
  const t=e.changedTouches[0];locateDrop(document.elementFromPoint(t.clientX,t.clientY),t.clientX,t.clientY);finishDrop();
});
document.addEventListener("touchcancel",endDrag);
document.addEventListener("contextmenu",e=>{if(touchDrag||dragged)e.preventDefault();});
document.addEventListener("keydown",e=>{
  if(e.key==="/" && !modal.open && !e.ctrlKey && !e.metaKey && !e.altKey &&
     !e.target.closest("input,textarea,select,[contenteditable]") && $("#search")){
    e.preventDefault();
    $("#search").select();
    return;
  }
  if(!e.altKey||!owner()||!e.target.matches("[data-game]")||!e.key.startsWith("Arrow"))return;
  const card=e.target,lane=card.closest("[data-lane]").dataset.lane;
  const keys=Object.keys(lanes);
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){
    const next=keys[keys.indexOf(lane)+(e.key==="ArrowLeft"?-1:1)];
    if(next){e.preventDefault();moveCard(card.dataset.game,{lane:next,anchor:null});}
  }else{
    const after=e.key==="ArrowDown",anchor=after?card.nextElementSibling:card.previousElementSibling;
    if(anchor){e.preventDefault();moveCard(card.dataset.game,{lane,anchor:Number(anchor.dataset.game),after});}
  }
});

refresh().then(async()=>{
  if(!token&&owner()&&location.hash.startsWith("#xbox")){
    const confirm=location.hash==="#xbox-confirm";
    history.replaceState(null,"",location.pathname);
    if(confirm){
      const data=await api("xbox/confirm");
      open("Подключить Xbox?",`<p>Добавить прогресс профиля <strong>${esc(data.handle)}</strong> на твою полку?</p>${btn("Отмена","connections")}${btn("Да, это мой профиль","xboxConfirm",data.confirmation,"primary")}`);
    }else{await connections();notice("Подтверди вход в Xbox ещё раз.");}
    return;
  }
  if(token||!location.hash.startsWith("#steam"))return;
  const result=location.hash.slice(1);
  history.replaceState(null,"",location.pathname);
  const messages={"steam-linked":"Профиль Steam подтверждён","steam-login":"Войди в Game Hub и подключи Steam ещё раз.","steam-cancel":"Подключение отменено","steam-expired":"Подтверди Steam ещё раз: срок запроса истёк или подпись не прошла проверку.","steam-conflict":"Этот профиль уже подключён к аккаунту Game Hub.","steam-unavailable":"Steam не ответил. Попробуй подключиться ещё раз."};
  if(owner()){await steamPanel();if(result==="steam-linked")$('[data-action="steamSync"]')?.click();}
  if(messages[result])notice(messages[result]);
}).catch(err=>{app.textContent=err.message;app.setAttribute("aria-busy","false");});
})();
