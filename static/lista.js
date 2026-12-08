"use strict";
/* Lista de trabalho da Prospecção (app/prospects.py): as empresas escolhidas nas aprovadas, com status, responsável,
   notas, prazo de retorno, histórico de contatos, fila de recontato, meta da semana e aviso do Windows.
   Reaproveita o visual do Brokers (bk-meta, bk-kpi, bk-due); os cliques daqui usam data-pl-*. Sem IA. */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icon = (n, s = 15, w) => (window.ic ? window.ic(n, s, w) : "");
  const toast = (m, t) => (window.toast ? window.toast(m, t) : null);
  async function api(url, body) {
    const r = await fetch(url, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || "Não foi possível salvar.");
    return d;
  }
  const hoje = () => { const x = new Date(); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };
  const fmtD = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
  const diasDesde = (iso) => Math.round((Date.parse(hoje() + "T12:00:00") - Date.parse(iso.slice(0, 10) + "T12:00:00")) / 864e5);
  const desde = (iso) => { const n = diasDesde(iso); return n <= 0 ? "hoje" : n === 1 ? "ontem" : `há ${n} dias`; };
  const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;
  const fmtCnpj = (c) => String(c || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
  const dominio = (u) => String(u || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
  const CANAL_IC = { email: "mail", ligacao: "phone", whatsapp: "chat", linkedin: "linkedin", carta: "send", visita: "building", reuniao: "users" };
  const abrir = (url) => fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url }) })
    .then((r) => { if (!r.ok) window.open(url, "_blank", "noopener"); }).catch(() => window.open(url, "_blank", "noopener"));

  // estado de cada e-mail de pessoa (app/contatos_web.py: VERIF_TXT); os guardados antes de dez/2026 só têm o status
  const VERIF = { sua_base: ["da sua planilha", "ok"], verificado: ["verificado", "ok"], "catch-all": ["não confirmável", "inf"],
    desconhecido: ["não deu para verificar", "inf"], palpite: ["palpite — não confirmado", "inf"], invalido: ["inválido", "bad"] };
  const VERIF_DE = { CONFIRMED: "verificado", PUBLICLY_FOUND: "verificado", FOUND_WEB: "verificado", IMPORTED: "sua_base", INFERRED: "palpite" };
  const verifDe = (s) => (VERIF[s.verif] ? s.verif : VERIF_DE[s.status] || "desconhecido");
  const VERIF_DICA = { "catch-all": "O servidor da empresa aceita qualquer endereço: não dá para confirmar se a caixa existe.",
    palpite: "Montado pelo padrão de e-mail da empresa. Não foi confirmado.", invalido: "O verificador disse que esta caixa não existe. Não use." };
  const dlink = (url, ic, txt, tt) => `<button type="button" class="sp-tag ct" data-pl-url="${esc(url)}" title="${esc(tt || txt)}">${icon(ic, 11)} ${esc(txt)}</button>`;
  function donoBloco(i) {
    const c = i.canais || {};
    const emp = [];
    if (c.site) emp.push(dlink(c.site, "external", "Site", c.site));
    (c.emails || []).slice(0, 2).forEach((e) => emp.push(dlink("mailto:" + e.email, "mail", e.email, "Encontrado em " + (e.fonte || ""))));
    (c.whatsapp || []).slice(0, 1).forEach((w) => emp.push(dlink("https://wa.me/" + w.num, "chat", "WhatsApp", "Encontrado em " + (w.fonte || ""))));
    if (c.linkedin && !i.li_url) emp.push(dlink(c.linkedin, "linkedin", "LinkedIn", c.linkedin));
    const soc = (i.contatos_socio || []).map((s) => {
      const v = verifDe(s), [lbl, cls] = VERIF[v];
      const quando = s.em ? ` · ${fmtD(s.em)}` : "";
      const tel = s.tel && s.tel.e164 ? `<span class="sp-tag ct" title="${esc(s.tel.tipo || "")}">${icon("phone", 11)} ${esc(s.tel.e164)}${s.tel.tipo ? ` · ${esc(s.tel.tipo)}` : ""}</span>` : "";
      const mail = s.email && v !== "invalido" ? `<button type="button" class="sp-tag ct" data-pl-url="mailto:${esc(s.email)}" title="${esc(s.fonte || s.criterio || "")}">${icon("mail", 11)} ${esc(s.email)}</button>`
        : s.email ? `<span class="pl-socio-x">${esc(s.email)}</span>` : "";
      return `<div class="pl-socio ${cls}"><span class="pl-socio-n">${esc(s.nome)}${s.cargo ? ` <em>${esc(s.cargo)}</em>` : ""}</span>
        ${mail}${tel}<i class="pl-socio-st" title="${esc(VERIF_DICA[v] || "")}">${esc(lbl)}</i>
        <small>${esc(s.criterio || "")}${esc(quando)}${s.fonte && /^https?:/.test(s.fonte) ? ` · <a href="#" data-pl-url="${esc(s.fonte)}">fonte</a>` : ""}</small></div>`;
    }).join("");
    const temSite = !!(c.site || i.site || /@[^@]+\.[^@]+$/.test(i.email || ""));
    const todosOk = (i.contatos_socio || []).length && i.contatos_socio.every((s) => ["verificado", "sua_base"].includes(verifDe(s)));
    const acao = i._enr ? `<span class="pl-dono-busca"><span class="radar sm"></span> ${esc(i._enr)}</span>`
      : !soc && i.contatos_socio && i.contatos_socio.length === 0 && i._dono_busca
      ? `<span class="pl-dono-busca"><span class="radar sm"></span> Procurando o contato do dono…</span>`
      : !temSite ? `<small>Sem site próprio para procurar o dono.</small>`
      : `<div class="pl-dono-acoes">${soc ? "" : `<button type="button" class="cta small ghost" data-pl-dono="${i.pid}">${icon("search", 14)} Buscar contato do dono</button>`}
         ${todosOk ? "" : `<button type="button" class="cta small ghost" data-pl-enriquecer="${i.pid}" title="Procura mais: serviços de contato com a sua chave e, se você quiser, a IA">${icon("spark", 14)} Enriquecer contato</button>`}</div>`;
    const passos = i._enr_passos && i._enr_passos.length ? `<ul class="pl-enr-passos">${i._enr_passos.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : "";
    return `<div class="pl-dono"><b>Como chegar ao dono</b>
      ${emp.length ? `<div class="pl-dono-emp">${emp.join("")}</div>` : ""}
      ${soc ? `<div class="pl-dono-soc">${soc}</div>` : ""}${acao}${passos}
      <small class="pl-dono-nota">Canais da própria empresa, do site dela. "Palpite" é montado pelo padrão de e-mail da empresa, não é confirmado. Escreva do seu e-mail.</small></div>`;
  }

  let PL = null, ABERTO = "", MOSTRA = 60;
  const buscouDono = new Set();          // evita repetir a busca do dono por empresa na mesma sessão
  async function buscarDono(pid) {
    const i = PL && PL.itens.find((x) => x.pid === pid); if (!i || buscouDono.has(pid)) return;
    buscouDono.add(pid); i._dono_busca = true; pinta();
    try {
      const empresas = [{ cnpj: i.pid, razao_social: i.razao, nome_fantasia: i.nome, uf: i.uf, cidade: i.cidade, setor: i.setor,
        nota: i.nota, rx_txt: i.rx_txt, site: i.site, email: i.email, email_obs: i.email_obs, socios: i.socios, socio_pj: i.socio_pj }];
      const { job_id } = await api("/api/contatos/empresas", { empresas });
      for (let k = 0; k < 40; k++) {
        await new Promise((r) => setTimeout(r, 2500));
        const j = await fetch("/api/job/" + job_id).then((x) => x.json());
        if (j.status === "done") { await carregar(); return; }
        if (j.status === "error" || j.status === "canceled") break;
      }
    } catch (e) {}
    i._dono_busca = false; pinta();
  }

  // Enriquecer contato (app/contatos_enriquecer.py): grátis (site, padrão de e-mail, planilha) -> IA só se ele escolher.
  const empresaDe = (i) => ({ cnpj: i.pid, razao_social: i.razao, nome_fantasia: i.nome, uf: i.uf, cidade: i.cidade, setor: i.setor,
    nota: i.nota, site: i.site || (i.canais && i.canais.site) || "", email: i.email, email_obs: i.email_obs, socios: i.socios, socio_pj: i.socio_pj });
  async function enriquecer(pid) {
    const i = PL && PL.itens.find((x) => x.pid === pid); if (!i || i._enr) return;
    const peso = window.aiPeso ? window.aiPeso("contato") : 1;
    const nome = i.nome || i.razao || "esta empresa";
    const esc_ = await dlgEscolher({ titulo: `Enriquecer o contato de ${nome}`,
      texto: "Procuro o e-mail dos sócios no site da empresa, pelo padrão de e-mail dela e na planilha que você importou, "
        + "e paro quando acho um verificado. Essa parte é grátis.",
      opcoes: [
        { valor: "sem", rotulo: "Procurar sem IA", sub: "Não usa análises do plano" },
        { valor: "ia", rotulo: "Procurar também com IA", destaque: true,
          sub: `Se a busca grátis não achar, a IA procura o e-mail publicado em outras páginas e o app confere cada uma. Usa ${peso} ${peso === 1 ? "análise" : "análises"} do plano (só se a IA rodar).` },
      ] });
    if (!esc_) return;
    i._enr = "Enriquecendo o contato…"; i._enr_passos = null; pinta();
    try {
      const { job_id } = await api("/api/contatos/enriquecer", { empresa: empresaDe(i), usar_ia: esc_.valor === "ia" });
      for (let k = 0; k < 160; k++) {
        await new Promise((r) => setTimeout(r, 2000));
        const j = await fetch("/api/job/" + job_id).then((x) => x.json());
        if (j.status === "done") {
          const d = j.data || {};
          await carregar();
          const it = PL.itens.find((x) => x.pid === pid);
          if (it) { it._enr = ""; it._enr_passos = d.passos || []; }
          pinta();
          if (esc_.valor === "ia" && typeof refreshEngine === "function") refreshEngine();
          return;
        }
        if (j.status === "error" || j.status === "canceled") { toast(j.error || "Não consegui enriquecer o contato.", "err"); break; }
        if (j.stage && i._enr !== j.stage) { i._enr = j.stage; pinta(); }
      }
    } catch (e) { toast(e.message, "err"); }
    i._enr = ""; pinta();
  }
  function importarContatos(btn) {
    const inp = document.createElement("input");
    inp.type = "file"; inp.accept = ".csv,.xlsx,.xlsm,text/csv";
    inp.onchange = async () => {
      const f = inp.files && inp.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f);
      const txt = btn ? btn.innerHTML : "";
      if (btn) { btn.disabled = true; btn.innerHTML = `<span class="radar sm"></span> Importando…`; }
      try {
        const r = await fetch("/api/contatos/importar", { method: "POST", body: fd });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.error || d.detail || "Não consegui ler esta planilha.");
        const fora = [d.pessoal ? `${d.pessoal} com e-mail pessoal (Gmail, Hotmail…), que não entram` : "",
          d.sem_empresa ? `${d.sem_empresa} sem CNPJ, site ou e-mail da empresa` : "", d.sem_contato ? `${d.sem_contato} sem e-mail nem telefone` : "",
          d.invalidos ? `${d.invalidos} com e-mail em formato inválido` : ""].filter(Boolean);
        await dlgAviso({ titulo: `${d.aceitas || 0} ${d.aceitas === 1 ? "contato importado" : "contatos importados"}`,
          texto: `Li ${d.lidas || 0} linhas${d.empresas ? ` de ${d.empresas} empresa(s)` : ""}. Os contatos aparecem em "Como chegar ao dono" como "da sua planilha" e ensinam o padrão de e-mail de cada empresa. Ficam só neste computador.`
            + (fora.length ? `\n\nFicaram de fora: ${fora.join("; ")}.` : "") });
        await carregar(); pinta();
      } catch (e) { toast(e.message, "err"); }
      finally { if (btn) { btn.disabled = false; btn.innerHTML = txt; } }
    };
    inp.click();
  }

  // Faturamento pesquisado com IA para UMA empresa (1 análise do plano). Usado nas aprovadas e na lista de trabalho.
  window.pesquisarReceitaIA = async function (empresa, btn) {
    const nome = empresa.nome_fantasia || empresa.razao_social || "esta empresa";
    if (!(await dlgConfirmar({ titulo: `Pesquisar o faturamento de ${nome}?`, ok: "Pesquisar com IA",
      texto: `Usa 1 análise do plano.\n\nA IA procura um número publicado (notícias, rankings, site da empresa) e, se não achar, `
        + `calcula por funcionários e unidades. Todo número vem com a fonte; se não houver nada confiável, ela diz que não `
        + `encontrou (e a análise conta assim mesmo).` }))) return null;
    const txt = btn ? btn.innerHTML : "";
    if (btn) { btn.disabled = true; btn.innerHTML = `<span class="radar sm"></span> Pesquisando…`; }
    try {
      const { job_id } = await api("/api/receita/ia", { empresa });
      for (;;) {
        await new Promise((r) => setTimeout(r, 2500));
        const j = await fetch("/api/job/" + job_id).then((r) => r.json());
        if (j.status === "done") {
          const est = j.data && j.data.estimativa;
          toast(est ? `Faturamento pesquisado: ${est.txt} (confiança ${est.conf})` : "A IA não encontrou dado confiável sobre o faturamento desta empresa.", est ? "ok" : "");
          return { est, res: j.data && j.data.resultado };
        }
        if (j.status === "error" || j.status === "canceled") throw new Error(j.error || "A pesquisa não terminou.");
      }
    } catch (e) { toast(e.message, "err"); return null; }
    finally { if (btn) { btn.disabled = false; btn.innerHTML = txt; } }
  };
  const F = (() => { try { return { fila: "", status: "", dono: "", ordem: "urgencia", q: "", desc: false, ...JSON.parse(localStorage.getItem("plFiltro") || "{}") }; }
    catch (e) { return { fila: "", status: "", dono: "", ordem: "urgencia", q: "", desc: false }; } })();
  const salvarFiltro = () => { try { localStorage.setItem("plFiltro", JSON.stringify({ ...F, q: "" })); } catch (e) { /* sem armazenamento */ } };
  F.q = "";

  async function carregar() {
    try { PL = await api("/api/prospects"); } catch (e) { const v = $("#plView"); if (v) v.innerHTML = `<div class="bk-empty"><b>${esc(e.message)}</b></div>`; return; }
    pinta();
    selo();
  }
  window.plAbrir = carregar;
  window.plRecarregar = () => { if (PL || !$("#plView").classList.contains("hidden")) carregar(); else selo(true); };
  async function selo(buscar) {                    // número de empresas para retomar, no botão "Lista de trabalho"
    if (buscar) { try { PL = await api("/api/prospects"); } catch (e) { return; } }
    const el = $("#plModoN"); if (!el || !PL) return;
    const n = PL.conta.vencido;
    el.textContent = n ? String(n) : ""; el.classList.toggle("hidden", !n);
    el.title = n ? `${plural(n, "empresa", "empresas")} para retomar` : "";
  }

  // ------------------------------------------------------------ lista
  const KPIS = () => [
    ["vencido", "Retomar agora", "O prazo de retorno passou", PL.conta.vencido],
    ["semana", "Nos próximos 7 dias", "O retorno vence esta semana", PL.conta.semana],
    ["a_contatar", "A contatar", "Na lista e sem contato ainda", PL.conta.a_contatar],
    ["aguardando", "Aguardando resposta", "Você escreveu e não responderam", PL.conta.aguardando_total],
    ["reuniao", "Em reunião", "Conversas em andamento", PL.conta.reuniao],
  ];
  function filtrar() {
    const q = (F.q || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
    let l = PL.itens.filter((i) => !i.oculta && (F.desc ? true : i.status !== "descartada"));
    if (F.fila === "aguardando") l = l.filter((i) => i.aguardando && i.status !== "descartada");
    else if (F.fila === "reuniao") l = l.filter((i) => i.status === "reuniao");
    else if (F.fila) l = l.filter((i) => i.fila === F.fila);
    if (F.status) l = l.filter((i) => i.status === F.status);
    if (F.dono === "__eu") l = l.filter((i) => i.owner && i.owner === PL.me);
    else if (F.dono === "__sem") l = l.filter((i) => !i.owner);
    else if (F.dono) l = l.filter((i) => i.owner === F.dono);
    if (q) l = l.filter((i) => q.split(/\s+/).every((p) => i.busca.includes(p)));
    if (F.ordem === "nota") l = [...l].sort((a, b) => (b.nota || 0) - (a.nota || 0));
    else if (F.ordem === "nome") l = [...l].sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
    else if (F.ordem === "recente") l = [...l].sort((a, b) => (b.ultima || "").localeCompare(a.ultima || ""));
    return l;
  }
  function prazo(i) {
    if (i.status === "descartada") return `<span class="bk-due off">Descartada</span>`;
    if (i.status === "a_contatar" && !i.proximo) return `<span class="bk-due new">A contatar</span>`;
    const n = i.dias_proximo;
    if (n == null) return `<span class="bk-due off">Sem retorno</span>`;
    if (i.fila === "vencido") return `<span class="bk-due late" title="O retorno era em ${fmtD(i.proximo)}">Atrasado ${plural(-n, "dia", "dias")}</span>`;
    if (n === 0) return `<span class="bk-due soon">Retomar hoje</span>`;
    return `<span class="bk-due ${i.fila === "semana" ? "soon" : ""}" title="${fmtD(i.proximo)}">${i.status === "agora_nao" ? "Volta " : "Em "}${n > 60 ? "em " + fmtD(i.proximo) : plural(n, "dia", "dias")}</span>`;
  }
  const obsCls = (o) => (/contador|escritório|genérico|provedor/.test(o || "") ? "bad" : /pessoal|própria/.test(o || "") ? "good" : "");
  function contatoHtml(i) {
    const p = [];
    if (i.telefone) p.push(`<span class="pl-ct">${icon("phone", 12)} ${esc(i.telefone)}${i.tel_obs ? ` <i class="pl-obs ${obsCls(i.tel_obs)}">${esc(i.tel_obs)}</i>` : ""}</span>`);
    if (i.email) p.push(`<span class="pl-ct">${icon("mail", 12)} ${esc(i.email)}${i.email_obs ? ` <i class="pl-obs ${obsCls(i.email_obs)}">${esc(i.email_obs)}</i>` : ""}</span>`);
    const links = [];
    if (i.site) links.push(`<button type="button" class="bk-link" data-pl-url="${esc(i.site)}">${icon("external", 12)} ${esc(dominio(i.site))}</button>`);
    if (i.li_url) links.push(`<button type="button" class="bk-link" data-pl-url="https://www.${esc(String(i.li_url).replace(/^https?:\/\/(www\.)?/, ""))}">${icon("linkedin", 12)} LinkedIn${i.li_size ? ` · ${esc(i.li_size)} funcionários` : ""}</button>`);
    links.push(`<button type="button" class="bk-link busca" data-pl-url="${esc("https://www.linkedin.com/search/results/companies/?keywords=" + encodeURIComponent(i.nome))}">${icon("linkedin", 12)} LinkedIn</button>`);
    return `${p.join("") || `<span class="pl-ct none">Sem telefone ou e-mail no cadastro</span>`}<span class="pl-links">${links.join("")}</span>`;
  }
  const statusSel = (i) => `<select class="pl-st s-${i.status}" data-pl-status="${i.pid}" aria-label="Status de ${esc(i.nome)}">${PL.status.map((s) =>
    `<option value="${s.id}"${s.id === i.status ? " selected" : ""}>${esc(s.label)}</option>`).join("")}</select>`;
  function linha(i) {
    const u = i.ultimo;
    const ult = u ? `<span class="bk-ult">${icon(u.dir === "in" ? "inbox" : "send", 13)} ${u.dir === "in" ? "Recebi" : "Enviei"} · ${esc(u.canal_label)}</span><small>${desde(u.dia)}${u.by ? " · " + esc(u.by) : ""}</small>`
      : `<span class="bk-ult none">Sem contato registrado</span>`;
    const tier = (i.nota || 0) >= 70 ? "a" : (i.nota || 0) >= 45 ? "b" : "c";
    const tags = [i.sucessao ? `<i class="sp-tag suc">${esc(i.sucessao.split(" · ")[0])}</i>` : "",
      i.controle ? `<i class="sp-tag ${/^Fundo/.test(i.controle) ? "fun" : /^Grupo/.test(i.controle) ? "grp" : "pj"}">${esc(i.controle.length > 40 ? i.controle.slice(0, 38) + "…" : i.controle)}</i>` : "",
      i.no_pipeline ? `<i class="sp-tag pip">No pipeline</i>` : ""].join("");
    const aberto = ABERTO === i.pid;
    return `<div class="pl-row${aberto ? " open" : ""}" data-pl="${i.pid}">
      <span class="sp-nota s${tier}" title="Nota de encaixe na Prospecção">${i.nota || "—"}</span>
      <div class="pl-c pl-emp"><b>${esc(i.nome)}</b><small>${esc([i.setor, [i.cidade, i.uf].filter(Boolean).join("/")].filter(Boolean).join(" · "))}</small>${i.rx_txt ? `<small class="pl-rx" title="${esc(i.rx_como || "")}">Faturamento ${i.rx_ia ? "(IA)" : "est."}: <b>${esc(i.rx_txt)}</b> · confiança ${esc(i.rx_conf || "")}</small>` : ""}${tags ? `<span class="sp-tags">${tags}</span>` : ""}</div>
      <div class="pl-c pl-contato">${contatoHtml(i)}</div>
      <div class="pl-c">${statusSel(i)}${i.owner ? `<small class="pl-dono">${icon("user", 11)} ${esc(i.owner)}</small>` : ""}</div>
      <div class="pl-c pl-ultc">${ult}</div>
      <div class="pl-c pl-prazo">${prazo(i)}${i.aguardando && i.status !== "descartada" ? `<small class="bk-wait">${icon("clock", 11)} sem resposta</small>` : ""}</div>
      <div class="pl-c pl-acao"><button type="button" class="cta small ghost" data-pl-abrir="${i.pid}" aria-expanded="${aberto}">${icon(aberto ? "chevronDown" : "note", 14)} ${aberto ? "Fechar" : "Registrar"}</button></div>
    </div>${aberto ? detalhe(i) : ""}`;
  }
  function detalhe(i) {
    const canais = PL.canais.map((c, k) => `<button type="button" class="bk-chip${k === 0 ? " on" : ""}" data-pl-canal="${c.id}">${icon(CANAL_IC[c.id] || "chat", 13)} ${esc(c.label)}</button>`).join("");
    const hist = i.historico.length ? `<ul class="pl-hist">${i.historico.map((h) => `<li><span class="pl-h-ic ${h.dir}">${icon(h.dir === "in" ? "inbox" : "send", 13)}</span>
        <div><b>${h.dir === "in" ? "Recebi" : "Enviei"} · ${esc((PL.canais.find((c) => c.id === h.canal) || {}).label || "")}</b> <small>${fmtD(h.dia)}${h.by ? " · " + esc(h.by) : ""}</small>
        ${h.resumo ? `<p>${esc(h.resumo)}</p>` : ""}</div><button type="button" class="pl-x" data-pl-intdel="${esc(h.iid)}" title="Apagar este registro" aria-label="Apagar este registro">${icon("x", 12)}</button></li>`).join("")}</ul>`
      : `<p class="pl-vazio">Nenhum contato registrado ainda.</p>`;
    const campo = (f, label, v, tipo = "text", extra = "") => `<label class="bk-f">${label}<input type="${tipo}" data-pl-campo="${f}" value="${esc(v || "")}" ${extra}/></label>`;
    const donos = [...new Set([PL.me, ...PL.donos].filter(Boolean))];
    return `<div class="pl-det" data-pl-det="${i.pid}">
      <div class="pl-det-l">
        <div class="pl-comp">
          <div class="pl-comp-h"><b>Registrar contato</b>
            <div class="pe-seg" role="group" aria-label="Direção"><button type="button" class="on" data-pl-dir="out">${icon("send", 12)} Enviei</button><button type="button" data-pl-dir="in">${icon("inbox", 12)} Recebi</button></div></div>
          <div class="pl-canais">${canais}</div>
          <textarea data-pl-resumo rows="2" placeholder="Resumo (opcional): o que foi dito, com quem falou, próximo passo"></textarea>
          <div class="pl-comp-f"><label class="bk-f">Data<input type="date" data-pl-dia value="${hoje()}" max="${hoje()}" /></label>
            <button type="button" class="cta small" data-pl-salvarint="${i.pid}">${icon("check", 14)} Salvar contato</button></div>
          <small class="pl-dica">Registrar um envio muda "A contatar" para "Contatada"; registrar uma resposta muda para "Respondeu". Sem resposta, a empresa volta para a fila em ${PL.prazos.sem_resposta} dias.</small>
        </div>
        <h4>Histórico</h4>${hist}
      </div>
      <div class="pl-det-r">
        <div class="pl-grid">
          <label class="bk-f">Responsável<input type="text" list="plDonos" data-pl-campo="owner" value="${esc(i.owner || "")}" placeholder="Quem cuida desta empresa" /></label>
          <datalist id="plDonos">${donos.map((d) => `<option value="${esc(d)}">`).join("")}</datalist>
          <label class="bk-f">Prazo de retorno<span class="pl-ret"><input type="date" data-pl-campo="retorno" value="${esc(i.retorno || "")}" />${i.retorno ? `<button type="button" class="lic-link" data-pl-semretorno>automático</button>` : ""}</span>
            <small>${i.retorno ? "Data escolhida por você." : i.proximo ? `Automático: ${fmtD(i.proximo)}.` : "Sem data: defina quando retomar."}</small></label>
          ${campo("contato", "Pessoa de contato", i.contato, "text", 'placeholder="Nome de quem você procura"')}
          ${campo("cargo", "Cargo", i.cargo, "text", 'placeholder="Ex.: sócio fundador"')}
          ${campo("telefone", "Telefone", i.telefone)}
          ${campo("email", "E-mail", i.email, "email")}
          ${campo("site", "Site", i.site)}
        </div>
        ${donoBloco(i)}
        <label class="bk-f pl-notas">Notas<textarea data-pl-campo="notas" rows="4" placeholder="Contexto, objeções, quem indicou…">${esc(i.notas || "")}</textarea></label>
        ${i.motivos ? `<details class="pl-mot"><summary>Por que a nota é ${i.nota}</summary><p>${esc(i.motivos).replace(/; /g, "<br>")}</p></details>` : ""}
        <div class="pl-det-b">
          ${i.no_pipeline ? `<span class="sp-tag pip">Já está no pipeline</span>` : `<button type="button" class="cta small" data-pl-pipeline="${i.pid}">${icon("columns", 14)} Levar ao pipeline</button>`}
          ${i.rx_ia ? "" : `<button type="button" class="cta small ghost" data-pl-ia="${i.pid}" title="Usa 1 análise do plano">${icon("spark", 14)} Pesquisar faturamento com IA</button>`}
          <button type="button" class="cta small ghost" data-pl-tirar="${i.pid}">${icon("trash", 14)} Tirar da lista</button>
          <small>CNPJ ${fmtCnpj(i.pid)} · na lista desde ${fmtD(i.adicionada)}${i.por ? " · por " + esc(i.por) : ""}</small>
        </div>
      </div></div>`;
  }
  function metaBar() {
    const m = PL.meta;
    const pct = Math.min(100, Math.round(m.feitas / Math.max(1, m.alvo) * 100)), ok = m.feitas >= m.alvo;
    const resto = ok ? "Meta batida. Bom trabalho." : `${m.faltam === 1 ? "Falta 1 empresa" : `Faltam ${m.faltam} empresas`} · ${m.dias_restantes ? "a semana vai até domingo" : "a semana termina hoje"}`;
    return `<div class="bk-meta${ok ? " ok" : ""}">
      <div class="bk-meta-t"><b>Meta da semana</b><span><b>${m.feitas}</b> de ${m.alvo} empresas contatadas${m.minhas && m.minhas !== m.feitas ? ` · ${m.minhas} por você` : ""}</span></div>
      <div class="bk-meta-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${m.alvo}" aria-valuenow="${m.feitas}" aria-label="Meta da semana"><i style="width:${pct}%"></i></div>
      <small>${resto}</small>
      <span class="pl-aj"><select data-pl-meta aria-label="Meta de empresas por semana">${[...new Set([...PL.metas, m.alvo])].sort((a, b) => a - b).map((v) =>
        `<option value="${v}"${v === m.alvo ? " selected" : ""}>${v} por semana</option>`).join("")}</select>
        <label class="pp-check"><input type="checkbox" data-pl-aviso${PL.aviso_windows ? " checked" : ""} /><span>Aviso do Windows ao abrir o app</span></label></span>
    </div>`;
  }
  function pinta() {
    const v = $("#plView"); if (!v || !PL) return;
    const ativos = PL.itens.filter((i) => !i.oculta);
    if (!ativos.length) {
      v.innerHTML = `<div class="bk-empty"><div class="empty-ic">${icon("clipboardCheck", 22)}</div><b>Sua lista de trabalho está vazia</b>
        <span>Em "Quem procurar", filtre as empresas, marque as aprovadas que quer abordar e clique em "Adicionar à lista de trabalho". Aqui você acompanha status, responsável, retorno e a meta da semana.</span>
        <div><button type="button" class="cta small" data-pl-ir-busca>${icon("search", 14)} Ir para Quem procurar</button></div></div>`;
      return;
    }
    const kp = KPIS().map(([k, t, s, n]) => `<button type="button" class="bk-kpi ${k === "a_contatar" ? "nunca" : k === "reuniao" ? "deals" : k}${F.fila === k ? " on" : ""}" data-pl-fila="${k}" aria-pressed="${F.fila === k}">
        <b>${n}</b><span>${esc(t)}</span><small>${esc(s)}</small></button>`).join("");
    const opt = (val, l, cur) => `<option value="${esc(val)}"${val === cur ? " selected" : ""}>${esc(l)}</option>`;
    const l = filtrar();
    const filtros = `<div class="bk-filters">
        <div class="pe-seg" role="group" aria-label="Quais empresas mostrar">
          <button type="button" data-pl-fila=""${!F.fila ? ' class="on"' : ""}>Todas <small>${PL.conta.total}</small></button>
          ${F.fila ? `<button type="button" class="on" data-pl-fila="${esc(F.fila)}">${esc((KPIS().find((k) => k[0] === F.fila) || [])[1] || "")}</button>` : ""}</div>
        <select data-pl-f="status" aria-label="Status">${opt("", "Todos os status", F.status)}${PL.status.map((s) => opt(s.id, s.label, F.status)).join("")}</select>
        <select data-pl-f="dono" aria-label="Responsável">${opt("", "Todos os responsáveis", F.dono)}${opt("__eu", "Sou o responsável", F.dono)}${opt("__sem", "Sem responsável", F.dono)}${PL.donos.filter((d) => d !== PL.me).map((d) => opt(d, d, F.dono)).join("")}</select>
        <select data-pl-f="ordem" aria-label="Ordem">${opt("urgencia", "Ordem: mais urgentes", F.ordem)}${opt("nota", "Ordem: maior nota", F.ordem)}${opt("recente", "Ordem: último contato", F.ordem)}${opt("nome", "Ordem: nome", F.ordem)}</select>
        <label class="pl-q">${icon("search", 14)}<input type="search" data-pl-q placeholder="Buscar empresa, cidade, nota…" value="${esc(F.q)}" /></label>
        ${PL.conta.descartada ? `<label class="pp-check"><input type="checkbox" data-pl-desc${F.desc ? " checked" : ""} /><span>Ver descartadas (${PL.conta.descartada})</span></label>` : ""}
        <button type="button" class="cta small ghost pl-xls" data-pl-importar title="CSV ou Excel com os contatos que você já tem (nome, e-mail, telefone, CNPJ ou site)">${icon("upload", 14)} Importar contatos</button>
        <button type="button" class="cta small ghost pl-xls" data-pl-excel>${icon("download", 14)} Excel</button>
      </div>`;
    const lista = !l.length ? `<div class="bk-empty"><b>Nenhuma empresa neste filtro</b><span>${F.fila === "vencido" ? "Nenhum retorno atrasado. Bom trabalho." : "Tente outro filtro ou limpe a busca."}</span>
        <div><button type="button" class="cta small ghost" data-pl-limpar>Limpar filtros</button></div></div>`
      : `<div class="pl-list" role="list"><div class="pl-head" aria-hidden="true"><span>Nota</span><span>Empresa</span><span>Contato do cadastro</span><span>Status</span><span>Último contato</span><span>Retorno</span><span></span></div>
        ${l.slice(0, MOSTRA).map(linha).join("")}</div>
        ${l.length > MOSTRA ? `<div class="bk-more"><button type="button" class="cta small ghost" data-pl-mais>Mostrar mais ${Math.min(60, l.length - MOSTRA)} de ${l.length - MOSTRA}</button></div>` : ""}`;
    const foco = document.activeElement && document.activeElement.matches("[data-pl-q]");
    v.innerHTML = `${metaBar()}<div class="bk-kpis">${kp}</div>${filtros}${lista}`;
    if (foco) { const q = $("[data-pl-q]", v); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
  }
  function trocar(item) {                       // a API devolve a empresa atualizada
    if (!item || !item.pid) return;
    const k = PL.itens.findIndex((x) => x.pid === item.pid);
    if (k >= 0) PL.itens[k] = item;
    pinta();
    api("/api/prospects").then((d) => { PL = d; pinta(); selo(); }).catch(() => {});
  }
  async function evento(ev) {
    try { trocar(await api("/api/prospects/event", ev)); return true; } catch (e) { toast(e.message, "err"); return false; }
  }

  // ------------------------------------------------------------ eventos
  document.addEventListener("click", async (e) => {
    const t = e.target;
    if (!t.closest || !t.closest("#plView")) return;
    const u = t.closest("[data-pl-url]"); if (u) { e.preventDefault(); abrir(u.dataset.plUrl); return; }
    if (t.closest("[data-pl-ir-busca]")) { if (window.prospModo) window.prospModo("busca"); return; }
    const fila = t.closest("[data-pl-fila]");
    if (fila) { F.fila = F.fila === fila.dataset.plFila ? "" : fila.dataset.plFila; MOSTRA = 60; salvarFiltro(); pinta(); return; }
    if (t.closest("[data-pl-limpar]")) { Object.assign(F, { fila: "", status: "", dono: "", q: "", desc: false }); salvarFiltro(); pinta(); return; }
    if (t.closest("[data-pl-mais]")) { MOSTRA += 60; pinta(); return; }
    if (t.closest("[data-pl-excel]")) {
      const b = t.closest("[data-pl-excel]");
      try { const d = await api("/api/prospects/excel", {}); if (window.saveDownload) window.saveDownload(d.output, b); }
      catch (err) { toast(err.message, "err"); }
      return;
    }
    const dono = t.closest("[data-pl-dono]");
    if (dono) { buscarDono(dono.dataset.plDono); return; }
    const enr = t.closest("[data-pl-enriquecer]");
    if (enr) { enriquecer(enr.dataset.plEnriquecer); return; }
    const imp = t.closest("[data-pl-importar]");
    if (imp) { importarContatos(imp); return; }
    const ab = t.closest("[data-pl-abrir]");
    if (ab) {
      ABERTO = ABERTO === ab.dataset.plAbrir ? "" : ab.dataset.plAbrir; pinta();
      const r = $(`.pl-det[data-pl-det="${ABERTO}"]`); if (r) r.scrollIntoView({ block: "nearest", behavior: "smooth" });
      const it = ABERTO && PL.itens.find((x) => x.pid === ABERTO);         // ao abrir, procura o dono uma vez (se ainda não houver)
      if (it && (!it.contatos_socio || !it.contatos_socio.length) && !buscouDono.has(ABERTO)) buscarDono(ABERTO);
      return;
    }
    const det = t.closest(".pl-det");
    if (det) {
      const pid = det.dataset.plDet;
      const canal = t.closest("[data-pl-canal]");
      if (canal) { $$("[data-pl-canal]", det).forEach((x) => x.classList.toggle("on", x === canal)); return; }
      const dir = t.closest("[data-pl-dir]");
      if (dir) { $$("[data-pl-dir]", det).forEach((x) => x.classList.toggle("on", x === dir)); return; }
      if (t.closest("[data-pl-salvarint]")) {
        const c = $("[data-pl-canal].on", det), d = $("[data-pl-dir].on", det);
        const ok = await evento({ type: "pr_int", pid, canal: c ? c.dataset.plCanal : "email", dir: d ? d.dataset.plDir : "out",
          dia: $("[data-pl-dia]", det).value || hoje(), resumo: $("[data-pl-resumo]", det).value.trim() });
        if (ok) toast("Contato registrado", "ok");
        return;
      }
      const del = t.closest("[data-pl-intdel]");
      if (del) { await evento({ type: "pr_int_del", pid, iid: del.dataset.plIntdel }); return; }
      if (t.closest("[data-pl-semretorno]")) { await evento({ type: "pr_field", pid, field: "retorno", value: "" }); return; }
      if (t.closest("[data-pl-tirar]")) {
        if (!(await evento({ type: "pr_hide", pid, on: true }))) return;
        ABERTO = "";
        toast("Empresa tirada da lista. Ela volta se você adicioná-la de novo pela Prospecção.", "ok");
        return;
      }
      const iab = t.closest("[data-pl-ia]");
      if (iab) {
        const i = PL.itens.find((x) => x.pid === pid); if (!i) return;
        const out = await window.pesquisarReceitaIA({ cnpj: i.pid, razao_social: i.razao, nome_fantasia: i.nome, uf: i.uf, cidade: i.cidade,
          setor: i.setor, cnae: i.cnae, site: i.site, rx_txt: i.rx_txt, rx_conf: i.rx_conf }, iab);
        if (out) carregar();
        return;
      }
      const pip = t.closest("[data-pl-pipeline]");
      if (pip) {
        const i = PL.itens.find((x) => x.pid === pid); if (!i) return;
        pip.disabled = true;
        try {
          const r = await api("/api/pipeline/bulk", { companies: [{ cnpj: i.pid, razao_social: i.razao || i.nome, nome_fantasia: i.razao ? i.nome : "",
            uf: i.uf, setor: i.setor, cnae: i.cnae }], stage: window.sfLado === "venda" ? "pitch" : "contato" });
          toast(r.added ? "Empresa no pipeline" : "A empresa já estava no pipeline", "ok");
          carregar();
        } catch (err) { toast(err.message, "err"); pip.disabled = false; }
      }
    }
  });
  document.addEventListener("change", async (e) => {
    const t = e.target;
    if (!t.closest || !t.closest("#plView")) return;
    const st = t.closest("[data-pl-status]");
    if (st) {
      const ok = await evento({ type: "pr_status", pid: st.dataset.plStatus, status: st.value, dia: hoje() });
      if (ok && st.value === "agora_nao") {
        const d = new Date(); d.setDate(d.getDate() + PL.prazos.voltar);
        toast(`Volta para a fila em ${d.toLocaleDateString("pt-BR")}`, "ok");
      }
      return;
    }
    const f = t.closest("[data-pl-f]"); if (f) { F[f.dataset.plF] = f.value; MOSTRA = 60; salvarFiltro(); pinta(); return; }
    if (t.matches("[data-pl-desc]")) { F.desc = t.checked; salvarFiltro(); pinta(); return; }
    if (t.matches("[data-pl-meta]")) {
      try { await api("/api/prospects/config", { meta: +t.value }); carregar(); } catch (err) { toast(err.message, "err"); }
      return;
    }
    if (t.matches("[data-pl-aviso]")) {
      try { await api("/api/prospects/config", { aviso_windows: t.checked }); toast(t.checked ? "Aviso do Windows ligado" : "Aviso do Windows desligado", "ok"); }
      catch (err) { toast(err.message, "err"); }
      return;
    }
    const campo = t.closest("[data-pl-campo]");
    if (campo) {
      const det = campo.closest(".pl-det");
      const i = PL.itens.find((x) => x.pid === det.dataset.plDet);
      const f = campo.dataset.plCampo, val = campo.value.trim();
      if (i && (i[f] || "") === val) return;
      if (await evento({ type: "pr_field", pid: det.dataset.plDet, field: f, value: val })) toast("Salvo", "ok");
    }
  });
  let tq = null;
  document.addEventListener("input", (e) => {
    if (!e.target.matches || !e.target.matches("#plView [data-pl-q]")) return;
    clearTimeout(tq);
    tq = setTimeout(() => { F.q = e.target.value; MOSTRA = 60; pinta(); }, 160);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches && e.target.matches("#plView input[data-pl-campo]")) { e.preventDefault(); e.target.blur(); }
  });

  // aviso do Windows ao abrir o app (no máximo um por dia; o servidor decide)
  window.addEventListener("load", () => setTimeout(() => {
    if (document.documentElement.classList.contains("sfa-web")) return;
    fetch("/api/prospects/aviso", { method: "POST" }).catch(() => {});
    selo(true);
  }, 6000));
})();
