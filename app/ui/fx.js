"use strict";
/* 画面效果：模糊、马赛克、暗角、锐化，以及只遮住一部分的方框。视频编辑和图片共用。
   预览画在一张画布上，顺序和公式与导出一致（见 engines/fx.py），数值由后端提供。 */

const FX_SLIDERS = [["blur", "模糊"], ["mosaic", "马赛克"], ["vignette", "暗角"], ["sharpen", "锐化"]];
const FX_KINDS = { mosaic: "马赛克", blur: "模糊" };
const fxCopy = fx => ({ ...fx, areas: (fx?.areas || []).map(a => ({ ...a, box: [...a.box] })) });
function fxOption(fx) {
  const o = Object.fromEntries(FX_SLIDERS.map(([k]) => [k, fx[k]]).filter(([, v]) => v));
  if (fx.areas.length) o.areas = fx.areas.map(a => ({ kind: a.kind, amount: a.amount, box: a.box.map(v => +v.toFixed(5)) }));
  return Object.keys(o).length ? o : null;
}
/** 画面旋转或翻转时，裁切框和遮挡框跟着一起转。 */
const turnBox = ([x, y, w, ht], cw) => (cw ? [1 - y - ht, x, ht, w] : [y, 1 - x - w, ht, w]);
const flipBox = ([x, y, w, ht], axis) => (axis === "fh" ? [1 - x - w, y, w, ht] : [x, 1 - y - ht, w, ht]);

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

// ---------- 画出效果 ----------
const fxPool = []; // 播放时每一帧都要画，重复使用画布，避免反复申请内存
let fxUsed = 0;
function fxLayer(w, ht) {
  const c = fxPool[fxUsed] ||= document.createElement("canvas"), x = c.getContext("2d");
  fxUsed++;
  c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(ht)); // 重设大小会同时清空内容和状态
  return [c, x];
}
function fxCut(src, x, y, w, ht) {
  const [c, g] = fxLayer(w, ht);
  g.drawImage(src, -Math.round(x), -Math.round(y));
  return c;
}
/** 滤镜会用到画面外的像素。先把边缘的颜色向外延伸，边上才不会发虚。 */
function fxFiltered(src, reach, filter) {
  const p = Math.ceil(reach), w = src.width, ht = src.height, [wide, g] = fxLayer(w + 2 * p, ht + 2 * p), [out, o] = fxLayer(w, ht);
  for (const [sx, sw, dx, dw] of [[0, 1, 0, p], [0, w, p, w], [w - 1, 1, p + w, p]])
    for (const [sy, sh, dy, dh] of [[0, 1, 0, p], [0, ht, p, ht], [ht - 1, 1, p + ht, p]]) g.drawImage(src, sx, sy, sw, sh, dx, dy, dw, dh);
  o.filter = filter;
  o.drawImage(wide, -p, -p);
  return out;
}
const fxBlur = (src, sigma) => fxFiltered(src, sigma * 3, `blur(${sigma}px)`);
/** real 是导出时的实际大小，方块的数量由它决定。 */
function fxMosaic(src, amount, real) {
  const block = Math.max(2, Math.min(...real) * (B.fx.mosaic_min + amount / 100 * B.fx.mosaic)), cells = real.map(v => Math.max(1, Math.round(v / block)));
  const steps = Math.max(0, Math.ceil(Math.log2(Math.max(src.width / cells[0], src.height / cells[1]))));
  let [now, g] = fxLayer(cells[0] << steps, cells[1] << steps);
  g.drawImage(src, 0, 0, now.width, now.height);
  for (let i = steps; i--;) { // 每次正好缩小一半，得到的就是每一格的平均颜色
    const [half, x] = fxLayer(now.width / 2, now.height / 2);
    x.drawImage(now, 0, 0, half.width, half.height);
    now = half;
  }
  const [out, o] = fxLayer(src.width, src.height);
  o.imageSmoothingEnabled = false;
  o.drawImage(now, 0, 0, out.width, out.height);
  return out;
}
function fxSharpen(src, amount, real) {
  const sigma = Math.max(0.6, Math.min(...real) * B.fx.sharpen_size) * src.width / real[0], k = amount / 100 * B.fx.sharpen, ns = "http://www.w3.org/2000/svg";
  let f = document.getElementById("fx-sharpen");
  if (!f) {
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "tone-defs"); svg.setAttribute("aria-hidden", "true");
    svg.innerHTML = '<filter id="fx-sharpen" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB"><feGaussianBlur result="soft"/><feComposite in="SourceGraphic" in2="soft" operator="arithmetic" k1="0" k4="0"/></filter>';
    document.body.append(svg);
    f = svg.firstChild;
  }
  f.firstChild.setAttribute("stdDeviation", sigma);
  f.lastChild.setAttribute("k2", 1 + k); f.lastChild.setAttribute("k3", -k);
  return fxFiltered(src, sigma * 3, "url(#fx-sharpen)");
}
function fxVignette(g, w, ht, amount) {
  const shade = g.createRadialGradient(0, 0, 0, 0, 0, 1), from = B.fx.vignette_from;
  for (let i = 0; i <= 24; i++) {
    const t = Math.max(0, (i / 24 - from) / (1 - from));
    shade.addColorStop(i / 24, `rgba(0,0,0,${amount / 100 * B.fx.vignette * t * t * (3 - 2 * t)})`);
  }
  g.save();
  g.globalCompositeOperation = "source-atop"; // 透明的地方保持透明
  g.translate(w / 2, ht / 2); g.scale(w / Math.SQRT2, ht / Math.SQRT2);
  g.fillStyle = shade; g.fillRect(-1, -1, 2, 2);
  g.restore();
}
/** 画出加了效果的画面。没有任何效果时返回 false，由原来的画面显示。
 *  v: {width, height 转正后整个画面在屏幕上的大小, real 实际像素, rotate, fh, fv, crop, cropReal, tone 颜色滤镜, fx} */
function fxPaint(canvas, source, v) {
  const fx = v.fx, on = !!fxOption(fx) && v.width > 1 && (source.videoWidth || source.naturalWidth) > 0;
  canvas.hidden = !on;
  if (!on) return false;
  fxUsed = 0;
  const dpr = window.devicePixelRatio || 1, W = Math.round(v.width * dpr), H = Math.round(v.height * dpr), turned = v.rotate % 180 !== 0;
  let [now, g] = fxLayer(W, H);
  const [sw, sh] = turned ? [H, W] : [W, H];
  g.imageSmoothingQuality = "high";
  g.translate(W / 2, H / 2); g.scale(v.fh ? -1 : 1, v.fv ? -1 : 1); g.rotate(v.rotate * Math.PI / 180);
  g.drawImage(source, -sw / 2, -sh / 2, sw, sh);
  g.setTransform(1, 0, 0, 1, 0, 0);
  for (const { kind, amount, box: [x, y, w, ht] } of fx.areas) {
    const px = Math.round(x * W), py = Math.round(y * H), pw = Math.max(2, Math.round((x + w) * W) - px), ph = Math.max(2, Math.round((y + ht) * H) - py);
    const part = fxCut(now, px, py, pw, ph);
    const done = kind === "mosaic" ? fxMosaic(part, amount, [w * v.real[0], ht * v.real[1]]) : fxBlur(part, Math.max(0.3, amount / 100 * B.fx.area_blur * Math.min(pw, ph)));
    g.clearRect(px, py, pw, ph);
    g.drawImage(done, px, py);
  }
  const [cx, cy, cw, ch] = v.crop || [0, 0, 1, 1], real = v.cropReal || v.real;
  if (v.crop) now = fxCut(now, cx * W, cy * H, cw * W, ch * H);
  if (fx.blur) now = fxBlur(now, Math.max(0.3, fx.blur / 100 * B.fx.blur * Math.min(now.width, now.height)));
  if (fx.mosaic) now = fxMosaic(now, fx.mosaic, real);
  if (fx.sharpen) now = fxSharpen(now, fx.sharpen, real);
  if (canvas.width !== now.width || canvas.height !== now.height) { canvas.width = now.width; canvas.height = now.height; }
  Object.assign(canvas.style, { left: `${cx * 100}%`, top: `${cy * 100}%`, width: `${cw * 100}%`, height: `${ch * 100}%` });
  const o = canvas.getContext("2d");
  o.clearRect(0, 0, now.width, now.height);
  o.filter = v.tone || "none";
  o.drawImage(now, 0, 0);
  o.filter = "none";
  if (fx.vignette) fxVignette(o, now.width, now.height, fx.vignette);
  return true;
}

// ---------- 设置 ----------
/** 效果的滑块、遮挡框列表，以及画面上可以拖动的框。layer 要正好盖住整个画面。
 *  room 返回新的框应该放在哪个范围内（裁切后的部分）。 */
function fxControls(state, layer, changed, { room = () => [0, 0, 1, 1], video = false } = {}) {
  const fx = state.fx, list = h("div", { class: "fx-list" }), MIN = 0.02;
  const slider = (label, get, set, low) => {
    const text = h("span", { class: "num", style: "width:2.2em;text-align:right" }), el = h("input", { type: "range", min: low, max: 100, step: 5, "aria-label": T(label) });
    const show = () => { el.value = get(); text.textContent = get(); };
    el.addEventListener("input", () => { set(+el.value); show(); changed(); });
    show();
    return { el, text, show };
  };
  const mains = FX_SLIDERS.map(([k, name]) => ({ name, ...slider(name, () => fx[k] || 0, v => { fx[k] = v; }, 0) }));
  mains.forEach((m, i) => m.el.addEventListener("dblclick", () => { fx[FX_SLIDERS[i][0]] = 0; m.show(); changed(); }));

  const put = (el, [x, y, w, ht]) => Object.assign(el.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${ht * 100}%` });
  const place = () => fx.areas.forEach((a, i) => layer.children[i] && put(layer.children[i], a.box));
  const pick = a => [...layer.children, ...list.children].forEach(el => el.classList.toggle("on", el.area === a));
  function remove(a) { fx.areas.splice(fx.areas.indexOf(a), 1); draw(); changed(); }
  function frameFor(a, n) {
    const el = h("div", { class: "fx-box", tabindex: 0, role: "group", "aria-label": `${T(FX_KINDS[a.kind])} ${n}`, title: T("拖动可以移动，拖四个角可以改变大小"), onfocus: () => pick(a), onkeydown: e => {
      const by = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key], [x, y, w, ht] = a.box;
      if (e.key === "Delete") { e.stopPropagation(); return remove(a); }
      if (!by) return;
      e.preventDefault(); e.stopPropagation();
      const [dx, dy] = by.map(v => v * 0.01);
      a.box = e.shiftKey ? [x, y, clamp(w + dx, MIN, 1 - x), clamp(ht + dy, MIN, 1 - y)] : [clamp(x + dx, 0, 1 - w), clamp(y + dy, 0, 1 - ht), w, ht];
      place(); changed();
    } }, h("b", {}, n), ["nw", "ne", "se", "sw"].map(k => h("i", { "data-h": k })));
    el.area = a;
    put(el, a.box);
    let from = null;
    const begin = (x, y) => { if (!from) { el.focus({ preventScroll: true }); pick(a); } return from ||= { x, y, box: [...a.box] }; };
    drag(el, layer, (x, y) => {
      if (x == null) return void (from = null);
      const f = begin(x, y), [bx, by, w, ht] = f.box;
      a.box = [clamp(bx + x - f.x, 0, 1 - w), clamp(by + y - f.y, 0, 1 - ht), w, ht];
      place(); changed();
    });
    for (const handle of el.querySelectorAll("i")) drag(handle, layer, (x, y) => {
      if (x == null) return void (from = null);
      const f = begin(x, y), [bx, by, w, ht] = f.box, k = handle.dataset.h;
      let l = bx, t = by, r = bx + w, b = by + ht;
      if (k.includes("w")) l = clamp(x, 0, r - MIN); else r = clamp(x, l + MIN, 1);
      if (k.includes("n")) t = clamp(y, 0, b - MIN); else b = clamp(y, t + MIN, 1);
      a.box = [l, t, r - l, b - t];
      place(); changed();
    });
    return el;
  }
  function draw() {
    fill(layer, fx.areas.map((a, i) => frameFor(a, i + 1)));
    fill(list, fx.areas.map((a, i) => {
      const s = slider(FX_KINDS[a.kind], () => a.amount, v => { a.amount = v; }, 5);
      const row = h("div", { class: "fx-row", onpointerdown: () => pick(a), onfocusin: () => pick(a) }, h("b", {}, i + 1), h("span", { class: "clip" }, T(FX_KINDS[a.kind])), s.el, s.text, iconBtn("x", "删除这个框", () => remove(a)));
      row.area = a;
      return row;
    }));
    for (const b of adds) b.disabled = fx.areas.length >= B.fx.areas;
  }
  function add(kind) {
    const [x, y, w, ht] = room(), shift = fx.areas.length % 4 * 0.06;
    const a = { kind, amount: 75, box: [x + w * (0.32 + shift), y + ht * (0.26 + shift), w * 0.3, ht * 0.36] };
    fx.areas.push(a); draw(); pick(a); changed();
  }
  const adds = Object.entries(FX_KINDS).map(([k, name]) => btn(name, () => add(k), "", "plus"));
  draw();
  return {
    place,
    sliders: mains.map(m => h("div", { class: "ed-tool tone-slide" }, h("span", { class: "mute" }, T(m.name)), h("div", { class: "ed-ctl" }, m.el, m.text))),
    cover: h("div", { class: "fx-cover" }, h("span", {}, T("只遮住一部分")), h("div", { class: "ed-ctl" }, adds), list,
      h("p", { class: "note" }, T(video ? "适合遮住人脸或车牌。框的位置在整段视频里固定不动，不会跟着移动。" : "适合遮住人脸或车牌。在上面的图片里拖动方框。"))),
    clear() { for (const k of Object.keys(fx)) if (k !== "areas") delete fx[k]; fx.areas.length = 0; mains.forEach(m => m.show()); draw(); },
  };
}

/** 图片「调整参数」窗口里的颜色和效果，带预览。state 是 {tone, fx}。 */
function imageLook(path, state) {
  const view = h("img", { alt: "" }), canvas = h("canvas", { class: "fx-canvas", hidden: true }), layer = h("div", { class: "fx-layer" });
  const pic = h("div", { class: "tone-pic" }, view, canvas, layer), box = h("div", { class: "tone-image" }, h("div", { class: "tone-view" }, pic));
  const paint = () => {
    const tone = toneFilter("tone-image", state.tone);
    view.style.filter = tone;
    const on = fxPaint(canvas, view, { width: view.clientWidth, height: view.clientHeight, real: [view.naturalWidth, view.naturalHeight], rotate: 0, tone, fx: state.fx });
    view.style.visibility = on ? "hidden" : ""; // 有透明部分时，下面的原图会透出来
  };
  quiet(call("image_preview", path).then(async src => {
    view.src = src;
    await view.decode();
    const c = toneControls(state, () => src, paint), f = fxControls(state, layer, paint);
    const panels = { tone: [c.parts[0], h("div", { class: "tone-row" }, c.parts[1])], fx: [h("div", { class: "tone-row two" }, f.sliders), f.cover] };
    const tabs = h("div", { class: "seg ed-tabs" }), body = h("div", { class: "ed-panel" });
    const show = key => {
      fill(tabs, [["tone", "颜色"], ["fx", "效果"]].map(([k, name]) => h("button", { "aria-pressed": String(k === key), onclick: () => show(k) }, T(name))));
      fill(body, panels[key]);
      pic.classList.toggle("fx-on", key === "fx");
    };
    box.append(tabs, body);
    show(fxOption(state.fx) && !toneOption(state.tone) ? "fx" : "tone");
    paint();
    new ResizeObserver(paint).observe(view);
  }));
  return box;
}
