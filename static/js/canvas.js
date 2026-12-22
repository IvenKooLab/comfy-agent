/* canvas.js — 无限画布：平移缩放 / 文本·图片·视频·音频·生成节点 / 连线 / 框选 / 整理 / 自动保存
 * 设计对齐 LibTV 的「无限画布 · 自由编排」体验，但保持 ComfyAgent 零第三方依赖：
 * 全部用原生 DOM + SVG 实现，状态落 /api/canvas（data/canvas.json）。
 */
import { $, api, toast, mediaUrl } from "./app.js";
import { t, tf } from "./i18n.js";
import { uiConfirm } from "./ui.js";
import { openLightboxPublic } from "./gallery.js";

const TYPES = ["text", "image", "video", "audio", "gen"];
const DEF_W = { text: 280, image: 300, video: 300, audio: 280, gen: 320 };
const MIN_K = 0.2, MAX_K = 3, GRID = 8;

let nodes = [], edges = [], view = { x: 120, y: 90, k: 1 }, sel = new Set();
let mode = "select", spaceDown = false, loaded = false, dirty = false, saveTimer = null;
let stage, viewport, world, layer, edgeSvg, marquee, mini, miniSvg, zoomLabel, saveState;
let drag = null, linking = null, box = null;
const heights = new Map();

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const num = (v, d = 0) => { const x = Number(v); return Number.isFinite(x) ? x : d; };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const uid = () => "n" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
const byId = (id) => nodes.find((n) => n.id === id);

/* ================= 初始化 ================= */
export function initCanvas() {
  stage = $("#cv-stage"); viewport = $("#cv-viewport"); world = $("#cv-world");
  layer = $("#cv-nodes"); edgeSvg = $("#cv-edges"); marquee = $("#cv-marquee");
  mini = $("#cv-mini"); miniSvg = $("#cv-mini-svg");
  zoomLabel = $("#cv-zoom-label"); saveState = $("#cv-save-state");
  if (!stage) return;

  $("#cv-add-text").addEventListener("click", (e) => addNode("text", newPosition()));
  $("#cv-add-media").addEventListener("click", openPicker);
  $("#cv-add-gen").addEventListener("click", (e) => addNode("gen", newPosition()));
  $("#cv-tidy").addEventListener("click", tidy);
  $("#cv-save").addEventListener("click", () => save(true));
  $("#cv-clear").addEventListener("click", async () => {
    if (await uiConfirm(t("canvas.clear.confirm"))) {
      await api("/api/canvas/clear", { method: "POST", body: {} });
      nodes = []; edges = []; sel.clear(); view = { x: 120, y: 90, k: 1 };
      commit(); save(false); toast(t("canvas.cleared"), "ok");
    }
  });
  $("#g-to-canvas")?.addEventListener("click", openPicker);

  $("#cv-tool-select").addEventListener("click", () => setMode("select"));
  $("#cv-tool-hand").addEventListener("click", () => setMode("hand"));
  $("#cv-zoom-in").addEventListener("click", () => zoomAt(1.25));
  $("#cv-zoom-out").addEventListener("click", () => zoomAt(0.8));
  $("#cv-zoom100").addEventListener("click", () => { view.k = 1; commit(); });
  $("#board-fit").addEventListener("click", () => { fitView(); scheduleSave(); });
  setInterval(checkResults, 5000);
  $("#cv-minimap-btn").addEventListener("click", () => { mini.hidden = !mini.hidden; renderMini(); });
  miniSvg.addEventListener("pointerdown", onMiniClick);

  viewport.addEventListener("pointerdown", onViewportDown);
  viewport.addEventListener("wheel", onWheel, { passive: false });
  viewport.addEventListener("dblclick", onDblClick);
  document.addEventListener("pointermove", onMove);
  document.addEventListener("pointerup", onUp);
  document.addEventListener("keydown", onKey);
  document.addEventListener("keyup", (e) => { if (e.code === "Space") { spaceDown = false; setMode("select", true); } });
  window.addEventListener("hashchange", () => { if (location.hash === "#canvas") ensureLoaded(); });
  window.addEventListener("beforeunload", () => { if (dirty) save(false, true); });
  document.addEventListener("sse", onSSE);
  $("#cv-picker-close").addEventListener("click", () => { $("#cv-picker").hidden = true; });
  $("#cv-picker-search").addEventListener("input", renderPicker);
  $("#cv-picker-add").addEventListener("click", addPicked);

  setMode("select");
  ensureLoaded();
}

function ensureLoaded() {
  if (loaded) return;
  loaded = true;
  api("/api/canvas").then((r) => {
    if (!r.ok) return;
    nodes = r.nodes || []; edges = r.edges || [];
    view = r.view || view;
    for (const n of nodes) if (n.status === "queued" && !n.pending?.length) n.status = "error";
    render();
  }).catch(() => {});
}

/* ================= 状态 / 渲染 ================= */
function commit() { render(); scheduleSave(); }
function setMode(m, silent) {
  mode = m;
  $("#cv-tool-select").classList.toggle("on", m === "select");
  $("#cv-tool-hand").classList.toggle("on", m === "hand");
  viewport.classList.toggle("hand", m === "hand");
  if (!silent) viewport.style.cursor = "";
}
function newPosition() {
  const center = centerWorld(null);
  const r = viewport.getBoundingClientRect();
  for (const row of [0, -1, 1]) {
    for (const col of [0, 1, -1]) {
      const x = center.x - 160 + col * 354, y = center.y - 128 + row * 280;
      if (x * view.k + view.x < 12 || (x + 320) * view.k + view.x > r.width - 12 ||
          y * view.k + view.y < 12 || (y + 250) * view.k + view.y > r.height - 12) continue;
      if (!nodes.some(n => n.x < x + 330 && n.x + n.w + 10 > x &&
          n.y < y + 260 && n.y + (heights.get(n.id) || 230) + 10 > y)) return {x, y};
    }
  }
  const offset = (nodes.length % 4) * 32;
  return {x:center.x - 160 + offset, y:center.y - 128 + offset};
}
function centerWorld(e) {
  const r = viewport.getBoundingClientRect();
  const px = e ? e.clientX : r.left + r.width / 2;
  const py = e ? e.clientY : r.top + r.height / 2;
  return { x: (px - r.left - view.x) / view.k, y: (py - r.top - view.y) / view.k };
}
function screenToWorld(cx, cy) {
  const r = viewport.getBoundingClientRect();
  return { x: (cx - r.left - view.x) / view.k, y: (cy - r.top - view.y) / view.k };
}

function render() {
  if (!viewport) return;
  world.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.k})`;
  viewport.style.backgroundSize = `${24 * view.k}px ${24 * view.k}px`;
  viewport.style.backgroundPosition = `${view.x}px ${view.y}px`;
  if (zoomLabel) zoomLabel.textContent = Math.round(view.k * 100) + "%";

  $("#board-empty").hidden = nodes.length > 0;
  layer.innerHTML = "";
  for (const n of nodes) layer.appendChild(nodeEl(n));
  drawEdges();
  requestAnimationFrame(() => {
    for (const n of nodes) {
      const el = layer.querySelector(`[data-id="${CSS.escape(n.id)}"]`);
      if (el) heights.set(n.id, el.offsetHeight || 110);
    }
    drawEdges();
    renderMini();
  });
}

function nodeEl(n) {
  const el = document.createElement("div");
  el.className = `cv-node type-${n.type}` + (sel.has(n.id) ? " sel" : "") + (n.status === "queued" ? " queued" : "");
  el.dataset.id = n.id;
  el.style.left = n.x + "px"; el.style.top = n.y + "px"; el.style.width = (n.w || DEF_W[n.type]) + "px";
  const icon = { text: "T", image: "▧", video: "▶", audio: "♪", gen: "✦" }[n.type] || "·";
  let body = "";
  if (n.type === "text") {
    body = `<textarea class="cv-text" data-role="text" placeholder="${esc(t("canvas.text.ph"))}">${esc(n.text)}</textarea>`;
  } else if (n.type === "gen") {
    const locked = n.busy || n.status === "queued";
    const inputs = edges.filter(e => e.target === n.id).map(e => byId(e.source));
    body = `<div class="cv-gen-bar">
      <select data-role="target" class="cv-sel" ${locked ? "disabled" : ""}>
        <option value="local">${t("gpu.local")}</option>
        <option value="cloud" ${n.target === "cloud" ? "selected" : ""}>${t("gpu.cloud")}</option>
      </select>
      <span class="muted">${inputs.length} · ${t("canvas.inputs")}</span></div>
      <select class="cv-sel" style="width:100%;margin-bottom:7px" data-role="model" ${locked ? "disabled" : ""}>
        <option value="">${n.mode === "video" ? "MiniMax H3" : "Flux"} · ${t("canvas.defaultModel")}</option>
      </select>
      <div class="cv-gen-bar">
        <select data-role="mode" class="cv-sel" ${locked ? "disabled" : ""}><option value="image"${n.mode === "image" ? " selected" : ""}>${esc(t("create.mode.image"))}</option><option value="video"${n.mode === "video" ? " selected" : ""}>${esc(t("create.mode.video"))}</option></select>
        <select data-role="count" class="cv-sel" ${locked ? "disabled" : ""}><option value="1">×1</option><option value="2">×2</option><option value="3">×3</option><option value="4">×4</option></select>
        <button class="cv-gen-btn" data-role="run" ${locked ? "disabled" : ""}>${esc(t("canvas.gen.run"))}</button>
      </div>
      <textarea class="cv-text" data-role="prompt" placeholder="${esc(t("canvas.gen.ph"))}">${esc(n.prompt)}</textarea>
      <div class="cv-status">${esc(n.status === "queued" ? t("canvas.gen.queued") : n.status === "done" ? t("canvas.gen.done") : n.status === "error" ? t("canvas.gen.error") : "")}</div>`;
  } else {
    const kindLabel = { image: t("gallery.image"), video: t("gallery.video"), audio: t("canvas.audio") }[n.type];
    const media = n.type === "video" && n.path ? `<video controls preload="metadata" src="${esc(mediaUrl(n.path))}"></video>` : n.path
      ? (n.type === "audio"
        ? `<audio controls src="${esc(mediaUrl(n.path))}"></audio>`
        : `<img src="${esc(mediaUrl(n.path, { thumb: "1" }))}" alt="${esc(n.title || n.path)}">`)
      : `<div class="cv-media-empty">${esc(kindLabel)} · ${esc(t("canvas.empty.media"))}</div>`;
    body = `<div class="cv-media" data-role="open" title="${esc(t("canvas.open.media"))}">${media}</div>
      <div class="cv-media-cap" title="${esc(n.path)}">${esc(n.title || n.path || kindLabel)}</div>`;
  }
  el.innerHTML = `<div class="cv-head" data-role="drag">
      <span class="cv-badge">${icon}</span>
      <span class="cv-title" data-role="title">${esc(n.title || ({ text: t("canvas.text"), image: t("gallery.image"), video: t("gallery.video"), audio: t("canvas.audio"), gen: t("canvas.gen") }[n.type]))}</span>
      <span class="cv-more" data-role="menu">⋯</span>
    </div>
    <div class="cv-body">${body}</div>
    <div class="cv-port in" data-role="in" title="in"></div>
    <div class="cv-port out" data-role="out" title="out"></div>`;
  bindNode(el, n);
  return el;
}

function bindNode(el, n) {
  const head = el.querySelector('[data-role="drag"]');
  head.addEventListener("pointerdown", (e) => {
    if (e.target.dataset.role === "menu") return onNodeMenu(e, n);
    e.stopPropagation();
    if (e.button !== 0) return;
    if (!sel.has(n.id)) { if (!e.shiftKey) sel.clear(); sel.add(n.id); render(); }
    const ids = sel.has(n.id) ? [...sel] : [n.id];
    drag = { id: n.id, sx: e.clientX, sy: e.clientY, ox: n.x, oy: n.y, moved: false,
      orig: Object.fromEntries(ids.map((id) => { const m = byId(id); return [id, { x: m.x, y: m.y }]; })) };
  });
  el.addEventListener("pointerdown", (e) => {
    if (e.target.closest("textarea,select,button,video,audio")) { e.stopPropagation(); return; }
    if (e.target.closest(".cv-port")) return;
    if (e.target.closest('[data-role="drag"]')) return;
    e.stopPropagation();
    if (!sel.has(n.id)) { if (!e.shiftKey) sel.clear(); sel.add(n.id); render(); }
  });
  for (const role of ["in", "out"]) {
    el.querySelector(`[data-role="${role}"]`)?.addEventListener("pointerdown", (e) => {
      e.stopPropagation(); e.preventDefault();
      if (role === "in") {
        const hit = edges.findIndex((x) => x.target === n.id);
        if (hit >= 0) { edges.splice(hit, 1); commit(); toast(t("canvas.unlinked"), "ok"); }
        return;
      }
      linking = { source: n.id, x: e.clientX, y: e.clientY };
      drawEdges();
    });
  }
  const model = el.querySelector('[data-role="model"]');
  if (model) {
    if (n.model) model.add(new Option(n.model,n.model,true,true));
    model.onchange = () => { n.model = model.value; scheduleSave(); };
    model.onfocus = async () => {
      try {
        const r = await api("/api/gpu/models?target=" + (n.target || "local"));
        if (!r.ok) throw Error(r.error);
        const names = n.mode === "video" ? r.loaders.UNETLoader?.unet_name : r.loaders.CheckpointLoaderSimple?.ckpt_name;
        for (const name of names || []) {
          if (![...model.options].some(o => o.value === name)) model.add(new Option(name, name));
        }
      } catch (err) { toast(err.message, "err"); }
    };
  }
  for (const role of ["count", "target"]) {
    const field = el.querySelector(`[data-role="${role}"]`);
    if (!field) continue;
    if (role === "count") field.value = n.count || 1;
    field.onchange = () => { n[role] = role === "count" ? Number(field.value) : field.value; if (role === "target") { n.model = ""; render(); } scheduleSave(); };
  }
  el.querySelector('[data-role="text"]')?.addEventListener("input", (e) => { n.text = e.target.value; scheduleSave(); });
  el.querySelector('[data-role="prompt"]')?.addEventListener("input", (e) => { n.prompt = e.target.value; scheduleSave(); });
  el.querySelector('[data-role="mode"]')?.addEventListener("change", (e) => { n.mode = e.target.value; n.model = ""; commit(); });
  el.querySelector('[data-role="run"]')?.addEventListener("click", () => runGen(n));
  el.querySelector('[data-role="open"]')?.addEventListener("click", (e) => {
    if (e.target.closest("video,audio")) return;
    if (!n.path) return openPicker();
    const list = nodes.filter((x) => x.path).map((x) => ({ path: x.path, name: x.title || x.path }));
    openLightboxPublic(list, list.findIndex((x) => x.path === n.path));
  });
}

function drawEdges() {
  if (!edgeSvg) return;
  const parts = [];
  for (const e of edges) {
    const a = byId(e.source), b = byId(e.target);
    if (!a || !b) continue;
    const x1 = a.x + (a.w || DEF_W[a.type]), y1 = a.y + (heights.get(a.id) || 110) / 2;
    const x2 = b.x, y2 = b.y + (heights.get(b.id) || 110) / 2;
    const dx = Math.max(48, Math.abs(x2 - x1) / 2);
    parts.push(`<path class="cv-edge" d="M${x1} ${y1} C${x1 + dx} ${y1},${x2 - dx} ${y2},${x2} ${y2}"/>`);
  }
  if (linking) {
    const a = byId(linking.source);
    if (a) {
      const x1 = a.x + (a.w || DEF_W[a.type]), y1 = a.y + (heights.get(a.id) || 110) / 2;
      const p = screenToWorld(linking.x, linking.y);
      parts.push(`<path class="cv-edge temp" d="M${x1} ${y1} C${x1 + 60} ${y1},${p.x - 60} ${p.y},${p.x} ${p.y}"/>`);
    }
  }
  edgeSvg.innerHTML = parts.join("");
}

function renderMini() {
  if (!mini || mini.hidden) return;
  const w = 190, h = 128;
  miniSvg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  if (!nodes.length) { miniSvg.innerHTML = `<rect x="0" y="0" width="${w}" height="${h}" fill="transparent"/>`; return; }
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
  const xe = nodes.map((n) => n.x + (n.w || DEF_W[n.type])), ye = nodes.map((n) => n.y + (heights.get(n.id) || 110));
  const minX = Math.min(...xs) - 60, minY = Math.min(...ys) - 60;
  const maxX = Math.max(...xe) + 60, maxY = Math.max(...ye) + 60;
  const s = Math.min(w / (maxX - minX), h / (maxY - minY));
  const ox = (w - (maxX - minX) * s) / 2, oy = (h - (maxY - minY) * s) / 2;
  mini._map = { s, minX, minY, ox, oy };
  const r = viewport.getBoundingClientRect();
  const vx = (-view.x / view.k - minX) * s + ox, vy = (-view.y / view.k - minY) * s + oy;
  const vw = r.width / view.k * s, vh = r.height / view.k * s;
  miniSvg.innerHTML = nodes.map((n) => `<rect x="${(n.x - minX) * s + ox}" y="${(n.y - minY) * s + oy}" width="${Math.max(3, (n.w || DEF_W[n.type]) * s)}" height="${Math.max(2, (heights.get(n.id) || 110) * s)}" rx="2" fill="${sel.has(n.id) ? "var(--brand)" : "#9aa3b8"}" opacity=".75"/>`).join("")
    + `<rect class="mini-vp" x="${vx}" y="${vy}" width="${vw}" height="${vh}" fill="rgba(0,113,227,.10)" stroke="var(--brand)" stroke-width="1.5"/>`;
}
function onMiniClick(e) {
  const m = mini._map; if (!m) return;
  const r = miniSvg.getBoundingClientRect();
  const wx = (e.clientX - r.left) / m.s + m.minX, wy = (e.clientY - r.top) / m.s + m.minY;
  const vr = viewport.getBoundingClientRect();
  view.x = vr.width / 2 - wx * view.k; view.y = vr.height / 2 - wy * view.k;
  render();
}

/* ================= 交互 ================= */
function onViewportDown(e) {
  if (e.target.closest(".cv-node") || e.target.closest(".cv-tools") || e.target.closest(".cv-mini")) return;
  if (e.button === 1 || spaceDown || mode === "hand") {
    drag = { pan: true, sx: e.clientX, sy: e.clientY, ox: view.x, oy: view.y };
    viewport.classList.add("panning"); e.preventDefault(); return;
  }
  if (e.button !== 0) return;
  if (!e.shiftKey) sel.clear();
  const p = screenToWorld(e.clientX, e.clientY);
  box = { x: p.x, y: p.y, x2: p.x, y2: p.y };
  render();
}
function onMove(e) {
  if (drag?.pan) { view.x = drag.ox + e.clientX - drag.sx; view.y = drag.oy + e.clientY - drag.sy; render(); return; }
  if (drag?.id) {
    const n = byId(drag.id); if (!n) return;
    const dx = (e.clientX - drag.sx) / view.k, dy = (e.clientY - drag.sy) / view.k;
    if (Math.abs(dx) + Math.abs(dy) > 2) drag.moved = true;
    const ids = Object.keys(drag.orig || {});
    for (const id of ids) {
      const m = byId(id), o = drag.orig[id]; if (!m || !o) continue;
      m.x = Math.round((o.x + dx) / GRID) * GRID;
      m.y = Math.round((o.y + dy) / GRID) * GRID;
    }
    // 只移动 DOM，避免重建 textarea 丢失焦点
    for (const id of ids) {
      const m = byId(id), el = layer.querySelector(`[data-id="${CSS.escape(id)}"]`);
      if (el) { el.style.left = m.x + "px"; el.style.top = m.y + "px"; }
    }
    drawEdges(); return;
  }
  if (linking) { linking.x = e.clientX; linking.y = e.clientY; drawEdges(); return; }
  if (box) {
    const p = screenToWorld(e.clientX, e.clientY);
    box.x2 = p.x; box.y2 = p.y;
    const x0 = Math.min(box.x, box.x2), x1 = Math.max(box.x, box.x2);
    const y0 = Math.min(box.y, box.y2), y1 = Math.max(box.y, box.y2);
    sel = new Set(nodes.filter((n) => {
      const w = n.w || DEF_W[n.type], h = heights.get(n.id) || 110;
      return n.x < x1 && n.x + w > x0 && n.y < y1 && n.y + h > y0;
    }).map((n) => n.id));
    const r = viewport.getBoundingClientRect();
    marquee.hidden = false;
    marquee.style.left = (x0 * view.k + view.x) + "px";
    marquee.style.top = (y0 * view.k + view.y) + "px";
    marquee.style.width = (x1 - x0) * view.k + "px";
    marquee.style.height = (y1 - y0) * view.k + "px";
    for (const el of layer.children) el.classList.toggle("sel", sel.has(el.dataset.id));
    return;
  }
}
function onUp(e) {
  if (drag?.pan) { viewport.classList.remove("panning"); scheduleSave(); drag = null; return; }
  if (drag?.id) { const moved = drag.moved; drag = null; if (moved) scheduleSave(); return; }
  if (linking) {
    const el = document.elementFromPoint(e.clientX, e.clientY)?.closest?.(".cv-node");
    const target = el?.dataset.id;
    if (target && target !== linking.source && !edges.some((x) => x.source === linking.source && x.target === target)) {
      const tgt = byId(target), src = byId(linking.source);
      if (tgt && src && tgt.type === "gen" && !tgt.busy && tgt.status !== "queued" && ["image", "video"].includes(src.type)) {
        Object.assign(tgt, { mode: "video", model: "" });
      }
      edges.push({ id: uid(), source: linking.source, target });
      commit(); toast(t("canvas.linked"), "ok");
    }
    linking = null; drawEdges(); return;
  }
  if (box) { box = null; marquee.hidden = true; render(); }
}
function onWheel(e) {
  e.preventDefault();
  const r = viewport.getBoundingClientRect();
  const px = e.clientX - r.left, py = e.clientY - r.top;
  const wx = (px - view.x) / view.k, wy = (py - view.y) / view.k;
  const k2 = clamp(view.k * (e.deltaY < 0 ? 1.12 : 1 / 1.12), MIN_K, MAX_K);
  view.x = px - wx * k2; view.y = py - wy * k2; view.k = k2;
  commit();
}
function zoomAt(f) {
  const r = viewport.getBoundingClientRect();
  const px = r.width / 2, py = r.height / 2;
  const wx = (px - view.x) / view.k, wy = (py - view.y) / view.k;
  const k2 = clamp(view.k * f, MIN_K, MAX_K);
  view.x = px - wx * k2; view.y = py - wy * k2; view.k = k2; commit();
}
function onDblClick(e) {
  if (e.target.closest(".cv-node") || e.target.closest(".cv-tools")) return;
  const p = screenToWorld(e.clientX, e.clientY);
  const menu = document.createElement("div");
  menu.className = "cv-menu board-add";
  menu.style.left = Math.max(4, Math.min(e.clientX, innerWidth-190)) + "px";
  menu.style.top = Math.max(4, Math.min(e.clientY, innerHeight-205)) + "px";
  const options = [
    ["create.mode.video", () => addNode("gen", p, {mode:"video"})],
    ["create.mode.image", () => addNode("gen", p, {mode:"image"})],
    ["canvas.text", () => addNode("text", p)],
    ["nav.gallery", () => openPicker(p)],
  ];
  for (const [key, action] of options) {
    const b = document.createElement("button");
    b.className = "cv-menu-item";
    b.textContent = t(key);
    b.onclick = () => { close(); action(); };
    menu.append(b);
  }
  function close() {
    menu.remove();
    document.removeEventListener("pointerdown", outside);
    document.removeEventListener("keydown", escape);
  }
  function outside(evt) { if (!menu.contains(evt.target)) close(); }
  function escape(evt) { if (evt.key === "Escape") close(); }
  document.addEventListener("pointerdown", outside);
  document.addEventListener("keydown", escape);
  document.body.append(menu);
  menu.firstChild.focus();
}
function onKey(e) {
  if (location.hash !== "#canvas") return;
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || e.target.isContentEditable;
  if (e.code === "Space" && !typing) { spaceDown = true; setMode("hand", true); e.preventDefault(); return; }
  if (typing) return;
  if ((e.key === "Delete" || e.key === "Backspace") && sel.size) { e.preventDefault(); delSelected(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(true); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") { e.preventDefault(); duplicate(); }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") { e.preventDefault(); sel = new Set(nodes.map((n) => n.id)); render(); }
  if (e.key === "Escape") { sel.clear(); render(); }
}

/* ================= 节点操作 ================= */
function addNode(type, p, extra = {}) {
  const n = {
    id: uid(), type, x: Math.round((p?.x ?? 40) / GRID) * GRID, y: Math.round((p?.y ?? 40) / GRID) * GRID,
    w: DEF_W[type], title: extra.title || "", text: extra.text || "", prompt: extra.prompt || "",
    target: document.body.classList.contains("cloud-gpu") ? "cloud" : "local", count: 1,
    mode: extra.mode || "image", path: extra.path || "", status: "", created: Date.now(), prompt_id: "",
  };
  nodes.push(n); sel = new Set([n.id]); commit(); return n;
}
function delNode(id) {
  nodes = nodes.filter((n) => n.id !== id);
  edges = edges.filter((e) => e.source !== id && e.target !== id);
  sel.delete(id);
}
function delSelected() {
  const ids = [...sel]; ids.forEach(delNode); sel.clear(); commit(); toast(tf("canvas.deleted", ids.length), "ok");
}
function duplicate() {
  const copies = [];
  for (const id of sel) {
    const n = byId(id); if (!n) continue;
    copies.push({ ...n, pending:[], status:"", busy:false, prompt_id:"", id: uid(), x: n.x + 28, y: n.y + 28, created: Date.now() });
  }
  nodes.push(...copies); sel = new Set(copies.map((n) => n.id)); commit();
}
function tidy() {
  if (!nodes.length) return;
  const sorted = [...nodes].sort((a, b) => (a.created || 0) - (b.created || 0));
  const cols = Math.max(1, Math.floor(viewport.getBoundingClientRect().width / 380));
  sorted.forEach((n, i) => {
    n.x = Math.round((60 + (i % cols) * 360) / GRID) * GRID;
    n.y = Math.round((60 + Math.floor(i / cols) * 230) / GRID) * GRID;
  });
  fitView(); commit(); toast(t("canvas.tidied"), "ok");
}
function fitView() {
  if (!nodes.length) { view = { x: 120, y: 90, k: 1 }; render(); return; }
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
  const xe = nodes.map((n) => n.x + (n.w || DEF_W[n.type])), ye = nodes.map((n) => n.y + (heights.get(n.id) || 110));
  const minX = Math.min(...xs) - 50, minY = Math.min(...ys) - 50, maxX = Math.max(...xe) + 50, maxY = Math.max(...ye) + 50;
  const r = viewport.getBoundingClientRect();
  const k = clamp(Math.min(r.width / (maxX - minX), r.height / (maxY - minY)), MIN_K, 1.2);
  view = { k, x: (r.width - (maxX - minX) * k) / 2 - minX * k, y: (r.height - (maxY - minY) * k) / 2 - minY * k };
  render();
}
function onNodeMenu(e, n) {
  e.stopPropagation();
  const menu = document.createElement("div");
  menu.className = "cv-menu";
  menu.style.cssText = `position:fixed;z-index:80;left:${e.clientX}px;top:${e.clientY}px`;
  const items = [
    [t("canvas.rename"), () => { const v = prompt(t("canvas.rename"), n.title || ""); if (v != null) { n.title = v.slice(0, 120); commit(); } }],
    [t("canvas.duplicate"), () => { sel = new Set([n.id]); duplicate(); }],
    [t("act.delete"), () => { sel = new Set([n.id]); delSelected(); }],
  ];
  for (const [label, fn] of items) {
    const b = document.createElement("button"); b.className = "cv-menu-item"; b.textContent = label;
    b.addEventListener("click", () => { fn(); menu.remove(); }); menu.appendChild(b);
  }
  menu.addEventListener("pointerdown", e => e.stopPropagation());
  document.body.appendChild(menu);
  setTimeout(() => document.addEventListener("pointerdown", () => menu.remove(), { once: true }), 0);
}

/* ================= 素材选择器 ================= */
let galleryItems = [], picked = new Set();
let pickerPosition;
async function openPicker(pos) {
  pickerPosition = pos && !pos.target ? pos : null;
  $("#cv-picker").hidden = false;
  const r = await api("/api/gallery?force=1");
  galleryItems = r.ok ? (r.items || []) : [];
  picked.clear(); renderPicker();
}
function renderPicker() {
  const q = ($("#cv-picker-search").value || "").trim().toLowerCase();
  const box = $("#cv-picker-grid");
  const list = galleryItems.filter((it) => !q || (it.name || "").toLowerCase().includes(q) || (it.path || "").toLowerCase().includes(q));
  box.innerHTML = list.length ? "" : `<div class="muted pad">${esc(t("gallery.empty"))}</div>`;
  for (const it of list) {
    const el = document.createElement("div");
    el.className = "cv-pick-item" + (picked.has(it.path) ? " picked" : "");
    el.dataset.path = it.path;
    const url = mediaUrl(it.path, { thumb: "1" });
    el.innerHTML = it.kind === "video"
      ? `<video src="${esc(url)}" muted preload="metadata"></video>`
      : `<img src="${esc(url)}" alt="${esc(it.name)}">`;
    el.addEventListener("click", () => {
      if (picked.has(it.path)) picked.delete(it.path); else picked.add(it.path);
      el.classList.toggle("picked", picked.has(it.path));
    });
    box.appendChild(el);
  }
}
function addPicked() {
  if (!picked.size) { toast(t("canvas.pick.none"), "err"); return; }
  const items = galleryItems.filter((it) => picked.has(it.path));
  items.forEach((it, i) => {
    const p = pickerPosition || centerWorld(null);
    addNode(it.kind === "video" ? "video" : "image", { x: p.x + (i % 4) * 320, y: p.y + Math.floor(i / 4) * 240 },
      { path: it.path, title: it.name });
  });
  $("#cv-picker").hidden = true;
  location.hash = "#canvas";
  if (!pickerPosition) requestAnimationFrame(fitView);
  toast(tf("canvas.added", items.length), "ok");
}

/* ================= 生成节点 ================= */
async function runGen(n) {
  if (n.status === "queued" || n.busy) return;
  const inputs = edges.filter(e => e.target === n.id).map(e => byId(e.source)).filter(Boolean);
  const prompt = [...inputs.filter(x => x.type === "text").map(x => x.text), n.prompt].join("\n").trim();
  if (!prompt) return toast(t("canvas.gen.need"), "err");
  if (inputs.some(x => !["text","image","video"].includes(x.type))) return toast(t("canvas.badInput"), "err");
  n.busy = true;
  const body = {prompt, model:n.model, mode:n.mode, count:n.count || 1, target:n.target || "local", images:[]};
  render();
  try {
    for (const x of inputs) {
      if (x.type === "image") body.images.push(x.path);
      if (x.type === "video") {
        const frame = await api("/api/video/last_frame", {method:"POST", body:{path:x.path}});
        if (!frame.ok) throw Error(frame.error);
        body.images.push(frame.frame);
      }
    }
    const r = await api("/api/canvas/generate", {method:"POST", body});
    if (!r.ok || !r.prompt_ids?.length) throw Error(r.error || r.msg || t("canvas.gen.fail"));
    Object.assign(n,{status:"queued", pending:r.prompt_ids, prompt_id:r.prompt_ids[0], endpoint:r.endpoint, failed:false});
    toast(t("canvas.gen.submitted"), "ok");
    setTimeout(checkResults, 500);
  } catch (err) {
    n.status = "error";
    toast(err.message, "err");
  } finally { delete n.busy; commit(); }
}

const checking = new Set();
function checkResults() {
  for (const n of nodes.filter(n => n.type === "gen" && n.status === "queued")) {
    for (const id of n.pending || []) {
      if (checking.has(id)) continue;
      checking.add(id);
      api("/api/canvas/result", {method:"POST", body:{id, target:n.target, endpoint:n.endpoint}})
        .then(r => {
          if (!nodes.includes(n) || !n.pending.includes(id)) return;
          if (!r.ok) {
            if (n.lastError !== r.error) toast(r.error, "err");
            n.lastError = r.error;
            return;
          }
          if (r.state === "queued") return;
          for (const item of r.outputs || []) {
            const i = edges.filter(e => e.source === n.id).length;
            const output = addNode(item.kind, {x:n.x+n.w+90, y:n.y+i*310}, {path:item.path,title:item.name});
            edges.push({id:uid(),source:n.id,target:output.id});
          }
          n.pending = n.pending.filter(x => x !== id);
          n.failed ||= r.state === "error";
          if (!n.pending.length) n.status = n.failed ? "error" : "done";
          commit();
        }).catch(() => {}).finally(() => checking.delete(id));
    }
  }
}
function onSSE(ev) {
  if (["execution_success","execution_error"].includes(ev.detail?.type)) checkResults();
}

/* ================= 保存 ================= */
function scheduleSave() {
  dirty = true;
  if (saveState) saveState.textContent = t("canvas.unsaved");
  clearTimeout(saveTimer); saveTimer = setTimeout(() => save(false), 900);
}
async function save(manual, sync) {
  clearTimeout(saveTimer);
  const payload = { version: 1, nodes, edges, view };
  const opts = { method: "POST", body: payload };
  if (sync) { navigator.sendBeacon("/api/canvas/save", JSON.stringify(payload)); return; }
  try {
    const r = await api("/api/canvas/save", opts);
    if (r.ok) {
      dirty = false;
      if (saveState) saveState.textContent = t("canvas.saved");
      if (manual) toast(t("canvas.saved"), "ok");
    }
  } catch { if (saveState) saveState.textContent = t("canvas.save.fail"); }
}
