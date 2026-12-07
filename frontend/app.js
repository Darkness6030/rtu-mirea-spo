import { api } from "./api.js";

const app = document.querySelector("#app");
const account = document.querySelector("#account");
const statusLine = document.querySelector("#status");
const key = "track-vote.session";
const labels = { open:"Открыто", draft:"Черновик", closed:"Завершено", archived:"Архив", active:"Активен", blocked:"Заблокирован", hidden:"Скрыт" };
const eventState = { draft:["open", "Открыть мероприятие"], open:["closed", "Завершить мероприятие"], closed:["archived", "Архивировать"] };
const roundState = { draft:["open", "Открыть раунд"], open:["closed", "Закрыть голосование"] };
const empty = text => el("p", {class:"meta empty-state"}, text);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k,v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.flat().filter(x => x !== null && x !== undefined && x !== false));
  return node;
}

function readSession() {
  try {
    const value = JSON.parse(sessionStorage.getItem(key));
    return value?.token && ["admin", "participant"].includes(value.role) ? value : null;
  } catch {
    return null;
  }
}

const state = {
  session:readSession(), events:[], eid:null, current:null, tab:"tracks",
  invite:null, share:null, query:"", matches:[], hasSearched:false,
  roundId:null, cards:[], results:[], playing:null, skippedCard:null, eventGeneration:0, roundGeneration:0
};
let searchController;
let feedbackGeneration = 0;
let invitationGeneration = 0;

function say(text = "", kind = "success") {
  statusLine.classList.toggle("error", kind === "error");
  for (const type of ["success","error","pending"]) {
    statusLine.classList.toggle(`status-${type}`, type === kind && Boolean(text));
  }
  statusLine.textContent = text;
}

function controlKey(node) {
  if (node.dataset.focus) return node.dataset.focus;
  const formId = node.form?.dataset.form;
  if (!formId || !node.name) return null;
  const option = node.type === "checkbox" ? `:${node.value}` : "";
  return `${formId}:${node.name}${option}`;
}

function restoreFocus(previous, key, fallback = false) {
  if (!previous || (document.activeElement && document.activeElement !== document.body)) return;
  const replacement = key && [...document.querySelectorAll("button,input,textarea,summary")]
    .find(node => controlKey(node) === key);
  const target = previous.isConnected && !previous.disabled ? previous : replacement;
  if (target && !target.disabled && target.getClientRects().length) {
    target.focus({preventScroll:true});
  }
  if (fallback && document.activeElement === document.body) {
    app.querySelector("h1")?.focus({preventScroll:true});
  }
}

function drafts() {
  const values = new Map();
  for (const form of app.querySelectorAll("form[data-form]:not([aria-busy=true])")) {
    for (const node of form.querySelectorAll("input,textarea")) {
      if (!node.readOnly && !node.disabled && node.type !== "password") {
        values.set(controlKey(node), node.type === "checkbox" ? node.checked : node.value);
      }
    }
  }
  return values;
}

function session(value) {
  clearEvent();
  state.session = value;
  state.events = [];
  state.eid = value?.eventId ?? null;
  state.current = null;
  state.share = null;
  state.invite = null;
  state.roundId = null;
  state.tab = "tracks";
  if (value) sessionStorage.setItem(key, JSON.stringify(value));
  else sessionStorage.removeItem(key);
}

async function action(control, work, {authenticated = Boolean(state.session)} = {}) {
  const previousFocus = document.activeElement !== document.body ? document.activeElement : null;
  const focusKey = previousFocus && controlKey(previousFocus);
  const controls = control?.matches("form") ? Array.from(control.elements) : control ? [control] : [];
  const previous = controls.map(item => item.disabled);
  control?.setAttribute("aria-busy", "true");
  for (const item of controls) item.disabled = true;
  const feedback = ++feedbackGeneration;
  say("Загрузка…", "pending");
  try {
    const message = await work();
    if (feedback === feedbackGeneration) say(message ?? "");
  } catch (error) {
    if (error.name === "AbortError") {
      if (feedback === feedbackGeneration) say();
      return;
    }
    if (error.status === 401 && authenticated) {
      session(null);
      render();
    }
    if (feedback === feedbackGeneration) say(error.message, "error");
  } finally {
    controls.forEach((item, index) => { item.disabled = previous[index]; });
    control?.removeAttribute("aria-busy");
    if (feedback === feedbackGeneration) restoreFocus(previousFocus, focusKey, true);
  }
}

function button(text, fn, options = {}) {
  const {alt, ...attrs} = options;
  return el("button", {type:"button", class:alt ? "alt" : null, "data-focus":text, onclick:fn, ...attrs}, text);
}

function field(title, name, attrs = {}, tag = "input") {
  const control = el(tag, {name, ...attrs});
  if (tag === "textarea" && attrs.value !== undefined) control.value = attrs.value;
  return el("label", {}, el("span", {class:"field-title"}, title), control);
}

function disclosure(title, content, id) {
  return el("details", {"data-disclosure":id},
    el("summary", {"data-focus":id}, title), content);
}

function dateValue(value) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function readDate(values, name) {
  const value = values.get(name);
  return value ? new Date(value).toISOString() : null;
}

function submit(text) {
  return el("button", {type:"submit", "data-focus":text}, text);
}

function form(fields, work, {id, ...options} = {}) {
  return el("form", {"data-form":id, onsubmit:event => {
    event.preventDefault();
    const target = event.currentTarget;
    const values = new FormData(target);
    void action(target, () => work(values, target), options);
  }}, fields);
}

function post(path, data, headers) { return api(path, {method:"POST", data, headers}); }
function request(path, method = "GET", data, signal) {
  return api(path, {method, data, signal, token: state.session?.token});
}
function isAdmin() { return state.session?.role === "admin"; }
function path(suffix = "") { return `/events/${state.eid}${suffix}`; }
function pill(status) { return el("span", {class:"pill", "data-status":status}, labels[status] ?? status); }
function panel(title, ...content) { return el("section", {class:"panel stack"}, el("h2", {}, title), ...content); }
function ul(rows, fallback) { return rows.length ? el("ul", {class:"list"}, rows) : empty(fallback); }
function line(...contents) { return el("li", {class:"line toolbar"}, contents); }

function clearEvent() {
  state.skippedCard = null;
  searchController?.abort();
  state.eventGeneration++;
  state.roundGeneration++;
  state.current = null;
  state.share = null;
  state.tab = "tracks";
  state.query = "";
  state.matches = [];
  state.hasSearched = false;
  state.roundId = null;
  state.cards = [];
  state.results = [];
  state.playing = null;
}

async function refreshEvents() {
  const active = state.session;
  if (!isAdmin()) return;
  const events = await request("/events");
  if (state.session !== active) return;
  state.events = events;
  if (state.eid && !state.events.some(event => event.id === state.eid)) {
    state.eid = null;
    clearEvent();
  }
}

async function loadEvent(id = state.eid) {
  if (!state.session) return;
  const change = id !== state.eid;
  if (change) clearEvent();
  state.eid = id;
  state.session.eventId = id;
  sessionStorage.setItem(key, JSON.stringify(state.session));
  if (!id) { render(); return; }
  const generation = ++state.eventGeneration;
  if (change) render();
  const [detail, tracks, rounds, invites, participants, profile] = await Promise.all([
    request(path()), request(path("/tracks")), request(path("/rounds")),
    isAdmin() ? request(path("/invites")) : [],
    isAdmin() ? request(path("/participants")) : [],
    isAdmin() ? null : request(path("/profile"))
  ]);
  if (generation !== state.eventGeneration || id !== state.eid || !state.session) return;
  state.current = { ...detail, tracks, rounds, invites, participants, profile };
  state.roundId = rounds.some(round => round.id === state.roundId) ? state.roundId :
    rounds.find(round => round.status === "open")?.id ?? rounds.at(-1)?.id ?? null;
  if (state.tab === "rounds") await loadRound(state.roundId);
  else render();
}

async function loadRound(id) {
  const generation = ++state.roundGeneration;
  const eid = state.eid;
  if (state.roundId !== id) state.skippedCard = null;
  state.roundId = id;
  state.playing = null;
  const round = state.current?.rounds.find(item => item.id === id);
  state.cards = [];
  state.results = [];
  if (round) {
    const [cards, results] = await Promise.all([
      request(path(`/rounds/${id}/cards`)),
      round.status === "closed" || (round.status === "open" && isAdmin())
        ? request(path(`/rounds/${id}/results`)) : []
    ]);
    if (generation !== state.roundGeneration || eid !== state.eid || id !== state.roundId || !state.session) return;
    state.cards = cards;
    state.results = results;
  }
  render();
}

async function refresh() {
  await refreshEvents();
  await loadEvent();
}

function invitationToken(input) {
  const raw = input.trim();
  if (/^[A-Za-z0-9_-]{32,100}$/.test(raw)) return raw;
  try {
    const url = new URL(raw, location.origin);
    return new URLSearchParams(url.hash.slice(1)).get("invite") ?? url.searchParams.get("invite");
  } catch { return null; }
}

async function openInvite(value) {
  const token = invitationToken(value);
  if (!token || !/^[A-Za-z0-9_-]{32,100}$/.test(token)) throw new Error("Введите ссылку-приглашение.");
  const nonces = JSON.parse(sessionStorage.getItem("track-vote.invites") || "{}");
  if (!Object.hasOwn(nonces, token)) {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    nonces[token] = Array.from(bytes, byte => byte.toString(16).padStart(2,"0")).join("");
    const entries = Object.entries(nonces).slice(-20);
    sessionStorage.setItem("track-vote.invites", JSON.stringify(Object.fromEntries(entries)));
  }
  const generation = ++invitationGeneration;
  const invitation = await post("/invites/open", undefined, {
    "X-Invite-Token": token, "Idempotency-Key": nonces[token]
  });
  if (generation !== invitationGeneration) return;
  state.invite = invitation;
  render();
}

function landing() {
  const signIn = form([
    field("Логин", "login", {required:true, maxlength:100, autocomplete:"username", autocapitalize:"none", spellcheck:"false"}),
    field("Пароль", "password", {required:true, maxlength:256, type:"password", autocomplete:"current-password"}),
    submit("Войти как организатор")
  ], async values => {
    const data = await post("/auth/admin", {login:String(values.get("login")).trim(), password:values.get("password")});
    session({role:"admin", token:data.access_token});
    await refresh();
  }, {id:"sign-in", authenticated:false});
  const guest = form([
    field("Ссылка или код", "invite", {required:true, placeholder:"Вставьте приглашение", autocapitalize:"none", spellcheck:"false", maxlength:2048}),
    submit("Открыть приглашение")
  ], values => openInvite(values.get("invite")), {id:"invite-entry", authenticated:false});

  return el("div", {class:"landing"},
    el("section", {class:"hero landing-hero"},
      el("h1", {tabindex:"-1"}, "Музыку выбираете вы"),
      el("p", {}, "Предлагайте треки, голосуйте в раундах и смотрите рейтинг мероприятия.")),
    el("div", {class:"access"}, panel("Организатор", signIn), panel("Участник", guest)));
}

function joinView() {
  const title = state.invite.title;
  return el("div", {class:"stack"},
    el("div", {class:"hero"}, el("p", {class:"eyebrow"}, "Приглашение"), el("h1", {tabindex:"-1"}, title)),
    panel("Присоединиться", form([
      field("Как вас зовут?", "name", {required:true, maxlength:50, autocomplete:"nickname"}),
      submit("Вступить")
    ], async values => {
      const data = await post("/auth/join", {name:String(values.get("name")).trim(), pass_token:state.invite.pass_token});
      session({role:"participant", token:data.access_token, eventId:data.event_id});
      history.replaceState(null, "", "/");
      await loadEvent(data.event_id);
    }, {id:"join", authenticated:false})),
    el("div", {class:"row"}, button("Отмена", () => {
      state.invite = null;
      history.replaceState(null, "", "/");
      render();
    }, {alt:true})));
}

function eventFields(event) {
  return [
    field("Название", "title", {required:true, maxlength:120, value:event?.title}),
    field("Описание", "description", {maxlength:2000, value:event?.description}, "textarea"),
    el("div", {class:"form-row"},
      field("Начало", "starts", {type:"datetime-local", value:dateValue(event?.starts_at)}),
      field("Окончание", "ends", {type:"datetime-local", value:dateValue(event?.ends_at)}))
  ];
}

function eventPayload(values) {
  return {
    title:String(values.get("title")).trim(), description:String(values.get("description")).trim(),
    starts_at:readDate(values, "starts"), ends_at:readDate(values, "ends")
  };
}

function newEvent() {
  return el("details", {
    class:"panel event-create", open:!state.eid, "data-event":state.eid ?? ""
  },
    el("summary", {"data-focus":"new-event"}, "Новое мероприятие"),
    form([
    ...eventFields(),
    submit("Создать черновик")
  ], async values => {
    const created = await request("/events", "POST", eventPayload(values));
    await refreshEvents();
    await loadEvent(created.id);
    return "Мероприятие создано.";
  }, {id:"new-event"}));
}

function eventList() {
  const list = state.events.map(event => line(
    button(event.title, ev => action(ev.currentTarget, () => loadEvent(event.id)), {
      alt:true, class:"alt choice event-option", "data-focus":`event:${event.id}`,
      "aria-current":event.id === state.eid ? "true" : null
    }), pill(event.status)));
  return el("aside", {class:"stack event-picker", "aria-label":"Управление мероприятиями"},
    panel("Мероприятия", state.current &&
      el("a", {class:"event-jump", href:"#event-heading", onclick:event => {
        event.preventDefault();
        app.querySelector("#event-heading")?.focus();
      }}, "К выбранному мероприятию"),
      ul(list, "Создайте первое мероприятие.")),
    newEvent());
}

function selectTab(name) {
  return async ev => action(ev.currentTarget, async () => {
    state.tab = name;
    state.playing = null;
    if (name === "rounds") await loadRound(state.roundId);
    else { state.roundGeneration++; render(); }
  });
}

function dashboard() {
  const event = state.current;
  const main = event ? eventView(event) : el("section", {class:"hero"},
    el("h1", {tabindex:"-1"}, isAdmin() ? "Ваши мероприятия" : "Мероприятие"),
    el("p", {}, state.eid ? "Выберите мероприятие в списке, чтобы обновить его данные." : isAdmin()
      ? "Создайте мероприятие или выберите его из списка." : "Обновляем данные мероприятия."));
  return isAdmin() ? el("div", {class:"dashboard"}, eventList(), main) : main;
}

function eventView(event) {
  const change = isAdmin() && eventState[event.status];
  const tabs = [["tracks","Треки"], ["rounds","Раунды"]];
  if (isAdmin()) tabs.push(["people","Приглашения и гости"]);
  else tabs.push(["profile","Мой профиль"]);
  const edit = isAdmin() && ["open","draft"].includes(event.status) &&
    disclosure("Редактировать мероприятие", form([...eventFields(event), submit("Сохранить мероприятие")],
      async values => {
        await request(path(), "PUT", eventPayload(values));
        await refresh();
        return "Мероприятие обновлено.";
      }, {id:`edit-event:${event.id}`}), `edit-event:${event.id}`);
  return el("section", {class:"stack"},
    el("header", {class:"event-head stack"},
      el("div", {class:"row"}, pill(event.status), button("Обновить", ev => action(ev.currentTarget, refresh), {alt:true})),
      el("h1", {class:"event-name", id:"event-heading", tabindex:"-1"}, event.title),
      event.description && el("p", {}, event.description),
      event.starts_at && el("p", {class:"meta"},
        `Начало ${new Date(event.starts_at).toLocaleString("ru-RU")}`,
        event.ends_at && ` · окончание ${new Date(event.ends_at).toLocaleString("ru-RU")}`),
      change && el("div", {class:"row"}, button(change[1], ev => action(ev.currentTarget, async () => {
        await request(path(`/state/${change[0]}`), "POST");
        await refresh();
        return "Статус обновлён.";
      }), {class:change[0] === "open" ? null : "alt button-danger"})),
      edit),
    el("nav", {class:"row section-nav", "aria-label":"Разделы мероприятия"}, tabs.map(([name,title]) => button(title, selectTab(name), {
      alt:true, class:"alt choice", "aria-current":state.tab === name ? "true" : null
    }))),
    state.tab === "tracks" ? tracksView(event) : state.tab === "rounds" ? roundsView(event) :
      isAdmin() ? peopleView(event) : profileView(event));
}

function profileView(event) {
  return panel("Мой профиль", event.status === "open" ? form([
    field("Имя участника", "name", {required:true, maxlength:50, value:event.profile.display_name}),
    submit("Сохранить имя")
  ], async values => {
    await request(path("/profile"), "PUT", {name:String(values.get("name")).trim()});
    await loadEvent();
    return "Имя обновлено.";
  }, {id:`profile:${event.id}`}) : el("p", {}, event.profile.display_name));
}

function videoId(value) {
  if (/^[A-Za-z0-9_-]{11}$/.test(value)) return value;
  try {
    const u = new URL(value);
    const id = u.hostname === "youtu.be" ? u.pathname.slice(1) :
      ["www.youtube.com","m.youtube.com","youtube.com"].includes(u.hostname)
        ? u.searchParams.get("v") ?? u.pathname.match(/^\/(?:shorts|embed)\/([^/]+)$/)?.[1] : null;
    if (id && /^[A-Za-z0-9_-]{11}$/.test(id)) return id;
  } catch { /* Invalid URL. */ }
  throw new Error("Нужна ссылка YouTube или идентификатор видео из 11 символов.");
}

function safeTrackLink(url) {
  try {
    const p = new URL(url);
    if (p.protocol === "https:" && ["www.youtube.com","youtu.be","soundcloud.com"].includes(p.hostname)) {
      return el("a", {href:p.href, target:"_blank", rel:"noopener noreferrer"}, "Открыть трек");
    }
  } catch { /* No external link. */ }
  return null;
}

async function addTrack(id) {
  await request(path("/tracks"), "POST", {external_id:id});
  await loadEvent();
  return "Трек добавлен.";
}

function trackName(track) { return track.display_title ?? track.title ?? "Трек"; }
function trackSettings(event, track) {
  if (!isAdmin() || event.status !== "open") return null;
  const id = `track-title:${track.id}`;
  return disclosure("Изменить подпись", form([
    field("Локальная подпись", "title", {maxlength:200, value:track.display_title, placeholder:track.title}),
    submit("Сохранить подпись")
  ], async values => {
    await request(path(`/tracks/${track.id}`), "PUT", {
      display_title:String(values.get("title")).trim() || null, status:track.status
    });
    await loadEvent();
    return "Подпись сохранена.";
  }, {id}), id);
}

function tracksView(event) {
  const featured = new Set(event.tracks.map(track => track.external_id));
  const results = state.hasSearched && el("div", {class:"search-results stack"},
    el("h3", {}, "Результаты поиска"),
    ul(state.matches.map(track => line(
      el("span", {class:"track-title"}, track.title, track.uploader &&
        el("span", {class:"meta"}, ` · ${track.uploader}`)),
      featured.has(track.external_id) ? el("span", {class:"meta"}, "Уже в списке") :
        button("Добавить", ev => action(ev.currentTarget, () => addTrack(track.external_id)), {
          "aria-label":`Добавить трек: ${track.title}`, "data-focus":`search-result:${track.external_id}`
        }))), "По этому запросу ничего не найдено. Попробуйте уточнить название или исполнителя."));
  const search = event.status === "open" && panel("Поиск YouTube",
    form([
      field("Название или исполнитель", "q", {
        required:true, minlength:2, maxlength:200, value:state.query, enterkeyhint:"search"
      }),
      submit("Найти")
    ], async values => {
      const query = String(values.get("q")).trim();
      if (query.length < 2) throw new Error("Введите не менее двух символов.");
      searchController?.abort();
      const controller = new AbortController();
      searchController = controller;
      const eid = state.eid;
      const matches = await request(path(`/youtube/search?q=${encodeURIComponent(query)}`), "GET", undefined, controller.signal);
      if (eid !== state.eid || controller !== searchController) return "";
      state.query = query;
      state.matches = matches;
      state.hasSearched = true;
      render();
      return matches.length ? "Результаты поиска обновлены." : "По этому запросу ничего не найдено.";
    }, {id:`search:${event.id}`}),
    results,
    el("div", {class:"form-divider"},
      form([field("Ссылка YouTube или ID", "video", {
        required:true, inputmode:"url", maxlength:300, autocapitalize:"none", spellcheck:"false"
      }), submit("Добавить по ссылке")],
      values => addTrack(videoId(String(values.get("video")).trim())), {id:`add-track:${event.id}`})));

  return el("div", {class:"stack"}, search, panel("Предложенные треки", ul(event.tracks.map(track => line(
    el("span", {class:"track-title"}, trackName(track), track.status === "hidden" &&
      el("small", {class:"meta"}, " · скрыт")),
    el("div", {class:"row"}, safeTrackLink(track.permalink_url),
      isAdmin() && event.status === "open" && button(track.status === "hidden" ? "Показать" : "Скрыть",
        ev => action(ev.currentTarget, async () => {
          await request(path(`/tracks/${track.id}`), "PUT", {display_title:track.display_title, status:track.status === "hidden" ? "active" : "hidden"});
          await loadEvent();
        }), {alt:true, "data-focus":`track-toggle:${track.id}` }),
      trackSettings(event, track)))), "Треков пока нет.")));
}

function inviteSettings(event, invite) {
  if (invite.revoked_at || !["open","draft"].includes(event.status)) return null;
  const id = `edit-invite:${invite.id}`;
  return disclosure("Изменить приглашение", form([
    field("Новый лимит", "limit", {type:"number", required:true, min:Math.max(1, invite.used_visits), value:invite.max_visits}),
    field("Новый срок (необязательно)", "expires", {type:"datetime-local", value:dateValue(invite.expires_at)}),
    submit("Сохранить приглашение")
  ], async values => {
    await request(path(`/invites/${invite.id}`), "PUT", {
      limit:Number(values.get("limit")), expires_at:readDate(values, "expires")
    });
    await loadEvent();
    return "Приглашение обновлено.";
  }, {id}), id);
}

function participantSettings(event, person) {
  if (event.status !== "open") return null;
  const id = `edit-participant:${person.id}`;
  return disclosure("Переименовать гостя", form([
    field("Имя гостя", "name", {required:true, maxlength:50, value:person.display_name}),
    submit("Сохранить имя гостя")
  ], async values => {
    await request(path(`/participants/${person.id}`), "PUT", {
      name:String(values.get("name")).trim(), status:person.status
    });
    await loadEvent();
    return "Имя гостя обновлено.";
  }, {id}), id);
}

function peopleView(event) {
  const inviteForm = ["open","draft"].includes(event.status) && form([
    field("Лимит использований", "limit", {type:"number", required:true, min:1, max:10000, value:20}),
    field("Действует до (необязательно)", "expires", {type:"datetime-local"}),
    submit("Создать приглашение")
  ], async values => {
    const invite = await request(path("/invites"), "POST", {
      limit:Number(values.get("limit")), expires_at:readDate(values, "expires")
    });
    if (state.eid === event.id) {
      state.share = {id:invite.id, url:`${location.origin}/#invite=${invite.invite_token}`};
      await loadEvent();
    }
    return "Приглашение создано. Скопируйте ссылку.";
  }, {id:`new-invite:${event.id}`});
  const share = state.share && el("div", {class:"invite-link stack"},
    field("Ссылка для гостей", "share", {readonly:true, value:state.share.url, onfocus:event => event.currentTarget.select()}),
    button("Скопировать", ev => action(ev.currentTarget, async () => {
      if (!navigator.clipboard) throw new Error("Выделите ссылку и скопируйте вручную.");
      await navigator.clipboard.writeText(state.share.url);
      return "Ссылка скопирована.";
    })));
  const invites = ul(event.invites.map(invite => line(
    el("span", {class:"meta"},
      invite.revoked_at ? "Отозвано" : `Открытий: ${invite.used_visits} из ${invite.max_visits}`,
      !invite.revoked_at && invite.expires_at && ` · до ${new Date(invite.expires_at).toLocaleString("ru-RU")}`),
    inviteSettings(event, invite),
    !invite.revoked_at && button("Отозвать", ev => action(ev.currentTarget, async () => {
      await request(path(`/invites/${invite.id}`), "DELETE");
      if (state.share?.id === invite.id) state.share = null;
      await loadEvent();
      return "Приглашение отозвано.";
    }), {class:"alt button-danger", "data-focus":`invite-revoke:${invite.id}`})
  )), "Приглашений пока нет.");
  const participants = ul(event.participants.map(person => line(
    el("div", {class:"row"}, el("strong", {}, person.display_name), pill(person.status)),
    participantSettings(event, person),
    event.status === "open" && button(person.status === "active" ? "Заблокировать" : "Разблокировать",
      ev => action(ev.currentTarget, async () => {
        await request(path(`/participants/${person.id}`), "PUT", {
          name:person.display_name, status:person.status === "active" ? "blocked" : "active"
        });
        await loadEvent();
      }), {alt:true, "data-focus":`participant:${person.id}`})
  )), "Гостей пока нет.");
  return el("div", {class:"stack"}, panel("Приглашения", inviteForm, share, invites), panel("Гости", participants));
}

function roundForm(tracks) {
  const active = tracks.filter(track => track.status === "active");
  if (!active.length) return empty("Добавьте треки, чтобы создать раунд.");
  return form([
    field("Название раунда", "title", {required:true, maxlength:120}),
    el("div", {role:"group", "aria-label":"Треки для раунда"},
      active.map(track => el("label", {class:"track-select"}, el("input", {type:"checkbox", name:"track", value:track.id}), trackName(track)))),
    submit("Создать раунд")
  ], async values => {
    const ids = values.getAll("track");
    if (!ids.length) throw new Error("Выберите хотя бы один трек.");
    const eid = state.eid;
    const round = await request(path("/rounds"), "POST", {title:String(values.get("title")).trim(), track_ids:ids});
    if (state.eid === eid) {
      state.roundId = round.id;
      await loadEvent();
    }
    return "Раунд создан.";
  }, {id:`round:${state.eid}`});
}

function roundsView(event) {
  const round = event.rounds.find(item => item.id === state.roundId);
  const links = el("div", {class:"row"}, event.rounds.map(item => button(
    `Раунд ${item.round_number} · ${item.title}`, ev => action(ev.currentTarget, () => loadRound(item.id)),
    {alt:true, class:"alt choice", "aria-current":round?.id === item.id ? "true" : null}
  )));
  const change = isAdmin() && event.status === "open" && roundState[round?.status];
  return el("div", {class:"stack"},
    panel("Раунды", event.rounds.length ? links : empty("Раундов пока нет."),
      round && el("div", {class:"row"}, pill(round.status),
        change && button(change[1], ev => action(ev.currentTarget, async () => {
          await request(path(`/rounds/${round.id}/state/${change[0]}`), "POST");
          await loadEvent();
        })))),
    isAdmin() && event.status === "open" && panel("Новый раунд", roundForm(event.tracks)),
    round && cardsView(round, event.status),
    round && (round.status === "closed" || (round.status === "open" && isAdmin())) &&
      panel("Рейтинг", ul(state.results.map((result, index) => line(
        el("span", {}, el("span", {class:"rank"}, `${index+1}. `), result.title,
          result.artist && el("small", {class:"meta"}, ` · ${result.artist}`)),
        el("div", {},
          el("p", {class:"meta"}, `${result.score} балл. · за ${result.likes}, против ${result.dislikes}`),
          el("p", {class:"meta"}, `Голосов: ${result.voters}`))
      )), "Результатов пока нет.")));
}

async function vote(round, card, value) {
  const target = path(`/rounds/${round.id}/cards/${card.id}/vote`);
  try {
    await request(target, "PUT", {value, version:card.version});
  } catch (error) {
    if (error.status === 409) await loadEvent();
    throw error;
  }
  await loadRound(round.id);
  return value === "void" ? "Оценка отменена." : "Голос учтён.";
}

function cardTitle(card, canVote, round) {
  const title = el("div", {class:canVote ? "swipe" : null}, el("strong", {}, card.title),
    card.artist && el("p", {class:"meta"}, card.artist));
  if (!canVote) return title;
  let start;
  let pending = false;
  title.addEventListener("pointerdown", event => {
    if (event.pointerType === "touch") start = {id:event.pointerId, x:event.clientX, y:event.clientY};
  });
  title.addEventListener("pointercancel", () => { start = null; });
  title.addEventListener("pointerup", async event => {
    if (pending || start?.id !== event.pointerId) return;
    const dx = event.clientX - start.x;
    const dy = event.clientY - start.y;
    start = null;
    if (Math.abs(dx) < 55 || Math.abs(dx) < 1.4 * Math.abs(dy)) return;
    pending = true;
    try {
      await action(null, () => vote(round, card, dx > 0 ? "like" : "dislike"));
    } finally {
      pending = false;
    }
  });
  return title;
}

function cardsView(round, eventStatus) {
  const canVote = !isAdmin() && round.status === "open" && eventStatus === "open";
  const canExclude = isAdmin() && round.status === "open" && eventStatus === "open";
  if (round.status === "closed" && isAdmin()) return null;
  const selected = state.cards.find(card => card.id === state.playing);
  const video = selected?.provider === "youtube" && /^[A-Za-z0-9_-]{11}$/.test(selected.external_id)
    ? el("iframe", {
        class:"player", title:`Видео ${selected.title}`,
        src:`https://www.youtube-nocookie.com/embed/${selected.external_id}`,
        allow:"encrypted-media; picture-in-picture; fullscreen", referrerpolicy:"strict-origin-when-cross-origin"
      }) : null;

  const player = video && el("div", {class:"stack"}, video,
    el("div", {class:"row"}, button("Остановить просмотр", () => {
      state.playing = null;
      render();
    }, {alt:true, "data-focus":`play:${selected?.id}`})));
  const row = card => {
    const play = round.status !== "closed" && card.provider === "youtube" && card.id !== state.playing &&
      button("Смотреть", () => {
        state.playing = card.id;
        render();
      }, {alt:true, "data-focus":`play:${card.id}`});
    const options = [["like","За"],["dislike","Против"],["void","Отменить"]];
    const controls = canVote && el("div", {class:"row"}, options.map(([value,label]) =>
      button(label, ev => action(ev.currentTarget, () => vote(round,card,value)), {
        class:"alt vote-button", "data-focus":`vote:${card.id}:${value}`,
        "aria-pressed":String(card.vote === value),
        disabled:value === "void" && !["like","dislike"].includes(card.vote)
      })));
    const exclusionId = `exclude:${card.id}`;
    const exclude = canExclude && disclosure("Исключить трек", form([
      field("Причина исключения", "reason", {required:true, maxlength:1000}),
      submit("Исключить из раунда")
    ], async values => {
      await request(path(`/rounds/${round.id}/cards/${card.id}/exclude`), "POST", {
        reason:String(values.get("reason")).trim()
      });
      await loadRound(round.id);
      return "Трек исключён.";
    }, {id:exclusionId}), exclusionId);
    const art = card.provider === "youtube" && /^[A-Za-z0-9_-]{11}$/.test(card.external_id) &&
      el("img", {class:"card-art", alt:"", loading:"lazy", width:144, height:108,
        src:`https://i.ytimg.com/vi/${card.external_id}/hqdefault.jpg`,
        onerror:event => event.currentTarget.remove()});
    return line(el("div", {class:"stack"}, art, cardTitle(card, canVote, round),
      round.status === "closed" && card.vote && el("p", {class:"meta"},
        `Ваша оценка: ${{like:"За",dislike:"Против",void:"отменена"}[card.vote]}`),
      el("div", {class:"row"}, safeTrackLink(card.permalink_url), play), controls, exclude));
  };
  if (!canVote) return panel(isAdmin() ? "Треки раунда" : "Ваши оценки",
    player, ul(state.cards.filter(card => isAdmin() || card.vote).map(row), "Оценок пока нет."));

  const scored = state.cards.filter(card => card.vote === "like" || card.vote === "dislike");
  const pending = state.cards.filter(card => card.vote !== "like" && card.vote !== "dislike");
  const skippedIndex = pending.findIndex(card => card.id === state.skippedCard);
  const current = pending[skippedIndex + 1] ?? pending[0];
  return el("div", {class:"stack"}, panel("Голосование",
    el("p", {class:"meta"}, `Оценено ${scored.length} из ${state.cards.length}`),
    current && empty("Смахните название трека вправо («За») или влево («Против»). Можно также нажать кнопку."),
    player, ul(current ? [row(current)] : [], "Вы оценили все карточки."),
    pending.length > 1 && button("Пропустить пока", () => {
      state.skippedCard = current.id;
      state.playing = null;
      render();
    }, {alt:true})),
    panel("Ваши оценки", ul(scored.map(row), "Оценок пока нет.")));
}

function render() {
  const previousFocus = document.activeElement !== document.body ? document.activeElement : null;
  const focusKey = previousFocus && controlKey(previousFocus);
  account.replaceChildren();
  if (state.session) account.append(button("Выйти", ev => action(ev.currentTarget, async () => {
    try { await request("/auth/logout", "POST"); }
    catch (error) { if (error.status !== 401) throw error; }
    session(null);
    clearEvent();
    render();
  }), {alt:true}));
  const saved = drafts();
  const expanded = new Set([...app.querySelectorAll("details[data-disclosure][open]")]
    .map(node => node.dataset.disclosure));
  const oldDisclosure = app.querySelector("details.event-create");
  app.replaceChildren(state.invite ? joinView() : state.session ? dashboard() : landing());
  for (const node of app.querySelectorAll("details[data-disclosure]")) {
    node.open = expanded.has(node.dataset.disclosure);
  }
  const newDisclosure = app.querySelector("details.event-create");
  if (newDisclosure && oldDisclosure) {
    if (newDisclosure.dataset.event === oldDisclosure.dataset.event) {
      newDisclosure.open = oldDisclosure.open;
    } else if (oldDisclosure.open && (saved.get("new-event:title") || saved.get("new-event:description"))) {
      newDisclosure.open = true;
    }
  }
  for (const node of app.querySelectorAll("form[data-form] input,form[data-form] textarea")) {
    const item = controlKey(node);
    if (!saved.has(item)) continue;
    if (node.type === "checkbox") node.checked = saved.get(item);
    else node.value = saved.get(item);
  }
  if (previousFocus && !previousFocus.isConnected) restoreFocus(previousFocus, focusKey, true);
}

function openLocationInvitation() {
  const token = new URLSearchParams(location.hash.slice(1)).get("invite") ??
    new URLSearchParams(location.search).get("invite");
  if (!token) return false;
  // Normalize older query links without triggering another hashchange.
  if (location.search) history.replaceState(null, "", `/#invite=${encodeURIComponent(token)}`);
  void action(null, () => openInvite(token), {authenticated:false});
  return true;
}

render();
if (!openLocationInvitation() && state.session) {
  state.eid = state.session.eventId ?? null;
  void action(null, refresh);
}
window.addEventListener("hashchange", () => {
  if (openLocationInvitation()) return;
  invitationGeneration++;
  if (state.invite) {
    state.invite = null;
    render();
  }
});
