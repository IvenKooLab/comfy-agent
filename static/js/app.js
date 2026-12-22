/* app.js — 核心：API 封装、路由、SSE、Toast、全局状态 */
import { initGallery, galleryRefresh, openLightboxPublic } from "./gallery.js";
import { initEditor } from "./editor.js";
import { initCanvas } from "./canvas.js";
import { initRuns, runsOnSSE } from "./runs.js";
import { initMisc } from "./misc.js";
import { initModels } from "./models.js";
import { initCreate, refreshFeed } from "./create.js";
import { initDocs } from "./docs.js";
import { initLauncher } from "./launcher.js";
import { initPipeline } from "./pipeline.js";
import { initTemplates } from "./templates.js";
import { initHelp } from "./help.js";
import { applyI18n, t, tf } from "./i18n.js";

export function $(sel) { return document.querySelector(sel); }
export function $$(sel) { return [...document.querySelectorAll(sel)]; }

export async function api(path, opts = {}) {
  const isForm = opts.raw === true && opts.body instanceof FormData;
  const r = await fetch(path, {
    method: opts.method || "GET",
    headers: isForm ? {} : { "Content-Type": "application/json" },
    body: opts.body ? (isForm ? opts.body : JSON.stringify(opts.body)) : undefined,
  });
  const data = await r.json().catch(() => ({ ok: false, error: t("err.parse.fail") }));
  if (!r.ok && !data.error) data.error = `HTTP ${r.status}`;
  return data;
}

export function toast(msg, type = "") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => {
    el.classList.add("out");
    setTimeout(() => el.remove(), 180);
  }, 4200);
}

export function fmtSize(n) {
  if (n == null) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return n.toFixed(i ? 1 : 0) + u[i];
}
export function fmtTime(ts) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const pad = (x) => String(x).padStart(2, "0");
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return `${t("time.today")} ${hm}`;
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`;
}
export function mediaUrl(path, extra = {}) {
  const q = new URLSearchParams({ path, ...extra });
  return "/api/media?" + q.toString();
}

/* ---------- 路由 ---------- */
const views = ["create", "gallery", "editor", "canvas", "templates", "docs", "help", "runs", "pipeline", "launcher", "models", "obsidian", "agent", "settings"];
export function goto(view) {
  if (!views.includes(view)) return;
  location.hash = "#" + view;
}
function applyHash() {
  const raw = (location.hash || "#create").slice(1);
  // 「关于」没有独立页面：#about = 创作页 + 弹层（README 截图走这条直达链接）
  const about = raw === "about";
  const v = views.includes(raw) ? raw : "create";
  $$(".view").forEach((el) => el.classList.toggle("active", el.id === "view-" + v));
  $$(".nav-item").forEach((el) => el.classList.toggle("active", el.dataset.view === v));
  const am = $("#about-modal");
  if (am) am.hidden = !about;
  if (v === "gallery") galleryRefresh(false);
  else {
    const bb = $("#batch-bar");
    if (bb && !bb.hidden && v !== "gallery") bb.hidden = true; // 批量操作只在画廊生效
  }
  if (v === "create") refreshFeed();
  const tt = $("#to-top");
  if (tt) tt.classList.toggle("show", v === "gallery");
}
window.addEventListener("hashchange", applyHash);

/* ---------- SSE 实时事件 ---------- */
let es = null;
function connectSSE() {
  es = new EventSource("/api/events");
  es.onmessage = (e) => {
    let ev = {};
    try { ev = JSON.parse(e.data); } catch { return; }
    const ty = ev.type, d = ev.data || {};
    if (ty === "comfy_status") setComfyDot(!!d.online);
    if (ty === "force_reload") location.reload();
    if (ty === "watchdog") {
      const phase = d.phase;
      if (phase === "down") toast(t("wd.toast.down"), "err");
      if (phase === "restart") toast(d.ok ? t("wd.toast.restart.ok") : t("wd.toast.restart.fail") + (d.msg || ""), d.ok ? "ok" : "err");
      if (phase === "resumed") toast(tf("wd.toast.resumed", d.count), "ok");
    }
    if (ty === "execution_success" || ty === "execution_error" || ty === "execution_cached") {
      setTimeout(() => galleryRefresh(true), 1500);
    }
    if (ty === "execution_error") toast(t("toast.task.fail"), "err");
    runsOnSSE(ev);
    document.dispatchEvent(new CustomEvent("sse", { detail: ev }));
  };
  es.onerror = () => { /* EventSource 会自动重连 */ };
}

let comfyOnline = null;
let offlineToasted = false;
window.addEventListener("langchange", () => {
  if (comfyOnline === null) return;
  setComfyDot._force = true;
  setComfyDot(comfyOnline);
});
export function setComfyDot(on) {
  if (/[?&]noffline/.test(location.search)) on = true;  // README 截图模式：演示在线态
  if (on === comfyOnline && !setComfyDot._force) return;
  comfyOnline = on;
  setComfyDot._force = false;
  $("#comfy-dot").className = "dot " + (on ? "on" : "off");
  $("#comfy-dot-text").textContent = on ? t("status.online") : t("status.offline");
  document.body.classList.toggle("comfy-offline", !on);
  if (!on && !offlineToasted) { toast(t("toast.offline"), "err"); offlineToasted = true; }
  if (on) offlineToasted = false;
}

/* ---------- 硬件状态条（2s 轮询） ---------- */
const fmtGB = (b) => (b / 1073741824).toFixed(1) + "G";
function hwLoop() {
  const upd = async () => {
    try {
      const h = await (await fetch("/api/hardware")).json();
      if (!h.ok) return;
      const g = h.gpu;
      $("#hw-gpu-name").textContent = g?.name || "GPU";
      if (g?.vram_total) {
        const used = g.vram_used != null ? g.vram_used : (g.vram_total - (g.vram_free || 0));
        $("#hw-vram-fill").style.width = Math.min(100, used / g.vram_total * 100) + "%";
        $("#hw-vram-text").textContent = fmtGB(used) + " / " + fmtGB(g.vram_total);
      } else {
        $("#hw-vram-text").textContent = "—";
      }
      $("#hw-util-text").textContent = g?.util != null ? Math.round(g.util) + "%" : "—";
      const tEl = $("#hw-temp-text");
      tEl.textContent = g?.temp != null ? Math.round(g.temp) + "°C" : "—";
      tEl.classList.toggle("hot", g?.temp != null && g.temp >= 83);
      if (h.ram?.total) {
        const used = h.ram.total - (h.ram.free || 0);
        $("#hw-ram-fill").style.width = Math.min(100, used / h.ram.total * 100) + "%";
        $("#hw-ram-text").textContent = fmtGB(used) + " / " + fmtGB(h.ram.total);
      } else {
        $("#hw-ram-text").textContent = "—";
      }
      $("#hw-queue-text").textContent = h.queue ?? 0;
    } catch { /* 服务未就绪时静默 */ }
  };
  upd();
  setInterval(upd, 2000);
}

// version comes from /api/status (VERSION file), see misc.js initAbout

/* ---------- 全局快捷键 ---------- */
const VIEW_KEYS = { "0": "canvas", "1": "create", "2": "gallery", "3": "editor", "4": "runs", "5": "pipeline", "6": "launcher", "7": "obsidian", "8": "agent", "9": "models" };
document.addEventListener("keydown", (e) => {
  if (isTypingTarget(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
  if (VIEW_KEYS[e.key]) goto(VIEW_KEYS[e.key]);
  if (e.key === "/") {
    e.preventDefault();
    goto("gallery");
    setTimeout(() => $("#g-search")?.focus(), 80);
  }
});
const isTypingTarget = (t) => ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName);

/* ---------- 命令面板 Ctrl+K ---------- */
let cmdkItems = [];
function initCmdk() {
  const box = $("#cmdk"), input = $("#cmdk-input"), list = $("#cmdk-list");
  const open = async () => {
    box.hidden = false; input.value = ""; renderCmdk("");
    input.focus();
  };
  const close = () => { box.hidden = true; };
  const buildItems = async () => {
    const items = [];
    const labels = { create: t("cmd.goto.create"), gallery: t("cmd.goto.gallery"), editor: t("cmd.goto.editor"), canvas: t("nav.canvas"), templates: t("cmd.goto.templates"), docs: t("nav.docs"), help: t("cmd.goto.help"), runs: t("cmd.goto.runs"), pipeline: t("cmd.goto.pipeline"), launcher: t("cmd.goto.launcher"), models: t("cmd.goto.models"), obsidian: t("cmd.goto.obsidian"), agent: t("cmd.goto.agent"), settings: t("cmd.goto.settings") };
    for (const v of views) items.push({ label: labels[v], key: t("cmd.pages"), run: () => goto(v) });
    try {
      const r = await api("/api/workflows");
      for (const wf of (r.workflows || [])) items.push({
        label: tf("cmd.runwf", wf.name), key: t("cmd.cat.wf"),
        run: async () => {
          const rr = await api("/api/prompt", { method: "POST", body: { name: wf.name, prompt: wf.api, times: 1 } });
          toast(rr.msg || rr.error, rr.ok ? "ok" : "err");
          if (rr.ok) goto("runs");
        },
      });
    } catch { }
    items.push({ label: t("cmd.interrupt"), key: t("cmd.cat.action"), run: async () => { await api("/api/interrupt", { method: "POST", body: {} }); toast(t("toast.interrupt.sent"), "ok"); } });
    items.push({ label: t("runs.clear"), key: t("cmd.cat.action"), run: async () => { await api("/api/clear_queue", { method: "POST", body: {} }); toast(t("toast.queue.cleared"), "ok"); } });
    return items;
  };
  const renderCmdk = (q) => {
    q = q.trim().toLowerCase();
    list.innerHTML = "";
    cmdkItems.filter((i) => !q || i.label.toLowerCase().includes(q)).slice(0, 12).forEach((i, idx) => {
      const el = document.createElement("div");
      el.className = "cmdk-item" + (idx === 0 ? " hot" : "");
      el.innerHTML = `<span>${i.label}</span><span class="k">${i.key}</span>`;
      el.addEventListener("click", () => { close(); i.run(); });
      list.appendChild(el);
    });
  };
  document.addEventListener("keydown", async (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (box.hidden) { open(); cmdkItems = await buildItems(); renderCmdk(input.value); }
      else close();
    }
    if (e.key === "Escape" && !box.hidden) close();
  });
  input.addEventListener("input", () => renderCmdk(input.value));
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      const first = list.querySelector(".cmdk-item");
      if (first) { close(); first.click(); }
    }
  });
  box.addEventListener("click", (e) => { if (e.target.id === "cmdk") close(); });
}

/* ---------- 启动 ---------- */
window.addEventListener("error", (e) => {
  if (!window.__bootError) window.__bootError = (e.message || "") + " @" + (e.filename || "") + ":" + (e.lineno || "");
});
/* ---------- 服务重启自愈：后端未就绪时显示等待页并自动恢复 ---------- */
async function waitServerAndBoot() {
  try {
    await fetch("/api/status", { cache: "no-store" });
  } catch {
    document.body.innerHTML = `<div style="position:fixed;inset:0;background:#08090d;color:#a8aec2;display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:system-ui,sans-serif;gap:14px;z-index:999">
      <div style="font-size:40px"></div>
      <div style="font-size:15px;color:#f0f2f8">${t("heal.title")}</div>
      <div style="font-size:12px">${t("heal.sub")}</div></div>`;
    for (;;) {
      await new Promise((r) => setTimeout(r, 2000));
      try { await fetch("/api/status", { cache: "no-store" }); break; } catch { }
    }
    location.reload();
    return;
  }
  boot();
}
async function boot() {
  try {
    applyI18n(); window.__step = "applyI18n";
    initCreate(); window.__step = "initCreate";
    initGallery(); window.__step = "initGallery";
    initEditor(); window.__step = "initEditor";
    initCanvas(); window.__step = "initCanvas";
    initTemplates();
    initHelp(); window.__step = "initTemplates";
    initRuns(); window.__step = "initRuns";
    initDocs();
    initLauncher(); window.__step = "initLauncher";
    initModels(); window.__step = "initModels";
    initPipeline(); window.__step = "initPipeline";
    initMisc(); window.__step = "initMisc";
    applyHash(); window.__step = "applyHash";
    if (!/[?&]nosse/.test(location.search)) { connectSSE(); window.__step = "connectSSE"; }
    hwLoop(); window.__step = "hwLoop";
    initCmdk(); window.__step = "initCmdk";
    $("#nav-about")?.addEventListener("click", () => { $("#about-modal").hidden = false; });
    const st = await api("/api/status");
    setComfyDot(st.comfy_online);
  } catch (err) {
    window.__bootError = (err && err.stack) || String(err);
    console.error("[ComfyAgent] boot failed:", err);
    const box = $("#app");
    if (box) {
      const el = document.createElement("div");
      el.style.cssText = "position:fixed;top:60px;left:212px;z-index:300;max-width:520px;background:#2a1418;border:1px solid var(--err);border-radius:12px;padding:14px 16px;font-size:12px;color:#ffd9df;white-space:pre-wrap";
      el.textContent = tf("err.init", (err && err.message) || err);
      document.body.appendChild(el);
    }
  }
}
waitServerAndBoot();
