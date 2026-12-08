"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
let selectedFiles = [];
let pollTimer = null, elapsedTimer = null, startTs = 0;
let engineOk = true;   // IA incluída: só fica false quando as análises do plano acabam
let proOk = true;      // (nome antigo) mesmo sinal, usado por Raio-X, Transações e Investidas PE

// ---------- ícones (SVG de linha, minimalista — herdam a cor via currentColor) ----------
const ICONS = {
  clipboardCheck:"M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2M9 2h6a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1zM9 14l2 2 4-4",
  activity:"M22 12h-4l-3 9L9 3l-3 9H2",
  home: "M3 11l9-7 9 7M5.5 9.8V20h13V9.8",
  upload: "M12 15V4M8 8l4-4 4 4M5 15v4h14v-4",
  chart: "M5 20V11M12 20V5M19 20v-6M4 20h16",
  refresh: "M4 8h12l-3-3M20 16H8l3 3",
  shield: "M12 3l7 2.6v5.4c0 4.2-3 7-7 8.5-4-1.5-7-4.3-7-8.5V5.6z",
  search: "M10.5 16a5.5 5.5 0 100-11 5.5 5.5 0 000 11zM15 15l5 5",
  briefcase: "M4 8h16v11H4zM9 8V6a2 2 0 012-2h2a2 2 0 012 2v2M4 13h16",
  clock: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 7.5V12l3 2",
  settings: "M12.22 2h-.44a2 2 0 00-2 2v.18a2 2 0 01-1 1.73l-.43.25a2 2 0 01-2 0l-.15-.08a2 2 0 00-2.73.73l-.22.38a2 2 0 00.73 2.73l.15.1a2 2 0 011 1.72v.51a2 2 0 01-1 1.74l-.15.09a2 2 0 00-.73 2.73l.22.38a2 2 0 002.73.73l.15-.08a2 2 0 012 0l.43.25a2 2 0 011 1.73V20a2 2 0 002 2h.44a2 2 0 002-2v-.18a2 2 0 011-1.73l.43-.25a2 2 0 012 0l.15.08a2 2 0 002.73-.73l.22-.39a2 2 0 00-.73-2.73l-.15-.08a2 2 0 01-1-1.74v-.5a2 2 0 011-1.74l.15-.09a2 2 0 00.73-2.73l-.22-.38a2 2 0 00-2.73-.73l-.15.08a2 2 0 01-2 0l-.43-.25a2 2 0 01-1-1.73V4a2 2 0 00-2-2zM12 15a3 3 0 100-6 3 3 0 000 6z",
  download: "M12 4v10M8 11l4 4 4-4M5 19h14",
  external: "M15 5h4v4M19 5l-8 8M12 5H6a1 1 0 00-1 1v12a1 1 0 001 1h12a1 1 0 001-1v-6",
  chevronDown: "M6 9l6 6 6-6",
  filter: "M4 5h16l-6 7.5V19l-4-2v-4.5z",
  sort: "M7 4v16M4 17l3 3 3-3M17 20V4M14 7l3-3 3 3",
  folder: "M4 6h5l2 2h9v11H4z",
  spark: "M12 4l1.6 4.4L18 10l-4.4 1.6L12 16l-1.6-4.4L6 10l4.4-1.6z",
  x: "M6 6l12 12M18 6L6 18",
  check: "M5 12.5l4 4 10-10",
  plug: "M12 3v6M8 9h8v3a4 4 0 01-8 0zM12 16v5",
  alert: "M12 3l9 16H3zM12 10v4M12 17h.01",
  file: "M7 3h7l4 4v14H7zM14 3v4h4",
  arrowRight: "M5 12h14M13 6l6 6-6 6",
  table: "M4 6h16v13H4zM4 10.5h16M9.5 10.5V19",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6",
  building: "M4 21V5l8-2v18M12 21V9l8 2v10M4 21h16M7 8h1M7 12h1M7 16h1M16 13h1M16 17h1",
  user: "M12 12a4 4 0 100-8 4 4 0 000 8zM5 20a7 7 0 0114 0",
  star: "M12 3.5l2.6 5.6 6 .6-4.5 4 1.3 5.9L12 16.9 6.6 19.6l1.3-5.9-4.5-4 6-.6z",
  columns: "M4 5h4.5v14H4zM9.75 5h4.5v9h-4.5zM15.5 5H20v11h-4.5z",
  note: "M5 4h14v12l-4 4H5zM15 20v-4h4M8.5 9h7M8.5 12.5h4.5",
  merge: "M7 4v5a5 5 0 005 5h0a5 5 0 015 5v1M17 4v5a5 5 0 01-2.2 4.1M4 7l3-3 3 3",
  eye: "M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12zM12 14.8a2.8 2.8 0 100-5.6 2.8 2.8 0 000 5.6z",
  target: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 16.5a4.5 4.5 0 100-9 4.5 4.5 0 000 9zM12 12.5a.5.5 0 100-1 .5.5 0 000 1z",
  users: "M9 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM2.5 20a6.5 6.5 0 0113 0M15.5 4.6a3.5 3.5 0 010 6.3M17.5 13.6A6.5 6.5 0 0121.5 20",
  eyeOff: "M4 4l16 16M9.9 5.7A9.6 9.6 0 0112 5.5c6 0 9.5 6.5 9.5 6.5a17 17 0 01-3.2 3.9M6.4 7.3A16.6 16.6 0 002.5 12S6 18.5 12 18.5a9.4 9.4 0 004.2-1M10 10.2a2.8 2.8 0 003.9 3.9",
  // Brokers: canais de contato e direção da conversa
  mail: "M4 6h16v12H4zM4 7l8 6 8-6",
  phone: "M6.5 3.5h3l1.5 4-2 1.3a10 10 0 005.2 5.2l1.3-2 4 1.5v3a2 2 0 01-2.2 2A16 16 0 014.5 5.7a2 2 0 012-2.2z",
  chat: "M5 5h14v10H10l-4 4v-4H5zM8.5 9.5h7M8.5 12h4.5",
  send: "M4 12l16-7-5.5 15-3-6.5zM11.5 13.5L20 5",
  inbox: "M4 13l2.5-8h11L20 13v6H4zM4 13h4.5l1 2.5h5l1-2.5H20",
  link: "M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1",
  calendar: "M5 6h14v14H5zM5 10h14M9 4v4M15 4v4",
  pause: "M9 6v12M15 6v12",
  linkedin: "M5 4h14a1 1 0 011 1v14a1 1 0 01-1 1H5a1 1 0 01-1-1V5a1 1 0 011-1zM8 10.5V16M8 8v.01M11.5 16v-5.5M11.5 13a2.2 2.2 0 014.5 0V16",
};
function ic(name, size = 17, w = 1.7) {
  const d = ICONS[name]; if (!d) return "";
  return `<svg class="ic" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
}
window.ic = ic;

// ---------- estados vazios + skeletons de carregamento ----------
function emptyState(icon, title, desc) {
  return `<div class="empty"><div class="empty-ic">${ic(icon, 22)}</div>`
    + `<div class="empty-t">${title}</div>`
    + (desc ? `<div class="empty-d">${desc}</div>` : "") + `</div>`;
}
function skelRows(n = 3) {
  let s = "";
  for (let i = 0; i < n; i++) s += `<div class="skel skel-row"></div>`;
  return `<div class="skel-wrap">${s}</div>`;
}
window.emptyState = emptyState; window.skelRows = skelRows;

// ---------- cancelar / refazer análises ----------
async function cancelJob(id, btn) {
  if (btn) { btn.disabled = true; btn.textContent = "Cancelando…"; }
  try { await fetch("/api/job/" + id + "/cancel", { method: "POST" }); } catch (e) {}
}
// injeta um botão "Cancelar" no cabeçalho do run card enquanto o job roda
function addCancelBtn(headSel, id) {
  const head = $(headSel); if (!head) return;
  head.querySelector(".cancel-run")?.remove();
  const b = document.createElement("button");
  b.type = "button"; b.className = "cancel-run";
  b.innerHTML = ic("x", 13) + " Cancelar";
  b.onclick = () => cancelJob(id, b);
  head.appendChild(b);
}
function rmCancelBtn(headSel) { const h = $(headSel); if (h) h.querySelector(".cancel-run")?.remove(); }
// injeta "Tentar de novo" logo após o box de erro — re-dispara o botão principal do fluxo
function addRetry(errEl, mainBtnSel) {
  if (!errEl || !errEl.parentNode) return;
  errEl.parentNode.querySelector(".retry-run")?.remove();
  const b = document.createElement("button");
  b.type = "button"; b.className = "cta small ghost retry-run";
  b.innerHTML = ic("refresh", 14) + " Tentar de novo";
  b.onclick = () => { b.remove(); const m = $(mainBtnSel); if (m) { m.disabled = false; m.click(); } };
  errEl.insertAdjacentElement("afterend", b);
}
// avisa antes de recarregar/sair com uma análise em andamento (spinner visível)
window.addEventListener("beforeunload", (e) => {
  if (document.querySelector(".runcard:not(.hidden) .ring:not(.hidden)")) {
    e.preventDefault(); e.returnValue = "";
  }
});

// ---------- enriquecimento RFB (dados oficiais do CNPJ, grátis) ----------
function renderRfb(cardSel, d) {
  const card = $(cardSel); if (!card) return;
  const socios = (d.socios || []).slice(0, 6).map((s) =>
    `<span class="rfb-socio">${esc(s.nome || "")}${s.qual ? " · " + esc(s.qual) : ""}</span>`).join("");
  const meta = [d.porte, d.situacao, d.uf].filter(Boolean).map(esc).join(" · ");
  const cap = d.capital_social ? " · capital R$ " + Number(d.capital_social).toLocaleString("pt-BR") : "";
  const regime = d.regime ? `<span class="rfb-tag">${esc(d.regime)}</span>` : "";
  card.innerHTML =
    `<div class="rfb-h">${ic("shield", 14)}<b>${esc(d.razao_social || "")}</b>${regime}` +
    `<span class="rfb-src">${esc(d.fonte || "Receita Federal")}</span></div>` +
    (d.nome_fantasia ? `<div class="rfb-sub">${esc(d.nome_fantasia)}</div>` : "") +
    (d.cnae ? `<div class="rfb-row">${ic("briefcase", 13)}<span>${esc(d.cnae)}</span></div>` : "") +
    (meta ? `<div class="rfb-row">${ic("file", 13)}<span>${meta}${cap}</span></div>` : "") +
    (socios ? `<div class="rfb-row">${ic("user", 13)}<span class="rfb-socios">${socios}</span></div>` : "");
  card.classList.remove("hidden");
}
function wireRfb(inputSel, cardSel, nameSel) {
  const inp = $(inputSel); if (!inp) return;
  let timer = null, last = "";
  inp.addEventListener("input", () => {
    const d = (inp.value || "").replace(/\D/g, "");
    const card = $(cardSel);
    if (d.length !== 14) { card.classList.add("hidden"); last = ""; return; }
    if (d === last) return;
    last = d;
    clearTimeout(timer);
    timer = setTimeout(async () => {
      card.classList.remove("hidden");
      card.innerHTML = `<div class="rfb-loading">${ic("refresh", 13)} Consultando a Receita Federal…</div>`;
      try {
        const r = await fetch("/api/cnpj/" + d);
        if (!r.ok) throw new Error();
        const j = await r.json();
        renderRfb(cardSel, j);
        const nm = $(nameSel);
        if (nm && !nm.value.trim() && j.razao_social) nm.value = j.razao_social;
      } catch (e) { card.classList.add("hidden"); }
    }, 500);
  });
}
wireRfb("#cnpjInput", "#cnpjRfb", "#cnpjName");
wireRfb("#lgCnpj", "#lgRfb", "#lgName");

const TAB_ICON = { inicio: "home", brokers: "users", pipeline: "columns", analyze: "upload", study: "chart", peers: "refresh",
  legal: "shield", screening: "search", pedeals: "briefcase", history: "clock", settings: "settings" };
function paintTabIcons() {
  $$(".tab").forEach((t) => { const k = TAB_ICON[t.dataset.tab]; if (k && !t.querySelector(".ic")) t.insertAdjacentHTML("afterbegin", ic(k, 16)); });
}
// pinta qualquer [data-ic] estático do HTML (botões, banners, setas) — mantém o HTML limpo
function paintDataIcons(root = document) {
  root.querySelectorAll("[data-ic]").forEach((e) => {
    if (e.querySelector(".ic")) return;
    const sz = e.dataset.icSize ? +e.dataset.icSize : 15;
    e.insertAdjacentHTML("afterbegin", ic(e.dataset.ic, sz));
  });
}
paintTabIcons();
paintDataIcons();

// ---------- barra de progresso SUAVE (sobe gradual, sem saltos nem travas) ----------
// O backend reporta progresso em saltos (5% → 75%) e fica parado enquanto pesquisa.
// Aqui a barra sobe ~1% por vez, usa o valor do backend só como piso, segue subindo
// devagar (assíntota) mesmo com o backend travado, e só chega a 100% ao concluir.
function SmoothBar(fillSel, pctSel) {
  let shown = 0, floor = 0, done = false, timer = null, t0 = 0;
  const CAP = 95, TAU = 70;
  const paint = () => {
    const v = Math.max(0, Math.min(100, Math.floor(shown)));
    const f = document.querySelector(fillSel); if (f) f.style.width = v + "%";
    const p = document.querySelector(pctSel); if (p) p.textContent = v + "%";
  };
  const tick = () => {
    if (done) return;
    const el = (Date.now() - t0) / 1000;
    // creep puramente temporal: sempre sobe, ~1.3%/s no início e desacelera até ~CAP.
    // Nunca trava e nunca pula. O valor do backend NÃO mexe na barra (só o texto de etapa).
    const goal = CAP * (1 - Math.exp(-el / TAU));
    if (shown < goal) { shown = Math.min(goal, shown + 1.2); paint(); }
  };
  return {
    start() { shown = 0; floor = 0; done = false; t0 = Date.now(); clearInterval(timer); timer = setInterval(tick, 220); paint(); },
    to() {},                                 // ignorado de propósito (barra é só temporal)
    finish() { done = true; clearInterval(timer); shown = 100; paint(); },
    stop() { done = true; clearInterval(timer); },
  };
}
const barMain = SmoothBar("#progressFill", "#progressPct");
const barS = SmoothBar("#sFill", "#sPct");
const barP = SmoothBar("#pFill", "#pPct");
const barPe = SmoothBar("#peFill", "#pePct");
const barLg = SmoothBar("#lgFill", "#lgPct");

// ---------- notificações (toasts) ----------
// Avisos no canto inferior direito (Notyf, static/vendor). Mesma chamada em todo o app: toast(msg, '' | 'ok' | 'err').
// Sem a biblioteca, cai no aviso simples de antes.
let NOTYF = null;
function notyf() {
  if (NOTYF || !window.Notyf) return NOTYF;
  NOTYF = new Notyf({
    duration: 3200, ripple: false, dismissible: true,
    position: { x: "right", y: "bottom" },
    types: [
      { type: "success", className: "sf-ny sf-ny-ok", icon: false },
      { type: "error", className: "sf-ny sf-ny-err", icon: false, duration: 5600 },
      { type: "info", className: "sf-ny sf-ny-info", icon: false },
    ],
  });
  return NOTYF;
}
function toast(msg, type) {                 // type: '' | 'ok' | 'err'
  const n = notyf();
  if (n) {
    const icon = type === "ok" ? ic("check", 16) : type === "err" ? ic("alert", 16) : ic("spark", 16);
    n.open({ type: type === "ok" ? "success" : type === "err" ? "error" : "info",
      message: `<span class="sf-ny-ic">${icon}</span><span class="sf-ny-msg">${esc(msg)}</span>` });
    return;
  }
  let c = document.getElementById("toastWrap");
  if (!c) { c = document.createElement("div"); c.id = "toastWrap"; c.className = "toast-wrap"; document.body.appendChild(c); }
  const icon = type === "ok" ? ic("check", 15) : type === "err" ? ic("alert", 15) : ic("spark", 15);
  const t = document.createElement("div");
  t.className = "toast" + (type ? " toast-" + type : "");
  t.innerHTML = icon + `<span>${esc(msg)}</span>`;
  c.appendChild(t);
  setTimeout(() => t.classList.add("show"), 20);   // setTimeout (não rAF) — dispara mesmo oculto
  setTimeout(() => { t.classList.remove("show"); setTimeout(() => t.remove(), 300); }, type === "err" ? 4800 : 2600);
}
window.toast = toast;

async function copyText(text, okMsg) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      document.execCommand("copy"); ta.remove();
    }
    toast(okMsg || "Copiado", "ok");
  } catch (e) { toast("Não consegui copiar", "err"); }
}

// ---------- atalhos de teclado ----------
const TAB_ORDER = ["inicio", "pipeline", "analyze", "study", "peers", "legal", "screening", "pedeals", "history", "settings"];
function triggerActiveCTA() {
  const panel = document.querySelector(".panel.active"); if (!panel) return;
  const btn = panel.querySelector(".cta:not(.small):not([disabled])");
  if (btn) btn.click();
}
document.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toUpperCase();
  const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target.isContentEditable;
  if ((e.ctrlKey || e.metaKey) && e.key >= "1" && e.key <= "9") {
    const t = TAB_ORDER[+e.key - 1]; if (t) { e.preventDefault(); switchTab(t); } return;
  }
  if ((e.ctrlKey || e.metaKey) && (e.key === "Enter" || e.key === "\n")) { e.preventDefault(); triggerActiveCTA(); return; }
  if (e.key === "Escape") {
    if (closeShortcutHelp()) { e.preventDefault(); return; }
    const cancel = document.querySelector(".runcard:not(.hidden) .cancel-run");
    if (cancel) { e.preventDefault(); cancel.click(); return; }
    return;
  }
  if (typing) return;
  if (e.key === "/") {
    const h = $("#histSearch");
    if (h && document.querySelector("#tab-history.active")) { e.preventDefault(); h.focus(); }
    return;
  }
  if (e.key === "?") { e.preventDefault(); toggleShortcutHelp(); }
});
const SHORTCUTS = [
  ["Ctrl + 1…9", "Trocar de aba"],
  ["Ctrl + Enter", "Rodar a ação da aba atual"],
  ["Esc", "Cancelar a análise em andamento"],
  ["/", "Buscar no Histórico"],
  ["?", "Mostrar / esconder esta ajuda"],
];
function toggleShortcutHelp() {
  let o = document.getElementById("shHelp");
  if (o) { o.remove(); return; }
  o = document.createElement("div");
  o.id = "shHelp"; o.className = "sh-overlay";
  o.innerHTML = `<div class="sh-card"><div class="sh-h">Atalhos de teclado</div>` +
    SHORTCUTS.map(([k, d]) => `<div class="sh-row"><kbd>${k}</kbd><span>${d}</span></div>`).join("") +
    `<div class="sh-close muted">Esc ou ? para fechar</div></div>`;
  o.addEventListener("click", (ev) => { if (ev.target === o) o.remove(); });
  document.body.appendChild(o);
}
function closeShortcutHelp() { const o = document.getElementById("shHelp"); if (o) { o.remove(); return true; } return false; }

// ---------- tabs ----------
function _switchTabDom(name) {
  // botão de grupo (Prospecção) fica ativo em qualquer uma das suas abas
  $$(".tab").forEach((t) => t.classList.toggle("active", (t.dataset.tabs || t.dataset.tab).split(" ").includes(name)));
  $$(".tab-mi").forEach((t) => t.classList.toggle("on", t.dataset.tab === name));
  $$(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + name));
  document.body.classList.toggle("home-active", name === "inicio");   // dashboard usa a tela toda
}
let _vtActive = false, _pendingTab = null;
function switchTab(name) {
  const curPanel = document.querySelector(".panel.active");
  if (curPanel && curPanel.id === "tab-" + name) return;   // já está nessa aba
  _pendingTab = name;                                  // sempre aplica a aba mais recente
  // transição suave entre abas (View Transitions API), com fallback silencioso.
  // Durante uma transição em curso, troca direto (evita perder o clique).
  if (document.startViewTransition && !_vtActive &&
      !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    _vtActive = true;
    const t = document.startViewTransition(() => _switchTabDom(_pendingTab));
    if (t.ready) t.ready.catch(() => {});              // silencia AbortError se a transição é pulada
    if (t.updateCallbackDone) t.updateCallbackDone.catch(() => {});
    t.finished.catch(() => {}).finally(() => { _vtActive = false; });
  } else {
    _switchTabDom(name);
  }
  if (name === "inicio" && window.loadHome) loadHome();
  if (name === "pipeline" && window.loadPipeline) loadPipeline();
  if (name === "brokers" && window.loadBrokers) loadBrokers();
  if (name === "analyze") loadAnalyzeHome();
  if (name === "peers") loadTxHome();
  if (name === "study") loadStudyHome();
  if (name === "history") loadHistory();
  if (name === "screening") { const ps = loadScreening(); if (window.nxAbrir) ps.then(() => window.nxAbrir()); }
  if (name === "investors" && window.loadInvestors) loadInvestors();
  if (name === "buyers" && window.loadBuyers) loadBuyers();
  if (name === "legal") $("#lgConnectBanner").classList.toggle("hidden", proOk);
  if (name === "pedeals") loadPeCatalog();
  if (name === "settings") loadSettings();
}
$$(".tab").forEach((t) => t.addEventListener("click", () => switchTab(t.dataset.tab)));
// menu da Prospecção: abre ao passar o mouse (ou com o teclado); escolher fecha até o mouse sair
$$(".tab-grp").forEach((g) => {
  g.addEventListener("mouseleave", () => g.classList.remove("shut"));
  g.querySelectorAll(".tab-mi").forEach((b) => b.addEventListener("click", () => {
    switchTab(b.dataset.tab); g.classList.add("shut"); b.blur();
  }));
  g.addEventListener("keydown", (e) => { if (e.key === "Escape") { g.classList.add("shut"); g.querySelector(".tab").focus(); } });
});
document.addEventListener("keydown", (e) => {
  const b = e.target.closest && e.target.closest(".brand[data-goto]");
  if (b && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); switchTab(b.dataset.goto); }
});
document.addEventListener("click", (e) => {
  const g = e.target.closest("[data-goto]");
  if (g) { e.preventDefault(); switchTab(g.dataset.goto); }
  const d = e.target.closest("[data-file]");
  if (d) { e.preventDefault(); saveDownload(d.dataset.file, d); }
  const o = e.target.closest("[data-open]");
  if (o) { e.preventDefault(); openFile(o.dataset.open, o); }
  const rv = e.target.closest("[data-reveal]");
  if (rv) { e.preventDefault(); revealFile(rv.dataset.reveal, rv); }
  const dl = e.target.closest("[data-del]");
  if (dl) { e.preventDefault(); deleteHist(dl.dataset.del, dl); }
  const pin = e.target.closest("[data-pin]");
  if (pin) { e.preventDefault(); e.stopPropagation(); togglePin(pin.dataset.pin); return; }
  // clicar na linha do histórico (fora dos botões) abre o relatório
  const rowc = e.target.closest(".histrow");
  if (rowc && !e.target.closest("button, a") && rowc.dataset.qlfile) {
    hideQuickLook(); openFile(rowc.dataset.qlfile, rowc);
  }
});

// Abrir a pasta do arquivo no Explorer (com o arquivo selecionado).
async function revealFile(filename, btn) {
  if (!filename) return;
  try {
    const r = await fetch("/api/reveal/" + encodeURIComponent(filename), { method: "POST" });
    if (r.ok) toast("Abrindo a pasta…"); else throw new Error();
  } catch (e) { toast("Não consegui abrir a pasta", "err"); }
}
// Excluir um item do histórico (arquivo + sidecars), com confirmação.
async function deleteHist(filename, btn) {
  if (!filename) return;
  const row = btn.closest(".histrow");
  if (!row.classList.contains("confirming")) {
    row.classList.add("confirming");
    btn.title = "Clique de novo para excluir";
    setTimeout(() => { row.classList.remove("confirming"); btn.title = "Excluir"; }, 3500);
    return;
  }
  row.style.opacity = ".5";
  try {
    const r = await fetch("/api/history/delete", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: filename }) });
    if (!r.ok) throw new Error();
    histItems = histItems.filter((it) => it.file !== filename);
    renderHistory();
    toast("Item excluído", "ok");
  } catch (e) { row.style.opacity = ""; row.classList.remove("confirming"); toast("Erro ao excluir", "err"); }
}

// Open a generated file in its default app (PowerPoint / PDF viewer).
async function openFile(filename, btn) {
  if (!filename) return;
  const old = btn ? btn.innerHTML : "";
  if (btn) btn.textContent = "Abrindo…";
  try {
    const r = await fetch("/api/open/" + encodeURIComponent(filename), { method: "POST" });
    if (!r.ok) throw new Error();
    if (btn) btn.innerHTML = ic("check", 14) + " Aberto";
  } catch (e) { if (btn) btn.textContent = "Erro"; }
  if (btn) setTimeout(() => (btn.innerHTML = old), 3000);
}

// Sound + title flash when a long job finishes.
function notifyDone(message) {
  try {
    const a = new (window.AudioContext || window.webkitAudioContext)();
    const o = a.createOscillator(), g = a.createGain();
    o.connect(g); g.connect(a.destination);
    o.type = "sine"; o.frequency.value = 880; g.gain.value = 0.07; o.start();
    o.frequency.setValueAtTime(1175, a.currentTime + 0.13);
    o.stop(a.currentTime + 0.26);
  } catch (e) {}
  const t = document.title;
  document.title = "Concluído — MergeDesk";
  setTimeout(() => (document.title = t), 5000);
  // notificação nativa do Windows só quando a janela está em 2º plano (te chama de volta)
  try {
    if (!document.hasFocus()) {
      fetch("/api/notify", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: "MergeDesk", message: message || "Sua análise terminou." }),
      }).catch(() => {});
    }
  } catch (e) {}
}

// Save a generated file to Downloads (works in the native window, where
// browser-style <a download> does not trigger).
async function saveDownload(filename, btn) {
  if (!filename) return;
  const old = btn ? btn.innerHTML : "";
  if (btn) btn.textContent = "Salvando…";
  try {
    const r = await fetch("/api/save/" + encodeURIComponent(filename), { method: "POST" });
    const dd = await r.json();
    if (!r.ok) throw new Error(dd.error || "Falha");
    if (btn) btn.innerHTML = ic("check", 14) + " Salvo em Downloads";
  } catch (e) { if (btn) btn.textContent = "Erro ao salvar"; }
  if (btn) setTimeout(() => (btn.innerHTML = old), 4000);
}

// ---------- modo noturno (botão no canto superior direito) ----------
(function () {
  const btn = $("#themeToggle");
  if (!btn) return;
  const sync = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    btn.title = dark ? "Modo claro" : "Modo noturno";
    btn.setAttribute("aria-pressed", dark ? "true" : "false");
  };
  sync();
  btn.addEventListener("click", () => {
    const html = document.documentElement, next = html.dataset.theme === "dark" ? "light" : "dark";
    html.classList.add("theme-anim");                 // cores trocam suavemente (só CSS: funciona sempre)
    html.dataset.theme = next; sync();
    clearTimeout(btn._t); btn._t = setTimeout(() => html.classList.remove("theme-anim"), 450);
    fetch("/api/theme", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ theme: next }) }).catch(() => {});
    window.dispatchEvent(new CustomEvent("sf-theme", { detail: next }));
  });
})();

// ---------- IA incluída: análises do plano ----------
let AIQ = null;
async function refreshEngine() {
  try {
    const s = await fetch("/api/engine").then((r) => r.json());
    AIQ = s.quota || null;
    engineOk = proOk = s.ready !== false;
    const pill = $("#enginePill"), txt = $("#engineText");
    pill.classList.remove("ok", "bad");
    pill.classList.add(engineOk ? "ok" : "bad");
    pill.title = "Análises do seu plano. Clique para ver o uso do mês.";
    txt.textContent = s.label || "Análises";
    $("#connectBanner").classList.toggle("hidden", engineOk);
    const msg = $("#connectBannerMsg");
    if (msg && s.detail) msg.textContent = s.detail;
    renderAiCard();
    renderAnQuota();
    updateAnalyzeBtn();
    const peb = $("#peConnectBanner");
    if (peb) peb.classList.toggle("hidden", proOk);
    if (typeof updatePeBtn === "function" && peLoaded) updatePeBtn();
    const lgb = $("#lgConnectBanner");
    if (lgb) lgb.classList.toggle("hidden", proOk);
    const lgB = $("#lgBtn"), lgC = $("#lgCnpj");
    if (lgB && lgC) lgB.disabled = (lgC.value || "").replace(/\D/g, "").length !== 14 || !proOk;
  } catch (e) {}
}
function renderAiCard() {
  const u = $("#aiUsed");
  if (!u) return;
  const q = AIQ;
  if (!q) { u.textContent = "—"; $("#aiOf").textContent = "sem conexão com o servidor agora"; $("#aiLeft").textContent = ""; $("#aiToday").textContent = ""; return; }
  const used = +q.used || 0, lim = +q.limit || 0, left = Math.max(0, lim - used), trial = q.tier === "trial";
  u.textContent = used + " de " + lim;
  $("#aiOf").textContent = trial ? "análises do teste grátis" : "análises usadas neste mês";
  $("#aiBar").style.width = (lim ? Math.min(100, Math.round(used / lim * 100)) : 0) + "%";
  $("#aiBar").classList.toggle("low", lim > 0 && left / lim <= 0.15);
  $("#aiLeft").textContent = left + (left === 1 ? " restante" : " restantes") + (q.extra ? " · inclui " + q.extra + " extras" : "");
  $("#aiToday").textContent = q.daily ? "hoje: " + (q.today || 0) + " de " + q.daily : "";
}
if ($("#aiMore")) $("#aiMore").addEventListener("click", (e) => {
  e.preventDefault();
  fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ url: "mailto:contato@mergedesk.com.br?subject=" + encodeURIComponent("Pacote extra de análises") }) }).catch(() => {});
});
function updateAnalyzeBtn() {
  $("#analyzeBtn").disabled = selectedFiles.length === 0 || !engineOk;
}

// ---------- file selection ----------
const dz = $("#dropzone"), fileInput = $("#fileInput");
dz.addEventListener("click", () => fileInput.click());
dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag"); });
dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
dz.addEventListener("drop", (e) => { e.preventDefault(); dz.classList.remove("drag"); addFiles(e.dataTransfer.files); });
fileInput.addEventListener("change", () => { addFiles(fileInput.files); fileInput.value = ""; });   // limpa: escolher os mesmos arquivos de novo também conta

function addFiles(list) {
  for (const f of list)
    if (!selectedFiles.some((x) => x.name === f.name && x.size === f.size)) selectedFiles.push(f);
  renderFiles();
}
dz.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); } });

function fileKind(name) {
  const ext = (name.split(".").pop() || "").toLowerCase();
  if (ext === "pdf") return ["pdf", "PDF"];
  if (["xlsx", "xlsm", "csv"].includes(ext)) return ["xls", ext === "csv" ? "CSV" : "XLS"];
  if (ext === "pptx") return ["ppt", "PPT"];
  if (["png", "jpg", "jpeg", "webp", "gif"].includes(ext)) return ["img", "IMG"];
  return ["txt", "TXT"];
}
function fmtSize(b) { return b >= 1048576 ? (b / 1048576).toFixed(1).replace(".", ",") + " MB" : Math.max(1, Math.round(b / 1024)) + " KB"; }
function renderFiles() {
  const ul = $("#fileList"); ul.innerHTML = "";
  selectedFiles.forEach((f, i) => {
    const [k, lbl] = fileKind(f.name);
    const li = document.createElement("li");
    li.innerHTML = `<span class="fmeta"><span class="an-fext ${k}">${lbl}</span>`
      + `<span class="an-fname"><b title="${esc(f.name)}">${esc(f.name)}</b><small>${fmtSize(f.size)}</small></span></span>`;
    const b = document.createElement("button");
    b.className = "rm"; b.type = "button"; b.title = "Remover"; b.innerHTML = ic("x", 13);
    b.onclick = () => { selectedFiles.splice(i, 1); renderFiles(); };
    li.appendChild(b); ul.appendChild(li);
  });
  const sum = $("#anFilesSum");
  if (sum) {
    const n = selectedFiles.length, tot = selectedFiles.reduce((a, f) => a + f.size, 0);
    sum.innerHTML = n ? `<span>${n} arquivo${n > 1 ? "s" : ""} · ${fmtSize(tot)}</span><button type="button" class="link-btn" id="anClear">Limpar</button>` : "";
    sum.classList.toggle("hidden", !n);
    if (n) $("#anClear").onclick = () => { selectedFiles = []; renderFiles(); };
  }
  updateAnalyzeBtn();
}

// ---------- codinome + análises recentes ----------
// 528 codinomes: estrelas e constelações, mitologia grega e romana, mitologia nórdica e outras, tupi e Brasil, árvores e plantas, aves e animais, pedras e minerais, ventos, mares e céu, letras e números, lugares e marcos
const CODENAMES = ["Atlas", "Órion", "Vega", "Lyra", "Áquila", "Sirius", "Altair", "Draco", "Polaris", "Rigel", "Antares", "Cygnus", "Perseu",
  "Andrômeda", "Cassiopeia", "Capella", "Arcturus", "Aldebaran", "Betelgeuse", "Canopus", "Deneb", "Spica", "Procyon", "Mira",
  "Electra", "Maia", "Alcyone", "Taygeta", "Mizar", "Alcor", "Bellatrix", "Castor", "Pollux", "Regulus", "Achernar", "Fomalhaut",
  "Hadar", "Acrux", "Mimosa", "Shaula", "Sabik", "Nunki", "Ankaa", "Diphda", "Hamal", "Mirach", "Algol", "Alnilam", "Mintaka",
  "Saiph", "Zaurak", "Carina", "Vela", "Puppis", "Centauro", "Hydra", "Lupus", "Corvus", "Crater", "Lynx", "Pavo", "Tucana",
  "Grus", "Phoenix", "Columba", "Auriga", "Boötes", "Corona", "Plêiades", "Híades", "Fênix", "Pégaso", "Titã", "Hélios", "Selene",
  "Eos", "Gaia", "Urano", "Cronos", "Reia", "Hipérion", "Têmis", "Mnemósine", "Febe", "Tétis", "Oceano", "Prometeu", "Epimeteu",
  "Hermes", "Atena", "Apolo", "Ártemis", "Héstia", "Deméter", "Hera", "Poseidon", "Hefesto", "Ares", "Dionísio", "Perséfone",
  "Hades", "Íris", "Nice", "Tique", "Nêmesis", "Hécate", "Morfeu", "Hipnos", "Éolo", "Zéfiro", "Bóreas", "Noto", "Euro", "Aquiles",
  "Ulisses", "Heitor", "Eneias", "Teseu", "Jasão", "Medeia", "Ariadne", "Cassandra", "Penélope", "Orfeu", "Ícaro", "Dédalo",
  "Hércules", "Minerva", "Juno", "Vesta", "Diana", "Netuno", "Vulcano", "Marte", "Mercúrio", "Saturno", "Jano", "Aurora", "Fortuna",
  "Vitória", "Concórdia", "Odin", "Thor", "Freya", "Frigg", "Balder", "Tyr", "Heimdall", "Bragi", "Idun", "Skadi", "Njord",
  "Mímir", "Asgard", "Valhalla", "Bifrost", "Yggdrasil", "Osíris", "Ísis", "Hórus", "Anúbis", "Thoth", "Rá", "Bastet", "Maat",
  "Quetzal", "Inti", "Pachamama", "Viracocha", "Shiva", "Indra", "Agni", "Varuna", "Garuda", "Jaci", "Guaraci", "Tupã", "Iara",
  "Rudá", "Anhanguera", "Araci", "Potira", "Iracema", "Moema", "Jurema", "Ubirajara", "Peri", "Ceci", "Itaú", "Ibirapuera",
  "Ipanema", "Itapuã", "Abaeté", "Jacaré", "Araguaia", "Tocantins", "Xingu", "Tapajós", "Juruá", "Purus", "Madeira", "Negro",
  "Solimões", "Paraná", "Iguaçu", "Tietê", "Paranapanema", "Pantanal", "Cerrado", "Caatinga", "Pampa", "Mantiqueira", "Serra",
  "Canastra", "Roraima", "Itatiaia", "Bandeira", "Ibitipoca", "Chapada", "Lençóis", "Jalapão", "Noronha", "Abrolhos", "Ipê",
  "Jequitibá", "Sequoia", "Cedro", "Carvalho", "Jatobá", "Peroba", "Aroeira", "Angico", "Jacarandá", "Pau Brasil", "Araucária",
  "Buriti", "Babaçu", "Carnaúba", "Açaí", "Pequi", "Baobá", "Oliveira", "Cipreste", "Teca", "Mogno", "Imbuia", "Cerejeira",
  "Magnólia", "Acácia", "Sândalo", "Bambu", "Lótus", "Orquídea", "Bromélia", "Vitória-Régia", "Sálvia", "Alecrim", "Louro",
  "Hortelã", "Canela", "Cravo", "Baunilha", "Café", "Cacau", "Mate", "Guaraná", "Cambuci", "Jabuticaba", "Pitanga", "Caju",
  "Mangaba", "Gavião", "Falcão", "Condor", "Harpia", "Carcará", "Tucano", "Arara", "Ararajuba", "Jandaia", "Sabiá", "Uirapuru",
  "Colibri", "Beija-Flor", "Garça", "Albatroz", "Pelicano", "Coruja", "Águia", "Fragata", "Andorinha", "Gaivota", "Cisne",
  "Flamingo", "Seriema", "Ema", "Onça", "Jaguar", "Puma", "Lince", "Lobo", "Raposa", "Tamanduá", "Lontra", "Ariranha", "Boto",
  "Golfinho", "Orca", "Baleia", "Tubarão", "Arraia", "Marlim", "Dourado", "Pintado", "Tambaqui", "Pirarucu", "Tucunaré", "Cavalo-Marinho",
  "Tartaruga", "Granito", "Safira", "Topázio", "Ônix", "Jade", "Âmbar", "Quartzo", "Basalto", "Cobalto", "Rubi", "Esmeralda",
  "Diamante", "Ametista", "Turmalina", "Citrino", "Opala", "Pérola", "Coral", "Ágata", "Jaspe", "Malaquita", "Lápis-Lazúli",
  "Turquesa", "Granada", "Água-Marinha", "Berilo", "Obsidiana", "Hematita", "Pirita", "Mármore", "Ardósia", "Calcita", "Fluorita",
  "Cristal", "Grafite", "Titânio", "Platina", "Prata", "Ouro", "Bronze", "Cobre", "Estanho", "Níquel", "Irídio", "Ósmio", "Paládio",
  "Ródio", "Lítio", "Nióbio", "Tântalo", "Vanádio", "Zircônio", "Térbio", "Ítrio", "Neônio", "Argônio", "Xenônio", "Crômio",
  "Manganês", "Mistral", "Siroco", "Monção", "Alísio", "Minuano", "Pampeiro", "Terral", "Brisa", "Maré", "Corrente", "Nimbus",
  "Cirrus", "Cúmulus", "Estrato", "Zênite", "Nadir", "Equinócio", "Solstício", "Eclipse", "Cometa", "Nebulosa", "Quasar", "Pulsar",
  "Galáxia", "Meridiano", "Trópico", "Horizonte", "Aurora-Boreal", "Arco-Íris", "Relâmpago", "Trovão", "Tufão", "Ciclone",
  "Geada", "Orvalho", "Neblina", "Atlântico", "Pacífico", "Índico", "Ártico", "Antártico", "Caribe", "Egeu", "Adriático", "Báltico",
  "Ômega", "Sigma", "Kappa", "Alfa", "Beta", "Gama", "Delta", "Épsilon", "Zeta", "Eta", "Teta", "Iota", "Lambda", "Mu", "Nu",
  "Xi", "Ômicron", "Pi", "Rô", "Tau", "Ípsilon", "Fi", "Chi", "Psi", "Prisma", "Vértice", "Vetor", "Fractal", "Hélice", "Espiral",
  "Elipse", "Parábola", "Órbita", "Ápice", "Axioma", "Teorema", "Fibonacci", "Euclides", "Arquimedes", "Pitágoras", "Tales",
  "Hipátia", "Kepler", "Galileu", "Newton", "Copérnico", "Halley", "Hubble", "Curie", "Tesla", "Faraday", "Volta", "Ampère",
  "Kelvin", "Planck", "Bohr", "Pascal", "Euler", "Gauss", "Everest", "Kilimanjaro", "Aconcágua", "Andes", "Alpes", "Himalaia",
  "Atacama", "Patagônia", "Fiorde", "Tundra", "Savana", "Oásis", "Estuário", "Cânion", "Austral", "Olimpo", "Parnaso", "Atlântida",
  "Avalon", "Babilônia", "Troia", "Esparta", "Delfos", "Alexandria", "Cartago", "Petra", "Macchu", "Tikal", "Angkor", "Kyoto",
  "Florença", "Veneza", "Siena", "Toledo", "Sevilha", "Porto", "Lisboa", "Sintra", "Coimbra", "Cádiz", "Marselha", "Lyon",
  "Genebra", "Lucerna", "Salzburgo", "Praga"];
let anUsedNames = new Set();
/** Sorteia um codinome que ainda não foi usado (no Histórico nem nos nomes passados em `taken`). */
window.sfCodename = function (cur = "", taken = []) {
  const used = new Set([...anUsedNames, ...taken.map((t) => String(t || "").toLowerCase())]);
  const free = CODENAMES.filter((n) => !used.has(("projeto " + n).toLowerCase()));
  if (!free.length) {                                   // todos já usados: segue com "II", "III"…
    for (const suf of ["II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]) {
      const opts = CODENAMES.map((n) => n + " " + suf).filter((n) => !used.has(("projeto " + n).toLowerCase()));
      if (opts.length) return "Projeto " + opts[Math.floor(Math.random() * opts.length)];
    }
  }
  const pool = free.length ? free : CODENAMES;
  let pick;
  do { pick = "Projeto " + pool[Math.floor(Math.random() * pool.length)]; } while (pick === cur && pool.length > 1);
  return pick;
};
$("#anCodename").addEventListener("click", () => {
  $("#projectName").value = window.sfCodename($("#projectName").value);
  $("#projectName").focus();
});
// quantas análises do plano cada função usa (o servidor manda os pesos atuais; estes são o padrão)
const AI_WEIGHTS = { analise: 1, raiox: 1, transacoes: 1, setor: 2, pedeals: 2, enrich: 3, qa: 1, receita: 1, nicho: 1, contato: 1 };
window.aiPeso = (k) => +((((typeof AIQ !== "undefined" && AIQ) || {}).weights || {})[k] ?? AI_WEIGHTS[k] ?? 1);
function renderAnQuota() {
  const w = (AIQ && AIQ.weights) || {};
  document.querySelectorAll(".ai-cost[data-kind]").forEach((el) => {
    const k = el.dataset.kind, n = k === "free" ? 0 : +(w[k] ?? AI_WEIGHTS[k] ?? 1);
    el.innerHTML = ic("spark", 14) + `<span>${n ? `Usa ${n} ${n === 1 ? "análise" : "análises"} do plano` : "Não usa análises do plano"}</span>`;
  });
}
async function loadAnalyzeHome() {
  renderAnQuota();
  const box = $("#anRecent");
  try {
    const { items } = await fetch("/api/history").then((r) => r.json());
    const venda = anModo() === "venda";
    const all = (items || []).filter((i) => venda ? i.kind === "diagnostico"
      : (i.kind || "scorecard") === "scorecard" && /\.(pdf|pptx|html)$/i.test(i.file || ""));
    const seen = new Set();                // cada projeto uma vez (a versão mais nova), mesmo se rodou de novo ou veio da equipe
    const sc = all.filter((i) => { const k = (i.project || i.company || i.file).toLowerCase(); return !seen.has(k) && seen.add(k); });
    anUsedNames = new Set(all.map((i) => (i.project || "").toLowerCase()).filter(Boolean));
    if (sc.length) {
      box.innerHTML = `<div class="an-card-h"><b>${venda ? "Diagnósticos recentes" : "Análises recentes"}</b><a href="#" data-goto="history" class="lic-link">ver todas</a></div>`
        + `<ul class="an-rec">${sc.slice(0, 4).map((i) => {
          if (venda) {
            const n = +i.nota;
            return `<li data-open="${esc(i.file)}" title="Abrir"><span class="an-rec-t"><b>${esc(i.project || i.company || i.file)}</b>`
              + `<small>${esc((i.modified || "").slice(0, 10))}${i.project && i.company ? " · " + esc(i.company) : ""}${i.mine ? "" : " · " + esc(i.author || "equipe")}</small></span>`
              + (i.nota != null ? `<span class="badge ${dvClass(n)}">${n}/100</span>` : "") + `</li>`;
          }
          const who = i.mine ? "" : " · " + esc(i.author || "equipe");
          return `<li data-open="${esc(i.file)}" title="Abrir"><span class="an-rec-t"><b>${esc(i.project || i.company || i.file)}</b>`
            + `<small>${esc((i.modified || "").slice(0, 10))}${i.project && i.company ? " · " + esc(i.company) : ""}${who}</small></span>`
            + `<button type="button" class="an-rec-qa" data-qa="${esc(i.file)}" title="Gerar o Q&A desta análise (usa 1 análise do plano)">Q&amp;A</button>`
            + (window.decisaoHtml ? window.decisaoHtml(i) : "") + `</li>`;
        }).join("")}</ul>`;
    } else {
      box.innerHTML = venda
        ? `<div class="an-card-h"><b>Primeiro diagnóstico?</b></div><div class="an-empty">`
          + `<p>Arraste a apresentação, a DRE e o modelo financeiro do cliente acima, dê um nome ao projeto e clique em <b>Gerar diagnóstico</b>. Em poucos minutos chega o PDF com a nota de prontidão, o que derruba o preço e o plano de ação.</p></div>`
        : `<div class="an-card-h"><b>Primeira análise?</b></div><div class="an-empty">`
          + `<p>Arraste o CIM, o teaser e o modelo financeiro da empresa acima, dê um nome ao projeto e clique em <b>Analisar empresa</b>. Em poucos minutos chegam o Scorecard e o PIM; a decisão Pass ou Further explore fica com você.</p></div>`;
    }
    box.classList.remove("hidden");
  } catch (e) { box.classList.add("hidden"); }
}
// ---------- run analysis ----------
$("#analyzeBtn").addEventListener("click", async () => {
  if (!selectedFiles.length || !engineOk) return;
  const fd = new FormData();
  fd.append("project", ($("#projectName").value || "").trim());
  fd.append("modo", anModo());
  const anTese = $("#anTese");
  if (anTese && !$("#anTeseW").hidden && anTese.value) fd.append("tese_id", anTese.value);
  selectedFiles.forEach((f) => fd.append("files", f));
  $("#analyzeBtn").disabled = true;
  showRun();
  try {
    const r = await fetch("/api/analyze", { method: "POST", body: fd });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "Falha ao iniciar.");
    pollJob(data.job_id);
  } catch (err) { showError(err.message); updateAnalyzeBtn(); }
});

function showRun() {
  $("#runCard").classList.remove("hidden");
  $("#runCard").scrollIntoView({ behavior: "smooth", block: "nearest" });   // o progresso fica logo abaixo dos cards
  $("#runResult").classList.add("hidden");
  $("#runError").classList.add("hidden");
  $("#ring").classList.remove("hidden");
  $("#runStage").textContent = "Enviando arquivos…";
  $("#runDetail").textContent = "";
  barMain.start();
  startTs = Date.now();
  clearInterval(elapsedTimer);
  elapsedTimer = setInterval(() => {
    const s = Math.floor((Date.now() - startTs) / 1000);
    $("#runElapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s/60)}m ${s%60}s`;
  }, 1000);
}
function setProgress(pct) {
  pct = Math.max(0, Math.min(100, Math.round(pct)));
  $("#progressFill").style.width = pct + "%";
  $("#progressPct").textContent = pct + "%";
}
function stopTimers() { clearInterval(pollTimer); clearInterval(elapsedTimer); }
function showError(msg) {
  stopTimers();
  $("#ring").classList.add("hidden");
  $("#runStage").textContent = "Erro";
  $("#runError").textContent = msg;
  $("#runError").classList.remove("hidden");
}

function pollJob(id) {
  clearInterval(pollTimer);
  addCancelBtn("#runCard .run-head", id);
  pollTimer = setInterval(async () => {
    try {
      const j = await fetch("/api/job/" + id).then((r) => r.json());
      $("#runStage").textContent = j.stage || "Processando…";
      $("#runDetail").textContent = j.detail || "";
      if (typeof j.progress === "number") barMain.to(j.progress);
      if (j.status === "canceled") {
        stopTimers(); barMain.stop(); rmCancelBtn("#runCard .run-head");
        $("#ring").classList.add("hidden");
        $("#runStage").textContent = "Análise cancelada";
        $("#runDetail").textContent = "";
        updateAnalyzeBtn();
        return;
      }
      if (j.status === "done") {
        stopTimers();
        rmCancelBtn("#runCard .run-head");
        barMain.finish();
        $("#ring").classList.add("hidden");
        $("#runStage").innerHTML = "Concluído " + ic("check", 14);
        if (j.kind === "diagnostico") { showDiagDone(j); return; }
        $("#qaBtn").classList.remove("hidden"); $(".qa-cost").classList.remove("hidden");
        // a decisão PASS / FURTHER EXPLORE é humana (static/decisao.js): a análise termina "pendente"
        const badge = $("#verdictBadge");
        badge.textContent = ""; badge.className = "badge hidden";
        $("#decisaoSlot").innerHTML = window.decisaoHtml ? window.decisaoHtml({ file: j.output, decisao: null }) : "";
        { const rb = $("#revisarBtn"); if (rb) { rb.dataset.revisar = j.output; rb.classList.remove("hidden"); } }
        const proj = j.project ? j.project + " · " : "";
        $("#resultCompany").textContent = proj + (j.company || "");
        $("#openLink").dataset.open = j.output; $("#scDeal").dataset.dealFile = j.output;
        { const qb = $("#qaBtn"); delete qb.dataset.open; qb.dataset.qa = j.output; qaIdle(qb); }
        $("#downloadLink").dataset.file = j.output;
        $("#downloadLink").innerHTML = ic("download", 14) + (/\.html$/i.test(j.output || "") ? " Salvar HTML" : " Salvar PDF");
        const cb = $("#copySummary");
        if (cb) cb.onclick = () => copyText(
          `${proj}${j.company || ""} — ${(j.detail || "").replace(/^Decisão pendente · /, "")}`.trim(),
          "Resumo copiado");
        $("#runResult").classList.remove("hidden");
        selectedFiles = []; renderFiles();
        $("#projectName").value = "";
        loadAnalyzeHome();
        notifyDone(`${(j.company || "Análise")} — análise pronta para a decisão`);
        toast("Análise concluída. Leia o relatório e registre a decisão: Pass ou Further explore.", "ok");
      } else if (j.status === "error") {
        barMain.stop();
        rmCancelBtn("#runCard .run-head");
        showError(j.error || "Erro desconhecido.");
        addRetry($("#runError"), "#analyzeBtn");
        refreshEngine();
      }
    } catch (e) {}
  }, 1500);
}

// ---------- tipo de análise: Scorecard de compra ou Diagnóstico de venda (sell-side) ----------
var AN_MODO = null, AN_LAST = null;        // AN_MODO: a escolha no modo "os dois"
// Tese desta análise: com 2 ou mais teses guardadas (Config › Tese do fundo), escolhe qual vale; a em uso vem marcada.
(function () {
  const w = $("#anTeseW"), sel = $("#anTese");
  if (!w || !sel) return;
  let escolhida = "";
  document.addEventListener("teses-mudaram", (e) => {
    const d = e.detail || {}, teses = d.teses || [];
    if (teses.length < 2) { w.hidden = true; return; }
    const manter = escolhida && teses.some((x) => x.id === escolhida) ? escolhida : d.ativa;
    sel.innerHTML = teses.map((x) => `<option value="${esc(x.id)}"${x.id === manter ? " selected" : ""}>${esc(x.nome)}${x.id === d.ativa ? " (em uso)" : ""}</option>`).join("");
    w.hidden = false;
  });
  sel.addEventListener("change", () => { escolhida = sel.value; });
})();
function anModo() {
  const l = window.sfLado || "compra";
  return l === "venda" ? "venda" : l === "ambos" ? (AN_MODO || "compra") : "compra";
}
function dvClass(n) { return n >= 75 ? "dv-hi" : n >= 50 ? "dv-mid" : "dv-lo"; }
const AN_SELL_LEAD = "Anexe o material da empresa do cliente (apresentação, DRE, modelo financeiro). O MergeDesk mostra a empresa <strong>como um comprador vai ver</strong>: a nota de prontidão para venda, o que derruba o preço e o plano de ação antes de ir a mercado.";
function paintAnModo() {
  const l = window.sfLado || "compra", m = anModo(), box = $("#anModo");
  box.hidden = l !== "ambos";
  box.querySelectorAll("[data-an-modo]").forEach((b) => {
    const on = b.dataset.anModo === m; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on));
  });
  $("#tab-analyze").classList.toggle("an-venda", m === "venda");
  $("#analyzeBtn .cta-label").textContent = m === "venda" ? "Gerar diagnóstico" : "Analisar empresa";
  if (l === "ambos") {                     // no modo "os dois" o lado.js deixa os textos gerais: aqui seguem a escolha
    const lead = $("#tab-analyze .lead"), h1 = $("#tab-analyze .hero-title");
    if (!lead.dataset.buy) { lead.dataset.buy = lead.innerHTML; h1.dataset.buy = h1.innerHTML; }
    lead.innerHTML = m === "venda" ? AN_SELL_LEAD : lead.dataset.buy;
    h1.innerHTML = m === "venda" ? 'Diagnóstico <span class="grad">de venda</span>' : h1.dataset.buy;
  }
  if (AN_LAST !== null && AN_LAST !== m) loadAnalyzeHome();
  AN_LAST = m;
}
$("#anModo").addEventListener("click", (e) => {
  const b = e.target.closest("[data-an-modo]");
  if (!b || b.dataset.anModo === anModo()) return;
  AN_MODO = b.dataset.anModo; paintAnModo();
});
document.addEventListener("sf:lado", paintAnModo);
window.sfSetAnModo = (m) => { AN_MODO = m === "venda" ? "venda" : "compra"; paintAnModo(); };
function showDiagDone(j) {
  { const ds = $("#decisaoSlot"), rb = $("#revisarBtn"); if (ds) ds.innerHTML = ""; if (rb) rb.classList.add("hidden"); }   // só na Análise
  const n = +j.nota || 0, label = j.verdict || "";
  const badge = $("#verdictBadge");
  badge.textContent = `${n}/100 · ${label}`.toUpperCase();
  badge.className = "badge " + dvClass(n);
  const proj = j.project ? j.project + " · " : "";
  $("#resultCompany").textContent = proj + (j.company || "");
  $("#openLink").dataset.open = j.output; $("#scDeal").dataset.dealFile = j.output;
  $("#qaBtn").classList.add("hidden"); $(".qa-cost").classList.add("hidden");   // o diagnóstico já traz as perguntas dos compradores
  $("#downloadLink").dataset.file = j.output;
  $("#downloadLink").innerHTML = ic("download", 14) + (/\.pdf$/i.test(j.output || "") ? " Salvar PDF" : " Salvar");
  const cb = $("#copySummary");
  if (cb) cb.onclick = () => copyText(`${proj}${j.company || ""} — Prontidão para venda: ${n}/100 (${label}).`, "Resumo copiado");
  $("#runResult").classList.remove("hidden");
  selectedFiles = []; renderFiles();
  $("#projectName").value = "";
  loadAnalyzeHome();
  notifyDone(`${j.company || "Diagnóstico"} — prontidão ${n}/100`);
  toast(`Diagnóstico pronto: ${n}/100 · ${label}`, "ok");
}

// ---------- Q&A (data request) a partir de uma análise ----------
const QA_RUNNING = new Map();                     // arquivo da análise -> job em andamento
function qaIdle(btn, label) {
  btn.disabled = false; btn.classList.remove("busy");
  btn.innerHTML = btn.classList.contains("an-rec-qa") ? "Q&amp;A" : btn.classList.contains("hist-act") ? ic("table", 15) : ic("table", 14) + " " + (label || "Gerar Q&amp;A");
}
async function runQa(file, btn) {
  if (!file) return;
  if (QA_RUNNING.has(file)) { toast("O Q&A desta análise já está sendo gerado", "ok"); return; }
  const small = btn.classList.contains("an-rec-qa") || btn.classList.contains("hist-act");
  btn.disabled = true; btn.classList.add("busy");
  btn.innerHTML = `<span class="btn-spin"></span>${small ? "" : "Gerando Q&amp;A…"}`;
  try {
    const r = await fetch("/api/qa", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ file }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || d.error || "Não consegui começar o Q&A.");
    QA_RUNNING.set(file, d.job_id);
    toast("Gerando o Q&A. Leva cerca de um minuto; pode continuar usando o app.", "ok");
    const tick = setInterval(async () => {
      try {
        const j = await fetch("/api/job/" + d.job_id).then((x) => x.json());
        if (j.status === "done") {
          clearInterval(tick); QA_RUNNING.delete(file);
          btn.disabled = false; btn.classList.remove("busy");
          btn.innerHTML = small ? (btn.classList.contains("hist-act") ? ic("external", 15) : "Abrir") : ic("external", 14) + " Abrir Q&amp;A";
          delete btn.dataset.qa; btn.dataset.open = j.output;
          toast(`Q&A pronto: ${j.detail || ""}. Salvo no Histórico.`, "ok");
          notifyDone && notifyDone(`Q&A pronto — ${j.company || ""}`);
          refreshEngine();
        } else if (j.status === "error" || j.status === "canceled") {
          clearInterval(tick); QA_RUNNING.delete(file); qaIdle(btn);
          if (j.status === "error") toast(j.error || "Não consegui gerar o Q&A.", "err");
        }
      } catch (e) {}
    }, 1500);
  } catch (e) { QA_RUNNING.delete(file); qaIdle(btn); toast(e.message, "err"); }
}
window.runQa = runQa;
// captura: o botão de Q&A dentro de linhas clicáveis (recentes, histórico) não abre o relatório
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-qa]");
  if (!b || !b.dataset.qa) return;
  e.preventDefault(); e.stopPropagation();
  runQa(b.dataset.qa, b);
}, true);
// análise antiga (PowerPoint): gera o PDF a partir dos dados salvos, sem IA e sem gastar o plano
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-pdf]");
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  if (b.disabled) return;
  b.disabled = true; b.classList.add("busy");
  try {
    const r = await fetch("/api/analysis/pdf", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file: b.dataset.pdf }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || d.detail || "Não consegui gerar o PDF.");
    toast("PDF gerado. Ele já está no Histórico.", "ok");
    loadHistory();
  } catch (err) {
    b.disabled = false; b.classList.remove("busy");
    toast(err.message, "err");
  }
}, true);

// ---------- history (this PC + team folder) ----------
let histItems = [], histMode = "all", histQuery = "", histSort = "recent";

/* ---------------- Fixar/favoritar (pin) — persistido no navegador do app ---------------- */
function loadPins() { try { return new Set(JSON.parse(localStorage.getItem("sfa_pins") || "[]")); } catch (e) { return new Set(); } }
let PINS = loadPins();
function savePins() { try { localStorage.setItem("sfa_pins", JSON.stringify([...PINS])); } catch (e) {} }
function isPinned(file) { return PINS.has(file); }
function togglePin(file) {
  if (!file) return;
  if (PINS.has(file)) { PINS.delete(file); toast("Desafixado"); }
  else { PINS.add(file); toast("Fixado no topo", "ok"); }
  savePins(); renderHistory();
  if (window.homeFeedRefresh) { try { window.homeFeedRefresh(); } catch (e) {} }
}
function pinBtn(file) {
  const on = isPinned(file);
  return `<button class="hist-act hist-pin${on ? " on" : ""}" title="${on ? "Desafixar" : "Fixar no topo"}" data-pin="${file}">${ic("star", 15)}</button>`;
}
function histMatch(it, q) {
  return [it.company, it.project, it.file, it.setor, it.verdict]
    .some((v) => (v || "").toLowerCase().includes(q));
}
function sortHist(arr) {
  const a = arr.slice();
  const dispName = (i) => i.project || i.company || i.file || "";   // igual ao texto exibido
  if (histSort === "company") {
    a.sort((x, y) => dispName(x).localeCompare(dispName(y), "pt", { sensitivity: "base" }));
  } else if (histSort === "verdict") {
    const rank = (v) => ({ "FURTHER EXPLORE": 0, "PASS": 1 })[(v || "").toUpperCase()] ?? 2;
    a.sort((x, y) => rank(x.verdict) - rank(y.verdict));
  }
  return a;   // "recent" mantém a ordem do backend (mais novo primeiro)
}
window.addEventListener("decisao", (e) => {
  const d = e.detail || {};
  const slot = $("#decisaoSlot");
  if (slot && slot.querySelector(`[data-dec]`) && window.decisaoHtml) {
    const f = slot.querySelector("[data-dec]").dataset.dec;
    if (f.replace(/\.[^.]+$/, "") === d.ref) slot.innerHTML = window.decisaoHtml({ file: f, decisao: d.decisao ? { ...d, auto: false } : null });
  }
  Object.keys(qlCache).forEach((k) => delete qlCache[k]);   // o quick-look mostra a decisão nova
  try { loadHistory(); } catch (_) { /* o Histórico ainda não abriu */ }
  try { loadAnalyzeHome(); } catch (_) { /* idem */ }
  if (window.loadHome) { try { window.loadHome(); } catch (_) { /* idem */ } }
});

async function loadHistory() {
  const wrap = $("#historyWrap");
  wrap.innerHTML = skelRows(4);
  try {
    const { items } = await fetch("/api/history").then((r) => r.json());
    histItems = items || [];
    renderHistory();
  } catch (e) { wrap.innerHTML = emptyState("alert", "Não foi possível carregar", "Verifique a conexão e tente abrir a aba novamente."); }
}
const HIST_TYPES = [
  ["scorecard", "Análise de empresas"],
  ["diagnostico", "Diagnósticos de venda"],
  ["setor", "Estudos setoriais"],
  ["transacoes", "Transações comparáveis"],
  ["raiox", "Raio-X Jurídico"],
  ["prospeccao", "Prospecção"],
  ["compradores", "Listas de compradores"],
  ["qa", "Q&A"],
  ["pedeals", "Investidas PE"],
  ["pipeline", "Relatórios do pipeline"],
];
function itemKind(i) {
  const k = i.kind || "scorecard";
  if (k === "enrich") return "prospeccao";       // enriquecimento entra em Prospecção
  return HIST_TYPES.some(([t]) => t === k) ? k : "scorecard";
}
function renderHistory() {
  const wrap = $("#historyWrap");
  if (!histItems.length) { wrap.innerHTML = emptyState("clock", "Nada por aqui ainda", "Suas análises e relatórios aparecem aqui assim que você rodar a primeira."); return; }
  const q = histQuery.trim().toLowerCase();
  const base = q ? histItems.filter((it) => histMatch(it, q)) : histItems;
  wrap.innerHTML = "";
  let shown = 0;
  // seção Fixados no topo (qualquer tipo), respeitando busca/filtro
  const pinned = base.filter((it) => isPinned(it.file) &&
    (histMode === "all" || itemKind(it) === histMode));
  if (pinned.length) {
    const sec = document.createElement("div");
    sec.className = "hist-section hist-pinned";
    const h = document.createElement("div");
    h.className = "hist-group";
    h.innerHTML = `${ic("star", 13)} Fixados (${pinned.length})`;
    sec.appendChild(h);
    sortHist(pinned).forEach((it) => sec.appendChild(histRow(it)));
    wrap.appendChild(sec);
  }
  HIST_TYPES.forEach(([kind, label]) => {
    if (histMode !== "all" && histMode !== kind) return;
    const group = sortHist(base.filter((i) => itemKind(i) === kind && !isPinned(i.file)));
    if ((histMode === "all" || q) && !group.length) return;   // esconde grupo vazio no Todos/busca
    wrap.appendChild(histGroup(label, group, kind));
    shown += group.length;
  });
  if (!shown) {
    wrap.innerHTML = q
      ? emptyState("search", "Nada encontrado", `Nenhum resultado para “${esc(histQuery)}”.`)
      : emptyState("search", "Nada deste tipo ainda", "Troque o filtro acima ou rode uma análise deste tipo.");
  }
}
$$("#histFilter .hf").forEach((b) => b.addEventListener("click", () => {
  histMode = b.dataset.filter;
  $$("#histFilter .hf").forEach((x) => x.classList.toggle("active", x === b));
  renderHistory();
}));
$("#histSearch").addEventListener("input", () => { histQuery = $("#histSearch").value; renderHistory(); });
$("#histSort").addEventListener("change", () => { histSort = $("#histSort").value; renderHistory(); });

/* ---------------- Quick-look: preview do relatório ao passar o mouse ---------------- */
let qlTimer = null, qlEl = null; const qlCache = {};
function qlPop() {
  if (!qlEl) { qlEl = document.createElement("div"); qlEl.className = "qlook"; qlEl.hidden = true; document.body.appendChild(qlEl); }
  return qlEl;
}
function hideQuickLook() { if (qlTimer) { clearTimeout(qlTimer); qlTimer = null; } if (qlEl) qlEl.hidden = true; }
function positionQuickLook(row) {
  const el = qlEl, r = row.getBoundingClientRect(), w = 320, m = 12;
  let left = r.right + m, top = r.top;
  if (left + w > window.innerWidth - 8) left = Math.max(8, r.left - w - m); // sem espaço à direita → esquerda
  const h = el.offsetHeight || 160;
  if (top + h > window.innerHeight - 8) top = Math.max(8, window.innerHeight - h - 8);
  el.style.left = left + "px"; el.style.top = top + "px";
}
async function showQuickLook(row) {
  const file = row.dataset.qlfile; if (!file) return;
  const el = qlPop();
  let d = qlCache[file];
  if (!d) {
    el.innerHTML = `<div class="ql-load radar-load"><span class="radar sm"></span>Carregando preview…</div>`; el.hidden = false; positionQuickLook(row);
    try { d = await fetch("/api/preview?file=" + encodeURIComponent(file)).then((x) => x.json()); qlCache[file] = d; }
    catch (e) { hideQuickLook(); return; }
  }
  if (!row.matches(":hover")) return;   // mouse já saiu enquanto carregava
  const facts = (d.facts || []).map((f) => `<div class="ql-fact"><span>${esc(f.label)}</span><b>${esc(f.value)}</b></div>`).join("");
  const vb = d.verdict ? `<span class="badge ${/pass/i.test(d.verdict) ? "pass" : "explore"}">${esc(d.verdict.toUpperCase())}</span>` : "";
  el.innerHTML =
    (d.company ? `<div class="ql-head"><b>${esc(d.company)}</b>${vb}</div>` : (vb ? `<div class="ql-head">${vb}</div>` : "")) +
    (facts ? `<div class="ql-facts">${facts}</div>` : "") +
    (d.note ? `<div class="ql-note">${esc(d.note)}</div>` : "") +
    (!facts && !d.note && !d.company ? `<div class="ql-load">Sem preview — abra o relatório.</div>` : "") +
    `<div class="ql-hint">clique para abrir</div>`;
  el.hidden = false; positionQuickLook(row);
}
(function wireQuickLook() {
  const wrap = $("#historyWrap"); if (!wrap) return;
  wrap.addEventListener("mouseover", (e) => {
    const row = e.target.closest(".histrow"); if (!row || row.classList.contains("confirming")) return;
    if (e.target.closest("button, a")) return;      // não sobre os botões de ação
    if (qlTimer) clearTimeout(qlTimer);
    qlTimer = setTimeout(() => showQuickLook(row), 350);
  });
  wrap.addEventListener("mouseout", (e) => {
    const to = e.relatedTarget;
    if (to && (to.closest(".histrow") === e.target.closest(".histrow"))) return;
    hideQuickLook();
  });
  window.addEventListener("scroll", hideQuickLook, true);
})();
function whoChip(it) {
  if (it.mine) return `<span class="whochip me">Você</span>`;
  // nome de quem fez (Configurações › Equipe); sem nome, o computador que gerou (iniciais colidem)
  const who = it.author || it.host || it.analyst || "Equipe";
  const tip = it.author && it.host ? ` title="Computador: ${esc(it.host)}"` : "";
  return `<span class="whochip"${tip}>${esc(who)}</span>`;
}
const HIST_BADGE = { setor: "ESTUDO", transacoes: "TRANSAÇÕES", raiox: "RAIO-X", pipeline: "PIPELINE", diagnostico: "DIAGNÓSTICO",
  prospeccao: "PROSPECÇÃO", pedeals: "INVESTIDAS PE", compradores: "COMPRADORES", qa: "Q&A" };
function histGroup(title, items, kind) {
  const isReport = kind in HIST_BADGE;
  const sec = document.createElement("div");
  sec.className = "hist-section";
  const h = document.createElement("div");
  h.className = "hist-group";
  h.textContent = `${title} (${items.length})`;
  sec.appendChild(h);
  if (!items.length) {
    const e = document.createElement("div");
    e.className = "muted"; e.style.padding = "2px 2px 8px";
    e.textContent = "Nenhum.";
    sec.appendChild(e); return sec;
  }
  items.forEach((it) => sec.appendChild(histRow(it)));
  return sec;
}
function histRow(it) {
  const kind = itemKind(it);
  const isReport = kind in HIST_BADGE;
  const row = document.createElement("div");
  row.className = "histrow" + (isPinned(it.file) ? " pinned" : "");
  row.dataset.qlfile = it.file;
  const dl = pinBtn(it.file) +
    `<button class="cta small ghost" data-open="${it.file}">${ic("external", 14)} Abrir</button>` +
    `<button class="cta small ghost" data-file="${it.file}">${ic("download", 14)} Salvar</button>` +
    (["scorecard", "diagnostico", "raiox", "transacoes"].includes(kind)
      ? `<button class="hist-act" title="Pasta do deal (pipeline)" data-deal-file="${it.file}">${ic("columns", 15)}</button>` : "") +
    (kind === "scorecard" && /\.(pdf|pptx|html)$/i.test(it.file)
      ? `<button class="hist-act" title="Revisar o Scorecard: por que cada marcação, ajustes do comitê e decisão" data-revisar="${it.file}">${ic("clipboardCheck", 15)}</button>` : "") +
    (kind === "scorecard" && /\.(pdf|pptx|html)$/i.test(it.file)
      ? `<button class="hist-act" title="Gerar Q&A: Excel com as perguntas para a empresa (usa 1 análise do plano)" data-qa="${it.file}">${ic("table", 15)}</button>` : "") +
    (kind === "scorecard" && /\.(pptx|html)$/i.test(it.file)
      ? `<button class="hist-act" title="Gerar o PDF desta análise a partir dos dados salvos (não usa análise do plano)" data-pdf="${it.file}">${ic("file", 15)}</button>` : "") +
    `<button class="hist-act" title="Abrir a pasta" data-reveal="${it.file}">${ic("folder", 15)}</button>` +
    `<button class="hist-act hist-del" title="Excluir" data-del="${it.file}">${ic("trash", 15)}</button>`;
  if (isReport) {
    const badge = HIST_BADGE[kind] || "RELATÓRIO";
    row.innerHTML =
      `<div class="hc"><div class="hcompany">${esc(it.company || it.file)}</div>` +
      `<div class="hmeta">${whoChip(it)} ${it.modified} · ${it.size_kb} KB</div></div>` +
      `<span class="badge setor">${badge}</span>` + dl;
  } else {
    const pass = (it.verdict || "").toUpperCase().includes("PASS");
    const t = it.project || it.company || it.file;
    const sub = [it.project ? it.company : "", it.modified, it.size_kb + " KB"]
      .filter(Boolean).join(" · ");
    row.innerHTML =
      `<div class="hc"><div class="hcompany">${esc(t)}</div>` +
      `<div class="hmeta">${whoChip(it)} ${esc(sub)}</div></div>` +
      (kind === "scorecard" && /\.(pdf|pptx|html)$/i.test(it.file) && window.decisaoHtml ? window.decisaoHtml(it)
        : (it.verdict ? `<span class="badge ${pass ? "pass" : "explore"}">${esc((it.verdict || "").toUpperCase())}</span>` : "")) + dl;
  }
  return row;
}

// ---------- settings ----------
// Equipe › Seu nome: salva sozinho (autor das análises no Histórico) e avisa a equipe na nuvem
(function () {
  const inp = $("#userName"), out = $("#userNameSaved");
  if (!inp) return;
  let timer = null, last = null;
  async function save() {
    const v = inp.value.replace(/\s+/g, " ").trim();
    if (v === last) return;
    try {
      const r = await fetch("/api/settings", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ user_name: v }) });
      if (!r.ok) throw new Error();
      last = v;
      if (v) out.innerHTML = `<span class="save-chip">${ic("check", 12, 2.6)}Salvo</span>`;
      else out.textContent = "Sem nome: o Histórico mostra o nome do computador";
      fetch("/api/team/refresh", { method: "POST" }).catch(() => {});
    } catch (e) { out.textContent = "Não consegui salvar agora."; }
  }
  inp.addEventListener("input", () => { out.textContent = ""; clearTimeout(timer); timer = setTimeout(save, 800); });
  inp.addEventListener("change", () => { clearTimeout(timer); save(); });
  inp.addEventListener("focus", () => { if (last === null) last = inp.value.replace(/\s+/g, " ").trim(); });
})();

// passo a passo visual: criar e copiar a API key no Claude Console
async function loadSettings() {
  refreshEngine();
  try {
    const s = await fetch("/api/settings").then((r) => r.json());
    if ($("#bqNome")) { $("#bqNome").value = s.boutique_nome || ""; $("#bqFee").value = String(s.fee_padrao || "").replace(".", ",");
      $("#bqRet").value = s.retainer_padrao ? Number(s.retainer_padrao).toLocaleString("pt-BR") : ""; }
    $("#teamDir").value = s.team_dir || "";
    if ($("#userName") && document.activeElement !== $("#userName")) $("#userName").value = s.user_name || "";
    if ($("#licenseKey")) {
      $("#licenseKey").value = "";
      $("#licenseKey").placeholder = s.has_license ? (s.masked_license + " (salva)") : "cole a chave que você recebeu";
      if ($("#updateUrl")) $("#updateUrl").value = s.update_url || "";
    }
  } catch (e) {}
}
const bannerConnect = $("#bannerConnect");
if (bannerConnect) bannerConnect.addEventListener("click", (e) => {
  e.preventDefault(); switchTab("settings");
});
$("#saveSettings").addEventListener("click", async () => {
  const payload = {
    ...($("#bqNome") ? { boutique_nome: $("#bqNome").value, fee_padrao: $("#bqFee").value, retainer_padrao: $("#bqRet").value } : {}),
    team_dir: $("#teamDir").value,
    user_name: $("#userName") ? $("#userName").value : undefined,
    license_key: $("#licenseKey") ? $("#licenseKey").value : "",
    ...($("#updateUrl") ? { update_url: $("#updateUrl").value } : {}),
  };
  const sb = $("#saveSettings");
  sb.disabled = true; sb.className = "cta save-btn is-busy"; sb.innerHTML = `<span class="btn-spin"></span>Salvando…`;
  let ok = false;
  try {
    const r = await fetch("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    ok = r.ok;
  } catch (e) {}
  // o próprio botão confirma: fica verde com o check (ou vermelho se falhou) e volta a "Salvar"
  sb.className = "cta save-btn " + (ok ? "is-ok" : "is-err");
  sb.innerHTML = ok ? `<span class="btn-check">${ic("check", 16, 2.6)}</span>Salvo` : ic("alert", 15) + "Não salvou, tente de novo";
  setTimeout(() => { sb.className = "cta save-btn"; sb.textContent = "Salvar"; sb.disabled = false; }, ok ? 1600 : 2600);
  if (ok) loadSettings();
});

$("#pickTeamDir").addEventListener("click", async () => {
  const btn = $("#pickTeamDir"), old = btn.textContent;
  btn.disabled = true; btn.textContent = "Abrindo…";
  try {
    const d = await fetch("/api/pickfolder", { method: "POST" }).then((r) => r.json());
    if (d && d.path) {
      $("#teamDir").value = d.path;
      const r = await fetch("/api/settings", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ team_dir: d.path }) });
      toast(r.ok ? "Pasta da equipe salva" : "Não consegui salvar a pasta", r.ok ? "ok" : "err");
    }
  } catch (e) {}
  btn.disabled = false; btn.textContent = old;
});

// ---------- sector study ----------
let sPollT = null, sElapT = null, sT0 = 0;
const sectorInput = $("#sectorInput"), studyBtn = $("#studyBtn");
sectorInput.addEventListener("input", () => { studyBtn.disabled = !sectorInput.value.trim(); stPreviewSoon(); });

// prévia ao escolher o setor: indicadores do IBGE (se houver) e estudo já feito do mesmo setor
let stT = null, stSeq = 0, stLoaded = false;
const stBRL = (v) => !v ? "—" : v >= 1e9 ? "R$ " + (v / 1e9).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " bi"
  : v >= 1e6 ? "R$ " + (v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mi" : "R$ " + Math.round(v / 1e3).toLocaleString("pt-BR") + " mil";
function stPreviewSoon() { clearTimeout(stT); stT = setTimeout(stPreview, 450); }
async function stPreview() {
  const q = sectorInput.value.trim(), box = $("#stCheck"), my = ++stSeq;
  if (q.length < 3) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  let d; try { d = await fetch("/api/study/preview?" + new URLSearchParams({ sector: q })).then((r) => r.json()); } catch (e) { return; }
  if (my !== stSeq) return;                                   // o usuário já digitou outra coisa
  let h = "";
  if (d.existing && d.existing.length) {
    const e = d.existing[0];
    h += `<div class="st-warn">${ic("alert", 15)}<span>Você já tem um estudo ${e.how === "mesmo setor" ? "deste setor" : "da mesma atividade (CNAE)"}: <b>${esc(e.sector)}</b>, de ${esc(e.when)}. Gerar de novo cria outra versão.</span>` +
      `<button type="button" class="cta small ghost" data-open="${esc(e.file)}">${ic("external", 14)} Abrir</button></div>`;
  }
  if (d.ibge) {
    const g = d.ibge;
    if (g.levels && g.levels.length) {
      const r = g.levels[0];
      h += `<div class="st-ibge"><span class="st-ibge-ic">${ic("check", 15, 2)}</span><div><b>Dados oficiais do IBGE para esta atividade</b>` +
        `<span class="st-ibge-act">CNAE ${esc(g.cnae)} · ${esc(g.atividade)}</span><div class="st-ibge-kpis">` +
        `<div><small>Receita por pessoa ocupada</small><b>${stBRL(r.rpo)}</b></div>` +
        `<div><small>Pessoas ocupadas no setor</small><b>${r.pessoal ? Number(r.pessoal).toLocaleString("pt-BR") : "—"}</b></div>` +
        `<div><small>Receita do setor</small><b>${stBRL((r.receita_mil || 0) * 1000)}</b></div></div>` +
        `<small class="st-src">${esc(r.nivel)} ${esc(r.atividade)} · ${esc(r.fonte)}. Esses números entram no anexo do PDF.</small></div></div>`;
    } else {
      h += `<div class="st-note">${ic("chart", 14)}<span>Atividade CNAE ${esc(g.cnae)} (${esc(g.atividade)}). O IBGE não publica receita por pessoa ocupada para ela; o estudo usa as fontes da web.</span></div>`;
    }
  }
  box.innerHTML = h; box.classList.toggle("hidden", !h);
}
async function loadStudyHome() {
  try {
    const d = await fetch("/api/study/home").then((r) => r.json());

    const box = $("#stRecent");
    if (d.recent && d.recent.length) {
      box.innerHTML = `<div class="st-recent-h"><b>Estudos recentes da equipe</b><span>${d.total}</span><a href="#" data-goto="history" class="lic-link">ver todos no Histórico</a></div>` +
        `<div class="st-cards">${d.recent.slice(0, 5).map((r) => `<div class="st-card"><b title="${esc(r.sector)}">${esc(r.sector)}</b>` +
          `<small>${esc(r.when)} · ${r.mine ? "você" : esc(r.by)}</small><div class="st-card-a">` +
          `<button type="button" class="cta small ghost" data-open="${esc(r.file)}">${ic("external", 14)} Abrir</button>` +
          `<button type="button" class="hist-act" title="Salvar em Downloads" data-file="${esc(r.file)}">${ic("download", 15)}</button>` +
          `<button type="button" class="hist-act" title="Anexar à pasta do deal" data-st-attach="${esc(r.file)}">${ic("columns", 15)}</button></div></div>`).join("")}</div>`;
      box.classList.remove("hidden");
    } else box.classList.add("hidden");
  } catch (e) {}
  if (stLoaded) return;
  stLoaded = true;
  try {                                                      // 8 ideias de nicho, sorteadas a cada abertura
    const nichos = await fetch("/static/data/setores_nicho.json").then((r) => r.json());
    const pick = nichos.slice().sort(() => Math.random() - 0.5).slice(0, 8);
    $("#stSugs").innerHTML = pick.map((n) => `<button type="button" class="st-sug" data-st-sug="${esc(n)}">${esc(n.replace(/\s+no Brasil$/i, ""))}</button>`).join("");
  } catch (e) {}
}
document.addEventListener("click", (e) => {
  const sg = e.target.closest("[data-st-sug]");
  if (sg) { sectorInput.value = sg.dataset.stSug; sectorInput.dispatchEvent(new Event("input", { bubbles: true })); sectorInput.focus(); return; }
  const at = e.target.closest("[data-st-attach]");
  if (at && window.ppAttachFile) window.ppAttachFile(at.dataset.stAttach);
});
function setSP(p) { p = Math.max(0, Math.min(100, Math.round(p))); $("#sFill").style.width = p + "%"; $("#sPct").textContent = p + "%"; }
function showSRun() {
  $("#sRun").classList.remove("hidden"); $("#sResult").classList.add("hidden");
  $("#sError").classList.add("hidden"); $("#sRing").classList.remove("hidden");
  $("#sStage").textContent = "Enviando…"; $("#sDetail").textContent = ""; barS.start();
  sT0 = Date.now(); clearInterval(sElapT);
  sElapT = setInterval(() => { const s = Math.floor((Date.now() - sT0) / 1000);
    $("#sElapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s/60)}m ${s%60}s`; }, 1000);
}
function sErr(m) {
  clearInterval(sPollT); clearInterval(sElapT);
  $("#sRing").classList.add("hidden"); $("#sStage").textContent = "Erro";
  $("#sError").textContent = m; $("#sError").classList.remove("hidden");
}
studyBtn.addEventListener("click", async () => {
  const sector = sectorInput.value.trim(); if (!sector) return;
  studyBtn.disabled = true; showSRun();
  try {
    const r = await fetch("/api/study", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sector }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Falha ao iniciar.");
    sPoll(d.job_id);
  } catch (e) { sErr(e.message); studyBtn.disabled = false; }
});
function sPoll(id) {
  clearInterval(sPollT);
  addCancelBtn("#sRun .run-head", id);
  sPollT = setInterval(async () => {
    try {
      const j = await fetch("/api/job/" + id).then((r) => r.json());
      $("#sStage").textContent = j.stage || "Processando…";
      $("#sDetail").textContent = j.detail || "";
      if (typeof j.progress === "number") barS.to(j.progress);
      if (j.status === "canceled") {
        clearInterval(sPollT); clearInterval(sElapT); barS.stop(); rmCancelBtn("#sRun .run-head");
        $("#sRing").classList.add("hidden"); $("#sStage").textContent = "Estudo cancelado";
        $("#sDetail").textContent = ""; studyBtn.disabled = false; return;
      }
      if (j.status === "done") {
        clearInterval(sPollT); clearInterval(sElapT); rmCancelBtn("#sRun .run-head"); barS.finish();
        $("#sRing").classList.add("hidden"); $("#sStage").innerHTML = "Concluído " + ic("check", 14);
        $("#sName").textContent = j.company || "";
        $("#sOpen").dataset.open = j.output;
        $("#sDownload").dataset.file = j.output;
        $("#sDownload").innerHTML = ic("download", 14) + ((j.output || "").endsWith(".pdf") ? " Salvar PDF" : " Salvar HTML");
        $("#sAttach").dataset.stAttach = j.output;
        $("#sResult").classList.remove("hidden");
        studyBtn.disabled = false; sectorInput.value = ""; $("#stCheck").classList.add("hidden");
        loadStudyHome();
        notifyDone();
      } else if (j.status === "error") { barS.stop(); rmCancelBtn("#sRun .run-head"); sErr(j.error || "Erro desconhecido."); addRetry($("#sError"), "#studyBtn"); studyBtn.disabled = false; }
    } catch (e) {}
  }, 2000);
}

// ---------- precedent transactions (peers) ----------
let pPollT = null, pElapT = null, pT0 = 0;
const cnpjInput = $("#cnpjInput"), peersBtn = $("#peersBtn");
const cnpjDigits = (s) => (s || "").replace(/\D/g, "");
function maskCnpj(d) {
  d = d.slice(0, 14);
  return d.replace(/^(\d{2})(\d)/, "$1.$2").replace(/^(\d{2})\.(\d{3})(\d)/, "$1.$2.$3")
    .replace(/\.(\d{3})(\d)/, ".$1/$2").replace(/(\d{4})(\d)/, "$1-$2");
}
cnpjInput.addEventListener("input", (e) => {
  const atEnd = cnpjInput.selectionStart === cnpjInput.value.length;
  if (atEnd && e.inputType !== "deleteContentBackward") cnpjInput.value = maskCnpj(cnpjDigits(cnpjInput.value));
  peersBtn.disabled = cnpjDigits(cnpjInput.value).length !== 14;
}, true);
function fmtShortBRL(v) {
  if (v >= 1e9) return "R$ " + (v / 1e9).toFixed(1).replace(".", ",").replace(",0", "") + " bi";
  if (v >= 1e6) return "R$ " + (v / 1e6).toFixed(1).replace(".", ",").replace(",0", "") + " mi";
  if (v >= 1e3) return "R$ " + Math.round(v / 1e3) + " mil";
  return "R$ " + v;
}
function txNumbers() {
  const rev = +cnpjDigits($("#tgtRevenue").value) || 0, eb = +cnpjDigits($("#tgtEbitda").value) || 0;
  $("#tgtRevenueHint").textContent = rev ? "≈ " + fmtShortBRL(rev) + " por ano" : "";
  $("#tgtEbitdaHint").textContent = eb ? "≈ " + fmtShortBRL(eb) + " por ano" : "";
  const m = $("#txMargin");
  if (rev && eb) {
    const pct = eb / rev * 100;
    m.className = "tx-margin" + (pct > 100 ? " warn" : "");
    m.innerHTML = pct > 100 ? ic("alert", 14) + "<span>O EBITDA está maior que a receita: confira os valores</span>"
      : ic("chart", 14) + `<span>Margem EBITDA de <b>${pct.toFixed(1).replace(".", ",")}%</b></span>`;
  } else m.className = "tx-margin hidden";
}
for (const sel of ["#tgtRevenue", "#tgtEbitda"]) $(sel).addEventListener("input", (e) => {
  const inp = e.target, d = cnpjDigits(inp.value).replace(/^0+(?=\d)/, "").slice(0, 15);
  inp.value = d ? Number(d).toLocaleString("pt-BR") : "";
  txNumbers();
});
async function loadTxHome() {
  renderAnQuota();
  const box = $("#txRecent");
  try {
    const { items } = await fetch("/api/history").then((r) => r.json());
    const seen = new Set();
    const tx = (items || []).filter((i) => i.kind === "transacoes" && !/\.json$/i.test(i.file || "")).filter((i) => {
      const k = (i.company || i.file).toLowerCase(); return !seen.has(k) && seen.add(k); });
    if (!tx.length) { box.classList.add("hidden"); return; }
    box.innerHTML = `<div class="an-card-h"><b>Buscas recentes</b><a href="#" data-goto="history" class="lic-link">ver todas</a></div>`
      + `<ul class="an-rec">${tx.slice(0, 4).map((i) => `<li data-open="${esc(i.file)}" title="Abrir o relatório"><span class="an-rec-t">`
        + `<b>${esc(i.company || i.file)}</b><small>${esc((i.modified || "").slice(0, 10))}${i.mine ? "" : " · " + esc(i.author || "equipe")}</small></span>`
        + `<span class="badge setor">${/\.pdf$/i.test(i.file) ? "PDF" : "HTML"}</span></li>`).join("")}</ul>`;
    box.classList.remove("hidden");
  } catch (e) { box.classList.add("hidden"); }
}
$("#pSeeTable").addEventListener("click", (e) => {
  e.preventDefault();
  $("#pTable").scrollIntoView({ behavior: "smooth", block: "start" });
});

const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function fmtBRL(v) {
  if (v == null || isNaN(v)) return "n.d.";
  const a = Math.abs(v);
  if (a >= 1e9) return "R$ " + (v / 1e9).toFixed(1).replace(".", ",") + " bi";
  if (a >= 1e6) return "R$ " + Math.round(v / 1e6) + " mi";
  if (a >= 1e3) return "R$ " + Math.round(v / 1e3) + " mil";
  return "R$ " + Math.round(v);
}
const fmtMult = (v) => (v == null || isNaN(v)) ? "n.d." : v.toFixed(1).replace(".", ",") + "x";
const fmtPct = (v) => (v == null || isNaN(v)) ? "n.d." : Math.round(v) + "%";

/* ---------------- Checagem Rápida CGU (Portal da Transparência) ---------------- */
function gcMeter(dep) {
  if (!dep) return "";
  const pct = Math.max(0, Math.min(100, dep.pct));
  return `<div class="gc-dep gc-${dep.band}">
      <div class="gc-dep-head">
        <div class="gc-dep-pct">${String(dep.pct).replace(".", ",")}%</div>
        <div class="gc-dep-lbl"><b>Dependência de receita pública</b><span>${esc(dep.label)}</span></div>
      </div>
      <div class="gc-meter"><span class="gc-meter-mark" style="left:${pct}%"></span></div>
      <div class="gc-dep-sub">${fmtBRL(dep.annual_public)} em contratos federais (anualizado) sobre ${fmtBRL(dep.receita)} de receita informada</div>
    </div>`;
}
function ddTiles(d) {
  const ver = (v) => { v = String(v || ""); return /^\d{8}$/.test(v) ? `${v.slice(6)}/${v.slice(4, 6)}/${v.slice(0, 4)}` : /^\d{4}T\d$/.test(v) ? `${v[5]}º tri/${v.slice(0, 4)}` : esc(v); };
  const br = (s) => /^\d{4}-\d{2}-\d{2}/.test(s || "") ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : esc(s || "");
  const t = d.certidoes || {}, bases = ((d.dd || {}).bases) || {}, ddok = (d.dd || {}).ok;
  const tile = (cls, icn, k, v, l) => `<div class="gc-tile ${cls}"><div class="gc-tk">${ic(icn, 15)} ${k}</div><div class="gc-tv">${v}</div>${l ? `<div class="gc-tl">${l}</div>` : ""}</div>`;
  const na = (k) => tile("na", "clock", k, "Indisponível agora", "Tente de novo em alguns minutos");
  const out = [];
  // certidão consolidada do TCU (TCU, CNJ, CEIS, CNEP)
  if (!t.ok) out.push(na("Certidões TCU / CNJ"));
  else if (t.consta) out.push(tile("bad", "alert", "Certidões TCU / CNJ", `Consta em ${t.consta}`,
    t.itens.filter((i) => i.situacao === "CONSTA").map((i) => esc(i.descricao)).join("<br>")));
  else out.push(tile(t.indisp ? "warn" : "ok", t.indisp ? "clock" : "check", "Certidões TCU / CNJ",
    t.indisp ? `Nada consta em ${t.itens.length - t.indisp} de ${t.itens.length}` : `Nada consta (${t.itens.length})`,
    t.indisp ? t.itens.filter((i) => i.situacao !== "NADA_CONSTA").map((i) => esc(i.descricao) + ": indisponível").join("<br>") : "Inidôneos, improbidade, CEIS e CNEP"));
  // dívida ativa (PGFN)
  const pg = bases.pgfn || {};
  if (!ddok || !pg.ver) out.push(na("Dívida ativa (PGFN)"));
  else if (!pg.rec) out.push(tile("ok", "check", "Dívida ativa (PGFN)", "Nada inscrito", `Posição ${ver(pg.ver)}, matriz e filiais`));
  else {
    const s = pg.rec.s || {}, lbl = { cb: "Em cobrança", ng: "Parcelada", ga: "Garantida", su: "Suspensa (judicial)", ou: "Outras" };
    const cls = s.cb && s.cb[1] > 0 ? "bad" : "warn";
    out.push(tile(cls, "alert", "Dívida ativa (PGFN)", `${fmtBRL(pg.rec.v)} · ${pg.rec.n} inscrições`,
      Object.keys(lbl).filter((k) => s[k]).map((k) => `${lbl[k]}: ${fmtBRL(s[k][1])}`).join("<br>") + (pg.rec.aj ? `<br>${pg.rec.aj} ajuizada(s)` : "")));
  }
  // IBAMA
  const ib = bases.ibama || {};
  if (!ddok || !ib.ver) out.push(na("Meio ambiente (IBAMA)"));
  else if (!ib.rec) out.push(tile("ok", "check", "Meio ambiente (IBAMA)", "Sem autos nem embargos", "Autos de infração e áreas embargadas"));
  else out.push(tile(ib.rec.en ? "bad" : "warn", "alert", "Meio ambiente (IBAMA)",
    `${ib.rec.an} auto(s) · ${fmtBRL(ib.rec.av)}`,
    (ib.rec.en ? `${ib.rec.en} embargo(s) ativo(s) · ${String(ib.rec.ea).replace(".", ",")} ha<br>` : "") + (ib.rec.ad ? `Último auto em ${br(ib.rec.ad)}` : "")));
  // trabalho escravo (MTE)
  const mt = bases.mte || {};
  if (!ddok || !mt.ver) out.push(na("Trabalho escravo (MTE)"));
  else if (!mt.rec) out.push(tile("ok", "check", "Trabalho escravo (MTE)", "Não consta", `Cadastro de Empregadores de ${ver(mt.ver)}`));
  else { const it = (mt.rec.it || [])[0] || {};
    out.push(tile("bad", "alert", "Trabalho escravo (MTE)", "Consta no cadastro", `${it.tr || "?"} trabalhador(es) · inclusão ${esc(it.inc || it.dec || "")}`)); }
  return `<div class="gc-sub">Certidões e bases oficiais</div><div class="gc-tiles gc-dd">${out.join("")}</div>`;
}
function renderGovCheck(d) {
  const box = $("#gcResult");
  if (!d || !d.ok) {
    const msg = d && d.error === "no_key" ? "A checagem rápida precisa de uma licença ativa do MergeDesk."
      : d && d.error === "invalid_key" ? "O Portal da Transparência recusou a consulta agora. Tente de novo em alguns minutos."
      : ((d && d.error) || "Falha na checagem.");
    box.innerHTML = `<div class="gc-err">${esc(msg)}</div>`;
    box.classList.remove("hidden"); return;
  }
  const e = d.empresa || {}, sc = d.sancoes || { ceis: [], cnep: [] }, ct = d.contratos || {}, pp = d.peps || [];
  const nSanc = (sc.ceis || []).length + (sc.cnep || []).length;
  // tile Sanções
  let sancT = nSanc
    ? `<div class="gc-tile bad"><div class="gc-tk">${ic("alert", 15)} Sancionada</div>
        <div class="gc-tv">${nSanc} sanção${nSanc === 1 ? "" : "ões"}</div>
        <div class="gc-tl">${(sc.ceis.concat(sc.cnep)).slice(0, 4).map((s) => `${esc(s.tipo)} · ${esc(s.orgao)}`).join("<br>")}</div></div>`
    : `<div class="gc-tile ok"><div class="gc-tk">${ic("check", 15)} Sem sanções</div>
        <div class="gc-tv">CEIS / CNEP limpos</div></div>`;
  // tile Contratos
  let contrT = ct.count
    ? `<div class="gc-tile warn"><div class="gc-tk">${ic("building", 15)} Contratos públicos</div>
        <div class="gc-tv">${ct.count}${ct.capped ? "+" : ""} contratos · ${fmtBRL(ct.total)}</div>
        <div class="gc-tl">${(ct.orgaos || []).slice(0, 3).map((o) => `${esc(o.nome)} · ${fmtBRL(o.valor)}`).join("<br>") || "—"}</div></div>`
    : `<div class="gc-tile ok"><div class="gc-tk">${ic("check", 15)} Sem contratos federais</div>
        <div class="gc-tv">Nenhum na base da CGU</div></div>`;
  // tile PEP
  let pepT = pp.length
    ? `<div class="gc-tile warn"><div class="gc-tk">${ic("user", 15)} Sócio PEP</div>
        <div class="gc-tv">${pp.length} possível${pp.length === 1 ? "" : "is"}</div>
        <div class="gc-tl">${pp.slice(0, 4).map((p) => `${esc(p.socio)} · ${esc(p.funcao)}`).join("<br>")}</div></div>`
    : `<div class="gc-tile ok"><div class="gc-tk">${ic("check", 15)} Sócios sem PEP</div>
        <div class="gc-tv">${(e.socios || []).length} sócio(s) checado(s)</div></div>`;
  box.innerHTML = `
    <div class="gc-emp"><b>${esc(e.razao_social || d.cnpj)}</b>
      <span class="gc-emp-sub">${esc(d.cnpj)}${e.situacao ? " · " + esc(e.situacao) : ""}${e.municipio ? " · " + esc(e.municipio) + "/" + esc(e.uf) : ""}</span></div>
    ${gcMeter(d.dependencia)}
    <div class="gc-tiles">${sancT}${contrT}${pepT}</div>
    ${ddTiles(d)}`;
  box.classList.remove("hidden");
}
async function runGovCheck() {
  const btn = $("#gcBtn"), box = $("#gcResult");
  const cnpj = ($("#lgCnpj").value || "").replace(/\D/g, "");          // mesmo CNPJ do Raio-X completo
  if (cnpj.length !== 14) { box.innerHTML = `<div class="gc-err">Informe um CNPJ com 14 dígitos.</div>`; box.classList.remove("hidden"); return; }
  const receita = ($("#gcReceita").value || "").replace(/\D/g, "");
  btn.disabled = true; const old = btn.innerHTML; btn.innerHTML = "Checando…";
  box.classList.remove("hidden"); box.innerHTML = `<div class="gc-loading">Consultando as bases oficiais (CGU, TCU, PGFN, IBAMA e MTE)…</div>`;
  try {
    const d = await fetch("/api/govcheck", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cnpj, receita: receita ? Number(receita) : null }),
    }).then((r) => r.json());
    renderGovCheck(d);
  } catch (e) {
    box.innerHTML = `<div class="gc-err">Erro: ${esc(e.message)}</div>`;
  }
  btn.disabled = false; btn.innerHTML = old;
}
if ($("#gcBtn")) {
  $("#gcBtn").addEventListener("click", runGovCheck);
  $("#gcReceita").addEventListener("keydown", (ev) => { if (ev.key === "Enter") runGovCheck(); });
}

function setPP(p) { p = Math.max(0, Math.min(100, Math.round(p))); $("#pFill").style.width = p + "%"; $("#pPct").textContent = p + "%"; }
function showPRun() {
  $("#pRun").classList.remove("hidden"); $("#pResult").classList.add("hidden");
  $("#pRun").scrollIntoView({ behavior: "smooth", block: "nearest" });
  $("#pError").classList.add("hidden"); $("#pRing").classList.remove("hidden");
  $("#pTable").classList.add("hidden"); $("#pTable").innerHTML = "";
  $("#pSeeTable").classList.add("hidden");
  $("#pStage").textContent = "Enviando…"; $("#pDetail").textContent = ""; barP.start();
  pT0 = Date.now(); clearInterval(pElapT);
  pElapT = setInterval(() => { const s = Math.floor((Date.now() - pT0) / 1000);
    $("#pElapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s/60)}m ${s%60}s`; }, 1000);
}
function pErr(m) {
  clearInterval(pPollT); clearInterval(pElapT);
  $("#pRing").classList.add("hidden"); $("#pStage").textContent = "Erro";
  $("#pError").textContent = m; $("#pError").classList.remove("hidden");
}
peersBtn.addEventListener("click", async () => {
  const cnpj = cnpjDigits(cnpjInput.value);
  if (cnpj.length !== 14) return;
  peersBtn.disabled = true; showPRun();
  const body = {
    cnpj,
    name: ($("#cnpjName").value || "").trim(),
    revenue: cnpjDigits($("#tgtRevenue").value),      // só dígitos: "1.000" não vira 1 no servidor
    ebitda: cnpjDigits($("#tgtEbitda").value),
  };
  try {
    const r = await fetch("/api/transactions", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || d.error || "Falha ao iniciar.");
    pPoll(d.job_id);
  } catch (e) { pErr(e.message); peersBtn.disabled = false; }
});
function pPoll(id) {
  clearInterval(pPollT);
  addCancelBtn("#pRun .run-head", id);
  pPollT = setInterval(async () => {
    try {
      const j = await fetch("/api/job/" + id).then((r) => r.json());
      $("#pStage").textContent = j.stage || "Processando…";
      $("#pDetail").textContent = j.detail || "";
      if (typeof j.progress === "number") barP.to(j.progress);
      if (j.status === "canceled") {
        clearInterval(pPollT); clearInterval(pElapT); barP.stop(); rmCancelBtn("#pRun .run-head");
        $("#pRing").classList.add("hidden"); $("#pStage").textContent = "Busca cancelada";
        $("#pDetail").textContent = ""; peersBtn.disabled = false; return;
      }
      if (j.status === "done") {
        clearInterval(pPollT); clearInterval(pElapT); rmCancelBtn("#pRun .run-head"); barP.finish();
        $("#pRing").classList.add("hidden"); $("#pStage").innerHTML = "Concluído " + ic("check", 14);
        $("#pName").textContent = j.company || "";
        $("#pOpen").dataset.open = j.output; $("#pDeal").dataset.dealFile = j.output;
        $("#pDownload").dataset.file = j.output;
        $("#pDownload").innerHTML = ic("download", 14) + ((j.output || "").endsWith(".pdf") ? " Salvar PDF" : " Salvar HTML");
        $("#pResult").classList.remove("hidden");
        if (j.data) {
          renderTxTable(j.data);
          const n = (j.data.transactions || []).length;
          const see = $("#pSeeTable");
          see.innerHTML = ic("table", 14) + (n ? ` Ver tabela (${n} transações)` : " Ver tabela");
          see.classList.remove("hidden");
          // bring the table into view so the user knows it is there
          setTimeout(() => $("#pTable").scrollIntoView({ behavior: "smooth", block: "start" }), 400);
        }
        peersBtn.disabled = cnpjDigits(cnpjInput.value).length !== 14;
        loadTxHome();
        notifyDone();
      } else if (j.status === "error") { barP.stop(); rmCancelBtn("#pRun .run-head"); pErr(j.error || "Erro desconhecido."); addRetry($("#pError"), "#peersBtn"); peersBtn.disabled = false; }
    } catch (e) {}
  }, 2500);
}
function renderTxTable(data) {
  const wrap = $("#pTable"); wrap.classList.remove("hidden");
  const t = data.target || {}, s = data.summary || {};
  let txs = data.transactions || [];
  const tline = [t.atividade, t.setor, t.regiao, t.cnpj].filter(Boolean).map(esc).join(" · ");
  let html = `<div class="tx-target"><div class="tx-h">${esc(t.razao_social || t.nome_fantasia || "Empresa-alvo")}</div>` +
    `<div class="tx-sub">${tline}</div>` +
    (data.confidence ? `<div class="tx-conf">Confiança dos dados: <b>${esc(data.confidence)}</b></div>` : "") + `</div>`;

  // summary pills
  const pill = (lbl, st) => st ? `<div class="tx-pill"><span>${lbl}</span><b>${fmtMult(st.median)}</b>` +
    `<small>n=${st.n} · ${fmtMult(st.min)}–${fmtMult(st.max)}</small></div>` : "";
  html += `<div class="tx-pills">${pill("Mediana EV/EBITDA", s.ev_ebitda)}${pill("Mediana EV/Receita", s.ev_revenue)}</div>`;

  // implied valuation
  const imp = s.implied || {};
  if (imp.ev_ebitda || imp.ev_revenue) {
    html += `<div class="tx-implied"><div class="tx-h2">Valuation implícito (pela mediana)</div>`;
    if (imp.ev_ebitda) html += `<div>EV/EBITDA: ${fmtMult(imp.ev_ebitda.multiple)} × ${fmtBRL(imp.ev_ebitda.metric)} = <b>${fmtBRL(imp.ev_ebitda.ev)}</b></div>`;
    if (imp.ev_revenue) html += `<div>EV/Receita: ${fmtMult(imp.ev_revenue.multiple)} × ${fmtBRL(imp.ev_revenue.metric)} = <b>${fmtBRL(imp.ev_revenue.ev)}</b></div>`;
    if (imp.listadas_ev_ebitda) html += `<div>EV/EBITDA das listadas: ${fmtMult(imp.listadas_ev_ebitda.multiple)} × ${fmtBRL(imp.listadas_ev_ebitda.metric)} = ${fmtBRL(imp.listadas_ev_ebitda.ev)} <span class="muted">(antes do desconto de empresa fechada)</span></div>`;
    html += `</div>`;
  }

  // comparação por região (e referência do Damodaran)
  const REG = ["Brasil", "Américas", "Europa", "Outros"], byr = s.by_region || {}, dmk = (data.market || {}).damodaran;
  if (Object.keys(byr).length || dmk) {
    const cell = (st) => st ? `<b>${fmtMult(st.median)}</b> <span class="muted">(${st.n})</span>` : "n.d.";
    let rr = REG.filter((g) => byr[g]).map((g) => `<tr><td><b>${g}</b></td><td>${byr[g].n_tx}</td><td>${cell(byr[g].ev_ebitda)}</td>` +
      `<td>${cell(byr[g].ev_revenue)}</td><td>${byr[g].implied_ev_ebitda ? fmtBRL(byr[g].implied_ev_ebitda) : "n.d."}</td></tr>`).join("");
    if (dmk) rr += [["em", "emergentes"], ["us", "EUA"], ["eu", "Europa"], ["gl", "global"]]
      .filter(([k]) => dmk["ev_ebitda_" + k] != null || dmk["ev_receita_" + k] != null)
      .map(([k, l]) => `<tr class="tx-dmk"><td>Damodaran · ${l}</td><td></td><td>${fmtMult(dmk["ev_ebitda_" + k])}</td><td>${fmtMult(dmk["ev_receita_" + k])}</td><td></td></tr>`).join("");
    html += `<div class="tx-h2">Comparação por região</div><div class="txscroll"><table class="txtable txreg"><thead><tr><th>Região</th><th>Transações</th>` +
      `<th>Mediana EV/EBITDA (n)</th><th>Mediana EV/Receita (n)</th><th>EV implícito (EV/EBITDA)</th></tr></thead><tbody>${rr}</tbody></table></div>` +
      (dmk ? `<div class="tx-note">Damodaran (NYU${dmk.data ? ", " + esc(dmk.data.slice(0, 4)) : ""}) · ${esc(dmk.name)}: médias de empresas listadas do setor, como referência; não são transações.</div>` : "");
  }

  // table
  if (!txs.length) {
    html += `<div class="muted" style="padding:8px 2px">Nenhuma transação com fonte pública foi encontrada.</div>`;
  } else {
    let rows = "", lastG = null;
    const grp = (x) => x.region_group || (/^bra[sz]il/i.test(x.country || "") ? "Brasil" : "Outros");   // resultados antigos não têm a região
    txs = REG.flatMap((g) => txs.filter((x) => grp(x) === g)).concat(txs.filter((x) => !REG.includes(grp(x))));
    txs.forEach((x, i) => {
      if (grp(x) !== lastG) {
        lastG = grp(x);
        const n = txs.filter((y) => grp(y) === lastG).length;
        rows += `<tr class="tx-grp"><td colspan="15">${esc(lastG)} · ${n} transaç${n === 1 ? "ão" : "ões"}</td></tr>`;
      }
      const reg = [x.country, x.region].filter((v) => v && v !== "n.d.").map(esc).join(" / ");
      const src = x.source_url
        ? `<span class="tx-src" title="${esc(x.source_url)}">${esc(x.source_name || "fonte")}</span>`
        : "n.d.";
      rows += `<tr><td>${i + 1}</td><td>${esc(x.date)}</td><td>${esc(x.target_name)}</td>` +
        `<td>${esc(x.activity)}</td><td>${esc(x.acquirer)}</td><td>${reg}</td>` +
        `<td>${fmtPct(x.stake_pct)}</td><td class="tx-ev">${fmtBRL(x.ev_brl)}${x.ev_original && grp(x) !== "Brasil" ? `<br><span class="muted">${esc(String(x.ev_original).split(/[(;]/)[0].trim())}</span>` : ""}</td>` +
        `<td>${fmtBRL(x.revenue_brl)}</td><td>${fmtBRL(x.ebitda_brl)}</td>` +
        `<td>${fmtMult(x.ev_revenue)}</td><td>${fmtMult(x.ev_ebitda)}</td>` +
        `<td class="tx-adv">${[x.advisor_sell && "<span>Vend.</span> " + esc(x.advisor_sell), x.advisor_buy && "<span>Comp.</span> " + esc(x.advisor_buy)].filter(Boolean).join("<br>") || "n.d."}</td><td>${src}</td></tr>`;
    });
    html += `<div class="txscroll"><table class="txtable"><thead><tr>` +
      `<th>#</th><th>Data</th><th>Empresa adquirida</th><th>Atividade</th><th>Adquirente</th>` +
      `<th>País/Região</th><th>%</th><th>EV (R$)</th><th>Receita</th><th>EBITDA</th>` +
      `<th>EV/Rec</th><th>EV/EBITDA</th><th>Assessores</th><th>Fonte</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    const mk = data.market || {};
    if ((mk.rows || []).length) {
      const mrow = (r) => `<tr><td>${esc(r.nome)}</td><td>${esc((r.tickers || []).slice(0, 2).join("/"))}</td><td>${esc(r.ano || "")}</td>` +
        `<td>${fmtBRL(r.receita)}</td><td>${fmtBRL(r.ebitda)}</td><td>${fmtBRL(r.mcap)}</td><td>${fmtBRL(r.ev)}</td>` +
        `<td>${fmtMult(r.ev_ebitda)}</td><td>${fmtMult(r.ev_receita)}</td></tr>`;
      const med = (st) => st ? `<b>${fmtMult(st.median)}</b>` : "n.d.";
      html += `<div class="tx-h2" style="margin-top:18px">Múltiplos de mercado · empresas listadas comparáveis</div>` +
        `<div class="txscroll"><table class="txtable txmk"><thead><tr><th>Empresa</th><th>Ticker</th><th>Ano</th><th>Receita</th><th>EBITDA</th>` +
        `<th>Valor de mercado</th><th>EV</th><th>EV/EBITDA</th><th>EV/Receita</th></tr></thead><tbody>${mk.rows.map(mrow).join("")}` +
        `<tr class="tx-med"><td>Mediana</td><td></td><td></td><td></td><td></td><td></td><td></td><td>${med(mk.ev_ebitda)}</td><td>${med(mk.ev_receita)}</td></tr></tbody></table></div>` +
        `<div class="tx-note">Balanço anual da CVM e cotação da B3 de ${esc(mk.cotacao || "n.d.")}. Empresas de capital aberto costumam valer mais que fechadas.</div>`;
    }
    const advs = data.advisors || [];
    if (advs.length) {
      html += `<div class="tx-h2" style="margin-top:18px">Assessores mais ativos no setor</div><div class="tx-advs">` +
        advs.slice(0, 8).map((a) => `<div class="tx-advc"><b>${esc(a.name)}</b><span>${a.n} transaç${a.n === 1 ? "ão" : "ões"} · ${esc(a.sides.join(" e "))}</span><small>${esc(a.deals.join(", "))}</small></div>`).join("") + `</div>`;
    }
    html += `<div class="tx-note">Valores não divulgados aparecem como “n.d.”. Múltiplos calculados a partir dos valores divulgados (ou da própria fonte). Confirme cada dado na fonte antes de decidir. Links completos no PDF.</div>`;
  }
  wrap.innerHTML = html;
}

// ---------- screening / prospecção ----------
let scrSchema = null, scrPoll = null;
const fmtMB = (b) => Math.round((b || 0) / 1e6).toLocaleString("pt-BR") + " MB";
const fmtVer = (v) => { v = String(v || ""); return v.length === 6 ? v.slice(4) + "/" + v.slice(0, 4) : v; };
// base de empresas: baixa do servidor na primeira vez (com progresso) e oferece atualização mensal
function renderScrBase(ok, d) {
  const banner = $("#scrBaseBanner"), job = d.job || {}, rem = d.remote, loc = d.local;
  $("#scrBtn").disabled = !ok;
  if (job.running) {
    const pct = job.total ? Math.min(100, Math.round(job.done / job.total * 100)) : 0;
    banner.classList.remove("hidden");
    banner.innerHTML = `<div class="scr-dl"><b class="scr-dl-t"><span class="radar sm"></span>${job.phase === "conferindo" ? "Conferindo a base…" : "Baixando a base de empresas…"}</b>`
      + `<span class="muted"> ${fmtMB(job.done)} de ${fmtMB(job.total)} · ${pct}%</span>`
      + `<div class="scr-bar"><i style="width:${pct}%"></i></div>`
      + `<span class="muted">Pode continuar usando o app. Se a internet cair, o download continua de onde parou.</span></div>`;
    clearTimeout(scrPoll);
    scrPoll = setTimeout(async () => { const s = await fetch("/api/screening/base").then((r) => r.json()).catch(() => null);
      if (s && !s.job.running) loadScreening(); else if (s) renderScrBase(ok, s); }, 1000);
    return;
  }
  if (!ok) {
    banner.classList.remove("hidden");
    if (rem) {
      banner.innerHTML = `<div class="scr-dl"><b>Baixe a base de empresas para começar</b>`
        + `<span class="muted">Todas as empresas ativas Ltda e S.A. do Brasil, da Receita Federal (${fmtVer(rem.version)}). `
        + `${fmtMB(rem.size)}, baixado uma única vez; depois a Prospecção roda direto no seu computador.</span>`
        + (job.error ? `<span class="run-error">${esc(job.error)}</span>` : "")
        + `<div><button type="button" class="cta small" id="scrGetBase">${job.error ? "Tentar de novo" : "Baixar base (" + fmtMB(rem.size) + ")"}</button></div></div>`;
    } else {
      banner.innerHTML = ic("alert", 15) + " Não consegui falar com o servidor da base de empresas. Verifique a internet e abra a aba de novo.";
    }
  } else if (d.update && rem) {
    banner.classList.remove("hidden");
    banner.innerHTML = `<div class="scr-dl"><span>${d.revisao
        ? `Nova revisão da base de empresas de ${fmtVer(rem.version)} disponível, com dados melhorados.`
        : `Base de empresas atualizada disponível (${fmtVer(rem.version)}; a sua é de ${fmtVer(loc && loc.version)}).`}</span>`
      + `<div><button type="button" class="cta small ghost" id="scrGetBase">Atualizar base (${fmtMB(rem.size)})</button></div></div>`;
  } else { banner.classList.add("hidden"); banner.innerHTML = ""; }
  const b = $("#scrGetBase");
  if (b) b.onclick = async () => {
    b.disabled = true; b.textContent = "Iniciando…";
    const r = await fetch("/api/screening/base/download", { method: "POST" });
    if (!r.ok) { const e = await r.json().catch(() => ({})); b.disabled = false; b.textContent = "Tentar de novo";
      banner.insertAdjacentHTML("beforeend", `<span class="run-error">${esc(e.detail || "Não foi possível iniciar o download.")}</span>`); return; }
    loadScreening();
  };
}
async function loadScreening() {
  try {
    const s = await fetch("/api/screening/schema").then((r) => r.json());
    scrSchema = s.filters || [];
    renderScrBase(s.base_ok, s.download || {});
    // na primeira vez, os filtros da tese escolhida; depois, o que a pessoa mexeu continua ao voltar para a aba
    if (!document.querySelector("#scrFilters [data-fid]")) renderScreeningFilters(comTese(scrSchema));
  } catch (e) {}
}
// ------------------------------------------------------------ tese da Prospecção
// Cada tese guarda os filtros da Prospecção (ou usa os estados e a faixa de faturamento do foco do fundo). Escolher a
// tese preenche os filtros; a nota de encaixe e a chance na faixa de faturamento seguem a tese escolhida.
let SCR_TESE = { id: "", filtros: {}, salva: false, nome: "" };
function comTese(schema) {
  const f = SCR_TESE.filtros || {};
  return (schema || []).map((x) => (f[x.id] !== undefined ? { ...x, default: f[x.id] } : x));
}
function infoTese() {
  const el = $("#scrTeseInfo"); if (!el) return;
  const f = SCR_TESE.filtros || {}, bits = [];
  if ((f.ufs || []).length) bits.push(f.ufs.length > 6 ? `${f.ufs.length} estados` : f.ufs.join(", "));
  if (f.rec_min_mm || f.rec_max_mm) bits.push(`faturamento ${f.rec_min_mm && f.rec_max_mm ? `R$ ${f.rec_min_mm} a ${f.rec_max_mm} mi` : f.rec_min_mm ? `acima de R$ ${f.rec_min_mm} mi` : `até R$ ${f.rec_max_mm} mi`}`);
  if ((f.cnae_in || []).length) bits.push(`${f.cnae_in.length} CNAE${f.cnae_in.length > 1 ? "s" : ""}`);
  el.textContent = SCR_TESE.salva ? `Filtros salvos nesta tese${bits.length ? ": " + bits.join(" · ") : ""}`
    : bits.length ? `Do foco da tese: ${bits.join(" · ")}` : "Nota de encaixe e faixa de faturamento desta tese";
}
async function escolherTese(id, redesenhar = true) {
  try {
    const d = await fetch("/api/tese?id=" + encodeURIComponent(id)).then((r) => r.json());
    SCR_TESE = { id: d.id, filtros: d.prospeccao || {}, salva: !!d.prospeccao_salva, nome: (d.tese && d.tese.nome) || "" };
    infoTese();
    if (redesenhar && scrSchema) renderScreeningFilters(comTese(scrSchema));
  } catch (e) {}
}
(function wireTeseProsp() {
  const sel = $("#scrTese"); if (!sel) return;
  let escolhida = "";
  document.addEventListener("teses-mudaram", (e) => {
    const d = e.detail || {}, teses = d.teses || [];
    const manter = escolhida && teses.some((x) => x.id === escolhida) ? escolhida : d.ativa;
    sel.innerHTML = teses.map((x) => `<option value="${esc(x.id)}"${x.id === manter ? " selected" : ""}>${esc(x.nome)}${x.id === d.ativa ? " (em uso)" : ""}</option>`).join("");
    if (manter && manter !== SCR_TESE.id) escolherTese(manter, !!document.querySelector("#scrFilters [data-fid]"));
  });
  sel.addEventListener("change", () => { escolhida = sel.value; escolherTese(sel.value); });
  const salvar = $("#scrTeseSalvar");
  if (salvar) salvar.addEventListener("click", async () => {
    if (!sel.value || !scrSchema) return;
    const nome = sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].text.replace(" (em uso)", "") : "a tese";
    if (!(await dlgConfirmar({ titulo: `Salvar os filtros atuais em ${nome}?`, ok: "Salvar filtros",
      texto: "Os filtros de “Buscar por CNAE e filtros da tese” (CNAEs, estados, faturamento, perfil, sucessão e riscos) "
        + "passam a ser os desta tese. Ao escolher a tese na Prospecção, eles voltam preenchidos." }))) return;
    try {
      const r = await fetch("/api/tese/prospeccao", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: sel.value, filtros: collectScreeningFilters() }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || d.detail || "Não consegui salvar.");
      SCR_TESE = { ...SCR_TESE, filtros: d.prospeccao || {}, salva: true };
      infoTese();
      toast(`Filtros salvos em ${nome}`, "ok");
    } catch (e) { toast(e.message, "err"); }
  });
})();
// filtros em blocos: Setor · Onde (UFs por região) · Perfil da empresa (chaves + números)
const SCR_REGIOES = [["Sudeste", ["ES", "MG", "RJ", "SP"]], ["Sul", ["PR", "RS", "SC"]],
  ["Centro-Oeste", ["DF", "GO", "MS", "MT"]], ["Nordeste", ["AL", "BA", "CE", "MA", "PB", "PE", "PI", "RN", "SE"]],
  ["Norte", ["AC", "AM", "AP", "PA", "RO", "RR", "TO"]]];
const SCR_SETOR = ["cnae_in", "cnae_sec_out", "razao_out"];
function renderScreeningFilters(filters) {
  const wrap = $("#scrFilters"); wrap.innerHTML = "";
  const by = Object.fromEntries(filters.map((f) => [f.id, f]));
  const textFld = (f) => (window.cnaePickField && (f.id === "cnae_in" || f.id === "cnae_sec_out")) ? window.cnaePickField(f) :
    `<label class="scr-fld scr-list"><span class="scr-lbl">${esc(f.label)}</span>
      <input type="text" data-fid="${f.id}" value="${esc((f.default || []).join(", "))}" autocomplete="off" spellcheck="false" />
      ${f.hint ? `<small>${esc(f.hint)}</small>` : ""}</label>`;
  const boolFld = (f) => `<label class="scr-sw${f.disabled ? " off" : ""}"><input type="checkbox" data-fid="${f.id}" ${f.default && !f.disabled ? "checked" : ""}${f.disabled ? " disabled" : ""} />
      <i aria-hidden="true"></i><span><b>${esc(f.label)}</b>${f.hint ? `<small>${esc(f.hint)}</small>` : ""}</span></label>`;
  const intFld = (f) => `<label class="scr-fld scr-int"><span class="scr-lbl">${esc(f.label)}</span>
      <span class="scr-unit${f.unit === "R$" ? " pre" : ""}">${f.unit === "R$" ? "<em>R$</em>" : ""}
      <input type="number" min="0" data-fid="${f.id}" value="${f.default}" />${f.unit && f.unit !== "R$" ? `<em>${esc(f.unit)}</em>` : ""}</span></label>`;
  const sec = (n, title, sub, body) => `<section class="scr-sec"><header><span class="scr-n">${n}</span><div><b>${title}</b>${sub ? `<small>${sub}</small>` : ""}</div></header>${body}</section>`;
  let html = "", n = 0;

  const setor = SCR_SETOR.filter((id) => by[id]).map((id) => textFld(by[id])).join("");
  if (setor) html += sec(++n, "Setor", "Quais atividades entram e quais ficam de fora", `<div class="scr-grid3">${setor}</div>`);

  const uf = by.ufs;
  if (uf) {
    const def = new Set(uf.default || []), opts = new Set(uf.options || []);
    const rows = SCR_REGIOES.map(([reg, list]) => `<div class="scr-reg"><button type="button" class="scr-regbtn" data-reg="${reg}">${reg}</button>
        <div class="scr-chips">${list.filter((u) => opts.has(u)).map((u) =>
          `<label class="scr-chip"><input type="checkbox" value="${u}" ${def.has(u) ? "checked" : ""}/>${u}</label>`).join("")}</div></div>`).join("");
    html += sec(++n, "Onde", `<span id="scrUfCount"></span> · <button type="button" class="lic-link" data-uf-all>todas</button> · <button type="button" class="lic-link" data-uf-none>limpar</button>`,
      `<div class="scr-ufs" data-fid="ufs">${rows}</div>`);
  }

  const bools = filters.filter((f) => f.kind === "bool" && f.grupo !== "socios" && f.grupo !== "risco");
  const socs = filters.filter((f) => f.kind === "bool" && f.grupo === "socios");
  const riscos = filters.filter((f) => f.kind === "bool" && f.grupo === "risco");
  const ints = filters.filter((f) => f.kind === "int");
  if (bools.length || ints.length) {
    html += sec(++n, "Perfil da empresa", "Ligue ou desligue cada critério",
      `<div class="scr-sws">${bools.map(boolFld).join("")}</div>${ints.length ? `<div class="scr-ints">${ints.map(intFld).join("")}</div>` : ""}`);
  }
  if (socs.length) {
    html += sec(++n, "Sucessão e controle", "Pelos sócios na Receita: idade, tempo de casa, família e quem mais é dono",
      `<div class="scr-sws">${socs.map(boolFld).join("")}</div>`);
  }
  if (riscos.length) {
    html += sec(++n, "Riscos", "Dívida ativa (PGFN), recuperação judicial, embargo ambiental (IBAMA) e lista suja (MTE)",
      `<div class="scr-sws">${riscos.map(boolFld).join("")}</div>`);
  }
  // qualquer filtro novo que o servidor mandar e não esteja nos blocos acima
  const known = new Set([...SCR_SETOR, "ufs", ...bools.map((f) => f.id), ...socs.map((f) => f.id), ...riscos.map((f) => f.id), ...ints.map((f) => f.id)]);
  const rest = filters.filter((f) => !known.has(f.id));
  if (rest.length) html += sec(++n, "Outros", "", `<div class="scr-grid3">${rest.map(textFld).join("")}</div>`);
  html += `<div class="scr-foot"><button type="button" class="lic-link" data-scr-reset>Restaurar filtros padrão</button></div>`;
  wrap.innerHTML = html;
  scrSyncUfs();
  if (window.cnaePickInit) window.cnaePickInit(wrap);      // busca de CNAE por palavra (nichos.js)
}
function scrSyncUfs() {
  const box = document.querySelector('.scr-ufs[data-fid="ufs"]'); if (!box) return;
  const all = box.querySelectorAll("input"), on = box.querySelectorAll("input:checked");
  const c = $("#scrUfCount"); if (c) c.textContent = on.length === all.length ? "Brasil inteiro" : on.length ? `${on.length} UF${on.length > 1 ? "s" : ""}` : "nenhuma UF";
  box.querySelectorAll(".scr-reg").forEach((r) => {
    const ins = r.querySelectorAll("input"), ck = r.querySelectorAll("input:checked");
    r.querySelector(".scr-regbtn").classList.toggle("on", ins.length > 0 && ck.length === ins.length);
    r.querySelector(".scr-regbtn").classList.toggle("part", ck.length > 0 && ck.length < ins.length);
  });
}
document.addEventListener("click", (e) => {
  const reg = e.target.closest(".scr-regbtn");
  if (reg) {
    const ins = reg.closest(".scr-reg").querySelectorAll("input");
    const allOn = Array.from(ins).every((i) => i.checked);
    ins.forEach((i) => (i.checked = !allOn)); scrSyncUfs(); return;
  }
  if (e.target.closest("[data-uf-all]") || e.target.closest("[data-uf-none]")) {
    const on = !!e.target.closest("[data-uf-all]");
    document.querySelectorAll('.scr-ufs[data-fid="ufs"] input').forEach((i) => (i.checked = on)); scrSyncUfs(); return;
  }
  if (e.target.closest("[data-scr-reset]") && scrSchema) renderScreeningFilters(comTese(scrSchema));   // padrão = o da tese escolhida
});
document.addEventListener("change", (e) => { if (e.target.closest(".scr-ufs")) scrSyncUfs(); });
function collectScreeningFilters() {
  const out = {};
  (scrSchema || []).forEach((f) => {
    const el = document.querySelector(`[data-fid="${f.id}"]`);
    if (!el) return;
    if (f.kind === "bool") out[f.id] = el.checked && !el.disabled;
    else if (f.kind === "int") out[f.id] = parseInt(el.value || "0", 10) || 0;
    else if (f.kind === "multi") out[f.id] = Array.from(el.querySelectorAll("input:checked")).map((c) => c.value);
    else if (el.classList.contains("cnp") && window.cnaePickValue) out[f.id] = window.cnaePickValue(el);
    else out[f.id] = (el.value || "").split(",").map((s) => s.trim()).filter(Boolean);
  });
  return out;
}
// peers: {cnpjs, origem, marca} da busca por setor em palavras (todas as achadas, sem os filtros da tese);
// sem peers, a busca por CNAE e filtros.
async function runScreening(peers) {
  const emPeers = !!(peers && peers.cnpjs && peers.cnpjs.length);
  $("#scrRun").classList.remove("hidden");
  $("#scrResult").classList.add("hidden");
  $("#scrError").classList.add("hidden");
  $("#scrBusy").classList.remove("hidden");
  $("#scrBtn").disabled = true;
  if (!emPeers) renderPeerInfo(null);
  else { const bx = $("#peerForaBox"); if (bx) bx.classList.add("hidden"); }
  try {
    const filters = emPeers ? { only_ativa: true, only_matriz: true, peers } : collectScreeningFilters();
    if (SCR_TESE.id) filters.tese_id = SCR_TESE.id;          // nota de encaixe e faixa de faturamento da tese escolhida
    const r = await fetch("/api/screening/run", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filters }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || d.error || "Falha");
    if (emPeers) {
      const pr = d.pipeline_rows || [], conta = (o) => pr.filter((x) => x.origem === o).length;
      const nFora = (peers.fora || []).filter((f) => !f.incluida).length;
      $("#scrCounts").innerHTML =
        `<div class="scr-pill ok"><b>${pr.length}</b><span>Empresas do setor</span></div>` +
        `<div class="scr-pill"><b>${conta("ia") + conta("exemplo")}</b><span>Citadas pela IA</span></div>` +
        `<div class="scr-pill"><b>${conta("nome")}</b><span>Termo do ramo no nome</span></div>` +
        (nFora ? `<button type="button" class="scr-pill warn" data-ir-fora title="Ver a lista"><b>${nFora}</b><span>Citadas fora da base</span></button>` : "");
      $("#scrFunnel").innerHTML = "";
      renderPeerRegra(d.regra);
    } else {
      $("#scrCounts").innerHTML =
        `<div class="scr-pill ok"><b>${d.aprovadas}</b><span>Aprovadas</span></div>` +
        `<div class="scr-pill"><b>${d.avaliar}</b><span>Avaliar</span></div>` +
        `<div class="scr-pill bad"><b>${d.excluidas}</b><span>Excluídas</span></div>` +
        `<div class="scr-pill"><b>${d.total}</b><span>Base</span></div>`;
      const rows = (d.funnel || []).map((f) =>
        `<tr><td>${esc(f.camada)}</td><td>${f.restaram}</td><td>${f.cairam}</td></tr>`).join("");
      const ct = d.corte, br = (n) => Number(n || 0).toLocaleString("pt-BR");
      $("#scrFunnel").innerHTML = (ct ? `<div class="scr-corte" role="status">${ic("alert", 15)}<div><b>Busca ampla: ${br(ct.achadas)} empresas passaram nos filtros.</b>`
        + ` Para ficar rápida, a nota completa, o faturamento e os contatos foram calculados para as ${br(ct.calculadas)} com mais sinais de encaixe`
        + ` (porte, capital social, filiais, idade e sucessão). Escolha um ou mais CNAEs ou estados para ver todas.</div></div>` : "")
        + `<table class="scr-funnel-t"><thead><tr><th>Camada</th>`
        + `<th>Restaram</th><th>Caíram</th></tr></thead><tbody>${rows}</tbody></table>`;
    }
    renderScrRais(d.rais);
    $("#scrOpen").dataset.open = d.output;
    $("#scrDownload").dataset.file = d.output;
    scrAprovadas = emPeers ? [] : (d.aprovadas_rows || []);
    if (window.renderScrPipeline) window.renderScrPipeline(d.pipeline_rows || [], { tese: d.tese, socios_extra: d.socios_extra, peers: emPeers });   // "Adicionar ao pipeline"
    const eb = $("#scrEnrichBtn");
    if (scrAprovadas.length) {
      eb.classList.remove("hidden");
      eb.innerHTML = ic("search", 14) + ` Enriquecer ${scrAprovadas.length} aprovadas`;
    } else eb.classList.add("hidden");
    $("#scrEnrichCost").classList.toggle("hidden", !scrAprovadas.length);
    $("#scrResult").classList.remove("hidden");
  } catch (e) {
    $("#scrError").textContent = "Erro: " + e.message;
    $("#scrError").classList.remove("hidden");
  }
  $("#scrBusy").classList.add("hidden");
  $("#scrBtn").disabled = false;
  if (emPeers && window._peerRes) {                       // junto com a lista final, nunca antes dela
    const regra = $("#peerRegra");
    renderPeerInfo(window._peerRes);
    if (regra) $("#peerInfo").appendChild(regra);         // a régua de faturamento continua no topo
  }
}
$("#scrBtn").addEventListener("click", () => runScreening());
window.scrRun = runScreening;

// ===================== Empresas de um setor escrito em palavras =====================
// A IA lista as empresas que fazem exatamente a atividade (1 análise); o app acha cada uma na base da Receita
// (app/busca_peers.py) e a lista sai na mesma tabela da Prospecção, com a origem de cada empresa.
function renderPeerInfo(r) {
  const box = $("#peerInfo"), baixo = $("#peerForaBox");
  if (!box) return;
  if (baixo) { baixo.classList.add("hidden"); baixo.innerHTML = ""; }
  if (!r) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  const ach = r.achadas || [], fora = r.fora || [], pt = r.por_termo || [];
  let html = "";
  if (r.resumo) html += `<p class="peer-res">${ic("spark", 13)}<span><b>A IA entendeu:</b> ${esc(r.resumo)}`
    + `${r.nao_e ? ` <span class="muted">Não entra: ${esc(r.nao_e)}</span>` : ""}</span></p>`;
  html += `<p class="peer-sum"><b>${ach.length}</b> citada${ach.length === 1 ? "" : "s"} pela IA e achada${ach.length === 1 ? "" : "s"} na base`
    + `${pt.length ? ` · <b>${pt.length}</b> com o termo do ramo no nome` : ""}`
    + `${fora.length ? ` · <button type="button" class="peer-ir" data-ir-fora><b>${fora.length}</b> não achada${fora.length === 1 ? "" : "s"} (lista abaixo do resultado)</button>` : ""}</p>`;
  let foraHtml = "";
  if (fora.length) {
    foraHtml = `<div class="peer-fora-card" id="peerFora"><div class="pfc-head"><b>Citadas pela IA, mas não achadas na base (${fora.length})</b>`
      + `<small>Vale pesquisar cada uma: a sede pode estar fora da área coberta pela base, ou o nome na Receita é diferente do nome comercial. `
      + `Elas também vão para a aba "Citadas fora da base" do Excel.</small></div><div class="pfc-list">`
      + fora.map((f, i) => {
        const t = f.talvez;
        const talvez = t ? `<span class="pfc-talvez">Talvez seja <b>${esc(t.nome_fantasia || t.razao_social)}</b>${t.nome_fantasia ? ` <small>${esc(t.razao_social)}</small>` : ""}${t.uf ? ` · ${esc(t.uf)}` : ""}`
          + ` <button type="button" class="cta small ghost" data-peer-incluir="${i}"${f.incluida ? " disabled" : ""}>${ic("check", 12)} ${f.incluida ? "Incluída" : "Incluir na lista"}</button></span>`
          : `<span class="pfc-talvez muted">Nenhuma empresa parecida na base</span>`;
        return `<div class="pfc-row"><span class="pfc-n"><b>${esc(f.nome)}</b>${f.uf ? `<small>${esc(f.uf)}</small>` : ""}</span>${talvez}`
          + `<span class="pfc-acts">${f.site ? `<button type="button" class="sp-tag site" data-peer-url="https://${esc(f.site)}" title="Abrir ${esc(f.site)}">${ic("external", 10)} Site</button>` : ""}`
          + `<button type="button" class="sp-tag site" data-peer-google="${i}" title="Pesquisar o CNPJ no Google">${ic("search", 10)} Pesquisar</button></span></div>`;
      }).join("") + `</div></div>`;
  }
  box.innerHTML = html;
  box.classList.remove("hidden");
  if (baixo && foraHtml) { baixo.innerHTML = foraHtml; baixo.classList.remove("hidden"); }
}
function peersFiltro(r) {
  const cnpjs = [], origem = {}, marca = {};
  const regra = r.receita || null, cnaes = (r.cnaes || []).map((c) => c.codigo), fora = r.fora || [];
  (r.achadas || []).forEach((a) => { cnpjs.push(a.basico); origem[a.basico] = a.exemplo ? "exemplo" : "ia"; marca[a.basico] = a.marca || ""; });
  (r.por_termo || []).forEach((p) => {
    if (origem[p.basico]) return;
    cnpjs.push(p.basico); origem[p.basico] = "nome"; marca[p.basico] = p.termo || "";
  });
  return { cnpjs, origem, marca, regra, cnaes, fora };
}
// régua de faturamento do setor (pesquisa da IA conferida com balanços reais), no topo da lista
function renderPeerRegra(g) {
  const box = $("#peerInfo");
  if (!box) return;
  let el = $("#peerRegra");
  if (!g) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement("div"); el.id = "peerRegra"; el.className = "peer-regra"; box.appendChild(el); }
  const fontes = (g.fontes || []).map((f) => {
    let host = f.url; try { host = new URL(f.url).hostname.replace(/^www\./, ""); } catch (e) {}
    return `<button type="button" class="sp-tag site" data-peer-url="${esc(f.url)}" title="${esc(f.titulo || f.url)}">${ic("external", 10)} ${esc(host)}</button>`;
  }).join("");
  el.innerHTML = `<p><b>Faturamento estimado:</b> ${esc(g.texto)}.${g.margem ? ` <b>Margem EBITDA típica:</b> ${esc(g.margem)}.` : ""}`
    + `${g.nomes && g.nomes.length ? ` <span class="muted">Balanços usados: ${esc(g.nomes.join(", "))}.</span>` : ""}</p>`
    + `${g.obs ? `<p class="muted">${esc(g.obs)}</p>` : ""}`
    + `${fontes ? `<div class="peer-fora-l"><span class="muted">Fontes:</span> ${fontes}</div>` : ""}`
    + `<p class="muted">Quem publica balanço mostra o número real. Para as demais: funcionários no LinkedIn × essa régua; `
    + `sem LinkedIn, fica a estimativa pelos dados da Receita. É estimativa: confirme com a empresa.</p>`;
  box.classList.remove("hidden");
}
(function wirePeers() {
  const btn = $("#peerBtn"), setor = $("#peerSetor"), ex = $("#peerExemplo");
  if (!btn || !setor) return;
  const busy = $("#peerBusy"), err = $("#peerError");
  const msg = (t) => { const s = busy && busy.lastElementChild; if (s) s.textContent = t; };
  const fim = () => {
    busy.classList.add("hidden"); btn.disabled = false; msg("Listando as empresas do setor…");
    if (typeof refreshEngine === "function") refreshEngine();
  };
  async function start() {
    const txt = (setor.value || "").trim();
    if (txt.length < 3) { toast("Escreva o setor ou subsetor que você procura.", "warn"); setor.focus(); return; }
    err.classList.add("hidden");
    renderPeerInfo(null);
    busy.classList.remove("hidden");
    btn.disabled = true;
    try {
      const r = await fetch("/api/peers/buscar", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ setor: txt, exemplo: ((ex && ex.value) || "").trim() }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || d.error || "Falha");
      poll(d.job_id);
    } catch (e) {
      fim();
      err.textContent = "Erro: " + e.message;
      err.classList.remove("hidden");
    }
  }
  function poll(id) {
    clearInterval(window._peerTimer);
    window._peerTimer = setInterval(async () => {
      try {
        const j = await fetch("/api/job/" + id).then((x) => x.json());
        if (j.stage && j.status === "running") msg(j.stage);
        if (j.status === "done") {
          clearInterval(window._peerTimer);
          fim();
          const res = (j.data && j.data.peers) || {};
          window._peerRes = res;
          const f = peersFiltro(res);
          window._peerFiltro = f;
          if (f.cnpjs.length) runScreening(f);                // o resumo e as não achadas vêm junto com a lista
          else {
            renderPeerInfo(res);
            $("#scrRun").classList.add("hidden");
            toast("Nenhuma das empresas citadas está na base. Veja a lista e tente com uma empresa exemplo.", "warn");
          }
        } else if (j.status === "error" || j.status === "canceled") {
          clearInterval(window._peerTimer);
          fim();
          err.textContent = j.error || "Não consegui buscar as empresas do setor.";
          err.classList.remove("hidden");
        }
      } catch (e) { /* tenta de novo no próximo tick */ }
    }, 1500);
  }
  btn.addEventListener("click", start);
  [setor, ex].forEach((el) => el && el.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); start(); } }));
  const info = $("#peerInfo");
  const abre = (url) => fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url }) })
    .then((x) => { if (!x.ok) window.open(url, "_blank", "noopener"); }).catch(() => window.open(url, "_blank", "noopener"));
  const aoClicar = (e) => {
    const fora = (window._peerRes && window._peerRes.fora) || [];
    const g = e.target.closest("[data-peer-google]");
    if (g) { const f = fora[+g.dataset.peerGoogle]; if (f) abre("https://www.google.com/search?q=" + encodeURIComponent(f.nome + " CNPJ")); return; }
    const inc = e.target.closest("[data-peer-incluir]");
    if (inc) {                                        // o usuário confirma o "talvez seja": entra na lista e a busca roda de novo (de graça)
      const f = fora[+inc.dataset.peerIncluir], pf = window._peerFiltro;
      if (!f || !f.talvez || !pf) return;
      const b = f.talvez.basico;
      if (!pf.origem[b]) { pf.cnpjs.push(b); pf.origem[b] = "ia"; pf.marca[b] = f.nome; }
      f.incluida = true;
      inc.disabled = true; inc.innerHTML = ic("check", 12) + " Incluída";
      runScreening(pf);
      return;
    }
    const b = e.target.closest("[data-peer-url]");
    if (!b) return;
    const url = b.dataset.peerUrl;
    fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url }) })
      .then((x) => { if (!x.ok) window.open(url, "_blank", "noopener"); }).catch(() => window.open(url, "_blank", "noopener"));
  };
  [info, $("#peerForaBox")].forEach((el) => el && el.addEventListener("click", aoClicar));
  document.addEventListener("click", (e) => {            // contador "Citadas fora da base" leva até a lista
    if (!e.target.closest("[data-ir-fora]")) return;
    const el = $("#peerFora");
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  });
  // a busca por CNAE fica recolhida; lembra se o usuário deixou aberta
  const alt = $("#scrAlt");
  if (alt) {
    try { if (localStorage.getItem("scr_alt_aberto") === "1") alt.open = true; } catch (e) {}
    alt.addEventListener("toggle", () => { try { localStorage.setItem("scr_alt_aberto", alt.open ? "1" : "0"); } catch (e) {} });
  }
})();

// tamanho do setor pela RAIS, no mesmo recorte dos filtros (estabelecimentos, não empresas: a RAIS pública não tem CNPJ)
function renderScrRais(r) {
  const box = $("#scrRais");
  if (!box) return;
  if (!r || !r.estabelecimentos) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  const n = (v) => (v == null ? "n/d" : Number(v).toLocaleString("pt-BR"));
  const pct = (v) => (v == null ? "n/d" : (v > 0 ? "+" : "") + v.toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "%");
  const rc = r.recorte || {}, nj = (rc.nj || []).join("");
  const quem = (nj === "S" ? "Ltda e S.A." : nj === "ES" || nj === "SE" ? "empresas privadas" : "todos os empregadores")
    + (rc.simples === 0 ? " fora do Simples" : "");
  const cn = rc.cnaes || [];
  const ativ = cn.length ? (cn.length === 1 ? "CNAE " + cn[0] : `${cn.length} atividades CNAE`) : "todos os setores";
  const onde = (rc.ufs || []).length ? (rc.ufs.length > 6 ? `${rc.ufs.length} UFs` : rc.ufs.join(", ")) : "Brasil";
  const max = Math.max(...r.faixas.map((f) => f.estabelecimentos), 1);
  const a = r.anterior;
  const kpi = (v, t) => `<div><b>${v}</b><span>${t}</span></div>`;
  box.innerHTML = `<div class="scr-rais-h"><b>Tamanho do setor na RAIS ${esc(String(r.ano || ""))}</b>`
    + `<small>${esc(ativ)} · ${esc(onde)} · ${esc(quem)}</small></div>`
    + `<div class="scr-rais-k">${kpi(n(r.estabelecimentos), "estabelecimentos com empregado")}${kpi(n(r.empregos), "empregos em 31/12")}`
    + (r.salario_medio ? kpi("R$ " + n(Math.round(r.salario_medio)), "salário médio de dezembro") : "")
    + (a && a.var_emp_pct != null ? kpi(pct(a.var_emp_pct), `empregos contra ${a.ano}`) : "") + `</div>`
    + `<div class="scr-rais-bars"><div class="scr-rais-bh">Estabelecimentos por número de empregados</div>`
    + `${r.faixas.map((f) => `<div class="scr-rais-row"><span>${esc(f.faixa)}</span>`
      + `<i><em style="width:${Math.max(f.estabelecimentos ? 1.5 : 0, f.estabelecimentos / max * 100)}%"></em></i>`
      + `<b>${n(f.estabelecimentos)}</b><small>${f.pct.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%</small></div>`).join("")}</div>`
    + renderFragmentacao(r.fragmentacao)
    + `<small class="scr-rais-nota">Estabelecimentos são unidades: matriz e cada filial contam separado. A RAIS pública não traz CNPJ, `
    + `então mostra o tamanho do setor, mas não diz quais empresas da sua lista estão em cada faixa. Fonte: ${esc(r.fonte || "RAIS")}. `
    + `Detalhe por UF e por atividade na aba "Setor (RAIS)" do Excel.</small>`;
  box.classList.remove("hidden");
}

// "O setor é fragmentado?": mesma régua do Explorador de nichos (app/nichos.fragmentacao), vale o sinal mais forte
function renderFragmentacao(f) {
  if (!f || !f.sinal) return "";
  const pc = (v) => (v == null ? "n/d" : Number(v).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "%");
  const n = (v) => Number(v || 0).toLocaleString("pt-BR");
  const cls = (s) => ({ "concentrado": "c", "intermediário": "i", "pulverizado": "p" }[s] || "i");
  const g = f.grupos || [];
  const pilha = (k) => `<div class="frg-stack">${g.map((x, i) => {
    const v = x[k] || 0;
    return `<i class="g${i}" style="width:${v}%" title="${esc(x.grupo)} empregados: ${pc(v)}">${v >= 9 ? `<b>${pc(Math.round(v))}</b>` : ""}</i>`;
  }).join("")}</div>`;
  const regua = (v, lim, sinal) => {                 // trilho de 0 a 2× o limite (ou até o valor), com a marca do limite
    if (v == null) return "";
    const top = Math.max(lim * 2, v * 1.08), w = Math.min(100, v / top * 100), m = lim / top * 100;
    return `<div class="frg-gauge"><i class="${cls(sinal)}" style="width:${Math.max(1.5, w)}%"></i>`
      + `<s style="left:${m}%"></s><small style="left:${m}%">limite ${pc(lim)}</small></div>`;
  };
  const sinalTag = (s) => (s ? `<span class="frg-tag ${cls(s)}">${esc(s)}</span>` : "");
  const red = f.redes, maiores = red && (red.maiores || []).filter((m) => m.nome);
  return `<div class="frg">`
    + `<div class="frg-h"><span class="frg-tt">O setor é fragmentado?</span><span class="frg-pill ${cls(f.sinal)}">${esc(f.sinal)}</span></div>`
    + `<p class="frg-txt">${esc(f.texto || "")}</p>`
    + `<div class="frg-cmp"><div class="frg-row"><span>Unidades</span>${pilha("pct_unidades")}</div>`
    + `<div class="frg-row"><span>Empregos${f.empregos_estimados ? "*" : ""}</span>${pilha("pct_empregos")}</div>`
    + `<div class="frg-leg"><span class="frg-legt">Por número de empregados da unidade:</span>${g.map((x, i) => `<span><i class="g${i}"></i>${esc(x.grupo)}</span>`).join("")}</div></div>`
    + (f.metade_unidades_pct != null ? `<p class="frg-metade">Metade dos empregos do setor está em <b>${pc(f.metade_unidades_pct)}</b> das unidades, as maiores.</p>` : "")
    + `<div class="frg-sinais">`
    + (f.conc_emp != null ? `<div class="frg-s"><div class="frg-sh"><b>${pc(f.conc_emp)}</b>${sinalTag(f.sinal_emp)}</div>`
      + `<span>dos empregos estão em unidades com 250 ou mais empregados</span>${regua(f.conc_emp, f.lim_emp, f.sinal_emp)}`
      + `<small class="frg-src">RAIS, número real</small></div>` : "")
    + (red ? `<div class="frg-s"><div class="frg-sh"><b>${pc(red.pct_top10)}</b>${sinalTag(f.sinal_redes)}</div>`
      + `<span>das ${n(red.unidades)} unidades ativas estão nas 10 maiores redes (CR10)</span>${regua(red.pct_top10, f.lim_redes, f.sinal_redes)}`
      + (maiores && maiores.length ? `<small class="frg-src">Maiores: ${maiores.map((m) => `${esc(m.nome)} (${n(m.unidades)})`).join(" · ")}</small>`
        : `<small class="frg-src">Receita Federal, mesma raiz de CNPJ</small>`) + `</div>` : "")
    + `<div class="frg-s"><div class="frg-sh"><b>${n(f.alvos)}</b></div><span>empresas-alvo: unidades com 20 a 249 empregados</span>`
    + `<small class="frg-src">O porte típico de plataforma e de add-on num buy-and-build. RAIS</small></div>`
    + `</div>`
    + `<small class="frg-nota">Régua igual à do Explorador de nichos: concentrado a partir de ${pc(f.lim_emp)} dos empregos em unidades com 250+ `
    + `ou de ${pc(f.lim_redes)} das unidades nas 10 maiores redes; pulverizado abaixo de 40% desses limites nos dois; vale o sinal mais forte. `
    + `Redes são empresas com a mesma raiz de CNPJ (Ltda e S.A. ativas na Receita Federal). `
    + (f.empregos_estimados ? `*Empregos por porte estimados pelo ponto médio de cada faixa.`
      : `Os empregos das unidades com menos de 250 empregados são estimados pelo ponto médio de cada faixa, ajustado ao total real da RAIS.`)
    + `</small></div>`;
}

// ---------- enriquecimento da shortlist (web · motor Pro) ----------
let scrAprovadas = [], enrPollT = null, enrElapT = null, enrT0 = 0;
$("#scrEnrichBtn").addEventListener("click", async () => {
  if (!scrAprovadas.length) return;
  $("#scrEnrichBtn").disabled = true;
  showEnrRun();
  try {
    const r = await fetch("/api/enrich", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ companies: scrAprovadas }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || d.error || "Falha");
    enrPoll(d.job_id);
  } catch (e) { enrErr(e.message); $("#scrEnrichBtn").disabled = false; }
});
function showEnrRun() {
  $("#enrRun").classList.remove("hidden"); $("#enrResult").classList.add("hidden");
  $("#enrError").classList.add("hidden"); $("#enrRing").classList.remove("hidden");
  $("#enrTable").classList.add("hidden"); $("#enrTable").innerHTML = "";
  $("#enrStage").textContent = "Enviando…"; $("#enrDetail").textContent = "";
  enrT0 = Date.now(); clearInterval(enrElapT);
  enrElapT = setInterval(() => { const s = Math.floor((Date.now() - enrT0) / 1000);
    $("#enrElapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s/60)}m ${s%60}s`; }, 1000);
}
function enrErr(m) {
  clearInterval(enrPollT); clearInterval(enrElapT);
  $("#enrRing").classList.add("hidden"); $("#enrStage").textContent = "Erro";
  $("#enrError").textContent = m; $("#enrError").classList.remove("hidden");
}
function enrPoll(id) {
  clearInterval(enrPollT);
  addCancelBtn("#enrRun .run-head", id);
  enrPollT = setInterval(async () => {
    try {
      const j = await fetch("/api/job/" + id).then((r) => r.json());
      $("#enrStage").textContent = j.stage || "Processando…";
      $("#enrDetail").textContent = j.detail || "";
      if (j.status === "canceled") {
        clearInterval(enrPollT); clearInterval(enrElapT); rmCancelBtn("#enrRun .run-head");
        $("#enrRing").classList.add("hidden"); $("#enrStage").textContent = "Enriquecimento cancelado";
        $("#enrDetail").textContent = ""; $("#scrEnrichBtn").disabled = false; return;
      }
      if (j.status === "done") {
        clearInterval(enrPollT); clearInterval(enrElapT); rmCancelBtn("#enrRun .run-head");
        $("#enrRing").classList.add("hidden"); $("#enrStage").innerHTML = "Concluído " + ic("check", 14);
        $("#enrOpen").dataset.open = j.output; $("#enrDownload").dataset.file = j.output;
        $("#enrResult").classList.remove("hidden");
        if (j.data && j.data.rows) renderEnrTable(j.data.rows);
        $("#scrEnrichBtn").disabled = false; notifyDone();
      } else if (j.status === "error") { rmCancelBtn("#enrRun .run-head"); enrErr(j.error || "Erro"); addRetry($("#enrError"), "#scrEnrichBtn"); $("#scrEnrichBtn").disabled = false; }
    } catch (e) {}
  }, 2500);
}
function renderEnrTable(rows) {
  const w = $("#enrTable"); w.classList.remove("hidden");
  if (!rows.length) { w.innerHTML = emptyState("search", "Nenhuma empresa encontrada", "Nenhum resultado para esses filtros. Ajuste os critérios e rode de novo."); return; }
  const src = (u, t) => u ? `<span class="tx-src" title="${esc(u)}">${esc(t)}</span>` : "";
  const body = rows.map((r) => {
    const decisor = esc(r.decisor || (r.socios_rfb || "").split(";")[0] || "");
    const contato = [r.telefone_rfb, r.email_rfb].filter(Boolean).map(esc).join(" · ");
    return `<tr><td>${esc(r.razao_social)} <span class="hmeta">${esc(r.uf)}</span></td>` +
      `<td>${decisor} ${src(r.decisor_linkedin, "·in")}</td>` +
      `<td>${contato || "n/d"}</td>` +
      `<td>${esc(r.funcionarios_faixa)} ${src(r.funcionarios_fonte, "·fonte")}</td>` +
      `<td>${esc(r.ma_status)} ${src(r.ma_fonte, "·fonte")}</td>` +
      `<td>${esc(r.divida_status)} ${src(r.divida_fonte, "·fonte")}</td>` +
      `<td>${esc(r.abordagem)}</td></tr>`;
  }).join("");
  w.innerHTML = `<div class="txscroll"><table class="txtable"><thead><tr><th>Empresa</th>` +
    `<th>Decisor</th><th>Contato (RFB)</th><th>Funcionários</th><th>M&amp;A</th>` +
    `<th>Dívida/risco</th><th>Abordagem</th></tr></thead><tbody>${body}</tbody></table></div>` +
    `<div class="tx-note">"n/d"/"não encontrado" = a busca não achou; nada inventado. Telefone/e-mail vêm da RFB (podem estar desatualizados). Fontes e site no Excel.</div>`;
}

// ---------- deals PE / search funds ----------
// Fundos: lista filtrável (região, tipo, busca) + bandeja "Selecionados" com limite por rodada.
let peFunds = [], peSelected = new Set(), peCustom = [], peSectorSet = [], peSugs = [];
let peRegion = "", peType = "", peMaxFunds = 8, peBatch = 8, peVisible = [], pePollT = null, peElapT = null, peT0 = 0, peLoaded = false;

async function loadPeCatalog() {
  $("#peConnectBanner").classList.toggle("hidden", proOk);
  loadPeBase();
  if (peLoaded) { updatePeBtn(); return; }
  try {
    const c = await fetch("/api/pe/catalog").then((r) => r.json());
    peFunds = c.funds || [];
    peMaxFunds = c.max_funds || 8;
    peBatch = c.batch || 8;
    $$(".pe-max").forEach((e) => (e.textContent = peMaxFunds));
    $$(".pe-batch").forEach((e) => (e.textContent = peBatch));
    const regs = c.regions || [];
    $("#peRegions").innerHTML = `<button type="button" data-reg="" class="on">Todas as regiões</button>` +
      regs.map((r) => `<button type="button" data-reg="${esc(r)}">${esc(r)} <small>${peFunds.filter((f) => f.region === r).length}</small></button>`).join("");
    peSugs = c.sector_suggestions || [];
    peLoaded = true;
    bindPeControls();
    renderPeCatalog(); renderPeSectors(); updatePeBtn();
  } catch (e) { $("#peCatalog").innerHTML = `<div class="muted">Erro ao carregar o catálogo.</div>`; }
}

function renderPeCatalog() {
  const wrap = $("#peCatalog");
  const q = ($("#peSearch").value || "").trim().toLowerCase();
  const list = peFunds.filter((f) => (!peRegion || f.region === peRegion) && (!peType || f.type === peType) &&
    (!q || f.name.toLowerCase().includes(q)));
  peVisible = list;
  const allOn = list.length > 0 && list.every((f) => peSelected.has(f.name));
  const ab = $("#peAll");
  if (ab) { ab.disabled = !list.length; ab.textContent = allOn ? `Desmarcar estes (${list.length})` : `Selecionar todos (${list.length})`; }
  if (!list.length) { wrap.innerHTML = emptyState("briefcase", "Nenhum fundo com esses filtros", "Mude a região ou o tipo, ou adicione o fundo à direita."); return; }
  const full = allPeFunds().length >= peMaxFunds;
  const item = (f) => {
    const on = peSelected.has(f.name);
    return `<label class="pe-item${on ? " on" : ""}${!on && full ? " off" : ""}" title="${esc(f.name)} · ${esc(f.type)} · ${esc(f.region)}">` +
      `<input type="checkbox" value="${esc(f.name)}"${on ? " checked" : ""}${!on && full ? " disabled" : ""} />` +
      `<span class="pe-nm">${esc(f.name)}</span>${f.type === "Search Fund" ? `<em class="pe-sf">SF</em>` : ""}` +
      `<span class="pe-ck" aria-hidden="true">${ic("check", 13, 2.2)}</span></label>`;
  };
  // agrupa por região quando estão todas visíveis (fica fácil de achar)
  const groups = peRegion ? [[peRegion, list]] : Array.from(new Set(list.map((f) => f.region))).map((r) => [r, list.filter((f) => f.region === r)]);
  wrap.innerHTML = groups.map(([r, fs]) => `<div class="pe-grp"><div class="pe-grp-h">${esc(r)} <span>${fs.length}</span></div>` +
    `<div class="pe-grid">${fs.map(item).join("")}</div></div>`).join("");
}
function renderPeChosen() {
  const box = $("#peChosen");
  const chips = [...Array.from(peSelected).map((n) => [n, "sel"]), ...peCustom.map((n) => [n, "custom"])];
  box.innerHTML = chips.length ? chips.map(([n, k]) => `<span class="pe-chip${k === "custom" ? " custom" : ""}" title="${k === "custom" ? "Digitado por você" : ""}">` +
      `<span>${esc(n)}</span><button type="button" data-rm="${esc(n)}" data-kind="${k}" aria-label="Remover ${esc(n)}">${ic("x", 12, 2)}</button></span>`).join("")
    : `<div class="pe-empty">Nenhum fundo ainda. Clique nos fundos da lista ou digite um abaixo.</div>`;
}
function renderPeSectors() {
  const all = Array.from(new Set([...peSugs, ...peSectorSet]));
  $("#peSectorSug").innerHTML = all.map((s) => {
    const on = peSectorSet.includes(s), custom = !peSugs.includes(s);
    return `<button type="button" class="pe-sec${on ? " on" : ""}" data-sec="${esc(s)}" aria-pressed="${on}">` +
      `${on ? ic("check", 12, 2.2) : "+"} ${esc(s)}${custom ? `<i data-sec-rm="${esc(s)}" title="Remover">${ic("x", 11, 2)}</i>` : ""}</button>`;
  }).join("");
}
function customPeFunds() { return peCustom.slice(); }
function allPeFunds() {
  const set = new Set(peSelected);
  peCustom.forEach((f) => set.add(f));
  return Array.from(set);
}
function peSectors() { return peSectorSet.slice(); }
function peSelectAll() {
  if (!peVisible.length) return;
  if (peVisible.every((f) => peSelected.has(f.name))) {           // todos marcados: desmarca estes
    peVisible.forEach((f) => peSelected.delete(f.name));
  } else {
    let room = peMaxFunds - allPeFunds().length, skipped = 0;
    peVisible.forEach((f) => {
      if (peSelected.has(f.name)) return;
      if (room > 0) { peSelected.add(f.name); room--; } else skipped++;
    });
    if (skipped) toast(`Marquei até o limite de ${peMaxFunds} fundos por pesquisa (${skipped} ficaram de fora).`, "err");
  }
  renderPeCatalog(); updatePeBtn();
}
function updatePeBtn() {
  const n = allPeFunds().length;
  if ($("#peCount")) $("#peCount").textContent = `${n} de ${peMaxFunds}`;
  if ($("#peMeter")) $("#peMeter").style.width = Math.min(100, (100 * n) / peMaxFunds) + "%";
  renderPeChosen();
  $("#peHint").innerHTML = !n ? "" : `${n} fundo(s)${peSectorSet.length ? " · " + peSectorSet.length + " setor(es)" : " · todos os setores"} · a pesquisa traz a fonte de cada deal.`;
  $("#peBtn").disabled = n === 0 || !proOk;
}
function peAddCustom() {
  const inp = $("#peCustomIn"), v = inp.value.replace(/\s+/g, " ").trim();
  if (!v) return;
  if (allPeFunds().length >= peMaxFunds) { toast(`Máximo de ${peMaxFunds} fundos por pesquisa`, "err"); return; }
  const hit = peFunds.find((f) => f.name.toLowerCase() === v.toLowerCase());
  if (hit) peSelected.add(hit.name); else if (!peCustom.some((c) => c.toLowerCase() === v.toLowerCase())) peCustom.push(v);
  inp.value = ""; renderPeCatalog(); updatePeBtn();
}
function peAddSector() {
  const inp = $("#peSectorIn"), v = inp.value.replace(/\s+/g, " ").trim();
  if (!v) return;
  if (!peSectorSet.some((x) => x.toLowerCase() === v.toLowerCase())) peSectorSet.push(v);
  inp.value = ""; renderPeSectors(); updatePeBtn();
}
function bindPeControls() {
  $("#peRegions").addEventListener("click", (e) => {
    const b = e.target.closest("[data-reg]"); if (!b) return;
    peRegion = b.dataset.reg; $$("#peRegions button").forEach((x) => x.classList.toggle("on", x === b)); renderPeCatalog();
  });
  $("#peTypes").addEventListener("click", (e) => {
    const b = e.target.closest("[data-type]"); if (!b) return;
    peType = b.dataset.type; $$("#peTypes button").forEach((x) => x.classList.toggle("on", x === b)); renderPeCatalog();
  });
  $("#peSearch").addEventListener("input", renderPeCatalog);
  $("#peAll").addEventListener("click", peSelectAll);
  $("#peCatalog").addEventListener("change", (e) => {
    const cb = e.target.closest("input[type=checkbox]"); if (!cb) return;
    if (cb.checked) peSelected.add(cb.value); else peSelected.delete(cb.value);
    renderPeCatalog(); updatePeBtn();
  });
  $("#peChosen").addEventListener("click", (e) => {
    const b = e.target.closest("[data-rm]"); if (!b) return;
    if (b.dataset.kind === "custom") peCustom = peCustom.filter((x) => x !== b.dataset.rm); else peSelected.delete(b.dataset.rm);
    renderPeCatalog(); updatePeBtn();
  });
  $("#peCustomAdd").addEventListener("click", peAddCustom);
  $("#peCustomIn").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); peAddCustom(); } });
  $("#peClear").addEventListener("click", () => { peSelected.clear(); peCustom = []; renderPeCatalog(); updatePeBtn(); });
  $("#peSectorSug").addEventListener("click", (e) => {
    const rm = e.target.closest("[data-sec-rm]");
    if (rm) { e.stopPropagation(); peSectorSet = peSectorSet.filter((x) => x !== rm.dataset.secRm); renderPeSectors(); updatePeBtn(); return; }
    const b = e.target.closest("[data-sec]"); if (!b) return;
    const v = b.dataset.sec;
    peSectorSet = peSectorSet.includes(v) ? peSectorSet.filter((x) => x !== v) : peSectorSet.concat(v);
    renderPeSectors(); updatePeBtn();
  });
  // mesmo autocompletar do Estudo Setorial (nichos + CNAE do IBGE): escolher já adiciona o setor
  if (window.attachSectorSuggest) window.attachSectorSuggest($("#peSectorIn"), { plain: true,
    onPick: (v) => { $("#peSectorIn").value = v; peAddSector(); } });
  $("#peSectorAdd").addEventListener("click", peAddSector);
  $("#peSectorIn").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); peAddSector(); } });
}

function setPeP(p) { p = Math.max(0, Math.min(100, Math.round(p))); $("#peFill").style.width = p + "%"; $("#pePct").textContent = p + "%"; }
function showPeRun() {
  $("#peRun").classList.remove("hidden"); $("#peResult").classList.add("hidden");
  $("#peError").classList.add("hidden"); $("#peRing").classList.remove("hidden");
  $("#peTable").classList.add("hidden"); $("#peTable").innerHTML = "";
  $("#peTeses").classList.add("hidden"); $("#peTeses").innerHTML = ""; $("#pePdf").classList.add("hidden");
  $("#peStage").textContent = "Enviando…"; $("#peDetail").textContent = ""; barPe.start();
  peT0 = Date.now(); clearInterval(peElapT);
  peElapT = setInterval(() => { const s = Math.floor((Date.now() - peT0) / 1000);
    $("#peElapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s/60)}m ${s%60}s`; }, 1000);
}
function peErr(m) {
  clearInterval(pePollT); clearInterval(peElapT);
  $("#peRing").classList.add("hidden"); $("#peStage").textContent = "Erro";
  $("#peError").textContent = m; $("#peError").classList.remove("hidden");
}
$("#peBtn").addEventListener("click", async () => {
  const funds = allPeFunds(); if (!funds.length || !proOk) return;
  $("#peBtn").disabled = true; showPeRun();
  try {
    const r = await fetch("/api/pe/run", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ funds, sectors: peSectors() }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || d.error || "Falha ao iniciar.");
    pePoll(d.job_id);
  } catch (e) { peErr(e.message); updatePeBtn(); }
});
function pePoll(id) {
  clearInterval(pePollT);
  addCancelBtn("#peRun .run-head", id);
  pePollT = setInterval(async () => {
    try {
      const j = await fetch("/api/job/" + id).then((r) => r.json());
      $("#peStage").textContent = j.stage || "Processando…";
      $("#peDetail").textContent = j.detail || "";
      if (typeof j.progress === "number") barPe.to(j.progress);
      if (j.status === "canceled") {
        clearInterval(pePollT); clearInterval(peElapT); barPe.stop(); rmCancelBtn("#peRun .run-head");
        $("#peRing").classList.add("hidden"); $("#peStage").textContent = "Busca cancelada";
        $("#peDetail").textContent = ""; updatePeBtn(); return;
      }
      if (j.status === "done") {
        clearInterval(pePollT); clearInterval(peElapT); rmCancelBtn("#peRun .run-head"); barPe.finish();
        $("#peRing").classList.add("hidden"); $("#peStage").innerHTML = "Concluído " + ic("check", 14);
        $("#peName").textContent = j.detail || "";
        $("#peOpen").dataset.open = j.output; $("#peDownload").dataset.file = j.output;
        $("#peResult").classList.remove("hidden");
        if (j.data && j.data.pdf) { $("#pePdf").dataset.open = j.data.pdf; $("#pePdf").classList.remove("hidden"); }
        if (j.data) renderPeTeses(j.data.teses || []);
        if (j.data && j.data.rows) renderPeTable(j.data.rows);
        pbLoaded = false;
        updatePeBtn(); notifyDone();
      } else if (j.status === "error") { barPe.stop(); rmCancelBtn("#peRun .run-head"); peErr(j.error || "Erro desconhecido."); addRetry($("#peError"), "#peBtn"); updatePeBtn(); }
    } catch (e) {}
  }, 2500);
}
// teses: a história de cada fundo no setor (fases, números, alavancas, situação, riscos e como seria no Brasil)
function renderPeTeses(teses, sel = "#peTeses", titulo = "") {
  const w = $(sel);
  if (!teses.length) { w.classList.add("hidden"); w.innerHTML = ""; return; }
  const fonte = (x) => (x && x.fonte ? ` <button type="button" class="pe-src" data-pe-url="${esc(x.fonte)}" title="${esc(x.fonte)}">fonte</button>`
    : ` <span class="pe-est">estimativa</span>`);
  const lista = (titulo, itens, cls = "") => (itens && itens.length
    ? `<div class="pe-bloco ${cls}"><h4>${titulo}</h4><ul>${itens.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "");
  w.innerHTML = `<div class="pe-teses-h"><b>${titulo || (teses.length === 1 ? "A tese" : teses.length + " teses") + " dos fundos"}</b>
      <span>Cada fato traz a fonte. "Como seria no Brasil" é análise, não fato.</span></div>` +
    teses.map((t) => `<article class="pe-tese">
      <header><small>${esc(t.sponsor)}${t.setor ? " · " + esc(t.setor) : ""}</small>
        <h3>${esc(t.plataforma || t.titulo)}</h3>${t.plataforma && t.titulo ? `<p class="pe-tese-t">${esc(t.titulo)}</p>` : ""}
        ${t.resumo ? `<p class="pe-tese-res">${esc(t.resumo)}</p>` : ""}</header>
      ${t.perfil_gestora || t.tese ? `<div class="pe-duas">
        ${t.perfil_gestora ? `<div class="pe-bloco"><h4>A gestora</h4><p>${esc(t.perfil_gestora)}</p></div>` : ""}
        ${t.tese ? `<div class="pe-bloco"><h4>A tese</h4><p>${esc(t.tese)}</p></div>` : ""}</div>` : ""}
      ${t.fases.length ? `<ol class="pe-fases">${t.fases.map((f, i) => `<li><div class="pe-fase-h"><span class="pe-fase-n">${i + 1}</span>
          <b>${esc(f.titulo || "Fase " + (i + 1))}</b>${f.periodo ? `<small>${esc(f.periodo)}</small>` : ""}</div>
          <ul>${f.itens.map((x) => `<li class="${x.estimado ? "est" : ""}">${esc(x.texto)}${fonte(x)}</li>`).join("")}</ul></li>`).join("")}</ol>` : ""}
      ${t.numeros.length ? `<div class="pe-bloco"><h4>Números</h4><table class="pe-num"><tbody>${t.numeros.map((n) =>
          `<tr class="${n.estimado ? "est" : ""}"><th>${esc(n.rotulo)}</th><td>${esc(n.valor)}</td><td>${fonte(n)}</td></tr>`).join("")}</tbody></table></div>` : ""}
      ${t.situacao ? `<div class="pe-bloco"><h4>Situação hoje</h4><p>${esc(t.situacao.texto)}${fonte(t.situacao)}</p></div>` : ""}
      ${t.alavancas.length || t.riscos.length ? `<div class="pe-duas">${lista("Como o fundo criou valor", t.alavancas)}${lista("Riscos", t.riscos)}</div>` : ""}
      ${lista("Como seria no Brasil (análise)", t.brasil, "pe-brasil")}
    </article>`).join("");
  w.classList.remove("hidden");
}
document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest("[data-pe-url]");
  if (!b) return;
  e.preventDefault();
  fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url: b.dataset.peUrl }) }).catch(() => {});
});
function renderPeTable(rows, sel = "#peTable", vazio = null) {
  const w = $(sel); w.classList.remove("hidden");
  if (!rows.length) { w.innerHTML = vazio || emptyState("briefcase", "Nenhum deal retornado", "A varredura não achou operações para esses fundos nesta rodada."); return; }
  const src = (r) => r.estimado
    ? `<span class="pe-est">estimativa</span>`
    : (r.fonte ? `<button type="button" class="pe-src" data-pe-url="${esc(r.fonte)}" title="${esc(r.fonte)}">fonte</button>` : "n/d");
  const body = rows.map((r) => {
    const st = (r.status || "").toLowerCase();
    const stcls = st.includes("exit") ? "pe-st-exit" : (st.includes("ativo") ? "pe-st-ativo" : (st.includes("ipo") ? "pe-st-ipo" : ""));
    return `<tr class="${r.estimado ? "pe-estrow" : ""}">` +
      `<td>${esc(r.sponsor)}</td>` +
      `<td>${esc(r.investida)}${r.estimado ? " <span class='pe-est'>(est.)</span>" : ""}` +
        (r.site ? ` <span class="tx-src" title="${esc(r.site)}">site</span>` : "") + `</td>` +
      `<td>${esc(r.setor)}</td><td>${esc(r.subsetor)}${r.papel ? `<small class="pe-papel">${esc(r.papel)}${r.plataforma && !/plataforma/i.test(r.papel) ? " · " + esc(r.plataforma) : ""}</small>` : ""}</td>` +
      `<td>${esc(r.descricao)}</td>` +
      `<td>${esc(r.data_aquisicao)}</td>` +
      `<td><span class="pe-badge ${stcls}">${esc(r.status)}</span>${r.data_exit ? " " + esc(r.data_exit) : ""}</td>` +
      `<td>${src(r)}</td></tr>`;
  }).join("");
  w.innerHTML = `<div class="txscroll"><table class="txtable"><thead><tr>` +
    `<th>Casa (Sponsor)</th><th>Investida</th><th>Setor</th><th>Subsetor</th>` +
    `<th>Descrição</th><th>Aquisição</th><th>Status</th><th>Fonte</th></tr></thead>` +
    `<tbody>${body}</tbody></table></div>` +
    `<div class="tx-note">Linhas em âmbar = estimativas (sem fonte confiável), nada apresentado como fato. ` +
    `Abra o Excel para o agrupamento por fundo, o Resumo (COUNTIFS) e os links completos.</div>`;
}

// ---------- Base de Investidas PE: todos os fundos de uma vez, sem IA (app/pe_base.py) ----------
let pbLoaded = false, pbSetSel = [], pbTipo = "", pbReg = "", pbSt = "", pbTimer = null, pbLast = null, pbSeq = 0, pbBound = false;
function peModo(m) {
  $$("#peModo button").forEach((b) => { const on = b.dataset.modo === m; b.classList.toggle("on", on); b.setAttribute("aria-selected", on ? "true" : "false"); });
  $("#pbPane").classList.toggle("hidden", m !== "base");
  $("#peIaPane").classList.toggle("hidden", m !== "ia");
}
$("#peModo").addEventListener("click", (e) => { const b = e.target.closest("[data-modo]"); if (b) peModo(b.dataset.modo); });
function pbFiltros() {
  return { q: $("#pbQ").value.trim(), setores: pbSetSel.slice(), tipo: pbTipo, regiao: pbReg, status: pbSt, so_fonte: $("#pbFonte").checked };
}
function pbData(v) { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v || ""); return m ? `${m[3]}/${m[2]}/${m[1]}` : v; }
async function loadPeBase() {
  if (pbLoaded) return;
  pbLoaded = true;
  let st = { ok: false };
  try { st = await fetch("/api/pebase/status").then((r) => r.json()); } catch (e) {}
  if (!pbBound) bindPb();
  if (!st.ok) {
    $("#pbInfo").textContent = "A base ainda não chegou a este computador.";
    $("#pbSetores").innerHTML = "";
    renderPeTable([], "#pbTable", emptyState("briefcase", "Base de investidas indisponível por enquanto",
      "Ela é baixada do servidor do MergeDesk quando houver internet. Enquanto isso, use a pesquisa com IA: o resultado dela também entra na base deste computador."));
    $("#pbExcel").disabled = true; $("#pbIa").disabled = true; $("#pbCount").textContent = "";
    peModo("ia");
    return;
  }
  $("#pbInfo").textContent = `${st.n_deals.toLocaleString("pt-BR")} investidas de ${st.n_fundos} fundos` +
    (st.versao ? ` · base de ${pbData(st.versao)}` : "") + (st.n_minhas ? ` · ${st.n_minhas.toLocaleString("pt-BR")} das suas pesquisas` : "") +
    (st.n_teses ? ` · ${st.n_teses} ${st.n_teses === 1 ? "tese" : "teses"}` : "");
  $("#pbRegs").innerHTML = `<button type="button" data-v="" class="${pbReg ? "" : "on"}">Todas as regiões</button>` +
    (st.regioes || []).map((r) => `<button type="button" data-v="${esc(r)}" class="${pbReg === r ? "on" : ""}">${esc(r)}</button>`).join("");
  $("#pbSetores").innerHTML = (st.setores || []).map((x) => {
    const on = pbSetSel.includes(x.nome);
    const n = x.n.toLocaleString("pt-BR");
    return `<button type="button" class="pe-sec${on ? " on" : ""}" data-sec="${esc(x.nome)}" data-n="${n}" aria-pressed="${on}">${on ? ic("check", 12, 2.2) : "+"} ${esc(x.nome)} <small class="pb-n">${n}</small></button>`;
  }).join("");
  pbBuscar();
}
function pbSeg(sel, set) {
  $(sel).addEventListener("click", (e) => {
    const b = e.target.closest("[data-v]"); if (!b) return;
    $$(sel + " button").forEach((x) => x.classList.toggle("on", x === b));
    set(b.dataset.v); pbBuscar();
  });
}
function bindPb() {
  pbBound = true;
  pbSeg("#pbTipo", (v) => (pbTipo = v));
  pbSeg("#pbRegs", (v) => (pbReg = v));
  pbSeg("#pbStatus", (v) => (pbSt = v));
  $("#pbFonte").addEventListener("change", pbBuscar);
  $("#pbQ").addEventListener("input", () => { clearTimeout(pbTimer); pbTimer = setTimeout(pbBuscar, 250); });
  $("#pbSetores").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sec]"); if (!b) return;
    const v = b.dataset.sec, on = !pbSetSel.includes(v);
    pbSetSel = on ? pbSetSel.concat(v) : pbSetSel.filter((x) => x !== v);
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", on);
    b.innerHTML = `${on ? ic("check", 12, 2.2) : "+"} ${esc(v)} <small class="pb-n">${esc(b.dataset.n || "")}</small>`;
    pbBuscar();
  });
  $("#pbExcel").addEventListener("click", pbExcel);
  $("#pbIa").addEventListener("click", pbParaIa);
}
async function pbBuscar() {
  const my = ++pbSeq;
  let d;
  try {
    const r = await fetch("/api/pebase/search", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(pbFiltros()) });
    d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Falha na busca.");
  } catch (e) { if (my === pbSeq) $("#pbCount").textContent = e.message; return; }
  if (my !== pbSeq) return;
  pbLast = d;
  $("#pbCount").innerHTML = d.total
    ? `<b>${d.total.toLocaleString("pt-BR")}</b> investida${d.total === 1 ? "" : "s"} de <b>${d.por_fundo.length}</b> fundo${d.por_fundo.length === 1 ? "" : "s"}` +
      (d.total > d.mostrando ? ` · mostrando ${d.mostrando.toLocaleString("pt-BR")} (o Excel leva todas)` : "")
    : "Nenhuma investida com esses filtros";
  $("#pbExcel").disabled = !d.total; $("#pbIa").disabled = !d.total || !proOk;
  renderPeTeses(d.teses || [], "#pbTeses", (d.teses || []).length === 1 ? "Tese já pesquisada" : `${(d.teses || []).length} teses já pesquisadas`);
  renderPeTable(d.rows || [], "#pbTable", emptyState("search", "Nenhuma investida com esses filtros", "Tire um setor ou use outra palavra (ex.: o nicho em inglês)."));
}
async function pbExcel() {
  const b = $("#pbExcel"), old = b.innerHTML;
  b.disabled = true; b.innerHTML = `<span class="btn-spin"></span>Gerando…`;
  try {
    const r = await fetch("/api/pebase/export", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(pbFiltros()) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Falha ao gerar o Excel.");
    b.disabled = false; b.innerHTML = `${ic("external", 14)} Abrir Excel`; b.dataset.open = d.output;
    toast(`Excel com ${d.n.toLocaleString("pt-BR")} investidas salvo no Histórico`, "ok");
    setTimeout(() => { if (b.isConnected) { delete b.dataset.open; b.innerHTML = old; } }, 15000);
  } catch (e) { toast(e.message, "err"); b.disabled = false; b.innerHTML = old; }
}
// leva os fundos com mais investidas no resultado (até o limite da pesquisa) para a pesquisa com IA
function pbParaIa() {
  if (!pbLast || !pbLast.por_fundo.length) return;
  const nomes = new Set(peFunds.map((f) => f.name));
  peSelected.clear(); peCustom = [];
  pbLast.por_fundo.slice(0, peMaxFunds).forEach(([n]) => { if (nomes.has(n)) peSelected.add(n); else peCustom.push(n); });
  peSectorSet = pbSetSel.slice();
  peModo("ia");
  if (peLoaded) { renderPeCatalog(); renderPeSectors(); }
  updatePeBtn();
  toast(`${allPeFunds().length} fundo(s) marcados para a pesquisa com IA`, "ok");
  $("#peIaPane").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------- raio-x jurídico / legal DD ----------
let lgPollT = null, lgElapT = null, lgT0 = 0;
const lgCnpj = $("#lgCnpj"), lgBtn = $("#lgBtn");
lgCnpj.addEventListener("input", () => { lgBtn.disabled = cnpjDigits(lgCnpj.value).length !== 14 || !proOk; });
$("#lgSee").addEventListener("click", (e) => { e.preventDefault(); $("#lgTable").scrollIntoView({ behavior: "smooth", block: "start" }); });
function setLgP(p) { p = Math.max(0, Math.min(100, Math.round(p))); $("#lgFill").style.width = p + "%"; $("#lgPct").textContent = p + "%"; }
function showLgRun() {
  $("#lgRun").classList.remove("hidden"); $("#lgResult").classList.add("hidden");
  $("#lgError").classList.add("hidden"); $("#lgRing").classList.remove("hidden");
  $("#lgTable").classList.add("hidden"); $("#lgTable").innerHTML = ""; $("#lgSee").classList.add("hidden");
  $("#lgStage").textContent = "Enviando…"; $("#lgDetail").textContent = ""; barLg.start();
  lgT0 = Date.now(); clearInterval(lgElapT);
  lgElapT = setInterval(() => { const s = Math.floor((Date.now() - lgT0) / 1000);
    $("#lgElapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s/60)}m ${s%60}s`; }, 1000);
}
function lgErr(m) {
  clearInterval(lgPollT); clearInterval(lgElapT);
  $("#lgRing").classList.add("hidden"); $("#lgStage").textContent = "Erro";
  $("#lgError").textContent = m; $("#lgError").classList.remove("hidden");
}
lgBtn.addEventListener("click", async () => {
  const cnpj = cnpjDigits(lgCnpj.value); if (cnpj.length !== 14 || !proOk) return;
  lgBtn.disabled = true; showLgRun();
  try {
    const r = await fetch("/api/legal", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cnpj, name: ($("#lgName").value || "").trim() }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || d.error || "Falha ao iniciar.");
    lgPoll(d.job_id);
  } catch (e) { lgErr(e.message); lgBtn.disabled = false; }
});
function lgPoll(id) {
  clearInterval(lgPollT);
  addCancelBtn("#lgRun .run-head", id);
  lgPollT = setInterval(async () => {
    try {
      const j = await fetch("/api/job/" + id).then((r) => r.json());
      $("#lgStage").textContent = j.stage || "Processando…";
      $("#lgDetail").textContent = j.detail || "";
      if (typeof j.progress === "number") barLg.to(j.progress);
      if (j.status === "canceled") {
        clearInterval(lgPollT); clearInterval(lgElapT); barLg.stop(); rmCancelBtn("#lgRun .run-head");
        $("#lgRing").classList.add("hidden"); $("#lgStage").textContent = "Raio-X cancelado";
        $("#lgDetail").textContent = ""; lgBtn.disabled = cnpjDigits(lgCnpj.value).length !== 14; return;
      }
      if (j.status === "done") {
        clearInterval(lgPollT); clearInterval(lgElapT); rmCancelBtn("#lgRun .run-head"); barLg.finish();
        $("#lgRing").classList.add("hidden"); $("#lgStage").innerHTML = "Concluído " + ic("check", 14);
        const vmap = { critico: ["RISCO ALTO","explore"], atencao: ["RISCO MÉDIO","explore"],
          leve: ["RISCO BAIXO","pass"], limpo: ["SEM ACHADOS","pass"] };
        const vb = vmap[j.verdict] || ["RAIO-X","setor"];
        const badge = $("#lgVerdict"); badge.textContent = vb[0]; badge.className = "badge " + vb[1];
        $("#lgName2").textContent = j.company || "";
        $("#lgOpen").dataset.open = j.output; $("#lgDeal").dataset.dealFile = j.output; $("#lgDownload").dataset.file = j.output;
        $("#lgDownload").innerHTML = ic("download", 14) + ((j.output || "").endsWith(".pdf") ? " Salvar PDF" : " Salvar HTML");
        $("#lgResult").classList.remove("hidden");
        if (j.data) { renderLgTable(j.data); $("#lgSee").classList.remove("hidden");
          setTimeout(() => $("#lgTable").scrollIntoView({ behavior: "smooth", block: "start" }), 400); }
        lgBtn.disabled = cnpjDigits(lgCnpj.value).length !== 14; notifyDone();
      } else if (j.status === "error") { barLg.stop(); rmCancelBtn("#lgRun .run-head"); lgErr(j.error || "Erro desconhecido."); addRetry($("#lgError"), "#lgBtn"); lgBtn.disabled = false; }
    } catch (e) {}
  }, 2500);
}
function sevChip(sev) {
  const m = { alta: ["Alta", "lg-alta", "alta"], media: ["Média", "lg-media", "media"],
    baixa: ["Baixa", "lg-baixa", "baixa"], nenhuma: ["—", "lg-none", "nenhuma"] };
  const x = m[sev] || m.nenhuma;
  return `<span class="lg-sev ${x[1]}"><span class="rdot ${x[2]}"></span>${x[0]}</span>`;
}
function renderLgTable(d) {
  const w = $("#lgTable"); w.classList.remove("hidden");
  const t = d.target || {}, c = d.counts || {};
  const socios = (t.socios || []).map(esc).join(", ");
  let html = `<div class="tx-target"><div class="tx-h">${esc(t.razao_social || t.nome_fantasia || "Empresa")}</div>` +
    `<div class="tx-sub">${[t.atividade, t.situacao, t.regiao, t.cnpj].filter(Boolean).map(esc).join(" · ")}</div>` +
    (socios ? `<div class="tx-sub">Sócios: ${socios}</div>` : "") +
    `<div class="lg-verdict">${esc(d.veredito_label || "")}</div>` +
    (d.resumo_risco ? `<div class="tx-conf">${esc(d.resumo_risco)}</div>` : "") + `</div>`;

  // matriz de risco (todas as categorias)
  html += `<div class="lg-matrix">` + (d.matrix || []).map((m) =>
    `<div class="lg-cell ${m.severidade}"><span class="lg-cat">${esc(m.categoria)}</span>` +
    `<span class="lg-cellsev">${sevChip(m.severidade)}${m.n_achados ? " ·" + m.n_achados : ""}</span></div>`).join("") + `</div>`;

  // detalhamento
  const reais = (d.findings || []).filter((f) => f.severidade !== "nenhuma")
    .sort((a, b) => ({alta:3,media:2,baixa:1}[b.severidade]||0) - ({alta:3,media:2,baixa:1}[a.severidade]||0));
  if (reais.length) {
    const rows = reais.map((f) => {
      const src = f.fonte_url ? `<span class="tx-src" title="${esc(f.fonte_url)}">${esc(f.fonte_nome || "fonte")}</span>` : "n.d.";
      const motivo = f.motivo ? `<div class="lg-motivo">${esc(f.motivo)}</div>` : "";
      const proc = [f.numero_processo, f.orgao,
        (f.parte && f.parte !== "—" && f.parte !== "-") ? "parte: " + f.parte : "", f.valor]
        .filter(Boolean).map(esc).join(" · ");
      const status = f.status_processo ? `<span class="lg-status">${esc(f.status_processo)}</span>` : "";
      return `<tr><td>${sevChip(f.severidade)}</td><td>${esc(f.categoria)}</td>` +
        `<td>${esc(f.sujeito)}</td><td><b>${esc(f.achado)}</b>${motivo}</td>` +
        `<td>${status}${proc ? `<div class="lg-proc">${proc}</div>` : ""}` +
        `${f.data ? `<div class="hmeta">${esc(f.data)}</div>` : ""}</td><td>${src}</td></tr>`;
    }).join("");
    html += `<div class="txscroll"><table class="txtable"><thead><tr><th>Sev.</th><th>Categoria</th>` +
      `<th>Sujeito</th><th>Achado / motivo</th><th>Processo · status</th><th>Fonte</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  } else {
    html += `<div class="muted" style="padding:8px 2px">Nenhum achado relevante em fontes públicas nesta varredura.</div>`;
  }
  html += `<div class="tx-note">Varredura preliminar por fontes públicas — NÃO substitui certidões oficiais nem DD jurídica formal. ` +
    `"Nada encontrado" ≠ inexistência. Confirme cada achado na fonte. Relatório completo no PDF.</div>`;
  w.innerHTML = html;
}

// ---------- auto-update: banner + tela própria com progresso; reinício sem janelas ----------
let updating = false, updInfo = null;
async function checkUpdate() {
  if (updating) return;
  try {
    const u = await fetch("/api/update/check").then((r) => r.json());
    const b = $("#updateBanner");
    if (u && u.available) {
      updInfo = u;
      $("#updateMsg").textContent =
        `Nova versão ${u.latest} disponível (você está na ${u.current}).`;
      const btn = $("#updateBtn");
      btn.innerHTML = "Atualizar agora " + ic("arrowRight", 14); btn.style.pointerEvents = "";
      b.classList.remove("hidden");
    } else if (!updating) {
      b.classList.add("hidden");
    }
  } catch (e) {}
}

const UPD_STEPS = ["download", "verify", "install", "restart"];
let updStage = "download";
const updSleep = (ms) => new Promise((r) => setTimeout(r, ms));
const updMB = (b) => (b / 1048576).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + " MB";
function updShowStep(stage, bad) {
  updStage = stage;
  const at = UPD_STEPS.indexOf(stage);
  $$("#updOv .upd-steps li").forEach((li, i) => {
    li.classList.toggle("ok", i < at);
    li.classList.toggle("on", i === at && !bad);
    li.classList.toggle("bad", i === at && !!bad);
  });
}
function updBar(pct, indet) {
  const bar = $("#updOv .upd-bar");
  bar.classList.toggle("indet", !!indet);
  $("#updFill").style.width = (indet ? 0 : Math.max(0, Math.min(100, pct))) + "%";
  bar.setAttribute("aria-valuenow", String(Math.round(pct || 0)));
}
function updFail(msg) {
  updShowStep(updStage, true);
  $("#updT").textContent = "A atualização não foi concluída";
  $("#updOv .upd-radar").style.opacity = ".45";
  $("#updOv .upd-bar").classList.remove("indet");
  $("#updPct").textContent = ""; $("#updMb").textContent = "";
  $("#updErr").textContent = msg;
  $("#updErr").classList.remove("hidden");
  $("#updActs").classList.remove("hidden");
  updating = false;
}
async function runUpdate() {
  if (updating) return;
  updating = true;
  $("#updT").textContent = "Atualizando o MergeDesk";
  $("#updTo").textContent = updInfo && updInfo.latest ? "v" + updInfo.latest : "nova versão";
  $("#updOv .upd-radar").style.opacity = "";
  $("#updErr").classList.add("hidden");
  $("#updActs").classList.add("hidden");
  updShowStep("download"); updBar(0, true);
  $("#updPct").textContent = "Preparando…"; $("#updMb").textContent = "";
  $("#updOv").classList.remove("hidden");
  try {
    const r = await fetch("/api/update/apply", { method: "POST" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || "Falha ao atualizar.");
    for (;;) {
      await updSleep(300);
      const p = await fetch("/api/update/progress").then((x) => x.json());
      if (p.version) $("#updTo").textContent = "v" + p.version;
      if (p.stage === "error") throw new Error(p.error || "Falha ao atualizar.");
      if (p.stage === "ready") break;
      if (p.stage === "download") {
        updShowStep("download");
        if (p.total > 0) {
          const pct = (p.got / p.total) * 100;
          updBar(pct); $("#updPct").textContent = Math.floor(pct) + "%";
          $("#updMb").textContent = updMB(p.got) + " de " + updMB(p.total);
        } else {
          updBar(0, true); $("#updPct").textContent = "Baixando…"; $("#updMb").textContent = p.got ? updMB(p.got) : "";
        }
      } else if (p.stage === "verify" || p.stage === "install") {
        updShowStep(p.stage); updBar(100);
        $("#updPct").textContent = p.stage === "verify" ? "Verificando…" : "Instalando…";
      }
    }
    updShowStep("restart"); updBar(100);
    $("#updT").textContent = "Quase pronto";
    $("#updPct").textContent = "100%"; $("#updMb").textContent = "Abrindo a nova versão…";
    await updSleep(450);
    const r2 = await fetch("/api/update/restart", { method: "POST" });
    const d2 = await r2.json().catch(() => ({}));
    if (!r2.ok) throw new Error(d2.detail || d2.error || "Não consegui reabrir o MergeDesk.");
    // esta janela fecha sozinha quando a versão nova assumir (alguns segundos).
    setTimeout(() => updFail("A versão nova já está instalada, mas está demorando para abrir. "
      + "Toque em Tentar de novo ou feche o MergeDesk e abra pelo atalho."), 90000);
  } catch (err) {
    updFail(err.message || "Falha ao atualizar.");
  }
}
const updateBtn = $("#updateBtn");
if (updateBtn) updateBtn.addEventListener("click", (e) => { e.preventDefault(); runUpdate(); });
if ($("#updRetry")) $("#updRetry").addEventListener("click", () => runUpdate());
if ($("#updClose")) $("#updClose").addEventListener("click", () => {
  if (updating) return;
  $("#updOv").classList.add("hidden");
});


// ---------- cartão "Atualizações" (Config) ----------
async function refreshUpdCard(manual) {
  const q = (id) => document.getElementById(id); if (!q("updCard")) return;
  const msg = q("updMsg"), btn = q("updCheck");
  if (manual) { btn.disabled = true; msg.textContent = "Verificando…"; }
  try {
    const u = await fetch("/api/update/check").then((r) => r.json());
    if (u && u.available) updInfo = u;
    q("updCur").textContent = "v" + (u.current || "—");
    q("updLatest").textContent = u.latest && !u.reason ? "v" + u.latest : "—";
    let st = "Atualizado";
    if (u.reason === "sem licença") st = "Informe a chave de licença";
    else if (u.reason === "licença inválida ou revogada") st = "Licença inválida ou revogada";
    else if (u.reason === "sem pasta da equipe") st = "Sem licença nem pasta da equipe";
    else if (u.available) st = "Nova versão disponível";
    else if (u.frozen === false) st = "Modo desenvolvimento (só no app instalado)";
    q("updState").textContent = st;
    q("updApply").classList.toggle("hidden", !u.available);
    if (manual) msg.textContent = u.available ? "" : (u.frozen === false ? "A checagem real só roda no app instalado." : "Você já está na versão mais recente.");
  } catch (e) { if (manual) msg.textContent = "Não consegui verificar agora."; }
  if (manual) btn.disabled = false;
}
if (document.getElementById("updCheck")) {
  document.getElementById("updCheck").addEventListener("click", () => refreshUpdCard(true));
  document.getElementById("updApply").addEventListener("click", () => runUpdate());
  refreshUpdCard(false);
}

// ---------- init ----------
// a home já vem ativa por padrão (sem passar por switchTab) — aplica a classe aqui
// pra esconder o rodapé e ocupar a tela toda desde o primeiro carregamento.
if (document.querySelector("#tab-inicio.active")) document.body.classList.add("home-active");
if (window.loadHome) loadHome();
refreshEngine();
setInterval(refreshEngine, 15000);
checkUpdate();
setInterval(() => { checkUpdate(); refreshUpdCard(false); }, 300000);   // reconfere a cada 5 min
