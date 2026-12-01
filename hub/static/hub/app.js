(function app(){
"use strict";
const $ = selector => document.querySelector(selector);
const app = $("#app"), modal = $("#modal"), inside = $("#inside");
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const labels = ["Не начата","Играю","Сюжет пройден","🏆 Закрыта на 100%"];
const queues = ["В очереди","Следующая","Приоритет","Отложена","Кандидат"];
const token = location.pathname.match(/^\/s\/([\w-]+)\/$/)?.[1];
let state, view="library", query="", platform="", queue="", authMode="login", month=new Date(), timer;
let pendingEmail="", resetLifetime="";
let resetParts=location.hash.match(/^#reset\/([A-Za-z0-9_-]+)\/([A-Za-z0-9-]+)$/);
if(resetParts)authMode="reset";
const sharedMonth=new URLSearchParams(location.search).get("month");
if(token && /^[1-9]\d{3}-(0[1-9]|1[0-2])$/.test(sharedMonth||""))month=new Date(sharedMonth+"-01T12:00:00");
const owner = () => state.mode==="owner";
const btn = (label, action, arg="", cls="quiet") => `<button type="button" class="${cls}" data-action="${action}" data-arg="${esc(arg)}">${esc(label)}</button>`;
const img = (game, lazy=true) => game.cover ? `<img alt="" ${lazy?'loading="lazy"':''} decoding="async" referrerpolicy="no-referrer" src="${esc(game.cover)}">` : "";
const opt = (value, current) => `<option value="${esc(value)}"${value===current?" selected":""}>${esc(value)}</option>`;
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
const fmt = s => s ? new Intl.DateTimeFormat("ru",{day:"numeric",month:"short",year:"numeric"}).format(new Date(s+"T12:00:00")) : "";
const monthTitle = () => new Intl.DateTimeFormat("ru",{month:"long",year:"numeric"}).format(month);
function notice(text){$("#notice").textContent=text; clearTimeout(timer);timer=setTimeout(()=>$("#notice").textContent="",4500);}
async function api(path, body){
  const options={credentials:"same-origin",headers:{Accept:"application/json"}};
  if(body!==undefined){
    const csrf=document.cookie.split("; ").find(x=>x.startsWith("csrftoken="))?.slice(10);
    options.method="POST";options.headers["Content-Type"]="application/json";options.headers["X-CSRFToken"]=csrf||"";options.body=JSON.stringify(body);
  }
  const res=await fetch("/api/"+path+"/",options);
  const data=await res.json().catch(()=>({}));
  if(!res.ok) throw Error(data.error||`Запрос не выполнен (${res.status}). Обнови страницу и попробуй снова.`);
  return data;
}
async function refresh(){state=await api(token?"shared/"+token:"state");if(token)view=state.mode==="calendar"?"calendar":"library";render();}
function open(title,html){
  inside.innerHTML=`<div class="dialoghead"><h2>${esc(title)}</h2>${btn("✕","close","","quiet close")}</div>${html}`;
  inside.querySelector(".close").setAttribute("aria-label","Закрыть");
  modal.setAttribute("aria-label",title);if(!modal.open)modal.showModal();
}
function render(){
  document.title=(state.mode==="guest"?"Игровая полка":(view==="calendar"?"Календарь":"Полка")+" · "+state.username)+" | Game Hub";
  app.setAttribute("aria-busy","false");
  $("#nav").innerHTML=owner()?btn("Полка","view","library",view==="library"?"active":"quiet")+btn("Календарь","view","calendar",view==="calendar"?"active":"quiet"):"";
  $("#account").innerHTML=owner()?`${btn(state.email?state.username:"Привязать почту","mailSettings","","quiet")}${btn("Выйти","logout","","link")}`:token?'<a class="button" href="/">Мой Game Hub</a>':"";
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
function card(g){
  return `<article class="game s${g.progress}" data-game="${g.id}"><div class="art"><span aria-hidden="true">✦</span>${img(g)}</div><div class="body"><div class="meta"><span>${esc(g.platform)}</span><span class="queue">${esc(g.queue||"")}</span></div><h3>${esc(g.title)}</h3><div class="progress"><span>${labels[g.progress]}</span>${owner()?`<input type="range" min="0" max="3" step="1" value="${g.progress}" aria-label="Прогресс — ${esc(g.title)}" aria-valuetext="${labels[g.progress]}" data-slider="${g.id}">`:""}</div>${g.deadline?`<small class="muted">⚑ До ${fmt(g.deadline)}</small>`:""}<div class="actions">${btn(owner()?"Изменить":"Подробнее","edit",g.id)}${owner()?btn("Ссылка","share","card:"+g.id,"link"):""}</div></div></article>`;
}
function library(){
  const solo=state.mode==="card";
  const title=owner()?"Моя полка":solo?"Карточка игры":"Полка · "+state.username;
  const games=state.games;
  const playing=games.filter(g=>g.progress===1 && g.queue!=="Отложена");
  app.innerHTML=`<div class="heading"><div><h1>${esc(title)}</h1><p class="sub">${solo?esc(state.username):"Игр в коллекции · "+games.length}</p></div>${owner()?`<div class="actions">${btn("Поделиться","share","library")}${btn("＋ Добавить игру","add","","primary")}</div>`:""}</div>
  ${!solo&&playing.length?`<div class="sectionhead"><h2>Сейчас играю</h2></div><div class="grid featured">${playing.map(card).join("")}</div>`:""}
  ${!solo&&games.length?`<div class="sectionhead"><h2>Коллекция</h2></div><div class="tools"><input type="search" id="search" aria-label="Поиск по полке" placeholder="Найти на полке…" value="${esc(query)}"><select id="platform" aria-label="Платформа"><option value="">Все платформы</option>${[...new Set(games.map(g=>g.platform))].sort().map(p=>opt(p,platform)).join("")}</select><select id="queue" aria-label="Очередь"><option value="">Вся очередь</option>${queues.map(q=>opt(q,queue)).join("")}</select></div>`:""}<div id="list"></div>`;
  renderList();
}
function renderList(){
  const games=state.games.filter(g=>(!platform||g.platform===platform)&&(!queue||g.queue===queue)&&g.title.toLocaleLowerCase().includes(query.toLocaleLowerCase()));
  $("#list").innerHTML=games.length?`<div class="grid">${games.map(card).join("")}</div>`:`<div class="empty">${state.games.length?"Игр с такими фильтрами нет.":owner()?"На полке пока пусто. Добавь первую игру.":"Полка пока пуста."}</div>`;
}
function editor(g={}){
  if(!owner()){
    open(g.title,`<div class="stack"><div class="art">${img(g,false)}</div><p>${esc(g.platform)} · ${labels[g.progress]}</p><p>Релиз · ${esc(g.release||"Дата не объявлена")}</p>${g.deadline?`<p>Пройти до ${fmt(g.deadline)}</p>`:""}</div>`);return;
  }
  open(g.id?"Карточка игры":"Новая карточка",`<form id="editor" class="stack"><label>Название<input name="title" maxlength="220" required value="${esc(g.title)}"></label><div class="two"><label>Платформа<input name="platform" maxlength="90" required list="platforms" value="${esc(g.platform)}"></label><datalist id="platforms">${["ПК","ПК / VR","PS5","PS5 Pro","Xbox Series","Switch","Switch 2"].map(p=>opt(p,"")).join("")}</datalist><label>Релиз<input name="release" maxlength="100" placeholder="Дата не объявлена" value="${esc(g.release)}"></label></div><div class="two"><label>Очередь<select name="queue">${queues.map(q=>opt(q,g.queue||queues[0])).join("")}</select></label><label>Хочу пройти до<input type="date" name="deadline" value="${esc(g.deadline)}"></label></div><label>Личная заметка<textarea name="note" maxlength="1200">${esc(g.note)}</textarea></label><div class="field">Игровые дни<div id="periods" class="stack"></div><div class="actions">${btn("＋ Период или день","period")}</div></div><p class="error" role="alert"></p><div class="actions"><button class="primary">Сохранить</button>${g.id?btn("Удалить игру","confirmDelete",g.id,"link danger"):""}</div></form>`);
  const form=$("#editor");form.dataset.id=g.id||"";form.dataset.cover=g.cover||"";form.dataset.source=g.source_id||"";
  (g.periods||[]).forEach(([a,b])=>addPeriod(a,b));
}
function addPeriod(a="",b=""){
  const row=document.createElement("div");row.className="period";row.innerHTML=`<label>С<input type="date" required value="${esc(a)}"></label><label>По включительно<input type="date" value="${esc(b)}"></label>${btn("×","dropPeriod")}`;row.lastElementChild.setAttribute("aria-label","Убрать период");$("#periods").append(row);
}
let hits=[],catalogSeq=0,catalogTimer;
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
    if(hits.length){
      const steam=hits[0].source_id.startsWith("steam:");
      $("#catalogCredit").innerHTML=steam?'Каталог <a href="https://store.steampowered.com/" target="_blank" rel="noreferrer">Steam</a> · ПК. Игру для другой платформы можно добавить вручную.':'Каталог и обложки · <a href="https://www.igdb.com/" target="_blank" rel="noreferrer">IGDB</a>';
    }
    $("#results").innerHTML=hits.map((g,i)=>`<button type="button" class="result" data-action="pick" data-arg="${i}"><span class="thumb">${img(g)}</span><span>${esc(g.title)}<small>${esc(g.platform)} · ${esc(g.release||"Дата не объявлена")} · ${g.source_id?.startsWith("steam:")?"Steam":"IGDB"}</small></span></button>`).join("");
    if(!hits.length)$("#results").textContent=data.error|| (data.unavailable?"Каталог временно недоступен. Игру можно добавить вручную.":"Совпадений пока нет.");
  }catch{if(seq===catalogSeq&&$("#results"))$("#results").textContent="Не удалось загрузить каталог.";}
}
function sharing(arg){
  const [scope,id]=arg.split(":"), game_id=Number(id)||null;
  const item=state.shares.find(s=>s.scope===scope && s.game_id===game_id);
  const scopeName={card:"Карточка",library:"Полка",calendar:"Календарь"}[scope];
  const info={card:"Друг увидит игру, платформу, релиз, прогресс и срок прохождения.",library:"Друг увидит игры, очередь, платформы, релизы, прогресс и сроки всей коллекции.",calendar:"Друг увидит запланированные игры и сроки прохождения по дням."}[scope];
  const monthQuery=scope==="calendar"?"?month="+dayKey(new Date(month.getFullYear(),month.getMonth(),1)).slice(0,7):"";
  const base=item?location.origin+"/s/"+item.token+"/":"";
  const url=base+monthQuery;
  open("Поделиться · "+scopeName,`<div class="stack"><p>${info}</p><p class="muted">Просмотр по ссылке без регистрации. Личные заметки скрыты.</p>${item?`${scope==="calendar"?`<img class="share-preview" alt="Превью календаря для мессенджеров" src="${esc(base+"preview.png"+monthQuery)}">`:""}<label>Ссылка для просмотра<input readonly id="shareurl" value="${esc(url)}"></label><div class="actions">${btn("Скопировать","copy","","primary")}<a class="button" rel="noreferrer" target="_blank" href="${esc(url)}">Посмотреть</a>${btn("Отключить","disable",arg,"link danger")}</div>`:btn("Включить ссылку","enable",arg,"primary")}</div>`);
}
function dayGames(key){return state.games.filter(g=>g.periods?.some(([a,b])=>a<=key&&b>=key));}
function calendar(){
  const y=month.getFullYear(),m=month.getMonth(), first=new Date(y,m,1), length=new Date(y,m+1,0).getDate(), today=dayKey(new Date());
  let cells='<div class="pad"></div>'.repeat((first.getDay()+6)%7);
  for(let n=1;n<=length;n++){
    const key=dayKey(new Date(y,m,n)), games=dayGames(key), deadlines=state.games.filter(g=>g.deadline===key);
    const tiles=[...new Map([...games,...deadlines].map(g=>[g.id,g])).values()];
    const artwork=tiles.slice(0,3).map(g=>{
      const due=g.deadline===key;
      return `<span class="date-art${g.cover?"":" no-cover"}" title="${esc(g.title)}${due?" · срок прохождения":""}">${img(g)}<span class="date-caption">${due?'<b aria-label="Срок прохождения">⚑</b> ':""}${esc(g.title)}</span></span>`;
    }).join("");
    cells+=`<button class="day${key===today?" today":""}" aria-label="${esc(fmt(key))}, игр: ${games.length}, сроков: ${deadlines.length}" data-action="day" data-arg="${key}"><span class="num">${n}</span>${artwork}${tiles.length>3?`<span class="more">Ещё ${tiles.length-3}</span>`:""}</button>`;
  }
  app.innerHTML=`<div class="heading"><div><h1>Календарь</h1><p class="sub">${owner()?"Игровые дни и сроки прохождения":esc(state.username)}</p></div>${owner()?btn("Поделиться","share","calendar"):""}</div><div class="sectionhead"><h2>${esc(monthTitle())}</h2><div class="actions">${btn("Назад","month","-1")}${btn("Сегодня","month","0")}${btn("Далее","month","1")}</div></div><div class="week">${["Пн","Вт","Ср","Чт","Пт","Сб","Вс"].map(x=>`<div>${x}</div>`).join("")}</div><div class="month">${cells}</div>`;
}
function day(key){
  const games=dayGames(key),deadlines=state.games.filter(g=>g.deadline===key);
  const row=g=>{const content=`<span class="day-thumb">${img(g,false)}</span><span>${esc(g.title)}<small>${esc(g.platform)}</small></span>`;
    return owner()?`<button class="day-row" data-action="edit" data-arg="${g.id}">${content}</button>`:`<div class="day-row">${content}</div>`;
  };
  open(fmt(key),`<div class="stack">${games.length?games.map(row).join(""):"<p>Свободный игровой день.</p>"}${deadlines.length?"<strong>Хочу пройти до этого дня</strong>"+deadlines.map(row).join(""):""}${owner()&&state.games.length?`<form id="schedule" class="stack" data-day="${key}"><label>Запланировать игру<select name="game">${state.games.map(g=>`<option value="${g.id}">${esc(g.title)} · ${esc(g.platform)}</option>`).join("")}</select></label><p class="error"></p><button class="primary">Добавить на этот день</button></form>`:""}</div>`);
}
document.addEventListener("error",event=>{if(event.target.tagName==="IMG")event.target.classList.add("missing");},true);
document.addEventListener("input",e=>{
  if(e.target.id==="search"){query=e.target.value;renderList();}
  if(e.target.id==="lookup"){clearTimeout(catalogTimer);catalogTimer=setTimeout(searchCatalog,300);}
  if(e.target.dataset.slider){const card=e.target.closest(".game");card.className="game s"+e.target.value;card.querySelector(".progress span").textContent=labels[e.target.value];e.target.setAttribute("aria-valuetext",labels[e.target.value]);}
});
document.addEventListener("change",async e=>{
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
    if(form.id==="auth"){
      if(authMode==="reset" && resetParts){fields.uid=resetParts[1];fields.token=resetParts[2];}
      const data=await api("account/"+authMode,fields);
      if(authMode==="register"){pendingEmail=fields.email;authMode="verify";auth();return;}
      if(authMode==="forgot"){resetLifetime=data.lifetime||"";authMode="sent";auth();return;}
      if(authMode==="reset"){resetParts=null;history.replaceState(null,"",location.pathname);notice("Пароль обновлён");}
      pendingEmail="";authMode="login";await refresh();
      if(data.recovery)open("Сохрани резервный код",`<div class="stack"><p>Он понадобится для восстановления без почты. Сохрани его отдельно от пароля.</p><code class="recovery">${esc(data.recovery)}</code>${btn("Сохранил","close","","primary")}</div>`);
    }
    if(form.id==="bindmail"){
      const confirm=form.dataset.confirm==="true"; await api("account/"+(confirm?"bind-verify":"bind"),fields);
      if(confirm){modal.close();pendingEmail="";await refresh();notice("Почта подтверждена");}
      else{pendingEmail=fields.email;mailSettings(true);}
    }
    if(form.id==="editor"){
      fields.periods=[...form.querySelectorAll(".period")].map(r=>{const [a,b]=r.querySelectorAll("input");return [a.value,b.value||a.value];});
      if(!form.dataset.id){fields.cover=form.dataset.cover;fields.source_id=form.dataset.source;}
      await api("games"+(form.dataset.id?"/"+form.dataset.id:""),fields);modal.close();await refresh();notice("Карточка сохранена");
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
    case "mailSettings":mailSettings();break;
    case "resend":await api("account/register",{email:pendingEmail});notice("Проверь почту");break;
    case "logout":await api("account/logout",{});query=platform=queue="";view="library";authMode="login";await refresh();break;
    case "close":modal.close();break;
    case "view":view=arg;render();break;
    case "month":month=arg==="0"?new Date():new Date(month.getFullYear(),month.getMonth()+Number(arg),1);calendar();break;
    case "day":day(arg);break;
    case "add":add();break;
    case "manual":editor({title:$("#lookup")?.value||""});break;
    case "pick":editor(hits[Number(arg)]);break;
    case "edit":editor(game());break;
    case "period":addPeriod();break;
    case "dropPeriod":target.closest(".period").remove();break;
    case "share":sharing(arg);break;
    case "enable":case "disable":{
      const [scope,id]=arg.split(":");await api("sharing",{scope,game_id:Number(id)||null,enabled:action==="enable"});await refresh();sharing(arg);break;}
    case "copy":{
      const input=$("#shareurl");input.select();try{await navigator.clipboard.writeText(input.value);notice("Ссылка скопирована");}catch{notice("Ссылка выделена для копирования");}break;}
    case "confirmDelete":open("Удалить игру?",`<div class="stack"><p>${esc(game().title)} исчезнет с полки и из календаря. Её ссылка перестанет работать.</p><div class="actions">${btn("Оставить","edit",arg)}${btn("Удалить","delete",arg,"danger")}</div></div>`);break;
    case "delete":await api("games/"+arg+"/delete",{});modal.close();await refresh();break;
  }
 }catch(err){notice(err.message);}
});
refresh().catch(err=>{app.textContent=err.message;app.setAttribute("aria-busy","false");});
})();
