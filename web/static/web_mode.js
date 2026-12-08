/* MergeDesk na web: carrega antes do app e troca o que, no PC, abria coisas no Windows.
   Abrir arquivo = abrir no navegador (PDF) ou baixar; salvar = baixar; abrir link = nova aba.
   Também ajusta os textos que falavam em "este computador" e cuida do cadastro do teste. */
(function () {
  "use strict";
  document.documentElement.classList.add("sfa-web");
  const realFetch = window.fetch.bind(window);
  const json = (o, status) => Promise.resolve(new Response(JSON.stringify(o || { ok: true }),
    { status: status || 200, headers: { "content-type": "application/json" } }));
  const fileUrl = (f, inline) => "/download/" + encodeURIComponent(f) + (inline ? "?inline=1" : "");

  function download(f) {
    const a = document.createElement("a");
    a.href = fileUrl(f); a.download = f; a.rel = "noopener";
    document.body.appendChild(a); a.click(); a.remove();
  }
  function openFile(f) {
    if (/\.pdf$/i.test(f)) {
      // sem "noopener" na chamada: com ele o navegador devolve null mesmo abrindo a aba, e o PDF também era baixado
      const w = window.open(fileUrl(f, true), "_blank");
      if (w) { try { w.opener = null; } catch (e) {} return; }
    }
    download(f);                                   // PowerPoint, Excel, ou o navegador bloqueou a nova aba
  }
  function openLink(url) {
    if (/^mailto:/i.test(url)) { window.location.href = url; return; }
    if (/^https?:\/\//i.test(url)) window.open(url, "_blank", "noopener");
  }
  async function bodyJson(init) {
    try { return JSON.parse((init && init.body) || "{}"); } catch (e) { return {}; }
  }

  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
    let path = "";
    try { path = new URL(url, location.href).pathname; } catch (e) { return realFetch(input, init); }
    let m;
    if (method === "POST") {
      if ((m = path.match(/^\/api\/open\/(.+)$/))) { openFile(decodeURIComponent(m[1])); return json(); }
      if ((m = path.match(/^\/api\/(save|reveal)\/(.+)$/))) {
        const f = decodeURIComponent(m[2]); download(f); return json({ ok: true, name: f, path: "Downloads" });
      }
      if (path === "/api/open-url") { openLink(String((await bodyJson(init)).url || "")); return json(); }
      if (path === "/api/notify") {
        const b = await bodyJson(init);
        try { if (window.Notification && Notification.permission === "granted") new Notification(b.title || "MergeDesk", { body: b.message || "" }); } catch (e) {}
        return json();
      }
      if (path === "/api/pickfolder" || path === "/api/data-dir/open") return json({ ok: true, path: "" });
      if (path === "/api/license/trial/codigo") return json({ code_sent: false });   // o login por código já confirmou o e-mail
      if (path === "/api/license/trial") {             // o e-mail é o da conta: para usar outro, é preciso entrar com ele
        const r = await realFetch(input, init);
        if (!r.ok) {
          const d = await r.clone().json().catch(() => ({}));
          if (OUTRO_EMAIL.includes(d.code)) showOther(d.code);
          if (PEDE_LIBERACAO.includes(d.code)) showAsk();
        }
        return r;
      }
    }
    const r = await realFetch(input, init);
    if (r.status === 401 && path.startsWith("/api/")) {
      const d = await r.clone().json().catch(() => ({}));
      if (d.login) window.location.href = "/entrar";
    }
    return r;
  };
  if ("Notification" in window && Notification.permission === "default") {
    document.addEventListener("click", function ask() { document.removeEventListener("click", ask); try { Notification.requestPermission(); } catch (e) {} });
  }

  // ---------------------------------------------------------------- textos de PC -> textos da web
  const SWAP = [
    [/\bneste computador\b/g, "na sua conta"], [/\bNeste computador\b/g, "Na sua conta"],
    [/\bno seu computador\b/g, "na sua conta"], [/\bdeste PC\b/g, "da sua conta"],
    [/\bEste computador\b/g, "Esta conta"], [/\beste computador\b/g, "esta conta"],
    [/O teste é um por computador\./g, "Um teste por empresa."],
    [/cada chave funciona em um único computador/g, "cada chave funciona em um único acesso"],
  ];
  function fixText(root) {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      let t = n.nodeValue, o = t;
      if (!t || t.length < 8) continue;
      for (const [rx, to] of SWAP) t = t.replace(rx, to);
      if (t !== o) n.nodeValue = t;
    }
  }

  // ---------------------------------------------------------------- cadastro do teste
  let me = null;
  const OUTRO_EMAIL = ["email_pessoal", "email_temporario"];
  const PEDE_LIBERACAO = ["dominio_usado", "ip_limite", "limite_dia"];
  function showAsk() { const a = document.getElementById("sfwAsk"); if (a) a.classList.remove("hidden"); }
  function showOther(code) {                       // o e-mail do formulário é o da conta: repetir o botão daria a mesma recusa
    const o = document.getElementById("sfwOutro"), btn = document.getElementById("licTrialBtn"), app = document.getElementById("sfwBaixarTeste");
    if (o) o.classList.remove("hidden");
    if (btn) btn.classList.add("hidden");
    if (app && code === "email_pessoal") app.classList.remove("hidden");
  }
  function trialForm() {
    const form = document.getElementById("licTrialForm"), email = document.getElementById("licTEmail");
    if (!form || !email || document.getElementById("sfwAsk")) return;
    if (me) { email.value = me.email; email.readOnly = true; email.title = "E-mail da sua conta"; }
    const hint = document.createElement("p");
    hint.id = "sfwEmailHint"; hint.className = "lic-legal";
    hint.textContent = "No navegador, o teste grátis é só para e-mail corporativo, um por empresa. Com e-mail pessoal, baixe o app.";
    (document.getElementById("licTFund") || email).after(hint);
    const app = document.createElement("a");
    app.id = "sfwBaixarTeste"; app.className = "cta hidden"; app.textContent = "Baixar o app";
    app.href = "https://mergedesk.com.br/#acesso"; app.target = "_blank"; app.rel = "noopener";
    const other = document.createElement("button");
    other.id = "sfwOutro"; other.type = "button"; other.className = "lic-link hidden"; other.textContent = "Entrar com outro e-mail";
    other.addEventListener("click", async () => { await realFetch("/_web/logout", { method: "POST" }); window.location.href = "/entrar"; });
    const ask = document.createElement("button");
    ask.id = "sfwAsk"; ask.type = "button"; ask.className = "lic-link hidden"; ask.textContent = "Peça a liberação do teste";
    ask.addEventListener("click", askDialog);
    document.getElementById("licTrialBtn").after(app, other, ask);
  }
  function askDialog() {
    const w = document.createElement("div");
    w.className = "sfw-dlg";
    w.innerHTML = '<div class="sfw-box" role="dialog" aria-modal="true"><h3>Pedir a liberação do teste</h3>' +
      '<p>Conte rapidamente quem você é e o que quer avaliar. Respondemos no e-mail da sua conta.</p>' +
      '<textarea rows="4" maxlength="600" placeholder="Ex.: sou searcher e quero testar a análise de CIM"></textarea>' +
      '<div class="sfw-row"><button type="button" class="cta ghost" data-x>Cancelar</button><button type="button" class="cta" data-ok>Enviar pedido</button></div>' +
      '<p class="sfw-err"></p></div>';
    document.body.appendChild(w);
    w.querySelector("[data-x]").onclick = () => w.remove();
    w.querySelector("[data-ok]").onclick = async (e) => {
      const btn = e.target; btn.disabled = true;
      const r = await realFetch("/_web/trial-request", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: (document.getElementById("licTName") || {}).value || "", fund: (document.getElementById("licTFund") || {}).value || "",
          msg: w.querySelector("textarea").value }) });
      const d = await r.json().catch(() => ({}));
      if (r.ok) { w.querySelector(".sfw-box").innerHTML = "<h3>Pedido enviado</h3><p>Quando liberarmos, você recebe um aviso no e-mail " + (me ? me.email : "da sua conta") + ".</p><div class=\"sfw-row\"><button type=\"button\" class=\"cta\">Ok</button></div>"; w.querySelector("button").onclick = () => w.remove(); }
      else { w.querySelector(".sfw-err").textContent = d.detail || "Não foi possível enviar."; btn.disabled = false; }
    };
  }

  // ---------------------------------------------------------------- botão Sair
  function logoutButton() {
    const top = document.querySelector(".topbar .brandrow");
    if (!top || document.getElementById("sfwOut")) return;
    const b = document.createElement("button");
    b.id = "sfwOut"; b.type = "button"; b.className = "sfw-out";
    b.title = me ? "Sair da conta " + me.email : "Sair";
    b.textContent = "Sair";
    b.onclick = async () => { await realFetch("/_web/logout", { method: "POST" }); window.location.href = "/entrar"; };
    top.appendChild(b);
  }

  // ---------------------------------------------------------------- Prospecções e Lista de compradores: só no app
  const SO_NO_APP = {
    screening: "A Prospecção proprietária consulta a base completa de empresas, com milhões de registros.",
    investors: "A Prospecção de investidores cruza as bases públicas de fundos de private equity e venture com os cotistas de cada um.",
    buyers: "A Lista de compradores cruza a base completa de empresas com as bases de fundos de PE para sugerir quem pode comprar.",
  };
  function soNoApp() {
    for (const [aba, texto] of Object.entries(SO_NO_APP)) {
      const tab = document.getElementById("tab-" + aba);
      if (!tab || tab.querySelector(".sfw-soapp")) continue;
      const c = document.createElement("div");
      c.className = "sfw-soapp"; c.dataset.aba = aba;
      if (aba === "screening") c.id = "sfwSoApp";
      c.innerHTML = '<div class="sfw-soapp-ic" aria-hidden="true"><svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
        '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg></div>' +
        "<h2>Esta aba está disponível só no app</h2>" +
        "<p>" + texto + " Por isso, ela funciona apenas no MergeDesk instalado.</p>" +
        '<a class="cta sfw-baixar"' + (aba === "screening" ? ' id="sfwBaixar"' : "") + ' href="https://mergedesk.com.br/#acesso" target="_blank" rel="noopener">Baixar o app</a>';
      tab.prepend(c);
      tab.classList.add("sfw-bloq");
    }
    // as abas não chamam o servidor na web (ele recusa: tenant_main.py)
    window.loadInvestors = function () {};
    window.loadBuyers = function () {};
  }

  // celular: o menu de Prospecção abre logo abaixo da aba (o CSS o prende na largura da tela)
  function menuNoCelular(e) {
    const g = e.target && e.target.closest && e.target.closest(".tab-grp");
    if (g) document.documentElement.style.setProperty("--sfw-menu-top", Math.round(g.getBoundingClientRect().bottom + 8) + "px");
  }
  ["pointerdown", "pointerover", "focusin"].forEach((ev) => document.addEventListener(ev, menuNoCelular, true));

  document.addEventListener("DOMContentLoaded", async () => {
    try { const r = await realFetch("/_web/me"); if (r.ok) me = await r.json(); } catch (e) {}
    fixText(document.body);
    trialForm();
    logoutButton();
    soNoApp();
    let pend = false;
    new MutationObserver((list) => {
      if (pend) return;
      pend = true;
      requestAnimationFrame(() => { pend = false; for (const x of list) for (const n of x.addedNodes) if (n.nodeType === 1 || n.nodeType === 3) fixText(n.nodeType === 1 ? n : n.parentNode || document.body); });
    }).observe(document.body, { childList: true, subtree: true, characterData: false });
    setInterval(() => fixText(document.body), 4000);       // textos trocados por textContent (sem nó novo)
  });
})();
