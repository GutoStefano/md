/* Config › Tese do fundo: limites do Scorecard, deal-breakers (alerta, sem veredito automático), foco do fundo
   e a régua do fundo nos 10 critérios de julgamento (texto do fundo no lugar da regra padrão).
   Salva sozinho (como os outros campos de Config); o servidor valida e devolve a tese limpa (app/tese.py). */
(function () {
  const card = document.getElementById("teseCard");
  if (!card) return;
  const $t = (s) => card.querySelector(s), $$t = (s) => Array.from(card.querySelectorAll(s));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const NUM = ["ev_multiple", "ev_max_mm", "margin_min", "rev_growth_min", "industry_growth_min", "leverage_max", "customer_conc_max", "capex_max",
    "recurring_min", "growth_floor", "revenue_min_mm", "revenue_max_mm", "ebitda_min_mm", "ebitda_max_mm"];
  const FLAG_HINT = {
    out_of_size: "Precisa de uma faixa de porte em “Foco do fundo”.",
    excluded_sector: "Precisa dos setores que o fundo não investe em “Foco do fundo”.",
    out_of_region: "Precisa de pelo menos uma UF em “Foco do fundo”.",
  };
  let T = null, P = {}, UFS = [], FL = {}, RP = {}, MAXP = 6, timer = null, busy = false, editando = null;
  let ID = "", ATIVA = "", TESES = [], MAXT = 12, NOMEMODO = "";   // várias teses: a aberta na tela e a em uso
  let RG = [], MAXRG = 300;                                          // régua: os 10 critérios com a regra padrão
  // critério próprio: "sn" = pergunta de sim ou não (a IA responde) ou "num" = número com limite (o app compara)
  let MODO = "sn", GRUPO = 0, PRONTOS = [], PRONTO = "";
  // Tipos, escalas e períodos dos limites próprios vêm do servidor (app/tese.py); estes são só o reserva.
  let PC = { tipos: { pct: "Percentual (%)", moeda: "Valor em dinheiro", multiplo: "Múltiplo (x)", numero: "Quantidade", prazo: "Prazo (tempo)", simnao: "Sim ou não" },
    moedas: { "R$": "R$", "R$ mil": "R$ mil", "R$ mi": "R$ milhões", "R$ bi": "R$ bilhões", "US$": "US$", "US$ mil": "US$ mil", "US$ mi": "US$ milhões" },
    prazos: ["dias", "meses", "anos"],
    periodos: { "": "o dado mais recente do material", ultimo_ano: "último ano fiscal", ltm: "últimos 12 meses (LTM)", media_3a: "média dos últimos 3 anos", proximo_ano: "projeção do próximo ano", atual: "posição atual (hoje)" } };
  const br = (v) => (v === 0 || v === "0" ? "" : String(v).replace(".", ","));
  const num = (v) => (v == null ? "" : String(v).replace(".", ","));
  const copia = (o) => JSON.parse(JSON.stringify(o));
  // o mesmo critério que o servidor usa para limites salvos antes dos tipos
  function tipoDe(c) {
    if (c.tipo && PC.tipos[c.tipo]) return c.tipo;
    const u = String(c.unidade || "").trim().toLowerCase();
    if (u.startsWith("%")) return "pct";
    if (u === "x" || u.startsWith("x ")) return "multiplo";
    if (/^(r\$|us\$|€)/.test(u)) return "moeda";
    if (["dia", "dias", "mês", "mes", "meses", "ano", "anos"].includes(u)) return "prazo";
    return "numero";
  }
  const unidadeDe = (tipo, un) => (tipo === "pct" ? "%" : tipo === "multiplo" ? "x" : tipo === "simnao" ? "" : un || "");
  const DICAS = {   // exemplos do campo "Como o seu fundo mede", por tipo
    pct: ["Ex.: 8", "Ex.: clientes perdidos no ano ÷ clientes no início do ano"],
    moeda: ["Ex.: 400", "Ex.: despesas de vendas e marketing do ano ÷ clientes novos no ano"],
    multiplo: ["Ex.: 3", "Ex.: dívida líquida ÷ EBITDA do ano"],
    numero: ["Ex.: 50", "Ex.: clientes ativos no fim do ano"],
    prazo: ["Ex.: 18", "Ex.: meses até a margem de um cliente novo pagar o CAC"],
    simnao: ["", "Ex.: tem patente, marca forte ou contratos longos que seguram os clientes"],
  };
  const tiposNum = () => Object.fromEntries(Object.entries(PC.tipos).filter(([k]) => k !== "simnao"));

  // Limites próprios: entram na grade junto com os fixos. No limite, zero é um valor válido.
  function paintProprios() {
    const lista = $t("#tsCl"), lim = T.custom_limits || [];
    if (!(lista.contains(document.activeElement) && document.activeElement.matches("input"))) {
      lista.innerHTML = lim.map((c) => {
        const tipo = tipoDe(c), un = c.unidade ? `<em>${esc(c.unidade)}</em>` : "";
        const campo = (attr, v, rot) => `<input ${attr} inputmode="decimal" aria-label="${rot} de ${esc(c.nome)}" value="${esc(num(v))}" />`;
        const corpo = tipo === "simnao" ? `<em>passa com</em><b class="ts-cl-sn">${c.valor ? "Sim" : "Não"}</b>`
          : c.op === "entre" ? `<em>entre</em>${campo("data-cl-valor", c.valor, "Início da faixa")}<em>e</em>${campo("data-cl-valor2", c.valor2, "Fim da faixa")}${un}`
          : `<em>${c.op === "min" ? "no mínimo" : "até"}</em>${campo("data-cl-valor", c.valor, "Limite")}${un}`;
        return `<div class="ts-f ts-cl" data-clid="${esc(c.id)}">
        <span class="ts-cl-h"><span class="ts-cl-n" title="${esc(c.como || c.nome)}">${esc(c.nome)}</span>
          <span class="ts-cl-a"><button type="button" data-cl-edit>Editar</button><button type="button" data-cl-del>Remover</button></span></span>
        <div class="ts-in">${corpo}</div>
        <small>“${esc(RP[c.id] || c.nome)}”</small></div>`;
      }).join("");
    }
    $t("#tsClAdd").hidden = lim.length >= MAXP || !$t("#tsClForm").hidden;
  }
  const opcoes = (obj, atual) => Object.entries(obj).map(([v, r]) => `<option value="${esc(v)}"${v === atual ? " selected" : ""}>${esc(r)}</option>`).join("");
  // Ajusta o formulário ao tipo: condições, sufixo do número, escala/unidade e exemplos.
  function ajustarForm(manterOp) {
    const sn = MODO === "sn", tipo = sn ? "simnao" : $t("#tsClTipo").value, op = $t("#tsClOp");
    const ops = sn ? { sim: "Sim", nao: "Não" } : { max: "até (máximo)", min: "no mínimo", entre: "entre (faixa)" };
    const antes = manterOp && ops[op.value] ? op.value : Object.keys(ops)[0];
    op.innerHTML = opcoes(ops, antes);
    const entre = op.value === "entre";
    $t("#tsClForm").classList.toggle("sn", sn);
    $$t("[data-cl-modo]").forEach((b) => { const on = b.dataset.clModo === MODO; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); });
    $t("#tsClTipoW").hidden = sn; $t("#tsClPerW").hidden = sn;
    $t("#tsClNomeT").textContent = sn ? "Pergunta" : "Nome do critério";
    $t("#tsClNome").placeholder = sn ? "Ex.: É defensável? O fundador fica na transição?" : "Ex.: CAC, churn, receita por cliente";
    $t("#tsClOpT").textContent = sn ? "Passa quando a resposta for" : "Condição";
    $t("#tsClComoT").innerHTML = (sn ? "O que conta como sim" : "Como o seu fundo mede") + ' <em class="muted">(opcional, vai para a IA)</em>';
    $t("#tsClNota").textContent = sn
      ? "A IA lê o material e responde a pergunta com a evidência, a fonte e o grau de certeza, como nos critérios de julgamento. Sem base para responder, fica “?” e vira pergunta para o vendedor. Para contar como deal-breaker, ligue-o em Deal-breakers, logo abaixo."
      : "A IA procura o número no material, na unidade e no período do limite, e o app compara com o seu limite. Sem o dado, o critério fica como “?” e a IA é orientada a incluir uma pergunta para o vendedor. Para o limite contar como deal-breaker, ligue-o em Deal-breakers, logo abaixo.";
    $t("#tsClV1").hidden = sn; $t("#tsClV2").hidden = sn || !entre;
    $t("#tsClV1T").textContent = entre ? "De" : "Valor";
    const sel = $t("#tsClUnSel"), txt = $t("#tsClUn");
    const comSelect = tipo === "moeda" || tipo === "prazo";
    $t("#tsClUnW").hidden = !(comSelect || tipo === "numero");
    $t("#tsClUnT").innerHTML = tipo === "moeda" ? "Moeda e escala" : tipo === "prazo" ? "Medido em" : 'Unidade <em class="muted">(opcional)</em>';
    $t("#tsClUnSelW").hidden = !comSelect; txt.hidden = tipo !== "numero";
    if (comSelect) {
      const lista = tipo === "moeda" ? PC.moedas : Object.fromEntries(PC.prazos.map((p) => [p, p]));
      const atual = lista[sel.value] !== undefined ? sel.value : tipo === "moeda" ? "R$ mil" : "meses";
      sel.innerHTML = opcoes(lista, atual);
    }
    const suf = tipo === "pct" ? "%" : tipo === "multiplo" ? "x" : comSelect ? sel.value : txt.value.trim();
    $$t("#tsClForm .ts-cl-suf").forEach((em) => { em.textContent = suf; });
    const [exV, exC] = DICAS[tipo] || DICAS.numero;
    $t("#tsClValor").placeholder = exV;
    $t("#tsClComo").placeholder = exC;
    previa();
  }
  function lerForm() {
    const tipo = MODO === "sn" ? "simnao" : $t("#tsClTipo").value, op = $t("#tsClOp").value;
    const un = tipo === "moeda" || tipo === "prazo" ? $t("#tsClUnSel").value : unidadeDe(tipo, $t("#tsClUn").value.trim());
    const c = { nome: $t("#tsClNome").value.trim(), tipo, unidade: un, periodo: tipo === "simnao" ? "" : $t("#tsClPer").value, como: $t("#tsClComo").value.trim() };
    if (tipo === "simnao") Object.assign(c, { op: "igual", valor: op === "sim" });
    else Object.assign(c, { op, valor: $t("#tsClValor").value.trim(), ...(op === "entre" ? { valor2: $t("#tsClValor2").value.trim() } : {}) });
    return c;
  }
  // A regra em português, do jeito que o app vai decidir.
  function previa() {
    const c = lerForm(), nome = esc(c.nome || "o critério");
    const val = (v) => {
      const n = String(v || "").trim(), u = c.unidade || "";
      if (!n) return "…";
      if (u === "%" || u === "x") return esc(n + u);
      const m = u.match(/^(R\$|US\$|€)\s*(.*)$/);
      return esc(m ? `${m[1]} ${n}${m[2] ? " " + m[2] : ""}` : n + (u ? " " + u : ""));
    };
    const per = c.periodo ? ` Período: ${esc(PC.periodos[c.periodo] || "")}.` : "";
    let regra;
    if (c.tipo === "simnao") regra = `A IA responde “${esc(c.nome || "a pergunta")}” com a justificativa e a fonte. Passa (Y) quando a resposta for <b>${c.valor ? "sim" : "não"}</b>; se for ${c.valor ? "não" : "sim"}, fica N.`;
    else if (c.op === "entre") regra = `Passa (Y) quando ${nome} estiver <b>entre ${val(c.valor)} e ${val(c.valor2)}</b>; fora da faixa, fica N.`;
    else regra = `Passa (Y) quando ${nome} for <b>${c.op === "min" ? "no mínimo" : "até"} ${val(c.valor)}</b>; ${c.op === "min" ? "abaixo" : "acima"} disso, fica N.`;
    $t("#tsClPrev").innerHTML = `${window.ic ? window.ic("check", 12, 2.4) : ""}<span>${regra}${per} ${c.tipo === "simnao" ? "Sem base no material para responder" : "Sem o dado no material"}, fica “?”.</span>`;
  }
  function abrirForm(c) {
    editando = c ? c.id : null;
    const tipo = c ? tipoDe(c) : "pct";
    MODO = c ? (tipo === "simnao" ? "sn" : "num") : "sn";        // critério novo começa na pergunta de sim ou não
    PRONTO = "";
    $t("#tsClTit").textContent = c ? `Editar ${c.nome}` : "Novo critério";
    $t("#tsClOk").textContent = c ? "Salvar" : "Adicionar";
    $t("#tsClLib").hidden = !!c || !PRONTOS.length;
    if (!c) paintProntos();
    $t("#tsClNome").value = c ? c.nome : "";
    $t("#tsClTipo").innerHTML = opcoes(tiposNum(), tipo === "simnao" ? "pct" : tipo);
    $t("#tsClPer").innerHTML = opcoes(PC.periodos, c ? c.periodo || "" : "");
    $t("#tsClUnSel").innerHTML = "";
    if (c && (tipo === "moeda" || tipo === "prazo")) $t("#tsClUnSel").innerHTML = opcoes({ [c.unidade]: c.unidade }, c.unidade);
    $t("#tsClUn").value = c && tipo === "numero" ? c.unidade || "" : "";
    $t("#tsClOp").innerHTML = `<option value="${tipo === "simnao" ? (c && !c.valor ? "nao" : "sim") : c ? c.op : "max"}"></option>`;
    $t("#tsClValor").value = c && tipo !== "simnao" ? num(c.valor) : "";
    $t("#tsClValor2").value = c && c.op === "entre" ? num(c.valor2) : "";
    $t("#tsClComo").value = c ? c.como : "";
    $t("#tsClErr").textContent = "";
    ajustarForm(true);
    if (c && (tipo === "moeda" || tipo === "prazo")) {          // escala salva fora da lista (limite antigo): continua disponível
      const sel = $t("#tsClUnSel");
      if (![...sel.options].some((o) => o.value === c.unidade)) sel.insertAdjacentHTML("beforeend", `<option value="${esc(c.unidade)}">${esc(c.unidade)}</option>`);
      sel.value = c.unidade; ajustarForm(true);
    }
    $t("#tsClForm").hidden = false;
    $t("#tsClAdd").hidden = true;
    $t("#tsClNome").focus();
  }
  // Biblioteca: grupos em abas; clicar num pronto preenche o formulário (o usuário ajusta e adiciona).
  function resumoPronto(it) {
    if (it.tipo === "simnao") return it.valor ? "passa com sim" : "passa com não";
    if (it.valor == null) return "você define o valor";
    const v = it.unidade === "%" || it.unidade === "x" ? num(it.valor) + it.unidade
      : /^(R\$|US\$)/.test(it.unidade) ? it.unidade.replace(/^(R\$|US\$)\s*(.*)$/, (m, a, b) => `${a} ${num(it.valor)}${b ? " " + b : ""}`)
      : `${num(it.valor)} ${it.unidade}`.trim();
    return (it.op === "min" ? "≥ " : "≤ ") + v;
  }
  function paintProntos() {
    if (!PRONTOS.length) return;
    GRUPO = Math.min(GRUPO, PRONTOS.length - 1);
    const ja = new Set((T.custom_limits || []).map((c) => c.nome.toLowerCase()));
    $t("#tsClGrupos").innerHTML = PRONTOS.map((g, i) => `<button type="button" class="iv-chip sm${i === GRUPO ? " on" : ""}" role="tab" aria-selected="${i === GRUPO}" data-cl-grupo="${i}">${esc(g.grupo)}</button>`).join("");
    $t("#tsClProntos").innerHTML = PRONTOS[GRUPO].itens.map((it, i) => {
      const k = `${GRUPO}:${i}`, tem = ja.has(it.nome.toLowerCase());
      return `<button type="button" class="ts-cl-pronto${PRONTO === k ? " on" : ""}" data-cl-pronto="${k}"${tem ? " disabled" : ""}
        title="${esc(tem ? "Já está nesta tese" : it.como)}"><b>${esc(it.nome)}</b><em>${tem ? "já na tese" : esc(resumoPronto(it))}</em></button>`;
    }).join("");
  }
  function aplicarPronto(k) {
    const [g, i] = k.split(":").map(Number), it = ((PRONTOS[g] || {}).itens || [])[i];
    if (!it) return;
    PRONTO = k;
    MODO = it.tipo === "simnao" ? "sn" : "num";
    $t("#tsClNome").value = it.nome;
    if (MODO === "num") {
      $t("#tsClTipo").value = it.tipo;
      $t("#tsClOp").innerHTML = `<option value="${esc(it.op)}"></option>`;
      $t("#tsClUnSel").innerHTML = it.tipo === "moeda" || it.tipo === "prazo" ? opcoes({ [it.unidade]: it.unidade }, it.unidade) : "";
      $t("#tsClUn").value = it.tipo === "numero" ? it.unidade || "" : "";
      $t("#tsClValor").value = it.valor == null ? "" : num(it.valor);
      $t("#tsClValor2").value = "";
      $t("#tsClPer").value = it.periodo || "";
    } else {
      $t("#tsClOp").innerHTML = `<option value="${it.valor ? "sim" : "nao"}"></option>`;
    }
    $t("#tsClComo").value = it.como || "";
    $t("#tsClErr").textContent = "";
    ajustarForm(true);
    paintProntos();
    if (MODO === "num" && it.valor == null) $t("#tsClValor").focus();
  }

  function fecharForm() {
    editando = null;
    $t("#tsClForm").hidden = true;
    paintProprios();
  }
  async function enviarForm() {
    const novo = lerForm();
    const erro = (m) => { $t("#tsClErr").textContent = m; };
    if (!novo.nome) return erro(novo.tipo === "simnao" ? "Escreva a pergunta (ex.: É defensável?)." : "Dê um nome ao critério.");
    if (novo.tipo !== "simnao" && !novo.valor) return erro(novo.op === "entre" ? "Informe o começo da faixa." : "Informe o valor do limite.");
    if (novo.op === "entre" && !novo.valor2) return erro("Informe o fim da faixa.");
    clearTimeout(timer);
    const t = read();
    const atual = editando && t.custom_limits.find((c) => c.id === editando);
    if (atual) { Object.keys(atual).forEach((k) => { if (k !== "id") delete atual[k]; }); Object.assign(atual, novo); }
    else t.custom_limits.push(novo);
    const r = await save(t, false);
    if (r === true) fecharForm(); else erro(r);
  }
  // Trocar de perfil ou restaurar o padrão muda os limites fixos; os criados pelo usuário continuam.
  function comProprios(base) {
    const t = copia(base);
    t.custom_limits = copia(T.custom_limits || []);
    t.custom_limits.forEach((c) => { t.flags_on[c.id] = !!T.flags_on[c.id]; });
    t.reguas = copia(T.reguas || {});                       // a régua é do fundo: trocar de perfil não apaga
    t.ev_multiple = T.ev_multiple;                          // o múltiplo é do tipo de deal (SaaS 6x, indústria 5x): também fica
    return t;
  }

  function paint() {
    $t("#tsPerfis").innerHTML = Object.entries(P).map(([k, p]) =>
      `<button type="button" class="iv-chip${T.perfil === k ? " on" : ""}" data-perfil="${k}">${esc(p.nome)}</button>`).join("");
    $$t("[data-k]").forEach((el) => {
      const k = el.dataset.k; if (k === "flags_to_pass") return;
      if (document.activeElement === el) return;
      el.value = NUM.includes(k) ? br(T[k]) : (T[k] == null ? "" : T[k]);
    });
    const growth = `<span class="ts-inline">abaixo de <input data-k="growth_floor" inputmode="decimal" value="${esc(br(T.growth_floor))}" /> % a.a.</span>`;
    const typing = $t("#tsFlags").contains(document.activeElement) && document.activeElement.matches("input[data-k]");
    if (!typing) $t("#tsFlags").innerHTML = Object.keys(FL).map((k) => {
      const dis = !!FLAG_HINT[k] && !canOn(k);
      return `<label class="iv-sw ts-flag${dis ? " dis" : ""}"><input type="checkbox" data-flag="${k}"${T.flags_on[k] ? " checked" : ""}${dis ? " disabled" : ""} /><span class="iv-sw-ui"></span>
        <span>${k === "growth_below_7" ? "crescimento da empresa " + growth : esc(FL[k])}${dis ? `<em>${esc(FLAG_HINT[k])}</em>` : ""}</span></label>`;
    }).join("");
    const on = Object.keys(FL).filter((k) => T.flags_on[k]).length;
    $t("#tsN").innerHTML = Array.from({ length: Math.max(1, on) }, (_, i) => `<option value="${i + 1}"${T.flags_to_pass === i + 1 ? " selected" : ""}>${i + 1}</option>`).join("");
    $t("#tsNof").textContent = `ou mais dos ${on} deal-breakers ligados forem acionados.`;
    $t("#tsUfs").innerHTML = UFS.map((u) => `<button type="button" class="iv-chip sm${T.ufs.includes(u) ? " on" : ""}" data-uf="${u}">${u}</button>`).join("");
    paintProprios();
    paintRegua();
  }
  // Régua do fundo: um campo por critério de julgamento; vazio = a regra padrão (mostrada embaixo).
  function paintRegua() {
    const rg = T.reguas || {}, n = RG.filter((r) => rg[r.k]).length;
    $t("#tsReguaSum").textContent = n ? `${n} de ${RG.length} critérios com a régua do fundo` : `Usando a regra padrão nos ${RG.length || 10} critérios`;
    const lista = $t("#tsRgLista");
    if (lista.contains(document.activeElement) && document.activeElement.matches("textarea")) return;
    lista.innerHTML = RG.map((r) => {
      const v = rg[r.k] || "";
      return `<div class="ts-rg" data-rg="${esc(r.k)}">
        <span class="ts-rg-h"><span><b>${esc(r.rotulo)}</b> <i>· ${esc(r.pt)}</i></span>${v ? `<span class="ts-rg-tag">régua do fundo</span>` : ""}</span>
        <textarea class="ts-txt" data-regua="${esc(r.k)}" rows="2" maxlength="${MAXRG}" spellcheck="false"
          aria-label="Régua do fundo para ${esc(r.rotulo)}" placeholder="Atende quando… (vazio = regra padrão)">${esc(v)}</textarea>
        <span class="ts-rg-p">${v ? "No lugar da regra padrão: " : "Regra padrão: "}${esc(r.padrao)}${v ? `<button type="button" data-rg-limpar="${esc(r.k)}">Usar a regra padrão</button>` : ""}</span>
      </div>`;
    }).join("");
  }
  function canOn(k) {
    if (k === "out_of_size") return ["revenue_min_mm", "revenue_max_mm", "ebitda_min_mm", "ebitda_max_mm"].some((x) => +T[x] > 0);
    if (k === "excluded_sector") return !!(T.sectors_excluded || "").trim();
    if (k === "out_of_region") return T.ufs.length > 0;
    return true;
  }
  function read() {
    const t = JSON.parse(JSON.stringify(T));
    $$t("[data-k]").forEach((el) => {
      const k = el.dataset.k, v = el.value.trim();
      if (k === "ev_multiple") { if (v !== "") t[k] = v.replace(/[x×]/gi, "").trim(); }   // vazio: fica o múltiplo salvo
      else if (NUM.includes(k)) t[k] = v === "" ? 0 : v;
      else if (k === "profitable_years" || k === "flags_to_pass") t[k] = +v;
      else t[k] = v;
    });
    $$t("[data-flag]").forEach((c) => { t.flags_on[c.dataset.flag] = c.checked; });
    $$t("[data-cl-valor], [data-cl-valor2]").forEach((el) => {
      const c = t.custom_limits.find((x) => x.id === el.closest("[data-clid]").dataset.clid), v = el.value.trim();
      if (c && v) c[el.hasAttribute("data-cl-valor2") ? "valor2" : "valor"] = v;   // campo vazio: mantém o último valor válido
    });
    if (RG.length) {
      t.reguas = {};
      $$t("[data-regua]").forEach((el) => { const v = el.value.trim(); if (v) t.reguas[el.dataset.regua] = v; });
    }
    return t;
  }
  function status(html, err) { const s = $t("#tsSaved"); s.innerHTML = html; s.classList.toggle("err", !!err); }
  async function save(t, custom) {
    if (custom) t.perfil = "custom";
    busy = true;
    try {
      const r = await fetch("/api/tese", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ id: ID, tese: t }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || d.detail || "Não consegui salvar agora.");
      T = d.tese; FL = d.flags; RP = d.rotulos || {}; paint();
      if (d.teses) { TESES = d.teses; ATIVA = d.ativa; paintTeses(); }
      $t("#tsResumo").textContent = d.resumo;
      status(`<span class="save-chip">${window.ic ? ic("check", 12, 2.6) : ""}Salvo</span> `
        + (ID === ATIVA ? "vale para as próximas análises" : "use “Usar nas análises” para ela valer"));
      busy = false;
      return true;
    } catch (e) { status(esc(e.message), true); busy = false; return e.message; }
  }
  const later = (perfil = true) => { clearTimeout(timer); status(""); timer = setTimeout(() => save(read(), perfil), 700); };

  card.addEventListener("input", (e) => {
    if (e.target.matches("input[data-k], textarea[data-k]")) later(e.target.dataset.k !== "ev_multiple");   // o múltiplo não é limite do perfil
    else if (e.target.matches("[data-regua]")) later(false);
    else if (e.target.matches("[data-cl-valor], [data-cl-valor2]") && e.target.value.trim()) later(false);
    else if (e.target.matches("#tsClUn")) ajustarForm(true);
    else if (e.target.closest("#tsClForm")) previa();
  });
  card.addEventListener("change", (e) => {
    if (e.target.matches("select[data-k], [data-flag]")) { clearTimeout(timer); save(read(), true); }
    else if (e.target.matches("input[data-k], textarea[data-k]")) { clearTimeout(timer); save(read(), e.target.dataset.k !== "ev_multiple"); }
    else if (e.target.matches("[data-cl-valor], [data-cl-valor2]")) { clearTimeout(timer); save(read(), false); }
    else if (e.target.matches("[data-regua]")) { clearTimeout(timer); save(read(), false); }
    else if (e.target.matches("#tsClTipo")) ajustarForm(false);
    else if (e.target.matches("#tsClOp, #tsClUnSel")) ajustarForm(true);
    else if (e.target.closest("#tsClForm")) previa();
  });
  card.addEventListener("keydown", (e) => {
    if (e.target.matches("#tsTNomeIn")) {
      if (e.key === "Enter") { e.preventDefault(); enviarNome(); } else if (e.key === "Escape") fecharNome();
      return;
    }
    if (e.key === "Enter" && e.target.matches("#tsClForm input")) { e.preventDefault(); enviarForm(); }
  });
  card.addEventListener("click", (e) => {
    const ab = e.target.closest("[data-tese-abrir]");
    if (ab) { if (ab.dataset.teseAbrir !== ID) { clearTimeout(timer); fecharNome(); load(ab.dataset.teseAbrir); } return; }
    if (e.target.closest("[data-tese-nova]")) { abrirNome("nova"); return; }
    if (e.target.closest("[data-tese-renomear]")) { abrirNome("renomear"); return; }
    if (e.target.closest("#tsTNomeCancel")) { fecharNome(); return; }
    if (e.target.closest("#tsTNomeOk")) { enviarNome(); return; }
    if (e.target.closest("[data-tese-ativar]")) { acao({ acao: "ativar", id: ID }, "Essa tese passa a valer nas próximas análises"); return; }
    if (e.target.closest("[data-tese-excluir]")) {
      const nome = (TESES.find((x) => x.id === ID) || {}).nome || "esta tese";
      dlgConfirmar({ titulo: `Excluir ${nome}?`, texto: "As análises já feitas com ela continuam com a tese que usaram.", ok: "Excluir", perigo: true })
        .then((ok) => { if (ok) acao({ acao: "excluir", id: ID }, "Tese excluída"); });
      return;
    }
    const lp = e.target.closest("[data-rg-limpar]");
    if (lp) {
      clearTimeout(timer);
      const el = $t(`[data-regua="${lp.dataset.rgLimpar}"]`); if (el) el.value = "";
      save(read(), false); return;
    }
    if (e.target.closest("#tsClAdd")) { abrirForm(null); return; }
    const md = e.target.closest("[data-cl-modo]");
    if (md) { if (MODO !== md.dataset.clModo) { MODO = md.dataset.clModo; PRONTO = ""; ajustarForm(false); paintProntos(); } return; }
    const gr = e.target.closest("[data-cl-grupo]");
    if (gr) { GRUPO = +gr.dataset.clGrupo; paintProntos(); return; }
    const pr = e.target.closest("[data-cl-pronto]");
    if (pr) { if (!pr.disabled) aplicarPronto(pr.dataset.clPronto); return; }
    if (e.target.closest("#tsClCancel")) { fecharForm(); return; }
    if (e.target.closest("#tsClOk")) { enviarForm(); return; }
    const linha = e.target.closest("[data-clid]");
    if (linha && e.target.closest("[data-cl-edit]")) {
      abrirForm((T.custom_limits || []).find((c) => c.id === linha.dataset.clid));
      return;
    }
    if (linha && e.target.closest("[data-cl-del]")) {
      clearTimeout(timer);
      const t = read();
      t.custom_limits = t.custom_limits.filter((c) => c.id !== linha.dataset.clid);
      if (editando === linha.dataset.clid) fecharForm();
      save(t, false);
      return;
    }
    const p = e.target.closest("[data-perfil]");
    if (p) { clearTimeout(timer); save(comProprios(P[p.dataset.perfil].tese), false); return; }
    const u = e.target.closest("[data-uf]");
    if (u) {
      const t = read(); const i = t.ufs.indexOf(u.dataset.uf);
      if (i >= 0) t.ufs.splice(i, 1); else t.ufs.push(u.dataset.uf);
      clearTimeout(timer); save(t, true); return;
    }
    if (e.target.closest("#tsReset")) { clearTimeout(timer); save(comProprios(P.search_fund.tese), false); }
  });

  // ------------------------------------------------------------ várias teses
  function paintTeses() {
    $t("#tsTeses").innerHTML = TESES.map((x) => `<button type="button" class="ts-tchip${x.id === ID ? " on" : ""}" role="tab" `
      + `aria-selected="${x.id === ID}" data-tese-abrir="${esc(x.id)}" title="${esc(x.resumo)}">${esc(x.nome)}`
      + `${x.id === ATIVA ? `<em>em uso</em>` : ""}</button>`).join("")
      + (TESES.length < MAXT ? `<button type="button" class="ts-tchip add" data-tese-nova>+ Nova tese</button>` : "");
    const ativa = ID === ATIVA;
    $t("#tsTAcoes").innerHTML = (ativa
      ? `<span class="ts-emuso">${window.ic ? ic("check", 12, 2.6) : ""} Em uso nas próximas análises e na nota da Prospecção</span>`
      : `<button type="button" class="cta small" data-tese-ativar>Usar nas análises</button>`)
      + `<button type="button" class="lic-link" data-tese-renomear>Renomear</button>`
      + (TESES.length > 1 ? `<button type="button" class="lic-link ts-texcluir" data-tese-excluir>Excluir</button>` : "");
    const nome = (TESES.find((x) => x.id === ID) || {}).nome || "";
    $t("#tsEditando").textContent = TESES.length > 1 && nome ? "· " + nome : "";
    document.dispatchEvent(new CustomEvent("teses-mudaram", { detail: { teses: TESES, ativa: ATIVA } }));
  }
  function abrirNome(modo) {
    NOMEMODO = modo;
    const f = $t("#tsTNome"), atual = (TESES.find((x) => x.id === ID) || {}).nome || "";
    f.hidden = false;
    $t("#tsTNomeLbl").textContent = modo === "nova" ? "Nome da nova tese" : "Novo nome";
    $t("#tsTNomeOk").textContent = modo === "nova" ? "Criar" : "Salvar";
    $t("#tsTNomeHint").textContent = modo === "nova" ? `Começa como cópia de “${atual}”; depois é só ajustar os limites.` : "";
    const i = $t("#tsTNomeIn"); i.value = modo === "nova" ? "" : atual; i.focus(); i.select();
  }
  function fecharNome() { NOMEMODO = ""; const f = $t("#tsTNome"); if (f) f.hidden = true; }
  async function enviarNome() {
    const nome = ($t("#tsTNomeIn").value || "").trim();
    if (!nome) { $t("#tsTNomeHint").textContent = "Dê um nome para a tese (ex.: Tese de SaaS)."; $t("#tsTNomeIn").focus(); return; }
    const nova = NOMEMODO === "nova";
    const d = await acao({ acao: nova ? "nova" : "renomear", id: ID, nome }, nova ? "Tese criada" : "Nome salvo", false);
    if (d) { fecharNome(); load(nova ? d.id : ID); }
  }
  async function acao(body, okMsg, recarregar = true) {
    clearTimeout(timer);
    try {
      const r = await fetch("/api/tese/acao", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || d.detail || "Não consegui fazer isso agora.");
      if (okMsg && window.toast) toast(okMsg, "ok");
      if (recarregar) load(body.acao === "excluir" ? d.ativa : ID);
      return d;
    } catch (e) { status(esc(e.message), true); return null; }
  }

  async function load(id) {
    if (busy) return;
    try {
      const d = await fetch("/api/tese" + (id ? "?id=" + encodeURIComponent(id) : ID ? "?id=" + encodeURIComponent(ID) : "")).then((r) => r.json());
      T = d.tese; FL = d.flags; UFS = d.ufs; P = d.perfis; RP = d.rotulos || {}; MAXP = d.max_proprios || MAXP;
      ID = d.id || ""; ATIVA = d.ativa || ID; TESES = d.teses || []; MAXT = d.max_teses || MAXT;
      if (d.proprios && d.proprios.tipos) { PC = d.proprios; PRONTOS = d.proprios.prontos || []; }
      if (Array.isArray(d.reguas_padrao)) { RG = d.reguas_padrao; MAXRG = d.max_regua || MAXRG; }
      paint(); paintTeses(); $t("#tsResumo").textContent = d.resumo; status("");
    } catch (e) { $t("#tsResumo").textContent = "Não consegui carregar a tese agora."; }
  }
  window.loadTese = () => load();
  load();
})();
