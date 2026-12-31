import {
  $,
  ago,
  amount,
  attempt,
  avatar,
  clock,
  confirmDialog,
  copy,
  dayLabel,
  dayName,
  dialogActions,
  empty,
  esc,
  groupAvatar,
  highlight,
  icon,
  niceTop,
  openDialog,
  percent,
  searchBox,
  segmented,
  skeleton,
  spinner,
  split,
  toast,
} from "./ui.js";
import { withFaces } from "./faces.js";
import { SPANS, board, peopleTable, personCard, watchRing } from "./overview.js";
import { reportTab } from "./report.js";

const bridge = window.AstrBotPluginView;
const view = $("view");

// Who spends tokens, in the fixed order of the chart colors.
const PURPOSES = [
  ["gate", "判断"],
  ["reply", "回复"],
  ["vision", "看图"],
  ["memory", "记忆"],
];
const LOOP_STATES = {
  idle: "在听",
  waiting: "等大家说完",
  deciding: "在想要不要开口",
  replying: "正在写回复",
};
const TOOLS = {
  paint_image: "画图或改图",
  read_web_page: "读网页",
  look_at_web_page: "看网页的样子",
  search_chat: "翻聊天记录",
  look_at_picture: "看图",
  draw_report: "画群报",
  remember: "记事情",
  forget: "忘掉事情",
  qq_avatar: "看头像",
  qq_react: "贴表情",
  qq_poke: "戳人",
  qq_recall: "撤回消息",
  recall_message: "撤回消息",
  future_task: "定时任务",
  send_message_to_user: "发消息",
  steal_meme: "偷表情包",
};
// What became of a decision: text and tone.
const OUTCOMES = {
  painting: ["正在处理图片", "busy"],
  review_failed: ["成图待补看", "bad"],
  uncertain: ["需要核对上游或 QQ 回执", "bad"],
  undelivered: ["作品未交付", "bad"],
  writing: ["正在写", "busy"],
  quiet: ["没开口", "calm"],
  skip: ["没问", "calm"],
  poked: ["戳了他一下", "calm"],
  reacted: ["只贴了个表情", "calm"],
  silent: ["写之前想了想，没说", "calm"],
  redo: ["对方又补充了，这版没发", "calm"],
  recalled: ["对方撤回了，没发", "calm"],
  muted: ["被要求安静，没发", "calm"],
  error: ["出错了", "bad"],
  timeout: ["太久没写完，没发", "bad"],
  stopped: ["被 /stop 叫停了", "calm"],
};
// A message that only mentions the bot may be left to the others.
const outcomeOf = ({ state, source }) =>
  state === "silent" && source === "called" ? ["看完觉得不用接", "calm"] : OUTCOMES[state];
const KINDS = [
  ["", "全部"],
  ["joined", "自己插话"],
  ["called", "被叫到"],
  ["quiet", "没开口"],
  ["problem", "出错"],
];
const MESSAGE_KINDS = [
  ["", "全部"],
  ["recalled", "撤回的"],
  ["self", "它说的"],
];
// What each kind of request is made of. "!" marks parts the program reads.
const PROMPTS = [
  ["reply", "写回复", "每次回复，模型依次看到：人格、下面的规则、聊天记录、群里的人、这次要回谁。", ["persona", "reading", "jokes", "joining", "!writing"]],
  ["gate", "判断要不要开口", "没人叫它的时候，先用一个小请求问要不要开口、接哪条。它不写台词，回复还是由上面那个模型看完全部记录再写。", ["brief", "speak", "quiet", "!gate"]],
  ["vision", "看图", "每张图只看一次，写成文字存下来。已经写好的不会重来，想重写去「图片」页。", ["sticker", "photo"]],
  ["memory", "整理记忆", "新消息攒够一批就整理一次。", ["memory", "!memory"]],
];
const FIXED = { writing: "怎么发消息", gate: "输出格式", memory: "输出格式" };
const LEVELS = [
  ["安静", "别人跟它说话会接；有人考试、生病、有喜事，说一句。其余时候只看。"],
  ["偏少", "在「安静」之外：有人提问没人答得上，而它知道，会回答。"],
  ["适中", "在「偏少」之外：有个梗它能接得好玩又自然，会接一句。"],
  ["活跃", "在「适中」之外：聊到它感兴趣的话题，会插一句。"],
  ["话多", "在「活跃」之外：气氛正好时，也会随口附和。"],
];
const UNITS = {
  mute_minutes: "分钟",
  quiet_wait: "秒",
  called_wait: "秒",
  max_messages: "条",
  max_hours: "小时",
  photos: "张",
  stickers: "%",
  every: "条",
};
// Diary entries longer than this are shortened until opened.
const LONG_DIARY = 260;

const state = {
  tab: "overview",
  chat: "",
  overview: null,
  span: "week",
  statistics: null,
  // Null until the server has split the messages into words.
  words: null,
  usage: null,
  metric: "input",
  day: "",
  kind: "",
  decisions: [],
  decisionsEnd: false,
  open: 0,
  chatLog: [],
  chatMore: false,
  chatNewer: false,
  chatStart: 0,
  chatTotal: null,
  chatPage: 1,
  people: [],
  filter: { q: "", uid: "", kind: "", day: "" },
  // Numbers of the messages to show: { first, last }, with one to mark.
  range: null,
  // Where one was before following a quote, the latest last.
  trail: [],
  memory: null,
  memoryQuery: "",
  images: null,
  imageKind: "",
  imageQuery: "",
  imagePage: 1,
  // What the bot does right now in every chat, as the server last said.
  live: null,
  // Says so while the bot is told to be quiet.
  quiet: "",
  settings: null,
  draft: null,
  // Edited text of the AstrBot persona that answers in the current chat.
  persona: null,
};
// Answers that arrive after the user moved on are dropped.
let ticket = 0;

// ---- helpers ----

const seconds = (value) => `${Number(value).toFixed(1).replace(/\.0$/, "")} 秒`;
const currentChat = () => state.overview?.chats.find((chat) => chat.chat === state.chat) || null;
const botName = () => state.settings?.bot || "它";
// Typed text with the QQ faces in it drawn.
const rich = (text, query = "") => withFaces(text, (plain) => highlight(plain, query));

// ---- small pictures ----

// Data URLs by picture key; an empty one means the file is gone.
const previews = new Map();
const asked = new Set();
let wanted = [];
let previewTimer = null;
// One watcher for the page and one for the dialog on top of it.
const previewWatchers = new Map();

const previewImage = (key) => {
  const source = previews.get(key);
  if (source === undefined) return "";
  // Decoded at once: drawing the list again must not blank the pictures.
  return source ? `<img src="${source}" alt="" decoding="sync" />` : icon("image");
};
// The box has its final size from the start, so nothing jumps when it loads.
const preview = (key) => (previews.has(key) ? "" : `data-preview="${esc(key)}"`);

async function loadPreviews() {
  const keys = wanted.splice(0, 4);
  if (wanted.length) previewTimer = setTimeout(loadPreviews, 30);
  let found = {};
  try {
    found = await bridge.apiGet("pictures", { keys: keys.join(",") });
  } catch {
    // Asked again the next time they come into view.
    for (const key of keys) asked.delete(key);
    return;
  }
  for (const key of keys) {
    previews.set(key, found[key] || "");
    asked.delete(key);
    for (const box of document.querySelectorAll(`[data-preview="${key}"]`)) {
      box.innerHTML = previewImage(key);
      box.removeAttribute("data-preview");
      box.classList.add("arrived");
    }
  }
}

// Load pictures shortly before they scroll into view.
function watchPreviews(root, box = view) {
  previewWatchers.get(box)?.disconnect();
  const watcher = new IntersectionObserver(
    (entries) => {
      for (const { target, isIntersecting } of entries) {
        const key = target.dataset.preview;
        if (!isIntersecting || !key) continue;
        watcher.unobserve(target);
        if (asked.has(key)) continue;
        asked.add(key);
        wanted.push(key);
      }
      clearTimeout(previewTimer);
      if (wanted.length) previewTimer = setTimeout(loadPreviews, 30);
    },
    { root, rootMargin: "500px 0px" },
  );
  previewWatchers.set(box, watcher);
  for (const picture of box.querySelectorAll("[data-preview]")) watcher.observe(picture);
}

// A picture in the message list: at most this big, never bigger than it is.
function pictureHtml({ key, sticker, size }, words, query) {
  const [width, height] = size;
  const scale = Math.min(1, (sticker ? 120 : 240) / Math.max(width, height));
  const least = sticker ? 36 : 72;
  const shown = [width, height].map((side) => Math.max(least, Math.round(side * scale)));
  return `<span class="shot${sticker ? " sticker" : ""}"><button type="button" class="preview" data-do="picture" data-key="${esc(key)}" ${preview(key)}
    style="width:${shown[0]}px;aspect-ratio:${shown[0]}/${shown[1]}" aria-label="看大图：${esc(words)}">${previewImage(key)}</button>
    <small class="${query ? "whole" : ""}" title="${esc(words)}">${highlight(words, query)}</small></span>`;
}

// A merged forward as QQ shows it: a card with the first lines. Pictures are
// only named here and seen after opening it.
function forwardCard({ title, count, items }, no, query) {
  const rows = items
    .map(({ name, text, forwards }) => {
      const said = text.replace(PICTURE, (label) => `${label.slice(0, label.startsWith("[表情包") ? 4 : 3)}]`).replace(/\s+/g, " ");
      const line = said + forwards.map(() => "[聊天记录]").join("");
      return `<li>${highlight(name.replace(/\(你\)$/, "") || "群友", query)}: ${rich(line, query)}</li>`;
    })
    .join("");
  return `<button type="button" class="forward" data-do="forward" data-no="${no}">
    <strong>${esc(title)}</strong><ul>${rows}</ul><span>查看 ${count} 条转发消息</span></button>`;
}

// The whole of it, drawn like the message list.
function forwardRows(items) {
  return items
    .map((item, index) => {
      const previous = items[index - 1];
      const gap = item.ts && (!previous || item.ts - previous.ts > 900);
      const head = gap ? `<h3>${dayName(item.ts)} ${clock(item.ts)}</h3>` : "";
      const follows = !gap && previous && previous.uid === item.uid && previous.name === item.name;
      const name = item.name.replace(/\(你\)$/, "") || "群友";
      const nested = item.forwards
        .map(({ title, count, items: inner }) => `<details class="nested"><summary>${icon("right")}${esc(title)}<small>${count} 条</small></summary>${forwardRows(inner)}</details>`)
        .join("");
      const said = item.text ? messageHtml(item.text, item.images) : "";
      const bare = item.images.some((image) => image.size) && !item.text.replace(PICTURE, "").trim();
      // Forwards stored as mere text do not say which lines are the bot's own.
      const uid = item.uid || (name === botName() ? currentChat()?.bot : "");
      return `${head}<div class="line${follows ? " follows" : ""}">${avatar(name, uid)}
        <div class="said-by"><b>${esc(name)}</b></div>
        ${said ? `<div class="bubble${bare ? " bare" : ""}">${said}</div>` : ""}${nested}</div>`;
    })
    .join("");
}

async function openForward(no) {
  const { forwards } = await bridge.apiGet("forward", { chat: state.chat, no });
  openDialog({
    title: forwards[0]?.title || "聊天记录",
    wide: true,
    body: `<div class="log forwarded" data-no="${no}">${forwards.map(({ items }) => forwardRows(items)).join("")}</div>`,
  });
  $("dialog-body").scrollTop = 0;
  watchPreviews($("dialog-body"), $("dialog-body"));
}

const PICTURE = /(\[(?:表情包|图片)(?:：[^\]]*)?\])/g;

// Pictures inside a message are shown when their size is known. Elsewhere,
// and once the file is gone, the description is a small label.
function messageHtml(text, images = [], query = "") {
  const folded = text.match(/\[转发的聊天记录(?:：\n([\s\S]*)\n\s*)?\]/);
  if (folded) {
    const [before, after] = text.split(folded[0]);
    const first = (folded[1] || "").trim().split("\n")[0].slice(0, 40);
    return `${messageHtml(before, [], query)}<span class="pic">${icon("forward")}<span>合并转发${first ? `，${highlight(first, query)}…` : ""}</span></span>${messageHtml(after, [], query)}`;
  }
  let index = 0;
  return text
    .split(PICTURE)
    .map((piece, position) => {
      if (position % 2 === 0) return rich(piece, query);
      const sticker = piece.startsWith("[表情包");
      const words = piece.slice(1, -1).replace(/^(表情包|图片)：?/, "") || "还没有说明";
      const image = images[index++];
      if (image?.size) return pictureHtml(image, words, query);
      const key = image?.key;
      const body = `${icon(sticker ? "smile" : "image")}<span>${highlight(words, query)}</span>`;
      return key
        ? `<button type="button" class="pic" data-do="picture" data-key="${esc(key)}" title="看说明">${body}</button>`
        : `<span class="pic">${body}</span>`;
    })
    .join("");
}

// ---- lists that load more while scrolling ----

const edge = (way) => `<div class="more" data-way="${way}">${spinner}</div>`;
let edgeWatcher = null;

function watchEdges(root) {
  edgeWatcher?.disconnect();
  edgeWatcher = new IntersectionObserver(
    (entries) => {
      for (const { target, isIntersecting } of entries) if (isIntersecting) void loadMore(target);
    },
    { root, rootMargin: "400px 0px" },
  );
  for (const row of view.querySelectorAll("[data-way]")) edgeWatcher.observe(row);
}

async function loadMore(row) {
  if (row.dataset.busy) return;
  row.dataset.busy = "1";
  row.innerHTML = spinner;
  const mine = ticket;
  try {
    await TABS[state.tab].more(row.dataset.way, () => mine === ticket);
  } catch {
    delete row.dataset.busy;
    row.innerHTML = `<button class="btn small" type="button" data-do="more">没加载出来，再试一次</button>`;
  }
}

// What stays of a list when its newest entries were loaded again: the older
// ones, or nothing when the two no longer meet.
function stillValid(shown, latest) {
  const known = new Set(latest.map((item) => item.id));
  return shown.some((item) => known.has(item.id)) ? shown.filter((item) => !known.has(item.id)) : [];
}

// ---- header ----

function renderHeader() {
  const { chats } = state.overview;
  const select = $("chat");
  const option = (chat) => {
    const id = chat.chat.split(":").pop();
    const name = chat.name || (chat.group ? "群" : "私聊");
    return `<option value="${esc(chat.chat)}">${esc(name)}（${esc(id)}）</option>`;
  };
  const groups = chats.filter((chat) => chat.group);
  const people = chats.filter((chat) => !chat.group);
  select.innerHTML =
    (groups.length ? `<optgroup label="群">${groups.map(option).join("")}</optgroup>` : "") +
    (people.length ? `<optgroup label="私聊">${people.map(option).join("")}</optgroup>` : "");
  select.hidden = !chats.length;
  select.value = state.chat;

  const chat = currentChat();
  const id = state.chat.split(":").pop();
  $("chat-avatar").innerHTML = chat ? (chat.group ? groupAvatar : avatar)(chat.name || "群", id) : "";
  $("state").hidden = !chat;
  $("mute").hidden = !chat;
  $("forget").hidden = !chat;
  if (!chat) return;
  const muted = chat.muted > 0;
  const left = chat.muted >= 3600 ? `${(chat.muted / 3600).toFixed(1).replace(/\.0$/, "")} 小时` : `${Math.ceil(chat.muted / 60)} 分钟`;
  state.quiet = muted ? `安静中，还有 ${left}` : "";
  renderDoing();
  $("mute").title = muted ? "让它说话" : "让它安静";
  $("mute").innerHTML = muted ? `${icon("sound")}<span>让它说话</span>` : `${icon("mute")}<span>让它安静</span>`;
  for (const tab of document.querySelectorAll("#tabs [data-tab]")) {
    tab.classList.toggle("flag", tab.dataset.tab === "overview" && state.overview.problems.length > 0);
  }
}

// What the bot does right now, in the header and below the messages.
function renderDoing() {
  const now = state.live?.chats[state.chat] || { state: currentChat()?.state || "idle" };
  const replying = now.state === "replying" && now.to?.length;
  const people = replying ? `${now.to.slice(0, 2).join("、")}${now.to.length > 2 ? ` 等 ${now.to.length} 人` : ""}` : "";
  const resting = now.state === "idle" && !currentChat()?.joins ? "只在被叫到时回" : LOOP_STATES[now.state] || "";
  const text = replying ? `正在回 ${people}` : resting;
  const tone = state.quiet && !replying ? "muted" : now.state;
  const label = tone === "muted" ? state.quiet : text;
  const step = !replying
    ? ""
    : now.sending
      ? "在发"
      : now.tool
        ? `在${TOOLS[now.tool] || `用 ${now.tool}`}`
        : now.redo
          ? "对方又补充了，在重写"
          : "在写";
  $("state").className = `state ${tone}`;
  $("state").innerHTML = `<i></i><span>${esc(label)}</span>`;
  const strip = $("doing");
  if (!strip) return;
  strip.className = `doing state ${tone}`;
  strip.innerHTML = `<i></i><span>${esc(label)}</span>${step ? `<span>${esc(step)}</span>` : ""}<time id="doing-time"></time>`;
  renderDoingTime();
}

function renderDoingTime() {
  const now = state.live?.chats[state.chat];
  const box = $("doing-time");
  if (!box || !now) return;
  const age = state.live.ages[state.chat] + (performance.now() - state.live.at) / 1000;
  const resting = now.state === "idle" || (state.quiet && now.state !== "replying");
  box.textContent = resting ? "" : `${Math.floor(age)} 秒`;
}

function renderTabs() {
  for (const tab of document.querySelectorAll("#tabs [data-tab]")) {
    tab.setAttribute("aria-selected", tab.dataset.tab === state.tab);
    tab.tabIndex = tab.dataset.tab === state.tab ? 0 : -1;
    if (tab.dataset.tab === state.tab) tab.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
}

async function loadOverview() {
  state.overview = await bridge.apiGet("overview");
  const { chats } = state.overview;
  if (!chats.some((chat) => chat.chat === state.chat)) {
    state.chat = (chats.find((chat) => chat.group) || chats[0])?.chat || "";
  }
  renderHeader();
}

// ---- overview ----

const spanQuery = () => ({ chat: state.chat, span: state.span });

async function loadStatistics() {
  state.statistics = state.chat ? await bridge.apiGet("statistics", spanQuery()) : null;
}

// Apart from the rest: the first time the server needs seconds for it.
async function loadWords() {
  const asked = JSON.stringify(spanQuery());
  const { words } = await bridge.apiGet("words", spanQuery());
  if (asked !== JSON.stringify(spanQuery())) return;
  state.words = words;
  if (state.tab === "overview" && view.querySelector(".board")) renderOverview();
}

const problemsHtml = () =>
  state.overview.problems.length
    ? `<section class="notice">${icon("alert")}<ul>${state.overview.problems
        .map((text) => `<li>${esc(text)}</li>`)
        .join("")}</ul></section>`
    : "";

function spanText({ from, to, days, spoken }) {
  if (days === 1) return `${dayName(from)}${dayName(from) === "今天" ? "到现在" : "一整天"}`;
  return `${dayName(from)}到${dayName(to)}${spoken < days ? `，${days} 天里有 ${spoken} 天有记录` : `，一共 ${days} 天`}`;
}

// On a phone fewer people fit into the ring.
const phone = matchMedia("(max-width: 640px)");
phone.addEventListener("change", () => {
  if (state.tab === "overview" && state.statistics) renderOverview();
});

// Only cards that say something new are drawn again.
const painted = new Map();
function paint(name, html) {
  if (painted.get(name) === html) return;
  painted.set(name, html);
  view.querySelector(`[data-card="${name}"]`).innerHTML = html;
}

function renderOverview() {
  const chat = currentChat();
  if (!chat) {
    view.innerHTML = `${problemsHtml()}<section class="card">${empty("还没有聊天记录", "群里有人说话后，这里就会有内容。", "chat")}</section>`;
    return;
  }
  const latest = state.decisions.filter((item) => item.state === "sent").slice(0, 4);
  const { tiles, cards } = board(state.statistics, state.words, {
    chat: state.chat,
    group: chat.group,
    narrow: phone.matches,
    bot: { name: botName(), uid: chat.bot },
    latest: latest.map(decisionRow).join(""),
    thumb: (key) => `<i class="thumb" ${preview(key)}>${previewImage(key)}</i>`,
  });
  const layout = cards.map(([name, width]) => `${name}:${width}`).join();
  if (view.querySelector(".board")?.dataset.layout !== layout) {
    painted.clear();
    view.innerHTML = `<div data-card="problems"></div>
      <div class="span-bar"><p data-card="span"></p>${segmented("span", SPANS, state.span, "统计哪段时间")}</div>
      <div class="tiles" data-card="tiles" style="--tiles:${chat.group ? 6 : 4}"></div>
      <div class="board" data-layout="${layout}">${cards
        .map(([name, width]) => `<section class="card w${width} ${name}-card" data-card="${name}"></section>`)
        .join("")}</div>`;
  }
  paint("problems", problemsHtml());
  paint("span", spanText(state.statistics.span));
  paint("tiles", tiles);
  for (const [name, , html] of cards) paint(name, html);
  for (const button of view.querySelectorAll('[data-do="span"]')) {
    button.setAttribute("aria-pressed", button.dataset.value === state.span);
  }
  watchPreviews(document);
}

function openPerson(uid) {
  const chat = currentChat();
  const bot = { name: botName(), uid: chat.bot };
  const body = personCard(state.statistics, uid, bot);
  if (!body) return toast("这段时间他没说过话");
  const buttons = uid
    ? `<button class="btn subtle" type="button" data-do="known" data-uid="${esc(uid)}">称呼和记忆</button>`
    : "";
  openDialog({
    title: SPANS.find(([key]) => key === state.span)[1],
    body: `<div class="person-card">${body}</div>`,
    foot: `${buttons}<button class="btn primary" type="button" data-do="said-by" data-uid="${esc(uid)}">看说过的话</button>`,
  });
  $("dialog-body").scrollTop = 0;
}

// ---- usage ----

async function loadUsage() {
  const [usage] = await Promise.all([bridge.apiGet("usage"), loadOverview()]);
  state.usage = usage;
  if (!usage.days.includes(state.day)) state.day = usage.days[usage.days.length - 1];
}

function usageCard() {
  const { usage, days } = state.usage;
  const value = (day, purpose, metric = state.metric) => usage[day]?.[purpose]?.[metric] || 0;
  const total = (day) => PURPOSES.reduce((sum, [key]) => sum + value(day, key), 0);
  const top = niceTop(Math.max(...days.map(total)));
  const unit = state.metric === "calls" ? "次" : "token";
  const columns = days
    .map((day, index) => {
      const parts = PURPOSES.map(([key], at) => {
        const share = (value(day, key) / top) * 100;
        return share ? `<i class="s${at + 1}" style="height:${share.toFixed(2)}%"></i>` : "";
      });
      const label = (days.length - 1 - index) % 5 ? "" : `<span>${Number(day.slice(5, 7))}/${Number(day.slice(8))}</span>`;
      return `<button type="button" class="bar" data-do="pick-day" data-value="${day}" aria-pressed="${day === state.day}"
        data-tip="${esc(`${amount(total(day))} ${unit}\n${dayLabel(day)}`)}"><b>${parts.reverse().join("")}</b>${label}</button>`;
    })
    .join("");
  const rows = PURPOSES.map(([key, label], index) => {
    const cached = value(state.day, key, "cached");
    return `<tr><th><i class="swatch s${index + 1}"></i>${label}</th>
      <td>${amount(value(state.day, key, "calls"))}</td>
      <td>${amount(value(state.day, key, "input"))}</td><td>${amount(cached)}</td>
      <td>${amount(value(state.day, key, "output"))}</td></tr>`;
  }).join("");
  const metrics = [
    ["input", "输入"],
    ["output", "输出"],
    ["calls", "次数"],
  ];
  const legend = PURPOSES.map(([, label], index) => `<span><i class="s${index + 1}"></i>${label}</span>`).join("");
  return `<section class="card w8">
    <div class="card-head"><h2>每天用了多少</h2>${segmented("metric", metrics, state.metric, "看哪个数")}</div>
    <div class="plot">
      <div class="scale" aria-hidden="true"><span>${amount(top)}</span><span>${amount(top / 2)}</span><span>0</span></div>
      <div class="bars" style="grid-template-columns:repeat(${days.length},minmax(0,1fr))">${columns}</div>
    </div>
    <div class="legend under-plot">${legend}</div>
    <div class="table-box"><table class="numbers">
      <thead><tr><th>${dayLabel(state.day)}</th><td>次数</td><td>输入</td><td>其中缓存</td><td>输出</td></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
    <p class="fine foot">单位是 token。点柱子看那一天。回复中途用了工具时，只算最后一轮请求。</p>
  </section>`;
}

function usageTiles() {
  const { usage, days } = state.usage;
  const sum = (count, metric, purposes = PURPOSES) =>
    days.slice(-count).reduce((all, day) => all + purposes.reduce((part, [key]) => part + (usage[day]?.[key]?.[metric] || 0), 0), 0);
  const tile = (symbol, label, [value, small], unit, note) =>
    `<section class="tile">${icon(symbol)}<h3>${label}</h3><strong>${value}<small>${small} ${unit}</small></strong><p>${note}</p></section>`;
  const span = (label, count, symbol) => {
    const input = sum(count, "input");
    const cached = input ? `，${percent(sum(count, "cached") / input)} 走了缓存` : "";
    return tile(symbol, label, split(input + sum(count, "output")), "token", `调用 ${amount(sum(count, "calls"))} 次${cached}`);
  };
  const reply = [PURPOSES[1]];
  const replies = sum(7, "calls", reply);
  const each = replies ? Math.round((sum(7, "input", reply) + sum(7, "output", reply)) / replies) : 0;
  return `<div class="tiles" style="--tiles:4">${span("今天", 1, "sunrise")}${span("近 7 天", 7, "coins")}${span("近 30 天", 30, "chart")}${tile("reply", "平均写一条回复", split(each), "token", "近 7 天")}</div>`;
}

function setupCard(chat) {
  const { models, companions } = state.overview;
  const rows = [...(chat ? [{ for: "回复", ...chat.model, shared: false }] : []), ...models]
    .map((row) => {
      const notes = [row.effort ? `思考强度 ${row.effort}` : "", row.tools ? "能联网" : "", row.shared ? "没单独选，跟着默认模型走" : ""];
      return `<li><span>${row.for}</span><div><strong>${esc(row.id || "没有可用的模型")}</strong><small>${esc(notes.filter(Boolean).join("，"))}</small></div></li>`;
    })
    .join("");
  const friends = companions
    .map(
      (item) => `<li class="${item.active ? "on" : ""}"><i></i><div><strong>${esc(item.name)}</strong><small>${esc(item.what)}${item.active ? "" : "（没装或没开）"}</small></div></li>`,
    )
    .join("");
  return `<div class="w4 stacked"><section class="card setup">
      <div class="card-head"><h2>用的模型</h2><button class="btn subtle small" type="button" data-do="go" data-value="settings">去设置${icon("right")}</button></div>
      <ul class="models">${rows}</ul></section>
    <section class="card setup"><div class="card-head"><h2>配合的插件</h2></div><ul class="companions">${friends}</ul></section></div>`;
}

function renderUsage() {
  view.innerHTML = `${usageTiles()}<div class="board">${usageCard()}${setupCard(currentChat())}</div>`;
}

// ---- decisions ----

function decisionRow(item) {
  const seen = item.messages.length
    ? item.messages
        .map((message) => `<p><b>${esc(message.name)}</b>${messageHtml(message.text)}</p>`)
        .join("")
    : `<p class="faint">原消息已经不在记录里了</p>`;
  const [outcome, tone] = outcomeOf(item) || ["", "calm"];
  const source = item.source === "called" ? "被叫到" : "自己插话";
  let said;
  if (item.state === "sent") {
    said = `<div class="bubble">${messageHtml(item.output)}</div>
      <span class="why">${source}${item.source === "called" ? "" : `：${esc(item.reason)}`}</span>`;
  } else {
    const reason = item.reason && item.source !== "called" ? `：${esc(item.reason)}` : "";
    const what = item.state === "reacted" ? messageHtml(item.output.replace(/^（|）$/g, "")) : outcome;
    said = `<span class="outcome ${tone}">${tone === "bad" ? icon("alert") : ""}<span>${what}${reason}</span></span>`;
  }
  const wait = item.stats.wait ? `<span class="wait" title="从看到消息到发出">${Math.round(item.stats.wait)} 秒</span>` : "";
  return `<button type="button" class="decision ${item.reply ? "spoke" : "kept"}" data-do="decision" data-id="${item.id}">
    <time>${clock(item.ts)}</time><div class="seen">${seen}</div><div class="said">${said}</div>${wait}
  </button>`;
}

async function loadDecisions(renew = false) {
  const { items } = await bridge.apiGet("decisions", {
    chat: state.chat,
    kind: state.tab === "decisions" ? state.kind : "",
  });
  const older = renew ? stillValid(state.decisions, items) : [];
  state.decisions = [...items, ...older];
  if (!older.length) state.decisionsEnd = items.length < 40;
}

async function moreDecisions(way, current) {
  const before = state.decisions[state.decisions.length - 1]?.id;
  const { items } = await bridge.apiGet("decisions", { chat: state.chat, kind: state.kind, before });
  if (!current() || state.decisions[state.decisions.length - 1]?.id !== before) return;
  state.decisions.push(...items);
  state.decisionsEnd = items.length < 40;
  renderDecisions();
}

function renderDecisions() {
  let day = "";
  const rows = state.decisions
    .map((item) => {
      const name = dayName(item.ts);
      const head = name === day ? "" : `<h3>${name}</h3>`;
      day = name;
      return head + decisionRow(item);
    })
    .join("");
  view.innerHTML = `<div class="toolbar">${segmented("kind", KINDS, state.kind)}</div>
    <section class="card">
      ${rows ? `<div class="feed long">${rows}</div>` : empty("没有这类记录", "换个筛选看看，或者等群里热闹一点。")}
      ${rows && !state.decisionsEnd ? edge("older") : ""}
    </section>`;
  watchEdges(document);
}

function tokensText(stats, prefix) {
  const parts = [];
  if (stats[`${prefix}_seconds`] !== undefined) parts.push(seconds(stats[`${prefix}_seconds`]));
  if (stats[`${prefix}_input`]) {
    const cached = stats[`${prefix}_cached`];
    parts.push(`输入 ${amount(stats[`${prefix}_input`])}${cached ? `（缓存 ${amount(cached)}）` : ""}`);
  }
  if (stats[`${prefix}_output`]) parts.push(`输出 ${amount(stats[`${prefix}_output`])}`);
  return parts.join("，");
}

const fold = (title, text, open = false) =>
  text
    ? `<details class="fold" ${open ? "open" : ""}><summary>${icon("right")}<span>${esc(title)}</span><small>${text.length.toLocaleString("zh-CN")} 字</small></summary>
        <div class="code"><button class="btn small icon subtle" type="button" data-do="copy" title="复制" aria-label="复制">${icon("copy")}</button><pre>${esc(text)}</pre></div></details>`
    : "";

// What a tool was asked for, in a few words.
const ARGUMENTS = {
  number: (value) => `#${value}`,
  which: (value) => `第 ${value} 张`,
  part: (value) => `第 ${value} 部分`,
};
const askedFor = (args) =>
  Object.entries(args || {})
    .filter(([, value]) => value && String(value))
    .map(([key, value]) => ARGUMENTS[key]?.(value) ?? (typeof value === "string" ? value : JSON.stringify(value)))
    .join("，");

const callHtml = ({ name, args, seconds: took, result }) => {
  const known = took !== undefined;
  const text = `它填的：${JSON.stringify(args || {}, null, 1).replace(/\n\s*/g, " ")}\n\n${known ? `工具回的：\n${result || "（什么都没有）"}` : "这次没有跑完。"}`;
  return `<details class="fold call"><summary>${icon("right")}<span>${esc(TOOLS[name] || name)}</span><span class="asked">${esc(askedFor(args))}</span><small>${known ? seconds(took) : "没跑完"}</small></summary>
    <div class="code"><button class="btn small icon subtle" type="button" data-do="copy" title="复制" aria-label="复制">${icon("copy")}</button><pre>${esc(text)}</pre></div></details>`;
};

const stepHtml = (name, title, meta, body, tone = "") =>
  `<li class="${tone}"><span class="step-icon">${icon(name)}</span><div><h3>${title}${meta ? `<small>${meta}</small>` : ""}</h3>${body}</div></li>`;

function renderDrawer(detail) {
  const { gate, reply, raw, remark, thinking, error, lookups, calls, fixed } = detail.detail;
  const stats = detail.stats;
  const called = detail.source === "called";
  $("drawer-title").textContent = called ? (stats.named ? "有人提到它" : "有人叫它") : detail.state === "skip" ? "没去问模型" : detail.reply ? "自己插话" : "没开口";
  $("drawer-sub").textContent = `${dayName(detail.ts)} ${clock(detail.ts)}`;
  const steps = [];
  const seen = detail.messages.map((message) => `<p>${messagesLink(`#${message.no}`, message.no, 0, "no")}<b>${esc(message.name)}</b>${messageHtml(message.text)}</p>`);
  steps.push(
    stepHtml(
      "chat",
      detail.reply ? "要回的消息" : "最后几条新消息",
      stats.seen?.length ? `这一批共 ${stats.seen.length} 条` : "",
      `<div class="quoted">${seen.join("") || "<p class='faint'>原消息已经不在记录里了</p>"}</div>`,
    ),
  );
  const verdict = called
    ? `<p>${esc(detail.reason)}，${stats.named ? "没有 @ 它，接不接由它看完聊天自己定。" : "一定会回，不用判断。"}</p>`
    : `<p>${detail.reply ? "开口" : "不开口"}：${esc(detail.reason || "没写理由")}</p>${detail.point ? `<p>想说的大意：${esc(detail.point)}</p>` : ""}`;
  steps.push(
    stepHtml(
      "bulb",
      "判断",
      tokensText(stats, "gate"),
      verdict +
        (gate ? fold("判断规则", gate.system) + fold("它看到的聊天", gate.log) + fold("它当时的思考", gate.thinking) + fold("模型原话", gate.raw) : ""),
      detail.state === "error" && !detail.reply ? "bad" : "",
    ),
  );
  if (detail.reply) {
    const labels = { system: "人格和规则", user: "聊天记录", assistant: "它先说的", tool: "工具结果" };
    const messages = reply?.messages || [];
    const requests = messages.map((message, index) =>
      fold(index === messages.length - 1 && message.role === "user" ? "这次要它做什么" : labels[message.role] || message.role, message.text),
    );
    const tools = reply?.tools?.length ? `<p class="faint">能用的工具：${reply.tools.map(esc).join("、")}</p>` : "";
    const redo = stats.redo ? "<p>写到一半对方又补充了，所以重写了一次。</p>" : "";
    steps.push(stepHtml("edit", "写回复", tokensText(stats, "reply"), redo + requests.join("") + tools + fold("它当时的思考", thinking) + fold("模型原话", raw)));
    if (remark) {
      steps.push(stepHtml("chat", "查之前先说了一句", `从看到消息算起 ${seconds(stats.remark)}`, `<div class="bubble">${messageHtml(remark)}</div>`));
    }
    if (calls?.length) {
      steps.push(stepHtml("zap", "用了工具", `${calls.length} 次`, calls.map(callHtml).join("")));
    }
    const art = detail.detail.painting;
    if (art) {
      const via = art.mode === "images" ? "Images" : "Responses";
      const seen = art.seen === "native" ? "同一轮生成后作答" : art.seen === "vision" ? "主模型已收到整批成图并作答" : "尚未确认看图";
      const refs = art.parents.length ? " · 参考图 " + art.parents.map(p => typeof p === "number" ? "图 " + p : p).join("、") : "";
      const order = art.order.length ? " · 发送顺序 " + art.order.join(" → ") : "";
      const previous = art.resume_from ? " · 接着 #" + Number(art.resume_from) + " 画" : "";
      steps.push(stepHtml("image", "画图 · " + esc(art.state), via,
        `<p>回复 #${Number(art.number)}${previous}${esc(refs)} · 收到 ${Number(art.count)} 张 · ${seen}${esc(order)}</p>` +
        fold("看图后的回复", art.text) + (art.error ? `<p class="error">${esc(art.error)}</p>` : "")));
    }
    if (lookups?.length) {
      steps.push(stepHtml("search", "查了什么", "", `<ul>${lookups.map((text) => `<li>${esc(text)}</li>`).join("")}</ul>`));
    }
    const link = (no) => messagesLink(`#${no}`, no, 0, "link");
    const [outcome, tone] = outcomeOf(detail) || ["发出去了", "good"];
    const cut = stats.cut ? "<p>说到一半对方撤回了，后面的没再发。</p>" : "";
    const result = detail.output ? `<div class="bubble">${messageHtml(detail.output)}</div>${cut}` : "";
    const better = fixed?.length ? `<p>看过原图，顺手把 ${[...new Set(fixed)].map(link).join("、")} 的图片说明改对了。</p>` : "";
    const kept = tone === "bad" && called ? "<p>什么都没发，聊天记录里记了一笔，它知道自己没回成。</p>" : "";
    steps.push(
      stepHtml(
        tone === "bad" ? "alert" : tone === "good" ? "check" : "x",
        outcome,
        stats.wait ? `从看到消息算起 ${seconds(stats.wait)}` : "",
        result + better + (error ? `<p class="error">${esc(error)}</p>` : "") + kept,
        tone,
      ),
    );
  }
  const trimmed = !gate && !reply && detail.state !== "skip" && !(called && detail.state === "writing");
  $("drawer-body").innerHTML = `<ol class="steps">${steps.join("")}</ol>
    ${trimmed ? `<p class="fine">完整的请求只留 14 天，这一次的已经清理了。</p>` : ""}`;
  $("drawer-body").scrollTop = 0;
  const index = state.decisions.findIndex((row) => row.id === detail.id);
  for (const button of document.querySelectorAll("#drawer [data-do=step]")) {
    button.disabled = index < 0 || !state.decisions[index + Number(button.dataset.by)];
  }
}

async function openDecision(id) {
  const detail = await bridge.apiGet("decision", { id });
  state.open = id;
  renderDrawer(detail);
  if (!$("drawer").open) $("drawer").showModal();
}

// ---- messages ----

const filtered = () => Boolean(state.range) || Object.values(state.filter).some(Boolean);

// The messages before and after one, with that one marked.
const around = (no) => ({ first: Math.max(1, no - 30), last: no + 15, mark: no });

// Leads to the original messages, with some context around a single one.
const messagesLink = (text, first, last = 0, tone = "link") =>
  `<button type="button" class="${tone}" data-do="show-messages" data-first="${first}" data-last="${last}" title="看当时的原文">${text}</button>`;

const chatQuery = () => {
  const wanted = Object.fromEntries(Object.entries(state.filter).filter(([, value]) => value));
  if (state.range) return { chat: state.chat, from: state.range.first, to: state.range.last };
  return { chat: state.chat, ...wanted };
};

// The message somebody answers, as QQ shows it: who and when, then what.
// It leads to the message itself.
function quoteHtml(quote, day) {
  if (!quote) return "";
  if (!quote.no) return `<span class="quote">引用的那条没有记录</span>`;
  const when = `${dayName(quote.ts) === day ? "" : `${dayName(quote.ts)} `}${clock(quote.ts)}`;
  const images = quote.images.map((image) => (image.size ? image : null));
  let index = 0;
  const text = quote.text.replace(PICTURE, (label) => (images[index++] ? "" : label)).trim();
  const thumbs = images
    .filter(Boolean)
    .slice(0, 4)
    .map(({ key, size: [width, height] }) => {
      const wide = Math.round(Math.min(120, Math.max(36, (56 * width) / height)));
      return `<i class="thumb" style="width:${wide}px" ${preview(key)}>${previewImage(key)}</i>`;
    })
    .join("");
  return `<button type="button" class="quote" data-do="to-quoted" data-to="${quote.no}" title="看原消息">
    <span class="by"><b>${esc(quote.name.replace(/\(你\)$/, ""))}</b><time>${when}</time>${quote.recalled ? "已撤回" : ""}${icon("jump")}</span>${
      thumbs ? `<span class="thumbs">${thumbs}</span>` : ""
    }${text ? `<span class="what">${messageHtml(text)}</span>` : ""}</button>`;
}

// QQ's own pictures for pokes, for the few that come without an address.
const POKES = { 拍了拍: 1, 亲了亲: 3, 抱了抱: 5, 喷了喷: 7, 揉了揉: 8, 捏了捏: 9, 踢了踢: 10 };

// One line as QQ shows it. A picture from 「创意玩法」 says itself what was done.
function pokeHtml({ action, target, suffix, img, count }, name) {
  const source = img || `https://tianquan.gtimg.cn/nudgeaction/item/${POKES[action] || 0}/expression.jpg`;
  const effect = source.includes("/nudgeeffect/");
  const picture = `<img ${effect ? 'class="effect" ' : ""}src="${esc(source)}" alt="${effect ? esc(action) : ""}" referrerpolicy="no-referrer" />`;
  return `<span><b>${esc(name)}</b>${picture}<i>${esc(action)}</i><b>${esc(target === name ? "自己" : target || "群友")}</b>${esc(suffix)}${
    count > 1 ? `<em>× ${count}</em>` : ""
  }</span>`;
}

async function loadChat() {
  const answer = await bridge.apiGet("messages", chatQuery());
  state.chatLog = answer.items;
  state.chatPage = 1;
  state.chatMore = answer.more;
  state.chatNewer = answer.newer;
  state.chatStart = answer.start;
  state.chatTotal = answer.total;
  state.people = answer.people || state.people;
}

async function moreChat(way, current) {
  const log = state.chatLog;
  const [first, last] = [log[0], log[log.length - 1]];
  const ask = chatQuery();
  if (way === "newer") Object.assign(ask, { from: last.no + 1, to: last.no + 60 });
  else if (state.range) Object.assign(ask, { from: Math.max(1, first.no - 60), to: first.no - 1 });
  else if (filtered()) ask.page = state.chatPage + 1;
  else ask.before = first.id;
  const answer = await bridge.apiGet("messages", ask);
  // Someone else changed the list meanwhile; the new edge asks again.
  if (!current() || state.chatLog[0] !== first || state.chatLog[state.chatLog.length - 1] !== last) return;
  if (way === "newer") {
    state.chatLog = [...log, ...answer.items];
    state.chatNewer = answer.newer && answer.items.length > 0;
    if (!state.chatNewer) {
      // Scrolled all the way down: this is the normal list again.
      state.range = null;
      renderChat("here");
      return;
    }
  } else {
    state.chatLog = [...answer.items, ...log];
    state.chatMore = answer.more && answer.items.length > 0;
    if (ask.page) state.chatPage = ask.page;
  }
  renderLog(way === "newer" ? "here" : "end-distance");
}

// Put what is new under the plain list, without moving what is being read.
async function refreshChat(current) {
  const answer = await bridge.apiGet("messages", { chat: state.chat });
  const log = $("log");
  if (!current() || !log || filtered()) return;
  const selected = getSelection();
  if (!selected.isCollapsed && log.contains(selected.anchorNode)) return;
  const newest = state.chatLog[state.chatLog.length - 1]?.id || 0;
  const older = stillValid(state.chatLog, answer.items);
  const next = [...older, ...answer.items];
  if (answer.start === state.chatStart && JSON.stringify(next) === JSON.stringify(state.chatLog)) return;
  const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  if (!older.length) state.chatMore = answer.more;
  state.chatLog = next;
  state.chatStart = answer.start;
  state.people = answer.people || state.people;
  renderLog(atEnd || !older.length ? "end" : "here");
  if (!atEnd && answer.items.some((item) => item.id > newest)) $("to-end").hidden = false;
}

function chatRow(item, previous) {
  const day = dayName(item.ts);
  const gap = !previous || item.ts - previous.ts > 900 || dayName(previous.ts) !== day;
  const head = gap ? `<h3>${previous && dayName(previous.ts) === day ? "" : `${day} `}${clock(item.ts)}</h3>` : "";
  const follows = !gap && !previous.poke && previous.uid === item.uid && previous.self === item.self;
  const name = item.name.replace(/\(你\)$/, "");
  const who = item.self ? "" : `昵称：${item.nick}\nQQ：${item.uid}`;
  const why = item.decision
    ? `<button type="button" class="btn icon subtle small" data-do="decision" data-id="${item.decision}" title="${item.self ? "为什么说这句" : "它当时怎么想的"}" aria-label="${item.self ? "为什么说这句" : "它当时怎么想的"}">${icon("why")}</button>`
    : "";
  const notes = [];
  if (item.recalled) {
    const by = item.recalled_by ? `被${item.recalled_by}撤回` : "撤回了";
    notes.push(["undo", `${dayName(item.recalled) === day ? "" : `${dayName(item.recalled)} `}${clock(item.recalled)} ${by}`]);
  }
  if (item.hidden) notes.push(["hidden", "在不理的名单里，没给它看"]);
  // The models are told more about where a lookup came from than people need.
  if (item.note) notes.push([item.self ? "search" : item.note.startsWith("已由") ? "check" : "alert", item.note.replace(/^你当时真的查过，上面的话是照查到的内容说的：|^你当时查过：/, "")]);
  const marked = state.range?.mark === item.no;
  if (item.poke) {
    return `${head}<p class="poke${marked ? " marked" : ""}" data-no="${item.no}" title="#${item.no}，${clock(item.ts)}">${pokeHtml(item.poke, name)}</p>`;
  }
  const reactions = item.reactions
    .map(({ label, names, mine }) => {
      const some = names.length > 3 ? `${names.slice(0, 2).join("、")} 等 ${names.length} 人` : names.join("、");
      return `<span class="${mine ? "mine" : ""}" title="${esc(names.join("、"))}"><i>${withFaces(label, esc)}</i>${esc(some)}</span>`;
    })
    .join("");
  const drawn = item.forwards?.length || item.images.some((image) => image.size);
  const bare = !item.quote && drawn && !item.text.replace(PICTURE, "").trim();
  return `${head}<div class="line ${item.self ? "self" : ""} ${follows && !marked ? "follows" : ""} ${item.recalled ? "recalled" : ""} ${marked ? "marked" : ""}" data-no="${item.no}">
    ${avatar(name, item.self ? currentChat()?.bot : item.uid)}
    <div class="said-by"><b title="${esc(who)}">${esc(name)}</b><em>#${item.no}</em></div>
    <div class="bubble${bare ? " bare" : ""}" title="#${item.no}，${clock(item.ts)}">${quoteHtml(item.quote, day)}${item.text ? messageHtml(item.text, item.images, state.filter.q) : ""}${(item.forwards || []).map((forward) => forwardCard(forward, item.no, state.filter.q)).join("")}</div>${why}
    ${reactions ? `<p class="reactions">${reactions}</p>` : ""}
    ${notes.map(([name, text]) => `<p class="note">${icon(name)}<span>${esc(text)}</span></p>`).join("")}
  </div>`;
}

function logHtml() {
  const start = filtered() ? 0 : state.chatStart;
  const fence = `<div class="fence"><span>以上的它不再看</span><button class="btn subtle small" type="button" data-do="remember-all">${icon("undo")}还是让它看</button></div>`;
  let fenced = !start;
  const rows =
    state.chatLog
      .map((item, index) => {
        const here = !fenced && item.id > start;
        fenced ||= here;
        return (here ? fence : "") + chatRow(item, here ? null : state.chatLog[index - 1]);
      })
      .join("") + (fenced ? "" : fence);
  if (!state.chatLog.length) {
    return empty(filtered() ? "没有找到" : "还没有消息", filtered() ? "换个条件试试。多个词用空格隔开，要同时出现。" : "群里有人说话后，这里就会有内容。");
  }
  return (state.chatMore ? edge("older") : "") + rows + (state.chatNewer ? edge("newer") : "");
}

// Draw the messages. `keep` says what stays in place: "end" shows the newest,
// "end-distance" suits older ones added on top, "here" anything added below.
function renderLog(keep) {
  const log = $("log");
  const { scrollTop, scrollHeight } = log;
  log.innerHTML = logHtml();
  const marked = keep === "end" && log.querySelector(".marked");
  if (marked) marked.scrollIntoView({ block: "center" });
  else if (keep === "end") log.scrollTop = state.range ? 0 : log.scrollHeight;
  else log.scrollTop = keep === "here" ? scrollTop : log.scrollHeight - scrollHeight + scrollTop;
  watchEdges(log);
  watchPreviews(log);
}

function renderChat(keep = "end") {
  const { q, uid, kind, day } = state.filter;
  const scrollTop = $("log")?.scrollTop;
  const people = state.people
    .map((person) => `<option value="${esc(person.uid)}" ${person.uid === uid ? "selected" : ""}>${esc(person.name)}（${person.messages}）</option>`)
    .join("");
  const { range, chatTotal } = state;
  view.innerHTML = `<div class="toolbar filters">
      ${
        range
          ? `<span class="tag">${range.mark ? `#${range.mark} 前后` : `#${range.first} 到 #${range.last}`}<button type="button" data-do="leave-range" title="回到最新" aria-label="回到最新">${icon("x")}</button></span>`
          : ""
      }
      ${searchBox("chat-search", q, "搜内容、图片说明、人名")}
      <select id="chat-person" aria-label="只看谁说的"><option value="">所有人</option>${people}</select>
      <span class="date"><input id="chat-day" type="date" value="${esc(day)}" aria-label="只看哪天" />${
        day ? `<button type="button" class="btn icon subtle small" data-do="clear-day" aria-label="不限日期">${icon("x")}</button>` : ""
      }</span>
      ${segmented("chat-kind", MESSAGE_KINDS, kind)}
      ${chatTotal === null ? "" : `<span class="fine">找到 ${chatTotal.toLocaleString("zh-CN")} 条</span>`}
    </div>
    <section class="card chat">
      <div class="log" id="log" role="region" aria-label="消息" tabindex="-1"></div>
      <div class="floats">
        <button class="soft" id="back" type="button" data-do="back" hidden>${icon("undo")}回到刚才那条</button>
        <button id="to-end" type="button" data-do="to-end" hidden>${icon("down")}有新消息</button>
      </div>
      <div class="doing state" id="doing"></div>
    </section>`;
  const log = $("log");
  log.addEventListener("scroll", () => {
    if (log.scrollHeight - log.scrollTop - log.clientHeight < 60) $("to-end").hidden = true;
    renderBack();
  });
  renderLog(keep === "here" ? "end" : keep);
  if (keep === "here") log.scrollTop = scrollTop;
  renderBack();
  renderDoing();
}

// ---- from a quote to the message and back ----

const rowOf = (no) => $("log")?.querySelector(`[data-no="${no}"]`);

function inSight(row) {
  const [log, { top, bottom }] = [$("log").getBoundingClientRect(), row.getBoundingClientRect()];
  return bottom > log.top + 12 && top < log.bottom - 12;
}

// Bring a message into view and let it light up. Says whether it is there.
function spot(no) {
  const row = rowOf(no);
  if (!row) return false;
  const log = $("log");
  const [box, place] = [log.getBoundingClientRect(), row.getBoundingClientRect()];
  if (place.top < box.top || place.bottom > box.bottom) {
    log.scrollTop += place.top - box.top - Math.max(0, (box.height - place.height) / 2);
  }
  row.classList.remove("spot");
  // Starts again when it is still lit from the last time.
  void row.offsetWidth;
  row.classList.add("spot");
  return true;
}

// The way back is only offered while the place one came from is out of sight.
function renderBack() {
  if (!$("back")) return;
  const last = state.trail.at(-1);
  const row = last && !last.list && rowOf(last.no);
  if (row && inSight(row)) state.trail.pop();
  $("back").hidden = !state.trail.length;
}

// What the list needs to look the same again later.
const chatList = () => {
  const { range, filter, chatLog, chatMore, chatNewer, chatStart, chatTotal, chatPage } = state;
  return { range, filter, chatLog, chatMore, chatNewer, chatStart, chatTotal, chatPage };
};

async function toQuoted(from, to) {
  if (rowOf(to)) {
    state.trail.push({ no: from });
    spot(to);
    renderBack();
    return;
  }
  const trail = [...state.trail, { no: from, list: chatList(), top: $("log").scrollTop }];
  state.filter = { q: "", uid: "", kind: "", day: "" };
  state.range = around(to);
  const loading = show();
  const mine = ticket;
  await loading;
  if (mine !== ticket) return;
  state.trail = trail;
  renderBack();
}

function goBack() {
  const { no, list, top } = state.trail.pop();
  if (list) {
    // Whatever is still loading belongs to the list one leaves.
    ticket += 1;
    view.classList.remove("loading");
    Object.assign(state, list);
    renderChat();
    $("log").scrollTop = top;
  }
  spot(no);
  renderBack();
  if (list) void catchUp();
}

const setStart = (button, undo) =>
  attempt(button, async () => {
    await bridge.apiPost("forget", { chat: state.chat, undo });
    await show();
    toast(undo ? "又能看到之前的聊天了" : "清空了，只看之后的聊天。想撤销去「消息」页");
  });

// ---- people ----

async function loadMemory() {
  state.memory = await bridge.apiGet("members", { chat: state.chat, q: state.memoryQuery });
}

// Names picked up from the chat count once they were heard twice.
const origin = (alias) => (alias.auto ? (alias.used ? "听来的" : "只听过一次") : "");
const aliasHtml = (alias) =>
  `${highlight(alias.text, state.memoryQuery)}${origin(alias) ? `<small>（${origin(alias)}）</small>` : ""}`;

// When a fact was noted or reworded, and which messages it was taken from.
function factSource(fact, link = (text) => text) {
  const range = ([first, last]) => link(`#${first} 到 #${last}`, first, last);
  const source = fact.from ? `，来自 ${range(fact.from)}` : "";
  const until = fact.until ? `，${dayLabel(fact.until)}之后自动删掉` : "";
  return fact.first
    ? `${dayName(fact.ts)}改写的${source}，最早来自 ${range(fact.first)}${until}`
    : `${dayName(fact.ts)}记的${source}${until}`;
}

// How a fact came to be removed.
const GONE = {
  asked: "有人让它忘掉",
  page: "在这里删的",
  learn: "整理时删的",
  tidy: "清理时删的",
  expired: "过期了",
  full: "太多了，先去掉最早的",
  reworded: "整理时换了说法，这是旧的",
};

async function openDropped() {
  const { items, tidied, last } = await bridge.apiGet("dropped", { chat: state.chat });
  const rows = items
    .map(
      (item) => `<li><div><p>${esc(item.text)}</p>
        <small>${esc(item.label)} · ${dayName(item.ts)} ${clock(item.ts)} · ${GONE[item.why]}${item.note ? `：${esc(item.note)}` : ""}</small></div>
        <button class="btn small" type="button" data-do="restore" data-id="${item.id}">${icon("undo")}<span>找回</span></button></li>`,
    )
    .join("");
  const when = tidied ? `上次是${dayName(tidied)} ${clock(tidied)}` : "还没清理过";
  const report = last.ts ? `，<button class="link" type="button" data-do="learning" data-kind="tidying">看它是怎么清理的</button>` : "";
  openDialog({
    title: "最近删掉的",
    wide: true,
    body: `<p class="fine">每天自动清理一次，去掉琐事、重复的和过期的，${when}${report}。自动删的留 30 天；人删的一直留着，免得它又记回来。</p>
      ${last.error ? `<p class="error">上次清理失败了：${esc(last.error)}</p>` : ""}
      ${rows ? `<ul class="gone">${rows}</ul>` : empty("还没删过什么", "删掉的记忆会放在这里，删错了可以找回。")}`,
    foot: `<button class="btn subtle" type="button" data-do="close-dialog">关闭</button>
      <button class="btn tonal" type="button" data-do="tidy">${icon("eraser")}<span>现在清理</span></button>`,
  });
}

function renderMemory() {
  const { members, diary, waiting, learning, last } = state.memory;
  const every = state.settings?.values.memory.every;
  const known = members.filter((member) => member.facts.length || member.call || member.aliases.length);
  const others = members.filter((member) => !known.includes(member));
  const cards = known
    .map((member) => {
      const facts = member.facts
        .map(
          (fact) =>
            `<li class="${fact.pinned ? "pinned" : ""}" title="${factSource(fact)}${fact.pinned ? "，已固定" : ""}">${fact.pinned ? icon("pin") : ""}<span>${highlight(fact.text, state.memoryQuery)}${fact.until ? `<small>到 ${dayLabel(fact.until)}</small>` : ""}</span>${fact.from?.[1] ? messagesLink(icon("chat"), ...fact.from, "source") : ""}</li>`,
        )
        .join("");
      const nickname = member.nickname === member.label ? "" : `<span>昵称 ${highlight(member.nickname, state.memoryQuery)}</span>`;
      const aliases = member.aliases.length ? `<span>也叫 ${member.aliases.map(aliasHtml).join("、")}</span>` : "";
      return `<article class="card person">
        ${avatar(member.label, member.uid)}
        <div><h3>${highlight(member.label, state.memoryQuery)}${member.owner ? '<span class="badge">群主</span>' : ""}<small>${esc(member.uid)}</small></h3>
          ${nickname || aliases ? `<p class="names">${nickname}${aliases}</p>` : ""}
          <ul>${facts}</ul>
          <p class="fine">${member.messages ? `说过 ${amount(member.messages)} 条，上次说话是 ${ago(member.last_ts)}` : "还没听他说过话"}</p></div>
        <button class="btn icon subtle" type="button" data-do="edit-member" data-uid="${esc(member.uid)}" title="修改" aria-label="修改 ${esc(member.label)}">${icon("edit")}</button>
      </article>`;
    })
    .join("");
  const rest = others.length
    ? `<section class="card rest"><h3>还不了解的人，点开可以设称呼</h3><div>${others
        .slice(0, 60)
        .map(
          (member) =>
            `<button type="button" class="chip" data-do="edit-member" data-uid="${esc(member.uid)}">${esc(member.label)}</button>`,
        )
        .join("")}</div></section>`
    : "";
  const days = diary
    .map(
      (entry) => `<article><h3>${dayLabel(entry.day)}</h3><p>${esc(entry.text)}</p>${
        entry.text.length > LONG_DIARY ? `<button class="link" type="button" data-do="whole-diary" aria-expanded="false">看全文</button>` : ""
      }
        <button class="btn icon subtle small" type="button" data-do="edit-diary" data-day="${entry.day}" title="修改" aria-label="修改这天的日记">${icon("edit")}</button></article>`,
    )
    .join("");
  const progress = every ? `攒了 ${waiting} 条新消息，到 ${every} 条自动整理` : `攒了 ${waiting} 条新消息`;
  view.innerHTML = `<div class="toolbar">
      ${searchBox("memory-search", state.memoryQuery, "搜称呼、昵称、QQ 号、记住的事")}
      <span class="fine">${learning ? "正在整理…" : progress}</span>
      ${
        last.ts && !learning
          ? `<button class="link ${last.error ? "error" : ""}" type="button" data-do="learning">${
              last.error ? "上次整理失败了" : `上次看了 #${last.first} 到 #${last.last}`
            }</button>`
          : ""
      }
      <button class="btn" type="button" data-do="dropped">${icon("trash")}<span>最近删掉的</span></button>
      <button class="btn tonal" type="button" data-do="learn" ${learning || !waiting ? "disabled" : ""}>${icon("refresh")}<span>现在整理</span></button>
    </div>
    <div class="memory">
      <div><div class="people">${cards}</div>${cards ? "" : `<section class="card">${empty(state.memoryQuery ? "没有找到" : "还没记住什么", state.memoryQuery ? "换个词试试。" : "消息攒够后会自动整理，也可以点「现在整理」。", "users")}</section>`}${rest}</div>
      <section class="card diary"><div class="card-head"><h2>群日记</h2></div>${days || empty("还没有日记", "整理记忆时会顺手记下当天发生了什么。")}</section>
    </div>`;
}

const factRow = (fact) => `<li data-was="${esc(fact.text)}"><input type="text" value="${esc(fact.text)}" maxlength="120" aria-label="记住的事" />
  <button class="btn icon subtle pin" type="button" data-do="pin" aria-pressed="${Boolean(fact.pinned)}" title="固定：整理记忆时不会改动它" aria-label="固定">${icon("pin")}</button>
  <button class="btn icon subtle" type="button" data-do="drop-fact" title="删掉" aria-label="删掉">${icon("trash")}</button>
  ${fact.ts ? `<small>${factSource(fact, messagesLink)}</small>` : ""}</li>`;
const aliasTag = (alias) =>
  `<span class="tag" data-text="${esc(alias.text)}">${esc(alias.text)}${origin(alias) ? `<small>${origin(alias)}</small>` : ""}<button type="button" data-do="drop-tag" aria-label="去掉 ${esc(alias.text)}">${icon("x")}</button></span>`;

function editMember(uid) {
  const member = state.memory.members.find((item) => item.uid === uid);
  openDialog({
    title: member.label,
    body: `<div class="member-form">
      <label class="field"><span>${esc(botName())}用的称呼</span>
        <input type="text" id="member-call" value="${esc(member.call)}" placeholder="${esc(member.nickname)}" maxlength="24" />
        <small>聊天记录、记忆和回复里都用它，对方改昵称也不受影响。留空就用昵称。</small></label>
      <div class="field"><span>其他叫法</span>
        <div class="tags free" id="member-aliases">${member.aliases.map(aliasTag).join("")}<input type="text" placeholder="填好按回车" aria-label="其他叫法" /></div>
        <small>群里有人这么叫时，它知道说的是谁。听来的叫法不对就去掉，以后不会再学。</small></div>
      <div class="field"><span>记住的事</span><ul class="facts" id="facts" data-seen="${esc(JSON.stringify(member.facts.map((fact) => fact.text)))}">${member.facts.map(factRow).join("")}</ul>
        <button class="btn small" type="button" data-do="add-fact">${icon("plus")}<span>加一条</span></button></div></div>`,
    foot: `<button class="btn subtle" type="button" data-do="close-dialog">取消</button>
      <button class="btn primary" type="button" data-do="save-member" data-uid="${esc(uid)}">保存</button>`,
  });
}

function editDiary(day) {
  const entry = state.memory.diary.find((item) => item.day === day);
  openDialog({
    title: `${dayLabel(day)}的日记`,
    body: `<textarea id="diary-text" rows="7" maxlength="3000" aria-label="日记">${esc(entry.text)}</textarea><p class="fine">清空再保存，就是删掉这一天。</p>`,
    foot: `<button class="btn subtle" type="button" data-do="close-dialog">取消</button>
      <button class="btn primary" type="button" data-do="save-diary" data-day="${day}">保存</button>`,
  });
}

// ---- pictures ----

async function loadImages() {
  state.imagePage = 1;
  state.images = await bridge.apiGet("images", { q: state.imageQuery, kind: state.imageKind });
}

async function moreImages(way, current) {
  const page = state.imagePage + 1;
  const { items, total } = await bridge.apiGet("images", { q: state.imageQuery, kind: state.imageKind, page });
  if (!current()) return;
  // Pictures sent meanwhile push others onto the next page.
  const known = new Set(state.images.items.map((item) => item.key));
  state.images.items.push(...items.filter((item) => !known.has(item.key)));
  state.images.total = items.length ? total : state.images.items.length;
  state.imagePage = page;
  renderImages();
}

const IMAGE_STATES = { failed: "没看成", kept: "没让它看" };

function renderImages() {
  const { items, total } = state.images;
  const cards = items
    .map(
      (item) => `<button type="button" class="picture" data-do="picture" data-key="${esc(item.key)}">
        <span class="frame" ${preview(item.key)}>${previewImage(item.key)}</span>
        <span class="caption ${item.caption ? "" : "faint"}">${item.caption ? highlight(item.caption, state.imageQuery) : IMAGE_STATES[item.status] || "正在看…"}</span>
        <span class="fine">${item.sticker ? "表情包" : "图片"}，出现 ${item.seen} 次${["", "，手动改过", "，它自己改过"][item.edited] || ""}</span>
      </button>`,
    )
    .join("");
  view.innerHTML = `<div class="toolbar">
      ${segmented(
        "image-kind",
        [
          ["", "全部"],
          ["sticker", "表情包"],
          ["photo", "图片"],
          ["failed", "没看成"],
        ],
        state.imageKind,
      )}
      ${searchBox("image-search", state.imageQuery, "搜说明")}
      <span class="fine">每张图先看一次，存成一句话。聊到细节时，它会再去翻原图。</span>
    </div>
    ${cards ? `<div class="gallery">${cards}</div>` : `<section class="card">${empty("没有图片", state.imageQuery || state.imageKind ? "换个条件看看。" : "群里发过的图会出现在这里。")}</section>`}
    ${items.length < total ? edge("older") : ""}`;
  watchEdges(document);
  watchPreviews(document);
}

const pictureFacts = ({ original, size, bytes }) =>
  original
    ? `原图，${size.join(" × ")}，${bytes < 1048576 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1048576).toFixed(1)} MB`}`
    : "没有存原图，这是给模型看的那份，缩小过。动图会拼成 4 格。";

async function openPicture(key, onClose = null) {
  const row = await bridge.apiGet("thumb", { key });
  openDialog({
    onClose,
    title: row.sticker ? "表情包" : "图片",
    wide: true,
    body: `<div class="picture-edit">
      <div>
        <div class="frame${row.original && row.size[1] > row.size[0] * 2 ? " tall" : ""}">${row.picture ? `<img src="${row.picture}" alt="" />` : `<p class="fine">图片已经清理掉了，只剩说明。</p>`}</div>
        ${row.picture ? `<p class="fine">${pictureFacts(row)}</p>` : ""}
      </div>
      <div>
        <label class="field"><span>说明</span><textarea id="picture-caption" rows="6" maxlength="400">${esc(row.caption)}</textarea>${row.edited === 2 ? "<small>它看过原图后自己改的。</small>" : ""}</label>
        <div class="field"><span>算哪种</span>${segmented(
          "picture-kind",
          [
            ["sticker", "表情包"],
            ["photo", "图片"],
          ],
          row.sticker ? "sticker" : "photo",
        )}<small>表情包当一句话看，不描述画面；图片会在聊到时连图一起给它看。</small></div>
        ${row.error ? `<p class="error">上次没看成：${esc(row.error)}</p>` : ""}
      </div></div>`,
    foot: `<button class="btn left" type="button" data-do="look-again" data-key="${esc(key)}" ${row.picture ? "" : "disabled"}>${icon("eye")}<span>重新看一遍</span></button>
      <button class="btn subtle" type="button" data-do="close-dialog">取消</button>
      <button class="btn primary" type="button" data-do="save-picture" data-key="${esc(key)}">保存</button>`,
  });
}

// ---- settings ----

async function loadSettings() {
  const answer = await bridge.apiGet("settings", { chat: state.chat });
  const edited = changes();
  const samePersona = state.settings?.persona?.id === answer.persona?.id;
  if (!edited.includes("persona") || !samePersona) state.persona = answer.persona?.text ?? null;
  if (!edited.some((name) => name !== "persona")) state.draft = structuredClone(answer.values);
  state.settings = answer;
}

function changes() {
  if (!state.settings || !state.draft) return [];
  const found = [];
  for (const [group, items] of Object.entries(state.settings.values)) {
    for (const key of Object.keys(items)) {
      if (JSON.stringify(items[key]) !== JSON.stringify(state.draft[group][key])) found.push(`${group}.${key}`);
    }
  }
  const { persona } = state.settings;
  if (persona && state.persona !== persona.text) found.push("persona");
  return found;
}

function renderSavebar() {
  const edited = changes();
  const texts = edited.filter((name) => name === "persona" || name.startsWith("prompts."));
  $("savebar").hidden = !edited.length;
  $("savebar-text").textContent = `改了 ${edited.length} 项，还没保存`;
  document.querySelector('[data-tab="prompts"]').classList.toggle("flag", texts.length > 0);
  document.querySelector('[data-tab="settings"]').classList.toggle("flag", edited.length > texts.length);
}

function control(group, key, spec, value) {
  const at = `data-group="${group}" data-key="${key}"`;
  const label = esc(spec.description);
  if (key === "level") {
    return `<div class="levels" role="radiogroup" aria-label="${label}">${LEVELS.map(
      ([name], index) =>
        `<button type="button" role="radio" aria-checked="${index + 1 === value}" data-do="level" data-value="${index + 1}">${name}</button>`,
    ).join("")}</div><p class="level-text">${LEVELS[value - 1][1]}</p>`;
  }
  if (spec._special === "select_provider") {
    const { providers } = state.settings;
    const missing = value && !providers.some((item) => item.id === value);
    return `<select ${at} aria-label="${label}"><option value="">跟着会话的模型</option>${
      missing ? `<option value="${esc(value)}" selected>${esc(value)}（找不到）</option>` : ""
    }${providers
      .map((item) => `<option value="${esc(item.id)}" ${item.id === value ? "selected" : ""}>${esc(item.id)}</option>`)
      .join("")}</select>`;
  }
  if (spec.type === "bool") {
    return `<button type="button" class="switch" role="switch" aria-checked="${value}" aria-label="${label}" data-do="toggle" ${at}><i></i></button>`;
  }
  if (spec.type === "list") {
    const names = key === "groups" ? Object.fromEntries((state.overview?.chats || []).map((chat) => [chat.chat.split(":").pop(), chat.name])) : {};
    return `<div class="tags" ${at}>${value
      .map(
        (item, index) =>
          `<span class="tag">${esc(item)}${names[item] ? `<small>${esc(names[item])}</small>` : ""}<button type="button" data-do="drop-tag" data-index="${index}" aria-label="去掉 ${esc(item)}">${icon("x")}</button></span>`,
      )
      .join("")}<input type="text" placeholder="${value.length ? "再加一个" : { groups: "填群号，按回车", names: `现在叫「${esc(botName())}」，填好按回车` }[key] || "填好按回车"}" aria-label="${label}" /></div>`;
  }
  if (spec.slider) {
    const { min, max, step } = spec.slider;
    const fill = ((value - min) / (max - min)) * 100;
    return `<div class="slider"><input type="range" min="${min}" max="${max}" step="${step}" value="${value}" style="--fill:${fill}%" ${at} aria-label="${label}" />
      <label><input type="number" min="${min}" max="${max}" step="${step}" value="${value}" ${at} aria-label="${label}" /><span>${UNITS[key] || ""}</span></label></div>`;
  }
  return `<input type="text" value="${esc(value)}" ${at} aria-label="${label}" />`;
}

function settingRow(group, key, spec) {
  const value = state.draft[group][key];
  const changed = JSON.stringify(value) !== JSON.stringify(spec.default);
  const wide = spec.type === "list" || key === "level";
  return `<div class="setting ${wide ? "wide" : ""}" data-row="${group}.${key}">
    <div class="setting-text"><h3>${esc(spec.description)}${
      changed
        ? `<button type="button" class="reset" data-do="reset" data-group="${group}" data-key="${key}" title="改回默认">${icon("undo")}默认</button>`
        : ""
    }</h3>${spec.hint && key !== "level" ? `<p>${esc(spec.hint)}</p>` : ""}</div>
    <div class="setting-control">${control(group, key, spec, value)}</div>
  </div>`;
}

function renderSettings() {
  // These two have a page of their own.
  const groups = Object.entries(state.settings.schema).filter(([group]) => !["prompts", "report"].includes(group));
  const sections = groups
    .map(
      ([group, spec]) => `<section class="card outlined" id="set-${group}">
        <div class="card-head"><h2>${esc(spec.description)}</h2></div>
        ${spec.hint ? `<p class="lead">${esc(spec.hint)}</p>` : ""}
        ${Object.entries(spec.items)
          .map(([key, item]) => settingRow(group, key, item))
          .join("")}
      </section>`,
    )
    .join("");
  view.innerHTML = `<div class="settings"><nav aria-label="设置分类">${groups
    .map(([group, spec]) => `<button type="button" data-do="jump" data-value="${group}">${esc(spec.description)}</button>`)
    .join("")}</nav><div class="sections">${sections}</div></div>`;
  markSection();
  renderSavebar();
}

// Highlight the section being read in the settings' side list.
function markSection() {
  const sections = [...view.querySelectorAll(".sections > section")];
  if (!sections.length) return;
  const atEnd = innerHeight + scrollY >= document.documentElement.scrollHeight - 4;
  const passed = sections.filter((section) => section.getBoundingClientRect().top < 140);
  const current = atEnd && scrollY > 0 ? sections[sections.length - 1] : passed[passed.length - 1] || sections[0];
  for (const button of view.querySelectorAll(".settings > nav button")) {
    button.toggleAttribute("aria-current", `set-${button.dataset.value}` === current.id);
  }
}

// Redraw one row after a change that alters its look.
function refreshRow(group, key, focus = "") {
  const row = view.querySelector(`[data-row="${group}.${key}"]`);
  if (row) {
    row.outerHTML = settingRow(group, key, state.settings.schema[group].items[key]);
    if (focus) view.querySelector(`[data-row="${group}.${key}"] ${focus}`)?.focus();
  }
  renderSavebar();
}

function setValue(group, key, value, redraw = true, focus = "") {
  state.draft[group][key] = value;
  if (redraw) refreshRow(group, key, focus);
  else renderSavebar();
}

// ---- prompts ----

// The text in use: the user's own, or the built-in one.
const promptText = (key) => (key === "persona" ? state.persona : state.draft.prompts[key] || state.settings.builtin[key]);

function promptMeta(key) {
  const { persona, versions, schema } = state.settings;
  const older = versions[key] || [];
  const pick = older.length
    ? `<select data-versions="${key}" aria-label="以前的版本"><option value="">以前的版本</option>${older
        .map((item, index) => `<option value="${index}">${dayName(item.ts)} ${clock(item.ts)}，${item.text.length} 字</option>`)
        .join("")}</select>`
    : "";
  if (key === "persona") {
    const more = persona.dialogs ? `另外还有 ${persona.dialogs} 句预设对话，在 AstrBot 的人格页面改。` : "";
    return `<p>这是 AstrBot 里的人格「${esc(persona.id)}」，在这里改就是改那边。${more}</p>${pick}`;
  }
  const own = Boolean(state.draft.prompts[key]);
  return `<p>${esc(schema.prompts.items[key].hint)}</p>${pick}
    <button type="button" class="btn small" data-do="reset-prompt" data-key="${key}" ${own ? "" : "disabled"}>${icon("undo")}<span>恢复内置的</span></button>`;
}

function promptRow(name) {
  const { persona, fixed, schema } = state.settings;
  if (name.startsWith("!")) {
    const key = name.slice(1);
    return `<details class="prompt fixed"><summary>${icon("right")}<b>${FIXED[key]}</b><small>程序要按这个格式读，不能改</small></summary>
      <div class="prompt-body"><pre>${esc(fixed[key])}</pre></div></details>`;
  }
  if (name === "persona" && !persona) {
    return `<p class="prompt-none">这个聊天没有选人格。先在 AstrBot 的「人格设定」里建一个，再到「配置文件」里选上。</p>`;
  }
  const title = name === "persona" ? "人格" : schema.prompts.items[name].description;
  const own = name !== "persona" && state.draft.prompts[name];
  return `<details class="prompt" data-prompt="${name}"><summary>${icon("right")}<b>${esc(title)}</b><span class="badge" ${own ? "" : "hidden"}>改过</span><small>${promptText(name).length.toLocaleString("zh-CN")} 字</small></summary>
    <div class="prompt-body"><textarea data-text="${name}" aria-label="${esc(title)}" spellcheck="false">${esc(promptText(name))}</textarea>
      <div class="prompt-foot">${promptMeta(name)}</div></div></details>`;
}

function renderPrompts() {
  const open = new Set([...view.querySelectorAll(".prompt[open]")].map((row) => row.dataset.prompt));
  view.innerHTML = PROMPTS.map(
    ([kind, title, note, parts]) => `<section class="card outlined prompts">
      <div class="card-head"><h2>${title}</h2><button class="btn tonal small" type="button" data-do="preview" data-value="${kind}">${icon("eye")}<span>看拼好的全文</span></button></div>
      <p class="lead">${note}</p>${parts.map(promptRow).join("")}</section>`,
  ).join("");
  for (const row of view.querySelectorAll(".prompt")) if (open.has(row.dataset.prompt)) row.open = true;
  renderSavebar();
}

// Take over a text without redrawing the field that is being typed in.
function setPrompt(key, text, field = null) {
  if (key === "persona") state.persona = text;
  else state.draft.prompts[key] = text.trim() === state.settings.builtin[key].trim() ? "" : text;
  const row = view.querySelector(`[data-prompt="${key}"]`);
  if (!field) row.querySelector("textarea").value = text;
  row.querySelector(".badge").hidden = key === "persona" || !state.draft.prompts[key];
  row.querySelector("summary small").textContent = `${text.length.toLocaleString("zh-CN")} 字`;
  const reset = row.querySelector('[data-do="reset-prompt"]');
  if (reset) reset.disabled = !state.draft.prompts[key];
  renderSavebar();
}

// ---- tabs ----

const report = reportTab(bridge, currentChat, (values) => {
  // The settings page must not take this for an unsaved change.
  if (!state.settings) return;
  state.settings.values.report = values.report;
  state.draft.report = structuredClone(values.report);
});

const TABS = {
  overview: {
    load: async () => {
      await loadOverview();
      await Promise.all([loadDecisions(), loadStatistics()]);
      loadWords().catch(() => {});
    },
    render: renderOverview,
    rows: 10,
  },
  usage: { load: loadUsage, render: renderUsage, rows: 10 },
  decisions: { load: () => loadDecisions(), render: renderDecisions, more: moreDecisions, rows: 12 },
  chat: { load: () => loadChat(), render: () => renderChat(), more: moreChat, rows: 12 },
  memory: { load: () => loadMemory(), render: renderMemory, rows: 8 },
  images: { load: () => loadImages(), render: renderImages, more: moreImages, rows: 8 },
  report: report.tab,
  prompts: { load: () => loadSettings(), render: renderPrompts, rows: 10 },
  settings: { load: () => loadSettings(), render: renderSettings, rows: 10 },
};

// Load the current page and draw it; what is on screen stays until then.
async function show(tab = state.tab, { fresh = false } = {}) {
  const mine = ++ticket;
  state.trail = [];
  const changed = tab !== state.tab || fresh;
  state.tab = tab;
  renderTabs();
  if (changed) view.innerHTML = skeleton(TABS[tab].rows);
  view.classList.add("loading");
  try {
    await TABS[tab].load();
    if (mine !== ticket) return;
    TABS[tab].render();
    if (changed) window.scrollTo(0, 0);
  } catch (error) {
    if (mine !== ticket) return;
    view.innerHTML = `<section class="card">${empty("没加载出来", error?.message || String(error))}
      <div class="more"><button class="btn" type="button" data-do="refresh">再试一次</button></div></section>`;
  } finally {
    if (mine === ticket) view.classList.remove("loading");
  }
}

// ---- actions ----

const actions = {
  refresh: (button) => {
    report.forget();
    return attempt(button, () => Promise.all([loadOverview(), show()]));
  },
  go: (button) => {
    if (button.dataset.value === "decisions") state.kind = "";
    return show(button.dataset.value);
  },
  span: async (button) => {
    state.span = button.dataset.value;
    state.words = null;
    await show();
  },
  "all-decisions": () => actions.go({ dataset: { value: "decisions" } }),
  "all-people": () => {
    openDialog({ title: "谁最能说", body: peopleTable(state.statistics, { name: botName(), uid: currentChat().bot }), wide: true });
  },
  person: (button) => openPerson(button.dataset.uid),
  "said-by": (button) => {
    $("dialog").close();
    const { uid } = button.dataset;
    state.range = null;
    state.filter = { q: "", uid, kind: uid ? "" : "self", day: "" };
    return show("chat", { fresh: true });
  },
  known: (button) => {
    $("dialog").close();
    state.memoryQuery = button.dataset.uid;
    return show("memory", { fresh: true });
  },
  word: (button) => {
    state.range = null;
    state.filter = { q: button.dataset.value, uid: "", kind: "", day: "" };
    return show("chat", { fresh: true });
  },
  "show-kind": (button) => {
    state.kind = button.dataset.value;
    return show("decisions");
  },
  mute: (button) => {
    if (currentChat()?.muted > 0) return actions["mute-for"](button);
    toggleMenu($("mute-menu").hidden);
  },
  "mute-for": (button) =>
    attempt(button, async () => {
      toggleMenu(false);
      const minutes = Number(button.dataset.minutes || 0);
      await bridge.apiPost("mute", { chat: state.chat, minutes });
      await loadOverview();
      toast(minutes ? "好，它先不说话，消息照样看" : "它又可以说话了");
    }),
  metric: (button) => {
    state.metric = button.dataset.value;
    renderUsage();
  },
  "pick-day": (button) => {
    state.day = button.dataset.value;
    renderUsage();
  },
  kind: (button) => {
    state.kind = button.dataset.value;
    return show();
  },
  more: (button) => loadMore(button.closest("[data-way]")),
  decision: (button) => attempt(null, () => openDecision(Number(button.dataset.id))),
  step: (button) => {
    const index = state.decisions.findIndex((item) => item.id === state.open);
    const next = state.decisions[index + Number(button.dataset.by)];
    if (next) return attempt(null, () => openDecision(next.id));
  },
  "close-drawer": () => $("drawer").close(),
  ...dialogActions,
  ...report.actions,
  copy: (button) => copy(button.nextElementSibling.textContent),
  "to-end": () => {
    const log = $("log");
    log.scrollTo({ top: log.scrollHeight, behavior: "smooth" });
  },
  forget: async (button) => {
    const sure = await confirmDialog("清空上下文？", "它不再看之前的聊天，也就不会照着以前的口气说话。聊天记录、记住的事和日记都留着，随时可以撤销。", "清空");
    if (sure) await setStart(button, false);
  },
  "remember-all": (button) => setStart(button, true),
  "chat-kind": (button) => {
    state.range = null;
    state.filter.kind = button.dataset.value;
    return show();
  },
  "show-messages": (button) => {
    const first = Number(button.dataset.first);
    const last = Number(button.dataset.last);
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
    state.filter = { q: "", uid: "", kind: "", day: "" };
    state.range = last ? { first, last } : around(first);
    return show("chat", { fresh: true });
  },
  "to-quoted": (button) => toQuoted(Number(button.closest("[data-no]").dataset.no), Number(button.dataset.to)),
  back: goBack,
  "leave-range": () => {
    state.range = null;
    return show();
  },
  "clear-day": () => {
    state.filter.day = "";
    return show();
  },
  learn: (button) =>
    attempt(button, async () => {
      const result = await bridge.apiPost("learn", { chat: state.chat });
      toast(`看了 ${result.messages} 条，更新了 ${result.people} 个人`);
      await show();
    }),
  learning: (button) =>
    attempt(button, async () => {
      const tidying = button.dataset.kind === "tidying";
      const last = await bridge.apiGet("learning", { chat: state.chat, kind: button.dataset.kind || "" });
      const error = last.error ? `<p class="error">${esc(last.error)}</p>` : "";
      openDialog({
        title: `${dayName(last.ts)} ${clock(last.ts)} 的${tidying ? "清理" : "整理"}`,
        wide: true,
        body: `<p class="fine">${tidying ? "" : `看了 ${messagesLink(`#${last.first} 到 #${last.last}`, last.first, last.last)}，`}下面是模型看到和写下的全部内容。</p>${error}${fold(tidying ? "清理规则" : "整理规则", last.system)}${fold("材料", last.prompt)}${fold("它当时的思考", last.thinking)}${fold("模型原话", last.raw, true)}`,
      });
    }),
  dropped: (button) => attempt(button, openDropped),
  restore: (button) =>
    attempt(button, async () => {
      await bridge.apiPost("restore", { chat: state.chat, id: Number(button.dataset.id) });
      toast("找回来了");
      await show();
      await openDropped();
    }),
  tidy: (button) =>
    attempt(button, async () => {
      const result = await bridge.apiPost("tidy", { chat: state.chat });
      toast(result.dropped ? `删了 ${result.dropped} 条` : result.people ? "改了几条，没有要删的" : "没有要清理的");
      await show();
      await openDropped();
    }),
  "edit-member": (button) => editMember(button.dataset.uid),
  "add-fact": () => {
    $("facts").insertAdjacentHTML("beforeend", factRow({ text: "" }));
    $("facts").lastElementChild.querySelector("input").focus();
  },
  "drop-fact": (button) => button.closest("li").remove(),
  pin: (button) => button.setAttribute("aria-pressed", button.getAttribute("aria-pressed") !== "true"),
  "save-member": (button) =>
    attempt(button, async () => {
      const facts = [...document.querySelectorAll("#facts li")].map((row) => ({
        text: row.querySelector("input").value,
        was: row.dataset.was,
        pinned: row.querySelector(".pin").getAttribute("aria-pressed") === "true",
      }));
      const box = $("member-aliases");
      addTag(box.querySelector("input"));
      const aliases = [...box.querySelectorAll(".tag")].map((tag) => tag.dataset.text);
      const uid = button.dataset.uid;
      const seen = JSON.parse($("facts").dataset.seen);
      const saved = await bridge.apiPost("member", { chat: state.chat, uid, call: $("member-call").value, aliases, facts, seen });
      $("dialog").close();
      toast(saved.corrected.length ? `已保存，也从${saved.corrected.join("、")}名下去掉了这个叫法` : "已保存");
      await show();
    }),
  "whole-diary": (button) => {
    const open = button.closest("article").classList.toggle("whole");
    button.textContent = open ? "收起" : "看全文";
    button.setAttribute("aria-expanded", String(open));
  },
  "edit-diary": (button) => editDiary(button.dataset.day),
  "save-diary": (button) =>
    attempt(button, async () => {
      await bridge.apiPost("diary", { chat: state.chat, day: button.dataset.day, text: $("diary-text").value });
      $("dialog").close();
      toast("已保存");
      await show();
    }),
  "image-kind": (button) => {
    state.imageKind = button.dataset.value;
    state.imagePage = 1;
    return show();
  },
  picture: (button) => {
    // A picture opened from inside a merged forward leads back to it.
    const no = button.closest(".forwarded")?.dataset.no;
    return attempt(button, () => openPicture(button.dataset.key, no ? () => attempt(null, () => openForward(no)) : null));
  },
  forward: (button) => attempt(button, () => openForward(button.dataset.no)),
  "picture-kind": (button) => {
    for (const other of button.parentElement.children) other.setAttribute("aria-pressed", other === button);
  },
  "look-again": (button) =>
    attempt(button, async () => {
      await bridge.apiPost("image", { key: button.dataset.key, again: true });
      await openPicture(button.dataset.key);
      toast("重新看过了");
      if (state.tab === "images") await show();
    }),
  "save-picture": (button) =>
    attempt(button, async () => {
      const sticker = document.querySelector('[data-do="picture-kind"][aria-pressed="true"]').dataset.value === "sticker";
      await bridge.apiPost("image", { key: button.dataset.key, caption: $("picture-caption").value, sticker });
      $("dialog").close();
      toast("已保存");
      if (state.tab !== "settings") await show();
    }),
  jump: (button) => $(`set-${button.dataset.value}`).scrollIntoView({ behavior: "smooth", block: "start" }),
  toggle: (button) => {
    const { group, key } = button.dataset;
    setValue(group, key, !state.draft[group][key], true, ".switch");
  },
  level: (button) => setValue("talk", "level", Number(button.dataset.value), true, '[aria-checked="true"]'),
  "drop-tag": (button) => {
    const box = button.closest(".tags");
    if (box.classList.contains("free")) return button.closest(".tag").remove();
    const { group, key } = box.dataset;
    const left = state.draft[group][key].filter((_, index) => index !== Number(button.dataset.index));
    setValue(group, key, left, true, "input");
  },
  reset: (button) => {
    const { group, key } = button.dataset;
    setValue(group, key, structuredClone(state.settings.schema[group].items[key].default));
  },
  discard: async () => {
    if (!(await confirmDialog("放弃这些改动？", "没保存的改动会丢掉。", "放弃", "danger"))) return;
    state.draft = structuredClone(state.settings.values);
    state.persona = state.settings.persona?.text ?? null;
    if (["settings", "prompts"].includes(state.tab)) TABS[state.tab].render();
    else renderSavebar();
  },
  "save-settings": (button) =>
    attempt(button, async () => {
      const edited = changes();
      if (edited.includes("persona")) {
        if (!state.persona.trim()) throw new Error("人格不能是空的");
        await bridge.apiPost("save_persona", { chat: state.chat, id: state.settings.persona.id, text: state.persona });
        state.settings.persona.text = state.persona = state.persona.trim();
      }
      if (edited.some((name) => name !== "persona")) {
        const { values } = await bridge.apiPost("save_settings", { values: state.draft });
        state.settings.values = values;
        state.draft = structuredClone(values);
      }
      await loadSettings();
      if (["settings", "prompts"].includes(state.tab)) TABS[state.tab].render();
      else renderSavebar();
      toast("已保存，马上生效");
      await loadOverview();
    }),
  "reset-prompt": (button) => setPrompt(button.dataset.key, state.settings.builtin[button.dataset.key]),
  preview: (button) =>
    attempt(button, async () => {
      const parts = await bridge.apiPost("preview", { values: state.draft, persona: state.persona || "", chat: state.chat });
      const kind = button.dataset.value;
      openDialog({
        title: `${PROMPTS.find(([name]) => name === kind)[1]}：模型看到的全文`,
        wide: true,
        body: `<p class="fine">用当前这个聊天拼出来的，没保存的改动也算。</p>${parts[kind].map(([title, text], index, all) => fold(title, text, all.length < 4 && index === 0)).join("")}`,
      });
    }),
};

function toggleMenu(open) {
  $("mute-menu").hidden = !open;
  $("mute").setAttribute("aria-expanded", open);
  if (open) $("mute-menu").firstElementChild.focus();
}

document.addEventListener("click", (event) => {
  if (!event.target.closest(".menu-box")) toggleMenu(false);
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    state.range = null;
    return void show(tab.dataset.tab);
  }
  // A picture inside a row opens the picture, not the row.
  const button = event.target.closest("[data-do]");
  if (button && !button.disabled) void actions[button.dataset.do]?.(button, event);
});

$("tabs").addEventListener("keydown", (event) => {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
  if (!step) return;
  const tabs = [...$("tabs").children];
  const next = tabs[(tabs.indexOf(document.activeElement) + step + tabs.length) % tabs.length];
  next.focus();
  void show(next.dataset.tab);
});

$("drawer").addEventListener("keydown", (event) => {
  const by = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
  if (by && !event.target.closest("pre")) $("drawer").querySelector(`[data-by="${by}"]`).click();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") toggleMenu(false);
});

$("chat").addEventListener("change", (event) => {
  state.chat = event.target.value;
  Object.assign(state.filter, { uid: "", day: "" });
  state.words = null;
  renderHeader();
  void show(state.tab, { fresh: !["settings", "prompts"].includes(state.tab) });
});

// Typing in a search box reloads after a pause.
const SEARCHES = {
  "chat-search": (value) => {
    state.range = null;
    state.filter.q = value;
  },
  "memory-search": (value) => (state.memoryQuery = value),
  "image-search": (value) => {
    state.imageQuery = value;
  },
};
let searchTimer = null;

function readField(target) {
  const { group, key } = target.dataset;
  if (!group || !state.draft) return;
  const spec = state.settings.schema[group].items[key];
  if (spec.type === "int") {
    const { min, max } = spec.slider;
    const value = Math.min(max, Math.max(min, Math.round(Number(target.value) || min)));
    const box = target.closest(".slider");
    const range = box.querySelector('[type="range"]');
    if (target !== range) range.value = value;
    else box.querySelector('[type="number"]').value = value;
    range.style.setProperty("--fill", `${((value - min) / (max - min)) * 100}%`);
    setValue(group, key, value, false);
  } else {
    setValue(group, key, target.value, false);
  }
}

view.addEventListener("input", (event) => {
  const { target } = event;
  if (SEARCHES[target.id]) {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      SEARCHES[target.id](target.value.trim());
      const caret = target.selectionStart;
      await show();
      const box = $(target.id);
      box?.focus();
      box?.setSelectionRange(caret, caret);
    }, 350);
    return;
  }
  if (target.dataset.text) return void setPrompt(target.dataset.text, target.value, target);
  readField(target);
});

// Leaving a field settles its value and its "default" button.
view.addEventListener("change", (event) => {
  const filter = { "chat-person": "uid", "chat-day": "day" }[event.target.id];
  if (filter) {
    state.range = null;
    state.filter[filter] = event.target.value;
    return void show();
  }
  const { group, key, text, versions } = event.target.dataset;
  if (text && text !== "persona" && !event.target.value.trim()) {
    setPrompt(text, state.settings.builtin[text]);
    return void toast("清空就是用内置的。真不想要这一段，写个「无」");
  }
  if (versions && event.target.value !== "") {
    setPrompt(versions, state.settings.versions[versions][Number(event.target.value)].text);
    event.target.value = "";
    return void toast("已经放回框里，保存后生效");
  }
  if (group && state.settings.schema[group]) refreshRow(group, key);
});

function addTag(input) {
  const box = input.closest(".tags");
  const { group, key } = box.dataset;
  const added = input.value.split(/[\s,，、]+/).filter(Boolean);
  if (!added.length) return false;
  if (box.classList.contains("free")) {
    const known = [...box.querySelectorAll(".tag")].map((tag) => tag.dataset.text);
    const fresh = [...new Set(added)].filter((text) => !known.includes(text));
    input.insertAdjacentHTML("beforebegin", fresh.map((text) => aliasTag({ text })).join(""));
    input.value = "";
    return true;
  }
  setValue(group, key, [...new Set([...state.draft[group][key], ...added])], true, "input");
  return true;
}

document.addEventListener("keydown", (event) => {
  const input = event.target.closest?.(".tags input");
  if (!input || event.isComposing) return;
  if (event.key === "Enter" || event.key === ",") {
    event.preventDefault();
    addTag(input);
  } else if (event.key === "Backspace" && !input.value) {
    const last = [...input.closest(".tags").querySelectorAll("[data-do=drop-tag]")].pop();
    if (last) actions["drop-tag"](last);
  }
});

document.addEventListener("focusout", (event) => {
  const input = event.target.closest?.(".tags input");
  if (input && input.value.trim()) addTag(input);
});

document.addEventListener("scroll", markSection, true);
watchRing(view);

// ---- live ----

// Load what changed, unless that would disturb someone who is doing something.
let catching = false;
async function catchUp() {
  const busy = document.hidden || document.querySelector("dialog[open]") || !$("mute-menu").hidden;
  if (busy || catching || view.classList.contains("loading")) return;
  catching = true;
  const mine = ticket;
  const current = () => mine === ticket && !document.querySelector("dialog[open]");
  try {
    await loadOverview();
    if (!current()) return;
    if (state.tab === "overview") {
      await Promise.all([loadDecisions(true), loadStatistics()]);
      if (current()) renderOverview();
      return;
    }
    if (state.tab === "chat") {
      if (!filtered()) await refreshChat(current);
      return;
    }
    if (state.tab !== "decisions" || view.contains(document.activeElement)) return;
    const before = JSON.stringify(state.decisions);
    await loadDecisions(true);
    if (!current()) return;
    if (JSON.stringify(state.decisions) === before) return;
    const height = document.documentElement.scrollHeight;
    renderDecisions();
    // New ones come in on top; stay with what is being read.
    if (scrollY > 200) scrollBy(0, document.documentElement.scrollHeight - height);
  } catch {
    // The next round tries again; the refresh button reports errors.
  } finally {
    catching = false;
  }
}

// The server says when something happens. Without that connection the page
// still looks every few seconds.
let retryIn = 2000;
let catchUpTimer = null;
function listen() {
  const again = () => {
    state.live = null;
    setTimeout(listen, retryIn);
    retryIn = Math.min(retryIn * 2, 60000);
  };
  const onMessage = ({ parsed }) => {
    const news = parsed.changes !== state.live?.changes;
    state.live = { ...parsed, at: performance.now() };
    retryIn = 2000;
    renderDoing();
    if (news) catchUpTimer ??= setTimeout(() => {
      catchUpTimer = null;
      void catchUp();
    }, 500);
  };
  try {
    bridge.subscribeSSE("live", { onMessage, onClose: again, onError: again }).catch(again);
  } catch {
    again();
  }
}
setInterval(renderDoingTime, 1000);
setInterval(catchUp, 8000);
document.addEventListener("visibilitychange", () => void catchUp());

await bridge.ready();
await attempt(null, () => Promise.all([loadOverview(), loadSettings()]));
await show("overview", { fresh: true });
listen();
