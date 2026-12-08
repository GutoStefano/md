/* Revisar o Scorecard: a equipe lê por que a IA marcou cada critério e, se discordar, troca a resposta (Y, N ou ?)
   com o motivo. Cada ajuste fica registrado com nome e data, vai para a equipe pelo pipeline e o PDF é refeito com
   "Ajustado pelo comitê" (app/ajustes.py). A decisão Pass ou Further explore fica no topo (static/decisao.js).
   Qualquer [data-revisar="arquivo"] abre a janela. Depois de salvar, dispara o evento "ajustes" na janela. */
(function () {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const quando = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ""); return m ? `${m[3]}/${m[2]}/${m[1]}` : ""; };
  const CERT = { alta: "Certeza alta", media: "Certeza média", baixa: "Certeza baixa" };
  const OPS = [["Y", "Atende à regra"], ["N", "Não atende"], ["?", "Sem base para decidir"]];
  const FILTROS = [["todos", "Todos"], ["baixa", "Certeza baixa"], ["q", "Com ?"], ["aj", "Ajustados"]];
  let ov = null, arquivo = "", E = null, novo = {}, filtro = "todos", salvando = false, salvo = "", erro = "";

  // ---------------------------------------------------------------- dados
  const mudou = (it) => Object.prototype.hasOwnProperty.call(novo, it.criterio) && novo[it.criterio].resposta !== it.resposta;
  const pendentes = () => (E ? E.itens.filter(mudou) : []);
  const atual = (it) => (mudou(it) ? novo[it.criterio].resposta : it.resposta);

  async function carregar() {
    const r = await fetch("/api/revisao?arquivo=" + encodeURIComponent(arquivo));
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || "Não consegui abrir a revisão desta análise.");
    E = d;
  }

  // ---------------------------------------------------------------- tela
  function linha(it) {
    const r = atual(it), aj = it.ajuste, ch = mudou(it);
    const ops = OPS.map(([o, t]) => `<button type="button" class="rv-op${r === o ? " on" : ""}${it.ia === o ? " ia" : ""}" data-rv-op="${esc(o)}" data-rv-c="${esc(it.criterio)}" title="${esc(t)}${it.ia === o ? " · resposta da IA" : ""}" aria-pressed="${r === o}">${esc(o)}</button>`).join("");
    const extras = [];
    if (it.valor) extras.push(`<span class="rv-x"><b>Número da empresa:</b> ${esc(it.valor)}</span>`);
    if (it.falta) extras.push(`<span class="rv-x falta"><b>O que falta:</b> ${esc(it.falta)}</span>`);
    if (it.mudaria) extras.push(`<span class="rv-x"><b>Mudaria a resposta:</b> ${esc(it.mudaria)}</span>`);
    if (it.dado) extras.push(`<span class="rv-x dado"><b>Dado do MergeDesk:</b> ${esc(it.dado)}</span>`);
    if (it.confira) extras.push(`<span class="rv-x falta"><b>${esc(it.confira)}</b></span>`);
    const reg = aj && !ch ? `<div class="rv-aj">Ajustado: ${esc(aj.de)} → ${esc(aj.para)} · ${esc(aj.por || "alguém da equipe")}${quando(aj.em) ? " em " + quando(aj.em) : ""}${aj.nota ? " · " + esc(aj.nota) : ""}
        <button type="button" class="rv-link" data-rv-volta="${esc(it.criterio)}">Voltar à resposta da IA (${esc(it.ia)})</button></div>` : "";
    const nota = ch ? `<div class="rv-nota-w"><label>${r === it.ia ? "Voltar à resposta da IA. Comentário (opcional):" : `Por que ${esc(it.resposta)} → ${esc(r)}? <em>Obrigatório: aparece no relatório.</em>`}</label>
        <textarea class="rv-nota" rows="2" maxlength="300" data-rv-nota="${esc(it.criterio)}" placeholder="Ex.: o vendedor confirmou na call que o maior cliente é 12% da receita.">${esc(novo[it.criterio].nota || "")}</textarea></div>` : "";
    return `<div class="rv-it${ch ? " mudou" : ""}${aj ? " ajustado" : ""}" data-rv-it="${esc(it.criterio)}">
      <div class="rv-c">
        <b>${esc(it.rotulo)}</b>
        ${it.regua_fundo ? '<span class="rv-tag">régua do fundo</span>' : ""}
        <span class="rv-ct ${esc(it.certeza)}">${esc(CERT[it.certeza] || "Certeza não informada")}</span>
        ${it.regra ? `<details class="rv-regra"><summary>Regra</summary><p>${esc(it.regra)}</p></details>` : ""}
      </div>
      <div class="rv-ops" role="group" aria-label="Resposta para ${esc(it.rotulo)}">${ops}<small>IA: ${esc(it.ia)}</small></div>
      <div class="rv-t">${reg}<p>${esc(it.justificativa || "Não informado no material.")}</p>${extras.join("")}${nota}</div>
    </div>`;
  }

  function contagem(f) {
    if (!E) return 0;
    if (f === "baixa") return E.itens.filter((i) => i.certeza === "baixa").length;
    if (f === "q") return E.itens.filter((i) => atual(i) === "?").length;
    if (f === "aj") return E.itens.filter((i) => i.ajuste || mudou(i)).length;
    return E.itens.length;
  }
  function visivel(it) {
    if (filtro === "baixa") return it.certeza === "baixa";
    if (filtro === "q") return atual(it) === "?";
    if (filtro === "aj") return !!it.ajuste || mudou(it);
    return true;
  }

  function corpo() {
    const grupos = {};
    E.itens.filter(visivel).forEach((it) => (grupos[it.grupo] = grupos[it.grupo] || []).push(it));
    const nomes = { "Industry Criteria": "Indústria", "Financial Criteria": "Financeiro", "Business Criteria": "Negócio", "Fund Criteria": "Limites do fundo" };
    const html = Object.entries(grupos).map(([g, its]) => `<div class="rv-g"><h4>${esc(nomes[g] || g)}</h4>${its.map(linha).join("")}</div>`).join("");
    return html || `<div class="rv-vazio">Nenhum critério neste filtro.</div>`;
  }

  function cabecalho() {
    const db = E.deal_breakers || [];
    const dec = window.decisaoHtml ? window.decisaoHtml({ file: arquivo, decisao: E.decisao }) : "";
    const alerta = db.length >= (E.alerta || 99);
    return `<div class="rv-h">
        <div><h3 id="rvTit">Revisar o Scorecard</h3><div class="rv-sub">${esc([...new Set([E.projeto, E.empresa].filter(Boolean))].join(" · "))}</div></div>
        <div class="rv-dec"><span>Decisão do comitê</span>${dec}</div>
        <button type="button" class="rv-x-btn" data-rv-fechar aria-label="Fechar">${window.ic ? window.ic("x", 18) : "×"}</button>
      </div>
      <p class="rv-lead">Leia por que a IA marcou cada critério. Se discordar, troque a resposta e diga o motivo: o ajuste fica registrado com o seu nome e a data, vai para a equipe e o PDF é refeito. A IA não decide o deal.</p>
      <div class="rv-db${alerta ? " alerta" : ""}">${db.length
        ? `<b>Deal-breakers da tese acionados: ${db.length} de ${E.n_deal_breakers}</b> · ${esc(db.join("; "))}${alerta ? " · acima do limite de alerta da tese" : ""}`
        : `<b>Nenhum deal-breaker da tese acionado</b> (de ${E.n_deal_breakers} ligados)`}</div>
      <div class="rv-fil" role="tablist">${FILTROS.map(([f, t]) => `<button type="button" class="iv-chip sm${filtro === f ? " on" : ""}" data-rv-fil="${f}">${t} <span>${contagem(f)}</span></button>`).join("")}</div>`;
  }

  function rodape() {
    const n = pendentes().length;
    // avisos aqui no rodapé, não em toast: o toast fica no canto de baixo, em cima do botão Salvar
    const st = erro ? `<div class="rv-st err" role="alert">${esc(erro)}</div>`
      : `<div class="rv-st${!n && salvo ? " ok" : ""}" aria-live="polite">${n ? `${n} ${n === 1 ? "mudança não salva" : "mudanças não salvas"}` : esc(salvo)}</div>`;
    return `${st}
      <button type="button" class="dlg-b dlg-cancel" data-rv-fechar>${n ? "Descartar" : "Fechar"}</button>
      <button type="button" class="dlg-b dlg-ok" data-rv-salvar${n && !salvando ? "" : " disabled"}>${salvando ? "Salvando…" : "Salvar ajustes"}</button>`;
  }

  function pintar(manterScroll) {
    if (!ov || !E) return;
    const sc = ov.querySelector(".rv-body");
    const top = manterScroll && sc ? sc.scrollTop : 0;
    ov.querySelector(".rv-top").innerHTML = cabecalho();
    ov.querySelector(".rv-body").innerHTML = corpo();
    ov.querySelector(".rv-foot").innerHTML = rodape();
    if (manterScroll) ov.querySelector(".rv-body").scrollTop = top;
  }
  const pintarRodape = () => { if (ov) ov.querySelector(".rv-foot").innerHTML = rodape(); };

  // ---------------------------------------------------------------- abrir, fechar e salvar
  async function abrir(arq) {
    if (ov) await fechar(true);
    arquivo = arq; E = null; novo = {}; filtro = "todos"; salvando = false; salvo = ""; erro = "";
    ov = document.createElement("div");
    ov.className = "rv-ov";
    ov.innerHTML = `<div class="rv" role="dialog" aria-modal="true" aria-labelledby="rvTit">
        <div class="rv-top"><div class="rv-h"><h3 id="rvTit">Revisar o Scorecard</h3></div></div>
        <div class="rv-body"><div class="rv-load">Carregando…</div></div>
        <div class="rv-foot"></div></div>`;
    document.body.appendChild(ov);
    requestAnimationFrame(() => ov && ov.classList.add("on"));
    document.addEventListener("keydown", tecla, true);
    try { await carregar(); pintar(false); }
    catch (e) {
      ov.querySelector(".rv-body").innerHTML = `<div class="rv-vazio">${esc(e.message)}</div>`;
      ov.querySelector(".rv-foot").innerHTML = `<button type="button" class="dlg-b dlg-cancel" data-rv-fechar>Fechar</button>`;
    }
  }

  async function fechar(forcar) {
    if (!ov) return true;
    if (!forcar && pendentes().length && window.dlgConfirmar) {
      const ok = await window.dlgConfirmar({ titulo: "Descartar os ajustes?", texto: "Você mudou respostas e não salvou. Fechar descarta essas mudanças.", ok: "Descartar", perigo: true });
      if (!ok) return false;
    }
    const o = ov; ov = null; E = null; novo = {};
    document.removeEventListener("keydown", tecla, true);
    o.classList.remove("on");
    setTimeout(() => o.remove(), 150);
    return true;
  }

  async function salvar() {
    const itens = pendentes().map((it) => ({ criterio: it.criterio, resposta: novo[it.criterio].resposta, nota: (novo[it.criterio].nota || "").trim() }));
    const semMotivo = pendentes().filter((it) => novo[it.criterio].resposta !== it.ia && (novo[it.criterio].nota || "").trim().length < 3);
    if (semMotivo.length) {
      const el = ov.querySelector(`[data-rv-nota="${CSS.escape(semMotivo[0].criterio)}"]`);
      erro = `Diga o motivo do ajuste em ${semMotivo.map((i) => i.rotulo).join(", ")}: ele aparece no relatório.`;
      pintarRodape();
      if (el) { el.classList.add("erro"); el.focus(); }
      return;
    }
    salvando = true; erro = ""; pintarRodape();
    try {
      const r = await fetch("/api/ajustes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ arquivo, itens }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || d.error || "Não consegui salvar os ajustes. Tente de novo.");
      novo = {};
      await carregar();
      salvando = false; salvo = "Salvo com o seu nome. O PDF está sendo refeito."; pintar(true);
      window.dispatchEvent(new CustomEvent("ajustes", { detail: d }));
    } catch (e) {
      salvando = false; erro = e.message; pintarRodape();
    }
  }

  function tecla(e) {
    if (!ov || document.querySelector(".dlg-ov")) return;      // uma janela de confirmação por cima cuida da tecla
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); fechar(false); }
  }

  // ---------------------------------------------------------------- eventos
  document.addEventListener("click", (e) => {
    const ab = e.target.closest("[data-revisar]");
    if (ab) { e.preventDefault(); e.stopPropagation(); abrir(ab.dataset.revisar); return; }
    if (!ov || !ov.contains(e.target)) return;
    if (e.target.closest("[data-rv-fechar]")) { fechar(false); return; }
    if (e.target.closest("[data-rv-salvar]")) { if (!salvando) salvar(); return; }
    const f = e.target.closest("[data-rv-fil]");
    if (f) { filtro = f.dataset.rvFil; pintar(false); return; }
    const op = e.target.closest("[data-rv-op]");
    if (op) {
      const it = E.itens.find((x) => x.criterio === op.dataset.rvC);
      if (!it) return;
      const v = op.dataset.rvOp;
      salvo = ""; erro = "";
      if (v === it.resposta) delete novo[it.criterio];
      else novo[it.criterio] = { resposta: v, nota: (novo[it.criterio] || {}).nota || "" };
      pintar(true);
      const nt = ov.querySelector(`[data-rv-nota="${CSS.escape(it.criterio)}"]`);
      if (nt) nt.focus();
      return;
    }
    const vt = e.target.closest("[data-rv-volta]");
    if (vt) {
      const it = E.itens.find((x) => x.criterio === vt.dataset.rvVolta);
      if (it) { novo[it.criterio] = { resposta: it.ia, nota: "" }; pintar(true); }
    }
  }, true);
  document.addEventListener("input", (e) => {
    const t = e.target.closest && e.target.closest("[data-rv-nota]");
    if (!t || !ov) return;
    const c = t.dataset.rvNota;
    if (novo[c]) novo[c].nota = t.value;
    t.classList.remove("erro");
    if (erro) { erro = ""; pintarRodape(); }
  });
  document.addEventListener("mousedown", (e) => { if (ov && e.target === ov) fechar(false); });
  // decisão registrada pela janela de decisão (por cima desta): atualiza o topo
  window.addEventListener("decisao", (e) => {
    if (!ov || !E) return;
    const d = e.detail || {};
    if (arquivo.replace(/\.[^.]+$/, "") !== d.ref) return;
    E.decisao = d.decisao ? { ...d, auto: false } : null;
    ov.querySelector(".rv-top").innerHTML = cabecalho();
  });
  window.abrirRevisao = abrir;
})();
