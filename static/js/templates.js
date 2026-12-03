/* templates.js — 模板库：ComfyUI 官方 632 模板浏览/搜索/一键进编辑器 */
import { $, $$, api, toast, goto } from "./app.js";
/* 本文件局部变量 t=模板对象，故翻译函数用别名 tr/trf */
import { t as tr, tf as trf } from "./i18n.js";
import { warnMissingModels } from "./models.js";

let groups = [];
let curGroup = localStorage.getItem("tpl_fav_only") === "1" ? "fav" : "all";
let q = "";
let shown = 24;
let importing = false;
let favs = JSON.parse(localStorage.getItem("tpl_favs") || "[]");

const GROUP_ICON = {
  "Video": "", "Image": "", "Use Cases": "", "Audio": "",
  "3D Model": "", "LLM": "", "Image Tools": "", "Video Tools": "", "Node Basics": "",
};

export function initTemplates() {
  $("#tpl-search").addEventListener("input", (e) => { q = e.target.value.trim().toLowerCase(); shown = 24; renderCards(); });
  const favChip = document.createElement("button");
  favChip.className = "chip" + (curGroup === "fav" ? " active" : "");
  favChip.textContent = tr("tpl.fav");
  favChip.addEventListener("click", () => {
    curGroup = curGroup === "fav" ? "all" : "fav";
    favChip.classList.toggle("active", curGroup === "fav");
    shown = 24; renderCards();
  });
  document.querySelector(".page-head .head-tools").prepend(favChip);
  window.addEventListener("langchange", () => { favChip.textContent = tr("tpl.fav"); renderGroups(); renderCards(); });
  $("#tpl-more")?.addEventListener("click", () => { shown += 24; renderCards(); });
  load(); // 启动时预加载
  new MutationObserver(() => {
    if ($("#view-templates").classList.contains("active") && !groups.length) load();
  }).observe($("#view-templates"), { attributes: true, attributeFilter: ["class"] });
}

async function load() {
  const box = $("#tpl-body");
  box.innerHTML = `<div class="skeleton" style="height:200px"></div>`;
  const r = await api("/api/templates/index");
  if (!r.ok) {
    box.innerHTML = `<div class="empty"><div class="empty-ico"></div><p>${r.error}</p>
      <button class="btn" id="tpl-retry" style="margin-top:12px"><svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-9-9c2.5 0 4.8 1 6.4 2.6L21 8"/><path d="M21 3v5h-5"/></svg> ${tr("act.retry")}</button></div>`;
    box.querySelector("#tpl-retry").addEventListener("click", load);
    setTimeout(() => { if (!groups.length) load(); }, 5000); // 网络抖动自动重试一次
    return;
  }
  // 恢复被骨架屏替换掉的卡片容器
  box.innerHTML = `<div id="tpl-cards" class="tpl-grid"></div>`;
  groups = r.groups;
  renderGroups();
  renderCards();
}

function allTemplates() {
  const out = [];
  for (const g of groups) for (const t of g.templates) out.push({ ...t, group: g.title });
  return out;
}

function renderGroups() {
  const box = $("#tpl-groups");
  if (!box) return;
  const total = allTemplates().length;
  const row = (key, icon, label, count) =>
    `<div class="tpl-group-item${curGroup === key ? " active" : ""}" data-g="${key}">
       <span>${icon} ${label}</span><span class="muted">${count}</span></div>`;
  box.innerHTML =
    row("all", "", tr("tpl.all"), total) +
    groups.map((g) => row(g.title, GROUP_ICON[g.title] || "", g.title, g.templates.length)).join("");
  box.querySelectorAll(".tpl-group-item").forEach((el) => el.addEventListener("click", () => {
    curGroup = el.dataset.g;
    shown = 24;
    box.querySelectorAll(".tpl-group-item").forEach((x) => x.classList.toggle("active", x === el));
    renderCards();
  }));
}

function matchCount(gtitle) {
  if (curGroup !== "all" && curGroup !== gtitle) return 0;
  return 1;
}

function renderCards() {
  let grid = $("#tpl-cards");
  if (!grid) { // 容器被骨架/错误态覆盖时自愈
    const box = $("#tpl-body");
    if (!box) return;
    box.innerHTML = `<div id="tpl-cards" class="tpl-grid"></div>`;
    grid = box.firstChild;
  }
  const all = allTemplates();
  const list = all.filter((t) => {
    if (curGroup === "fav" && !favs.includes(t.name)) return false;
    if (curGroup !== "all" && curGroup !== "fav" && t.group !== curGroup) return false;
    if (!q) return true;
    return (t.title + " " + t.description + " " + (t.models || []).join(" ") + " " + (t.tags || []).join(" ")).toLowerCase().includes(q);
  });
  $("#tpl-count").textContent = trf("tpl.count", list.length);
  const shownList = list.slice(0, shown);
  grid.innerHTML = shownList.length ? "" : `<div class="empty" style="column-span:all"><div class="empty-ico"></div><p>${tr("empty.templates.search")}</p></div>`;
  for (const t of shownList) {
    const card = document.createElement("div");
    card.className = "tpl-card";
    const badge = (t.models || []).slice(0, 2).map((m) => `<span class="tpl-badge vendor">${m}</span>`).join("");
    const tags = (t.tags || []).slice(0, 2).map((tg) => `<span class="tpl-badge">${tg}</span>`).join("");
    const preview = `/api/templates/preview?name=${encodeURIComponent(t.name)}&ext=${t.mediaSubtype || "webp"}`;
    const isFav = favs.includes(t.name);
    card.innerHTML = `
      <div class="tpl-thumb"><div class="tpl-ph"><span>${t.title.slice(0, 1)}</span></div>
        <img class="tpl-img" src="${preview}" loading="lazy" onerror="this.remove()">
        <button class="tpl-fav" data-n="${t.name}">${isFav ? "" : ""}</button>
        <div class="tpl-badges">${badge}${tags}</div></div>
      <div class="tpl-info">
        <div class="tpl-title" title="${t.title}">${t.title}</div>
        <div class="tpl-desc">${t.description.slice(0, 90)}${t.description.length > 90 ? "…" : ""}</div>
      </div>`;
    card.querySelector(".tpl-fav").addEventListener("click", (e) => {
      e.stopPropagation();
      const n = e.target.dataset.n;
      favs = favs.includes(n) ? favs.filter((x) => x !== n) : [...favs, n];
      localStorage.setItem("tpl_favs", JSON.stringify(favs));
      e.target.textContent = favs.includes(n) ? "" : "";
    });
    card.addEventListener("click", () => openTemplate(t));
    grid.appendChild(card);
  }
  const old = $("#tpl-more-inline");
  if (old) old.remove();
  if (list.length > shown) {
    const btn = document.createElement("button");
    btn.id = "tpl-more-inline";
    btn.className = "btn";
    btn.style.cssText = "margin:10px auto;display:block";
    btn.innerHTML = '<svg class="ico" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>' + " ";
    btn.appendChild(document.createTextNode(trf("misc.load.more.n", list.length - shown)));
    btn.addEventListener("click", () => { shown += 24; renderCards(); });
    grid.appendChild(btn);
  }
}

async function openTemplate(t) {
  if (importing) return;
  importing = true;
  toast(trf("tpl.pulling", t.title));
  try {
    const r = await api("/api/templates/workflow", { method: "POST", body: { name: t.name } });
    if (!r.ok) { toast(r.error, "err"); return; }
    if (r.format === "api") {
      localStorage.setItem("pendingImport", JSON.stringify({ api: r.api, name: t.title.slice(0, 40) }));
    } else {
      localStorage.setItem("pendingImportUI", JSON.stringify({ ui: r.ui, name: t.title.slice(0, 40) }));
      toast(tr("tpl.uifail"), "err");
    }
    if (r.warnings?.length) toast(r.warnings[0], "err");
    if (r.missing_models?.length) warnMissingModels(r.missing_models);
    goto("editor");
    document.dispatchEvent(new CustomEvent("templates-import"));
  } finally {
    importing = false;
  }
}
