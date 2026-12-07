import { api } from "./api.js";

const app = document.querySelector("#app");
const account = document.querySelector("#account");
const statusLine = document.querySelector("#status");
const progress = document.querySelector("#progress");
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
  roundId:null, cards:[], results:[], excluded:[], votes:[], recovery:null, searchPage:1, playing:null, skippedCard:null, eventGeneration:0, roundGeneration:0
};
let searchController;
let searchTimer;
let feedbackGeneration = 0;
let invitationGeneration = 0;
let noticeTimer;
let deadlineTimer;
let checkingCards = false;

function say(text = "", kind = "success") {
  clearTimeout(noticeTimer);
  statusLine.className = text ? `status-${kind}` : "";
  statusLine.textContent = text;
  if (text) noticeTimer = setTimeout(() => say(), kind === "error" ? 8500 : 3200);
}

function accepting(event) {
  return event.status === "open" && !event.submission_closed &&
    (!event.submission_closes_at || Date.parse(event.submission_closes_at) > Date.now());
}

function scheduleRefresh(event) {
  clearTimeout(deadlineTimer);
  const cutoff = Date.parse(event.submission_closes_at);
  if (!accepting(event) || !Number.isFinite(cutoff)) return;
  deadlineTimer = setTimeout(() => {
    if (state.current?.id !== event.id) return;
    if (Date.now() < cutoff) scheduleRefresh(event);
    else void action(null, () => loadEvent(event.id));
  }, Math.min(Math.max(100, cutoff - Date.now() + 10), 2_147_483_647));
}

async function checkNewTracks() {
  const event = state.current;
  if (checkingCards || document.hidden || !event?.submission_deadline ||
      !accepting(event) || state.tab !== "rounds") return;
  checkingCards = true;
  try {
    const rounds = await request(`/events/${event.id}/rounds`);
    const currentRound = event.rounds.find(round => round.status === "open");
    const latestRound = rounds.find(round => round.status === "open");
    if (state.current === event && state.tab === "rounds" &&
        (latestRound?.id !== currentRound?.id || latestRound?.card_count !== currentRound?.card_count)) {
      await loadEvent(event.id);
    }
  } catch {
    // The existing screen remains usable. A manual refresh reports connection errors.
  } finally {
    checkingCards = false;
  }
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
  const replacement = key && [...document.querySelectorAll("button,input,textarea,select,summary")]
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
    for (const node of form.querySelectorAll("input,textarea,select")) {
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
  if (control?.getAttribute("aria-busy") === "true") return;
  const trigger = control?.matches("form") ? control.querySelector("button[type=submit]") :
    control?.matches("button") ? control : null;
  control?.setAttribute("aria-busy", "true");
  for (const item of controls) item.disabled = true;
  const feedback = ++feedbackGeneration;
  progress.removeAttribute("data-visible");
  const pending = setTimeout(() => {
    trigger?.setAttribute("data-pending", "");
    if (feedback === feedbackGeneration) progress.setAttribute("data-visible", "");
  }, 180);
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
    clearTimeout(pending);
    trigger?.removeAttribute("data-pending");
    if (feedback === feedbackGeneration) progress.removeAttribute("data-visible");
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
  clearTimeout(searchTimer);
  clearTimeout(deadlineTimer);
  searchController?.abort();
  state.eventGeneration++;
  state.roundGeneration++;
  state.current = null;
  state.share = null;
  state.recovery = null;
  state.tab = "tracks";
  state.query = "";
  state.matches = [];
  state.searchPage = 1;
  state.hasSearched = false;
  state.roundId = null;
  state.cards = [];
  state.results = [];
  state.excluded = [];
  state.votes = [];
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
  const active = state.session;
  if (!active) return;
  if (!id) { render(); return; }
  const generation = ++state.eventGeneration;
  const base = `/events/${id}`;
  const admin = isAdmin();
  const [detail, tracks, rounds, invites, participants, profile] = await Promise.all([
    request(base), request(`${base}/tracks`), request(`${base}/rounds`),
    admin ? request(`${base}/invites`) : [],
    admin ? request(`${base}/participants`) : [],
    admin ? null : request(`${base}/profile`)
  ]);
  if (generation !== state.eventGeneration || state.session !== active) return;
  if (state.current && id !== state.eid) clearEvent();
  state.eid = id;
  state.session.eventId = id;
  sessionStorage.setItem(key, JSON.stringify(state.session));
  state.current = { ...detail, tracks, rounds, invites, participants, profile };
  scheduleRefresh(detail);
  const roundId = rounds.some(round => round.id === state.roundId) ? state.roundId :
    rounds.find(round => round.status === "open")?.id ?? rounds.findLast(round => round.status !== "draft")?.id ??
    rounds.at(-1)?.id ?? null;
  if (state.tab === "rounds") await loadRound(roundId);
  else {
    state.roundId = roundId;
    render();
  }
}

async function loadRound(id) {
  const generation = ++state.roundGeneration;
  const eid = state.eid;
  const round = state.current?.rounds.find(item => item.id === id);
  const [cards, results, excluded, votes] = round ? await Promise.all([
    request(path(`/rounds/${id}/cards`)),
    round.status === "closed" || (round.status === "open" && isAdmin())
      ? request(path(`/rounds/${id}/results`)) : [],
    isAdmin() && round.status !== "draft" ? request(path(`/rounds/${id}/excluded`)) : [],
    isAdmin() && round.status === "open" ? request(path(`/rounds/${id}/votes`)) : []
  ]) : [[], [], [], []];
  if (generation !== state.roundGeneration || eid !== state.eid || !state.session) return;
  if (state.roundId !== id) state.skippedCard = null;
  Object.assign(state, {roundId:id, playing:null, cards, results, excluded, votes});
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
  const newNonce = () => {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    delete nonces[token];
    nonces[token] = Array.from(bytes, byte => byte.toString(16).padStart(2,"0")).join("");
    const entries = Object.entries(nonces).slice(-20);
    sessionStorage.setItem("track-vote.invites", JSON.stringify(Object.fromEntries(entries)));
  };
  if (!Object.hasOwn(nonces, token)) newNonce();
  const generation = ++invitationGeneration;
  const attempt = () => post("/invites/open", undefined, {
    "X-Invite-Token": token, "Idempotency-Key": nonces[token]
  });
  let invitation;
  try {
    invitation = await attempt();
  } catch (error) {
    if (generation !== invitationGeneration) return;
    if (error.code !== "OPEN_KEY_EXPIRED") throw error;
    newNonce();
    invitation = await attempt();
  }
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

const displayDate = new Intl.DateTimeFormat("ru-RU", {
  day:"numeric", month:"long", year:"numeric", timeZone:"UTC"
});

function eventFields(event) {
  return [
    field("Название", "title", {required:true, maxlength:120, value:event?.title}),
    el("div", {class:"form-row"},
      field("Окончание приёма треков", "deadline", {
        type:"date", required:true, value:event?.submission_deadline, readonly:event?.submission_closed
      }),
      field("Дата мероприятия", "event-date", {type:"date", required:true, value:event?.event_date})),
    el("p", {class:"meta"}, "Приём и голосование закроются в 00:00 МСК в указанную дату.")
  ];
}

function eventPayload(values, event) {
  const deadline = values.get("deadline");
  const eventDate = values.get("event-date");
  if (eventDate < deadline) throw new Error("Дата мероприятия должна быть в день окончания приёма или позже.");
  return {
    title:String(values.get("title")).trim(), description:event?.description ?? "",
    submission_deadline:deadline, event_date:eventDate
  };
}

function newEvent() {
  return el("details", {
    class:"panel event-create", open:!state.eid, "data-event":state.eid ?? ""
  },
    el("summary", {"data-focus":"new-event"}, "Новое мероприятие"),
    form([
    ...eventFields(),
    submit("Создать мероприятие")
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
    }), event.submission_closed && event.status === "open" ?
      el("small", {class:"meta"}, "Приём закрыт") : pill(event.status)));
  return el("aside", {class:"stack event-picker", "aria-label":"Управление мероприятиями"},
    newEvent(),
    panel("Мероприятия", state.current &&
      el("a", {class:"event-jump", href:"#event-heading", onclick:event => {
        event.preventDefault();
        app.querySelector("#event-heading")?.focus();
      }}, "К выбранному мероприятию"),
      ul(list, "Создайте первое мероприятие.")));
}

function selectTab(name) {
  return async ev => action(ev.currentTarget, async () => {
    if (name !== "tracks") {
      clearTimeout(searchTimer);
      searchController?.abort();
    }
    state.tab = name;
    state.playing = null;
    if (name === "rounds") await loadEvent();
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
  const change = isAdmin() && (!event.submission_deadline || !accepting(event)) && eventState[event.status];
  const tabs = [["tracks","Треки"], ["rounds",event.submission_deadline ? "Голосование" : "Раунды"]];
  if (isAdmin()) tabs.push(["people","Приглашения и гости"]);
  else tabs.push(["profile","Мой профиль"]);
  const edit = isAdmin() && ["open","draft"].includes(event.status) &&
    disclosure("Редактировать мероприятие", form([...eventFields(event), submit("Сохранить мероприятие")],
      async values => {
        await request(path(), "PUT", eventPayload(values, event));
        await refresh();
        return "Мероприятие обновлено.";
      }, {id:`edit-event:${event.id}`}), `edit-event:${event.id}`);
  return el("section", {class:"stack"},
    el("header", {class:"event-head stack"},
      el("div", {class:"row"}, pill(event.status), button("Обновить", ev => action(ev.currentTarget, refresh), {alt:true})),
      el("h1", {class:"event-name", id:"event-heading", tabindex:"-1"}, event.title),
      event.description && el("p", {}, event.description),
      event.submission_deadline && el("div", {class:"event-dates stack"},
        el("p", {class:"meta"}, accepting(event) ? "Приём и голосование до " : "Приём и голосование завершены · ",
          displayDate.format(new Date(event.submission_deadline)), accepting(event) ? ", 00:00 МСК" : ""),
        el("p", {class:"meta"}, `Мероприятие ${displayDate.format(new Date(event.event_date))}`)),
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

function safeTrackLink(url, label = "Открыть трек") {
  try {
    const p = new URL(url);
    if (p.protocol === "https:" && ["www.youtube.com","youtu.be","soundcloud.com"].includes(p.hostname)) {
      return el("a", {href:p.href, target:"_blank", rel:"noopener noreferrer"}, label);
    }
  } catch { /* No external link. */ }
  return null;
}

async function addTrack(id) {
  const track = await request(path("/tracks"), "POST", {external_id:id});
  await loadEvent();
  if (track.status === "hidden") return "Трек уже есть в списке, но скрыт.";
  return "Трек добавлен.";
}

function trackName(track) { return track.display_title ?? track.title ?? "Трек"; }
function trackSettings(event, track) {
  if (!isAdmin() || !accepting(event)) return null;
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

function trackImage(id) {
  return /^[A-Za-z0-9_-]{11}$/.test(id ?? "") &&
    el("img", {class:"card-art", alt:"", loading:"lazy", width:144, height:108,
      src:`https://i.ytimg.com/vi/${id}/hqdefault.jpg`,
      onerror:event => event.currentTarget.remove()});
}

function durationText(ms) {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

async function searchMusic(query, page = 1) {
  clearTimeout(searchTimer);
  if (query.length < 2) throw new Error("Введите не менее двух символов.");
  searchController?.abort();
  const controller = new AbortController();
  searchController = controller;
  const eid = state.eid;
  const url = path(`/youtube/search?q=${encodeURIComponent(query)}&page=${page}`);
  const matches = await request(url, "GET", undefined, controller.signal);
  if (eid !== state.eid || controller !== searchController) return "";
  state.query = query;
  state.searchPage = page;
  state.matches = matches;
  state.hasSearched = true;
  render();
  return matches.length ? "Результаты поиска обновлены." : "На этой странице результатов нет.";
}

function tracksView(event) {
  const featured = new Set(event.tracks.map(track => track.external_id));
  const results = el("div", {class:"search-results stack", hidden:!state.hasSearched},
    el("h3", {}, "Результаты поиска"),
    ul(state.matches.map(track => line(
      trackImage(track.external_id),
      el("div", {class:"track-title"},
        el("strong", {}, track.title),
        el("p", {class:"meta"}, track.uploader,
          track.duration_ms != null && ` · ${durationText(track.duration_ms)}`),
        safeTrackLink(track.permalink_url, "Источник на YouTube")),
      featured.has(track.external_id) ? el("span", {class:"meta"}, "Уже в списке") :
        button("Добавить", ev => action(ev.currentTarget, () => addTrack(track.external_id)), {
          "aria-label":`Добавить трек: ${track.title}`, "data-focus":`search-result:${track.external_id}`
        }))), "По этому запросу ничего не найдено. Попробуйте уточнить название или исполнителя."),
    state.hasSearched && el("div", {class:"row"},
      state.searchPage > 1 && button("Предыдущая страница", ev =>
        action(ev.currentTarget, () => searchMusic(state.query, state.searchPage - 1)), {alt:true}),
      el("span", {class:"meta"}, `Страница ${state.searchPage}`),
      state.searchPage < 5 && state.matches.length === 10 && button("Следующая страница", ev =>
        action(ev.currentTarget, () => searchMusic(state.query, state.searchPage + 1)), {alt:true})));
  const search = accepting(event) && panel("Поиск YouTube",
    form([
      field("Название или исполнитель", "q", {
        required:true, minlength:2, maxlength:200, value:state.query, enterkeyhint:"search",
        oninput:ev => {
          clearTimeout(searchTimer);
          searchController?.abort();
          results.hidden = true;
          state.hasSearched = false;
          const query = ev.currentTarget.value.trim();
          if (query.length >= 2) {
            searchTimer = setTimeout(() => action(null, () => searchMusic(query)), 300);
          }
        }
      }),
      submit("Найти")
    ], values => searchMusic(String(values.get("q")).trim()), {id:`search:${event.id}`}),
    results,
    el("div", {class:"form-divider"},
      form([field("Ссылка YouTube или ID", "video", {
        required:true, inputmode:"url", maxlength:300, autocapitalize:"none", spellcheck:"false"
      }), submit("Добавить по ссылке")],
      values => addTrack(videoId(String(values.get("video")).trim())), {id:`add-track:${event.id}`})));

  return el("div", {class:"stack"}, search,
    event.submission_closed && empty("Приём треков закрыт. Итог доступен во вкладке «Голосование»."),
    panel("Предложенные треки", ul(event.tracks.map(track => line(
    el("span", {class:"track-title"}, trackName(track), track.status === "hidden" &&
      el("small", {class:"meta"}, " · скрыт"),
      track.suggested_by && el("small", {class:"meta"}, ` · предложил: ${track.suggested_by}`)),
    el("div", {class:"row"}, safeTrackLink(track.permalink_url),
      isAdmin() && accepting(event) && button(track.status === "hidden" ? "Показать" : "Скрыть",
        ev => action(ev.currentTarget, async () => {
          await request(path(`/tracks/${track.id}`), "PUT", {display_title:track.display_title, status:track.status === "hidden" ? "active" : "hidden"});
          await loadEvent();
        }), {alt:true, "data-focus":`track-toggle:${track.id}` }),
      !isAdmin() && accepting(event) && track.can_hide &&
        button("Скрыть своё предложение", ev => action(ev.currentTarget, async () => {
          await request(path(`/tracks/${track.id}/hide`), "POST");
          await loadEvent();
          return "Предложение скрыто.";
        }), {alt:true, "data-focus":`hide-own:${track.id}`}),
      trackSettings(event, track)))), "Треков пока нет.")));
}

function inviteSettings(event, invite) {
  if (invite.revoked_at || !["open","draft"].includes(event.status)) return null;
  const id = `edit-invite:${invite.id}`;
  return disclosure("Изменить приглашение", form([
    field("Подпись приглашения", "label", {maxlength:100, value:invite.label}),
    field("Новый лимит", "limit", {type:"number", required:true, min:Math.max(1, invite.used_visits), value:invite.max_visits}),
    field("Новый срок (необязательно)", "expires", {type:"datetime-local", value:dateValue(invite.expires_at)}),
    submit("Сохранить приглашение")
  ], async values => {
    await request(path(`/invites/${invite.id}`), "PUT", {
      limit:Number(values.get("limit")), expires_at:readDate(values, "expires"),
      label:String(values.get("label")).trim()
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

function recoverySettings(event, person) {
  const id = `recovery:${person.id}`;
  return disclosure("Выдать новую сессию", el("div", {class:"stack"}, form([
    field("Причина перевыпуска", "reason", {required:true, maxlength:1000}),
    submit("Отозвать старые сессии и создать ссылку")
  ], async values => {
    const recovery = await request(path(`/participants/${person.id}/recovery`), "POST", {
      reason:String(values.get("reason")).trim()
    });
    if (state.eid === event.id) {
      state.recovery = {pid:person.id, url:`${location.origin}/#recover=${recovery.recovery_token}`};
      render();
    }
    return "Одноразовая ссылка действует 15 минут.";
  }, {id}),
  state.recovery?.pid === person.id && field("Одноразовая ссылка для гостя", "recovery-link", {
    readonly:true, value:state.recovery.url, onfocus:ev => ev.currentTarget.select()
  })), id);
}

function peopleView(event) {
  const inviteForm = ["open","draft"].includes(event.status) && form([
    field("Подпись приглашения", "label", {maxlength:100}),
    field("Лимит использований", "limit", {type:"number", required:true, min:1, max:10000, value:20}),
    field("Действует до (необязательно)", "expires", {type:"datetime-local"}),
    submit("Создать приглашение")
  ], async values => {
    const invite = await request(path("/invites"), "POST", {
      limit:Number(values.get("limit")), expires_at:readDate(values, "expires"),
      label:String(values.get("label")).trim()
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
    el("strong", {}, invite.label || "Приглашение без подписи"),
    el("span", {class:"meta"},
      invite.revoked_at ? "Отозвано" : `Открытий: ${invite.used_visits} из ${invite.max_visits}`,
      !invite.revoked_at && invite.expires_at && ` · до ${new Date(invite.expires_at).toLocaleString("ru-RU")}`),
    !invite.revoked_at && el("small", {class:"meta"},
      invite.expires_at && Date.parse(invite.expires_at) <= Date.now() ? "Срок истёк" :
      invite.used_visits >= invite.max_visits ? "Лимит исчерпан" :
      event.status === "draft" ? "Начнёт действовать после открытия" :
      event.status === "open" ? "Действует" : "Мероприятие закрыто"),
    inviteSettings(event, invite),
    !invite.revoked_at && button("Отозвать", ev => action(ev.currentTarget, async () => {
      await request(path(`/invites/${invite.id}`), "DELETE");
      if (state.share?.id === invite.id) state.share = null;
      await loadEvent();
      return "Приглашение отозвано.";
    }), {class:"alt button-danger", "data-focus":`invite-revoke:${invite.id}`})
  )), "Приглашений пока нет.");
  const participants = ul(event.participants.map(person => line(
    el("div", {class:"stack"},
      el("div", {class:"row"}, el("strong", {}, person.display_name), pill(person.status)),
      el("small", {class:"meta"}, `${person.id} · ${new Date(person.joined_at).toLocaleString("ru-RU")}`),
      el("small", {class:"meta"}, `Приглашение: ${person.invite_label || person.invite_id}`)),
    event.status === "open" && person.status === "active" && recoverySettings(event, person),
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

function roundForm(tracks, round = null) {
  const active = tracks.filter(track => track.status === "active");
  if (!active.length) return empty("Добавьте активные треки, чтобы сохранить состав раунда.");
  const selected = new Set(round ? state.cards.map(card => card.event_track_id) : []);
  const activeById = new Map(active.map(track => [track.id, track]));
  const ordered = [...[...selected].map(id => activeById.get(id)).filter(Boolean),
    ...active.filter(track => !selected.has(track.id))];
  return form([
    field("Название раунда", "title", {required:true, maxlength:120, value:round?.title}),
    el("div", {role:"group", "aria-label":"Треки для раунда"},
      ordered.map(track => el("label", {class:"track-select"}, el("input", {
        type:"checkbox", name:"track", value:track.id, checked:selected.has(track.id)
      }), trackName(track)))),
    submit(round ? "Сохранить состав" : "Создать раунд")
  ], async values => {
    const ids = values.getAll("track");
    if (!ids.length) throw new Error("Выберите хотя бы один трек.");
    const eid = state.eid;
    const updated = await request(path(round ? `/rounds/${round.id}` : "/rounds"),
      round ? "PUT" : "POST", {title:String(values.get("title")).trim(), track_ids:ids});
    if (state.eid === eid) {
      state.roundId = updated.id;
      await loadEvent();
    }
    return round ? "Черновик раунда обновлён." : "Раунд создан.";
  }, {id:`round:${round?.id ?? state.eid}`});
}

const voteNames = {like:"За",dislike:"Против",void:"Аннулирован"};

function voteModeration(event, round) {
  const prefix = `/rounds/${round.id}`;
  const individual = state.votes.map(entry => line(
    el("div", {},
      el("strong", {}, entry.title),
      el("p", {class:"meta"}, `${entry.display_name} · ${voteNames[entry.value]}`)),
    disclosure("Исправить голос", form([
      el("label", {}, el("span", {class:"field-title"}, "Новая оценка"),
        el("select", {name:"value"}, Object.entries(voteNames).map(([value, name]) =>
          el("option", {value, selected:value === entry.value}, name)))),
      field("Причина исправления", "reason", {required:true, maxlength:1000}),
      submit("Сохранить голос")
    ], async values => {
      try {
        await request(path(`${prefix}/cards/${entry.card_id}/votes/${entry.participant_id}`), "PUT", {
          value:values.get("value"), version:entry.version, reason:String(values.get("reason")).trim()
        });
      } catch (error) {
        if (error.status === 409) await loadEvent();
        throw error;
      }
      await loadRound(round.id);
      return "Голос исправлен.";
    }, {id:`correct-vote:${entry.id}`}), `correct-vote:${entry.id}`)));
  const blocked = event.participants.filter(person => person.status === "blocked");
  const bulk = blocked.length && disclosure("Массовое аннулирование", form([
    el("label", {}, el("span", {class:"field-title"}, "Заблокированный гость"),
      el("select", {name:"participant", required:true},
        el("option", {value:""}, "Выберите гостя"),
        blocked.map(person => el("option", {value:person.id}, `${person.display_name} · ${person.id.slice(0,8)}`)))),
    field("Общая причина", "reason", {required:true, maxlength:1000}),
    el("label", {class:"track-select"}, el("input", {type:"checkbox", name:"confirmed", required:true}),
      "Подтверждаю аннулирование всех оценок гостя в этом раунде"),
    submit("Аннулировать оценки")
  ], async values => {
    const result = await request(path(`${prefix}/participants/${values.get("participant")}/votes/void`),
      "POST", {reason:String(values.get("reason")).trim(), confirmed:values.has("confirmed")});
    await loadRound(round.id);
    return `Аннулировано оценок: ${result.updated}.`;
  }, {id:`bulk-vote:${round.id}`}), `bulk-vote:${round.id}`);
  return panel("Модерация голосов", ul(individual, "Оценок пока нет."), bulk,
    !blocked.length && empty("Массовое аннулирование доступно после блокировки гостя."));
}

function roundsView(event) {
  const round = event.rounds.find(item => item.id === state.roundId);
  const links = el("div", {class:"row"}, event.rounds.map(item => button(
    `Раунд ${item.round_number} · ${item.title}`, ev => action(ev.currentTarget, () => loadRound(item.id)),
    {alt:true, class:"alt choice", "aria-current":round?.id === item.id ? "true" : null}
  )));
  const change = isAdmin() && !event.submission_deadline && accepting(event) && roundState[round?.status];
  return el("div", {class:"stack"},
    (!event.submission_deadline || event.rounds.length > 1) &&
    panel("Раунды", event.rounds.length ? links : empty("Раундов пока нет."),
      round && el("div", {class:"row"}, pill(round.status),
        change && button(change[1], ev => action(ev.currentTarget, async () => {
          await request(path(`/rounds/${round.id}/state/${change[0]}`), "POST");
          await loadEvent();
        })))),
    isAdmin() && !event.submission_deadline && accepting(event) && (round?.status === "draft"
      ? panel("Редактировать черновик раунда", roundForm(event.tracks, round),
          disclosure("Создать другой раунд", roundForm(event.tracks), `another-round:${round.id}`))
      : panel("Новый раунд", roundForm(event.tracks))),
    event.submission_deadline && !round && panel("Голосование", empty(
      accepting(event) ? "Голосование начнётся с первого добавленного трека." : "Приём закрыт. Треки не добавлены.")),
    !event.submission_deadline && !isAdmin() && !event.rounds.some(item => item.status === "open") &&
      event.status === "open" && empty("Ожидаем, когда организатор откроет раунд."),
    isAdmin() && round?.status === "open" && accepting(event) && voteModeration(event, round),
    isAdmin() && state.excluded.length > 0 && panel("История исключений",
      ul(state.excluded.map(card => line(el("div", {}, el("strong", {}, card.title),
        el("p", {class:"meta"}, card.exclusion_reason),
        el("p", {class:"meta"}, new Date(card.excluded_at).toLocaleString("ru-RU"))))), "")),
    round && cardsView(round, accepting(event) ? "open" : "closed"),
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
  if (state.current?.submission_closes_at && !accepting(state.current)) await loadEvent();
  else await loadRound(round.id);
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
    }, {alt:true, "data-focus":`play:${selected?.id}`})),
    el("p", {class:"meta"}, "Если видео недоступно во встроенном плеере, откройте его на YouTube."),
    safeTrackLink(selected.permalink_url));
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
    const art = card.provider === "youtube" && trackImage(card.external_id);
    return line(el("div", {class:"stack"}, art, cardTitle(card, canVote, round),
      card.availability === "preview" && el("p", {class:"meta"}, "Доступен только фрагмент."),
      ["blocked","unavailable"].includes(card.availability) &&
        el("p", {class:"meta"}, "Видео недоступно для воспроизведения."),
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
    } else if (oldDisclosure.open && (saved.get("new-event:title") || saved.get("new-event:deadline") || saved.get("new-event:event-date"))) {
      newDisclosure.open = true;
    }
  }
  for (const node of app.querySelectorAll("form[data-form] input,form[data-form] textarea,form[data-form] select")) {
    const item = controlKey(node);
    if (!saved.has(item)) continue;
    if (node.type === "checkbox") node.checked = saved.get(item);
    else node.value = saved.get(item);
  }
  if (previousFocus && !previousFocus.isConnected) restoreFocus(previousFocus, focusKey, true);
}

function openLocationInvitation() {
  const params = new URLSearchParams(location.hash.slice(1));
  const recovery = params.get("recover");
  const token = params.get("invite") ?? new URLSearchParams(location.search).get("invite");
  if (!(recovery || token)) return false;
  if (recovery || location.search) {
    history.replaceState(null, "", recovery ? "/" : `/#invite=${encodeURIComponent(token)}`);
  }
  if (!state.session && !state.invite) {
    app.replaceChildren(el("section", {class:"hero panel route-loading", "aria-busy":"true"},
      el("h1", {}, recovery ? "Восстановление доступа" : "Приглашение Track Vote")));
  }
  void action(null, async () => {
    try {
      if (!recovery) return await openInvite(token);
      const data = await post("/auth/recover", {token:recovery});
      session({role:"participant", token:data.access_token, eventId:data.event_id});
      await refresh();
      return "Доступ восстановлен.";
    } catch (error) {
      render();
      throw error;
    }
  }, {authenticated:false});
  return true;
}

if (!openLocationInvitation()) {
  if (state.session) state.eid = state.session.eventId ?? null;
  render();
  if (state.session) void action(null, refresh);
}
document.addEventListener("visibilitychange", () => {
  const current = state.current;
  if (!document.hidden && current && !current.submission_closed &&
      Date.parse(current.submission_closes_at) <= Date.now()) {
    void action(null, () => loadEvent(current.id));
  }
});
setInterval(checkNewTracks, 15000);
window.addEventListener("hashchange", () => {
  if (openLocationInvitation()) return;
  invitationGeneration++;
  if (state.invite) {
    state.invite = null;
    render();
  }
});
