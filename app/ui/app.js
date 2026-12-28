"use strict";
/* 界面只负责显示；状态以 Python 端为准，通过 window.__events 推送过来。 */

const S = { ready: false, settings: {}, lang: "zh-CN", sessions: [], active: null, tools: [], installing: {}, menu: false, update: null, afterTool: {} };
let B = {}; // boot 数据

// ---------- 繁简转换 ----------
function toTW(s) {
  return s.replace(/[\u4e00-\u9fff]+/g, run => {
    const { runs, words } = B.tw;
    if (Object.hasOwn(runs, run)) return runs[run];
    let out = "", i = 0;
    outer: while (i < run.length) {
      for (let n = Math.min(8, run.length - i); n > 0; n--) {
        const part = run.substr(i, n);
        if (Object.hasOwn(words, part)) { out += words[part]; i += n; continue outer; }
      }
      out += run[i++];
    }
    return out;
  });
}
const T = s => (S.lang === "zh-TW" && B.tw ? toTW(s) : s);
/** 转换来自 Python 的消息，但保持其中的文件名不变。 */
const TM = (msg, name) => (name && msg.includes(name) ? msg.split(name).map(T).join(name) : T(msg));

// ---------- 小工具 ----------
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k in el && k !== "list" && k !== "style") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...clean(kids));
  return el;
}
const clean = kids => kids.flat(9).filter(k => k != null && k !== false);
const fill = (el, ...kids) => el.replaceChildren(...clean(kids));
const ICONS = {
  plus: "M12 5v14M5 12h14", up: "M12 19V5M6 11l6-6 6 6", x: "M6 6l12 12M18 6L6 18", swap: "M4 8h14l-4-4M20 16H6l4 4",
  tune: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5", gear: "M12 15.2a3.2 3.2 0 100-6.4 3.2 3.2 0 000 6.4zM12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M18.4 5.6l-1.8 1.8M7.4 16.6l-1.8 1.8",
  pdf: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6", eye: "M4 6h6l2 2h8v11H4zM12 11v5M9.5 13.5L12 16l2.5-2.5", trash: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
  folder: "M4 6h6l2 2h8v11H4z", desk: "M4 5h16v14H4zM10 5v14", rows: "M4 6h16M4 12h16M4 18h16", drop: "M12 4v11M7 10l5 5 5-5M5 20h14",
  clock: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2", again: "M5 12a7 7 0 107-7H7M10 2L7 5l3 3", arrowu: "M12 18V6M7 11l5-5 5 5",
  cut: "M8.2 8.2L20 19M8.2 15.8L20 5M6 9a2.6 2.6 0 100-5.2A2.6 2.6 0 006 9zM6 20.2A2.6 2.6 0 106 15a2.6 2.6 0 000 5.2z", film: "M4 5h16v14H4zM8 5v14M16 5v14M4 9.7h4M4 14.3h4M16 9.7h4M16 14.3h4",
  note: "M9 18V5.5l10-2V16M9 18a2.6 2.6 0 11-5.2 0A2.6 2.6 0 019 18zM19 16a2.6 2.6 0 11-5.2 0A2.6 2.6 0 0119 16z", play: "M8 5.5v13l10.5-6.5z", pause: "M8.5 6v12M15.5 6v12", cw: "M19 12a7 7 0 11-2.1-5L19 9M19 4.5V9h-4.5", ccw: "M5 12a7 7 0 102.1-5L5 9M5 4.5V9h4.5",
  fliph: "M12 3.5v17M9 7L3.5 17H9zM15 7l5.5 10H15z", flipv: "M3.5 12h17M7 9l10-5.5V9zM7 15l10 5.5V15z",
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg", s = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  p.setAttribute("d", ICONS[name]); s.append(p);
  return s;
}
const iconBtn = (name, label, onclick, cls = "") =>
  h("button", { class: "ico " + cls, title: T(label), "aria-label": T(label), onclick }, icon(name));
const btn = (label, onclick, cls = "", ic) => h("button", { class: "btn " + cls, onclick }, ic && icon(ic), h("span", {}, T(label)));

function size(n) {
  if (n == null) return "";
  const u = ["B", "KB", "MB", "GB"]; let i = 0;
  while (n >= 1024 && i < 3) { n /= 1024; i++; }
  return `${i && n < 100 ? n.toFixed(1) : Math.round(n)} ${u[i]}`;
}
function toast(text, raw = false) {
  const el = h("div", { class: "toast" }, raw ? text : T(text));
  const box = document.getElementById("toasts");
  box.append(el);
  if (box.matches(":popover-open")) box.hidePopover();
  box.showPopover(); // 重新置顶，保证盖在弹窗上面
  setTimeout(() => el.remove(), 5200);
}
async function call(name, ...args) {
  const r = await window.pywebview.api[name](...args);
  if (!r.ok) { toast(r.error); throw new Error(r.error); }
  return r.data;
}
const quiet = p => p.catch(() => {});
const folderName = p => p.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;

// ---------- 数据 ----------
const current = () => S.sessions.find(s => s.id === S.active) || null;
const extOf = name => {
  const n = name.toLowerCase(), m = n.match(/\.(tar\.(?:gz|xz|bz2|zst))$/);
  return m ? m[1] : n.includes(".") ? n.split(".").pop() : "";
};
const targetsOf = item => (item.kind === "convert" ? B.targets[extOf(item.name)] || [] : [item.target]);
const ready = s => (s ? s.items.filter(i => i.status === "ready") : []);
const ACTIVE = ["queued", "running", "need_tool"];

async function ensureSession() {
  if (current()) return S.active;
  const id = await call("new_session");
  if (!S.sessions.some(s => s.id === id)) S.sessions.unshift({ id, title: "", created: Date.now() / 1000, items: [] });
  S.active = id;
  return id;
}
async function addPaths(paths) {
  if (!paths || !paths.length) return;
  const sid = await ensureSession();
  warnSkipped((await call("add", sid, paths)).skipped);
}
function warnSkipped(list) {
  if (!list.length) return;
  const names = list.slice(0, 3).join("、") + (list.length > 3 ? T(` 等 ${list.length} 个文件`) : "");
  toast(T("不支持这些文件，已跳过：") + names, true);
}
const pickFiles = () => quiet(call("pick_files").then(addPaths));
function newSession() { S.active = null; S.menu = false; render(); }

async function startItems(ids) {
  if (!ids.length) return;
  if (!S.settings.output_mode && !(await askOutput())) return;
  await call("start", ids);
}
const startAll = () => { const s = current(); if (s) quiet(startItems(ready(s).map(i => i.id))); };

// ---------- 格式选择 ----------
function formatSelect(targets, value, onchange, label) {
  const sel = h("select", { "aria-label": T(label || "目标格式"), onchange: e => onchange(e.target.value) });
  if (value === "") sel.append(h("option", { value: "" }, T(label)));
  const left = new Set(targets);
  for (const [group, list] of Object.entries(B.groups)) {
    const opts = list.filter(t => left.delete(t));
    if (opts.length) sel.append(h("optgroup", { label: T(group) }, opts.map(t => h("option", { value: t }, t.toUpperCase()))));
  }
  sel.value = value;
  return sel;
}
function itemFormat(item) {
  if (item.kind !== "convert") return h("span", { class: "mute" }, T(KIND[item.kind]));
  return formatSelect(targetsOf(item), item.target, t => quiet(call("edit", [item.id], t, null)));
}
function commonFormat(items) {
  const lists = items.filter(i => i.kind === "convert").map(targetsOf);
  if (lists.length < 2) return null;
  const common = lists.reduce((a, b) => a.filter(t => b.includes(t)));
  if (!common.length) return null;
  const same = items.every(i => i.target === items[0].target) ? items[0].target : "";
  return formatSelect(common, common.includes(same) ? same : "", t => t && quiet(call("edit", items.map(i => i.id), t, null)), "全部转为…");
}
const KIND = { convert: "转换", merge: "合并", split: "拆分", ocr: "文字识别", vmerge: "合并视频" };

// ---------- 任务的文字说明 ----------
function outcome(it) {
  if (it.status === "queued") return T("排队中");
  if (it.status === "need_tool") return T(it.message || "等待下载辅助工具");
  if (it.status === "cancelled") return T("已取消");
  if (it.status === "error") return TM(it.message, it.name);
  if (it.status === "ready") return it.message ? T(it.message) : T("等待转换");
  const parts = it.count > 1 ? T(`${it.count} 个文件，`) : "";
  return `${T("完成")} · ${parts}${size(it.size)} → ${size(it.out_size)}${it.via ? T(` · 使用 ${it.via}`) : ""}`;
}
function actions(it, compact) {
  const link = (label, fn) => h("button", { class: "link", onclick: fn }, T(label));
  if (it.status === "done") {
    const open = () => quiet(call("open_output", it.id)), show = () => quiet(call("reveal_output", it.id));
    return compact ? [link("打开", open), iconBtn("folder", "在文件夹中显示", show)] : [link("打开", open), link("在文件夹中显示", show)];
  }
  if (ACTIVE.includes(it.status)) return [link("取消", () => quiet(call("cancel", [it.id])))];
  if (it.status === "error" || it.status === "cancelled") return [link("重试", () => quiet(startItems([it.id])))];
  return [];
}
function progressBar(it) {
  const p = it.progress || 0;
  return [h("div", { class: "bar" + (p ? "" : " wait"), role: "progressbar", "aria-label": T("转换进度"), "aria-valuenow": Math.round(p * 100) },
    h("i", { style: `width:${p * 100}%` })), h("span", { class: "num" }, p ? `${Math.round(p * 100)}%` : T("处理中"))];
}

// ---------- 需要辅助工具 ----------
/** 看全部会话，而不只是当前这个：自动转换的任务在后台等待工具时，用户也要能看到。 */
function toolCards() {
  const need = new Set(Object.keys(S.installing));
  const blocked = S.sessions.flatMap(s => s.items.filter(i => i.status === "need_tool"));
  blocked.forEach(i => i.needs.forEach(t => need.add(t)));
  return [updateCard(), ...[...need].map(id => {
    const t = S.tools.find(x => x.id === id), run = S.installing[id];
    if (run) {
      const pct = run.total ? run.done / run.total * 100 : 0;
      return h("div", { class: "need", "data-tool": id, "data-state": run.state },
        h("div", { class: "grow num" }, h("b", {}, T(run.state === "unpacking" ? `正在安装 ${t.name}` : `正在下载 ${t.name}`)),
          h("div", { class: "mute" }, `${size(run.done)} / ${size(run.total)}`)),
        run.state === "downloading" && btn("取消", () => quiet(call("cancel_install", id))),
        h("div", { class: "bar" + (run.state === "unpacking" ? " wait" : "") }, h("i", { style: `width:${pct}%` })));
    }
    const waiting = blocked.filter(i => i.needs.includes(id));
    return h("div", { class: "need" },
      h("div", { class: "grow" }, h("b", {}, T(`需要先下载 ${t.name}（${size(t.size)}，安装后占用 ${size(t.disk)}）`)),
        h("div", { class: "mute" }, T(`免费工具，用来${t.purpose}。只需下载一次，来源：`) + t.source)),
      btn("取消", () => quiet(call("cancel", waiting.map(i => i.id)))),
      btn("下载并继续", () => quiet(call("install_tools", [id])), "pri"));
  })].filter(Boolean);
}
function updateCard() {
  const u = S.update;
  if (!u) return null;
  const card = (title, note, ...rest) => h("div", { class: "need", "data-tool": "update", "data-state": u.state },
    h("div", { class: "grow num" }, h("b", {}, T(title)), h("div", { class: "mute" }, note)), rest);
  const later = () => { S.update = null; render(); };
  if (u.state === "downloading") return card(`正在下载新版本 ${u.version}`, `${size(u.done)} / ${size(u.total)}`,
    btn("取消", () => quiet(call("cancel_update"))), h("div", { class: "bar" }, h("i", { style: `width:${u.total ? u.done / u.total * 100 : 0}%` })));
  if (u.state === "ready") return card(`新版本 ${u.version} 已下载好`, T("安装时会关闭应用，完成后自动重新打开。"),
    btn("稍后", later), btn("立即安装", () => quiet(call("install_update")), "pri"));
  return card(`有新版本 ${u.version}`, [T(`目前是 ${B.version}。`), h("button", { class: "link", onclick: () => quiet(call("open_update_page")) }, T("查看更新内容"))],
    btn("跳过这个版本", () => quiet(call("skip_update").then(later))), btn("稍后", later),
    u.installed ? btn(`下载并更新（${size(u.size)}）`, () => quiet(call("download_update")), "pri")
      : btn("打开下载页面", () => quiet(call("open_update_page")), "pri"));
}

// ---------- 桌面布局 ----------
function step(it) {
  const joined = it.kind === "merge" || it.kind === "vmerge";
  const name = joined ? T(`${it.sources.length} 个文件`) : it.name;
  const tail = it.kind === "convert" ? it.target : joined ? `${it.name}.${it.target}` : it.kind === "ocr" ? "txt" : "pdf";
  return h("div", { class: "step " + it.status, "data-item": it.id },
    h("span", { class: "dot" }),
    h("div", { class: "what", title: it.src }, h("b", {}, T(KIND[it.kind])), h("span", { class: "clip" }, name), h("span", { class: "mute" }, `→ ${tail}`)),
    h("div", { class: "res" }, it.status === "running" ? progressBar(it) : h("span", { class: "msg num" }, outcome(it)), actions(it)));
}
function chip(it) {
  return h("div", { class: "chip", "data-item": it.id },
    h("span", { class: "tag" }, extOf(it.name).toUpperCase()),
    h("span", { class: "grow clip", title: it.src }, it.name), h("span", { class: "size num" }, size(it.size)),
    itemFormat(it), cutBtn(it), tuneBtn(it), iconBtn("x", "移除", () => quiet(call("remove", [it.id]))));
}
const cutBtn = it => it.kind === "convert" && it.category === "video" && iconBtn("cut", edited(it.opts) ? "已编辑，点击修改" : "编辑视频", () => editItem(it), edited(it.opts) ? "on" : "");
const tuneBtn = it => (fieldsFor(it).length
  ? iconBtn("tune", "调整参数", () => optionsDialog(it), Object.keys(it.opts).length ? "on" : "") : h("span", { style: "width:32px" }));

function composer() {
  const list = ready(current());
  return h("div", {},
    h("div", { class: "box", "data-drop": "" },
      list.length ? h("div", { class: "files" }, list.map(chip))
        : h("button", { class: "empty", onclick: pickFiles }, T("把文件或文件夹拖到这里，或点击选择")),
      h("div", { class: "acts" }, iconBtn("plus", "添加文件（Ctrl+O）", pickFiles), commonFormat(list), h("span", { class: "grow" }),
        list.length > 0 && h("span", { class: "mute num" }, T(`${list.length} 个文件`)),
        h("button", { class: "send", disabled: !list.length, title: T("开始转换（Ctrl+Enter）"), "aria-label": T("开始转换"), onclick: startAll }, icon("up")))),
    where());
}
function where() {
  const m = S.settings.output_mode;
  const text = !m ? "第一次转换时会询问保存位置" : m === "beside" ? "保存到：原文件旁边" : "保存到：";
  return h("div", { class: "where" }, h("span", { class: "clip", title: m === "folder" ? S.settings.output_dir : null },
    T(text), m === "folder" && S.settings.output_dir), m && h("button", { class: "link", onclick: () => askOutput() }, T("更改")));
}
function history() {
  const now = new Date(), day = d => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const groups = {};
  for (const s of S.sessions.filter(s => s.items.length)) {
    const ago = (day(now) - day(new Date(s.created * 1000))) / 864e5;
    (groups[ago < 1 ? "今天" : ago < 2 ? "昨天" : ago < 7 ? "最近 7 天" : "更早"] ||= []).push(s);
  }
  return Object.entries(groups).map(([k, list]) => [h("h3", {}, T(k)), list.map(s =>
    h("div", { class: "past" + (s.id === S.active ? " on" : "") },
      h("button", { class: "clip", title: s.title, onclick: () => { S.active = s.id; S.menu = false; render(); } }, titleOf(s)),
      iconBtn("trash", "删除记录", () => quiet(call("delete_session", s.id)))))]);
}
const titleOf = s => {
  const m = s.title.match(/^(.*) 等 (\d+) 个文件$/s), a = s.title.match(/^自动转换：(.*)$/s);
  return m ? m[1] + T(` 等 ${m[2]} 个文件`) : a ? T("自动转换：") + a[1] : s.title;
};
const layoutToggle = () => h("div", { class: "seg", role: "group", "aria-label": T("界面布局") },
  [["desktop", "desk", "桌面布局"], ["list", "rows", "列表布局"]].map(([v, ic, label]) =>
    h("button", { "aria-pressed": String(S.settings.layout === v), "aria-label": T(label), title: T(label), onclick: () => quiet(saveSettings({ layout: v })) }, icon(ic))));

function desktopView() {
  const s = current(), work = s ? s.items.filter(i => i.status !== "ready") : [];
  const nav = (ic, label, fn, cls = "") => h("button", { class: "nav " + cls, onclick: fn }, icon(ic), T(label));
  return h("div", { class: "desk" },
    h("nav", { class: "side" },
      h("div", { class: "brand" }, h("span", { class: "mark" }, icon("swap")), T("格式转换器")),
      nav("plus", "新建转换", newSession, "new"), nav("cut", "视频编辑", videoDialog), nav("pdf", "PDF 工具", pdfDialog), nav("eye", "自动转换", watchDialog),
      h("div", { class: "hist" }, history()), nav("gear", "设置", settingsDialog)),
    h("main", { class: "main" },
      h("div", { class: "head" }, h("h1", { class: "grow clip" }, s && s.items.length ? titleOf(s) : ""), layoutToggle()),
      work.length
        ? [h("div", { class: "flow" }, h("div", { class: "col" }, work.map(step))),
          h("div", { class: "dock" }, h("div", { class: "col" }, h("div", { "data-tools": "" }, toolCards()), composer()))]
        : h("div", { class: "home" }, h("div", { class: "col" }, h("h2", {}, T("要转换什么文件？")), h("div", { "data-tools": "" }, toolCards()), composer(),
          h("p", { class: "hint" }, T("支持图片、视频、音频、文档、PDF、表格、数据、压缩包、字体和字幕"))))));
}

// ---------- 列表布局 ----------
function row(it) {
  const canEdit = !ACTIVE.includes(it.status);
  const state = it.status === "running" ? h("div", { style: "display:flex;align-items:center;gap:8px" }, h("div", { class: "grow" }, progressBar(it)[0]), progressBar(it)[1])
    : h("div", { class: "clip num", title: outcome(it) }, outcome(it));
  return h("div", { class: "row " + it.status, "data-item": it.id },
    h("div", { class: "name" }, h("span", { class: "tag" }, (it.kind === "merge" ? "PDF" : it.kind === "vmerge" ? it.target : extOf(it.name)).toUpperCase()), h("span", { class: "clip", title: it.src }, it.name)),
    h("span", { class: "mute num c-size" }, size(it.size)),
    canEdit && it.kind === "convert" ? itemFormat(it) : h("span", { class: "mute" }, it.kind === "convert" ? it.target.toUpperCase() : T(KIND[it.kind])),
    h("div", { class: "state" }, state),
    h("div", { class: "right" }, it.status === "ready" ? [cutBtn(it), tuneBtn(it)] : actions(it, true),
      canEdit && iconBtn("x", "移除", () => quiet(call("remove", [it.id])))));
}
function listView() {
  const s = current(), items = s ? s.items : [], todo = ready(s);
  const active = items.filter(i => ACTIVE.includes(i.status));
  return h("div", { class: "list" },
    h("header", { class: "top" },
      h("div", { class: "brand" }, h("span", { class: "mark" }, icon("swap")), T("格式转换器")),
      btn("新建", newSession, "", "plus"), btn("历史记录", e => { e.stopPropagation(); S.menu = !S.menu; render(); }, "", "clock"),
      btn("视频编辑", videoDialog, "", "cut"), btn("PDF 工具", pdfDialog, "", "pdf"), btn("自动转换", watchDialog, "", "eye"),
      h("span", { class: "grow" }), layoutToggle(), iconBtn("gear", "设置", settingsDialog)),
    S.menu && h("div", { class: "menu", onclick: e => e.stopPropagation() },
      S.sessions.some(x => x.items.length) ? history() : h("p", { class: "mute", style: "padding:10px" }, T("还没有记录"))),
    h("main", { class: "body" },
      h("div", { "data-tools": "" }, toolCards()),
      h("button", { class: "zone" + (items.length ? "" : " big"), "data-drop": "", onclick: pickFiles }, icon("drop"),
        items.length ? T("拖入更多文件，或点击选择") : [h("b", {}, T("把文件拖到这里")), h("span", {}, T("或点击选择文件。支持图片、视频、音频、文档、PDF、表格、压缩包等"))]),
      items.length > 0 && h("div", { class: "table" },
        h("div", { class: "row th" }, h("span", {}, T("文件")), h("span", { class: "c-size" }, T("大小")), h("span", {}, T("目标格式")), h("span", {}, T("状态")), h("span", {})),
        items.map(row)),
      items.length > 0 && h("footer", { class: "foot" }, h("div", { class: "grow" }, h("div", { style: "display:flex" }, where())),
        commonFormat(todo), active.length > 0 && btn("全部取消", () => quiet(call("cancel", active.map(i => i.id)))),
        h("button", { class: "btn pri", disabled: !todo.length, onclick: startAll }, T(todo.length ? `转换 ${todo.length} 个文件` : "全部转换")))));
}

// ---------- 弹窗 ----------
function dialog(title, body, foot, onclose) {
  const leave = () => { if (!d.guard || d.guard()) d.close(); }; // guard 返回 false 表示先别关
  const d = h("dialog", { "aria-label": T(title) },
    h("div", { class: "dh" }, h("h2", {}, T(title)), iconBtn("x", "关闭", () => leave())), h("div", { class: "db" }, body), foot && h("div", { class: "df" }, foot));
  d.addEventListener("close", () => { d.remove(); onclose && onclose(); });
  d.addEventListener("mousedown", e => { if (e.target === d) leave(); });
  d.addEventListener("cancel", e => { if (e.target === d) { e.preventDefault(); leave(); } });
  document.body.append(d);
  d.showModal();
  return d;
}
const setRow = (label, hint, ...ctl) => h("div", { class: "set" }, h("div", {}, T(label), hint && h("small", {}, T(hint))), h("div", { class: "ctl" }, ctl));
const choice = (options, value, onchange, label) => {
  const s = h("select", { "aria-label": T(label), onchange: e => onchange(e.target.value) }, options.map(([v, t]) => h("option", { value: v }, T(t))));
  s.value = value ?? "";
  return s;
};

/** 询问保存位置。选好后返回 true；关掉弹窗返回 false。 */
function askOutput() {
  return new Promise(resolve => {
    let ok = false;
    const choose = async changes => { await saveSettings(changes); ok = true; d.close(); };
    const card = (ic, title, text, fn) => h("button", { class: "pick", onclick: () => quiet(fn()) }, icon(ic), h("span", {}, h("b", {}, T(title)), h("span", { class: "mute" }, T(text))));
    const d = dialog("转换好的文件保存到哪里？", [
      h("p", { class: "mute" }, T("选好后会一直沿用，直到你自己更改。原文件不会被覆盖。")),
      card("rows", "原文件旁边", "和原文件放在同一个文件夹", () => choose({ output_mode: "beside" })),
      card("folder", "固定的文件夹", "选择一个文件夹，结果都放在那里", async () => {
        const dir = await call("pick_folder");
        if (dir) await choose({ output_mode: "folder", output_dir: dir });
      })], null, () => resolve(ok));
  });
}

const TIMES = [["start", "开始时间", "例如 0:30，留空表示从头开始", "text"], ["end", "结束时间", "例如 1:45，留空表示到结尾", "text"]];
const sel = (key, label, options, hint) => [key, label, hint, "select", options];
function fieldsFor(it) {
  if (it.kind !== "convert") return [];
  const c = it.category, t = it.target, f = [];
  const raster = ["png", "jpg", "webp", "avif", "heic", "gif", "bmp", "tiff", "tga", "jp2", "pdf"];
  const height = sel("height", "画面高度", [["", "保持原样"], ...[2160, 1440, 1080, 720, 480, 360, 240].map(n => [n, n + "p"])], "只会缩小，不会放大");
  const fps = sel("fps", "帧率", [["", "保持原样"], ...[60, 30, 25, 24, 15, 10].map(n => [n, n + " fps"])]);
  const mb = (hint = "填写后会自动调整画质") => ["target_mb", "目标大小（MB）", hint, "number", 0.01];
  if (c === "image" && t !== "txt") f.push(["tone", "颜色和效果", "", "tone"]); // 放在最前面，打开就能看到
  if (c === "image" && !["mp4", "webm", "txt"].includes(t)) {
    if (["jpg", "webp", "avif", "heic"].includes(t)) f.push(["quality", "图片质量", "数字越大越清晰，文件也越大", "range", [1, 100, 88]], mb());
    if (raster.includes(t)) f.push(["max_side", "最长边（像素）", "超过时等比缩小", "number", 1]);
    if (["jpg", "bmp", "pdf"].includes(t)) f.push(["background", "透明部分的底色", "", "color"]);
    if (["jpg", "webp", "avif", "heic", "tiff"].includes(t)) f.push(["strip_metadata", "清除照片信息", "去掉拍摄地点、时间、相机型号", "check"]);
  } else if (c === "image" && t !== "txt") {
    f.push(height);
  } else if (c === "video" || c === "audio") {
    const audio = ["mp3", "wav", "flac", "m4a", "ogg", "opus", "aac", "wma", "aiff", "ac3"].includes(t);
    if (audio) {
      if (!["wav", "flac", "aiff"].includes(t)) f.push(sel("audio_kbps", "音质", [["", "标准（192 kbps）"], [320, "最高（320 kbps）"], [256, "高（256 kbps）"], [128, "较小（128 kbps）"], [64, "最小（64 kbps）"]]), mb("填写后会自动调整音质"));
      if (t !== "opus") f.push(sel("sample_rate", "采样率", [["", "保持原样"], [48000, "48000 Hz"], [44100, "44100 Hz"], [22050, "22050 Hz"], [16000, "16000 Hz"]]));
      f.push(["mono", "单声道", "适合语音，文件更小", "check"]);
    } else if (t === "gif") f.push(sel("height", "画面高度", [["", "360p"], ...[720, 480, 240, 160].map(n => [n, n + "p"])]), sel("fps", "帧率", [["", "12 fps"], ...[25, 20, 15, 8].map(n => [n, n + " fps"])]));
    else f.push(sel("quality", "画质", [["", "标准"], ["high", "高（文件更大）"], ["small", "较低（文件更小）"]]), height, fps, mb(), ["mute", "去掉声音", "", "check"]);
    f.push(...TIMES);
  } else if (c === "pdf" || c === "slides") {
    const img = ["png", "jpg", "webp", "tiff"].includes(t);
    if (img) f.push(sel("dpi", "清晰度", [["", "标准（150 dpi）"], [72, "较低（72 dpi）"], [300, "高（300 dpi）"], [600, "最高（600 dpi）"]]));
    if (img || t === "txt") f.push(["pages", "页码范围", "例如 1-3, 5，留空表示全部", "text"]);
    if (t === "txt" && c === "pdf") f.push(["ocr", "识别扫描件里的文字", "适合没有文字的扫描 PDF", "check"]);
  }
  return f;
}
function optionsDialog(it) {
  const inputs = {};
  const rows = fieldsFor(it).map(([key, label, hint, type, extra]) => {
    const v = it.opts[key];
    let el, extraEl = null;
    if (type === "tone") {
      const state = { tone: { ...v }, fx: fxCopy(it.opts.fx) }, box = imageLook(it.src, state);
      inputs.tone = [state, "tone"]; inputs.fx = [state, "fx"];
      return box;
    }
    if (type === "select") el = choice(extra, v ?? "", () => {}, label);
    else if (type === "check") el = h("input", { type: "checkbox", class: "switch", checked: !!v, "aria-label": T(label) });
    else if (type === "color") el = h("input", { type: "color", value: v || "#ffffff", "aria-label": T(label) });
    else if (type === "range") {
      const out = h("span", { class: "num", style: "width:2.2em;text-align:right" }, String(v ?? extra[2]));
      el = h("input", { type: "range", min: extra[0], max: extra[1], "aria-label": T(label), oninput: () => { out.textContent = el.value; } });
      el.value = v ?? extra[2]; el.dataset.default = extra[2]; extraEl = out;
    } else el = h("input", { type, value: v ?? "", "aria-label": T(label), min: type === "number" ? extra : null, step: type === "number" ? "any" : null, placeholder: T("不限") });
    if (type === "text") el.placeholder = "";
    inputs[key] = [el, type];
    return setRow(label, hint, el, extraEl);
  });
  const read = () => {
    const o = {};
    for (const [k, [el, type]] of Object.entries(inputs)) {
      if (type === "tone") { const t = toneOption(el.tone); if (t) o[k] = t; }
      else if (type === "fx") { const t = fxOption(el.fx); if (t) o[k] = t; }
      else if (type === "check") { if (el.checked) o[k] = true; }
      else if (type === "range") { if (el.value !== el.dataset.default) o[k] = +el.value; }
      else if (type === "color") { if (el.value !== "#ffffff") o[k] = el.value; }
      else if (el.value.trim() !== "") o[k] = /^\d+(\.\d+)?$/.test(el.value.trim()) && k !== "pages" ? +el.value : el.value.trim();
    }
    return o;
  };
  const peers = ready(current()).filter(i => i.id !== it.id && i.kind === "convert" && i.category === it.category && i.target === it.target);
  // 这个窗口里没有的设置（例如视频的裁切、字幕）要原样保留
  const others = i => Object.fromEntries(Object.entries(i.opts).filter(([k]) => !(k in inputs)));
  const set = (items, values) => quiet(Promise.all(items.map(i => call("edit", [i.id], null, { ...others(i), ...values }))).then(() => d.close()));
  const d = dialog(`调整参数：${T(B.categoryNames[it.category])} → ${it.target.toUpperCase()}`, rows, [
    btn("恢复默认", () => set([it], {})), h("span", { class: "grow" }),
    peers.length > 0 && btn(`应用到同类 ${peers.length + 1} 个文件`, () => set([it, ...peers], read())),
    btn("应用", () => set([it], read()), "pri")]);
}

async function pdfDialog(preset) {
  let mode = "merge", split = "each";
  const P = { files: [] }, body = h("div");
  const lang = await call("ocr_languages").catch(() => []);
  const nameIn = h("input", { type: "text", style: "width:200px", "aria-label": T("合并后的文件名"), placeholder: T("自动命名") });
  const pagesIn = h("input", { type: "text", style: "width:200px", "aria-label": T("页码") });
  const everyIn = h("input", { type: "number", min: 1, value: 2, "aria-label": T("每份页数") });
  const langSel = choice([["auto", "自动"], ...lang.map(l => [l.tag, l.name])], S.settings.ocr_language, () => {}, "识别语言");
  const add = paths => { for (const p of paths) if (!P.files.includes(p)) P.files.push(p); draw(); };
  const move = (i, by) => { const [f] = P.files.splice(i, 1); P.files.splice(i + by, 0, f); draw(); };
  const go = h("button", { class: "btn pri", onclick: () => quiet(run()) });
  function draw() {
    fill(body,
      h("div", { class: "seg" }, [["merge", "合并"], ["split", "拆分"], ["ocr", "文字识别"]].map(([v, t]) =>
        h("button", { "aria-pressed": String(mode === v), onclick: () => { mode = v; draw(); } }, T(t)))),
      h("p", { class: "note", style: "margin-top:10px" }, T({ merge: "按下面的顺序合并成一个 PDF，可以混合 PDF 和图片。", split: "把一个 PDF 拆成多个，或只取出需要的几页。",
        ocr: "识别扫描件或图片里的文字，保存为 TXT。在本机完成，不会上传。" }[mode])),
      h("div", { class: "plist", "data-drop": "" }, P.files.length ? P.files.map((f, i) => h("div", { class: "chip" },
        h("span", { class: "grow clip", title: f }, folderName(f)),
        mode === "merge" && i > 0 && iconBtn("arrowu", "上移", () => move(i, -1)),
        iconBtn("x", "移除", () => { P.files.splice(i, 1); draw(); })))
        : h("button", { class: "blank", onclick: pick }, T("把文件拖到这里，或点击选择"))),
      P.files.length ? btn("添加文件", pick, "", "plus") : "",
      mode === "merge" ? setRow("文件名", "", nameIn)
        : mode === "ocr" ? setRow("识别语言", "列出的是 Windows 已安装的语言", langSel)
        : [setRow("拆分方式", "", choice([["each", "每页一个文件"], ["every", "每几页一个文件"], ["ranges", "按范围拆分"], ["extract", "取出指定页面"]], split, v => { split = v; draw(); }, "拆分方式")),
          split === "every" && setRow("每份页数", "", everyIn),
          split === "ranges" && setRow("页码范围", "用分号分开每一份，例如 1-3; 4-8", pagesIn),
          split === "extract" && setRow("页码", "例如 1-3, 5", pagesIn)]);
    go.textContent = T({ merge: "合并", split: "拆分", ocr: "开始识别" }[mode]);
    go.disabled = P.files.length < (mode === "merge" ? 2 : 1);
  }
  const pick = () => quiet(call("pick_files", "pdf").then(add));
  async function run() {
    if (!S.settings.output_mode && !(await askOutput())) return;
    const opts = mode === "ocr" ? { ocr_language: langSel.value } : mode === "split" ? { mode: split, ...(split === "every" ? { every: +everyIn.value } : split === "each" ? {} : { pages: pagesIn.value }) } : {};
    if (mode === "split" && (split === "ranges" || split === "extract") && !pagesIn.value.trim()) return toast("请填写页码。");
    if (mode === "ocr" && langSel.value !== S.settings.ocr_language) await saveSettings({ ocr_language: langSel.value });
    await call("tool_job", await ensureSession(), mode, P.files, opts, nameIn.value);
    d.close();
  }
  draw();
  const d = dialog("PDF 工具", body, go, () => { dropTarget = null; });
  dropTarget = add;
  if (Array.isArray(preset)) add(preset);
}

function watchDialog() {
  let folder = null;
  const body = h("div");
  const target = formatSelect(B.watchTargets, "mp4", () => {}, "目标格式");
  const update = p => quiet(p.then(s => { S.settings = s; draw(); render(); }));
  function draw() {
    const rules = S.settings.watch;
    fill(body,
      h("p", { class: "mute" }, T("新放进文件夹的文件会自动转换，结果放在其中的「已转换」文件夹里。需要保持本应用打开。")),
      rules.map(r => h("div", { class: "set" }, h("div", { class: "grow" }, h("div", { class: "clip", title: r.folder }, r.folder), h("small", {}, T("转为 ") + r.target.toUpperCase())),
        h("div", { class: "ctl" }, h("input", { type: "checkbox", class: "switch", checked: r.enabled, "aria-label": T("启用"), onchange: e => update(call("watch_update", r.id, e.target.checked)) }),
          iconBtn("trash", "删除规则", () => update(call("watch_remove", r.id)))))),
      h("div", { class: "set" }, h("button", { class: "btn grow", style: "justify-content:flex-start", onclick: () => quiet(call("pick_folder").then(p => { if (p) { folder = p; draw(); } })) },
        icon("folder"), h("span", { class: "clip" }, folder || T("选择文件夹"))), h("div", { class: "ctl" }, target,
        h("button", { class: "btn pri", disabled: !folder, onclick: () => { const f = folder; folder = null; update(call("watch_add", f, target.value)); } }, T("添加")))));
  }
  draw();
  dialog("自动转换文件夹", body);
}

let settingsBody = null;
function settingsDialog() {
  settingsBody = h("div");
  drawSettings();
  dialog("设置", settingsBody, null, () => { settingsBody = null; });
}
function drawSettings() {
  if (!settingsBody) return;
  const c = S.settings, save = k => v => quiet(saveSettings({ [k]: v }));
  fill(settingsBody,
    setRow("界面布局", "", choice([["desktop", "桌面布局"], ["list", "列表布局"]], c.layout, save("layout"), "界面布局")),
    setRow("外观", "", choice([["system", "跟随系统"], ["light", "浅色"], ["dark", "深色"]], c.theme, save("theme"), "外观")),
    h("div", { class: "set" }, h("div", {}, T("语言")), h("div", { class: "ctl" }, (() => {
      const s = h("select", { "aria-label": T("语言"), onchange: e => save("language")(e.target.value) },
        h("option", { value: "auto" }, T("跟随系统")), h("option", { value: "zh-CN" }, "简体中文"), h("option", { value: "zh-TW" }, "繁體中文"));
      s.value = c.language; return s; })())),
    h("div", { class: "set" }, h("div", {}, T("保存位置"), h("small", { class: "clip", title: c.output_dir }, c.output_mode === "folder" ? c.output_dir : T(c.output_mode ? "原文件旁边" : "第一次转换时询问"))),
      h("div", { class: "ctl" }, btn("更改", () => askOutput()))),
    setRow("右键菜单", "在资源管理器里右键点击文件，直接选择「转换为」", h("input", { type: "checkbox", class: "switch", checked: c.context_menu, "aria-label": T("右键菜单"),
      onchange: e => quiet(call("set_context_menu", e.target.checked).then(s => { S.settings = s; drawSettings(); })) })),
    setRow("使用已装的 Office 或 WPS", B.office.length ? `已找到 ${B.office.join("、")}，会优先使用，通常不用下载 LibreOffice` : "这台电脑上没有找到，会使用 LibreOffice",
      h("input", { type: "checkbox", class: "switch", checked: c.use_office, disabled: !B.office.length, "aria-label": T("使用已装的 Office 或 WPS"), onchange: e => save("use_office")(e.target.checked) })),
    S.tools.map(t => h("div", { class: "set" }, h("div", {}, t.name, h("small", {}, T(t.purpose))),
      h("div", { class: "ctl mute" }, t.path ? T("已安装") : S.installing[t.id] ? T("正在下载") : btn(`下载（${size(t.size)}）`, () => quiet(call("install_tools", [t.id])))))),
    setRow("自动检查更新", "每天最多一次，只查版本号；下载前会先问你", h("input", { type: "checkbox", class: "switch", checked: c.auto_update, "aria-label": T("自动检查更新"),
      onchange: e => save("auto_update")(e.target.checked) })),
    h("div", { class: "set" }, h("div", {}, T("版本"), h("small", { class: "num" }, B.version)), h("div", { class: "ctl" }, h("button", { class: "btn", onclick: e => quiet(checkUpdate(e.currentTarget)) }, T("检查更新")))),
    h("p", { class: "note", style: "padding-top:12px" }, T(`所有转换都在本机完成，文件不会上传。`)));
}
async function checkUpdate(button) {
  button.disabled = true;
  button.textContent = T("正在检查…");
  try {
    if (await call("check_update")) document.querySelector("dialog[open]")?.close();
    else toast("已经是最新版本。");
  } finally {
    button.disabled = false;
    button.textContent = T("检查更新");
  }
}
async function saveSettings(changes) {
  const r = await call("save_settings", changes);
  S.settings = r.settings; S.lang = r.lang;
  applyTheme(); render(); drawSettings();
}

// ---------- 渲染 ----------
const darkQuery = matchMedia("(prefers-color-scheme: dark)");
function applyTheme() {
  const t = S.settings.theme;
  document.documentElement.dataset.theme = t === "system" ? (darkQuery.matches ? "dark" : "light") : t;
  document.documentElement.lang = S.lang;
  document.title = T("格式转换器");
}
darkQuery.addEventListener("change", applyTheme);

function render() {
  if (!S.ready) return;
  const app = document.getElementById("app"), keep = [".flow", ".table", ".files", ".hist"].map(q => [q, app.querySelector(q)?.scrollTop]);
  const flow = app.querySelector(".flow"), atEnd = !flow || flow.scrollHeight - flow.scrollTop - flow.clientHeight < 60;
  const count = app.querySelectorAll(".step").length;
  app.replaceChildren(S.settings.layout === "list" ? listView() : desktopView());
  for (const [q, top] of keep) { const el = app.querySelector(q); if (el && top) el.scrollTop = top; }
  const now = app.querySelector(".flow");
  if (now && atEnd && app.querySelectorAll(".step").length !== count) now.scrollTop = now.scrollHeight;
}
/* 重画会换掉按钮和下拉框。鼠标按着或下拉框展开时先等一等，否则点击会丢失、菜单会自己关掉。 */
let queued = false, pressed = 0, picking = 0, releasing = 0; // pressed 和 picking 是最晚等到的时刻
const busyHands = () => Date.now() < pressed || (Date.now() < picking && document.activeElement?.tagName === "SELECT");
function renderSoon() {
  if (queued) return;
  queued = true;
  const go = () => { if (busyHands()) return setTimeout(go, 60); queued = false; render(); };
  requestAnimationFrame(go);
}
addEventListener("pointerdown", e => {
  clearTimeout(releasing); // 上一次松开的延迟清除不能影响这一次
  pressed = Date.now() + 10000;
  picking = e.target.closest?.("select") ? Date.now() + 15000 : 0;
}, true);
const release = () => { releasing = setTimeout(() => { pressed = 0; }); }; // 等 click 事件处理完
addEventListener("pointerup", release, true);
addEventListener("pointercancel", release, true);
addEventListener("change", () => { picking = 0; }, true);

function setBar(box, fraction, text) {
  const bar = box.querySelector(".bar"), label = box.querySelector(".num");
  bar.classList.toggle("wait", !fraction);
  bar.setAttribute("aria-valuenow", Math.round(fraction * 100));
  bar.firstChild.style.width = `${fraction * 100}%`;
  if (label && label.textContent !== text) label.textContent = text;
}
function patchItem(old, it) {
  // 只有进度变化时，只改数字和进度条，不换掉旁边的按钮
  const el = old && old.status === it.status && it.status === "running" && document.querySelector(`[data-item="${it.id}"]`);
  if (el && el.querySelector(".bar")) return setBar(el.querySelector(".res, .state"), it.progress || 0, it.progress ? `${Math.round(it.progress * 100)}%` : T("处理中"));
  renderSoon();
}

// ---------- 事件 ----------
let dropTarget = null;
const handlers = {
  session(s) { if (!S.sessions.some(x => x.id === s.id)) S.sessions.unshift(s); },
  session_title({ id, title }) { const s = S.sessions.find(x => x.id === id); if (s) { s.title = title; renderSoon(); } },
  session_deleted({ id }) { S.sessions = S.sessions.filter(x => x.id !== id); if (S.active === id) S.active = null; renderSoon(); },
  items({ id, items }) { const s = S.sessions.find(x => x.id === id); if (s) { s.items = items; renderSoon(); } },
  item({ id, item }) {
    const s = S.sessions.find(x => x.id === id), i = s ? s.items.findIndex(x => x.id === item.id) : -1;
    if (i < 0) return;
    const old = s.items[i];
    item = s.items[i] = { ...old, ...item };
    if (id === S.active) patchItem(old, item);
    else if (old.status === "need_tool" || item.status === "need_tool") renderSoon();
  },
  tool({ id, state, done, total, message, tools }) {
    if (state === "downloading" || state === "unpacking") S.installing[id] = { state, done, total };
    else {
      delete S.installing[id];
      S.tools = tools;
      const name = tools.find(t => t.id === id).name;
      if (state === "ready") toast(`${name} 已安装`);
      if (state === "error") toast(`${name} 下载失败：${message}`);
      const next = S.afterTool[id];
      delete S.afterTool[id];
      if (state === "ready" && next) next();
    }
    const card = document.querySelector(`[data-tool="${id}"]`);
    if (state === "downloading" && card && card.dataset.state === state) {
      card.querySelector(".mute").textContent = `${size(done)} / ${size(total)}`;
      card.querySelector(".bar").firstChild.style.width = `${total ? done / total * 100 : 0}%`;
    } else { renderSoon(); drawSettings(); }
  },
  update(u) {
    const old = S.update;
    S.update = u;
    if (u.error) toast(u.error);
    const card = document.querySelector('[data-tool="update"]');
    if (old?.state === "downloading" && u.state === "downloading" && card) {
      card.querySelector(".mute").textContent = `${size(u.done)} / ${size(u.total)}`;
      card.querySelector(".bar").firstChild.style.width = `${u.total ? u.done / u.total * 100 : 0}%`;
    } else renderSoon();
  },
  preview(e) { editors.get(e.id)?.(e); },
  dropped({ paths }) { dropTarget ? dropTarget(paths) : quiet(addPaths(paths)); },
  async external({ paths, to }) {
    const r = await call("add_external", paths, to);
    S.active = r.session;
    render();
    warnSkipped(r.skipped);
    await startItems(r.start);
  },
};
window.__events = batch => { for (const [kind, data] of batch) quiet(Promise.resolve(handlers[kind](data))); };

let dragDepth = 0;
const mark = on => document.querySelectorAll("[data-drop]").forEach(el => el.classList.toggle("drag", on));
addEventListener("dragenter", e => { e.preventDefault(); dragDepth++; mark(true); });
addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; mark(false); } });
addEventListener("dragover", e => e.preventDefault());
addEventListener("drop", e => { e.preventDefault(); dragDepth = 0; mark(false); });
addEventListener("click", () => { if (S.menu) { S.menu = false; render(); } });
addEventListener("keydown", e => {
  if (!e.ctrlKey || document.querySelector("dialog[open]")) return;
  const act = { o: pickFiles, n: newSession, Enter: startAll, ",": settingsDialog }[e.key];
  if (act) { e.preventDefault(); act(); }
});

async function boot() {
  if (S.ready) return;
  B = await call("boot");
  Object.assign(S, { settings: B.settings, lang: B.lang, sessions: B.sessions, tools: B.tools, ready: true });
  applyTheme();
  render();
}
if (window.pywebview?.api?.boot) quiet(boot());
else addEventListener("pywebviewready", () => quiet(boot()));
