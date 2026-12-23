// The pictures members get when they ask about the chat: which look they have.
import { $, attempt, esc, icon, openDialog, segmented, spinner, toast } from "./ui.js";

// What tells the looks apart.
const LOOKS = {
  泡泡: "一人一个泡泡，话越多越大",
  大字: "满版大字，一眼看完",
  抽卡: "像抽卡一样开出群友",
  结算: "像刚打完一局的战绩",
  漫画: "黑白分镜，数字当台词",
  格子: "一格一件事，清清爽爽",
};
const INVITE = "群里的数据我都能画成图，想看什么直接问我就行";

/**
 * @param bridge  Talks to the plugin.
 * @param current  Returns the chat that is selected.
 * @param saved  Told about the settings after one was changed here.
 */
export function reportTab(bridge, current, saved) {
  const view = $("view");
  let about = null;
  let kind = "overview";
  // The look that is shown large.
  let large = "";
  // Pictures that were asked for, so that going back and forth costs nothing.
  const asked = new Map();

  function picture(which, style, small) {
    const query = { chat: current().chat, kind: which, style, small: small ? "1" : "" };
    const key = Object.values(query).join("|");
    if (!asked.has(key)) {
      const answer = bridge.apiGet("report_picture", query).then((found) => found.picture);
      asked.set(key, answer);
      answer.catch(() => asked.delete(key));
    }
    return asked.get(key);
  }

  // Put a picture into a box, unless the box is for something else by then.
  async function fill(box, which, style, small) {
    const wanted = `${which}|${style}`;
    box.dataset.shows = wanted;
    const late = setTimeout(() => {
      if (box.dataset.shows === wanted) box.innerHTML = spinner;
    }, 150);
    let content;
    try {
      content = `<img src="${await picture(which, style, small)}" alt="" decoding="sync" />`;
    } catch (error) {
      content = `<span class="fine">${esc(error?.message || String(error))}</span>`;
    }
    clearTimeout(late);
    if (box.dataset.shows === wanted) box.innerHTML = content;
  }

  const used = (style) => !about.rotate && about.style === style;
  const choose = (style) =>
    used(style)
      ? `<span class="badge">正在用</span>`
      : `<button class="btn small" type="button" data-do="report-use" data-style="${style}">用这种</button>`;

  const row = (key, title, hint) => `<div class="setting"><div class="setting-text"><h3>${title}</h3><p>${hint}</p></div>
    <div class="setting-control"><button type="button" class="switch" role="switch" aria-checked="${about[key]}" aria-label="${title}" data-do="report-toggle" data-key="${key}"><i></i></button></div></div>`;

  function render() {
    const kinds = about.kinds.filter(([name]) => name !== "menu");
    const again = `<button class="btn small" type="button" data-do="report-prepare">${icon("refresh")}<span>下载</span></button>`;
    view.innerHTML = `${about.missing ? `<div class="notice">${icon("alert")}<div><b>现在画不了图</b><p id="report-missing">${esc(about.missing)}</p></div>${about.preparing ? "" : again}</div>` : ""}
      <section class="card">
        <div class="card-head"><h2>群报的画风</h2></div>
        <p class="lead">群友问「谁话最多」「看看我的」，它就画一张图发出来。没点名要哪种时，用你在这里选的；说「换成漫画版」，只管那一次。下面是用这个聊天的数据画的。</p>
        <div class="look-kinds">${segmented("report-kind", kinds, kind, "看哪种图")}</div>
        <div class="looks">${about.styles
          .map(
            (style) => `<article class="look${used(style) ? " used" : ""}">
              <button class="look-shot" type="button" data-do="report-open" data-style="${style}" aria-label="看「${style}」的大图"></button>
              <div class="look-text"><h3>${style}</h3>${choose(style)}<p>${LOOKS[style] || ""}</p></div></article>`,
          )
          .join("")}</div>
        ${row("rotate", "六种轮着来", "没人点名时，每次换一种。")}
        ${row("on", "把群里的数据画成图", "关掉以后，它就不画了。")}
      </section>
      <section class="card">
        <div class="card-head"><h2>怎么让群友知道能问什么</h2></div>
        <p class="lead">每张图底下都有两三句能接着问的话，每次不一样。有人问它「你能看什么」，它会发一张菜单图。想现在就告诉大家，可以替它把菜单图发出去。</p>
        <div class="foot"><button class="btn tonal" type="button" data-do="report-menu">${icon("eye")}<span>看菜单图</span></button></div>
      </section>`;
    refill();
    if (about.preparing) void follow($("report-missing"));
  }

  // The download takes a minute, and the page says how far it is.
  async function follow(line) {
    while (line?.isConnected) {
      await new Promise((done) => setTimeout(done, 1500));
      about = await bridge.apiGet("report");
      if (!line.isConnected) return;
      if (!about.preparing) return render();
      line.textContent = about.missing;
    }
  }

  function refill() {
    if (about.missing) return;
    for (const box of view.querySelectorAll(".look-shot")) void fill(box, kind, box.dataset.style, true);
  }

  async function save(change) {
    const { values } = await bridge.apiPost("save_settings", { values: { report: change } });
    saved(values);
    about = { ...about, on: values.report.report, style: values.report.style, rotate: values.report.rotate };
    render();
  }

  // ---- the large view ----

  function showLarge() {
    $("dialog-title").textContent = large;
    $("look-choose").innerHTML = used(large)
      ? `<span class="badge">正在用</span>`
      : `<button class="btn primary" type="button" data-do="report-use" data-style="${large}">用这种</button>`;
    for (const button of $("dialog-body").querySelectorAll("[data-do=report-kind]")) {
      button.setAttribute("aria-pressed", button.dataset.value === kind);
    }
    void fill($("look-large"), kind, large, false);
  }

  const actions = {
    "report-kind": (button) => {
      kind = button.dataset.value;
      if (button.closest("dialog")) {
        showLarge();
        $("dialog-body").scrollTop = 0;
      }
      for (const other of view.querySelectorAll("[data-do=report-kind]")) {
        other.setAttribute("aria-pressed", other.dataset.value === kind);
      }
      refill();
    },
    "report-open": (button) => {
      large = button.dataset.style;
      openDialog({
        title: large,
        wide: true,
        body: `<div class="look-kinds">${segmented("report-kind", about.kinds.filter(([name]) => name !== "menu"), kind, "看哪种图")}</div>
          <div class="look-large" id="look-large"></div>`,
        foot: `<div class="left"><button class="btn" type="button" data-do="report-step" data-by="-1">${icon("left")}<span>上一种</span></button>
          <button class="btn" type="button" data-do="report-step" data-by="1"><span>下一种</span>${icon("right")}</button></div>
          <span id="look-choose"></span>`,
      });
      showLarge();
    },
    "report-step": (button) => {
      const count = about.styles.length;
      large = about.styles[(about.styles.indexOf(large) + Number(button.dataset.by) + count) % count];
      showLarge();
    },
    "report-use": (button) =>
      attempt(button, async () => {
        const { style } = button.dataset;
        await save({ style, rotate: false });
        if ($("dialog").open) showLarge();
        toast(`换成「${style}」了，下一张图就是这样`);
      }),
    "report-toggle": (button) =>
      attempt(button, async () => {
        const { key } = button.dataset;
        await save({ [key === "on" ? "report" : key]: !about[key] });
        view.querySelector(`[data-key="${key}"]`).focus();
      }),
    "report-prepare": (button) =>
      attempt(button, async () => {
        about = await bridge.apiPost("prepare_report", {});
        render();
      }),
    "report-menu": () => {
      const { group, name } = current();
      openDialog({
        title: "菜单图",
        wide: true,
        body: `<div class="look-large" id="look-large"></div>`,
        foot: `<input type="text" id="invite" value="${INVITE}" maxlength="200" aria-label="和图一起发的话" />
          <button class="btn primary" type="button" data-do="report-send">${icon("send")}<span>发到${group ? `「${esc(name || "群里")}」` : "这个私聊"}</span></button>`,
      });
      void fill($("look-large"), "menu", about.style, false);
    },
    "report-send": (button) =>
      attempt(button, async () => {
        await bridge.apiPost("send_report", { chat: current().chat, style: about.style, text: $("invite").value });
        $("dialog").close();
        toast("发出去了");
      }),
  };

  return {
    tab: {
      load: async () => {
        about = await bridge.apiGet("report");
      },
      render,
      rows: 10,
    },
    // The next look at the page draws from the latest numbers.
    forget: () => asked.clear(),
    actions,
  };
}
