/* Brokers: boutiques de M&A que mandam deals. Lista com a fila de follow-up (90 dias sem conversa), registro rápido de
   cada contato e a ficha da boutique (gaveta lateral, mesmo visual da pasta do deal). Dados de /api/brokers. */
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
  // copia para a área de transferência (no app e no navegador); sem a API moderna, usa o jeito antigo
  async function copiar(texto, msg) {
    let ok = false;
    try { await navigator.clipboard.writeText(texto); ok = true; } catch (e) {}
    if (!ok) {
      const ta = document.createElement("textarea");
      ta.value = texto; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      try { ok = document.execCommand("copy"); } catch (e) {}
      ta.remove();
    }
    toast(ok ? msg : "Não consegui copiar. Selecione o texto e copie com Ctrl+C.", ok ? "ok" : "err");
  }
  const abrir = (url) => fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url }) }).catch(() => {});

  const hoje = () => { const x = new Date(); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };
  const fmtD = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
  const diasDesde = (iso) => Math.round((Date.parse(hoje() + "T12:00:00") - Date.parse(iso.slice(0, 10) + "T12:00:00")) / 864e5);
  const desde = (iso) => { const n = diasDesde(iso); return n <= 0 ? "hoje" : n === 1 ? "ontem" : `há ${n} dias`; };
  const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;
  const CANAL_IC = { email: "mail", whatsapp: "chat", ligacao: "phone", linkedin: "users", reuniao: "calendar", evento: "star" };

  let BK = null, CUR = null, NOVO = false, EDIT = false, LIMITE = 50, ABERTO = null;
  const F = { fila: "", uf: "", dono: "", ordem: "urgencia", ocultas: false, q: "" };
  try { Object.assign(F, JSON.parse(localStorage.getItem("sfBkFiltro") || "{}"), { q: "", ocultas: false }); delete F.foco; } catch (e) {}
  const salvarFiltro = () => { try { localStorage.setItem("sfBkFiltro", JSON.stringify({ fila: F.fila, uf: F.uf, dono: F.dono, ordem: F.ordem })); } catch (e) {} };

  // ------------------------------------------------------------ dados
  async function loadBrokers(silencioso) {
    const body = $("#bkBody"); if (!body) return;
    try {
      BK = await api("/api/brokers");
    } catch (e) {
      if (!silencioso) body.innerHTML = `<div class="run-error">${esc(e.message)}</div>`;
      return;
    }
    const pt = $("#bkPrazoTxt"); if (pt) pt.textContent = plural(BK.prazo_padrao, "dia", "dias");
    render();
    if (CUR) { const b = porId(CUR); if (b) renderDrawer(b); }
  }
  window.loadBrokers = loadBrokers;
  const porId = (id) => (BK && BK.brokers.find((b) => b.id === id)) || null;
  function trocar(b) {                       // a API devolve a boutique atualizada: troca na lista e recarrega a fila em seguida
    if (!BK || !b || !b.id) return;
    if (b.excluida) { BK.brokers = BK.brokers.filter((x) => x.id !== b.id); render(); loadBrokers(true); return; }
    const i = BK.brokers.findIndex((x) => x.id === b.id);
    if (i >= 0) BK.brokers[i] = b; else BK.brokers.unshift(b);
    render(); if (CUR === b.id) renderDrawer(b);
    loadBrokers(true);
  }

  // ------------------------------------------------------------ lista
  const KPIS = () => [
    ["vencido", "Recontatar agora", `${BK.prazo_padrao} dias ou mais sem conversa`, BK.conta.vencido],
    ["semana", "Nos próximos 7 dias", "O follow-up vence esta semana", BK.conta.semana],
    ["aguardando", "Aguardando resposta", "Você escreveu e não responderam", BK.conta.aguardando_total],
    ["nunca", "Ainda não contatadas", BK.n_padrao ? "Comece pela lista que já vem no app" : "Cadastradas e sem nenhum contato", BK.conta.nunca],
    ["deals", "Mandaram deals", "Teasers e deals recebidos", BK.conta.com_deals],
  ];
  function filtrar() {
    const q = (F.q || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
    let l = BK.brokers.filter((b) => (F.ocultas ? b.oculta : !b.oculta));
    if (F.fila === "aguardando") l = l.filter((b) => b.aguardando_dias != null && b.status !== "pausada");
    else if (F.fila === "deals") l = l.filter((b) => b.n_deals || b.teasers);
    else if (F.fila) l = l.filter((b) => b.fila === F.fila);
    if (F.uf) l = l.filter((b) => b.uf === F.uf);
    if (F.dono === "__eu") l = l.filter((b) => b.owner && b.owner === BK.me);
    else if (F.dono === "__sem") l = l.filter((b) => !b.owner);
    else if (F.dono) l = l.filter((b) => b.owner === F.dono);
    if (q) l = l.filter((b) => q.split(/\s+/).every((p) => b.busca.includes(p)));
    if (F.ordem === "nome") l = [...l].sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
    else if (F.ordem === "deals") l = [...l].sort((a, b) => (b.teasers - a.teasers) || (b.n_avancou - a.n_avancou) || a.nome.localeCompare(b.nome, "pt-BR"));
    else if (F.ordem === "recente") l = [...l].sort((a, b) => (b.ultima || "").localeCompare(a.ultima || "") || a.nome.localeCompare(b.nome, "pt-BR"));
    else if (F.fila === "aguardando") l = [...l].sort((a, b) => b.aguardando_dias - a.aguardando_dias);
    return l;
  }
  function selo(b) {
    if (b.status === "pausada") return `<span class="bk-due off">${icon("pause", 12)} Pausada</span>`;
    if (b.fila === "nunca") return `<span class="bk-due new">Nunca contatada</span>`;
    const n = b.dias_proximo;
    if (b.fila === "vencido") return `<span class="bk-due late" title="Follow-up era em ${fmtD(b.proximo)}">Vencido há ${plural(-n, "dia", "dias")}</span>`;
    if (n === 0) return `<span class="bk-due soon">Follow-up hoje</span>`;
    return `<span class="bk-due ${b.fila === "semana" ? "soon" : ""}" title="${fmtD(b.proximo)}">Em ${plural(n, "dia", "dias")}</span>`;
  }
  const espera = (b) => (b.aguardando_dias != null && b.status !== "pausada"
    ? `<small class="bk-wait">${icon("clock", 11)} sem resposta ${b.aguardando_dias <= 0 ? "desde hoje" : "há " + plural(b.aguardando_dias, "dia", "dias")}</small>` : "");
  // LinkedIn da boutique; sem ele, o site; sem os dois, a busca da empresa no LinkedIn (acha a página num clique)
  const buscaLinkedin = (nome) => "https://www.linkedin.com/search/results/companies/?keywords=" + encodeURIComponent(nome);
  const dominio = (u) => u.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
  function linkPrincipal(b) {
    if (b.linkedin) return `<button type="button" class="bk-link" data-bk-url="${esc(b.linkedin)}" title="Abrir a página no LinkedIn">${icon("linkedin", 12)} LinkedIn</button>`;
    if (b.site) return `<button type="button" class="bk-link" data-bk-url="${esc(b.site)}" title="Abrir o site">${icon("external", 12)} ${esc(dominio(b.site))}</button>`;
    return `<button type="button" class="bk-link busca" data-bk-url="${esc(buscaLinkedin(b.nome))}" title="Procurar a empresa no LinkedIn">${icon("linkedin", 12)} Procurar no LinkedIn</button>`;
  }
  function linha(b) {
    const u = b.ultimo;
    const ult = u ? `<span class="bk-ult">${icon(u.dir === "in" ? "inbox" : "send", 13)} ${u.dir === "in" ? "Recebi" : "Enviei"} · ${esc(u.canal_label)}</span><small>${desde(u.dia)}</small>`
      : `<span class="bk-ult none">Sem contato registrado</span>`;
    const fluxo = b.teasers ? `<b>${b.teasers}</b> <small>${b.teasers === 1 ? "recebido" : "recebidos"}${b.n_avancou ? ` · ${b.n_avancou} avançou` : ""}</small>` : `<span class="bk-dash">—</span>`;
    const local = [b.cidade, b.uf].filter(Boolean).join(" · ");
    return `<div class="bk-row${ABERTO === b.id ? " open" : ""}${b.oculta ? " oculta" : ""}" data-bk="${esc(b.id)}" role="button" tabindex="0" aria-label="Abrir ${esc(b.nome)}">
      <div class="bk-c bk-nome"><b>${esc(b.nome)}</b>
        ${linkPrincipal(b)}
        <small>${esc(local || b.tipo_label)}${b.owner ? ` · ${icon("user", 11)} ${esc(b.owner)}` : ""}</small>
</div>
      <div class="bk-c bk-ultc">${ult}</div>
      <div class="bk-c bk-follow">${selo(b)}${espera(b)}</div>
      <div class="bk-c bk-fluxo">${fluxo}</div>
      <div class="bk-c bk-acao"><button type="button" class="cta small ghost" data-bk-quick="${esc(b.id)}" aria-expanded="${ABERTO === b.id}">${icon("note", 14)} Registrar</button>
        <button type="button" class="bk-del" data-bk-del="${esc(b.id)}" title="Excluir da lista" aria-label="Excluir ${esc(b.nome)} da lista">${icon("trash", 15)}</button></div>
    </div>${ABERTO === b.id ? `<div class="bk-quickrow">${composer(b, "lista")}</div>` : ""}`;
  }
  function metaBar() {
    const m = BK.meta; if (!m) return "";
    const pct = Math.min(100, Math.round(m.feitas / Math.max(1, m.alvo) * 100)), ok = m.feitas >= m.alvo;
    const resto = ok ? "Meta batida. Bom trabalho." : `${m.faltam === 1 ? "Falta 1 boutique" : `Faltam ${m.faltam} boutiques`} · ${m.dias_restantes ? "a semana vai até domingo" : "a semana termina hoje"}`;
    return `<div class="bk-meta${ok ? " ok" : ""}">
      <div class="bk-meta-t"><b>Meta da semana</b><span><b>${m.feitas}</b> de ${m.alvo} boutiques contatadas${m.minhas && m.minhas !== m.feitas ? ` · ${m.minhas} por você` : ""}</span></div>
      <div class="bk-meta-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${m.alvo}" aria-valuenow="${m.feitas}" aria-label="Meta da semana"><i style="width:${pct}%"></i></div>
      <small>${resto}</small>
      <button type="button" class="lic-link" data-bk-metaaj>mudar a meta</button>
    </div>`;
  }
  function render() {
    const body = $("#bkBody"); if (!body || !BK) return;
    const kp = KPIS().map(([k, t, s, n]) => `<button type="button" class="bk-kpi ${k}${F.fila === k ? " on" : ""}" data-bk-fila="${k}" aria-pressed="${F.fila === k}">
        <b>${n}</b><span>${esc(t)}</span><small>${esc(s)}</small></button>`).join("");
    const opt = (v, l, cur) => `<option value="${esc(v)}"${v === cur ? " selected" : ""}>${esc(l)}</option>`;
    const filtros = `<div class="bk-filters">
        <div class="pe-seg" role="group" aria-label="Quais boutiques mostrar">
          <button type="button" data-bk-fila=""${!F.fila ? ' class="on"' : ""}>Todas <small>${BK.brokers.filter((b) => !b.oculta).length}</small></button>
          ${F.fila ? `<button type="button" class="on" data-bk-fila="${esc(F.fila)}">${esc((KPIS().find((k) => k[0] === F.fila) || [])[1] || "")}</button>` : ""}
        </div>
        <select data-bk-f="uf" aria-label="UF">${opt("", "Todas as UFs", F.uf)}${BK.ufs.map((u) => opt(u, u, F.uf)).join("")}</select>
        <select data-bk-f="dono" aria-label="Responsável">${opt("", "Todos os responsáveis", F.dono)}${opt("__eu", "Sou o responsável", F.dono)}${opt("__sem", "Sem responsável", F.dono)}${BK.donos.filter((d) => d !== BK.me).map((d) => opt(d, d, F.dono)).join("")}</select>
        <select data-bk-f="ordem" aria-label="Ordem">${opt("urgencia", "Ordem: mais urgentes", F.ordem)}${opt("recente", "Ordem: último contato", F.ordem)}${opt("deals", "Ordem: mais deals", F.ordem)}${opt("nome", "Ordem: nome", F.ordem)}</select>
        ${BK.conta.ocultas ? `<label class="pp-check"><input type="checkbox" data-bk-ocultas${F.ocultas ? " checked" : ""} /><span>Ver ocultas (${BK.conta.ocultas})</span></label>` : ""}
      </div>`;
    const l = filtrar();
    let lista;
    if (!BK.brokers.length) {
      lista = `<div class="bk-empty"><div class="empty-ic">${icon("users", 22)}</div><b>Nenhuma boutique ainda</b>
        <span>Adicione a primeira ou importe a sua planilha de brokers (CSV ou Excel).</span>
        <div><button type="button" class="cta small" data-bk-novo>${icon("building", 14)} Adicionar boutique</button>
        <button type="button" class="cta small ghost" data-bk-importar>${icon("upload", 14)} Importar planilha</button></div></div>`;
    } else if (!l.length) {
      lista = `<div class="bk-empty"><b>Nenhuma boutique neste filtro</b><span>${F.fila === "vencido" ? "Nenhum follow-up atrasado. Bom trabalho." : "Tente outro filtro ou limpe a busca."}</span>
        <div><button type="button" class="cta small ghost" data-bk-limpar>Limpar filtros</button></div></div>`;
    } else {
      lista = `<div class="bk-list" role="list">
        <div class="bk-head" aria-hidden="true"><span>Boutique</span><span>Último contato</span><span>Follow-up</span><span>Deals</span><span></span></div>
        ${l.slice(0, LIMITE).map(linha).join("")}</div>
        ${l.length > LIMITE ? `<div class="bk-more"><button type="button" class="cta small ghost" data-bk-mais>Mostrar mais ${Math.min(50, l.length - LIMITE)} de ${l.length - LIMITE}</button></div>` : ""}`;
    }
    body.innerHTML = `${metaBar()}<div class="bk-kpis">${kp}</div>${BK.brokers.length ? filtros : ""}${lista}`;
    const qi = $(".bk-quickrow input[name=resumo]", body); if (qi) qi.focus({ preventScroll: true });
  }

  // ------------------------------------------------------------ registro rápido (na lista e na ficha)
  function composer(b, onde) {
    const cs = BK.canais.map((c, i) => `<button type="button" class="bk-chip${i === 0 ? " on" : ""}" data-canal="${c.id}">${icon(CANAL_IC[c.id] || "chat", 13)} ${esc(c.label)}</button>`).join("");
    const contatos = b.contatos.length ? `<label class="bk-f">Com quem<select name="cid"><option value="">Não informar</option>${b.contatos.map((c) => `<option value="${esc(c.cid)}">${esc(c.nome)}${c.cargo ? " · " + esc(c.cargo) : ""}</option>`).join("")}</select></label>` : "";
    return `<div class="bk-comp" data-bid="${esc(b.id)}" data-onde="${onde}">
      <div class="bk-comp-top">
        <div class="pe-seg bk-dir" role="group" aria-label="Quem fez o contato"><button type="button" class="on" data-dir="out">${icon("send", 13)} Enviei</button><button type="button" data-dir="in">${icon("inbox", 13)} Recebi</button></div>
        <div class="bk-chips" role="group" aria-label="Canal">${cs}</div>
      </div>
      <div class="bk-comp-mid">
        <input type="text" name="resumo" maxlength="1500" placeholder="O que foi conversado (opcional)" />
        <label class="bk-f bk-fdia">Data<input type="date" name="dia" value="${hoje()}" max="${hoje()}" /></label>
        ${contatos}
      </div>
      <label class="pp-check bk-teaser"><input type="checkbox" name="teaser" /><span>Recebi um teaser ou um deal desta boutique</span></label>
      <div class="bk-teaser-box hidden">
        <input type="text" name="empresa" maxlength="120" placeholder="Nome da empresa (ou o codinome do projeto)" />
        <label class="pp-check"><input type="checkbox" name="criar" checked /><span>Criar no pipeline, na etapa <b>Teaser</b></span></label>
      </div>
      <div class="bk-comp-foot">
        <span class="bk-comp-dica">${b.aguardando_dias != null ? "Um contato recebido marca como respondido o que você enviou antes." : `O próximo follow-up passa a ser daqui a ${plural(b.prazo, "dia", "dias")}.`}</span>
        ${onde === "lista" ? `<button type="button" class="cta small ghost" data-bk-cancel>Cancelar</button>` : ""}
        <button type="button" class="cta small" data-bk-save>${icon("check", 14)} Registrar contato</button>
      </div>
    </div>`;
  }
  async function salvarContato(box) {
    const bid = box.dataset.bid, b = porId(bid); if (!b) return;
    const v = (n) => { const e = $(`[name=${n}]`, box); return e ? (e.type === "checkbox" ? e.checked : e.value.trim()) : ""; };
    const teaser = v("teaser");
    if (teaser && v("criar") && !v("empresa")) { toast("Informe o nome da empresa do teaser para criar o deal.", "err"); $("[name=empresa]", box).focus(); return; }
    const payload = { bid, dir: ($(".bk-dir .on", box) || {}).dataset ? $(".bk-dir .on", box).dataset.dir : "out",
      canal: ($(".bk-chip.on", box) || { dataset: { canal: "email" } }).dataset.canal, dia: v("dia") || hoje(), resumo: v("resumo"),
      cid: v("cid"), tipo: teaser ? "teaser" : "contato", empresa: teaser ? v("empresa") : "", criar_deal: !!(teaser && v("criar")) };
    const bt = $("[data-bk-save]", box); bt.disabled = true;
    try {
      const nb = await api("/api/brokers/registrar", payload);
      if (box.dataset.onde === "lista") ABERTO = null;
      trocar(nb);
      toast(payload.criar_deal ? `Contato registrado e ${payload.empresa} entrou no pipeline em Teaser` :
        `Contato registrado. Próximo follow-up em ${fmtD(nb.proximo)}`, "ok");
      if (payload.criar_deal && window.loadPipeline && document.querySelector("#tab-pipeline.active")) window.loadPipeline(true);
    } catch (e) { toast(e.message, "err"); bt.disabled = false; }
  }

  // ------------------------------------------------------------ ficha da boutique (gaveta)
  function campoEd(nome, label, valor, extra = "") {
    return `<label class="bk-f"><span>${esc(label)}</span><input type="text" name="${nome}" value="${esc(valor || "")}" ${extra} /></label>`;
  }
  function formDados(b) {
    const ufs = ["", "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"];
    return `<form class="bk-form" data-bk-form>
      ${campoEd("nome", "Nome da boutique", b.nome, 'required maxlength="120" autocomplete="off"')}
      <label class="bk-f"><span>Tipo</span><select name="tipo"><option value="">Não informado</option>${BK.tipos.map((t) => `<option value="${t.id}"${t.id === (b.tipo || "") ? " selected" : ""}>${esc(t.label)}</option>`).join("")}</select></label>
      ${campoEd("site", "Site", b.site, 'placeholder="boutique.com.br" maxlength="200"')}
      ${campoEd("linkedin", "LinkedIn da empresa", b.linkedin, 'placeholder="linkedin.com/company/…" maxlength="200"')}
      ${campoEd("cidade", "Cidade", b.cidade, 'maxlength="120"')}
      <label class="bk-f"><span>UF</span><select name="uf">${ufs.map((u) => `<option value="${u}"${u === (b.uf || "") ? " selected" : ""}>${u || "—"}</option>`).join("")}</select></label>
      ${campoEd("ticket", "Tamanho dos deals", b.ticket, 'placeholder="ex.: R$ 20 a 200 milhões" maxlength="120"')}
      ${campoEd("email", "E-mail geral", b.email, 'placeholder="contato@boutique.com.br" maxlength="120"')}
      ${campoEd("telefone", "Telefone geral", b.telefone, 'maxlength="40"')}
      <div class="bk-form-foot"><button type="button" class="cta small ghost" data-bk-edit-cancel>Cancelar</button>
        <button type="submit" class="cta small">${icon("check", 14)} ${NOVO ? "Adicionar boutique" : "Salvar dados"}</button></div>
    </form>`;
  }
  function statusTxt(b) {
    if (b.status === "pausada") return `<b>Pausada.</b> Sem lembretes de follow-up até voltar a ativa.`;
    if (b.fila === "nunca") return `<b>Ainda sem contato.</b> Registre o primeiro para começar a contar os ${plural(b.prazo, "dia", "dias")}.`;
    if (b.fila === "vencido") return `<b>Recontatar agora.</b> O follow-up era em ${fmtD(b.proximo)}: ${plural(diasDesde(b.ultima), "dia", "dias")} sem conversa.`;
    return `<b>Próximo follow-up em ${fmtD(b.proximo)}</b> (${b.dias_proximo === 0 ? "hoje" : "em " + plural(b.dias_proximo, "dia", "dias")}). Última conversa ${desde(b.ultima)}.` +
      (b.aguardando_dias != null ? ` Você escreveu e ainda não responderam (${b.aguardando_dias <= 0 ? "desde hoje" : "há " + plural(b.aguardando_dias, "dia", "dias")}).` : "");
  }
  function historico(b) {
    if (!b.historico.length) return `<p class="dl-empty">Nenhum contato registrado ainda.</p>`;
    const nomeC = (cid) => { const c = b.contatos.find((x) => x.cid === cid); return c ? c.nome : ""; };
    return `<ul class="bk-tl">${b.historico.map((i) => {
      const canal = (BK.canais.find((c) => c.id === i.canal) || {}).label || "";
      const tag = i.tipo !== "contato" ? `<span class="bk-tag">${i.tipo === "deal" ? "Deal recebido" : "Teaser recebido"}${i.empresa ? ": " + esc(i.empresa) : ""}</span>` : "";
      const deal = i.deal_ref ? `<button type="button" class="lic-link" data-bk-deal="${esc(i.deal_ref)}">abrir no pipeline</button>` : "";
      const resp = i.dir === "out" ? (i.respondida ? `<span class="bk-ok">${icon("check", 12)} respondido em ${fmtD(i.respondida)}</span>`
        : `<button type="button" class="lic-link" data-bk-reply="${esc(i.iid)}">marcar como respondido</button>`) : "";
      return `<li class="bk-ti ${i.dir}"><span class="bk-ti-ic">${icon(CANAL_IC[i.canal] || "chat", 14)}</span>
        <div><div class="bk-ti-h"><b>${i.dir === "in" ? "Recebi" : "Enviei"} · ${esc(canal)}</b><span>${fmtD(i.dia)} · ${desde(i.dia)}</span>
          ${nomeC(i.cid) ? `<span>com ${esc(nomeC(i.cid))}</span>` : ""}${i.by ? `<span>por ${esc(i.by)}</span>` : ""}
          <button type="button" class="dl-del" data-bk-intdel="${esc(i.iid)}" title="Apagar este registro">${icon("trash", 13)}</button></div>
          ${i.resumo ? `<p>${esc(i.resumo)}</p>` : ""}${tag || resp || deal ? `<div class="bk-ti-f">${tag}${deal}${resp}</div>` : ""}</div></li>`;
    }).join("")}</ul>`;
  }
  function contatosHtml(b) {
    const lista = b.contatos.map((c) => {
      const tel = (c.telefone || "").replace(/\D/g, "");
      const links = [c.email ? `<button type="button" class="lic-link" data-bk-copy="${esc(c.email)}" title="Copiar e-mail">${icon("mail", 12)} ${esc(c.email)}</button>` : "",
        c.telefone ? `<span>${icon("phone", 12)} ${esc(c.telefone)}</span>` : "",
        tel.length >= 10 ? `<button type="button" class="lic-link" data-bk-url="https://wa.me/${tel.length <= 11 ? "55" + tel : tel}">${icon("chat", 12)} WhatsApp</button>` : "",
        c.linkedin ? `<button type="button" class="lic-link" data-bk-url="${esc(c.linkedin)}">${icon("users", 12)} LinkedIn</button>` : ""].filter(Boolean).join("");
      return `<li class="bk-ct"><div><b>${esc(c.nome)}</b>${c.cargo ? `<small>${esc(c.cargo)}</small>` : ""}</div>
        <div class="bk-ct-l">${links}</div>
        <div class="bk-ct-a"><button type="button" class="dl-del" data-bk-ctedit="${esc(c.cid)}" title="Editar">${icon("note", 13)}</button>
          <button type="button" class="dl-del" data-bk-ctdel="${esc(c.cid)}" title="Apagar contato">${icon("trash", 13)}</button></div></li>`;
    }).join("");
    return `${lista ? `<ul class="bk-cts">${lista}</ul>` : `<p class="dl-empty">Nenhuma pessoa cadastrada. Adicione quem você procura nesta boutique.</p>`}
      <form class="bk-ctform" data-bk-ctform>
        <input type="hidden" name="cid" />
        <input type="text" name="nome" placeholder="Nome" maxlength="100" required />
        <input type="text" name="cargo" placeholder="Cargo" maxlength="80" />
        <input type="text" name="email" placeholder="E-mail" maxlength="120" />
        <input type="text" name="telefone" placeholder="Telefone" maxlength="40" />
        <input type="text" name="linkedin" placeholder="LinkedIn" maxlength="200" />
        <button type="submit" class="cta small ghost">${icon("user", 14)} <span>Adicionar contato</span></button>
      </form>`;
  }
  function renderDrawer(b) {
    const p = $("#bkPanel"); if (!p) return;
    if (NOVO) {
      p.innerHTML = `<div class="dl-head"><div class="dl-title"><div class="dl-eyebrow">Nova boutique</div><h2 id="bkName">Adicionar boutique</h2>
          <div class="dl-meta">Ela entra na lista de toda a equipe. Os contatos e as conversas você registra depois, na ficha.</div></div>
        <button type="button" class="dl-x" data-bk-close aria-label="Fechar">${icon("x", 16)}</button></div>${formDados({})}`;
      const n = $("[name=nome]", p); if (n) n.focus();
      return;
    }
    const links = [b.site ? `<button type="button" class="lic-link" data-bk-url="${esc(b.site)}">${icon("external", 12)} ${esc(b.site.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""))}</button>` : "",
      b.linkedin ? `<button type="button" class="lic-link" data-bk-url="${esc(b.linkedin)}">${icon("linkedin", 12)} LinkedIn</button>`
        : `<button type="button" class="lic-link" data-bk-url="${esc(buscaLinkedin(b.nome))}" title="Procurar a empresa no LinkedIn">${icon("linkedin", 12)} Procurar no LinkedIn</button>`,
      b.email ? `<button type="button" class="lic-link" data-bk-copy="${esc(b.email)}" title="Copiar e-mail">${icon("mail", 12)} ${esc(b.email)}</button>` : "",
      b.telefone ? `<span>${icon("phone", 12)} ${esc(b.telefone)}</span>` : ""].filter(Boolean).join("");
    const local = [b.cidade, b.uf].filter(Boolean).join(" · ");
    const prazoSel = `<select data-bk-prazo aria-label="Prazo do follow-up"><option value=""${!b.prazo_proprio ? " selected" : ""}>Prazo padrão (${BK.prazo_padrao} dias)</option>${BK.prazos.map((n) => `<option value="${n}"${b.prazo_proprio && b.prazo === n ? " selected" : ""}>A cada ${n} dias</option>`).join("")}</select>`;
    const deals = b.deals.length ? `<ul class="bk-deals">${b.deals.map((d) => `<li><button type="button" class="lic-link" data-bk-deal="${esc(d.id)}">${esc(d.name)}</button><span class="bk-stage">${esc(d.stage_label || d.stage)}</span>${d.avancou ? `<span class="bk-ok">${icon("check", 12)} chegou a NDA ou além</span>` : ""}</li>`).join("")}</ul>`
      : `<p class="dl-empty">Nenhum deal desta boutique no pipeline. Quando chegar um teaser, marque no registro do contato, ou escolha a boutique no campo <b>Origem</b> da pasta do deal.</p>`;
    p.innerHTML = `<div class="dl-head">
        <div class="dl-title"><div class="dl-eyebrow">${esc(b.tipo_label)}</div>
          <h2 id="bkName">${esc(b.nome)} <button type="button" class="dl-edit" data-bk-edit title="Editar dados da boutique">${icon("note", 15)}</button></h2>
          <div class="dl-meta">${local ? `<span>${esc(local)}</span>` : ""}${b.ticket ? `<span>${esc(b.ticket)}</span>` : ""}${links}</div>
</div>
        <button type="button" class="dl-x" data-bk-close aria-label="Fechar">${icon("x", 16)}</button></div>
      ${EDIT ? formDados(b) : ""}
      <div class="bk-st ${b.status === "pausada" ? "pausada" : b.fila}">
        <p>${statusTxt(b)}</p>
        <div class="bk-st-ctl">${prazoSel}
          <select data-bk-status aria-label="Situação">${["ativa", "pausada"].map((s) => `<option value="${s}"${b.status === s ? " selected" : ""}>${s === "ativa" ? "Ativa" : "Pausada (sem lembretes)"}</option>`).join("")}</select>
          <input data-bk-owner list="bkDonos" value="${esc(b.owner)}" placeholder="Responsável na equipe" maxlength="120" autocomplete="off" />
          <datalist id="bkDonos">${[BK.me, ...BK.donos].filter((x, i, a) => x && a.indexOf(x) === i).map((d) => `<option value="${esc(d)}"></option>`).join("")}</datalist></div>
      </div>
      <div class="dl-kpis">
        <div><small>Contatos enviados</small><b>${b.n_enviados}</b></div><div><small>Recebidos</small><b>${b.n_recebidos}</b></div>
        <div><small>Teasers e deals</small><b>${b.teasers}</b></div><div><small>Chegaram a NDA ou além</small><b>${b.n_avancou}</b></div>
      </div>
      <section class="dl-sec"><h3>${icon("note", 14)} Registrar contato</h3>${composer(b, "ficha")}</section>
      <section class="dl-sec"><h3>${icon("clock", 14)} Histórico</h3>${historico(b)}</section>
      <section class="dl-sec"><h3>${icon("users", 14)} Pessoas nesta boutique</h3>${contatosHtml(b)}</section>
      <section class="dl-sec"><h3>${icon("columns", 14)} Deals e teasers desta boutique</h3>${deals}</section>
      <section class="dl-sec"><h3>${icon("note", 14)} Notas</h3>
        <textarea class="bk-notas" data-bk-notas maxlength="4000" placeholder="Como a boutique trabalha, tipo de deal que traz, combinados…">${esc(b.notas)}</textarea></section>
      <footer class="dl-foot"><span></span>
        <button type="button" class="lic-link" data-bk-hide="${b.oculta ? "0" : "1"}">${icon(b.oculta ? "eye" : "eyeOff", 14)} ${b.oculta ? "Mostrar de novo na lista" : "Ocultar da lista"}</button>
        <button type="button" class="lic-link bk-del-link" data-bk-del="${esc(b.id)}">${icon("trash", 14)} Excluir da lista</button></footer>`;
  }
  function openBroker(id) {
    const b = porId(id); if (!b) return;
    CUR = id; NOVO = false; EDIT = false;
    renderDrawer(b); mostrar();
  }
  function openNovo() { CUR = null; NOVO = true; EDIT = false; renderDrawer({}); mostrar(); }
  function mostrar() {
    const ov = $("#bkOv"); ov.classList.remove("hidden");
    document.body.classList.add("dl-open"); void ov.offsetWidth; ov.classList.add("show");
    $("#bkPanel").scrollTop = 0;
    setTimeout(() => { const x = $("#bkPanel [data-bk-close]"); if (x && !NOVO) x.focus({ preventScroll: true }); }, 60);
  }
  function fechar() {
    const ov = $("#bkOv"); if (!ov || ov.classList.contains("hidden")) return;
    ov.classList.remove("show"); document.body.classList.remove("dl-open");
    setTimeout(() => ov.classList.add("hidden"), 180); CUR = null; NOVO = false; EDIT = false;
  }
  window.openBroker = openBroker;
  const ev = async (payload, okMsg) => {
    try { const b = await api("/api/brokers/event", payload); trocar(b); if (okMsg) toast(okMsg, "ok"); return b; }
    catch (e) { toast(e.message, "err"); return null; }
  };

  async function salvarDados(form) {
    const v = Object.fromEntries(new FormData(form).entries());
    if (NOVO) {
      try { const b = await api("/api/brokers/new", v); NOVO = false; CUR = b.id; await loadBrokers(true); openBroker(b.id); toast("Boutique adicionada", "ok"); }
      catch (e) { toast(e.message, "err"); }
      return;
    }
    const b = porId(CUR); if (!b) return;
    const mud = Object.keys(v).filter((k) => String(v[k] || "") !== String(b[k] || ""));
    try {
      let nb = b;
      for (const k of mud) nb = await api("/api/brokers/event", { type: "bk_field", bid: b.id, field: k, value: v[k] });
      EDIT = false; trocar(nb); toast(mud.length ? "Dados salvos" : "Nada mudou", "ok");
    } catch (e) { toast(e.message, "err"); }
  }

  // ------------------------------------------------------------ ajustes e importação
  function renderAjustes() {
    const pop = $("#bkAjPop"); if (!pop || !BK) return;
    pop.innerHTML = `<h4>Follow-up</h4>
      <label class="bk-f"><span>Recontatar cada boutique depois de</span><select data-bk-cfgprazo>${BK.prazos.map((n) => `<option value="${n}"${n === BK.prazo_padrao ? " selected" : ""}>${n} dias sem conversa</option>`).join("")}</select></label>
      <p class="muted">Vale para as boutiques sem prazo próprio. Cada uma pode ter o seu, na ficha.</p>
      <h4>Meta da semana</h4>
      <label class="bk-f"><span>Boutiques contatadas por semana (a equipe toda)</span><select data-bk-cfgmeta>${BK.metas.concat(BK.metas.includes(BK.meta.alvo) ? [] : [BK.meta.alvo]).sort((a, b) => a - b).map((n) => `<option value="${n}"${n === BK.meta.alvo ? " selected" : ""}>${n} boutiques</option>`).join("")}</select></label>
      <p class="muted">Conta cada boutique com um "Enviei" registrado de segunda a domingo.</p>
      ${document.documentElement.classList.contains("sfa-web") ? "" : `<h4>Aviso do Windows</h4>
      <label class="pp-check"><input type="checkbox" data-bk-cfgaviso${BK.aviso_windows ? " checked" : ""} /><span>Ao abrir o app, avisar quem está para recontatar e como está a meta (um aviso por dia)</span></label>`}`;
  }
  async function importar(file) {
    if (!file) return;
    const fd = new FormData(); fd.append("file", file);
    const bt = $("#bkImport"); if (bt) bt.disabled = true;
    try {
      const r = await fetch("/api/brokers/importar", { method: "POST", body: fd });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Não consegui ler a planilha.");
      toast(`${plural(d.novas, "boutique nova", "boutiques novas")}${d.repetidas ? ` · ${d.repetidas} já estavam na lista` : ""}`, "ok");
      await loadBrokers(true);
    } catch (e) { toast(e.message, "err"); }
    finally { if (bt) bt.disabled = false; $("#bkFile").value = ""; }
  }

  // ------------------------------------------------------------ eventos
  document.addEventListener("click", async (e) => {
    const t = e.target;
    if (!t.closest) return;
    const inBk = t.closest("#tab-brokers, #bkOv");
    if (t.closest("#bkNew") || t.closest("[data-bk-novo]")) { openNovo(); return; }
    if (t.closest("#bkImport") || t.closest("[data-bk-importar]")) { $("#bkFile").click(); return; }
    if (t.closest("[data-bk-metaaj]")) {
      const pop = $("#bkAjPop"); renderAjustes(); pop.classList.remove("hidden");
      const sel = $("[data-bk-cfgmeta]", pop); if (sel) sel.focus();
      return;
    }
    const aj = t.closest("#bkAjustes");
    if (aj) { const pop = $("#bkAjPop"); renderAjustes(); pop.classList.toggle("hidden"); aj.setAttribute("aria-expanded", String(!pop.classList.contains("hidden"))); return; }
    if (!t.closest(".bk-ajw")) { const pop = $("#bkAjPop"); if (pop && !pop.classList.contains("hidden")) pop.classList.add("hidden"); }
    if (!inBk) return;
    const url = t.closest("[data-bk-url]"); if (url) { e.preventDefault(); abrir(url.dataset.bkUrl); return; }
    const cp = t.closest("[data-bk-copy]"); if (cp) { e.preventDefault(); copiar(cp.dataset.bkCopy, "E-mail copiado."); return; }
    const fila = t.closest("[data-bk-fila]");
    if (fila) { const k = fila.dataset.bkFila; F.fila = F.fila === k && fila.classList.contains("bk-kpi") ? "" : k; LIMITE = 50; salvarFiltro(); render(); return; }
    if (t.closest("[data-bk-limpar]")) { Object.assign(F, { fila: "", uf: "", dono: "", q: "" }); const s = $("#bkSearch"); if (s) s.value = ""; salvarFiltro(); render(); return; }
    if (t.closest("[data-bk-mais]")) { LIMITE += 50; render(); return; }
    const del = t.closest("[data-bk-del]");
    if (del) {
      e.stopPropagation();
      const b = porId(del.dataset.bkDel); if (!b) return;
      const hist = (b.contatos && b.contatos.length) || b.ultimo;
      if (!(await dlgConfirmar({ titulo: `Excluir ${b.nome}?`, perigo: true, ok: "Excluir",
        texto: `${hist ? "O histórico de contatos e as pessoas dela saem da lista. " : ""}Os deals que vieram dela continuam no pipeline.\n\n`
          + `Se você cadastrar ou importar uma boutique com o mesmo nome, ela volta${hist ? " com o histórico" : ""}.` }))) return;
      if (ABERTO === b.id) ABERTO = null;
      if (CUR === b.id) fechar();
      await ev({ type: "bk_del", bid: b.id, on: true }, "Boutique excluída da lista");
      return;
    }
    const qk = t.closest("[data-bk-quick]");
    if (qk) { e.stopPropagation(); ABERTO = ABERTO === qk.dataset.bkQuick ? null : qk.dataset.bkQuick; render(); return; }
    if (t.closest("[data-bk-cancel]")) { ABERTO = null; render(); return; }
    const comp = t.closest(".bk-comp");
    if (comp) {
      const d = t.closest("[data-dir]"); if (d) { $$("[data-dir]", comp).forEach((x) => x.classList.toggle("on", x === d)); return; }
      const c = t.closest("[data-canal]"); if (c) { $$("[data-canal]", comp).forEach((x) => x.classList.toggle("on", x === c)); return; }
      if (t.closest("[data-bk-save]")) { salvarContato(comp); return; }
      return;
    }
    const row = t.closest(".bk-row[data-bk]"); if (row && !t.closest("button")) { openBroker(row.dataset.bk); return; }
    if (t.closest("[data-bk-close]") || t.id === "bkOv") { fechar(); return; }
    if (t.closest("[data-bk-edit]")) { EDIT = !EDIT; renderDrawer(porId(CUR)); const n = $("#bkPanel [name=nome]"); if (n) n.focus(); return; }
    if (t.closest("[data-bk-edit-cancel]")) { if (NOVO) fechar(); else { EDIT = false; renderDrawer(porId(CUR)); } return; }
    const rp = t.closest("[data-bk-reply]"); if (rp && CUR) { ev({ type: "bk_reply", bid: CUR, iid: rp.dataset.bkReply, dia: hoje() }, "Marcado como respondido"); return; }
    const idl = t.closest("[data-bk-intdel]");
    if (idl && CUR) {
      if (await dlgConfirmar({ titulo: "Apagar este registro?", texto: "Ele sai do histórico desta boutique.", ok: "Apagar", perigo: true }))
        ev({ type: "bk_int_del", bid: CUR, iid: idl.dataset.bkIntdel });
      return;
    }
    const cdl = t.closest("[data-bk-ctdel]");
    if (cdl && CUR) {
      if (await dlgConfirmar({ titulo: "Apagar esta pessoa?", texto: "Ela sai da lista de pessoas desta boutique.", ok: "Apagar", perigo: true }))
        ev({ type: "bk_contact_del", bid: CUR, cid: cdl.dataset.bkCtdel });
      return;
    }
    const ced = t.closest("[data-bk-ctedit]");
    if (ced && CUR) {
      const c = porId(CUR).contatos.find((x) => x.cid === ced.dataset.bkCtedit), f = $("#bkPanel [data-bk-ctform]");
      if (c && f) { ["cid", "nome", "cargo", "email", "telefone", "linkedin"].forEach((k) => { f.elements[k].value = c[k] || ""; }); $("button span", f).textContent = "Salvar contato"; f.elements.nome.focus(); }
      return;
    }
    const hd = t.closest("[data-bk-hide]");
    if (hd && CUR) { const on = hd.dataset.bkHide === "1"; await ev({ type: "bk_hide", bid: CUR, on }, on ? "Boutique ocultada da lista" : "Boutique de volta à lista"); if (on) fechar(); return; }
    const dl = t.closest("[data-bk-deal]");
    if (dl && window.openDeal) { fechar(); setTimeout(() => window.openDeal({ id: dl.dataset.bkDeal }), 200); return; }
  });
  document.addEventListener("submit", (e) => {
    const f = e.target;
    if (f.matches("[data-bk-form]")) { e.preventDefault(); salvarDados(f); return; }
    if (f.matches("[data-bk-ctform]") && CUR) {
      e.preventDefault();
      const v = Object.fromEntries(new FormData(f).entries());
      ev({ type: "bk_contact", bid: CUR, ...v }, v.cid ? "Contato salvo" : "Contato adicionado");
    }
  });
  document.addEventListener("change", (e) => {
    const t = e.target;
    if (t.id === "bkFile") { importar(t.files && t.files[0]); return; }
    if (t.matches("[data-bk-f]")) { F[t.dataset.bkF] = t.value; LIMITE = 50; salvarFiltro(); render(); return; }
    if (t.matches("[data-bk-ocultas]")) { F.ocultas = t.checked; render(); return; }
    if (t.matches(".bk-comp [name=teaser]")) { const box = t.closest(".bk-comp"); $(".bk-teaser-box", box).classList.toggle("hidden", !t.checked); if (t.checked) $("[name=empresa]", box).focus(); return; }
    if (t.matches("[data-bk-cfgmeta]")) {
      api("/api/brokers/config", { meta: t.value }).then(() => { toast("Meta da semana salva", "ok"); loadBrokers(true); }).catch((x) => toast(x.message, "err"));
      return;
    }
    if (t.matches("[data-bk-cfgaviso]")) {
      api("/api/brokers/config", { aviso_windows: t.checked }).then((r) => { BK.aviso_windows = r.aviso_windows; toast(r.aviso_windows ? "Aviso do Windows ligado" : "Aviso do Windows desligado", "ok"); }).catch((x) => toast(x.message, "err"));
      return;
    }
    if (t.matches("[data-bk-cfgprazo]")) {
      api("/api/brokers/config", { prazo: t.value }).then(() => { toast("Prazo do follow-up salvo", "ok"); loadBrokers(true); }).catch((x) => toast(x.message, "err"));
      return;
    }
    if (!CUR) return;
    if (t.matches("[data-bk-prazo]")) ev({ type: "bk_field", bid: CUR, field: "prazo", value: t.value }, "Prazo do follow-up salvo");
    else if (t.matches("[data-bk-status]")) ev({ type: "bk_field", bid: CUR, field: "status", value: t.value }, t.value === "pausada" ? "Boutique pausada: sem lembretes" : "Boutique ativa de novo");
    else if (t.matches("[data-bk-owner]")) ev({ type: "bk_field", bid: CUR, field: "owner", value: t.value.trim() }, "Responsável salvo");
    else if (t.matches("[data-bk-notas]") && t.value !== (porId(CUR) || {}).notas) ev({ type: "bk_field", bid: CUR, field: "notas", value: t.value }, "Notas salvas");
  });
  document.addEventListener("input", (e) => {
    if (e.target.id !== "bkSearch") return;
    F.q = e.target.value; LIMITE = 50;
    clearTimeout(document._bkT); document._bkT = setTimeout(render, 120);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const ov = $("#bkOv");
      if (ov && !ov.classList.contains("hidden")) { fechar(); e.stopPropagation(); }
      return;
    }
    const row = e.target.closest && e.target.closest(".bk-row[data-bk]");
    if (row && (e.key === "Enter" || e.key === " ") && e.target === row) { e.preventDefault(); openBroker(row.dataset.bk); }
    if (e.key === "Enter" && e.target.matches && e.target.matches(".bk-comp input[type=text]")) { e.preventDefault(); salvarContato(e.target.closest(".bk-comp")); }
  }, true);
  window.addEventListener("load", () => setTimeout(() => {
    if (document.documentElement.classList.contains("sfa-web") || window.sfLado === "venda") return;
    fetch("/api/brokers/aviso", { method: "POST" }).catch(() => {});
  }, 4000));
  document.addEventListener("sf:lado", (e) => {                 // só no buy-side: quem usa só a venda volta para o pipeline
    if (e.detail === "venda" && document.querySelector("#tab-brokers.active") && window.switchTab) window.switchTab("pipeline");
  });
})();
