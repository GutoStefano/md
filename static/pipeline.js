/* Pipeline de deals (quadro kanban) + Pasta do deal (gaveta lateral).
   Os dados vêm de /api/pipeline (montados a partir dos relatórios + eventos da equipe). */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icon = (n, s = 15, w) => (window.ic ? window.ic(n, s, w) : "");
  const toast = (m, t) => (window.toast ? window.toast(m, t) : null);
  async function api(url, body) {
    const r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || "Não foi possível concluir.");
    return d;
  }

  const STAGE_HINT = { triagem: "Analisadas, aguardando decisão", contato: "Conversa iniciada com o dono", teaser: "Teaser recebido, em análise", nda: "NDA assinado",
    cim: "CIM recebido, em análise", loi: "Proposta (LOI) enviada", descartado: "Fora do funil",
    pitch: "Proposta de mandato ao cliente", mandato: "Contrato de assessoria assinado", preparacao: "Teaser, CIM, valuation e data room",
    abordagem: "Teaser e NDA com os compradores", ofertas: "Ofertas não vinculantes recebidas", dd: "Compradores na due diligence",
    vinculante: "Oferta vinculante e negociação", closing: "Contrato de compra e venda e closing", vendida: "Operação concluída",
    encerrado: "Mandato encerrado sem venda" };
  // Lado do quadro: "compra" (buy-side, alvos) ou "venda" (sell-side, mandatos). Vem de Config › Como você usa;
  // quem usa os dois alterna no próprio quadro (fica lembrado neste computador).
  let SIDE = null;
  const OFF = () => (SIDE === "venda" ? "encerrado" : "descartado");
  const sideOf = (d) => (d && d.lado === "venda" ? "venda" : "compra");
  function applySide(side) {
    if (!BOARD) return;
    if (!BOARD._buy) BOARD._buy = { stages: BOARD.stages, origens: BOARD.origens, reasons: BOARD.reasons };
    SIDE = side === "venda" ? "venda" : "compra";
    const v = SIDE === "venda";
    BOARD.stages = v ? BOARD.stages_sell : BOARD._buy.stages;
    BOARD.origens = v ? BOARD.origens_sell : BOARD._buy.origens;
    BOARD.reasons = v ? BOARD.reasons_sell : BOARD._buy.reasons;
    try { localStorage.setItem("sfPpSide", SIDE); } catch (e) {}
    const seg = $("#ppSide");
    if (seg) $$("button", seg).forEach((b) => b.classList.toggle("on", b.dataset.side === SIDE));
    const rep = $("#ppReport"); if (rep) rep.classList.toggle("hidden", v);
    const fees = $("#ppFees"); if (fees) fees.classList.toggle("hidden", !v);
    const nw = $("#ppNew"); if (nw) nw.innerHTML = icon("building", 14) + (v ? " Novo mandato" : " Adicionar empresa");
  }
  function sideToggle() {
    const bar = $("#ppScope"); if (!bar || !BOARD) return;
    let seg = $("#ppSide");
    const both = BOARD.lado === "ambos" || new Set(BOARD.deals.map(sideOf)).size > 1;
    if (!both) { if (seg) seg.remove(); return; }
    if (!seg) {
      seg = document.createElement("div"); seg.id = "ppSide"; seg.className = "pe-seg pp-side"; seg.setAttribute("role", "group");
      seg.setAttribute("aria-label", "Lado do pipeline");
      seg.innerHTML = `<button type="button" data-side="compra">Compra</button><button type="button" data-side="venda">Venda · mandatos</button>`;
      bar.parentNode.insertBefore(seg, bar);
    }
    $$("button", seg).forEach((b) => b.classList.toggle("on", b.dataset.side === SIDE));
  }
  const KIND_CHIP = { scorecard: ["SC", "Scorecard + PIM"], raiox: ["RX", "Raio-X Jurídico"], transacoes: ["TX", "Transações comparáveis"], compradores: ["CP", "Lista de compradores"], diagnostico: ["DV", "Diagnóstico de venda"] };
  const RISK = { critico: ["Risco alto", "bad"], atencao: ["Risco médio", "warn"], leve: ["Risco baixo", "ok"], limpo: ["Sem achados", "ok"] };
  let BOARD = null, CUR = null, dragId = null, refreshT = null, busy = false;
  const CT = {};                         // canais públicos achados por CNPJ (persiste entre re-renders da lista)
  let CT_XLSX = "";                      // Excel de contatos gerado (para "Salvar")

  // ------------------------------------------------------------ helpers de exibição
  // selo do quadro: só a decisão registrada pela equipe; veredito de versão antiga do app aparece apagado ("auto")
  function verdictPill(v, dec) {
    if (!v) return "";
    const pass = /PASS/i.test(v), auto = !!(dec && dec.auto);
    return `<span class="pp-verdict ${pass ? "pass" : "explore"}${auto ? " auto" : ""}" title="${auto ? "Veredito calculado sozinho por uma versão anterior do app: registre a decisão na pasta do deal" : "Decisão sobre o deal (registrada pela equipe)"}">${pass ? "PASS" : "EXPLORE"}</span>`;
  }
  function riskPill(r) {
    const x = RISK[r]; return x ? `<span class="pp-risk ${x[1]}" title="Raio-X Jurídico">${x[0]}</span>` : "";
  }
  function initials(n) {
    const p = String(n || "").trim().split(/\s+/).filter(Boolean);
    return ((p[0] || "?")[0] + (p.length > 1 ? p[p.length - 1][0] : "")).toUpperCase();
  }
  function money(v) {
    if (v == null || isNaN(v)) return "";
    const a = Math.abs(v);
    const f = (x, u) => "R$ " + x.toLocaleString("pt-BR", { maximumFractionDigits: x < 10 ? 1 : 0 }) + " " + u;
    return a >= 1e9 ? f(v / 1e9, "bi") : a >= 1e6 ? f(v / 1e6, "mi") : a >= 1e3 ? f(v / 1e3, "mil") : "R$ " + Math.round(v);
  }
  function dueTxt(due) {
    if (!due) return ["", ""];
    const d = new Date(due + "T12:00:00"), t = new Date(); t.setHours(12, 0, 0, 0);
    const days = Math.round((d - t) / 864e5);
    const lbl = days === 0 ? "hoje" : days === 1 ? "amanhã" : days === -1 ? "ontem" : d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
    return [lbl, days < 0 ? "late" : days <= 1 ? "soon" : ""];
  }
  function ago(iso) {
    const t = Date.parse(iso); if (!t) return "";
    const s = (Date.now() - t) / 1000;
    if (s < 90) return "agora"; if (s < 3600) return `há ${Math.floor(s / 60)} min`;
    if (s < 86400) return `há ${Math.floor(s / 3600)} h`;
    const d = Math.floor(s / 86400); return d === 1 ? "ontem" : d < 30 ? `há ${d} dias` : new Date(t).toLocaleDateString("pt-BR");
  }

  // ------------------------------------------------------------ quadro
  function visible(d) {
    const scope = ($("#ppScope") || {}).value || "ativos";
    const q = (($("#ppSearch") || {}).value || "").trim().toLowerCase();
    if (sideOf(d) !== SIDE) return false;
    if (scope === "ocultos") { if (!d.hidden) return false; }
    else if (d.hidden) return false;
    if (scope === "meus" && (!d.owner || d.owner.toLowerCase() !== String(BOARD.me || "").toLowerCase())) return false;
    if (scope === "parados" && !d.stale) return false;
    if (scope === "d7" || scope === "d15") {
      const age = (Date.now() - Date.parse(d.last_ts)) / 864e5;
      if (!(age <= (scope === "d7" ? 7 : 15))) return false;
    }
    if (scope === "ativos") {
      const age = (Date.now() - Date.parse(d.last_ts)) / 864e5;
      if (age > 90 && (d.stage === "triagem" || d.stage === "pitch") && !d.n_open && !d.n_notes) return false;
    }
    if (q) {
      const hay = [d.name, d.cnpj_fmt, (d.cnpj_fmt || "").replace(/\D/g, ""), d.setor, d.owner, d.last_by, d.uf, d.cidade,
        d.broker, d.origem_label, d.project].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function card(d) {
    const chips = (d.kinds || []).filter((k) => KIND_CHIP[k]).map((k) => `<span class="pp-chip" title="${KIND_CHIP[k][1]}">${KIND_CHIP[k][0]}</span>`).join("");
    const meta = [d.setor, [d.cidade, d.uf].filter(Boolean).join("/")].filter(Boolean).join(" · ");
    let next = "";
    if (d.next_task) {
      const [lbl, cls] = dueTxt(d.next_task.due);
      next = `<div class="pp-next ${cls}">${icon("check", 13)}<span>${esc(d.next_task.text)}</span>${lbl ? `<em>${lbl}</em>` : ""}</div>`;
    }
    const who = d.owner || d.last_by || "";
    const stale = d.stale ? `<div class="pp-stale${d.idle_days >= 45 ? " hot" : ""}" title="Ninguém mexe neste deal há ${d.idle_days} dias">${icon("clock", 13)} parado há ${d.idle_days} dias</div>` : "";
    const off = d.stage === "descartado" || d.stage === "encerrado";
    const why = off && d.discard_label ? `<div class="pp-why">${esc(d.discard_label)}</div>` : "";
    const bc = d.buyer_counts || {};
    const sell = sideOf(d) === "venda" ? `<div class="pp-sell">${bc.total ? `<span title="Compradores abordados / na lista">${icon("target", 12)} ${bc.abordados}/${bc.total}</span>` : ""}` +
      `${bc.nda ? `<span title="NDAs assinados">NDA ${bc.nda}</span>` : ""}${bc.ofertas ? `<span class="hl" title="Ofertas recebidas">${bc.ofertas} oferta${bc.ofertas > 1 ? "s" : ""}</span>` : ""}` +
      `${d.melhor_oferta ? `<span title="Melhor oferta">${esc(money(d.melhor_oferta))}</span>` : d.valor_ref ? `<span title="Valor de referência do cliente">${esc(money(d.valor_ref))}</span>` : ""}` +
      `${d.doc_counts && d.doc_counts.total ? `<span title="Data room: documentos recebidos">${icon("folder", 12)} ${d.doc_counts.recebidos}/${d.doc_counts.total}</span>` : ""}</div>` : "";
    return `<article class="pp-card${off ? " off" : ""}${d.stale ? " stale" : ""}"${window.Sortable ? "" : ' draggable="true"'} tabindex="0" data-id="${esc(d.id)}" aria-label="${esc(d.name)}">
      <div class="pp-card-h"><b>${esc(d.name)}</b>${sideOf(d) === "compra" ? verdictPill(d.verdict, d.decisao) : ""}</div>
      ${d.project ? `<div class="pp-proj" title="Codinome do projeto">${icon("folder", 12)}<span>${esc(d.project)}</span></div>` : ""}
      ${meta ? `<div class="pp-card-sub">${esc(meta)}</div>` : ""}
      ${sell}${stale}${why}${next}
      <div class="pp-card-f">
        <span class="pp-chips">${chips}${riskPill(d.risco)}${d.n_notes ? `<span class="pp-count" title="Notas">${icon("note", 13)}${d.n_notes}</span>` : ""}${d.n_open ? `<span class="pp-count" title="Próximos passos em aberto">${icon("check", 13)}${d.n_open}</span>` : ""}</span>
        <span class="pp-who" title="${d.owner ? "Responsável: " + esc(d.owner) : "Último a mexer: " + esc(who)}">${who ? `<i class="pp-av${d.owner ? " own" : ""}">${esc(initials(who))}</i>` : ""}${esc(d.last_ago)}</span>
      </div>
    </article>`;
  }

  function renderBoard() {
    const wrap = $("#ppBoard"); if (!wrap || !BOARD) return;
    wrap.classList.toggle("sell", SIDE === "venda");        // 10 etapas de venda: 2 linhas de 5 (antes e depois das ofertas)
    const ds = BOARD.deals.filter(visible);
    const total = BOARD.deals.filter((d) => !d.hidden && sideOf(d) === SIDE).length;
    if (!total && SIDE === "venda" && !BOARD.deals.some((d) => sideOf(d) === "venda")) {
      wrap.innerHTML = `<div class="pp-empty"><div class="radar"></div><b>Seus mandatos de venda ficam aqui</b>
        <span>Cada mandato vai do pitch ao closing, com os compradores abordados, NDAs e ofertas de cada um. Comece pela empresa do cliente ou monte a lista de compradores e leve para o mandato.</span>
        <button type="button" class="cta small" data-pp-new>${icon("building", 14)} Novo mandato</button></div>`;
      return;
    }
    if (!total && !BOARD.deals.length) {
      wrap.innerHTML = `<div class="pp-empty"><div class="radar"></div><b>O pipeline começa na primeira análise</b>
        <span>Cada empresa que você analisar (Scorecard, Raio-X ou Transações) entra aqui em Triagem. Você também pode adicionar uma empresa pelo CNPJ.</span>
        <button type="button" class="cta small" data-pp-new>${icon("building", 14)} Adicionar empresa</button></div>`;
      return;
    }
    wrap.innerHTML = BOARD.stages.map((s) => {
      const items = ds.filter((d) => d.stage === s.id);
      return `<section class="pp-col" data-stage="${s.id}" aria-label="${esc(s.label)}">
        <header class="pp-col-h"><i class="pp-dot ${s.id}"></i><b>${esc(s.label)}</b><span class="pp-n">${items.length}</span></header>
        <div class="pp-col-hint">${esc(STAGE_HINT[s.id] || "")}</div>
        <div class="pp-list">${items.map(card).join("") || `<div class="pp-drop">Arraste uma empresa para cá</div>`}</div>
      </section>`;
    }).join("");
    const hiddenN = BOARD.deals.length - ds.length;
    const scope = ($("#ppScope") || {}).value;
    if (hiddenN && scope === "ativos" && !($("#ppSearch") || {}).value) {
      wrap.insertAdjacentHTML("beforeend", `<div class="pp-foot">${hiddenN} empresa(s) sem movimento há mais de 90 dias ou ocultas não aparecem. <button type="button" class="lic-link" data-pp-all>Mostrar todas</button></div>`);
    }
    wireSortable(wrap);
  }

  // arrastar e soltar com animação (SortableJS, static/vendor): o cartão "levanta", as outras colunas abrem espaço.
  // Sem a biblioteca, vale o arrastar nativo mais abaixo.
  let sortables = [], justDragged = 0;
  function wireSortable(wrap) {
    sortables.forEach((s) => { try { s.destroy(); } catch (e) {} }); sortables = [];
    if (!window.Sortable) return;
    $$(".pp-list", wrap).forEach((list) => {
      sortables.push(Sortable.create(list, {
        group: "pp", draggable: ".pp-card", filter: ".pp-drop", animation: 190, easing: "cubic-bezier(.2,.8,.2,1)",
        forceFallback: true, fallbackTolerance: 4, delayOnTouchOnly: true, delay: 120,
        ghostClass: "pp-ghost", chosenClass: "pp-chosen", dragClass: "pp-drag",
        onStart: (e) => { dragId = e.item.dataset.id; $$(".pp-col").forEach((c) => c.classList.add("dragging-on")); },
        onMove: (e) => { $$(".pp-col.over").forEach((x) => x.classList.remove("over")); const col = e.to.closest(".pp-col"); if (col) col.classList.add("over"); },
        onEnd: (e) => {
          $$(".pp-col.over, .pp-col.dragging-on").forEach((x) => x.classList.remove("over", "dragging-on"));
          const id = dragId; dragId = null; justDragged = Date.now();
          const col = e.to.closest(".pp-col");
          if (!col || e.from === e.to) return;
          moveStage(id, col.dataset.stage);
        },
      }));
    });
  }

  async function loadPipeline(silent) {
    if (busy) return; busy = true;
    try {
      BOARD = await api("/api/pipeline");
      let saved = null; try { saved = localStorage.getItem("sfPpSide"); } catch (e) {}
      applySide(SIDE || (BOARD.lado === "venda" ? "venda" : BOARD.lado === "ambos" && saved ? saved : "compra"));
      sideToggle();
      if (!(dragId)) renderBoard();
    } catch (e) {
      if (!silent) $("#ppBoard").innerHTML = `<div class="run-error">Não consegui montar o pipeline: ${esc(e.message)}</div>`;
    } finally { busy = false; }
    clearTimeout(refreshT);
    refreshT = setTimeout(() => { if (document.querySelector("#tab-pipeline.active") && $("#dealOv").classList.contains("hidden")) loadPipeline(true); }, 60000);
  }
  window.loadPipeline = loadPipeline;
  document.addEventListener("sf:lado", () => { SIDE = null; });     // trocou o modo em Config: o quadro volta ao lado padrão

  // janela pequena reutilizável (motivo do descarte, relatório). Esc/clique fora = cancelar.
  function modal(inner, onClose) {
    const old = $("#ppModal"); if (old && old.__close) old.__close();
    const w = document.createElement("div");
    w.id = "ppModal"; w.className = "deal-ov show pp-modal"; w.style.placeItems = "center";
    w.innerHTML = inner;
    w.__close = () => { w.remove(); if (onClose) onClose(); };
    w.addEventListener("click", (e) => { if (e.target === w || e.target.closest("[data-x]")) w.__close(); });
    document.body.appendChild(w);
    return w;
  }

  function askDiscard(name, cur) {
    return new Promise((resolve) => {
      let answered = false;
      const reasons = (BOARD && BOARD.reasons) || [], v = SIDE === "venda";
      const w = modal(`<form class="pp-newbox" autocomplete="off">
        <h3>${v ? "Por que o mandato foi encerrado?" : "Por que descartar?"}</h3>
        <p><b>${esc(name)}</b> ${v ? "vai para Encerrado. O motivo fica na pasta do mandato e mostra onde os processos travam." : "vai para Descartado. O motivo entra no relatório para investidores e mostra onde o funil vaza."}</p>
        <div class="pp-reasons">${reasons.map((r) => `<label class="pp-reason"><input type="radio" name="reason" value="${r.id}"${cur && cur.reason === r.id ? " checked" : ""} /><span>${esc(r.label)}</span></label>`).join("")}</div>
        <label class="fld"><span>Comentário <span class="muted">(opcional)</span></span><input name="note" maxlength="300" value="${esc((cur && cur.note) || "")}" placeholder="Ex.: dono pediu 9x EBITDA" /></label>
        <div class="row"><button type="submit" class="cta">${cur ? "Salvar motivo" : v ? "Encerrar" : "Descartar"}</button><button type="button" class="lic-link" data-x>Cancelar</button></div>
        <div class="run-error hidden">Escolha um motivo.</div></form>`, () => { if (!answered) resolve(null); });
      const f = w.querySelector("form");
      f.addEventListener("submit", (e) => {
        e.preventDefault();
        const r = (f.querySelector("input[name=reason]:checked") || {}).value;
        if (!r) { f.querySelector(".run-error").classList.remove("hidden"); return; }
        answered = true; w.remove(); resolve({ reason: r, reason_note: f.note.value.trim() });
      });
      setTimeout(() => { const x = f.querySelector("input[name=reason]:checked") || f.querySelector("input[name=reason]"); if (x) x.focus(); }, 30);
    });
  }

  async function moveStage(id, stage) {
    const d = BOARD && BOARD.deals.find((x) => x.id === id);
    if (!d || d.stage === stage) return;
    let extra = {};
    if (stage === "descartado" || stage === "encerrado") {
      const r = await askDiscard(d.name);
      if (!r) { renderBoard(); return; }
      extra = r;
    }
    const old = d.stage; d.stage = stage; renderBoard();
    try {
      await api("/api/pipeline/event", Object.assign({ ref: id, type: "stage", stage }, extra));
      const lbl = (BOARD.stages.find((s) => s.id === stage) || {}).label || stage;
      toast(`${d.name} → ${lbl}`, "ok");
      loadPipeline(true);
    } catch (e) { d.stage = old; renderBoard(); toast(e.message, "err"); }
  }

  // arrastar e soltar
  document.addEventListener("dragstart", (e) => {
    const c = e.target.closest && e.target.closest(".pp-card"); if (!c) return;
    dragId = c.dataset.id; c.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move"; try { e.dataTransfer.setData("text/plain", dragId); } catch (_) {}
  });
  document.addEventListener("dragend", (e) => {
    const c = e.target.closest && e.target.closest(".pp-card"); if (c) c.classList.remove("dragging");
    $$(".pp-col.over").forEach((x) => x.classList.remove("over")); dragId = null;
  });
  document.addEventListener("dragover", (e) => {
    const col = e.target.closest && e.target.closest(".pp-col"); if (!col || !dragId) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "move";
    if (!col.classList.contains("over")) { $$(".pp-col.over").forEach((x) => x.classList.remove("over")); col.classList.add("over"); }
  });
  document.addEventListener("drop", (e) => {
    const col = e.target.closest && e.target.closest(".pp-col"); if (!col || !dragId) return;
    e.preventDefault(); const id = dragId; dragId = null;
    $$(".pp-col.over").forEach((x) => x.classList.remove("over"));
    moveStage(id, col.dataset.stage);
  });

  // ------------------------------------------------------------ pasta do deal
  function stageBar(d) {
    return `<div class="dl-stages" role="group" aria-label="Etapa do deal">` + BOARD.stages.map((s, i) => {
      const at = BOARD.stages.findIndex((x) => x.id === d.stage);
      const off = (x) => x === "descartado" || x === "encerrado";
      const cls = s.id === d.stage ? "on" : (!off(s.id) && !off(d.stage) && i < at ? "past" : "");
      return `<button type="button" class="dl-st ${cls} ${s.id}" data-dl-stage="${s.id}" aria-pressed="${s.id === d.stage}">${esc(s.label)}</button>`;
    }).join("") + `</div>`;
  }
  const fmtDays = (x) => (x < 1 ? "menos de 1 dia" : Math.round(x) === 1 ? "1 dia" : Math.round(x) + " dias");
  function durBar(d) {
    if (!d.stage_days || !d.stage_days.length) return "";
    return `<div class="dl-durs" title="Tempo que o deal passou em cada etapa">${d.stage_days.map((s) =>
      `<span class="dl-dur${s.current ? " on" : ""}"><b>${esc(s.label)}</b>${esc(fmtDays(s.days))}</span>`).join(`<i aria-hidden="true">›</i>`)}
      ${d.stale ? `<span class="dl-stalebadge">${icon("clock", 13)} parado há ${d.idle_days} dias</span>` : ""}</div>`;
  }
  // linha do tempo do deal (Frappe Gantt, static/vendor): uma barra por passagem em cada etapa (Triagem → … → LOI)
  function ganttBlock(d) {
    if (!window.Gantt || !d.timeline || !d.timeline.length) return "";
    return `<div class="dl-gantt" id="dlGantt"></div>
      <p class="dl-gantt-dica">Arraste uma barra para mudar as datas da etapa ou puxe as pontas para mudar quanto tempo ela durou.</p>`;
  }
  function drawGantt(d) {
    const el = $("#dlGantt"); if (!el || !window.Gantt) return;
    const day = 864e5, iso = (t) => { const x = new Date(t); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };
    // passagem de menos de 1 hora por uma etapa (arrastou e voltou, clique errado) não vira linha no gráfico;
    // depois disso, passagens seguidas pela mesma etapa viram uma só
    // Cada barra guarda a chave da passagem que a abre (para salvar a data nova) e as passagens que ela engoliu:
    // as curtas logo antes dela ("antes") acompanham o início; as que voltaram à mesma etapa ("dentro") ficam dentro dela.
    const tl = [];
    let soltas = [];
    d.timeline.forEach((s) => {
      if (!s.current && Date.parse(s.end) - Date.parse(s.start) < 36e5) { if (s.key) soltas.push({ key: s.key, start: s.start }); return; }
      const last = tl[tl.length - 1];
      if (last && last.stage === s.stage) {
        tl[tl.length - 1] = { ...last, end: s.end, current: s.current, ajustada: last.ajustada || s.ajustada,
          dentro: [...last.dentro, ...soltas, ...(s.key ? [{ key: s.key, start: s.start }] : [])] };
      } else tl.push({ ...s, antes: soltas, dentro: [] });
      soltas = [];
    });
    if (!tl.length) tl.push({ ...d.timeline[d.timeline.length - 1], antes: [], dentro: [] });
    const tasks = tl.map((s, i) => {
      const a = Date.parse(s.start), b = Math.max(Date.parse(s.end), a + day);      // etapa de poucas horas: ao menos 1 dia na tela
      return { id: "g" + i, name: s.label, start: iso(a), end: iso(b), progress: 0,
        custom_class: "g-" + s.stage + (s.current ? "-now" : ""), _s: s };      // uma classe só (o Gantt usa classList.add)
    });
    // Arrastou ou esticou uma barra: a etapa começa no novo início e a seguinte começa no novo fim (uma termina quando a outra
    // começa). Salva como evento "datas"; o histórico original fica. Mudança que inverte a ordem das etapas volta atrás.
    const mudarDatas = (task, ini, fim) => {
      const i = +String(task.id).slice(1), bar = tl[i], prox = tl[i + 1], hoje = iso(Date.now());
      const novoIni = iso(ini), novoFim = iso(fim), mudou = {};
      const pos = (k, v) => { if (k) mudou[k] = v; };
      const desfaz = (msg) => { if (msg) toast(msg, "err"); setTimeout(() => drawGantt(d), 0); };
      if (novoIni !== tasks[i].start) { pos(bar.key, novoIni); bar.antes.forEach((x) => pos(x.key, novoIni)); }
      if (novoFim !== tasks[i].end) {
        if (!prox) { if (novoIni === tasks[i].start) return desfaz("A etapa atual vai até hoje. Mude o início dela ou as datas das etapas anteriores."); }
        else { pos(prox.key, novoFim); prox.antes.forEach((x) => pos(x.key, novoFim)); }
      }
      const teto = prox ? novoFim : hoje;
      bar.dentro.forEach((x) => { const v = iso(x.start); if (v < novoIni) pos(x.key, novoIni); else if (v > teto) pos(x.key, teto); });
      if (!Object.keys(mudou).length) return desfaz();
      const inicios = tl.map((b) => mudou[b.key] || iso(b.start));
      if (inicios.some((v) => v > hoje)) return desfaz("Uma etapa não pode começar no futuro.");
      if (inicios.some((v, k) => k && v < inicios[k - 1])) return desfaz("As etapas precisam ficar na ordem: uma não pode começar antes da anterior.");
      ev({ type: "datas", starts: mudou }, "Datas do calendário ajustadas");
    };
    // o Gantt avisa a cada dia que a barra anda, ainda com o botão apertado; salvar ali redesenhava o calendário no meio
    // do arrasto (a barra parava no primeiro dia). Guarda a última posição e salva só quando o botão é solto.
    let pendente = null;
    const aoApertar = () => {
      pendente = null;
      document.addEventListener("mouseup", () => setTimeout(() => {      // depois do mouseup do próprio Gantt
        const p = pendente; pendente = null;
        if (p) mudarDatas(...p);
      }, 0), { once: true });
    };
    const span = (Date.parse(tl[tl.length - 1].end) - Date.parse(tl[0].start)) / day;
    const mode = span <= 35 ? "Day" : span <= 150 ? "Week" : "Month";
    // colunas na largura da gaveta: a história inteira do deal aparece sem rolar para o lado.
    // O Gantt põe uma margem de datas antes e depois, então desenha, mede e, se passar da largura, redesenha mais estreito.
    const wrapW = el.clientWidth || 600;
    const cols = Math.ceil(span / ({ Day: 1, Week: 7, Month: 30 })[mode]) + 3;
    // Datas curtas, numa linha só e sem encostar: o padrão do Gantt ("21 ago. - 27", "Novembro") quebra linha e corta nas colunas estreitas.
    const ajustarRotulos = (g, colW) => {
      const inf = [...el.querySelectorAll(".lower-text")], hoje = inf.findIndex((t) => t.classList.contains("current-date-highlight"));
      const dd = (x) => String(x.getDate()).padStart(2, "0");
      const mes = (x) => { const m = x.toLocaleDateString("pt-BR", { month: "short" }).replace(".", ""); return m[0].toUpperCase() + m.slice(1); };
      if (mode !== "Day") inf.forEach((t, i) => { const x = g.dates[i]; if (x) t.textContent = mode === "Week" ? dd(x) : mes(x); });   // o mês já está na linha de cima
      // de quantas em quantas colunas cabe um rótulo; conta a partir de hoje, para o "hoje" nunca sumir
      const passos = { Day: [1, 2, 3, 7], Week: [1, 2, 4], Month: [1, 2, 3, 6, 12] }[mode], cabe = (mode === "Month" ? 30 : 22) / colW;
      const step = passos.find((p) => p >= cabe) || passos[passos.length - 1], base = hoje >= 0 ? hoje : 0;
      inf.forEach((t, i) => { t.style.visibility = Math.abs(i - base) % step ? "hidden" : ""; });
      const caixa = el.getBoundingClientRect(), pill = inf[hoje];
      if (pill) {                                        // o "hoje" fica sobre a linha vertical e mostra o dia de hoje, não o início da semana
        if (mode === "Week") pill.textContent = dd(new Date());
        const linha = el.querySelector(".current-highlight");
        if (linha) pill.style.left = linha.style.left;
      }
      if (!caixa.width) return;                          // gaveta ainda sem tamanho: sem medida, não esconde nada
      const p = pill && pill.getBoundingClientRect();
      inf.forEach((t) => {
        if (t === pill || t.style.visibility === "hidden") return;
        const r = t.getBoundingClientRect();
        if ((p && r.left < p.right + 3 && r.right > p.left - 3) || r.left < caixa.left || r.right > caixa.right) t.style.visibility = "hidden";
      });
      // meses e anos: a história cabe inteira na tela, então o cabeçalho "grudado" da rolagem do Gantt só empilhava um mês sobre o outro
      const sup = [...el.querySelectorAll(".upper-text")];
      sup.forEach((t) => t.style.setProperty("left", t.style.left, "important"));
      sup.sort((a, b) => a.offsetLeft - b.offsetLeft).forEach((t, i) => {
        const prox = sup[i + 1];
        if ((prox && t.offsetLeft + t.offsetWidth + 8 > prox.offsetLeft) || t.getBoundingClientRect().right > caixa.right) t.style.display = "none";   // escondido com visibility ainda criaria barra de rolagem
      });
    };
    const draw = (colW) => {
      el.innerHTML = "";
      const g = new Gantt(el, tasks, {
        view_mode: mode, language: "pt", column_width: colW,
        readonly: false, readonly_progress: true, on_date_change: (...a) => { pendente = a; },
        today_button: false, view_mode_select: false, infinite_padding: false, scroll_to: tasks[0].start,
        holidays: {}, bar_height: 24, bar_corner_radius: 6, padding: 14, upper_header_height: 34, lower_header_height: 26,
        popup_on: "hover",
        popup: (p) => {
          const s = p.task._s, a = new Date(s.start), b = new Date(s.end), n = Math.max(0, (b - a) / day);
          p.set_title(s.label + (s.current ? " · etapa atual" : ""));
          p.set_subtitle(`${a.toLocaleDateString("pt-BR")} → ${s.current ? "hoje" : b.toLocaleDateString("pt-BR")}`);
          p.set_details(`${fmtDays(n)} nesta etapa${s.ajustada ? " · data ajustada à mão" : ""}`);
        },
      });
      // ao arrastar, encaixa no dia mais próximo (a biblioteca arredonda sempre para baixo e a barra parecia presa)
      g.get_snap_position = (dx) => { const c = g.config.column_width; return Math.round(dx / c) * c; };
      const sv = el.querySelector("svg.gantt");
      if (sv) sv.addEventListener("mousedown", aoApertar);
      return g;
    };
    try {
      let colW = Math.max(14, Math.min(90, Math.floor(wrapW / cols)));
      let g = draw(colW);
      const svgW = +((el.querySelector("svg.gantt") || {}).getAttribute ? el.querySelector("svg.gantt").getAttribute("width") : 0);
      if (svgW > wrapW) { colW = Math.max(10, Math.floor(colW * wrapW / svgW)); g = draw(colW); }
      ajustarRotulos(g, colW);
    } catch (e) { el.remove(); }
  }
  function discardBox(d) {
    if (d.stage !== "descartado" && d.stage !== "encerrado") return "";
    const x = d.discard || {}, w = d.stage === "encerrado" ? "Encerrado" : "Descartada";
    return `<div class="dl-discard">${icon("x", 14)}<span>${x.label ? `${w} por <b>${esc(x.label)}</b>` : `${w} <b>sem motivo informado</b>`}${x.note ? ` · ${esc(x.note)}` : ""}${x.by ? ` <small>· ${esc(x.by)}</small>` : ""}</span>
      <button type="button" class="lic-link" data-dl-reason>${x.label ? "alterar" : "informar motivo"}</button></div>`;
  }
  function originRow(d) {
    const ors = (BOARD && BOARD.origens) || [];
    // sugestões: quem já apareceu nos deals + as boutiques do módulo Brokers (no buy-side)
    const doModulo = sideOf(d) === "venda" ? [] : ((BOARD && BOARD.broker_nomes) || []);
    const brokers = Array.from(new Set([...((BOARD && BOARD.deals) || []).map((x) => x.broker).filter(Boolean), ...doModulo]))
      .sort((a, b) => a.localeCompare(b, "pt-BR"));
    return `<div class="dl-owner dl-origin"><label for="dlOrigem">Origem</label>
      <select id="dlOrigem"><option value="">Não informada</option>${ors.map((o) => `<option value="${o.id}"${d.origem === o.id ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>
      <input id="dlBroker" list="dlBrokers" value="${esc(d.broker || "")}" placeholder="${sideOf(d) === "venda" ? "Quem indicou o cliente" : d.origem === "indicacao" ? "Quem indicou" : "Nome do broker / assessor"}" autocomplete="off" />
      <datalist id="dlBrokers">${brokers.map((b) => `<option value="${esc(b)}"></option>`).join("")}</datalist></div>`;
  }
  function kpis(d) {
    const f = d.fin || {}, out = [];
    if (d.sc_file && window.decisaoHtml) {                 // a última Análise: decidir e revisar daqui
      out.push(["Decisão", window.decisaoHtml({ file: d.sc_file, decisao: d.decisao })
        + `<button type="button" class="dl-rev" data-revisar="${esc(d.sc_file)}" title="Por que a IA marcou cada critério; ajuste com o motivo">${icon("clipboardCheck", 13)} Revisar</button>`]);
    } else if (d.verdict) out.push(["Decisão", verdictPill(d.verdict, d.decisao)]);
    if (d.risco) out.push(["Raio-X Jurídico", riskPill(d.risco)]);
    if (f.receita) out.push(["Receita", esc(money(f.receita))]);
    if (f.ebitda) out.push(["EBITDA", esc(money(f.ebitda))]);
    if (f.margem) out.push(["Margem EBITDA", esc(String(f.margem).replace(".", ",")) + "%"]);
    if (f.ev5x) out.push([`EV a ${esc(f.ev_mult_txt || (BOARD && BOARD.ev_mult_txt) || "5x")} EBITDA`, esc(money(f.ev5x))]);
    return out.length ? `<div class="dl-kpis">${out.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join("")}</div>` : "";
  }
  function mandateBlock(d) {
    if (sideOf(d) !== "venda") return "";
    const m = d.mandato || {}, num = (v) => (v == null ? "" : String(v)), brl = (v) => (v ? Number(v).toLocaleString("pt-BR") : "");
    return `<section class="dl-sec dl-mand"><h3>${icon("briefcase", 15)} Mandato</h3><div class="dl-mand-g">
      <label class="fld">Valor de referência do cliente (R$)<input data-dl-field="valor_ref" inputmode="decimal" value="${esc(brl(m.valor_ref))}" placeholder="Ex.: 40.000.000 ou 40 mi" /></label>
      <label class="fld">Data do mandato<input type="date" data-dl-field="mandato_data" value="${esc(m.mandato_data || "")}" /></label>
      <label class="fld">Retainer mensal (R$)<input data-dl-field="retainer" inputmode="decimal" value="${esc(brl(m.retainer))}" placeholder="Opcional, ex.: 25 mil" /></label>
      <label class="fld">Success fee (%)<input data-dl-field="success_fee" inputmode="decimal" value="${esc(num(m.success_fee).replace(".", ","))}" placeholder="Ex.: 3" /></label>
      <label class="fld">Previsão de closing<input type="month" data-dl-field="previsao_closing" value="${esc(m.previsao_closing || "")}" title="Mês em que você espera fechar a venda (entra na previsão de honorários)" /></label></div>
      ${m.fee_estimado ? `<div class="dl-fee">${icon("spark", 13)} Success fee estimado: <b>${esc(money(m.fee_estimado))}</b> <span>${m.melhor_oferta ? "sobre a melhor oferta" : "sobre o valor de referência"}</span></div>` : ""}
      <div class="dl-mand-a"><button type="button" class="cta small ghost" data-dl-client>${icon("file", 14)} Relatório ao cliente</button>
        <span class="muted">PDF do processo para o dono da empresa, sem custo de IA</span></div></section>`;
  }
  function buyersBlock(d) {
    if (sideOf(d) !== "venda") return "";
    const st = (BOARD && BOARD.buyer_status) || [], tp = (BOARD && BOARD.buyer_tipos) || [], c = d.buyer_counts || {};
    const tl = Object.fromEntries(tp.map((x) => [x.id, x.label]));
    const rows = (d.buyers || []).map((b) => `<tr class="dl-by-r${b.status === "desistiu" || b.status === "descartado" ? " off" : ""}">
        <td><b>${esc(b.name)}</b><small>${esc(tl[b.tipo] || "")}${b.score != null ? ` · nota ${b.score}` : ""}</small>${b.motivo ? `<small class="muted">${esc(b.motivo)}</small>` : ""}${b.parado ? `<small class="dl-by-late">${icon("clock", 11)} sem retorno há ${b.dias} dias</small>` : ""}</td>
        <td><select data-dl-buyer="${esc(b.id)}" data-k="status">${st.map((s) => `<option value="${s.id}"${s.id === b.status ? " selected" : ""}>${esc(s.label)}</option>`).join("")}</select></td>
        <td><input data-dl-buyer="${esc(b.id)}" data-k="valor" inputmode="decimal" value="${esc(b.valor ? Number(b.valor).toLocaleString("pt-BR") : "")}" placeholder="Oferta (R$)" title="Ex.: 36.000.000 ou 36 mi" /></td>
        <td><input data-dl-buyer="${esc(b.id)}" data-k="nota" value="${esc(b.nota || "")}" placeholder="Próximo passo, contato…" maxlength="400" /></td>
        <td><button type="button" class="dl-del" title="Tirar da lista" data-dl-buyer-del="${esc(b.id)}">${icon("x", 13)}</button></td></tr>`).join("");
    return `<section class="dl-sec dl-buyers"><h3>${icon("target", 15)} Compradores</h3>
      <div class="dl-by-k"><span><b>${c.total || 0}</b> na lista</span><span><b>${c.abordados || 0}</b> abordados</span><span><b>${c.nda || 0}</b> NDAs</span><span><b>${c.ofertas || 0}</b> ofertas</span><span><b>${c.vinculantes || 0}</b> vinculantes</span>${c.parados ? `<span class="dl-by-latek"><b>${c.parados}</b> sem retorno há ${(BOARD && BOARD.followup_dias) || 7}+ dias</span>` : ""}</div>
      ${rows ? `<div class="dl-by-wrap"><table class="dl-by"><thead><tr><th>Comprador</th><th>Status</th><th>Oferta</th><th>Notas</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>`
        : `<div class="dl-empty">Nenhum comprador ainda. Monte a lista em Compradores (estratégicos, consolidadores e fundos) e leve para este mandato, ou adicione um a um.</div>`}
      <form class="dl-add dl-by-add" data-dl-form="buyer"><input type="text" name="text" maxlength="120" placeholder="Nome do comprador" autocomplete="off" />
        <select name="tipo">${tp.map((x) => `<option value="${x.id}">${esc(x.label)}</option>`).join("")}</select>
        <button type="submit" class="cta small">Adicionar</button>
        <button type="button" class="cta small ghost" data-dl-go="buyers">${icon("target", 14)} Montar a lista</button></form></section>`;
  }
  // ofertas lado a lado: estrutura (à vista, earn-out, parcelas, retenção), valor ajustado ao risco e o líquido ao vendedor
  function offersBlock(d) {
    if (sideOf(d) !== "venda") return "";
    const of = d.ofertas || [], m = d.mandato || {}, trib = (BOARD && BOARD.tributacao) || [];
    const pr = m.premissas || { taxa_desconto: 15, ipca_aa: 4.5, cdi_aa: 13.65, fonte: {} };
    const pct = (x) => (x == null ? "" : Number(x).toLocaleString("pt-BR", { maximumFractionDigits: 2 }) + "%");
    // premissa do mandato: o campo mostra o valor só quando o mandato definiu; senão, o valor usado vem como exemplo
    const premInput = (k, lbl) => {
      const proprio = (pr.fonte || {})[k] === "definido no mandato";
      return `<label class="fld" title="${esc(proprio ? "Definido neste mandato" : "Usando " + pct(pr[k]) + " · " + ((pr.fonte || {})[k] || "padrão"))}">${lbl}
        <input data-dl-field="${k}" inputmode="decimal" value="${proprio ? esc(String(pr[k]).replace(".", ",")) : ""}" placeholder="${esc(pct(pr[k]))} ${(pr.fonte || {})[k] && (pr.fonte || {})[k] !== "padrão" ? "(Banco Central)" : "(padrão)"}" /></label>`;
    };
    const IDX = { ipca: "IPCA", cdi: "CDI", pre: "prefixado" };
    const corrTxt = (ix, tx) => (!ix || ix === "sem" ? "" : ix === "pre" ? `prefixado ${pct(tx || 0)}` : `${IDX[ix]}${tx && +tx ? " + " + pct(tx) : ""}`);
    const metTxt = (k) => (((BOARD && BOARD.earnout_metricas) || []).find((x) => x.id === k) || {}).label || "";
    // uma casa decimal sempre: ofertas próximas não podem parecer iguais por arredondamento
    const brl = (v) => {
      if (!v && v !== 0) return "—";
      const a = Math.abs(v), f = (x, u) => "R$ " + x.toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + " " + u;
      return esc(a >= 1e9 ? f(v / 1e9, "bi") : a >= 1e6 ? f(v / 1e6, "mi") : a >= 1e3 ? "R$ " + Math.round(v / 1e3) + " mil" : "R$ " + Math.round(v));
    };
    const inputs = `<div class="dl-of-in">
        <label class="fld">Dívida líquida da empresa (R$)<input data-dl-field="divida_liquida" inputmode="decimal" value="${m.divida_liquida != null ? esc((m.divida_liquida < 0 ? "-" : "") + Math.abs(m.divida_liquida).toLocaleString("pt-BR")) : ""}" placeholder="Ex.: 5 mi (negativo se for caixa)" /></label>
        <label class="fld">Custo das quotas dos sócios (R$)<input data-dl-field="custo_base" inputmode="decimal" value="${m.custo_base ? esc(Number(m.custo_base).toLocaleString("pt-BR")) : ""}" placeholder="Base do ganho de capital" /></label>
        <label class="fld">Tributação da venda<select data-dl-field="tributacao">${trib.map((x) => `<option value="${x.id}"${x.id === (m.tributacao || "pf") ? " selected" : ""}>${esc(x.label)}</option>`).join("")}</select></label></div>
      <div class="dl-of-in">${premInput("taxa_desconto", "Taxa de desconto (% a.a.)")}${premInput("ipca_aa", "IPCA projetado (% a.a.)")}${premInput("cdi_aa", "CDI projetado (% a.a.)")}</div>`;
    if (!of.length) return `<section class="dl-sec dl-offers"><h3>${icon("chart", 15)} Ofertas</h3>
      <div class="dl-empty">Quando um comprador fizer oferta (status "Oferta indicativa" ou "Oferta vinculante" com o valor), ela aparece aqui lado a lado: à vista, earn-out, parcelas, retenção, valor ajustado ao risco e quanto sobra para o vendedor.</div>${inputs}</section>`;
    const row = (lbl, f, cls = "") => `<tr class="${cls}"><th>${lbl}</th>${of.map((o) => `<td>${f(o)}</td>`).join("")}</tr>`;
    return `<section class="dl-sec dl-offers"><h3>${icon("chart", 15)} Ofertas <span class="muted">· ${of.length} lado a lado</span></h3>
      <div class="dl-of-wrap"><table class="dl-of">
        <thead><tr><th></th>${of.map((o) => `<th>${o.melhor ? `<span class="dl-of-best">melhor</span>` : ""}<b>${esc(o.name)}</b><small>${o.status === "bo" ? "Vinculante" : "Indicativa"}</small>
          <button type="button" class="lic-link" data-dl-offer="${esc(o.bid)}">estrutura</button></th>`).join("")}</tr></thead>
        <tbody>
          ${row("Valor oferecido", (o) => `<b>${brl(o.valor)}</b>`)}
          ${row("À vista", (o) => brl(o.avista))}
          ${of.some((o) => o.base_preco === "equity") ? row("Base do preço", (o) => (o.base_preco === "equity" ? "Equity value" : "Enterprise value")) : ""}
          ${row("Parcelado", (o) => (o.parcelado ? brl(o.parcelado) + `<small>${[o.parcelas_n > 1 ? `${esc(o.parcelas_n)} parcelas` : "", o.prazo_parcelado ? `até ${esc(o.prazo_parcelado)} meses` : "", corrTxt(o.parc_indice, o.parc_taxa)].filter(Boolean).join(" · ")}</small>` : "—"))}
          ${row("Earn-out (metas)", (o) => (o.earnout ? brl(o.earnout) + `<small>${[metTxt(o.earnout_metrica), o.earnout_prazo ? `em ${esc(o.earnout_prazo)} meses` : "", `${o.earnout_prob}% de chance`, corrTxt(o.eo_indice, o.eo_taxa)].filter(Boolean).join(" · ")}</small>` : "—"))}
          ${row("Retido em garantia", (o) => (o.retido ? brl(o.retido) + `<small>${[`${esc(o.retencao_pct)}%`, o.retencao_prazo ? `liberado em ${esc(o.retencao_prazo)} meses` : "", corrTxt(o.ret_indice, o.ret_taxa)].filter(Boolean).join(" · ")}</small>` : "—"))}
          ${of.some((o) => o.rollover) ? row("Reinvestido (rollover)", (o) => (o.rollover ? brl(o.rollover) + `<small>${esc(o.rollover_pct)}% em participação</small>` : "—")) : ""}
          ${row("Recebido no closing", (o) => brl(o.no_closing))}
          ${of.some((o) => o.parcelado || o.earnout || (o.retido && o.retencao_prazo)) ? row("Pago depois, em valor de hoje", (o) => {
            const hoje = (o.vp_parcelado || 0) + (o.vp_earnout || 0) + (o.retencao_prazo ? o.vp_retido || 0 : 0);
            return hoje ? brl(hoje) : "—";
          }) : ""}
          ${row("Valor ajustado ao risco", (o) => `<b>${brl(o.ajustado)}</b>`, "hl")}
          ${row("Success fee", (o) => (o.fee ? "− " + brl(o.fee) : "—"))}
          ${row("Imposto estimado", (o) => (o.imposto ? "− " + brl(o.imposto) : "—"))}
          ${row("Líquido ao vendedor", (o) => `<b>${brl(o.liquido)}</b>`, "hl")}
          ${row("Exclusividade", (o) => (o.exclusividade ? esc(o.exclusividade) + " dias" : "—"))}
          ${of.some((o) => o.capital_giro) ? row("Ajuste de capital de giro", (o) => (o.capital_giro === "sim" ? "Sim" : o.capital_giro === "nao" ? "Não" : "—")) : ""}
          ${of.some((o) => o.condicoes) ? row("Condições", (o) => (o.condicoes ? `<small>${esc(o.condicoes)}</small>` : "—")) : ""}
        </tbody></table></div>
      ${inputs}
      <p class="dl-of-note">Valor ajustado = o que entra no closing + o valor de hoje do que é pago depois: parcelas, retenção e earn-out (este pela chance de ser pago), cada um corrigido pelo seu índice e descontado a ${pct(pr.taxa_desconto)} ao ano. Líquido = ajustado − dívida líquida (quando o preço é enterprise value) − success fee − imposto sobre o ganho de capital. Estimativa para comparar ofertas; confirme a tributação com o contador do cliente.</p></section>`;
  }
  function offerDialog(bid) {
    const b = ((CUR && CUR.buyers) || []).find((x) => x.id === bid); if (!b) return;
    const brl = (v) => (v ? Number(v).toLocaleString("pt-BR") : "");
    const idx = (BOARD && BOARD.oferta_indices) || [], mets = (BOARD && BOARD.earnout_metricas) || [], bases = (BOARD && BOARD.bases_preco) || [];
    const opts = (lista, cur, vazio) => (vazio ? `<option value="">${esc(vazio)}</option>` : "") +
      lista.map((x) => `<option value="${x.id}"${x.id === (cur || "") ? " selected" : ""}>${esc(x.label)}</option>`).join("");
    const v = (k) => esc(b[k] == null ? "" : b[k]);
    // correção: o índice e a taxa ficam lado a lado; a taxa muda de nome conforme o índice (IPCA careca = IPCA + 0%)
    const corr = (pre) => `<label class="fld">Correção<select name="${pre}_indice" data-of-idx="${pre}">${opts(idx, b[pre + "_indice"] || "sem")}</select></label>
      <label class="fld" data-of-taxa="${pre}"><span>Taxa (% a.a.)</span><input name="${pre}_taxa" inputmode="decimal" value="${v(pre + "_taxa")}" placeholder="Ex.: 4" /></label>`;
    const w = modal(`<form class="pp-newbox pp-rep pp-oferta" autocomplete="off">
      <h3>Estrutura da oferta</h3><p><b>${esc(b.name)}</b> · ${esc(money(+b.valor) || "")}</p>
      <label class="fld">Base do preço<select name="base_preco">${opts(bases, b.base_preco || "ev")}</select></label>
      <fieldset><legend>Parcelas <small>pagas depois, sem metas</small></legend>
        <div class="three"><label class="fld">Valor (R$)<input name="parcelado" inputmode="decimal" value="${brl(b.parcelado)}" placeholder="Ex.: 10.000.000" /></label>
          <label class="fld">Nº de parcelas<input name="parcelas_n" inputmode="numeric" value="${v("parcelas_n")}" placeholder="1" /></label>
          <label class="fld">Última em (meses)<input name="prazo_parcelado" inputmode="numeric" value="${v("prazo_parcelado")}" placeholder="Ex.: 24" /></label></div>
        <div class="two">${corr("parc")}</div></fieldset>
      <fieldset><legend>Earn-out <small>depende de metas</small></legend>
        <div class="three"><label class="fld">Valor (R$)<input name="earnout" inputmode="decimal" value="${brl(b.earnout)}" placeholder="Ex.: 8.000.000" /></label>
          <label class="fld">Pago em (meses)<input name="earnout_prazo" inputmode="numeric" value="${v("earnout_prazo")}" placeholder="Ex.: 24" /></label>
          <label class="fld">Chance de pagar (%)<input name="earnout_prob" inputmode="decimal" value="${v("earnout_prob")}" placeholder="50" /></label></div>
        <div class="three"><label class="fld">Meta<select name="earnout_metrica">${opts(mets, b.earnout_metrica, "Não informada")}</select></label>${corr("eo")}</div></fieldset>
      <fieldset><legend>Retenção em garantia <small>escrow ou holdback</small></legend>
        <div class="three"><label class="fld">Retido (% do valor)<input name="retencao_pct" inputmode="decimal" value="${v("retencao_pct")}" placeholder="Ex.: 10" /></label>
          <label class="fld">Liberada em (meses)<input name="retencao_prazo" inputmode="numeric" value="${v("retencao_prazo")}" placeholder="Ex.: 18" /></label>
          <span></span></div>
        <div class="two">${corr("ret")}</div></fieldset>
      <fieldset><legend>Outras condições</legend>
        <div class="three"><label class="fld">Rollover (% reinvestido)<input name="rollover_pct" inputmode="decimal" value="${v("rollover_pct")}" placeholder="Ex.: 20" /></label>
          <label class="fld">Ajuste de capital de giro<select name="capital_giro">${opts([{ id: "sim", label: "Sim" }, { id: "nao", label: "Não" }], b.capital_giro, "Não informado")}</select></label>
          <label class="fld">Exclusividade (dias)<input name="exclusividade" inputmode="numeric" value="${v("exclusividade")}" placeholder="Ex.: 60" /></label></div>
        <label class="fld">Condições <span class="muted">(opcional)</span><input name="condicoes" maxlength="300" value="${v("condicoes")}" placeholder="Ex.: sócia fica 2 anos; sujeito a due diligence" /></label></fieldset>
      <div class="row"><button type="submit" class="cta">Salvar</button><button type="button" class="lic-link" data-x>Cancelar</button></div>
      <div class="run-error hidden"></div></form>`);
    const f = w.querySelector("form");
    const NOME = { sem: "Sem correção", ipca: "IPCA + (% a.a.)", cdi: "CDI + (% a.a.)", pre: "Taxa prefixada (% a.a.)" };
    const pintar = () => $$("[data-of-idx]", f).forEach((sel) => {
      const lab = f.querySelector(`[data-of-taxa="${sel.dataset.ofIdx}"]`), sem = sel.value === "sem";
      lab.querySelector("span").textContent = NOME[sel.value] || "Taxa (% a.a.)";
      lab.querySelector("input").disabled = sem;
      lab.querySelector("input").placeholder = sel.value === "pre" ? "Ex.: 12" : sel.value === "ipca" ? "0 = IPCA careca" : "Ex.: 2";
    });
    f.addEventListener("change", (e) => { if (e.target.matches("[data-of-idx]")) pintar(); });
    pintar();
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const p = { type: "buyer", bid };
      ["earnout", "parcelado", "prazo_parcelado", "parcelas_n", "parc_indice", "parc_taxa", "earnout_prazo", "earnout_prob",
        "earnout_metrica", "eo_indice", "eo_taxa", "retencao_pct", "retencao_prazo", "ret_indice", "ret_taxa", "rollover_pct",
        "capital_giro", "base_preco", "exclusividade", "condicoes"].forEach((k) => (p[k] = f[k].disabled ? "" : f[k].value.trim().replace(",", ".")));
      ["earnout", "parcelado", "condicoes"].forEach((k) => (p[k] = f[k].value.trim()));
      try { w.__close(); await ev(p, "Oferta atualizada"); }
      catch (e2) { const er = w.querySelector(".run-error"); er.textContent = e2.message; er.classList.remove("hidden"); }
    });
  }
  // checklist do data room: o que o comprador vai pedir, com o que já chegou do cliente
  function docsBlock(d) {
    if (sideOf(d) !== "venda") return "";
    const docs = d.docs || [], c = d.doc_counts || {}, st = (BOARD && BOARD.doc_status) || [], areas = (BOARD && BOARD.doc_areas) || [];
    const pct = c.total ? Math.round(100 * c.recebidos / c.total) : 0;
    const groups = {};
    docs.forEach((x) => (groups[x.area] = groups[x.area] || []).push(x));
    const hasDiag = (d.files || []).some((f) => f.kind === "diagnostico");
    return `<section class="dl-sec dl-docs"><h3>${icon("folder", 15)} Data room ${c.total ? `<span class="muted">· ${c.recebidos} de ${c.total} recebidos</span>` : ""}</h3>
      ${c.total ? `<div class="dl-doc-bar" title="${pct}% recebido"><i style="width:${pct}%"></i></div>` : ""}
      ${docs.length ? Object.entries(groups).map(([area, xs]) => `<div class="dl-doc-g"><div class="dl-doc-a">${esc(area)}</div>
          ${xs.map((x) => `<div class="dl-doc ${x.status}"><span>${esc(x.text)}</span>
            <select data-dl-doc="${esc(x.id)}" aria-label="Status">${st.map((s) => `<option value="${s.id}"${s.id === x.status ? " selected" : ""}>${esc(s.label)}</option>`).join("")}</select>
            <button type="button" class="dl-del" title="Tirar da lista" data-dl-doc-del="${esc(x.id)}">${icon("x", 13)}</button></div>`).join("")}</div>`).join("")
        : `<div class="dl-empty">Monte a lista do que os compradores vão pedir e acompanhe o que o cliente já mandou. Os pendentes entram no Relatório ao cliente.</div>`}
      <form class="dl-add dl-doc-add" data-dl-form="doc"><input type="text" name="text" maxlength="200" placeholder="Documento" autocomplete="off" />
        <select name="area">${areas.map((a) => `<option>${esc(a)}</option>`).join("")}</select>
        <button type="submit" class="cta small">Adicionar</button>
        <button type="button" class="cta small ghost" data-dl-doc-tpl>${icon("spark", 14)} ${docs.length ? "Completar com a lista padrão" : "Usar a lista padrão"}${hasDiag ? " + Diagnóstico" : ""}</button></form></section>`;
  }

  function filesBlock(d) {
    if (!d.files.length) return `<div class="dl-empty">Nenhum relatório ainda. Use os atalhos acima para rodar a primeira análise desta empresa.</div>`;
    const groups = {};
    d.files.forEach((f) => (groups[f.label] = groups[f.label] || []).push(f));
    return Object.entries(groups).map(([label, fs]) => {
      const row = (f, old) => `<div class="dl-file${old ? " old" : ""}">
          <div class="dl-file-t"><b>${esc(old ? f.when : label)}</b><span>${old ? "" : esc(f.when) + " · "}${esc(f.by || "")}${f.kind !== "scorecard" && f.verdict ? " · " + esc(/PASS/i.test(f.verdict) ? "PASS" : "EXPLORE") : ""}${RISK[f.risco] ? " · " + RISK[f.risco][0] : ""}</span></div>
          <div class="dl-file-a">${f.kind === "scorecard" && window.decisaoHtml ? window.decisaoHtml({ file: f.file, decisao: f.decisao })
            + `<button type="button" class="hist-act" title="Revisar o Scorecard: por que cada marcação, ajustes do comitê e decisão" data-revisar="${esc(f.file)}">${icon("clipboardCheck", 15)}</button>` : ""}
            <button type="button" class="cta small ghost" data-open="${esc(f.file)}">${icon("external", 14)} Abrir</button>
            <button type="button" class="hist-act" title="Salvar em Downloads" data-file="${esc(f.file)}">${icon("download", 15)}</button>
            <button type="button" class="hist-act" title="Mover para outra empresa" data-dl-move="${esc(f.file)}">${icon("merge", 15)}</button>
          </div></div>`;
      const older = fs.slice(1);
      return `<div class="dl-fgroup">${row(fs[0], false)}${older.length ? `<details class="dl-older"><summary>${older.length} versão(ões) anterior(es)</summary>${older.map((f) => row(f, true)).join("")}</details>` : ""}</div>`;
    }).join("");
  }
  function tasksBlock(d) {
    const rows = d.tasks.map((t) => {
      const [lbl, cls] = dueTxt(t.due);
      return `<li class="dl-task${t.done ? " done" : ""}">
        <label><input type="checkbox" data-dl-task="${t.id}" ${t.done ? "checked" : ""} /><span>${esc(t.text)}</span></label>
        ${lbl && !t.done ? `<em class="dl-due ${cls}">${lbl}</em>` : ""}
        <small>${esc(t.done ? "feito por " + (t.done_by || "") : t.by)}</small>
        <button type="button" class="dl-del" title="Remover" data-dl-task-del="${t.id}">${icon("x", 13)}</button></li>`;
    }).join("");
    return `<ul class="dl-tasks">${rows || `<li class="dl-empty">Nenhum próximo passo. Ex.: "Ligar para o dono", "Pedir o CIM ao broker".</li>`}</ul>
      <form class="dl-add" data-dl-form="task"><input type="text" name="text" maxlength="300" placeholder="Próximo passo…" autocomplete="off" />
        <input type="date" name="due" title="Prazo (opcional)" /><button type="submit" class="cta small">Adicionar</button></form>`;
  }
  function notesBlock(d) {
    const me = window.__ppMachine || "";
    const rows = d.notes.map((n) => `<li class="dl-note"><div class="dl-note-h"><i class="pp-av">${esc(initials(n.by))}</i><b>${esc(n.by)}</b><span>${esc(ago(n.t))}</span>
        ${n.m === me ? `<button type="button" class="dl-del" title="Apagar nota" data-dl-note-del="${n.id}">${icon("x", 13)}</button>` : ""}</div>
        <p>${esc(n.text).replace(/\n/g, "<br>")}</p></li>`).join("");
    return `<form class="dl-add note" data-dl-form="note"><textarea name="text" rows="2" maxlength="4000" placeholder="Escreva uma nota para a equipe (ligações, impressões, valores combinados…)"></textarea>
        <button type="submit" class="cta small">Salvar nota</button></form>
      <ul class="dl-notes">${rows}</ul>`;
  }
  function activityBlock(d) {
    if (!d.activity.length) return "";
    const rows = d.activity.slice(0, 12).map((a) => `<li><span>${esc(ago(a.t))}</span><b>${esc(a.by || "Alguém")}</b> ${esc(a.what)}</li>`).join("");
    return `<details class="dl-sec dl-activity"><summary>Atividade</summary><ul>${rows}</ul></details>`;
  }

  function renderDeal(d) {
    CUR = d;
    if (sideOf(d) !== SIDE) { applySide(sideOf(d)); sideToggle(); }
    const sell = sideOf(d) === "venda";
    window.__ppMachine = window.__ppMachine || "";
    const loc = [d.cidade, d.uf].filter(Boolean).join("/");
    const people = Array.from(new Set([BOARD && BOARD.me, ...d.activity.map((a) => a.by), d.owner].filter(Boolean)));
    $("#dealPanel").innerHTML = `
      <header class="dl-head">
        <div class="dl-title">
          <div class="dl-eyebrow">${sell ? "Mandato de venda" : "Pasta do deal"}</div>
          <h2 id="dealName">${esc(d.name)}<button type="button" class="dl-edit" title="Renomear" data-dl-rename>${icon("note", 14)}</button></h2>
          <div class="dl-proj">${d.project
            ? `${icon("folder", 13)}<span>${esc(d.project)}</span><button type="button" class="dl-edit" title="Editar o codinome" data-dl-proj>${icon("note", 13)}</button>`
            : `<button type="button" class="dl-addcnpj" data-dl-proj>+ codinome do projeto</button>`}</div>
          <div class="dl-meta">
            ${d.cnpj_fmt ? `<span class="dl-cnpj" title="CNPJ">${esc(d.cnpj_fmt)}</span>` : `<button type="button" class="dl-addcnpj" data-dl-cnpj>+ adicionar CNPJ</button>`}
            ${loc ? `<span>${esc(loc)}</span>` : ""}${d.setor ? `<span>${esc(d.setor)}</span>` : ""}
          </div>
        </div>
        <div class="dl-hacts"><button type="button" class="dl-x dl-x-del" data-dl-delete title="Excluir do quadro" aria-label="Excluir do quadro">${icon("trash", 16)}</button>
          <button type="button" class="dl-x" data-dl-close aria-label="Fechar">${icon("x", 18)}</button></div>
      </header>
      ${stageBar(d)}
      ${durBar(d)}
      ${ganttBlock(d)}
      ${discardBox(d)}
      <div class="dl-owner"><label for="dlOwner">Responsável</label>
        <input id="dlOwner" list="dlPeople" value="${esc(d.owner)}" placeholder="${sell ? "Quem conduz o mandato" : "Quem cuida deste deal"}" autocomplete="off" />
        <datalist id="dlPeople">${people.map((p) => `<option value="${esc(p)}"></option>`).join("")}</datalist>
        ${d.stage_by ? `<span class="dl-since">Em ${esc((BOARD.stages.find((s) => s.id === d.stage) || {}).label || "")} desde ${esc(ago(d.stage_at))} · ${esc(d.stage_by)}</span>` : ""}
      </div>
      ${originRow(d)}
      ${kpis(d)}
      ${mandateBlock(d)}
      <div class="dl-actions">
        <button type="button" class="dl-act" data-dl-go="analyze">${icon("upload", 16)}<span><b>${sell ? "Diagnóstico" : "Nova análise"}</b><small>${sell ? "Como os compradores vão ver" : "Scorecard + PIM do CIM"}</small></span></button>
        <button type="button" class="dl-act" data-dl-go="legal">${icon("shield", 16)}<span><b>Raio-X Jurídico</b><small>${sell ? "Due diligence do vendedor" : "Passivos e riscos"}</small></span></button>
        <button type="button" class="dl-act" data-dl-go="peers">${icon("refresh", 16)}<span><b>Transações</b><small>${sell ? "Valuation para o pitch" : "Múltiplos comparáveis"}</small></span></button>
        <button type="button" class="dl-act" data-dl-go="buyers">${icon("target", 16)}<span><b>Compradores</b><small>${sell ? "Montar a lista do mandato" : "Para quem vender"}</small></span></button>
        ${(() => { const sc = d.files.find((f) => f.kind === "scorecard" && /\.(pdf|pptx|html)$/i.test(f.file));
          return sc ? `<button type="button" class="dl-act" data-qa="${esc(sc.file)}">${icon("table", 16)}<span><b>Gerar Q&amp;A</b><small>${sell ? "Perguntas que os compradores farão" : "Perguntas para a empresa"}</small></span></button>` : ""; })()}
        <button type="button" class="dl-act" data-dl-attach>${icon("file", 16)}<span><b>Anexar relatório</b><small>Ex.: estudo do setor</small></span></button>
      </div>
      <div id="dlPicker" class="dl-picker hidden"></div>
      ${buyersBlock(d)}
      ${offersBlock(d)}
      ${docsBlock(d)}
      <section class="dl-sec"><h3>${icon("check", 15)} Próximos passos</h3>${tasksBlock(d)}</section>
      <section class="dl-sec"><h3>${icon("note", 15)} Notas da equipe</h3>${notesBlock(d)}</section>
      <section class="dl-sec"><h3>${icon("folder", 15)} Relatórios</h3>${filesBlock(d)}</section>
      ${activityBlock(d)}
      <footer class="dl-foot">
        <button type="button" class="lic-link" data-dl-merge>${icon("merge", 14)} Juntar com outra empresa</button>
        <button type="button" class="lic-link" data-dl-hide="${d.hidden ? "0" : "1"}">${icon(d.hidden ? "eye" : "eyeOff", 14)} ${d.hidden ? "Mostrar no quadro" : "Ocultar do quadro"}</button>
        <button type="button" class="lic-link dl-delete" data-dl-delete>${icon("trash", 14)} Excluir</button>
        <button type="button" class="lic-link" data-dl-lado="${sell ? "compra" : "venda"}">${icon("refresh", 14)} ${sell ? "Mudar para deal de compra" : "Mudar para mandato de venda"}</button>
      </footer>`;
    drawGantt(d);
  }

  async function openDeal(q) {
    const ov = $("#dealOv");
    try {
      if (!BOARD) BOARD = await api("/api/pipeline");
      const d = await api("/api/pipeline/deal?" + new URLSearchParams(q.file ? { file: q.file } : { id: q.id }));
      ov.classList.remove("hidden");                         // antes de desenhar: o calendário mede a largura da gaveta
      renderDeal(d);
      document.body.classList.add("dl-open");
      void ov.offsetWidth;                                   // aplica o estado inicial antes de animar a entrada
      ov.classList.add("show");
      $("#dealPanel").scrollTop = 0;
      setTimeout(() => { const x = $("[data-dl-close]"); if (x) x.focus(); }, 60);
    } catch (e) {
      if (!ov.classList.contains("show")) ov.classList.add("hidden");   // a gaveta transparente não pode ficar por cima da tela
      toast(e.message, "err");
    }
  }
  window.openDeal = openDeal;
  // decisão ou ajuste registrado (static/decisao.js, static/revisao.js): a pasta aberta e o quadro mostram na hora
  ["decisao", "ajustes"].forEach((nome) => window.addEventListener(nome, async () => {
    if (CUR && CUR.id) {
      try {
        const p = $("#dealPanel"), top = p ? p.scrollTop : 0;
        renderDeal(await api("/api/pipeline/deal?" + new URLSearchParams({ id: CUR.id })));
        if (p) p.scrollTop = top;
      } catch (e) { /* a pasta fechou ou o deal mudou: o quadro recarrega abaixo */ }
    }
    if (document.querySelector("#tab-pipeline.active")) loadPipeline(true);
  }));
  function closeDeal() {
    const ov = $("#dealOv"); ov.classList.remove("show"); document.body.classList.remove("dl-open");
    setTimeout(() => ov.classList.add("hidden"), 180); CUR = null;
    if (document.querySelector("#tab-pipeline.active")) loadPipeline(true);
  }

  async function ev(payload, okMsg) {
    if (!CUR) return;
    try {
      const d = await api("/api/pipeline/event", Object.assign({ ref: CUR.id }, payload));
      if (d && d.id) renderDeal(d);
      if (okMsg) toast(okMsg, "ok");
      if (BOARD) api("/api/pipeline").then((b) => { BOARD = b; if (document.querySelector("#tab-pipeline.active")) renderBoard(); }).catch(() => {});
      return d;
    } catch (e) { toast(e.message, "err"); }
  }

  function goTool(tab) {
    const d = CUR; if (!d) return;
    const set = (sel, v) => { const el = $(sel); if (el && v != null && v !== "") { el.value = v; el.dispatchEvent(new Event("input", { bubbles: true })); } };
    if ((tab === "legal" || tab === "peers" || tab === "buyers") && !d.cnpj) { toast("Adicione o CNPJ da empresa primeiro (no topo da pasta).", "err"); return; }
    closeDeal();
    if (window.switchTab) window.switchTab(tab);
    setTimeout(() => {
      if (tab === "analyze") { set("#projectName", d.project || d.name); if (window.sfSetAnModo && window.sfLado === "ambos") window.sfSetAnModo(sideOf(d)); }
      if (tab === "legal") { set("#lgCnpj", d.cnpj_fmt); set("#lgName", d.name); }
      if (tab === "buyers" && window.buyersFor) { window.buyersFor(d.cnpj_fmt); return; }
      if (tab === "peers") {
        set("#cnpjInput", d.cnpj_fmt); set("#cnpjName", d.name);
        if (d.fin && d.fin.receita) set("#tgtRevenue", String(Math.round(d.fin.receita)));
        if (d.fin && d.fin.ebitda) set("#tgtEbitda", String(Math.round(d.fin.ebitda)));
      }
      toast("Dados da empresa preenchidos. Confira e rode a análise.", "ok");
    }, 250);
  }

  async function showPicker(mode, file) {
    const box = $("#dlPicker"); if (!box || !CUR) return;
    let items = [];
    if (mode === "attach") {
      const h = await api("/api/history").catch(() => ({ items: [] }));
      const have = new Set(CUR.files.map((f) => f.file));
      items = (h.items || []).filter((i) => !have.has(i.file) && /\.(pdf|pptx|xlsx)$/i.test(i.file))
        .map((i) => ({ v: i.file, t: i.company || i.file, s: (i.modified || "") + " · " + ({ setor: "Estudo Setorial", transacoes: "Transações", raiox: "Raio-X", prospeccao: "Prospecção", pedeals: "Investidas PE", diagnostico: "Diagnóstico de venda" }[i.kind] || "Scorecard") }));
    } else {
      items = BOARD.deals.filter((x) => x.id !== CUR.id).map((x) => ({ v: x.id, t: x.name, s: [x.cnpj_fmt, x.setor].filter(Boolean).join(" · ") }));
    }
    const title = { attach: "Anexar um relatório a esta empresa", merge: "Juntar com qual empresa? (os relatórios, notas e passos passam a ficar numa pasta só)", move: "Mover este relatório para qual empresa?" }[mode];
    box.innerHTML = `<div class="dl-picker-h"><b>${title}</b><button type="button" class="dl-del" data-dl-picker-close>${icon("x", 14)}</button></div>
      <input type="search" class="dl-picker-q" placeholder="Buscar…" autocomplete="off" />
      <ul>${items.map((i) => `<li><button type="button" data-dl-pick="${esc(i.v)}" data-mode="${mode}" data-src="${esc(file || "")}"><b>${esc(i.t)}</b><span>${esc(i.s)}</span></button></li>`).join("") || `<li class="dl-empty">Nada para escolher.</li>`}</ul>`;
    box.classList.remove("hidden");
    const q = box.querySelector(".dl-picker-q"); q.focus();
    q.addEventListener("input", () => {
      const t = q.value.toLowerCase();
      box.querySelectorAll("li").forEach((li) => { li.style.display = li.textContent.toLowerCase().includes(t) ? "" : "none"; });
    });
  }

  async function newCompanyDialog() {
    let w = $("#ppNewDlg");
    if (w) w.remove();
    w = document.createElement("div"); w.id = "ppNewDlg"; w.className = "deal-ov show"; w.style.placeItems = "center";
    w.innerHTML = `<form class="pp-newbox" autocomplete="off">
      <h3>${SIDE === "venda" ? "Novo mandato de venda" : "Adicionar empresa ao pipeline"}</h3>
      <p>${SIDE === "venda" ? "A empresa do cliente que vai ser vendida. " : ""}Com o CNPJ, o MergeDesk completa nome, cidade e setor pela Receita Federal.</p>
      <label class="fld">CNPJ<input name="cnpj" inputmode="numeric" placeholder="00.000.000/0001-00" /></label>
      <div class="pp-newprev muted"></div>
      <label class="fld"><span>Nome da empresa <span class="muted">(opcional com CNPJ)</span></span><input name="name" placeholder="Ex.: Padrão Indústria" /></label>
      <div class="fld"><label for="ppNewProj">Nome do projeto <span class="muted">(codinome, opcional)</span></label>
        <div class="pp-projrow"><input id="ppNewProj" name="projeto" placeholder="Ex.: Projeto Nexus" spellcheck="false" />
          <button type="button" class="cta small ghost" data-codename>${icon("spark", 13)} Sugerir</button></div></div>
      <div class="two">
        <label class="fld">Etapa<select name="stage">${BOARD.stages.filter((s) => s.id !== OFF()).map((s) => `<option value="${s.id}">${esc(s.label)}</option>`).join("")}</select></label>
        <label class="fld">Origem<select name="origem"><option value="">Não informada</option>${(BOARD.origens || []).map((o) => `<option value="${o.id}">${esc(o.label)}</option>`).join("")}</select></label>
      </div>
      ${SIDE === "venda" ? `<div class="two"><label class="fld"><span>Valor de referência <span class="muted">(opcional)</span></span><input name="valor_ref" inputmode="decimal" placeholder="Ex.: 40 mi" /></label>
        <label class="fld"><span>Success fee (%) <span class="muted">(opcional)</span></span><input name="success_fee" inputmode="decimal" placeholder="Ex.: 3" /></label></div>` : ""}
      <label class="fld"><span>${SIDE === "venda" ? "Quem indicou o cliente" : "Broker ou quem indicou"} <span class="muted">(opcional)</span></span><input name="broker" list="ppBrokersNew" placeholder="${SIDE === "venda" ? "Ex.: contador, banco, outro cliente" : "Ex.: Nome da boutique de M&amp;A"}" />
        <datalist id="ppBrokersNew">${Array.from(new Set(BOARD.deals.map((x) => x.broker).filter(Boolean))).sort().map((b) => `<option value="${esc(b)}"></option>`).join("")}</datalist></label>
      <div class="row"><button type="submit" class="cta">Adicionar</button><button type="button" class="lic-link" data-x>Cancelar</button></div>
      <div class="run-error hidden"></div></form>`;
    document.body.appendChild(w);
    const f = w.querySelector("form"), err = w.querySelector(".run-error"), prev = w.querySelector(".pp-newprev");
    const close = () => w.remove();
    w.addEventListener("click", (e) => { if (e.target === w || e.target.closest("[data-x]")) close(); });
    f.cnpj.focus();
    w.querySelector("[data-codename]").addEventListener("click", () => {
      if (!window.sfCodename) return;
      f.projeto.value = window.sfCodename(f.projeto.value, BOARD.deals.map((x) => x.project));
      f.projeto.focus();
    });
    f.cnpj.addEventListener("input", async () => {
      const c = f.cnpj.value.replace(/\D/g, ""); prev.textContent = "";
      if (c.length !== 14) return;
      prev.innerHTML = `<span class="radar sm"></span> Consultando a Receita…`;
      try {
        const r = await api("/api/cnpj/" + c);
        prev.textContent = [r.nome_fantasia || r.razao_social, [r.municipio, r.uf].filter(Boolean).join("/"), r.cnae].filter(Boolean).join(" · ");
        if (!f.name.value) f.name.placeholder = r.nome_fantasia || r.razao_social || f.name.placeholder;
      } catch (e) { prev.textContent = "CNPJ não encontrado na Receita (dá para adicionar mesmo assim)."; }
    });
    f.addEventListener("submit", async (e) => {
      e.preventDefault(); err.classList.add("hidden");
      const btn = f.querySelector("[type=submit]"); btn.disabled = true; btn.textContent = "Adicionando…";
      try {
        const d = await api("/api/pipeline/new", { cnpj: f.cnpj.value, name: f.name.value, stage: f.stage.value,
          origem: f.origem.value, broker: f.broker.value, projeto: f.projeto.value, lado: SIDE,
          valor_ref: f.valor_ref ? f.valor_ref.value : "", success_fee: f.success_fee ? f.success_fee.value : "" });
        close(); await loadPipeline(true); if (d && d.id) openDeal({ id: d.id });
      } catch (e2) { err.textContent = e2.message; err.classList.remove("hidden"); btn.disabled = false; btn.textContent = "Adicionar"; }
    });
  }

  // ------------------------------------------------------------ anexar um relatório a um deal (ex.: Estudo Setorial)
  window.ppAttachFile = async function (file) {
    if (!file) return;
    try { BOARD = await api("/api/pipeline"); } catch (e) { toast(e.message, "err"); return; }
    const deals = BOARD.deals.filter((d) => !d.hidden);
    const label = (id) => (BOARD.stages.find((s) => s.id === id) || {}).label || "";
    const w = modal(`<div class="pp-newbox pp-attach">
      <h3>Anexar à pasta do deal</h3>
      <p>Escolha a empresa do pipeline que vai receber este relatório. Ele aparece na pasta junto com os outros.</p>
      <input type="search" class="dl-picker-q" placeholder="Buscar empresa, codinome ou setor" autocomplete="off" />
      <ul class="pp-attach-list">${deals.map((d) => `<li><button type="button" data-att="${esc(d.id)}" data-nm="${esc(d.name)}">` +
        `<b>${esc(d.name)}</b><span>${esc([d.project, label(d.stage), d.setor].filter(Boolean).join(" · "))}</span></button></li>`).join("")
        || `<li class="dl-empty">Nenhuma empresa no pipeline ainda.</li>`}</ul>
      <div class="row"><button type="button" class="lic-link" data-x>Cancelar</button></div></div>`);
    const q = w.querySelector(".dl-picker-q"); q.focus();
    q.addEventListener("input", () => {
      const t = q.value.toLowerCase();
      w.querySelectorAll(".pp-attach-list li").forEach((li) => { li.style.display = li.textContent.toLowerCase().includes(t) ? "" : "none"; });
    });
    w.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-att]"); if (!b) return;
      b.disabled = true;
      try {
        await api("/api/pipeline/event", { ref: b.dataset.att, type: "link", file });
        w.__close(); toast(`Anexado à pasta de ${b.dataset.nm}`, "ok");
      } catch (err) { b.disabled = false; toast(err.message, "err"); }
    });
  };

  // ------------------------------------------------------------ relatório para investidores
  async function reportDialog() {
    const me = await api("/api/pipeline/me").catch(() => ({}));
    const w = modal(`<form class="pp-newbox pp-rep" autocomplete="off">
      <h3>Relatório do pipeline</h3>
      <p>Um PDF para prestar contas aos investidores: empresas triadas, conversas, NDAs, CIMs e LOIs, funil, teses mais avançadas, motivos de descarte e origem dos deals. Sai só dos dados do app, sem custo de IA.</p>
      <label class="fld">Período<select name="period">
        <option value="trimestre_anterior">Último trimestre fechado</option>
        <option value="trimestre_atual">Trimestre atual (até hoje)</option>
        <option value="30d">Últimos 30 dias</option>
        <option value="ano">Ano até hoje</option>
        <option value="tudo">Desde o início da busca</option>
        <option value="custom">Escolher as datas…</option></select></label>
      <div class="two pp-rep-dates hidden"><label class="fld">De<input type="date" name="start" /></label><label class="fld">Até<input type="date" name="end" /></label></div>
      <label class="fld"><span>Nome do fundo <span class="muted">(capa do PDF)</span></span><input name="fund" maxlength="80" value="${esc(me.fund || "")}" placeholder="Ex.: Atlas Capital" /></label>
      <label class="pp-check"><input type="checkbox" name="anon" /><span>Ocultar os nomes das empresas (viram "Empresa A", "Empresa B"…). Útil quando há NDA.</span></label>
      <div class="row"><button type="submit" class="cta">${icon("file", 15)} Gerar PDF</button><button type="button" class="lic-link" data-x>Cancelar</button></div>
      <div class="run-error hidden"></div></form>`);
    const f = w.querySelector("form"), err = w.querySelector(".run-error");
    f.period.addEventListener("change", () => w.querySelector(".pp-rep-dates").classList.toggle("hidden", f.period.value !== "custom"));
    f.addEventListener("submit", async (e) => {
      e.preventDefault(); err.classList.add("hidden");
      const btn = f.querySelector("[type=submit]"); btn.disabled = true;
      btn.innerHTML = `<span class="radar sm"></span> Gerando o PDF…`;
      try {
        const r = await api("/api/pipeline/report", { period: f.period.value, start: f.start.value, end: f.end.value,
          fund: f.fund.value, anon: f.anon.checked });
        f.innerHTML = `<h3>Relatório pronto</h3><p>${esc(r.label)} · o PDF também fica no Histórico.</p>
          <div class="row"><button type="button" class="cta" data-open="${esc(r.pdf)}">${icon("external", 15)} Abrir o PDF</button>
          <button type="button" class="cta ghost" data-file="${esc(r.pdf)}">${icon("download", 15)} Salvar em Downloads</button>
          <button type="button" class="lic-link" data-x>Fechar</button></div>`;
        fetch("/api/open/" + encodeURIComponent(r.pdf), { method: "POST" }).catch(() => {});
      } catch (e2) {
        err.textContent = e2.message; err.classList.remove("hidden");
        btn.disabled = false; btn.innerHTML = icon("file", 15) + " Gerar PDF";
      }
    });
  }

  // ------------------------------------------------------------ sell-side: previsão de honorários e relatório ao cliente
  async function feesDialog() {
    if (!BOARD) await loadPipeline(true);
    const f = (BOARD && BOARD.fees) || {}, st = Object.fromEntries((BOARD.stages_sell || []).map((s) => [s.id, s.label]));
    const pct = (p) => Math.round(p * 100) + "%";
    const mx = Math.max(1, ...(f.meses || []).map((m) => m.success + m.retainer));
    const bars = (f.meses || []).map((m) => {
      const tot = m.success + m.retainer;
      return `<div class="fee-m" title="${esc(m.label)}: ${esc(money(tot) || "R$ 0")}${m.retainer ? ` (retainers ${esc(money(m.retainer))})` : ""}">
        <div class="fee-col"><i class="fee-r" style="height:${(100 * m.retainer / mx).toFixed(1)}%"></i><i class="fee-s" style="height:${(100 * m.success / mx).toFixed(1)}%"></i></div>
        <b>${tot ? esc(money(tot).replace("R$ ", "")) : "–"}</b><span>${esc(m.label)}</span></div>`;
    }).join("");
    const etapas = (f.por_etapa || []).filter((e) => e.n).map((e) => `<tr><td>${esc(st[e.stage] || e.stage)}</td><td>${e.n}</td>
      <td>${esc(money(e.fee) || "—")}</td><td>${pct(e.prob)}</td><td><b>${esc(money(e.ponderado) || "—")}</b></td></tr>`).join("");
    const mands = (f.mandatos || []).map((r) => `<tr class="fee-row" data-fee-open="${esc(r.id)}" title="Abrir a pasta do mandato"><td><b>${esc(r.project || r.name)}</b>${r.project ? `<small>${esc(r.name)}</small>` : ""}</td>
      <td>${esc(st[r.stage] || r.stage)}</td><td>${r.fee ? esc(money(r.fee)) : '<span class="muted">sem fee</span>'}</td><td>${pct(r.prob)}</td>
      <td><b>${esc(money(r.ponderado) || "—")}</b></td><td>${esc(r.mes.slice(5) + "/" + r.mes.slice(2, 4))}${r.mes_informado ? "" : ' <span class="muted" title="Estimado pela etapa. Informe o mês na pasta do mandato.">est.</span>'}</td></tr>`).join("");
    modal(`<div class="pp-newbox pp-fees">
      <h3>${icon("chart", 17)} Previsão de honorários</h3>
      ${f.n ? `<div class="fee-k">
        <div><span>Success fee em carteira</span><b>${esc(money(f.total) || "R$ 0")}</b><small>${f.n} mandato(s) ativo(s)${f.sem_fee ? ` · ${f.sem_fee} sem fee` : ""}</small></div>
        <div><span>Ponderado pela chance de fechar</span><b>${esc(money(f.ponderado) || "R$ 0")}</b><small>o que é realista esperar</small></div>
        <div><span>Retainers por mês</span><b>${esc(money(f.retainer_mes) || "R$ 0")}</b><small>mandatos assinados</small></div>
        <div><span>Próximos 12 meses</span><b>${esc(money(f.proximos_12m) || "R$ 0")}</b><small>${f.vendidas ? `${f.vendidas} vendida(s): ${esc(money(f.fee_vendidas))} em fees` : "success ponderado + retainers"}</small></div></div>
      <div class="fee-chart">${bars}</div>
      <div class="fee-leg"><span><i class="fee-s"></i>Success fee ponderado</span><span><i class="fee-r"></i>Retainers</span></div>
      <table class="fee-t"><thead><tr><th>Etapa</th><th>Mandatos</th><th>Success fee</th><th>Chance</th><th>Ponderado</th></tr></thead><tbody>${etapas}</tbody></table>
      <table class="fee-t fee-t-m"><thead><tr><th>Mandato</th><th>Etapa</th><th>Fee</th><th>Chance</th><th>Ponderado</th><th>Closing</th></tr></thead><tbody>${mands}</tbody></table>
      <p class="muted fee-note">A chance de fechar segue a etapa (Pitch 5% até Closing 92%). Sem o mês de closing informado na pasta, o app estima pela etapa. O fee usa a melhor oferta ou, sem oferta, o valor de referência do cliente.</p>`
      : `<p>Nenhum mandato ativo com fee ainda. Abra um mandato e preencha o valor de referência e o success fee (%) para ver a previsão.</p>`}
      <div class="row"><button type="button" class="cta ghost" data-x>Fechar</button></div></div>`);
  }

  function clientDialog(d) {
    const w = modal(`<form class="pp-newbox pp-rep" autocomplete="off">
      <h3>Relatório ao cliente</h3>
      <p>Um PDF para o dono da empresa acompanhar o processo de <b>${esc(d.project || d.name)}</b>: onde está, o funil de compradores, o que aconteceu no período e os próximos passos. Notas internas e nomes da equipe não aparecem. Não usa análises do plano.</p>
      <label class="fld">Período<select name="days"><option value="7">Últimos 7 dias</option><option value="15">Últimos 15 dias</option><option value="30">Últimos 30 dias</option></select></label>
      <label class="fld"><span>Mensagem do assessor <span class="muted">(opcional, vai no topo)</span></span><textarea name="comentario" rows="3" maxlength="2000" placeholder="Ex.: Semana boa: dois fundos pediram reunião com a gestão."></textarea></label>
      <label class="pp-check"><input type="checkbox" name="nomes" /><span>Mostrar os nomes dos compradores. Sem marcar, eles aparecem por tipo ("Fundo de PE A", "Comprador estratégico B").</span></label>
      <label class="pp-check"><input type="checkbox" name="proximos" checked /><span>Incluir os próximos passos (tarefas em aberto do mandato).</span></label>
      <div class="row"><button type="submit" class="cta">${icon("file", 15)} Gerar PDF</button><button type="button" class="lic-link" data-x>Cancelar</button></div>
      <div class="run-error hidden"></div></form>`);
    const f = w.querySelector("form"), err = w.querySelector(".run-error");
    f.addEventListener("submit", async (e) => {
      e.preventDefault(); err.classList.add("hidden");
      const btn = f.querySelector("[type=submit]"); btn.disabled = true;
      btn.innerHTML = `<span class="radar sm"></span> Gerando o PDF…`;
      try {
        const r = await api("/api/pipeline/client-report", { ref: d.id, days: +f.days.value, comentario: f.comentario.value,
          nomes: f.nomes.checked, proximos: f.proximos.checked });
        f.innerHTML = `<h3>Relatório pronto</h3><p>${esc(r.label)} · o PDF também fica no Histórico.</p>
          <div class="row"><button type="button" class="cta" data-open="${esc(r.pdf)}">${icon("external", 15)} Abrir o PDF</button>
          <button type="button" class="cta ghost" data-file="${esc(r.pdf)}">${icon("download", 15)} Salvar em Downloads</button>
          <button type="button" class="lic-link" data-x>Fechar</button></div>`;
        fetch("/api/open/" + encodeURIComponent(r.pdf), { method: "POST" }).catch(() => {});
      } catch (e2) {
        err.textContent = e2.message; err.classList.remove("hidden");
        btn.disabled = false; btn.innerHTML = icon("file", 15) + " Gerar PDF";
      }
    });
  }

  // ------------------------------------------------------------ Prospecção → Pipeline
  // Aprovadas da Prospecção: nota de encaixe (com o porquê), sucessão, fundo ou grupo, vendas ao governo (PNCP) e
  // o envio para o pipeline. A nota é estimativa: sinais públicos da Receita e da CVM, ajustados pela Tese do fundo.
  const brlCurto = (v) => (v == null ? "—" : v >= 1e9 ? "R$ " + (v / 1e9).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " bi"
    : v >= 1e6 ? "R$ " + (v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mi"
      : v >= 1e3 ? "R$ " + Math.round(v / 1e3).toLocaleString("pt-BR") + " mil" : v > 0 ? "R$ " + Math.round(v).toLocaleString("pt-BR") : "sem vendas");
  // ---------- filtros e ordem da lista (no navegador, sobre as empresas que a Prospecção trouxe)
  const SPF_FUNC = [["1-10", "1 a 10", 1], ["11-50", "11 a 50", 11], ["51-200", "51 a 200", 51], ["201-500", "201 a 500", 201],
    ["501+", "501 ou mais", 501], ["sem", "Sem dado", 0]];
  const spFunc = (r) => {                       // faixa de funcionários do LinkedIn → chave do filtro e número para ordenar
    const s = String(r.li_size || "").replace(/\s/g, "");
    if (!s) return ["sem", -1];
    const n = parseInt(s, 10) || 0;
    return [n >= 501 ? "501+" : n >= 201 ? "201-500" : n >= 51 ? "51-200" : n >= 11 ? "11-50" : "1-10", n];
  };
  const spFat = (r) => (r.rx_p50 != null ? r.rx_p50 : r.rx_min != null && r.rx_max != null ? (r.rx_min + r.rx_max) / 2 : null);
  const SPF_ORD = [["", "Como a busca trouxe"], ["nota", "Nota: maior → menor"], ["nota_asc", "Nota: menor → maior"],
    ["fat", "Faturamento: maior → menor"], ["func", "Funcionários: maior → menor"], ["anos", "Mais antigas primeiro"], ["cap", "Capital social: maior → menor"],
    ["nome", "Nome: A → Z"], ["uf", "Estado: A → Z"]];
  const spOrdSalva = () => { try { return localStorage.getItem("sp_ord") || ""; } catch (e) { return ""; } };
  function spFiltroHtml(rows, meta) {
    const conta = (f) => rows.reduce((m, r) => { const k = f(r); if (k) m[k] = (m[k] || 0) + 1; return m; }, {});
    const chips = (g, pares) => pares.filter(([, , n]) => n).map(([k, txt, n]) =>
      `<button type="button" class="sp-chip" data-spf-chip="${g}" data-v="${esc(k)}" aria-pressed="false">${esc(txt)} <i>${n}</i></button>`).join("");
    const ufs = conta((r) => r.uf), fu = conta((r) => spFunc(r)[0]), po = conta((r) => r.porte);
    const ufChips = chips("uf", Object.keys(ufs).sort().map((u) => [u, u, ufs[u]]));
    const fuChips = chips("func", SPF_FUNC.map(([k, txt]) => [k, txt, fu[k] || 0]));
    const poChips = chips("porte", ["Micro", "Pequena (EPP)", "Média ou grande"].map((p) => [p, p, po[p] || 0]));
    const sinal = (k, txt, tit) => `<label class="pp-check" title="${esc(tit)}"><input type="checkbox" data-spf-ck="${k}" /><span>${esc(txt)}</span></label>`;
    const ord = spOrdSalva();
    return `<div class="sp-filt">
      <div class="sp-f1">
        <label class="sp-fsort">${icon("sort", 13)}<span>Ordenar</span><select data-spf-ord aria-label="Ordenar a lista">${SPF_ORD.map(([v, t]) =>
          `<option value="${v}"${v === ord ? " selected" : ""}>${esc(v ? t : meta.peers ? t : "Nota: maior → menor (padrão)")}</option>`).join("")}</select></label>
        <input type="search" class="sp-fq" data-spf-q placeholder="Buscar: nome, cidade, sócio ou CNPJ" aria-label="Filtrar a lista por texto" />
        <button type="button" class="sp-fbtn" data-spf-more aria-expanded="false">${icon("filter", 13)} Filtros<i data-spf-n></i></button>
        <span class="sp-fcount" data-spf-count role="status"></span>
        <button type="button" class="lic-link hidden" data-spf-clear>Limpar filtros</button>
      </div>
      <div class="sp-f2 hidden">
        <div class="sp-fg"><b>Estado</b><div class="sp-chips">${ufChips}</div></div>
        ${fuChips ? `<div class="sp-fg"><b>Funcionários <span class="muted">(LinkedIn)</span></b><div class="sp-chips">${fuChips}</div>
          <small>Faixa informada na página da empresa no LinkedIn. Quem não tem página entra em “Sem dado”.</small></div>` : ""}
        ${poChips ? `<div class="sp-fg"><b>Porte <span class="muted">(Receita)</span></b><div class="sp-chips">${poChips}</div></div>` : ""}
        <div class="sp-fg sp-fnums">
          <label><b>Faturamento estimado</b><span class="sp-fpar">R$ <input type="number" min="0" step="0.5" data-spf-num="fmin" placeholder="de" /> a
            <input type="number" min="0" step="0.5" data-spf-num="fmax" placeholder="até" /> mi</span></label>
          <label><b>Nota mínima</b><span class="sp-fpar"><input type="number" min="0" max="100" step="5" data-spf-num="nota" placeholder="0" /> de 100</span></label>
          <label><b>Empresa com pelo menos</b><span class="sp-fpar"><input type="number" min="0" max="100" data-spf-num="anos" placeholder="0" /> anos</span></label>
        </div>
        <div class="sp-fg"><b>Sinais</b><div class="sp-fcks">
          ${meta.peers ? sinal("ia", "Só as citadas pela IA", "Esconde as que entraram só pelo termo do ramo no nome") : ""}
          ${sinal("suc", "Sucessão (sócio 60+ ou família)", "Tem sinal de sucessão: sócio ou administrador com 60 anos ou mais, ou sócios da mesma família")}
          ${sinal("semfundo", "Sem fundo ou grupo", "Esconde as que já têm fundo, grupo ou outra empresa como sócia")}
          ${sinal("semrisco", "Sem alerta de risco", "Esconde as que têm recuperação judicial, dívida ativa relevante, embargo etc.")}
          ${sinal("contato", "Com contato público", "Site, e-mail ou WhatsApp da empresa encontrados")}
          ${sinal("gov", "Vende ao governo", "Consulte antes no botão “Vendas ao governo”")}
          ${sinal("fora", "Fora do pipeline", "Esconde as que já estão no pipeline")}
        </div></div>
      </div></div>`;
  }

  window.renderScrPipeline = async function (rows, meta) {
    const box = $("#scrPipe"); if (!box) return;
    clearTimeout(box._govT);
    if (!rows || !rows.length) { box.classList.add("hidden"); box.innerHTML = ""; return; }
    meta = meta || {};
    let have = new Set();
    try { BOARD = await api("/api/pipeline"); have = new Set(BOARD.deals.map((d) => (d.cnpj_fmt || "").replace(/\D/g, "")).filter(Boolean)); } catch (e) {}
    const fmt = (c) => c.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
    const t = meta.tese || {};
    const deTese = [t.perfil, t.faixa].filter(Boolean).join(", ");
    const tier = (n) => (n >= 70 ? "a" : n >= 45 ? "b" : "c");
    // vendas ao governo (PNCP): etiqueta ao lado do nome, só quando a consulta achou valor
    const govTag = (valor, titulo) => (valor > 0 ? `<i class="sp-tag gov" title="${esc(titulo || "Valor homologado no PNCP nos últimos 12 meses")}">Governo 12m: ${brlCurto(valor)}</i>` : "");
    const idadeCell = (r) => (r.anos == null ? `<span class="sp-id nd">—</span>`
      : `<span class="sp-id" title="Data de abertura na Receita${r.desde ? ": " + r.desde : ""}"><b>${r.anos} ${r.anos === 1 ? "ano" : "anos"}</b>${r.desde ? `<small>desde ${r.desde}</small>` : ""}</span>`);
    const capCell = (r) => (r.capital > 0 ? `<span class="sp-cap" title="Capital social declarado na Receita: R$ ${Math.round(r.capital).toLocaleString("pt-BR")}">${brlCurto(r.capital)}</span>`
      : `<span class="sp-cap nd" title="Sem capital social na Receita">—</span>`);
    const titulo = meta.peers
      ? `<b>Empresas do setor</b><span>${rows.length} empresa(s): primeiro a sua empresa exemplo, depois as citadas pela IA e, por último, as que têm o termo do ramo no nome. `
      : `<b>Aprovadas, da maior para a menor nota de encaixe</b><span>${rows.length} empresa(s)${rows.length >= 300 ? " · as 300 primeiras" : ""}. `;
    box.innerHTML = `<div class="sp-head"><div>${titulo}`
      + `A nota (0 a 100) é uma estimativa com dados públicos${deTese ? `, ajustada pela sua tese (${esc(deTese)})` : ""}. Clique na nota para ver o porquê.`
      + `${meta.socios_extra === false ? " Tempo de casa e família dos sócios chegam com a próxima atualização da base." : ""}</span></div>
        <div class="sp-tools">
        <button type="button" class="cta small ghost" data-sp-gov title="Consulta no PNCP as marcadas ou, sem marcar, as 30 primeiras. Cerca de 3 segundos por empresa.">${icon("building", 14)} Vendas ao governo</button>
        <label class="pp-check"><input type="checkbox" data-sp-all /><span>Selecionar todas</span></label>
        <select data-sp-stage aria-label="Etapa de entrada">${BOARD && BOARD.lado === "venda" ? `<option value="pitch">Entrar em Pitch (potencial cliente)</option>` : `<option value="triagem">Entrar em Triagem</option><option value="contato">Entrar em Contato</option>`}</select>
        <button type="button" class="cta small ghost" data-sp-lista disabled title="Status, responsável, retorno e meta da semana">${icon("clipboardCheck", 14)} Adicionar à lista de trabalho</button>
        <button type="button" class="cta small" data-sp-add disabled>${icon("columns", 14)} Adicionar ao pipeline</button></div></div>
      <div class="sp-gov hidden" role="status"></div>
      <div class="sp-ctbar hidden" role="status"></div>
      ${spFiltroHtml(rows, meta)}
      <div class="sp-list sp-v2"><div class="sp-cab"><span></span><button type="button" class="sp-cab-ord" data-spf-nota-ord title="Ordenar pela nota">Nota <i data-spf-seta="nota"></i></button><span>Empresa</span><span title="Estimativa em faixa, com dados públicos">Faturamento est.</span><span>Atividade</span><span>UF</span><button type="button" class="sp-cab-ord" data-spf-cab-ord="anos" title="Ordenar: mais antigas primeiro">Idade <i data-spf-seta="anos"></i></button><button type="button" class="sp-cab-ord" data-spf-cab-ord="cap" title="Ordenar: maior capital social primeiro">Capital social <i data-spf-seta="cap"></i></button><span>CNPJ</span><span></span></div>${rows.map((r, i) => {
        const inp = have.has(r.cnpj);
        const nomeVisto = (r.nome_fantasia || r.razao_social || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
        const marcaNova = r.marca && !nomeVisto.includes(r.marca.toUpperCase().replace(/[^A-Z0-9]/g, ""));
        const origem = !meta.peers || !r.origem ? []
          : r.origem === "exemplo" ? [`<i class="sp-tag og ex">Sua empresa exemplo</i>`]
          : r.origem === "nome" ? [`<i class="sp-tag og nm" title="Não foi citada pela IA: entrou pelo termo do ramo no nome e pelo CNAE">“${esc(r.marca || "")}” no nome</i>`]
          : [`<i class="sp-tag og ia" title="A IA citou esta empresa como do setor">Citada pela IA${marcaNova ? ": " + esc(r.marca) : ""}</i>`];
        const chips = [...origem, ...(r.sucessao ? r.sucessao.split(" · ").map((c) => `<i class="sp-tag suc">${esc(c)}</i>`) : []),
          ...(r.controle ? [`<i class="sp-tag ${/^Fundo/.test(r.controle) ? "fun" : /^Grupo/.test(r.controle) ? "grp" : "pj"}" title="${esc(r.controle)}">${esc(r.controle.length > 48 ? r.controle.slice(0, 46) + "…" : r.controle)}</i>`] : []),
          ...(r.risco ? [`<i class="sp-tag risco" title="${esc(r.risco)}">${icon("alert", 10)} ${esc(r.risco.split("; ")[0])}${r.risco.includes("; ") ? " +" : ""}</i>`] : []),
          ...(r.li_url ? [`<button type="button" class="sp-tag site" data-sp-url="https://www.${esc(r.li_url.replace(/^https?:\/\/(www\.)?/, ""))}" title="Página da empresa no LinkedIn${r.li_size ? " (" + esc(r.li_size) + " funcionários)" : ""}">${icon("linkedin", 10)} LinkedIn${r.li_size ? " · " + esc(r.li_size) : ""}</button>`] : []),
          ...(r.site ? [`<i class="sp-tag site" title="Pelo domínio do e-mail no cadastro">${icon("external", 10)} ${esc(r.site.replace(/^https?:\/\//, ""))}</i>`] : []),
          ...(/contador|escritório/.test((r.email_obs || "") + (r.tel_obs || "")) ? [`<i class="sp-tag pj" title="${esc(["Telefone " + (r.tel_obs || ""), "E-mail " + (r.email_obs || "")].filter((x) => /contador|escritório/.test(x)).join(" · "))}">Contato é do contador</i>`] : [])].join("");
        return `<div class="sp-row${inp ? " in" : ""}" data-i="${i}"><label class="sp-ck"><input type="checkbox" data-sp="${i}"${inp ? " disabled" : ""} aria-label="Escolher ${esc(r.nome_fantasia || r.razao_social)}" /></label>
          <button type="button" class="sp-nota s${tier(r.nota || 0)}" data-sp-why="${i}" aria-expanded="false" title="Por que essa nota">${r.nota == null ? "—" : r.nota}</button>
          <span class="sp-n"><b>${esc(r.nome_fantasia || r.razao_social)}</b>${r.nome_fantasia && r.razao_social ? `<small>${esc(r.razao_social)}</small>` : ""}<small class="sp-n-cnpj">CNPJ ${esc(fmt(r.cnpj))}</small><span class="sp-tags">${chips}<span class="sp-gvt" data-gov="${r.cnpj}">${govTag(r.gov)}</span><span class="sp-ct" data-ct="${r.cnpj}"></span></span></span>
          <span class="sp-rx${r.rx_conf ? " c-" + (r.rx_conf === "média" ? "media" : r.rx_conf) : ""}" title="${esc((r.rx_como || []).join(" · "))}">${r.rx_txt ? `<b>${esc(r.rx_txt)}</b><small>confiança ${esc(r.rx_conf)}${r.rx_ia ? " · IA" : ""}</small>${r.eb_txt ? `<small class="sp-eb" title="Faturamento × margem EBITDA típica do setor">EBITDA ${esc(r.eb_txt)}</small>` : ""}${r.rx_chance != null ? `<small class="sp-ch${r.rx_chance >= 50 ? " alta" : ""}" title="Chance de o faturamento estar na faixa do filtro ou da Tese">${r.rx_chance}% na faixa</small>` : ""}` : `<small>sem estimativa</small>`}
            ${r.rx_ia ? "" : `<button type="button" class="sp-iabtn" data-sp-ia="${i}" title="Pesquisar o faturamento com IA (1 análise do plano)">${icon("spark", 11)} IA</button>`}</span>
          <span class="sp-s">${esc(r.setor || "")}</span><span class="sp-uf">${esc(r.uf || "")}</span>${idadeCell(r)}${capCell(r)}<span class="sp-c">${esc(fmt(r.cnpj))}</span>
          ${inp ? `<em>no pipeline</em>` : "<span></span>"}
          <div class="sp-why hidden">${(r.motivos || []).length ? `<ul>${r.motivos.map((m) => `<li class="${/^-/.test(m) ? "neg" : "pos"}"><b>${esc(m.split(" ")[0])}</b> ${esc(m.split(" ").slice(1).join(" "))}</li>`).join("")}</ul>`
            : "<p>Nenhum sinal somou pontos.</p>"}<small>Estimativa com sinais públicos (Receita e CVM), não é faturamento.</small>
            ${r.rx_txt ? `<div class="sp-rxw"><b>Faturamento ${r.rx_ia ? "pesquisado com IA" : "estimado"}: ${esc(r.rx_txt)}</b> <i>confiança ${esc(r.rx_conf)}</i><ul>${(r.rx_como || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul>
              <small>Faixa provável: 50% de chance de o faturamento estar nela. A faixa de 80% é mais larga e contém a de 50%; as chances não se somam. A chance de estar na faixa da tese vem da mesma curva e foi calibrada nas empresas com faturamento conhecido (quando diz 60%, acerta perto de 60% das vezes). Confiança alta: receita publicada (CVM, ANS) ou registro preciso do setor. Baixa: só o perfil da empresa na Receita.</small></div>` : ""}</div></div>`;
      }).join("")}</div>`;
    box.classList.remove("hidden");
    // Filtros e ordem: escondem e reordenam as linhas (o índice de cada empresa não muda). Mesma lista = mesmos filtros.
    const lista = box.querySelector(".sp-list"), cab = box.querySelector(".sp-cab"), filt = box.querySelector(".sp-filt");
    const linhas = $$(".sp-row", lista);
    const chaveLista = rows.map((r) => r.cnpj).join(",");
    if (!box._spf || box._spf.key !== chaveLista) {
      box._spf = { key: chaveLista, q: "", chips: { uf: new Set(), func: new Set(), porte: new Set() }, num: {}, ck: {}, ord: spOrdSalva(), aberto: false };
    }
    const F = box._spf;
    const norm = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
    const passa = (r) => {
      if (F.q) {
        const hay = norm([r.nome_fantasia, r.razao_social, r.cidade, r.uf, r.socios, r.setor, r.cnpj, r.marca].join(" "));
        if (!norm(F.q).split(/\s+/).filter(Boolean).every((w) => hay.includes(w.replace(/\D/g, "").length >= 6 ? w.replace(/\D/g, "") : w))) return false;
      }
      if (F.chips.uf.size && !F.chips.uf.has(r.uf)) return false;
      if (F.chips.func.size && !F.chips.func.has(spFunc(r)[0])) return false;
      if (F.chips.porte.size && !F.chips.porte.has(r.porte)) return false;
      const fat = spFat(r), n = F.num;
      if (n.fmin != null && !(fat != null && fat >= n.fmin * 1e6)) return false;
      if (n.fmax != null && !(fat != null && fat <= n.fmax * 1e6)) return false;
      if (n.nota != null && !((r.nota || 0) >= n.nota)) return false;
      if (n.anos != null && !(r.anos != null && r.anos >= n.anos)) return false;
      const c = F.ck;
      if (c.ia && !(r.origem === "ia" || r.origem === "exemplo")) return false;
      if (c.suc && !r.sucessao) return false;
      if (c.semfundo && (r.controle || r.socio_pj)) return false;
      if (c.semrisco && r.risco) return false;
      if (c.contato && !((CT[r.cnpj] && CT[r.cnpj].status === "PUBLICLY_FOUND") || r.site)) return false;
      if (c.gov && !(r.gov > 0)) return false;
      if (c.fora && have.has(r.cnpj)) return false;
      return true;
    };
    const cmp = {
      nota: (a, b) => (b.nota || 0) - (a.nota || 0), nota_asc: (a, b) => (a.nota || 0) - (b.nota || 0),
      fat: (a, b) => (spFat(b) ?? -1) - (spFat(a) ?? -1), func: (a, b) => spFunc(b)[1] - spFunc(a)[1],
      anos: (a, b) => (b.anos ?? -1) - (a.anos ?? -1), cap: (a, b) => (b.capital ?? -1) - (a.capital ?? -1),
      nome: (a, b) => (a.nome_fantasia || a.razao_social || "").localeCompare(b.nome_fantasia || b.razao_social || "", "pt-BR"),
      uf: (a, b) => (a.uf || "").localeCompare(b.uf || "") || (b.nota || 0) - (a.nota || 0),
    };
    const nAtivos = () => F.chips.uf.size + F.chips.func.size + F.chips.porte.size + Object.values(F.num).filter((v) => v != null).length
      + Object.values(F.ck).filter(Boolean).length + (F.q ? 1 : 0);
    const spAplicar = () => {
      const idx = rows.map((r, i) => i);
      if (F.ord && cmp[F.ord]) idx.sort((a, b) => cmp[F.ord](rows[a], rows[b]) || a - b);   // empate: a ordem da busca
      let vis = 0;
      for (const i of idx) {
        const el = linhas[i], ok = passa(rows[i]);
        el.classList.toggle("sp-off", !ok);
        if (!ok) { const ck = el.querySelector("input[data-sp]"); if (ck) ck.checked = false; }
        else vis++;
        lista.appendChild(el);
      }
      const na = nAtivos();
      filt.querySelector("[data-spf-count]").textContent = na ? `Mostrando ${vis} de ${rows.length}` : `${rows.length} empresas`;
      filt.querySelector("[data-spf-n]").textContent = na ? ` · ${na}` : "";
      filt.querySelector("[data-spf-clear]").classList.toggle("hidden", !na);
      $$("[data-spf-seta]", cab).forEach((s) => {
        const k = s.dataset.spfSeta;
        s.textContent = k === "nota" ? (F.ord === "nota" ? "↓" : F.ord === "nota_asc" ? "↑" : "") : F.ord === k ? "↓" : "";
      });
      let vazio = lista.querySelector(".sp-vazio");
      if (!vis) {
        if (!vazio) { vazio = document.createElement("p"); vazio.className = "sp-vazio"; lista.appendChild(vazio); }
        vazio.textContent = "Nenhuma empresa com esses filtros. Afrouxe um deles ou clique em “Limpar filtros”.";
      } else if (vazio) vazio.remove();
      if (box._spSync) box._spSync();
    };
    // estado dos controles (quando a lista é redesenhada com os mesmos filtros)
    filt.querySelector("[data-spf-q]").value = F.q;
    filt.querySelector("[data-spf-ord]").value = F.ord;
    $$("[data-spf-chip]", filt).forEach((b) => b.setAttribute("aria-pressed", F.chips[b.dataset.spfChip].has(b.dataset.v) ? "true" : "false"));
    $$("[data-spf-num]", filt).forEach((inp) => { const v = F.num[inp.dataset.spfNum]; inp.value = v == null ? "" : v; });
    $$("[data-spf-ck]", filt).forEach((inp) => { inp.checked = !!F.ck[inp.dataset.spfCk]; });
    filt.querySelector(".sp-f2").classList.toggle("hidden", !F.aberto);
    filt.querySelector("[data-spf-more]").setAttribute("aria-expanded", F.aberto ? "true" : "false");
    const ordena = (v) => { F.ord = v; try { localStorage.setItem("sp_ord", v); } catch (e) {} filt.querySelector("[data-spf-ord]").value = v; spAplicar(); };
    filt.oninput = (e) => {
      const t = e.target;
      if (t.matches("[data-spf-q]")) { F.q = t.value.trim(); clearTimeout(filt._t); filt._t = setTimeout(spAplicar, 180); }
      else if (t.matches("[data-spf-num]")) { const v = t.value.trim().replace(",", "."); F.num[t.dataset.spfNum] = v === "" || isNaN(+v) ? null : +v; clearTimeout(filt._t); filt._t = setTimeout(spAplicar, 250); }
    };
    filt.onchange = (e) => {
      const t = e.target;
      if (t.matches("[data-spf-ord]")) ordena(t.value);
      else if (t.matches("[data-spf-ck]")) { F.ck[t.dataset.spfCk] = t.checked; spAplicar(); }
    };
    filt.onclick = (e) => {
      const ch = e.target.closest("[data-spf-chip]");
      if (ch) {
        const s = F.chips[ch.dataset.spfChip], v = ch.dataset.v;
        if (s.has(v)) s.delete(v); else s.add(v);
        ch.setAttribute("aria-pressed", s.has(v) ? "true" : "false");
        spAplicar(); return;
      }
      if (e.target.closest("[data-spf-more]")) {
        F.aberto = !F.aberto;
        filt.querySelector(".sp-f2").classList.toggle("hidden", !F.aberto);
        e.target.closest("[data-spf-more]").setAttribute("aria-expanded", F.aberto ? "true" : "false");
        return;
      }
      if (e.target.closest("[data-spf-clear]")) {
        F.q = ""; F.num = {}; F.ck = {}; Object.values(F.chips).forEach((s) => s.clear());
        filt.querySelector("[data-spf-q]").value = "";
        $$("[data-spf-chip]", filt).forEach((b) => b.setAttribute("aria-pressed", "false"));
        $$("[data-spf-num]", filt).forEach((i) => (i.value = ""));
        $$("[data-spf-ck]", filt).forEach((i) => (i.checked = false));
        spAplicar();
      }
    };
    cab.querySelector("[data-spf-nota-ord]").onclick = () => ordena(F.ord === "nota" ? "nota_asc" : "nota");
    $$("[data-spf-cab-ord]", cab).forEach((b) => (b.onclick = () => ordena(F.ord === b.dataset.spfCabOrd ? "" : b.dataset.spfCabOrd)));
    box._spAplicar = spAplicar;
    // Busca de contatos (canais públicos da empresa): preenche o que já está no cache e dispara a busca uma vez por lista.
    const rowsHaveLi = rows.some((r) => r.li_url);
    const ctLink = (url, ic, txt, titulo) => `<button type="button" class="sp-tag ct" data-sp-url="${esc(url)}" title="${esc(titulo || txt)}">${icon(ic, 10)} ${esc(txt)}</button>`;
    const ctTags = (c) => {
      if (!c || c.status !== "PUBLICLY_FOUND") return "";
      const t = [];
      (c.emails || []).slice(0, 1).forEach((e) => t.push(ctLink("mailto:" + e.email, "mail", e.email, "Encontrado em " + (e.fonte || "") + " · escreva do seu próprio e-mail")));
      if (c.site) t.push(ctLink(c.site, "external", "Site", c.site));
      (c.whatsapp || []).slice(0, 1).forEach((w) => t.push(ctLink("https://wa.me/" + w.num, "chat", "WhatsApp", "Encontrado em " + (w.fonte || ""))));
      if (c.linkedin && !rowsHaveLi) t.push(ctLink(c.linkedin, "linkedin", "LinkedIn", c.linkedin));
      return t.join("");
    };
    const fillCt = () => {
      for (const r of rows) { const el = box.querySelector(`.sp-ct[data-ct="${r.cnpj}"]`); if (el) el.innerHTML = ctTags(CT[r.cnpj]); }
      if (F.ck.contato) spAplicar();                       // filtro "com contato": entra quem acabou de ganhar contato
    };
    const ctBar = (html) => { const b = box.querySelector(".sp-ctbar"); if (b) { b.innerHTML = html; b.classList.toggle("hidden", !html); } };
    fillCt();
    const ctKey = rows.map((r) => r.cnpj).join(",");
    if (box._ctKey !== ctKey) {
      box._ctKey = ctKey; CT_XLSX = "";
      const faltam = rows.filter((r) => !CT[r.cnpj]);
      if (faltam.length) {
        ctBar(`<span class="radar sm"></span> Buscando contatos das empresas…`);
        (async () => {
          try {
            const empresas = rows.map((r) => ({ cnpj: r.cnpj, razao_social: r.razao_social, nome_fantasia: r.nome_fantasia, uf: r.uf, cidade: r.cidade, setor: r.setor, nota: r.nota, rx_txt: r.rx_txt, site: r.site, email: r.email, email_obs: r.email_obs, socios: r.socios, socio_pj: r.socio_pj }));
            const { job_id } = await api("/api/contatos/empresas", { empresas });
            for (;;) {
              await new Promise((rz) => setTimeout(rz, 2500));
              if (box._ctKey !== ctKey) return;                       // outra Prospecção começou
              const j = await fetch("/api/job/" + job_id).then((x) => x.json());
              if (j.data && j.data.rows) { Object.assign(CT, j.data.rows); fillCt(); }
              if (j.status === "done") {
                CT_XLSX = j.output || "";
                const com = Object.values(CT).filter((v) => v && v.status === "PUBLICLY_FOUND").length;
                ctBar(`${icon("check", 14)} Contatos: ${com} de ${rows.length} empresas têm site, e-mail ou WhatsApp público.`
                  + (CT_XLSX ? ` <a href="#" data-file="${esc(CT_XLSX)}">Salvar Excel com contatos</a>` : "")
                  + `<small>Canais da própria empresa, achados no site dela. Escreva do seu e-mail, em volume pequeno. O contato do dono entra na lista de trabalho.</small>`);
                return;
              }
              if (j.status === "error" || j.status === "canceled") { ctBar(""); return; }
              ctBar(`<span class="radar sm"></span> ${esc(j.stage || "Buscando contatos…")}`);
            }
          } catch (e) { ctBar(""); }
        })();
      }
    }
    const sel = () => $$("input[data-sp]:checked", box).filter((c) => !c.closest(".sp-row").classList.contains("sp-off"));
    const sync = () => {
      const n = sel().length, b = box.querySelector("[data-sp-add]"), l = box.querySelector("[data-sp-lista]");
      b.disabled = !n; b.innerHTML = icon("columns", 14) + (n ? ` Adicionar ${n} ao pipeline` : " Adicionar ao pipeline");
      l.disabled = !n; l.innerHTML = icon("clipboardCheck", 14) + (n ? ` Adicionar ${n} à lista de trabalho` : " Adicionar à lista de trabalho");
    };
    box.onchange = (e) => {
      if (e.target.matches("[data-sp-all]")) $$(".sp-row:not(.sp-off) input[data-sp]:not(:disabled)", box).forEach((c) => (c.checked = e.target.checked));
      sync();
    };
    box._spSync = sync;
    spAplicar();                                           // ordem escolhida e filtros já aplicados nesta lista
    const govStatus = (html) => { const g = box.querySelector(".sp-gov"); g.innerHTML = html; g.classList.toggle("hidden", !html); };
    const govFill = (res) => {
      for (const [cnpj, v] of Object.entries(res || {})) {
        const cell = box.querySelector(`[data-gov="${cnpj}"]`); if (!cell) continue;
        const r = rows.find((x) => x.cnpj === cnpj); if (r && !v.erro) r.gov = v.valor;
        cell.innerHTML = v.erro ? "" : govTag(v.valor, `Valor homologado no PNCP em 12 meses: ${v.itens || 0} itens em ${v.compras || 0} licitações, ${v.orgaos || 0} órgão(s)${(v.ufs || []).length ? " · " + v.ufs.join(", ") : ""}`);
      }
    };
    const govPoll = async (id) => {
      try {
        const st = await api("/api/screening/governo/" + id);
        govFill(st.res);
        if (st.estado === "pronto") {
          const com = Object.values(st.res || {}).filter((v) => v.valor > 0).length;
          govStatus(`${icon("check", 14)} PNCP consultado: ${com} de ${st.total} vendem ao governo (valor homologado em 12 meses).`
            + (st.erros ? ` ${st.erros} sem resposta agora; tente de novo mais tarde.` : "")
            + (st.output ? ` <a href="#" data-file="${esc(st.output)}">Salvar Excel</a>` : "")
            + `<small>Fonte: PNCP, Lei 14.133, CNPJ da matriz. Não é faturamento: contratos antigos e vendas por filiais ficam de fora.</small>`);
          box.querySelector("[data-sp-gov]").disabled = false;
          return;
        }
        govStatus(`<span class="radar sm"></span> Consultando o PNCP: ${st.feitos} de ${st.total} empresas…`);
      } catch (err) { govStatus(esc(err.message)); box.querySelector("[data-sp-gov]").disabled = false; return; }
      box._govT = setTimeout(() => govPoll(id), 1500);
    };
    const alternarPorque = (linha) => {
      const w = linha && linha.querySelector(".sp-why"); if (!w) return;
      const abre = w.classList.contains("hidden"), bt = linha.querySelector("[data-sp-why]");
      w.classList.toggle("hidden", !abre); linha.classList.toggle("aberta", abre);
      if (bt) bt.setAttribute("aria-expanded", abre ? "true" : "false");
    };
    box.onclick = async (e) => {
      const iab = e.target.closest("[data-sp-ia]");
      if (iab && window.pesquisarReceitaIA) {
        const r = rows[+iab.dataset.spIa];
        const out = await window.pesquisarReceitaIA({ cnpj: r.cnpj, razao_social: r.razao_social, nome_fantasia: r.nome_fantasia, uf: r.uf,
          cidade: r.cidade, setor: r.setor, cnae: r.cnae, site: r.site, rx_txt: r.rx_txt, rx_conf: r.rx_conf }, iab);
        if (out && out.est) {
          Object.assign(r, { rx_txt: out.est.txt, rx_conf: out.est.conf, rx_como: out.est.como, rx_min: out.est.min, rx_max: out.est.max, rx_ia: true });
          window.renderScrPipeline(rows, meta);
        }
        return;
      }
      const lk = e.target.closest("[data-sp-url]");
      if (lk) {
        const url = lk.dataset.spUrl;
        fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url }) })
          .then((x) => { if (!x.ok) window.open(url, "_blank", "noopener"); }).catch(() => window.open(url, "_blank", "noopener"));
        return;
      }
      const why = e.target.closest("[data-sp-why]");
      if (why) { alternarPorque(why.closest(".sp-row")); return; }
      const gv = e.target.closest("[data-sp-gov]");
      if (gv) {
        const marcadas = sel().map((c) => rows[+c.dataset.sp]);
        const visiveis = $$(".sp-row:not(.sp-off)", box).map((el) => rows[+el.dataset.i]);   // na ordem e com os filtros da tela
        const lista = (marcadas.length ? marcadas : visiveis.slice(0, 30)).slice(0, 100)
          .map((r) => ({ cnpj: r.cnpj, nome: r.nome_fantasia || r.razao_social }));
        gv.disabled = true;
        govStatus(`<span class="radar sm"></span> Consultando o PNCP: 0 de ${lista.length} empresas…`);
        try { const r = await api("/api/screening/governo", { empresas: lista }); govPoll(r.id); }
        catch (err) { govStatus(esc(err.message)); gv.disabled = false; }
        return;
      }
      const lt = e.target.closest("[data-sp-lista]");
      if (lt) {
        const chosen = sel().map((c) => rows[+c.dataset.sp]);
        lt.disabled = true;
        try {
          const r = await api("/api/prospects/adicionar", { empresas: chosen });
          toast(`${r.added} empresa(s) na lista de trabalho${r.existing ? ` · ${r.existing} já estavam lá` : ""}. Veja em "Lista de trabalho", no topo.`, "ok");
          if (window.plRecarregar) window.plRecarregar();
        } catch (err) { toast(err.message, "err"); }
        sync();
        return;
      }
      const b = e.target.closest("[data-sp-add]");
      if (!b) {
        // clique em qualquer parte da linha (fora de botões, links e da caixa aberta) abre ou fecha o "por que essa nota"
        const linha = e.target.closest(".sp-row");
        if (linha && !e.target.closest("input, label, button, a, select, textarea, .sp-why")
            && !(window.getSelection && String(window.getSelection()).trim())) alternarPorque(linha);
        return;
      }
      e.preventDefault();
      const chosen = sel().map((c) => rows[+c.dataset.sp]);
      b.disabled = true; b.innerHTML = `<span class="radar sm"></span> Adicionando…`;
      try {
        const r = await api("/api/pipeline/bulk", { companies: chosen, stage: box.querySelector("[data-sp-stage]").value });
        sel().forEach((c) => { c.checked = false; c.disabled = true; const row = c.closest(".sp-row"); row.classList.add("in"); const em = row.querySelector(":scope > em, :scope > span:last-of-type:empty"); if (em && em.tagName !== "EM") em.outerHTML = "<em>no pipeline</em>"; });
        toast(`${r.added} empresa(s) no pipeline${r.existing ? ` · ${r.existing} já estavam lá` : ""}`, "ok");
      } catch (err) { toast(err.message, "err"); }
      sync();
    };
  };

  // ------------------------------------------------------------ eventos da interface
  document.addEventListener("click", async (e) => {
    const t = e.target;
    const dealFile = t.closest && t.closest("[data-deal-file]");
    if (dealFile && dealFile.dataset.dealFile) {
      e.preventDefault(); e.stopPropagation();
      if (window.switchTab) window.switchTab("pipeline");
      openDeal({ file: dealFile.dataset.dealFile }); return;
    }
    if (t.closest("[data-pp-new]") || t.closest("#ppNew")) { if (!BOARD) await loadPipeline(true); newCompanyDialog(); return; }
    if (t.closest("#ppReport")) { reportDialog(); return; }
    if (t.closest("#ppFees")) { feesDialog(); return; }
    if (t.closest("[data-dl-client]") && CUR) { clientDialog(CUR); return; }
    const fm = t.closest("[data-fee-open]"); if (fm) { const w = $("#ppModal"); if (w) w.__close(); openDeal({ id: fm.dataset.feeOpen }); return; }
    if (t.closest("[data-pp-all]")) { $("#ppScope").value = "todos"; renderBoard(); return; }
    const sd = t.closest("#ppSide [data-side]"); if (sd) { applySide(sd.dataset.side); renderBoard(); return; }
    const c = t.closest(".pp-card");
    if (c && !dragId && Date.now() - justDragged > 300) { openDeal({ id: c.dataset.id }); return; }
    if (!t.closest("#dealOv")) return;
    if (t.id === "dealOv" || t.closest("[data-dl-close]")) { closeDeal(); return; }
    const st = t.closest("[data-dl-stage]");
    if (st && CUR && st.dataset.dlStage !== CUR.stage) {
      if (st.dataset.dlStage === "descartado" || st.dataset.dlStage === "encerrado") {
        const r = await askDiscard(CUR.name); if (!r) return;
        ev(Object.assign({ type: "stage", stage: st.dataset.dlStage }, r), st.dataset.dlStage === "encerrado" ? "Mandato encerrado" : "Descartada");
      } else ev({ type: "stage", stage: st.dataset.dlStage }, "Etapa atualizada");
      return;
    }
    if (t.closest("[data-dl-reason]") && CUR) {                 // corrigir o motivo do descarte
      const r = await askDiscard(CUR.name, CUR.discard); if (!r) return;
      ev(Object.assign({ type: "stage", stage: CUR.stage }, r), "Motivo atualizado"); return;
    }
    const go = t.closest("[data-dl-go]"); if (go) { goTool(go.dataset.dlGo); return; }
    if (t.closest("[data-dl-attach]")) { showPicker("attach"); return; }
    if (t.closest("[data-dl-merge]")) { showPicker("merge"); return; }
    const mv = t.closest("[data-dl-move]"); if (mv) { showPicker("move", mv.dataset.dlMove); return; }
    if (t.closest("[data-dl-picker-close]")) { $("#dlPicker").classList.add("hidden"); return; }
    const pick = t.closest("[data-dl-pick]");
    if (pick && CUR) {
      const mode = pick.dataset.mode, v = pick.dataset.dlPick;
      if (mode === "attach") await ev({ type: "link", file: v }, "Relatório anexado");
      if (mode === "merge") {
        if (!(await dlgConfirmar({ titulo: "Juntar as duas empresas numa pasta só?", ok: "Juntar",
          texto: "Os relatórios, notas e próximos passos passam a ficar juntos." }))) return;
        await ev({ type: "merge", other: v }, "Empresas unidas");
      }
      if (mode === "move") {
        await api("/api/pipeline/event", { ref: v, type: "link", file: pick.dataset.src }).catch((x) => toast(x.message, "err"));
        toast("Relatório movido", "ok");
        const d = await api("/api/pipeline/deal?" + new URLSearchParams({ id: CUR.id })).catch(() => null);
        if (d) renderDeal(d); else closeDeal();
      }
      return;
    }
    const ld = t.closest("[data-dl-lado]");
    if (ld && CUR) {
      const venda = ld.dataset.dlLado === "venda";
      if (!(await dlgConfirmar(venda
        ? { titulo: "Transformar em mandato de venda?", ok: "Transformar", texto: "O deal passa para o quadro de Venda, com as etapas do processo de venda." }
        : { titulo: "Transformar em deal de compra?", ok: "Transformar", texto: "Ele passa para o quadro de Compra." })))
        return;
      await ev({ type: "field", field: "lado", value: ld.dataset.dlLado }, "Lado atualizado"); return;
    }
    const ofb = t.closest("[data-dl-offer]"); if (ofb && CUR) { offerDialog(ofb.dataset.dlOffer); return; }
    const dd = t.closest("[data-dl-doc-del]"); if (dd && CUR) { ev({ type: "doc_del", did: dd.dataset.dlDocDel }); return; }
    if (t.closest("[data-dl-doc-tpl]") && CUR) {
      try {
        const r = await api("/api/pipeline/docs/template", { ref: CUR.id });
        toast(r.added ? `${r.added} documento(s) na lista` : "A lista já tem todos os documentos padrão", "ok");
        const d = await api("/api/pipeline/deal?id=" + encodeURIComponent(CUR.id)); renderDeal(d.deal || d);
      } catch (e2) { toast(e2.message, "err"); }
      return;
    }
    const bd = t.closest("[data-dl-buyer-del]");
    if (bd && CUR) {
      if (await dlgConfirmar({ titulo: "Tirar este comprador do mandato?", texto: "Ele sai da lista de compradores desta empresa.", ok: "Tirar", perigo: true }))
        ev({ type: "buyer_del", bid: bd.dataset.dlBuyerDel });
      return;
    }
    if (t.closest("[data-dl-delete]") && CUR) {
      const nf = (CUR.files || []).length;
      if (!(await dlgConfirmar({ titulo: `Excluir ${CUR.name} do ${sideOf(CUR) === "venda" ? "quadro de mandatos" : "pipeline"}?`, ok: "Excluir", perigo: true,
        texto: "Saem do quadro a pasta, as notas, os próximos passos e os compradores desta empresa, para a equipe inteira."
          + (nf ? `\n\nOs ${nf} relatório(s) continuam no Histórico.` : "") }))) return;
      try {
        await api("/api/pipeline/event", { ref: CUR.id, type: "delete", on: true });
        closeDeal(); toast("Empresa excluída do quadro", "ok"); loadPipeline(true);
      } catch (e2) { toast(e2.message, "err"); }
      return;
    }
    const hide = t.closest("[data-dl-hide]");
    if (hide) { await ev({ type: "hide", on: hide.dataset.dlHide === "1" }, hide.dataset.dlHide === "1" ? "Ocultada do quadro" : "De volta ao quadro"); return; }
    const td = t.closest("[data-dl-task-del]"); if (td) { ev({ type: "task_del", target: td.dataset.dlTaskDel }); return; }
    const nd = t.closest("[data-dl-note-del]");
    if (nd) {
      if (await dlgConfirmar({ titulo: "Apagar esta nota?", texto: "Ela sai da pasta desta empresa.", ok: "Apagar", perigo: true }))
        ev({ type: "note_del", target: nd.dataset.dlNoteDel });
      return;
    }
    if (t.closest("[data-dl-rename]") && CUR) {
      const v = await dlgPerguntar({ titulo: "Nome da empresa", valor: CUR.name, max: 160 });
      if (v && v.trim() && v.trim() !== CUR.name) ev({ type: "field", field: "name", value: v.trim() }, "Nome atualizado");
      return;
    }
    if (t.closest("[data-dl-proj]") && CUR) {
      const v = await dlgPerguntar({ titulo: "Codinome do projeto", texto: "Ex.: Projeto Atlas. Deixe vazio para remover.",
        valor: CUR.project || "", placeholder: "Projeto Atlas", max: 80 });
      if (v !== null && v.trim() !== (CUR.project || "")) ev({ type: "field", field: "projeto", value: v.trim() }, "Codinome atualizado");
      return;
    }
    if (t.closest("[data-dl-cnpj]") && CUR) {
      const v = await dlgPerguntar({ titulo: "CNPJ da empresa", texto: "Os 14 dígitos, com ou sem pontuação.", placeholder: "00.000.000/0000-00", ok: "Adicionar", max: 20 });
      if (v) ev({ type: "field", field: "cnpj", value: v }, "CNPJ adicionado");
      return;
    }
  });
  document.addEventListener("change", (e) => {
    const cb = e.target.closest && e.target.closest("[data-dl-task]");
    if (cb) { ev({ type: "task_done", target: cb.dataset.dlTask, done: cb.checked }, cb.checked ? "Feito!" : ""); return; }
    if (e.target.id === "dlOwner" && CUR && e.target.value.trim() !== (CUR.owner || "")) {
      ev({ type: "field", field: "owner", value: e.target.value.trim() }, "Responsável atualizado");
    }
    if (e.target.id === "dlOrigem" && CUR && e.target.value !== (CUR.origem || "")) {
      ev({ type: "field", field: "origem", value: e.target.value }, "Origem atualizada");
    }
    if (e.target.id === "dlBroker" && CUR && e.target.value.trim() !== (CUR.broker || "")) {
      ev({ type: "field", field: "broker", value: e.target.value.trim() }, "Broker atualizado");
    }
    if (e.target.id === "ppScope") renderBoard();
    const fld = e.target.closest && e.target.closest("[data-dl-field]");
    if (fld && CUR) { ev({ type: "field", field: fld.dataset.dlField, value: fld.value.trim() }, "Mandato atualizado"); return; }
    const dc = e.target.closest && e.target.closest("[data-dl-doc]");
    if (dc && CUR) { ev({ type: "doc", did: dc.dataset.dlDoc, status: dc.value }, dc.value === "recebido" ? "Documento recebido" : ""); return; }
    const by = e.target.closest && e.target.closest("[data-dl-buyer]");
    if (by && CUR) {
      const p = { type: "buyer", bid: by.dataset.dlBuyer }; p[by.dataset.k] = by.value.trim();
      ev(p, by.dataset.k === "status" ? "Status do comprador atualizado" : "");
    }
  });
  document.addEventListener("submit", (e) => {
    const f = e.target.closest && e.target.closest("[data-dl-form]"); if (!f) return;
    e.preventDefault();
    const text = (f.text.value || "").trim(); if (!text) { f.text.focus(); return; }
    if (f.dataset.dlForm === "task") ev({ type: "task", text, due: f.due.value }, "Próximo passo adicionado");
    else if (f.dataset.dlForm === "buyer") ev({ type: "buyer", name: text, tipo: f.tipo.value, status: "lista" }, "Comprador adicionado");
    else if (f.dataset.dlForm === "doc") ev({ type: "doc", text, area: f.area.value, status: "pendente" }, "Documento na lista");
    else ev({ type: "note", text }, "Nota salva");
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && $("#ppModal")) { e.stopPropagation(); $("#ppModal").__close(); return; }
    if (e.key === "Escape" && $("#ppNewDlg")) { e.stopPropagation(); $("#ppNewDlg").remove(); return; }
    if (e.key === "Escape" && !$("#dealOv").classList.contains("hidden")) {
      const p = $("#dlPicker"); if (p && !p.classList.contains("hidden")) { p.classList.add("hidden"); e.stopPropagation(); return; }
      e.stopPropagation(); closeDeal(); return;
    }
    const c = e.target.closest && e.target.closest(".pp-card");
    if (c && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openDeal({ id: c.dataset.id }); }
    if (c && e.altKey && (e.key === "ArrowRight" || e.key === "ArrowLeft") && BOARD) {   // Alt+← / Alt+→ muda a etapa
      e.preventDefault();
      const d = BOARD.deals.find((x) => x.id === c.dataset.id), i = BOARD.stages.findIndex((s) => s.id === d.stage);
      const n = BOARD.stages[i + (e.key === "ArrowRight" ? 1 : -1)]; if (n) moveStage(d.id, n.id).then(() => { const x = document.querySelector(`.pp-card[data-id="${CSS.escape(d.id)}"]`); if (x) x.focus(); });
    }
  }, true);
  const s = $("#ppSearch"); if (s) s.addEventListener("input", () => renderBoard());

  // id curto deste computador (para mostrar "apagar" só nas notas que eu escrevi)
  api("/api/pipeline/me").then((r) => { window.__ppMachine = r.machine || ""; }).catch(() => {});
})();
