// The overview: a chat in numbers. Every function returns the HTML of a card.
import { amount, avatar, clock, dayLabel, dayName, empty, esc, icon, niceTop, percent, split } from "./ui.js";
import { faceImage } from "./faces.js";
import { layOut } from "./graph.js";

export const SPANS = [
  ["today", "今天"],
  ["yesterday", "昨天"],
  ["week", "近 7 天"],
  ["month", "近 30 天"],
  ["all", "全部"],
];
const BEFORE = { today: "昨天这时候", yesterday: "前一天", week: "前 7 天", month: "前 30 天" };
const WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
// Icon, name and what it was given for.
const TITLES = {
  most: ["megaphone", "话痨", (n) => `说了 ${n} 条`],
  wanted: ["crown", "人气王", (n) => `被引用、@、戳了 ${n} 次`],
  fan: ["heart", "头号粉丝", (n, bot) => `找了${bot} ${n} 次`],
  stickers: ["sticker", "表情包大户", (n) => `发了 ${n} 张表情包`],
  photos: ["image", "图片供应商", (n) => `发了 ${n} 张图`],
  night: ["moon", "夜猫子", (n) => `半夜说了 ${n} 条`],
  early: ["sunrise", "早起的鸟", (n, bot, days) => (days > 1 ? `${n} 天第一个冒泡` : "早上第一个冒泡")],
  questions: ["why", "问号制造机", (n) => `问了 ${n} 个问题`],
  long: ["edit", "小作文选手", (n) => `平均一条 ${n} 个字`],
  row: ["zap", "连发冠军", (n) => `一口气连发 ${n} 条`],
  repeats: ["repeat", "复读机", (n) => `跟着复读 ${n} 次`],
  pokes: ["poke", "戳人爱好者", (n) => `戳了别人 ${n} 次`],
  recalls: ["undo", "撤回大师", (n) => `撤回了 ${n} 条`],
};
const BONDS = [
  ["reply", "引用"],
  ["at", "@"],
  ["poke", "戳"],
  ["turn", "接话"],
];
const RANKED = 8;
const PAIRS = 6;
const CLOUD = 48;

const more = (action, text) =>
  `<button class="btn subtle small" type="button" data-do="${action}">${text}${icon("right")}</button>`;
const head = (title, extra = "") => `<div class="card-head"><h2>${title}</h2>${extra}</div>`;

// Names by QQ number; the bot is "".
function namesOf(stats, bot) {
  const names = new Map(stats.people.map(({ uid, name }) => [uid, name || uid]));
  names.set("", bot.name);
  return names;
}

const face = (uid, names, bot) => avatar(names.get(uid) || uid, uid || bot.uid);

// ---- figures ----

function tiles({ totals, span }, { bot, group }) {
  const tile = (symbol, label, [value, small], unit, note) =>
    `<section class="tile">${icon(symbol)}<h3>${label}</h3><strong>${value}<small>${small}${small && unit ? " " : ""}${unit}</small></strong><p>${note}</p></section>`;
  const { messages, before } = totals;
  const change = before ? (messages - before) / before : 0;
  const compared =
    Math.abs(change) < 0.01 ? `和${BEFORE[span.name]}一样多` : `比${BEFORE[span.name]}${change > 0 ? "多" : "少"} ${percent(Math.abs(change))}`;
  const daily = `平均每天 ${amount(Math.round(messages / Math.max(1, span.spoken)))} 条`;
  const contacts = totals.replies + totals.ats + totals.pokes;
  const shown = [
    tile("chat", group ? "群友消息" : "对方说了", split(messages), "条", before ? compared : span.spoken > 1 ? daily : "图和表情包也算"),
    group && tile("users", "说话的人", split(totals.people), "个", totals.people ? `平均每人 ${amount(Math.round(messages / totals.people))} 条` : "还没人说话"),
    tile("type", "一共打了", split(totals.chars), "字", messages ? `平均一条 ${Math.round(totals.chars / messages)} 个字` : "还没有字"),
    tile("sticker", "图和表情包", split(totals.photos + totals.stickers), "张", `表情包 ${amount(totals.stickers)}，图 ${amount(totals.photos)}`),
    group && tile("reply", "互相搭话", split(contacts), "次", `引用 ${amount(totals.replies)}，@ ${amount(totals.ats)}，戳 ${amount(totals.pokes)}`),
    tile("bot", `${esc(bot.name)}说了`, split(totals.bot), "条", messages + totals.bot ? `占全部的 ${percent(totals.bot / (messages + totals.bot))}` : "还没开口"),
  ];
  return shown.filter(Boolean).join("");
}

// ---- messages over time ----

const short = (seconds) => {
  const date = new Date(seconds * 1000);
  return `${date.getMonth() + 1}/${date.getDate()}`;
};
const weekday = (seconds) => WEEKDAYS[(new Date(seconds * 1000).getDay() + 6) % 7];

function trend({ trend: { step, bars }, span }, { bot, group }) {
  const top = niceTop(Math.max(...bars.map((bar) => bar.messages + bar.bot)));
  // Hours still to come leave their place empty.
  const slots = step === "hour" ? 24 : bars.length;
  const every = step === "hour" ? 6 : Math.ceil(slots / 8);
  const when = (bar, index) => {
    if (step === "hour") return `${dayName(bar.ts)} ${index} 点到 ${index + 1} 点`;
    if (step === "day") return `${dayName(bar.ts)}，${weekday(bar.ts)}`;
    const end = bars[index + 1] ? bars[index + 1].ts - 86400 : span.to;
    return `${dayName(bar.ts)}到${dayName(end)}`;
  };
  const columns = bars
    .map((bar, index) => {
      const tip = [`${amount(bar.messages)} 条消息`, when(bar, index)];
      if (bar.bot) tip.push(`${bot.name}说了 ${bar.bot} 条`);
      if (bar.range) tip.push("点一下看原文");
      const part = (count, name) => (count ? `<i class="${name}" style="height:${((count / top) * 100).toFixed(2)}%"></i>` : "");
      const label = index % every ? "" : `<span>${step === "hour" ? `${index} 点` : short(bar.ts)}</span>`;
      const go = bar.range ? `data-do="show-messages" data-first="${bar.range[0]}" data-last="${bar.range[1]}"` : "disabled";
      return `<button type="button" class="bar" ${go} data-tip="${esc(tip.join("\n"))}"><b>${part(bar.bot, "s2")}${part(bar.messages, "s1")}</b>${label}</button>`;
    })
    .join("");
  const legend = `<div class="legend"><span><i class="s1"></i>${group ? "群友" : "对方"}</span><span><i class="s2"></i>${esc(bot.name)}</span></div>`;
  return `${head("消息走势", legend)}
    <div class="plot">
      <div class="scale" aria-hidden="true"><span>${amount(top)}</span><span>${amount(top / 2)}</span><span>0</span></div>
      <div class="bars" style="grid-template-columns:repeat(${slots},minmax(0,1fr))">${columns}</div>
    </div>`;
}

// ---- people ----

function ranking({ people }, { bot }) {
  const top = people[0]?.messages || 1;
  const rows = people
    .slice(0, RANKED)
    .map(
      ({ uid, name, messages, share }, index) => `<li><button type="button" data-do="person" data-uid="${esc(uid)}" data-tip="${esc(
        `${uid ? name || uid : bot.name}\n${amount(messages)} 条，占 ${percent(share)}`,
      )}">
        <em>${index + 1}</em>${avatar(uid ? name || uid : bot.name, uid || bot.uid)}
        <span><b>${esc(uid ? name || uid : bot.name)}</b><i class="${uid ? "s1" : "s2"}" style="width:${((messages / top) * 100).toFixed(1)}%"></i></span>
        <strong>${amount(messages)}</strong></button></li>`,
    )
    .join("");
  return `${head("谁最能说", people.length > RANKED ? more("all-people", `全部 ${people.length} 人`) : "")}
    ${rows ? `<ol class="ranking">${rows}</ol>` : empty("还没人说话", "")}`;
}

export function peopleTable({ people }, bot) {
  const peak = (hours) => {
    const best = hours.indexOf(Math.max(...hours));
    return `${best} 点`;
  };
  const rows = people
    .map(
      ({ uid, name, messages, share, chars, pictures, hours }, index) => `<tr>
        <td>${index + 1}</td>
        <th><button type="button" data-do="person" data-uid="${esc(uid)}">${avatar(uid ? name || uid : bot.name, uid || bot.uid)}<span>${esc(uid ? name || uid : bot.name)}</span></button></th>
        <td>${amount(messages)}</td><td>${percent(share)}</td><td>${amount(chars)}</td><td>${amount(pictures)}</td><td>${peak(hours)}</td></tr>`,
    )
    .join("");
  return `<div class="wide-table"><table class="numbers"><thead><tr><td></td><th>群友</th><td>消息</td><td>占比</td><td>字数</td><td>图</td><td>最爱几点说</td></tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}

// The hours of a day as small bars.
function clockBars(hours) {
  const top = Math.max(1, ...hours);
  return `<div class="clock-bars">${hours
    .map(
      (count, hour) =>
        `<div data-tip="${count} 条\n${hour} 点到 ${hour + 1} 点"><b><i class="s1" style="height:${((count / top) * 100).toFixed(1)}%"></i></b>${hour % 6 ? "" : `<span>${hour} 点</span>`}</div>`,
    )
    .join("")}</div>`;
}

const kindsText = (bond) =>
  BONDS.filter(([kind]) => bond[kind])
    .map(([kind, name]) => `${name} ${bond[kind]}`)
    .join("，");

// Everything about one person.
export function personCard(stats, uid, bot) {
  const names = namesOf(stats, bot);
  const person = stats.people.find((item) => item.uid === uid);
  if (!person) return "";
  const figure = (label, value, unit = "") => `<div><span>${label}</span><strong>${value}<small>${unit}</small></strong></div>`;
  const badges = stats.titles
    .filter((title) => title.uid === uid && TITLES[title.key])
    .map(({ key, value }) => {
      const [symbol, name, why] = TITLES[key];
      return `<span class="badge" data-tip="${esc(why(value, bot.name, stats.span.days))}">${icon(symbol)}${name}</span>`;
    })
    .join("");
  const friends = stats.bonds
    .filter((bond) => bond.between.includes(uid))
    .slice(0, 5)
    .map((bond) => {
      const other = bond.between.find((one) => one !== uid);
      return `<li><button type="button" data-do="person" data-uid="${esc(other)}">${face(other, names, bot)}<b>${esc(names.get(other) || other)}</b><span>${kindsText(bond)}</span></button></li>`;
    })
    .join("");
  const long = person.messages ? Math.round(person.chars / person.messages) : 0;
  return `<div class="who">${face(uid, names, bot)}<div><h3>${esc(names.get(uid))}</h3><p class="fine">${uid ? `QQ ${esc(uid)}` : "就是它自己"}</p></div><div class="badges">${badges}</div></div>
    <div class="mini-figures">${figure("消息", ...split(person.messages))}${figure("占全部", percent(person.share))}${figure("平均一条", long, "字")}${figure("图和表情包", ...split(person.pictures))}</div>
    <h3>几点说话</h3>${clockBars(person.hours)}
    ${friends ? `<h3>和谁走得近</h3><ul class="friends">${friends}</ul>` : ""}`;
}

// ---- the week ----

function heat({ heat: { days, cells } }) {
  const top = Math.max(...cells.flat());
  if (!top) return `${head("什么时候热闹")}${empty("还看不出来", "聊几天就有了。")}`;
  // Finer steps for little, or one busy evening would leave the rest blank.
  const level = (value) => (value ? Math.max(1, Math.ceil(Math.sqrt(value / top) * 5)) : 0);
  const rows = cells
    .map(
      (row, day) =>
        `<span>${WEEKDAYS[day]}</span>${row
          .map((value, hour) => `<i class="h${level(value)}" data-tip="${value ? `平均 ${value} 条` : "没人说话"}\n${WEEKDAYS[day]} ${hour} 点到 ${hour + 1} 点"></i>`)
          .join("")}`,
    )
    .join("");
  const hours = Array.from({ length: 24 }, (_, hour) => `<em>${hour % 3 ? "" : hour}</em>`).join("");
  const scale = `<div class="heat-scale"><span>少</span>${[0, 1, 2, 3, 4, 5].map((step) => `<i class="h${step}"></i>`).join("")}<span>多</span></div>`;
  return `${head("什么时候热闹", scale)}<div class="heat">${rows}<span></span>${hours}</div>
    <p class="fine foot">按最近 ${days} 天平均${days < 14 ? "，记得越久越准" : ""}。</p>`;
}

function lasting(seconds) {
  const minutes = Math.round(seconds / 60);
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} 小时${minutes % 60 ? ` ${minutes % 60} 分钟` : ""}` : `${minutes} 分钟`;
}

function moments({ moments: { busiest, silence }, diary }) {
  const rows = [];
  const row = (symbol, title, text, extra = "") => rows.push(`<li><span class="sign">${icon(symbol)}</span><div><h3>${title}</h3><p>${text}</p>${extra}</div></li>`);
  if (busiest?.messages >= 5) {
    const hour = new Date(busiest.ts * 1000).getHours();
    row(
      "flame",
      "最热闹的一小时",
      `${dayName(busiest.ts)} ${hour} 点，聊了 ${amount(busiest.messages)} 条`,
      `<button type="button" class="link" data-do="show-messages" data-first="${busiest.range[0]}" data-last="${busiest.range[1]}">看当时聊了什么</button>`,
    );
  }
  if (silence) {
    const [from, to] = silence;
    const end = dayName(from) === dayName(to) ? clock(to) : `${dayName(to)} ${clock(to)}`;
    row("moon", "最久没人说话", `${dayName(from)} ${clock(from)} 到 ${end}，${lasting(to - from)}`);
  }
  for (const entry of diary) row("book", `${dayLabel(entry.day)}的日记`, esc(entry.text));
  return `${head("值得一提")}${rows.length ? `<ul class="moments">${rows.join("")}</ul>` : empty("还没什么可说的", "")}`;
}

// ---- who has to do with whom ----

// One row for a pair: how much it is compared with the closest one, and what of.
function pairRows(pairs, names, bot, uid) {
  const most = pairs[0].weight;
  return pairs
    .slice(0, PAIRS)
    .map((bond) => {
      // For one person only the other one is news.
      const shown = uid === undefined ? bond.between : bond.between.filter((one) => one !== uid);
      return `<li${bond.between.includes("") ? ' class="bot"' : ""}><span class="two">${shown.map((one) => face(one, names, bot)).join("")}</span>
        <div><b>${shown.map((one) => esc(names.get(one))).join(" 和 ")}</b><span>${kindsText(bond)}</span>
        <i class="meter"><i style="width:${((bond.weight / most) * 100).toFixed(1)}%"></i></i></div></li>`;
    })
    .join("");
}

// What the list next to the ring shows when one points at somebody.
let listFor = () => "";

function bonds(stats, { bot, chat, narrow }) {
  const names = namesOf(stats, bot);
  const known = new Set(stats.people.map((person) => person.uid));
  const pairs = stats.bonds.filter((bond) => bond.between.every((uid) => known.has(uid)));
  if (pairs.length < 2) return `${head("谁和谁走得近")}${empty("还看不出来", "互相引用、@ 和接话多了，就会连成一张网。")}`;
  const { width, height, picture, inner, people, ribbons } = layOut(pairs, `${chat} ${stats.span.name}`, narrow);
  // Ribbons fade towards the middle, where they cross. The strong ones lie on top.
  const fade = (id) =>
    `<radialGradient id="${id}" gradientUnits="userSpaceOnUse" cx="${width / 2}" cy="${height / 2}" r="${inner}"><stop offset="0.1" /><stop offset="1" /></radialGradient>`;
  const bands = ribbons
    .toReversed()
    .map(({ between, path, strength, ...bond }) => {
      const tip = `${between.map((uid) => names.get(uid)).join(" 和 ")}\n${kindsText(bond)}`;
      return `<path class="ribbon${between.includes("") ? " bot" : ""}" d="${path}" style="--strong:${(0.3 + 0.62 * strength).toFixed(2)}" data-between="${esc(between.join(","))}" data-tip="${esc(tip)}" />`;
    })
    .join("");
  const arcs = people
    .map(({ uid, track, arc }) => `<path class="track" d="${track}" /><path class="arc${uid ? "" : " bot"}" d="${arc}" data-arc="${esc(uid)}" />`)
    .join("");
  const pictures = people
    .map(
      ({ uid, x, y, side }) => `<button type="button" class="node ${side}" data-do="person" data-uid="${esc(uid)}" data-node="${esc(uid)}"
        style="left:${x.toFixed(2)}%;top:${y.toFixed(2)}%">${face(uid, names, bot)}<span>${esc(names.get(uid))}</span></button>`,
    )
    .join("");
  listFor = (uid) => {
    const mine = uid === undefined ? pairs : pairs.filter((bond) => bond.between.includes(uid));
    const title = uid === undefined ? "来往最多的" : `和${esc(names.get(uid))}来往最多的`;
    return `<h3>${title}</h3><ol>${pairRows(mine, names, bot, uid)}</ol>`;
  };
  return `${head("谁和谁走得近")}
    <div class="bonds">
      <div class="ring" id="ring" style="aspect-ratio:${width}/${height};--picture:${((picture / width) * 100).toFixed(3)}cqw">
        <svg viewBox="0 0 ${width} ${height}" aria-hidden="true"><defs>${fade("ribbon")}${fade("ribbon-bot")}</defs>${bands}${arcs}</svg>${pictures}
      </div>
      <div class="pairs" id="pairs">${listFor()}</div>
    </div>
    <p class="fine foot">带子越宽，互相引用、@、戳和接话越多；橙色的是和${esc(bot.name)}的。${narrow ? "点头像看这个人。" : "指着头像只看这个人，点一下看详情。"}</p>`;
}

// Pointing at a person leaves only their own ribbons.
export function watchRing(root) {
  let shown;
  root.addEventListener("pointerover", (event) => {
    const ring = root.querySelector("#ring");
    if (!ring) return;
    const uid = event.target.closest?.("[data-node]")?.dataset.node;
    if (uid === shown && ring.classList.contains("focused") === (uid !== undefined)) return;
    shown = uid;
    ring.classList.toggle("focused", uid !== undefined);
    const near = new Set([uid]);
    for (const ribbon of ring.querySelectorAll(".ribbon")) {
      const between = ribbon.dataset.between.split(",");
      const mine = between.includes(uid);
      ribbon.classList.toggle("on", mine);
      if (mine) for (const one of between) near.add(one);
    }
    for (const node of ring.querySelectorAll("[data-node]")) node.classList.toggle("on", near.has(node.dataset.node));
    for (const arc of ring.querySelectorAll("[data-arc]")) arc.classList.toggle("on", near.has(arc.dataset.arc));
    root.querySelector("#pairs").innerHTML = listFor(uid);
  });
}

// ---- titles ----

function titles(stats, { bot }) {
  const names = namesOf(stats, bot);
  const cells = stats.titles
    .filter(({ key }) => TITLES[key])
    .map(({ key, uid, value }) => {
      const [symbol, name, why] = TITLES[key];
      return `<button type="button" data-do="person" data-uid="${esc(uid)}">${face(uid, names, bot)}
        <span><b>${icon(symbol)}${name}</b><strong>${esc(names.get(uid) || uid)}</strong><small>${esc(why(value, bot.name, stats.span.days))}</small></span></button>`;
    })
    .join("");
  return `${head("群里的称号")}${cells ? `<div class="titles">${cells}</div>` : empty("还没人有称号", "说得多了自然就有了。")}`;
}

// ---- words and faces ----

// The same order each time, without the big ones in a row.
const mixed = (text) => [...text].reduce((sum, ch) => (sum * 31 + ch.codePointAt(0)) % 997, 7);

function wordCloud(words) {
  if (!words) return `${head("在聊什么")}<div class="cloud waiting"><span class="spin" role="status" aria-label="正在分词"></span></div>`;
  if (!words.length) return `${head("在聊什么")}${empty("还没聊出关键词", "多聊几句就有了。")}`;
  const shown = words.slice(0, CLOUD);
  const [most, least] = [shown[0].weight, shown[shown.length - 1].weight];
  const cells = shown
    .toSorted((a, b) => mixed(a.text) - mixed(b.text))
    .map(({ text, count, weight }) => {
      const big = most > least ? Math.sqrt((weight - least) / (most - least)) : 0.5;
      return `<button type="button" data-do="word" data-value="${esc(text)}" data-tip="${esc(text)}\n出现在 ${count} 条消息里"
        style="font-size:${(13 + 19 * big).toFixed(1)}px;--much:${Math.round(100 * big)}%">${esc(text)}</button>`;
    })
    .join("");
  return `${head("在聊什么")}<div class="cloud">${cells}</div>`;
}

function favourites({ faces, stickers }, { thumb }) {
  const small = faces
    .map(({ name, count }) => `<li data-tip="${esc(name)}\n用了 ${count} 次">${faceImage(name)}<span>${amount(count)}</span></li>`)
    .join("");
  const large = stickers
    .map(
      ({ key, caption, count, people }) =>
        `<button type="button" data-do="picture" data-key="${esc(key)}" data-tip="${count} 次，${people} 个人发过\n${esc((caption || "还没有说明").slice(0, 28))}">${thumb(key)}<span>${count}</span></button>`,
    )
    .join("");
  if (!small && !large) return `${head("爱用的表情")}${empty("还没发过表情", "")}`;
  return `${head("爱用的表情")}${small ? `<ul class="faces">${small}</ul>` : ""}${large ? `<div class="stickers">${large}</div>` : ""}`;
}

// ---- the bot itself ----

function botCard({ bot: did, span }, { bot, latest }) {
  const figure = (label, value, unit, kind = null, tone = "") => {
    const body = `<span>${label}</span><strong class="${tone}">${value}<small>${unit}</small></strong>`;
    return kind === null ? `<div>${body}</div>` : `<button type="button" data-do="show-kind" data-value="${kind}">${body}</button>`;
  };
  const callers = did.callers
    .map(
      ({ uid, name, count }) =>
        `<button type="button" class="caller" data-do="person" data-uid="${esc(uid)}" data-tip="${esc(name || uid)}\n叫了 ${count} 次">${avatar(name || uid, uid)}<span>${esc(name || uid)}</span><b>${count}</b></button>`,
    )
    .join("");
  const since = did.since > span.from ? `<p class="fine foot">判断记录只留最近 5000 次，这里从 ${dayName(did.since)}算起。</p>` : "";
  return `${head(`${esc(bot.name)}的表现`, more("all-decisions", "全部决策"))}
    <div class="mini-figures">
      ${figure("被叫到，回了", amount(did.called), "次", "called")}
      ${figure("自己插话", amount(did.joined), "次", "joined")}
      ${figure("看了没开口", amount(did.quiet), "次", "quiet")}
      ${did.poked ? figure("戳了一下", amount(did.poked), "次") : ""}
      ${did.problem ? figure("出错", amount(did.problem), "次", "problem", "bad") : ""}
      ${figure("一般等多久", did.wait === null ? "—" : Math.round(did.wait), did.wait === null ? "" : "秒")}
    </div>
    ${callers ? `<div class="callers"><h3>最常找它的</h3><div>${callers}</div></div>` : ""}
    ${latest ? `<div class="feed">${latest}</div>` : ""}${since}`;
}

// ---- all of it ----

// The cards in order: name, how wide of twelve, HTML.
export function board(stats, words, context) {
  const { group } = context;
  const cards = [
    ["trend", group ? 8 : 12, trend(stats, context)],
    group && ["ranking", 4, ranking(stats, context)],
    ["heat", 8, heat(stats)],
    ["moments", 4, moments(stats)],
    group && ["bonds", 12, bonds(stats, context)],
    group && ["titles", 12, titles(stats, context)],
    ["words", 6, wordCloud(words)],
    ["faces", 6, favourites(stats, context)],
    ["bot", 12, botCard(stats, context)],
  ];
  return { tiles: tiles(stats, context), cards: cards.filter(Boolean) };
}
