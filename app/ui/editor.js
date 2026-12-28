"use strict";
/* 视频编辑器：预览 + 时间条，以及合并多个视频。依赖 app.js 里的工具函数。 */

const EDIT_KEYS = ["start", "end", "mute", "rotate", "flip_h", "flip_v", "crop", "speed", "volume"];
const editors = new Map(); // 预览编号 → 处理预览事件的函数
const isVideo = path => { const t = B.targets[extOf(path)] || []; return t.includes("mp4") && t.includes("mp3"); };
const edited = o => EDIT_KEYS.some(k => o && o[k]);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const pad = n => String(n).padStart(2, "0");

/** 秒 → 1:02:03.4 */
function clock(sec) {
  const t = Math.max(0, Math.round(sec * 10)), s = Math.floor(t / 10), hh = Math.floor(s / 3600), mm = Math.floor(s / 60) % 60;
  return `${hh ? `${hh}:${pad(mm)}` : mm}:${pad(s % 60)}.${t % 10}`;
}
function seconds(text) {
  const m = String(text ?? "").trim().replace(/：/g, ":");
  return /^(\d+:){0,2}\d+(\.\d+)?$/.test(m) ? m.split(":").reduce((a, p) => a * 60 + +p, 0) : null;
}

/** 视频功能都需要 FFmpeg。没有时先征求同意，下载好后自动继续。 */
function withFFmpeg(next) {
  const t = S.tools.find(x => x.id === "ffmpeg");
  if (t.path) return next();
  const d = dialog("视频编辑", [h("p", {}, T(`需要先下载 ${t.name}（${size(t.size)}，安装后占用 ${size(t.disk)}）`)),
    h("p", { class: "mute" }, T("免费工具，只需下载一次。下载好后会自动打开编辑器。"))], [
    btn("取消", () => d.close()), btn("下载并继续", () => { d.close(); S.afterTool.ffmpeg = next; quiet(call("install_tools", ["ffmpeg"])); }, "pri")]);
}

function videoDialog() {
  const card = (ic, title, text, fn) => h("button", { class: "pick", onclick: () => { d.close(); withFFmpeg(fn); } }, icon(ic),
    h("span", {}, h("b", {}, T(title)), h("span", { class: "mute" }, T(text))));
  const d = dialog("视频编辑", [
    card("cut", "编辑一个视频", "截取片段、裁切画面、旋转、变速、调音量", () => quiet(pickAndEdit())),
    card("film", "合并多个视频", "按顺序接成一个，每一段都可以先单独编辑", () => mergeVideos([]))]);
}
async function pickAndEdit() {
  const path = (await call("pick_files", "video"))[0];
  if (!path) return;
  if (!isVideo(path)) return toast("请选择视频文件。");
  const sid = await ensureSession();
  const { ids } = await call("add", sid, [path]);
  const found = () => { const s = S.sessions.find(x => x.id === sid); return s && s.items.find(i => (ids.length ? i.id === ids[0] : i.src === path && i.status === "ready")); };
  for (let i = 0; i < 40 && !found(); i++) await new Promise(r => setTimeout(r, 50));
  if (found()) editItem(found(), "mp4");
}
/** 编辑列表里的一个视频：可以只保存设置，也可以直接导出。 */
function editItem(it, target = it.target) {
  withFFmpeg(() => quiet(openEditor({
    path: it.src, edit: it.opts, target, targets: targetsOf(it),
    async done(edit, target, go) {
      const rest = Object.fromEntries(Object.entries(it.opts).filter(([k]) => !EDIT_KEYS.includes(k)));
      await call("edit", [it.id], target, { ...(target === it.target ? rest : {}), ...edit });
      if (go) await startItems([it.id]);
    },
  })));
}

// ---------- 编辑器 ----------
const RATIOS = [["", "不裁切"], ["free", "自由"], ["16:9", "16:9"], ["9:16", "9:16"], ["1:1", "1:1"], ["4:3", "4:3"], ["3:4", "3:4"]];
const SPEEDS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4];

async function openEditor({ path, edit, target, targets, done }) {
  const info = await call("video_open", path);
  if (info.needs) return withFFmpeg(() => {});
  const D = info.duration, GAP = Math.min(0.1, D / 4);
  const E = {
    start: clamp(seconds(edit.start) ?? 0, 0, D - GAP), end: clamp(seconds(edit.end) ?? D, GAP, D), rotate: edit.rotate || 0,
    fh: !!edit.flip_h, fv: !!edit.flip_v, crop: edit.crop ? [...edit.crop] : null, ratio: edit.crop ? "free" : "",
    speed: edit.speed || 1, volume: edit.mute ? 0 : edit.volume || 100,
  };
  let at = E.start, playing = false, video = null, closed = false;

  // ----- 画面 -----
  const still = h("img", { class: "ed-media", alt: "" }), frame = h("div", { class: "ed-frame" }, still), note = h("div", { class: "ed-note", hidden: true });
  const cropBox = h("div", { class: "ed-crop" }, ["nw", "n", "ne", "e", "se", "s", "sw", "w"].map(k => h("i", { "data-h": k })));
  frame.append(cropBox);
  const stage = h("div", { class: "ed-stage" }, frame, note);
  const turned = () => E.rotate % 180 !== 0;
  const shown = () => (turned() ? [info.height, info.width] : [info.width, info.height]);

  /** 裁切后的 [x, y, 宽, 高]，单位是像素，都是偶数（视频编码的要求）。 */
  function pixels() {
    const [w, ht] = shown().map(v => Math.floor(v / 2) * 2), even = v => Math.round(v / 2) * 2;
    if (!E.crop) return [0, 0, w, ht];
    const cw = clamp(even(E.crop[2] * w), 16, w), ch = clamp(even(E.crop[3] * ht), 16, ht);
    return [clamp(even(E.crop[0] * w), 0, w - cw), clamp(even(E.crop[1] * ht), 0, ht - ch), cw, ch];
  }
  function layout() {
    const [w, ht] = shown(), k = Math.max(0.01, Math.min((stage.clientWidth - 24) / w, (stage.clientHeight - 24) / ht)) // 留边，边缘的拖动点才抓得住;
    frame.style.width = `${w * k}px`; frame.style.height = `${ht * k}px`;
    for (const el of [still, video]) if (el) {
      el.style.width = `${info.width * k}px`; el.style.height = `${info.height * k}px`;
      el.style.transform = `translate(-50%,-50%) scale(${E.fh ? -1 : 1},${E.fv ? -1 : 1}) rotate(${E.rotate}deg)`;
    }
    cropBox.hidden = !E.crop;
    if (E.crop) {
      const [x, y, cw, ch] = E.crop;
      Object.assign(cropBox.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${cw * 100}%`, height: `${ch * 100}%` });
    }
    const [, , ow, oh] = pixels();
    result.textContent = `${ow} × ${oh} · ${clock((E.end - E.start) / E.speed)}`;
  }

  // ----- 播放 -----
  let asked = null, asking = false;
  async function showStill(t) { // 不能播放时取静态画面；拖动过快时只取最后一次
    asked = t;
    if (asking || video) return;
    asking = true;
    while (asked != null && !closed && !video) {
      const want = asked;
      asked = null;
      try { still.src = await call("video_frame", info.id, want); } catch { break; }
    }
    asking = false;
  }
  function useVideo(url) {
    const v = h("video", { class: "ed-media", src: url, preload: "auto", playsInline: true });
    v.addEventListener("loadeddata", () => {
      if (closed) return;
      if (!v.videoWidth) return fallback();
      video = v;
      frame.insertBefore(v, cropBox);
      still.remove();
      note.hidden = true;
      playBtn.disabled = false;
      sound(); seek(at); layout();
    }, { once: true });
    v.addEventListener("error", () => { if (!video) fallback(); }, { once: true });
  }
  let fell = false;
  function fallback() {
    if (fell || closed) return;
    fell = true;
    note.hidden = false;
    note.textContent = T("正在准备预览，可以先编辑…");
    showStill(at);
    quiet(call("video_proxy", info.id));
  }
  function sound() { if (video) { video.playbackRate = E.speed; video.volume = Math.min(1, E.volume / 100); video.muted = E.volume === 0; } }
  function seek(t) {
    at = clamp(t, 0, D);
    if (video) video.currentTime = Math.min(at, D - 0.03); else showStill(at);
    drawHead();
  }
  function play(on) {
    if (!video) return;
    playing = on;
    if (on) { if (at < E.start || at >= E.end - 0.05) seek(E.start); video.play().catch(() => play(false)); tick(); } else video.pause();
    playBtn.replaceChildren(icon(on ? "pause" : "play"));
    playBtn.setAttribute("aria-label", T(on ? "暂停" : "播放"));
  }
  function tick() {
    if (!playing || closed) return;
    at = video.currentTime;
    if (at >= E.end || video.ended) { play(false); seek(E.start); return; }
    drawHead();
    requestAnimationFrame(tick);
  }

  // ----- 时间条 -----
  const COUNT = 14, thumbs = Array.from({ length: COUNT }, () => h("img", { alt: "", draggable: false }));
  const left = h("div", { class: "ed-dim" }), right = h("div", { class: "ed-dim r" }), range = h("div", { class: "ed-range" });
  const hs = h("button", { class: "ed-h", "aria-label": T("开始位置"), role: "slider" }), he = h("button", { class: "ed-h r", "aria-label": T("结束位置"), role: "slider" });
  const head = h("div", { class: "ed-head" });
  const track = h("div", { class: "ed-track" }, h("div", { class: "ed-strip" }, thumbs), left, right, range, hs, he, head);
  const startIn = h("input", { type: "text", "aria-label": T("开始时间") }), endIn = h("input", { type: "text", "aria-label": T("结束时间") });
  const now = h("span", { class: "num mute" });
  function drawHead() { head.style.left = `${at / D * 100}%`; now.textContent = `${clock(at)} / ${clock(D)}`; }
  function drawRange() {
    const a = E.start / D * 100, b = E.end / D * 100;
    left.style.width = `${a}%`; right.style.width = `${100 - b}%`;
    range.style.left = `${a}%`; range.style.width = `${b - a}%`;
    hs.style.left = `${a}%`; he.style.left = `${b}%`;
    for (const [el, v] of [[hs, E.start], [he, E.end]]) { el.setAttribute("aria-valuenow", v.toFixed(1)); el.setAttribute("aria-valuetext", clock(v)); el.setAttribute("aria-valuemax", D.toFixed(1)); }
    if (document.activeElement !== startIn) startIn.value = clock(E.start);
    if (document.activeElement !== endIn) endIn.value = clock(E.end);
    layout();
  }
  function setStart(t) { E.start = clamp(t, 0, E.end - GAP); drawRange(); }
  function setEnd(t) { E.end = clamp(t, E.start + GAP, D); drawRange(); }
  /** 按住拖动，松开结束。move 收到的是相对元素左上角的位置。 */
  function drag(el, box, move) {
    el.addEventListener("pointerdown", e => {
      if (e.button) return;
      e.preventDefault(); e.stopPropagation();
      el.setPointerCapture(e.pointerId);
      const go = ev => { const r = box.getBoundingClientRect(); move((ev.clientX - r.left) / r.width, (ev.clientY - r.top) / r.height, ev, e); };
      const end = () => { el.removeEventListener("pointermove", go); move(null); };
      el.addEventListener("pointermove", go);
      el.addEventListener("pointerup", end, { once: true });
      el.addEventListener("pointercancel", end, { once: true });
      go(e);
    });
  }
  drag(track, track, x => { if (x != null) { play(false); seek(x * D); } });
  drag(hs, track, x => { if (x != null) { play(false); setStart(x * D); seek(E.start); } });
  drag(he, track, x => { if (x != null) { play(false); setEnd(x * D); seek(E.end); } });
  const nudge = (get, set) => e => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (by) { e.preventDefault(); e.stopPropagation(); set(get() + by * (e.shiftKey ? 1 : 0.1)); seek(get()); }
  };
  hs.addEventListener("keydown", nudge(() => E.start, setStart));
  he.addEventListener("keydown", nudge(() => E.end, setEnd));
  const typed = (el, set, get) => el.addEventListener("change", () => {
    const v = seconds(el.value);
    if (v == null) toast("时间格式不正确，例如 1:30");
    else { set(v); seek(get()); }
    el.blur(); drawRange();
  });
  typed(startIn, setStart, () => E.start); typed(endIn, setEnd, () => E.end);

  // ----- 裁切 -----
  /** 画面比例换算成裁切框的宽高比（按整个画面的比例计算）。 */
  const lock = () => { if (!E.ratio || E.ratio === "free") return 0; const [a, b] = E.ratio.split(":"), [w, ht] = shown(); return a / b * ht / w; };
  function setRatio(v) {
    E.ratio = v;
    if (!v) E.crop = null;
    else if (v === "free") E.crop ||= [0.1, 0.1, 0.8, 0.8];
    else { const r = lock(), w = Math.min(1, r), ht = w / r; E.crop = [(1 - w) / 2, (1 - ht) / 2, w, ht]; }
    layout();
  }
  const MIN = 0.05;
  let from = null;
  const beginCrop = (x, y) => { from ||= { x, y, crop: [...E.crop] }; return from; };
  drag(cropBox, frame, (x, y) => {
    if (x == null) return void (from = null);
    const f = beginCrop(x, y), [cx, cy, w, ht] = f.crop;
    E.crop = [clamp(cx + x - f.x, 0, 1 - w), clamp(cy + y - f.y, 0, 1 - ht), w, ht];
    layout();
  });
  for (const handle of cropBox.children) drag(handle, frame, (x, y) => {
    if (x == null) return void (from = null);
    const f = beginCrop(x, y), k = handle.dataset.h, [cx, cy, w0, h0] = f.crop, r = lock();
    let l = cx, t = cy, rgt = cx + w0, b = cy + h0;
    if (k.includes("w")) l = clamp(x, 0, rgt - MIN); if (k.includes("e")) rgt = clamp(x, l + MIN, 1);
    if (k.includes("n")) t = clamp(y, 0, b - MIN); if (k.includes("s")) b = clamp(y, t + MIN, 1);
    if (r) { // 锁定比例：以没有拖动的一侧为准
      let w = k === "n" || k === "s" ? (b - t) * r : rgt - l;
      const roomW = k.includes("w") ? cx + w0 : 1 - cx, roomH = k.includes("n") ? cy + h0 : 1 - cy;
      w = Math.max(MIN, Math.min(w, roomW, roomH * r));
      const ht = w / r;
      if (k.includes("w")) l = rgt - w; else { l = cx; rgt = l + w; }
      if (k.includes("n")) t = b - ht; else { t = cy; b = t + ht; }
      rgt = l + w; b = t + ht;
    }
    E.crop = [l, t, rgt - l, b - t];
    layout();
  });

  // ----- 旋转和翻转：裁切框跟着画面一起转 -----
  function rotate(cw) {
    E.rotate = (E.rotate + (cw ? 90 : 270)) % 360;
    [E.fh, E.fv] = [E.fv, E.fh];
    if (E.crop) { const [x, y, w, ht] = E.crop; E.crop = cw ? [1 - y - ht, x, ht, w] : [y, 1 - x - w, ht, w]; }
    if (E.ratio.includes(":")) { E.ratio = E.ratio.split(":").reverse().join(":"); ratioSel.value = E.ratio; }
    layout();
  }
  function flip(axis) {
    E[axis] = !E[axis];
    if (E.crop) { const [x, y, w, ht] = E.crop; E.crop = axis === "fh" ? [1 - x - w, y, w, ht] : [x, 1 - y - ht, w, ht]; }
    layout();
  }

  // ----- 工具栏 -----
  const result = h("div", { class: "num" });
  const playBtn = h("button", { class: "ed-play", disabled: true, "aria-label": T("播放"), title: T("播放或暂停（空格）"), onclick: () => play(!playing) }, icon("play"));
  const ratioSel = choice(RATIOS, E.ratio, setRatio, "裁切画面");
  const speedSel = choice(SPEEDS.map(v => [v, v === 1 ? "1× 原速" : `${v}×`]), E.speed, v => { E.speed = +v; sound(); layout(); }, "速度");
  const volText = h("span", { class: "num", style: "width:3.2em;text-align:right" }, info.sound ? `${E.volume}%` : T("无声"));
  const vol = h("input", { type: "range", min: 0, max: 200, step: 5, "aria-label": T("音量"), disabled: !info.sound, oninput: () => { E.volume = +vol.value; volText.textContent = `${E.volume}%`; sound(); } });
  vol.value = E.volume;
  const tool = (label, ...ctl) => h("div", { class: "ed-tool" }, h("span", { class: "mute" }, T(label)), h("div", { class: "ed-ctl" }, ctl));
  const format = targets && formatSelect(targets, target, v => { target = v; });
  function collect() {
    const [w, ht] = shown(), [x, y, cw, ch] = pixels(), part = (v, all) => Math.round(v / all * 1e7) / 1e7;
    return {
      start: E.start > 0.04 ? clock(E.start) : null, end: E.end < D - 0.04 ? clock(E.end) : null, rotate: E.rotate || null,
      flip_h: E.fh || null, flip_v: E.fv || null, crop: E.crop && (cw < w - 1 || ch < ht - 1) ? [part(x, w), part(y, ht), part(cw, w), part(ch, ht)] : null,
      speed: E.speed !== 1 ? E.speed : null, mute: info.sound && E.volume === 0 ? true : null, volume: info.sound && E.volume && E.volume !== 100 ? E.volume : null,
    };
  }
  const finish = go => quiet(Promise.resolve(done(collect(), target, go)).then(() => d.close()));
  function reset() {
    Object.assign(E, { start: 0, end: D, rotate: 0, fh: false, fv: false, crop: null, ratio: "", speed: 1, volume: 100 });
    ratioSel.value = ""; speedSel.value = 1; vol.value = 100; volText.textContent = "100%";
    sound(); drawRange(); seek(0);
  }

  const d = dialog("编辑视频", h("div", { class: "ed" },
    h("div", { class: "ed-top" }, stage,
      h("div", { class: "ed-side" },
        tool("方向", iconBtn("ccw", "向左转 90°", () => rotate(false)), iconBtn("cw", "向右转 90°", () => rotate(true)),
          iconBtn("fliph", "左右翻转", () => flip("fh")), iconBtn("flipv", "上下翻转", () => flip("fv"))),
        tool("裁切画面", ratioSel), tool("速度", speedSel), tool("音量", vol, volText),
        h("div", { class: "ed-result" }, h("span", { class: "mute" }, T("成品")), result))),
    h("div", { class: "ed-line" }, playBtn, now, h("span", { class: "grow" }), h("label", {}, h("span", { class: "mute" }, T("从")), startIn), h("label", {}, h("span", { class: "mute" }, T("到")), endIn)),
    track), [
    btn("恢复原样", reset), h("span", { class: "grow" }), format,
    format ? [btn("保存设置", () => finish(false)), btn("导出视频", () => finish(true), "pri")] : btn("完成", () => finish(false), "pri"),
  ], () => { closed = true; play(false); if (video) { video.removeAttribute("src"); video.load(); } editors.delete(info.id); watch.disconnect(); quiet(call("video_close", info.id)); });
  d.classList.add("wide");
  d.addEventListener("keydown", e => {
    if (["INPUT", "SELECT"].includes(e.target.tagName) && e.target.type !== "range") return;
    if (e.key === " " && e.target.tagName !== "BUTTON") { e.preventDefault(); play(!playing); }
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (by && e.target.type !== "range") { e.preventDefault(); play(false); seek(at + by * (e.shiftKey ? 1 : 1 / info.fps)); }
  });
  const watch = new ResizeObserver(layout);
  watch.observe(stage);
  editors.set(info.id, e => {
    if (e.kind === "strip") thumbs[e.index].src = e.data;
    else if (e.error) note.textContent = T("无法播放预览，但仍可以编辑和导出。");
    else if (e.url) useVideo(e.url);
    else if (!video) note.textContent = T(`正在准备预览 ${Math.round(e.progress * 100)}%，可以先编辑`);
  });
  drawRange(); drawHead();
  info.url ? useVideo(info.url) : fallback();
  quiet(call("video_strip", info.id, COUNT));
  return d;
}

// ---------- 合并 ----------
function mergeVideos(paths) {
  const clips = [], body = h("div");
  let canvas = "", target = "mp4";
  const nameIn = h("input", { type: "text", style: "width:200px", "aria-label": T("合并后的文件名"), placeholder: T("自动命名") });
  const go = h("button", { class: "btn pri", onclick: () => quiet(run()) }, T("合并"));
  const add = list => {
    const bad = list.filter(p => !isVideo(p));
    clips.push(...list.filter(isVideo).map(path => ({ path, edit: {} })));
    if (bad.length) toast("只能合并视频，其他文件已跳过。");
    draw();
  };
  const pick = () => quiet(call("pick_files", "video").then(add));
  const move = (i, by) => { const [c] = clips.splice(i, 1); clips.splice(i + by, 0, c); draw(); };
  const change = c => quiet(openEditor({ path: c.path, edit: c.edit, done: e => { c.edit = Object.fromEntries(Object.entries(e).filter(([, v]) => v != null)); draw(); } }));
  function draw() {
    fill(body,
      h("p", { class: "note" }, T("按下面的顺序接成一个视频。画面大小不同时会居中并补黑边。")),
      h("div", { class: "plist", "data-drop": "" }, clips.length ? clips.map((c, i) => h("div", { class: "chip" },
        h("span", { class: "tag num" }, String(i + 1)), h("span", { class: "grow clip", title: c.path }, folderName(c.path)),
        iconBtn("cut", edited(c.edit) ? "已编辑，点击修改" : "编辑这一段", () => change(c), edited(c.edit) ? "on" : ""),
        i > 0 ? iconBtn("arrowu", "上移", () => move(i, -1)) : h("span", { style: "width:32px" }),
        iconBtn("x", "移除", () => { clips.splice(i, 1); draw(); })))
        : h("button", { class: "blank", onclick: pick }, T("把视频拖到这里，或点击选择"))),
      clips.length > 0 && btn("添加视频", pick, "", "plus"),
      setRow("画面大小", "", choice([["", "和第一个视频一样"], ["1080p", "横屏 1920 × 1080"], ["1080v", "竖屏 1080 × 1920"], ["720p", "横屏 1280 × 720"], ["720v", "竖屏 720 × 1280"], ["square", "方形 1080 × 1080"]], canvas, v => { canvas = v; }, "画面大小")),
      setRow("格式", "", formatSelect(["mp4", "mkv", "mov", "webm", "avi", "wmv"], target, v => { target = v; })),
      setRow("文件名", "", nameIn));
    go.disabled = clips.length < 2;
  }
  async function run() {
    if (!S.settings.output_mode && !(await askOutput())) return;
    await call("video_merge", await ensureSession(), clips, target, { canvas }, nameIn.value);
    d.close();
  }
  draw();
  const d = dialog("合并视频", body, go, () => { dropTarget = null; });
  dropTarget = add;
  if (paths.length) add(paths);
}
