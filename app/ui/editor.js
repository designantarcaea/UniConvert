"use strict";
/* 视频编辑器：预览 + 时间条，以及合并多个视频。依赖 app.js 里的工具函数。 */

const EDIT_KEYS = ["start", "end", "mute", "rotate", "flip_h", "flip_v", "crop", "speed", "volume", "subs", "music", "tone"];
const editors = new Map(); // 预览编号 → 处理预览事件的函数
const isVideo = path => { const t = B.targets[extOf(path)] || []; return t.includes("mp4") && t.includes("mp3"); };
const isSubtitle = path => (B.targets[extOf(path)] || []).some(t => t === "srt" || t === "vtt");
const isAudio = path => { const t = B.targets[extOf(path)] || []; return t.includes("wav") && !t.includes("mp4"); };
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
function editItem(it, target) {
  // 没选过格式的 MP4 默认会转成 MKV，但编辑后通常还是想要 MP4
  target ||= !edited(it.opts) && extOf(it.name) === "mp4" && it.target === "mkv" ? "mp4" : it.target;
  withFFmpeg(() => quiet(openEditor({
    path: it.src, edit: it.opts, target, targets: targetsOf(it),
    async done(edit, target, go) {
      const rest = Object.fromEntries(Object.entries(it.opts).filter(([k]) => !EDIT_KEYS.includes(k)));
      await call("edit", [it.id], target, { ...(target === it.target ? rest : {}), ...edit });
      if (go) await startItems([it.id]);
    },
  })));
}

// ---------- 颜色效果：公式与导出时一致（见 engines/color.py），效果的数值由后端提供 ----------
const TONES = [["", "原色"], ["invert", "反色"], ["gray", "黑白"], ["negative", "黑白反色"], ["sepia", "复古"], ["warm", "暖色"], ["cool", "冷色"], ["faded", "褪色"]];
const TONE_SLIDERS = [["brightness", "亮度"], ["contrast", "对比度"], ["saturation", "饱和度"]];
function toneMatrix(t) {
  const L = [0.2126, 0.7152, 0.0722], then = (p, q) => q.map(row => [0, 1, 2, 3].map(c => row[0] * p[0][c] + row[1] * p[1][c] + row[2] * p[2][c] + (c === 3 ? row[3] : 0)));
  const keep = 1 + (t.saturation || 0) / 100, scale = 1 + (t.contrast || 0) / 100, shift = (1 - scale) / 2 + (t.brightness || 0) / 200;
  const m = B.effects[t.effect] || [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]];
  return then(then(m, L.map((_, r) => [...L.map((v, k) => (1 - keep) * v + (k === r ? keep : 0)), 0])), L.map((_, r) => [...L.map((_, k) => (k === r ? scale : 0)), shift]));
}
const toneOption = t => {
  const o = Object.fromEntries(Object.entries(t || {}).filter(([, v]) => v));
  return Object.keys(o).length ? o : null;
};
/** 返回可以直接用在 style.filter 上的值。同一个 id 再次调用会更新已有的滤镜。 */
function toneFilter(id, tone) {
  if (!toneOption(tone)) return "";
  const ns = "http://www.w3.org/2000/svg";
  let m = document.querySelector(`#${id} feColorMatrix`);
  if (!m) {
    const svg = document.createElementNS(ns, "svg"), f = document.createElementNS(ns, "filter");
    svg.setAttribute("class", "tone-defs"); svg.setAttribute("aria-hidden", "true");
    f.id = id; f.setAttribute("color-interpolation-filters", "sRGB");
    for (const [k, v] of [["x", "0"], ["y", "0"], ["width", "100%"], ["height", "100%"]]) f.setAttribute(k, v);
    m = document.createElementNS(ns, "feColorMatrix"); m.setAttribute("type", "matrix");
    f.append(m); svg.append(f); document.body.append(svg);
  }
  m.setAttribute("values", toneMatrix(tone).map(([r, g, b, o]) => `${r} ${g} ${b} 0 ${o}`).join(" ") + " 0 0 0 1 0");
  return `url(#${id})`;
}
/** 效果按钮和三个滑块。state.tone 是当前设置；thumb 是按钮上的小图。 */
function toneControls(state, thumb, changed) {
  const t = state.tone;
  const grid = h("div", { class: "tone-grid", role: "group", "aria-label": T("颜色效果") });
  const draw = () => fill(grid, TONES.map(([key, name]) => h("button", { "aria-pressed": String((t.effect || "") === key), onclick: () => { t.effect = key; draw(); changed(); } },
    h("img", { src: thumb(), alt: "", style: `filter:${toneFilter(`tone-${key || "none"}`, { effect: key }) || "none"}` }), T(name))));
  const reset = [];
  const sliders = TONE_SLIDERS.map(([key, name]) => {
    const text = h("span", { class: "num", style: "width:2.6em;text-align:right" }), el = h("input", { type: "range", min: -100, max: 100, step: 5, "aria-label": T(name) });
    const show = () => { el.value = t[key] || 0; text.textContent = `${t[key] > 0 ? "+" : ""}${t[key] || 0}`; };
    el.addEventListener("input", () => { t[key] = +el.value; show(); changed(); });
    el.addEventListener("dblclick", () => { t[key] = 0; show(); changed(); });
    reset.push(show); show();
    return h("div", { class: "ed-tool tone-slide" }, h("span", { class: "mute" }, T(name)), h("div", { class: "ed-ctl" }, el, text));
  });
  draw();
  return { parts: [grid, sliders], refresh: () => { draw(); reset.forEach(f => f()); } };
}
/** 图片「调整参数」窗口里的颜色部分，带预览。 */
function imageTone(path, state) {
  const view = h("img", { alt: "" }), box = h("div", { class: "tone-image" }, h("div", { class: "tone-view" }, view));
  const paint = () => { view.style.filter = toneFilter("tone-image", state.tone); };
  quiet(call("image_preview", path).then(src => {
    view.src = src;
    const c = toneControls(state, () => src, paint);
    box.append(h("div", { class: "ed-panel" }, c.parts[0], h("div", { class: "tone-row" }, c.parts[1])));
    paint();
  }));
  return box;
}

// ---------- 字幕排版：与导出时的计算一致（见 media.py 的 burn_filter） ----------
const SUB = {
  size: { s: 0.05, m: 0.065, l: 0.09 }, color: { white: "#fff", yellow: "#ffe100" }, font: '"Microsoft YaHei"',
  sizes: [["s", "小"], ["m", "中"], ["l", "大"]], places: [["bottom", "下方"], ["middle", "中间"], ["top", "上方"]], colors: [["white", "白色"], ["yellow", "黄色"]],
};
const ruler = document.createElement("canvas").getContext("2d");
/** 导出用的字号是整行高度，网页用的是字身高度，这里求两者的比例。 */
function lineRatio() {
  ruler.font = `100px ${SUB.font}`;
  const m = ruler.measureText("字g");
  return (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent) / 100 || 1.32;
}
/** 中文没有空格，导出时不会自动换行，所以在这里按宽度分好行。标点不放在行首。 */
function wrapText(text, em, width) {
  ruler.font = `${em}px ${SUB.font}`;
  return text.split("\n").map(line => {
    const parts = line.match(/[^\s\u2e80-\uffff]+\s*|[\u2e80-\uffff][、。，．！？；：」』）》】…]*\s*|\s+/gu) || [], rows = [""];
    for (const p of parts) {
      const last = rows.length - 1;
      if (rows[last] && ruler.measureText((rows[last] + p).trimEnd()).width > width) rows.push(p.trimStart()); else rows[last] += p;
    }
    return rows.map(r => r.trimEnd()).join("\n");
  }).join("\n");
}

// ---------- 配乐设置，编辑和合并共用 ----------
/** state.music 是 null 或 {path, name, volume, fade, url, duration}。 */
async function chooseMusic(state, path) {
  path ||= (await call("pick_files", "audio"))[0];
  if (!path) return;
  const m = await call("music_info", path);
  if (m.needs) return withFFmpeg(() => {});
  state.music = { volume: 50, fade: true, ...(state.music || {}), ...m };
}
function musicControls(state, changed) {
  const m = state.music;
  if (!m) return [btn("选择音乐", () => quiet(chooseMusic(state).then(changed)), "", "note"), h("p", { class: "note" }, T("比视频短时会自动循环。也可以把音频文件拖进来。"))];
  const text = h("span", { class: "num", style: "width:3.2em;text-align:right" }, `${m.volume}%`);
  const vol = h("input", { type: "range", min: 5, max: 200, step: 5, "aria-label": T("配乐音量"), oninput: () => { m.volume = +vol.value; text.textContent = `${m.volume}%`; changed(true); } });
  vol.value = m.volume;
  return [
    h("div", { class: "ed-song" }, icon("note"), h("span", { class: "grow clip", title: m.path }, m.name), iconBtn("x", "去掉配乐", () => { state.music = null; changed(); })),
    h("div", { class: "ed-tool" }, h("span", { class: "mute" }, T("配乐音量")), h("div", { class: "ed-ctl" }, vol, text)),
    h("label", { class: "ed-check" }, h("input", { type: "checkbox", class: "switch", checked: m.fade, onchange: e => { m.fade = e.target.checked; changed(true); } }), T("结尾淡出")),
    btn("换一首", () => quiet(chooseMusic(state).then(changed)))];
}
const musicOption = m => (m ? { path: m.path, name: m.name, volume: m.volume, fade: m.fade } : null);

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
    speed: edit.speed || 1, volume: edit.mute ? 0 : edit.volume || 100, music: edit.music ? { ...edit.music } : null, tone: { ...edit.tone },
    cues: (edit.subs?.cues || []).map(([a, b, t]) => ({ a, b, t })), size: edit.subs?.size || "m", place: edit.subs?.place || "bottom", color: edit.subs?.color || "white",
  };
  let at = E.start, playing = false, video = null, closed = false;

  // ----- 画面 -----
  const still = h("img", { class: "ed-media", alt: "" }), frame = h("div", { class: "ed-frame" }, still), note = h("div", { class: "ed-note", hidden: true });
  const cropBox = h("div", { class: "ed-crop" }, ["nw", "n", "ne", "e", "se", "s", "sw", "w"].map(k => h("i", { "data-h": k })));
  const words = h("div", { class: "ed-words" });
  frame.append(words, cropBox);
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
    const filter = toneFilter("tone-video", E.tone);
    for (const t of thumbs) t.style.filter = filter;
    for (const el of [still, video]) if (el) {
      el.style.filter = filter;
      el.style.width = `${info.width * k}px`; el.style.height = `${info.height * k}px`;
      el.style.transform = `translate(-50%,-50%) scale(${E.fh ? -1 : 1},${E.fv ? -1 : 1}) rotate(${E.rotate}deg)`;
    }
    cropBox.hidden = !E.crop;
    if (E.crop) {
      const [x, y, cw, ch] = E.crop;
      Object.assign(cropBox.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${cw * 100}%`, height: `${ch * 100}%` });
    }
    const [, , ow, oh] = pixels();
    drawWords();
    result.textContent = `${ow} × ${oh} · ${clock((E.end - E.start) / E.speed)}`;
  }

  // ----- 画面上的字幕 -----
  const ratio1 = lineRatio();
  const wrapped = c => { const [, , w, ht] = pixels(), size = Math.min(w, ht) * SUB.size[E.size]; return wrapText(c.t.trim(), size / ratio1, w * 0.92); };
  function drawWords() {
    const [x, y, w, ht] = E.crop || [0, 0, 1, 1], [, , pw] = pixels(), k = frame.clientWidth * w / pw, size = Math.min(...pixels().slice(2)) * SUB.size[E.size] * k;
    Object.assign(words.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${ht * 100}%`, paddingBlock: `${frame.clientHeight * ht * 0.05}px`,
      fontSize: `${size / ratio1}px`, lineHeight: `${size}px`, color: SUB.color[E.color], webkitTextStroke: `${Math.max(1, size * 0.11)}px #000`,
      justifyContent: { top: "flex-start", middle: "center", bottom: "flex-end" }[E.place] });
    const now = E.cues.filter(c => at >= c.a && at < c.b && c.t.trim());
    fill(words, now.map(c => h("div", {}, wrapped(c))));
    for (const el of cueList.children) el.classList.toggle("on", now.includes(el.cue));
    for (const el of lane.children) el.classList.toggle("on", now.includes(el.cue));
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
      frame.insertBefore(v, words);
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
  /** 配乐按成品的时间播放：不受变速影响，太短就循环，结尾淡出。 */
  let song = null;
  function loadSong() {
    if (song) { song.pause(); song.removeAttribute("src"); song = null; }
    if (E.music?.url) song = h("audio", { src: E.music.url, loop: true, preload: "auto" });
  }
  function syncSong(force) {
    if (!song || !song.duration) return;
    const total = (E.end - E.start) / E.speed, t = clamp((at - E.start) / E.speed, 0, total), want = t % song.duration, fade = Math.min(2, total / 4);
    if (force || Math.abs(song.currentTime - want) > 0.3) song.currentTime = want;
    song.volume = Math.min(1, E.music.volume / 100) * (E.music.fade ? clamp((total - t) / fade, 0, 1) : 1);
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
    if (on) { if (at < E.start || at >= E.end - 0.05) seek(E.start); video.play().catch(() => play(false)); if (song) { syncSong(true); song.play().catch(() => {}); } tick(); } else { video.pause(); song?.pause(); }
    playBtn.replaceChildren(icon(on ? "pause" : "play"));
    playBtn.setAttribute("aria-label", T(on ? "暂停" : "播放"));
  }
  function tick() {
    if (!playing || closed) return;
    at = video.currentTime;
    if (at >= E.end || video.ended) { play(false); seek(E.start); return; }
    drawHead(); syncSong();
    requestAnimationFrame(tick);
  }

  // ----- 时间条 -----
  const COUNT = 14, thumbs = Array.from({ length: COUNT }, () => h("img", { alt: "", draggable: false }));
  const left = h("div", { class: "ed-dim" }), right = h("div", { class: "ed-dim r" }), range = h("div", { class: "ed-range" });
  const hs = h("button", { class: "ed-h", "aria-label": T("开始位置"), role: "slider" }), he = h("button", { class: "ed-h r", "aria-label": T("结束位置"), role: "slider" });
  const head = h("div", { class: "ed-head" });
  const strip = h("div", { class: "ed-strip" }, thumbs), track = h("div", { class: "ed-track" }, strip, left, right, range, hs, he, head);
  const startIn = h("input", { type: "text", "aria-label": T("开始时间") }), endIn = h("input", { type: "text", "aria-label": T("结束时间") });
  const now = h("span", { class: "num mute" });
  function drawHead() { head.style.left = `${at / D * 100}%`; now.textContent = `${clock(at)} / ${clock(D)}`; drawWords(); }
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
  // ----- 字幕轨和字幕列表 -----
  const lane = h("div", { class: "ed-lane" }), cueList = h("div", { class: "ed-cues" });
  const few = () => E.cues.length <= 300; // 字幕很多时轨道只显示、不能拖动
  function placeBlock(el) { el.style.left = `${el.cue.a / D * 100}%`; el.style.width = `${(el.cue.b - el.cue.a) / D * 100}%`; }
  function drawLane() {
    lane.hidden = !E.cues.length;
    fill(lane, E.cues.map(c => {
      const el = h("div", { class: "ed-block" + (few() ? "" : " still"), title: c.t }, h("span", {}, c.t.replace(/\n/g, " ") || "…"), few() && h("i"));
      el.cue = c;
      placeBlock(el);
      if (!few()) return el;
      let off = null;
      drag(el, lane, x => {
        if (x == null) { off = null; sortCues(); return; }
        const t = x * D, len = c.b - c.a;
        if (off == null) { off = t - c.a; play(false); seek(c.a + 0.01); reveal(c); return; }
        c.a = clamp(t - off, 0, D - len); c.b = c.a + len; placeBlock(el); seek(c.a + 0.01);
      });
      drag(el.lastChild, lane, x => { if (x == null) return sortCues(); c.b = clamp(x * D, c.a + 0.2, D); placeBlock(el); seek(c.b - 0.05); });
      return el;
    }));
  }
  const reveal = c => [...cueList.children].find(el => el.cue === c)?.scrollIntoView({ block: "nearest" });
  function sortCues() { E.cues.sort((p, q) => p.a - q.a); drawLane(); drawCues(); }
  function drawCues(focus) {
    fill(cueList, E.cues.map(c => {
      const text = h("textarea", { rows: 1, value: c.t, placeholder: T("输入字幕"), "aria-label": T("字幕文字"), oninput: () => { c.t = text.value; drawWords(); }, onchange: drawLane, onfocus: () => { if (at < c.a || at >= c.b) { play(false); seek(c.a + 0.01); } } });
      const time = (key, label) => { const el = h("input", { type: "text", value: clock(c[key]), "aria-label": T(label), onchange: () => {
        const v = seconds(el.value);
        if (v == null) { toast("时间格式不正确，例如 1:30"); el.value = clock(c[key]); return; }
        if (key === "a") { c.a = clamp(v, 0, D - 0.2); c.b = Math.max(c.b, c.a + 0.2); } else c.b = clamp(v, c.a + 0.2, D);
        sortCues(); seek(c.a + 0.01);
      } }); return el; };
      const row = h("div", { class: "ed-cue" }, text, h("div", { class: "ed-ctl" }, time("a", "开始时间"), "–", time("b", "结束时间"), iconBtn("x", "删除这条字幕", () => { E.cues.splice(E.cues.indexOf(c), 1); sortCues(); drawWords(); })));
      row.cue = c;
      return row;
    }));
    fill(subEmpty, !E.cues.length && T("拖动时间条到想要的位置，再点「添加」。也可以导入或拖入 SRT、VTT、ASS、LRC 文件。"));
    if (focus) { const row = [...cueList.children].find(el => el.cue === focus); row.scrollIntoView({ block: "nearest" }); row.firstChild.focus(); }
    drawWords();
  }
  function addCue() {
    play(false);
    const a = Math.min(at, D - 0.2), next = E.cues.find(c => c.a > a + 0.2), c = { a, b: Math.min(a + 3, next ? next.a : D, D), t: "" };
    E.cues.push(c); E.cues.sort((p, q) => p.a - q.a); drawLane(); drawCues(c);
  }
  async function importCues(path) {
    path ||= (await call("pick_files", "subtitle"))[0];
    if (!path) return;
    const all = await call("load_subtitles", path), got = all.filter(([a]) => a < D).map(([a, b, t]) => ({ a, b: Math.min(b, D), t }));
    if (!got.length) return toast("字幕的时间都超出了视频长度。");
    E.cues = got; sortCues();
    toast(`已导入 ${got.length} 条字幕`);
  }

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
  const pick3 = (list, key, label) => choice(list, E[key], v => { E[key] = v; drawWords(); }, label);
  const subEmpty = h("p", { class: "note" });
  const songBox = h("div", { class: "ed-panel" });
  const drawSong = light => { if (light !== true) { fill(songBox, musicControls(E, drawSong)); loadSong(); if (playing) play(false); } else syncSong(); };
  let sample = "";
  const colors = toneControls(E, () => sample, layout);
  const panels = {
    look: h("div", { class: "ed-panel" }, tool("方向", iconBtn("ccw", "向左转 90°", () => rotate(false)), iconBtn("cw", "向右转 90°", () => rotate(true)),
      iconBtn("fliph", "左右翻转", () => flip("fh")), iconBtn("flipv", "上下翻转", () => flip("fv"))),
    tool("裁切画面", ratioSel), tool("速度", speedSel), tool("音量", vol, volText)),
    tone: h("div", { class: "ed-panel" }, colors.parts),
    subs: h("div", { class: "ed-panel" }, h("div", { class: "ed-ctl" }, btn("添加", addCue, "", "plus"), btn("导入", () => quiet(importCues()))),
      h("div", { class: "ed-ctl" }, pick3(SUB.sizes, "size", "字幕大小"), pick3(SUB.places, "place", "字幕位置"), pick3(SUB.colors, "color", "字幕颜色")), subEmpty, cueList),
    ...(targets ? { music: songBox } : {}),
  };
  const tabs = h("div", { class: "seg ed-tabs" }), panelBox = h("div", { class: "ed-body" });
  function show(key) {
    fill(tabs, [["look", "画面"], ["tone", "颜色"], ["subs", "字幕"], ["music", "配乐"]].filter(([k]) => panels[k]).map(([k, t]) => h("button", { "aria-pressed": String(k === key), onclick: () => show(k) }, T(t))));
    panelBox.replaceChildren(panels[key]);
  }
  function collect() {
    const [w, ht] = shown(), [x, y, cw, ch] = pixels(), part = (v, all) => Math.round(v / all * 1e7) / 1e7;
    return {
      start: E.start > 0.04 ? clock(E.start) : null, end: E.end < D - 0.04 ? clock(E.end) : null, rotate: E.rotate || null,
      flip_h: E.fh || null, flip_v: E.fv || null, crop: E.crop && (cw < w - 1 || ch < ht - 1) ? [part(x, w), part(y, ht), part(cw, w), part(ch, ht)] : null,
      speed: E.speed !== 1 ? E.speed : null, mute: info.sound && E.volume === 0 ? true : null, volume: info.sound && E.volume && E.volume !== 100 ? E.volume : null,
      subs: E.cues.some(c => c.t.trim()) ? { size: E.size, place: E.place, color: E.color, cues: E.cues.filter(c => c.t.trim()).map(c => [+c.a.toFixed(3), +c.b.toFixed(3), c.t.trim(), wrapped(c)]) } : null,
      music: musicOption(E.music), tone: toneOption(E.tone),
    };
  }
  const finish = go => quiet(Promise.resolve(done(collect(), target, go)).then(() => { d.guard = null; d.close(); }));
  function reset() {
    Object.assign(E, { start: 0, end: D, rotate: 0, fh: false, fv: false, crop: null, ratio: "", speed: 1, volume: 100, music: null, cues: [] });
    for (const k of Object.keys(E.tone)) delete E.tone[k]; // 滑块和按钮还引用着这个对象
    colors.refresh();
    ratioSel.value = ""; speedSel.value = 1; vol.value = 100; volText.textContent = "100%";
    sound(); drawRange(); drawLane(); drawCues(); drawSong(); seek(0);
  }

  const dropBefore = dropTarget;
  dropTarget = paths => paths.forEach(p => {
    if (isSubtitle(p)) { show("subs"); quiet(importCues(p)); }
    else if (isAudio(p) && targets) { show("music"); quiet(chooseMusic(E, p).then(drawSong)); }
    else toast("可以拖入字幕或音频文件。");
  });
  const d = dialog("编辑视频", h("div", { class: "ed" },
    h("div", { class: "ed-top" }, stage,
      h("div", { class: "ed-side" }, tabs, panelBox)),
    h("div", { class: "ed-line" }, playBtn, now, h("span", { class: "grow" }), h("span", { class: "mute" }, T("成品")), result, h("span", { class: "ed-gap" }), h("label", {}, h("span", { class: "mute" }, T("从")), startIn), h("label", {}, h("span", { class: "mute" }, T("到")), endIn)),
    track, lane), [
    btn("恢复原样", reset), h("span", { class: "grow" }), format,
    format ? [btn("保存设置", () => finish(false)), btn("导出视频", () => finish(true), "pri")] : btn("完成", () => finish(false), "pri"),
  ], () => { closed = true; dropTarget = dropBefore; play(false); E.music = null; loadSong(); if (video) { video.removeAttribute("src"); video.load(); } editors.delete(info.id); watch.disconnect(); quiet(call("video_close", info.id)); });
  d.classList.add("wide");
  d.addEventListener("keydown", e => {
    if (["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName) && e.target.type !== "range") return;
    if (e.key === " " && e.target.tagName !== "BUTTON") { e.preventDefault(); play(!playing); }
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (by && e.target.type !== "range") { e.preventDefault(); play(false); seek(at + by * (e.shiftKey ? 1 : 1 / info.fps)); }
  });
  const watch = new ResizeObserver(layout);
  watch.observe(stage);
  editors.set(info.id, e => {
    if (e.kind === "strip") { thumbs[e.index].src = e.data; if (!sample || e.index === COUNT >> 1) { sample = e.data; colors.refresh(); } }
    else if (e.error) note.textContent = T("无法播放预览，但仍可以编辑和导出。");
    else if (e.url) useVideo(e.url);
    else if (!video) note.textContent = T(`正在准备预览 ${Math.round(e.progress * 100)}%，可以先编辑`);
  });
  show(edited({ subs: edit.subs }) ? "subs" : "look");
  drawRange(); drawHead(); drawLane(); drawCues();
  if (E.music) await chooseMusic(E, E.music.path).catch(() => { E.music = null; });
  drawSong();
  const saved = JSON.stringify(collect());
  let warned = 0;
  d.guard = () => { // 有改动时要确认一次，避免误点到外面丢掉编辑
    if (JSON.stringify(collect()) === saved || Date.now() - warned < 4000) return true;
    warned = Date.now();
    toast("还有没保存的编辑。再关闭一次就会放弃。");
    return false;
  };
  info.url ? useVideo(info.url) : fallback();
  quiet(call("video_strip", info.id, COUNT));
  return d;
}

// ---------- 合并 ----------
function mergeVideos(paths) {
  const clips = [], body = h("div"), song = { music: null };
  let canvas = "", target = "mp4";
  const nameIn = h("input", { type: "text", style: "width:200px", "aria-label": T("合并后的文件名"), placeholder: T("自动命名") });
  const go = h("button", { class: "btn pri", onclick: () => quiet(run()) }, T("合并"));
  const add = list => {
    const tune = list.find(isAudio);
    if (tune) quiet(chooseMusic(song, tune).then(() => draw()));
    const bad = list.filter(p => !isVideo(p) && !isAudio(p));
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
      setRow("文件名", "", nameIn),
      h("div", { class: "ed-merge-song" }, T("配乐"), musicControls(song, light => light !== true && draw())));
    go.disabled = clips.length < 2;
  }
  async function run() {
    if (!S.settings.output_mode && !(await askOutput())) return;
    await call("video_merge", await ensureSession(), clips, target, { canvas, music: musicOption(song.music) }, nameIn.value);
    d.close();
  }
  draw();
  const d = dialog("合并视频", body, go, () => { dropTarget = null; });
  dropTarget = add;
  if (paths.length) add(paths);
}
