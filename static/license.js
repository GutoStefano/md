/* Licença (mensalidade + teste grátis): tela de bloqueio/cadastro, cartão em Configurações e avisos. */
(function () {
  const $ = (s) => document.querySelector(s);
  let LIC = null, readOnly = false, keyMode = false;

  const fmtDate = (iso) => { if (!iso) return "—"; const p = String(iso).split("-"); return p.length === 3 ? `${p[2]}/${p[1]}/${p[0]}` : iso; };
  const PILL = { em_dia: ["Ativa", "ok"], carencia: ["Pagamento pendente", "warn"], vencida: ["Vencida", "bad"],
    suspensa: ["Suspensa", "bad"], cancelada: ["Cancelada", "bad"], sem_licenca: ["Não ativada", "bad"],
    nao_confirmada: ["Não confirmada", "bad"], expirada_offline: ["Sem conferência", "bad"],
    teste: ["Teste grátis", "info"], teste_encerrado: ["Teste encerrado", "bad"] };

  async function call(path, body) {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body || {}) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || "Falha");
    return d;
  }
  const show = (id, on) => { const e = $(id); if (e) e.classList.toggle("hidden", !on); };
  const plural = (n, s, p) => `${n} ${n === 1 ? s : p}`;
  // carência: "hoje", "amanhã" ou "em 3 dias" (nunca "em 0 dia(s)")
  const quandoBloqueia = (d) => { const n = Math.max(0, Math.floor(+d || 0)); return n === 0 ? "hoje" : n === 1 ? "amanhã" : `em ${n} dias`; };
  function trialLine(s) {
    const parts = [plural(s.uses_left ?? 0, "análise restante", "análises restantes")];
    if (s.trial_end) parts.push("termina em " + fmtDate(s.trial_end));
    return parts.join(" · ");
  }
  function openUrl(url) { if (url) call("/api/open-url", { url }).catch(() => {}); }
  function buy() {
    const s = LIC || {};
    if (s.sales_url) openUrl(s.sales_url);
    else if (s.sales_email) openUrl("mailto:" + s.sales_email + "?subject=" + encodeURIComponent("Quero assinar o MergeDesk"));
  }


  // ---------------- janela de planos (venda dentro do app) ----------------
  let OFFER = null, plCycle = "mensal", plCtx = "";
  const brl = (v) => (+v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
  function plPrice(pl) {
    const f = OFFER.founder && OFFER.founder.active && pl.founder_price, m = f ? pl.founder_price : pl.price, free = OFFER.annual_months_free || 0;
    if (plCycle === "anual") { const tot = pl.annual_price ? pl.annual_price * 12 : m * (12 - free); return { monthly: tot / 12, total: tot, founder: !!f }; }
    return { monthly: m, total: m, founder: !!f };
  }
  async function loadOffer() {
    if (OFFER) return OFFER;
    try { const o = await call("/api/license/offer"); if (o && o.plans) OFFER = o; } catch (e) {}
    return OFFER;
  }
  function checkoutUrl(pl) {
    const s = LIC || {}, o = OFFER || {};
    const params = new URLSearchParams({ plano: pl.id, ciclo: plCycle });
    if (s.contact) params.set("nome", s.contact);
    if (s.customer) params.set("fundo", s.customer);
    if (s.email) params.set("email", s.email);
    if (o.sales_url) return o.sales_url + (o.sales_url.indexOf("?") >= 0 ? "&" : "?") + params.toString();
    const direct = pl.checkout && pl.checkout[plCycle];
    if (direct) return direct + (direct.indexOf("?") >= 0 ? "&" : "?") + "email=" + encodeURIComponent(s.email || "");
    const em = o.sales_email || s.sales_email;
    return em ? "mailto:" + em + "?subject=" + encodeURIComponent("Quero assinar o MergeDesk — " + pl.name + " (" + plCycle + ")") : "";
  }

  // ---------------- pagamento dentro do app ----------------
  let payPlan = null, payInvoice = "", payTimer = null, payMethod = "pix";
  function payView(which) {
    ["#plPayForm", "#plWait", "#plOk"].forEach((id) => show(id, id === which));
  }
  function startPay(pl) {
    payPlan = pl;
    const pr = plPrice(pl), an = plCycle === "anual", s = LIC || {};
    show("#plGrid", false); show(".pl-top", false); show("#plPay", true);
    document.querySelector(".pl-top").classList.add("hidden");
    $("#plPaySum").innerHTML = `<b>${pl.name} · ${an ? "anual" : "mensal"}</b><span>${an ? brl(pr.total) + " por ano (" + brl(Math.round(pr.monthly)) + "/mês)" : brl(pr.total) + " por mês"}</span>`;
    $("#plEmail").value = s.email || ""; $("#plName").value = s.contact || "";
    show("#plEmailL", !s.email); show("#plNameL", !s.contact);
    $("#plErr").textContent = ""; show("#plBack", true); payView("#plPayForm");
    setTimeout(() => $("#plDoc").focus(), 60);
  }
  function backToPlans() {
    clearInterval(payTimer); payTimer = null;
    show("#plPay", false); show("#plGrid", true); document.querySelector(".pl-top").classList.remove("hidden");
  }
  async function goPay() {
    const doc = $("#plDoc").value.replace(/\D/g, ""), email = $("#plEmail").value.trim(), name = $("#plName").value.trim();
    if (doc.length !== 11 && doc.length !== 14) { $("#plErr").textContent = "Informe um CPF (11 dígitos) ou CNPJ (14 dígitos)."; return; }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) { $("#plErr").textContent = "Informe um e-mail válido."; return; }
    if (name.length < 2) { $("#plErr").textContent = "Informe seu nome."; return; }
    const btn = $("#plGo"); btn.disabled = true; const old = btn.textContent; btn.textContent = "Gerando a cobrança…"; $("#plErr").textContent = "";
    try {
      const d = await call("/api/license/checkout", { plan: payPlan.id, cycle: plCycle, cpfCnpj: doc, email, name, fund: (LIC && LIC.customer) || "", method: payMethod });
      payInvoice = d.invoice_url || "";
      const pix = d.pix && d.pix.payload ? d.pix : null;
      show("#plPix", !!pix); show("#plReopen", !pix);
      if (pix) {
        $("#plPixImg").src = pix.image ? "data:image/png;base64," + pix.image : "";
        show("#plPixImg", !!pix.image);
        $("#plPixCode").value = pix.payload;
        $("#plWaitTxt").textContent = "Pague com o Pix abaixo. Assim que o pagamento for confirmado, o app destrava sozinho, sem digitar chave.";
      } else {
        openUrl(payInvoice);
        $("#plWaitTxt").textContent = "Abrimos a página segura de pagamento no seu navegador. Assim que o pagamento for confirmado, o app destrava sozinho, sem digitar chave.";
      }
      payView("#plWait");
      clearInterval(payTimer);
      payTimer = setInterval(async () => {
        try {
          const s = await call("/api/license/check", {});
          if (s.ok && !s.trial) {
            clearInterval(payTimer); payTimer = null; readOnly = false; render(s);
            $("#plOkTxt").textContent = `Obrigado${s.contact ? ", " + s.contact.split(" ")[0] : ""}! ${s.plan || "Sua assinatura"} ativa até ${fmtDate(s.paid_until)}. O MergeDesk já está liberado neste computador.`;
            $("#plEb").textContent = "Pagamento confirmado"; $("#plT").textContent = "Bem-vindo ao MergeDesk"; $("#plS").textContent = "";
            show("#plBack", false);
            payView("#plOk");
          }
        } catch (e) {}
      }, 8000);
    } catch (e) { $("#plErr").textContent = e.message; }
    btn.disabled = false; btn.textContent = old;
  }

  function ensurePlansDom() {
    if ($("#plWrap")) return;
    const w = document.createElement("div");
    w.id = "plWrap"; w.className = "pl-wrap hidden"; w.setAttribute("role", "dialog"); w.setAttribute("aria-modal", "true");
    w.innerHTML = '<div class="pl-box"><button class="pl-x" type="button" aria-label="Fechar">×</button>' +
      '<div class="pl-eyebrow" id="plEb">Planos</div><h2 id="plT">Planos do MergeDesk</h2><p class="pl-sub" id="plS"></p>' +
      '<div class="pl-top"><div class="pl-cyc"><button type="button" data-c="mensal" aria-pressed="true">Mensal</button>' +
      '<button type="button" data-c="anual" aria-pressed="false">Anual <span class="t" id="plFree">economize até 13%</span></button></div></div>' +
      '<div class="pl-grid" id="plGrid"></div>' +
      '<div class="pl-pay hidden" id="plPay"><button type="button" class="pl-back" id="plBack">← voltar aos planos</button>' +
      '<div class="pl-pay-sum" id="plPaySum"></div>' +
      '<div class="pl-pay-form" id="plPayForm"><label>CPF ou CNPJ<input type="text" id="plDoc" inputmode="numeric" placeholder="000.000.000-00 ou 00.000.000/0000-00" autocomplete="off"></label>' +
      '<label id="plEmailL">E-mail<input type="email" id="plEmail" placeholder="voce@seufundo.com.br" autocomplete="email"></label>' +
      '<label id="plNameL">Nome<input type="text" id="plName" placeholder="Seu nome" autocomplete="name"></label>' +
      '<div class="pl-meth" role="group" aria-label="Forma de pagamento"><button type="button" data-m="pix" aria-pressed="true">Pix</button><button type="button" data-m="card" aria-pressed="false">Cartão de crédito</button></div>' +
      '<button type="button" class="cta" id="plGo">Gerar cobrança</button><div class="pl-err" id="plErr"></div>' +
      '<p class="lic-legal">Ao continuar, você concorda com a <a href="#" data-priv>Política de Privacidade (LGPD)</a>. O pagamento é processado pelo Asaas.</p></div>' +
      '<div class="pl-wait hidden" id="plWait"><div class="pl-spin"></div><b>Aguardando a confirmação do pagamento…</b>' +
      '<span id="plWaitTxt"></span>' +
      '<div class="pl-pix hidden" id="plPix"><img id="plPixImg" alt="QR Code Pix" width="200" height="200">' +
      '<div class="pl-pixc"><input id="plPixCode" readonly aria-label="Código Pix copia e cola"><button type="button" class="cta" id="plPixCopy">Copiar código</button></div></div>' +
      '<button type="button" class="cta ghost" id="plReopen">Abrir a página de pagamento de novo</button></div>' +
      '<div class="pl-ok hidden" id="plOk"><div class="pl-check">✓</div><b>Assinatura ativa!</b><span id="plOkTxt">Obrigado. O MergeDesk já está liberado neste computador.</span>' +
      '<button type="button" class="cta" id="plDone">Começar a usar</button></div></div>' +
      '<div class="pl-foot"><button type="button" id="plKey">Já assinei e tenho a chave</button><button type="button" id="plRead" class="hidden">Ver histórico e relatórios</button><button type="button" id="plLater">Agora não</button></div></div>';
    document.body.appendChild(w);
    const close = () => { w.classList.add("hidden"); clearInterval(payTimer); payTimer = null; };
    w.querySelector(".pl-x").onclick = close; $("#plLater").onclick = close;
    $("#plBack").onclick = backToPlans;
    $("#plGo").onclick = goPay;
    $("#plDoc").addEventListener("keydown", (e) => { if (e.key === "Enter") goPay(); });
    $("#plReopen").onclick = () => payInvoice && openUrl(payInvoice);
    w.querySelectorAll(".pl-meth button").forEach((b) => b.addEventListener("click", () => {
      payMethod = b.dataset.m;
      w.querySelectorAll(".pl-meth button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
    }));
    $("#plPixCopy").onclick = () => {
      const b = $("#plPixCopy"), v = $("#plPixCode").value;
      if (!v) return;
      (navigator.clipboard ? navigator.clipboard.writeText(v) : Promise.reject()).catch(() => { $("#plPixCode").select(); document.execCommand("copy"); })
        .finally(() => { b.textContent = "Código copiado"; setTimeout(() => { b.textContent = "Copiar código"; }, 2500); });
    };
    $("#plDone").onclick = () => { close(); const t = document.querySelector('[data-tab="inicio"]'); if (t) t.click(); };
    $("#plRead").onclick = () => { close(); readOnly = true; keyMode = false; render(LIC); const t = document.querySelector('[data-tab="history"]'); if (t) t.click(); };
    w.addEventListener("click", (e) => { if (e.target === w) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !w.classList.contains("hidden")) close(); });
    $("#plKey").onclick = () => {
      close();
      if (LIC && LIC.ok) { const t = document.querySelector('[data-tab="settings"]'); if (t) t.click(); setTimeout(() => { const c = $("#licCard"); if (c) c.scrollIntoView({ behavior: "smooth", block: "center" }); const k = $("#licKey"); if (k) k.focus(); }, 150); }
      else { readOnly = false; keyMode = true; render(LIC); setTimeout(() => $("#licLockKey").focus(), 60); }
    };
    w.querySelectorAll(".pl-cyc button").forEach((b) => b.onclick = () => {
      plCycle = b.dataset.c; w.querySelectorAll(".pl-cyc button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false")); renderPlans();
    });
  }
  function renderPlans() {
    const g = $("#plGrid");
    g.innerHTML = OFFER.plans.map((pl, i) => {
      const pr = plPrice(pl), an = plCycle === "anual";
      return `<div class="pl-card${pl.highlight ? " hl" : ""}">${pl.highlight ? '<span class="rec">Recomendado para equipes</span>' : ""}` +
        `<h3>${pl.name}</h3><p class="tl">${pl.tagline || ""}</p>` +
        `<span class="was">${pr.monthly < pl.price ? brl(pl.price) + "/mês" : ""}</span>` +
        `<span class="now">${brl(Math.round(pr.monthly))}<small>/mês</small></span>` +
        `<ul>${pl.features.slice(0, 5).map((f) => "<li>" + f + "</li>").join("")}</ul>` +
        `<button type="button" class="cta${pl.highlight ? "" : " ghost"}" data-i="${i}">Assinar ${pl.name}</button></div>`;
    }).join("");
    g.querySelectorAll("button[data-i]").forEach((b) => b.onclick = () => {
      const pl = OFFER.plans[+b.dataset.i];
      if (OFFER.online_payment) return startPay(pl);
      const url = checkoutUrl(pl);
      if (url) openUrl(url);
    });
    const f = OFFER.founder || {};
    $("#plFree").textContent = OFFER.annual_label || ((OFFER.annual_months_free || 0) + " meses grátis");
  }
  async function openPlans(ctx) {
    if (!(await loadOffer())) { buy(); return; }
    ensurePlansDom(); plCtx = ctx || "";
    const s = LIC || {}, used = Math.max(0, (s.max_uses || 0) - (s.uses_left || 0)), name = (s.contact || "").split(" ")[0];
    const T = {
      ended: ["Seu teste terminou", `Continue de onde parou${name ? ", " + name : ""}.`,
        `Você rodou ${used} ${used === 1 ? "análise" : "análises"} no teste. Assine para seguir triando deals sem pausa; tudo o que você gerou continua no histórico.`],
      trial: ["Teste grátis", "Assine o MergeDesk",
        `Você ainda tem ${s.uses_left ?? 0} ${s.uses_left === 1 ? "análise" : "análises"} de teste. Assinando agora, você não perde o ritmo quando o teste acabar.`],
      "": ["Planos", "Planos do MergeDesk", "Escolha o plano ideal para o seu fundo."],
    }[plCtx] || ["Planos", "Planos do MergeDesk", ""];
    $("#plEb").textContent = T[0]; $("#plT").textContent = T[1]; $("#plS").textContent = T[2];
    const ended = plCtx === "ended";
    $("#plRead").classList.toggle("hidden", !ended);
    $("#plLater").classList.toggle("hidden", ended);
    backToPlans();
    renderPlans();
    $("#plWrap").classList.remove("hidden");
  }

  function renderLock(s) {
    const lock = $("#licLock");
    if (s.ok || readOnly) { lock.classList.add("hidden"); return; }
    const ended = s.code === "teste_encerrado", fresh = s.code === "sem_licenca";
    $("#licLockT").textContent = keyMode ? "Ativar assinatura" : fresh ? "Teste o MergeDesk grátis" : ended ? "Seu teste terminou" : "Acesso bloqueado";
    $("#licLockMsg").textContent = keyMode ? "Cole a chave que você recebeu ao assinar." :
      fresh ? ($("#licCodeStep").classList.contains("hidden") ? "Informe seus dados para liberar o teste grátis." : "Confirme o seu e-mail para liberar o teste grátis.") :
      ended ? "Assine o MergeDesk para continuar usando. Tudo o que você gerou continua no histórico." : (s.msg || "");
    show("#licTrialForm", fresh && !keyMode);
    show("#licSubscribe", ended && !keyMode);
    show("#licLockForm", keyMode || s.code === "nao_confirmada");
    show("#licBackTrial", keyMode && fresh);
    const sales = [];
    if (s.sales_email) sales.push(`ou escreva para <a id="licMail">${s.sales_email}</a>`);
    $("#licSalesTxt").innerHTML = sales.join("");
    const m = $("#licMail"); if (m) m.onclick = () => openUrl("mailto:" + s.sales_email + "?subject=" + encodeURIComponent("Quero assinar o MergeDesk"));
    show("#licBuyBtn", true);
    $("#licBuyBtn").textContent = "Ver planos e assinar";
    $("#licFoot").textContent = fresh && !keyMode ? "O teste é um por computador. Seus arquivos e relatórios ficam no seu computador."
      : "Dúvidas? Fale com a equipe do MergeDesk.";
    lock.classList.remove("hidden");
    if (ended && !keyMode && !autoPlans) { autoPlans = true; setTimeout(() => openPlans("ended"), 350); }
  }
  let autoPlans = false;

  function render(s) {
    LIC = s;
    const card = $("#licCard");
    if (!s || !s.enforced) {                       // app sem servidor de licença: nada a mostrar
      if (card) card.classList.add("hidden");
      $("#licLock").classList.add("hidden"); $("#licBanner").className = "lic-banner hidden";
      return;
    }
    if (card) {
      card.classList.remove("hidden");
      const [lbl, cls] = PILL[s.code] || [s.ok ? "Ativa" : "Bloqueada", s.ok ? "ok" : "bad"];
      const pill = $("#licPill"); pill.textContent = lbl; pill.className = "lic-pill " + cls;
      $("#licCust").textContent = s.customer ? (s.customer + (s.plan ? " · " + s.plan : "")) : "—";
      $("#licPaid").textContent = s.trial ? trialLine(s) : fmtDate(s.paid_until);
      $("#licPaid").previousElementSibling.textContent = s.trial ? "Teste" : "Pago até";
      $("#licMach").textContent = s.machine || "—";
      const hasKey = !!s.key_masked && s.code !== "sem_licenca";
      const needKey = !hasKey || s.trial || !s.ok;
      show("#licActivate", needKey); show("#licActBtn", needKey);
      $("#licActBtn").textContent = s.trial ? "Ativar assinatura" : "Ativar licença";
      show("#licPlansBtn", !!s.trial || !s.ok);
      const msg = $("#licMsg");
      const txt = s.code === "carencia" ? `${s.msg} O acesso será bloqueado ${quandoBloqueia(s.days_left)}.` : (s.ok ? "" : s.msg);
      msg.textContent = txt || ""; msg.className = "lic-msg " + (s.ok ? "warn" : "bad") + (txt ? "" : " hidden");
      $("#licNote").textContent = "";
      const mine = hasKey && !s.trial && s.key;
      show("#licMine", !!mine);
      if (mine) $("#licMineKey").textContent = s.key;
      if (mine && !s.trial) loadTeam(); else show("#licTeam", false);
    }
    renderLock(s);
    const ban = $("#licBanner"), btn = $("#licBannerBtn");
    if (s.ok && s.code === "teste") {
      $("#licBannerTxt").textContent = "Teste grátis: " + trialLine(s) + ".";
      btn.textContent = "Ver planos"; btn.dataset.act = "buy";
      ban.className = "lic-banner info";
    } else if (s.code === "carencia") {
      $("#licBannerTxt").textContent = `Mensalidade pendente: o acesso será bloqueado ${quandoBloqueia(s.days_left)}. Regularize o pagamento para continuar usando.`;
      btn.textContent = "Ver licença"; btn.dataset.act = "cfg"; ban.className = "lic-banner warn";
    } else if (!s.ok && readOnly) {
      $("#licBannerTxt").textContent = s.code === "teste_encerrado"
        ? "Teste encerrado: consulte o histórico e os relatórios à vontade. Para rodar novas análises, assine."
        : "Licença inativa: você pode consultar o histórico e os relatórios, mas não rodar novas análises.";
      btn.textContent = s.code === "teste_encerrado" ? "Assinar" : "Ativar / verificar";
      btn.dataset.act = s.code === "teste_encerrado" ? "buy" : "lock";
      ban.className = "lic-banner bad";
    } else ban.className = "lic-banner hidden";
  }

  let teamLoaded = false;
  async function loadTeam() {
    if (teamLoaded) return; teamLoaded = true;
    try {
      const d = await call("/api/license/keys");
      const ks = d.keys || [];
      if (ks.length < 2) { show("#licTeam", false); return; }
      $("#licTeamList").innerHTML = ks.map((k) => `<div class="lic-team-row"><span class="n">Computador ${k.n}</span><code>${k.key}</code>` +
        `<span class="st ${k.this ? "me" : (k.in_use ? "use" : "free")}">${k.this ? "este computador" : (k.in_use ? "em uso" + (k.machine_name ? " · " + k.machine_name : "") : "livre")}</span>` +
        `<button type="button" class="cta ghost sm" data-copy="${k.key}">Copiar</button></div>`).join("");
      $("#licTeamList").querySelectorAll("[data-copy]").forEach((b) => b.onclick = () => { navigator.clipboard && navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Copiada"; });
      show("#licTeam", true);
    } catch (e) { teamLoaded = false; }
  }
  async function refresh() {
    try {
      const s = await call("/api/license");
      // No teste, os planos só abrem sozinhos quando as análises acabam (tela "Seu teste terminou", em renderLock),
      // e não depois da primeira análise (pedido de 08/11/2026).
      render(s);
    } catch (e) {}
  }

  async function run(btn, errEl, fn) {   // devolve uma Promise (o chamador pode complementar a mensagem)
    btn.disabled = true; const old = btn.textContent; btn.textContent = "Aguarde…"; errEl.textContent = "";
    try { readOnly = false; keyMode = false; render(await fn()); } catch (e) { errEl.textContent = e.message; }
    btn.disabled = false; btn.textContent = old;
  }
  const SUPPORT_EMAIL = "contato@mergedesk.com.br";
  function askTransfer(key) {
    const s = LIC || {};
    const body = ["Olá! Troquei de computador e preciso transferir a minha licença do MergeDesk.", "",
      "Chave: " + (key || s.key || "(cole aqui)"), "Computador novo: " + (s.machine || ""), "Motivo da troca (notebook novo, formatação, defeito...): ", "",
      "Nome:", "Fundo/empresa: " + (s.customer || "")].join("\n");
    openUrl("mailto:" + SUPPORT_EMAIL + "?subject=" + encodeURIComponent("Troca de computador — " + (key || s.key || "MergeDesk")) + "&body=" + encodeURIComponent(body));
  }
  window.sfAskTransfer = askTransfer;
  document.addEventListener("click", (e) => {
    if (e.target.id === "licMineCopy") { navigator.clipboard && navigator.clipboard.writeText((LIC && LIC.key) || ""); e.target.textContent = "Copiada"; }
    if (e.target.id === "licTransfer") { e.preventDefault(); askTransfer(); }
  });
  function activate(input, errEl, btn) {
    const key = (input.value || "").trim();
    if (!key) { errEl.textContent = "Cole a chave que você recebeu."; return; }
    run(btn, errEl, async () => { const d = await call("/api/license/activate", { key }); input.value = ""; return d; }).then(() => {
      if (/outro computador/i.test(errEl.textContent || "")) {
        const b = document.createElement("button");
        b.type = "button"; b.className = "lic-link"; b.textContent = "Pedir a troca de computador por e-mail";
        b.onclick = () => askTransfer(key);
        errEl.appendChild(document.createElement("br")); errEl.appendChild(b);
      }
    });
  }

  // Teste grátis em dois passos: os dados mandam um código para o e-mail; o código libera o teste. Se o servidor disser que não
  // precisa (o computador já tem teste, ou na web, onde o login já confirmou o e-mail), o teste sai direto.
  let codeFor = null;
  function codeStep(on) {
    show("#licTrialFields", !on); show("#licCodeStep", on);
    $("#licCodeNote").textContent = "";
    $("#licLockMsg").textContent = on ? "Confirme o seu e-mail para liberar o teste grátis." : "Informe seus dados para liberar o teste grátis.";
    if (on) { $("#licCodeTo").textContent = codeFor.email; $("#licTCode").value = ""; setTimeout(() => $("#licTCode").focus(), 50); }
  }
  $("#licTrialBtn").addEventListener("click", () => {
    const name = $("#licTName").value.trim(), email = $("#licTEmail").value.trim(), fund = $("#licTFund").value.trim();
    if (name.length < 2) { $("#licLockErr").textContent = "Informe seu nome."; return; }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) { $("#licLockErr").textContent = "Informe um e-mail válido."; return; }
    run($("#licTrialBtn"), $("#licLockErr"), async () => {
      const r = await call("/api/license/trial/codigo", { name, email, fund });
      if (!r.code_sent) return call("/api/license/trial", { name, email, fund });
      codeFor = { name, email, fund }; codeStep(true);
      return LIC;
    });
  });
  $("#licCodeBtn").addEventListener("click", () => {
    const code = $("#licTCode").value.replace(/\D/g, "");
    if (code.length !== 6) { $("#licLockErr").textContent = "Digite os 6 dígitos do código que enviamos por e-mail."; return; }
    run($("#licCodeBtn"), $("#licLockErr"), async () => {
      const d = await call("/api/license/trial", { ...codeFor, code });
      codeFor = null; codeStep(false);
      return d;
    });
  });
  $("#licTCode").addEventListener("input", (e) => {   // colou ou digitou os 6 dígitos: confirma sozinho
    if (e.target.value.replace(/\D/g, "").length === 6 && !$("#licCodeBtn").disabled) $("#licCodeBtn").click();
  });
  $("#licTCode").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#licCodeBtn").click(); });
  $("#licCodeResend").addEventListener("click", () => {
    run($("#licCodeResend"), $("#licLockErr"), async () => {
      await call("/api/license/trial/codigo", codeFor);
      $("#licCodeNote").textContent = "Enviamos um código novo. O anterior deixa de valer.";
      return LIC;
    });
  });
  $("#licCodeBack").addEventListener("click", () => { codeFor = null; codeStep(false); $("#licLockErr").textContent = ""; $("#licTEmail").focus(); });
  ["#licTName", "#licTEmail", "#licTFund"].forEach((id) => $(id).addEventListener("keydown", (e) => { if (e.key === "Enter") $("#licTrialBtn").click(); }));
  const toKey = () => { keyMode = true; $("#licLockErr").textContent = ""; renderLock(LIC); setTimeout(() => $("#licLockKey").focus(), 50); };
  $("#licHaveKey").addEventListener("click", toKey);
  $("#licHaveKey2").addEventListener("click", toKey);
  $("#licBackTrial").addEventListener("click", () => { keyMode = false; $("#licLockErr").textContent = ""; renderLock(LIC); });
  $("#licBuyBtn").addEventListener("click", () => openPlans("ended"));
  $("#licLockAct").addEventListener("click", () => activate($("#licLockKey"), $("#licLockErr"), $("#licLockAct")));
  $("#licLockKey").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#licLockAct").click(); });
  $("#licLockCheck").addEventListener("click", () => run($("#licLockCheck"), $("#licLockErr"), () => call("/api/license/check", {})));
  $("#licLockRead").addEventListener("click", () => {
    readOnly = true; keyMode = false; render(LIC);
    const t = document.querySelector('[data-tab="history"]'); if (t) t.click();
  });
  $("#licBannerBtn").addEventListener("click", () => {
    const act = $("#licBannerBtn").dataset.act;
    if (act === "buy") return openPlans(LIC && LIC.code === "teste_encerrado" ? "ended" : "trial");
    if (act === "lock") { readOnly = false; return render(LIC); }
    const t = document.querySelector('[data-tab="settings"]'); if (t) t.click();
    setTimeout(() => { const c = $("#licCard"); if (c) c.scrollIntoView({ behavior: "smooth", block: "center" }); }, 120);
  });
  if ($("#licActBtn")) {
    $("#licActBtn").addEventListener("click", () => activate($("#licKey"), $("#licNote"), $("#licActBtn")));
    $("#licCheckBtn").addEventListener("click", () => run($("#licCheckBtn"), $("#licNote"), () => call("/api/license/check", {})));
  }

  // ação bloqueada pelo servidor (402) reabre a tela; análise concluída atualiza o contador do teste
  const _fetch = window.fetch;
  window.fetch = async function (...args) {
    const r = await _fetch.apply(this, args);
    try {
      if (r.status === 402) { readOnly = false; refresh(); }
      else if (LIC && LIC.trial && String(args[0]).indexOf("/api/job/") >= 0) {
        r.clone().json().then((j) => { if (j && j.status === "done") setTimeout(refresh, 1500); }).catch(() => {});
      }
    } catch (e) {}
    return r;
  };

  window.sfOpenPlans = openPlans;
  const card = $("#licCard");
  if (card && !$("#licPlansBtn")) {
    const b = document.createElement("button"); b.id = "licPlansBtn"; b.type = "button"; b.className = "cta ghost hidden"; b.textContent = "Ver planos";
    b.onclick = () => openPlans(LIC && LIC.trial ? (LIC.ok ? "trial" : "ended") : "");
    $("#licCheckBtn").after(b);
  }
  refresh();
  setInterval(refresh, 10 * 60 * 1000);
})();
