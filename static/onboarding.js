/* Assistente de primeira execução: boas-vindas → tour pelas abas (driver.js) ou, sem ele, a tela "pronto".
   Abre sozinho uma vez (depois que a licença/teste estiver ativo). Reabre em Config → "Assistente de configuração". */
(function () {
  const $ = (s) => document.querySelector(s);
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || "Falha");
    return d;
  };
  const openUrl = (url) => fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url }) }).catch(() => {});
  let step = 0, engTimer = null;

  const STEPS = ["Boas-vindas", "Pronto"];
  function build() {
    if ($("#obWrap")) return;
    const w = document.createElement("div");
    w.id = "obWrap"; w.className = "ob-wrap hidden"; w.setAttribute("role", "dialog"); w.setAttribute("aria-modal", "true"); w.setAttribute("aria-labelledby", "obTitle");
    w.innerHTML = `<div class="ob-box">
      <button class="ob-x" type="button" aria-label="Fechar">×</button>
      <ol class="ob-steps" id="obSteps">${STEPS.map((t, i) => `<li data-i="${i}"><span>${i + 1}</span>${t}</li>`).join("")}</ol>
      <div class="ob-body" id="obBody"></div>
    </div>`;
    document.body.appendChild(w);
    w.querySelector(".ob-x").onclick = () => close(false);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !w.classList.contains("hidden")) close(false); });
  }
  function close(done) {
    clearInterval(engTimer); engTimer = null;
    $("#obWrap").classList.add("hidden");
    if (done !== null) api("/api/onboarding", { done: true }).catch(() => {});
  }
  function setStep(i) {
    step = i;
    document.querySelectorAll("#obSteps li").forEach((li) => {
      const k = +li.dataset.i; li.classList.toggle("on", k === i); li.classList.toggle("ok", k < i);
    });
    clearInterval(engTimer); engTimer = null;
    [welcome, finish][i]();
  }
  const body = (html) => { $("#obBody").innerHTML = html; };

  // ---------------- 1. boas-vindas ----------------
  function welcome() {
    body(`<h2 id="obTitle">Bem-vindo ao MergeDesk</h2>
      <p class="ob-lead">O MergeDesk tem IA integrada, incluída no seu plano: não precisa de conta nem de chave de terceiros.</p>
      <p class="ob-q"><b>Como você vai usar?</b> O pipeline e as ferramentas se adaptam (dá para mudar depois em Configurações).</p>
      <div class="ob-lado">
        <button type="button" class="ld-opt${(window.sfLado || "compra") === "compra" ? " on" : ""}" data-lado-opt="compra"><b>Buy-side</b><span>Comprar e investir</span></button>
        <button type="button" class="ld-opt${window.sfLado === "venda" ? " on" : ""}" data-lado-opt="venda"><b>Sell-side</b><span>Vender e assessorar</span></button>
        <button type="button" class="ld-opt${window.sfLado === "ambos" ? " on" : ""}" data-lado-opt="ambos"><b>Os dois</b><span>Compra e venda</span></button>
      </div>
      <ol class="ob-list">
        <li><b>Analise as empresas</b><span>Arraste o CIM, o teaser e o modelo financeiro e receba o Scorecard e o PIM em minutos.</span></li>
        <li><b>Explore as outras ferramentas</b><span>Pipeline, Estudo Setorial, Transações, Raio-X, Prospecções e Lista de compradores.</span></li>
      </ol>
      <div class="ob-actions"><button class="cta" id="obGo" type="button">Começar</button><button class="ob-link" id="obSkip" type="button">Pular por enquanto</button></div>`);
    $("#obGo").onclick = () => (window.driver && window.driver.js ? tour() : setStep(1));
    $("#obSkip").onclick = () => close(true);
  }

  // ---------------- 2. tour pelo app de verdade (driver.js, static/vendor) ----------------
  // Destaca cada aba com um balão. Sem a biblioteca, o "Começar" cai na tela "Tudo pronto" de antes.
  function tour() {
    close(true);
    if (window.switchTab) window.switchTab("inicio");
    const tab = (t) => `.tabs [data-tab="${t}"]`;
    const step = (el, title, description, side) => ({ element: el, popover: { title, description, side: side || "bottom", align: "start" } });
    const sell = window.sfLado === "venda";
    const steps = [
      step(tab("inicio"), "Início", sell ? "O painel dos seus mandatos: mandatos ativos, compradores abordados, NDAs, ofertas e o success fee em andamento."
        : "O painel do deal-flow: análises no mês, taxa de aprovação, mapa das empresas e a atividade da equipe."),
      step(tab("pipeline"), sell ? "Mandatos" : "Pipeline", sell ? "Seus mandatos de venda, do pitch ao closing. Em cada um, a lista de compradores com o status de cada abordagem, NDAs e ofertas."
        : "O quadro dos seus deals, de Triagem a LOI. Arraste os cartões entre as etapas; cada empresa tem a sua pasta com relatórios, notas e próximos passos."),
      step(tab("analyze"), sell ? "Diagnóstico" : "Análise", sell ? "Veja a empresa do cliente como um comprador vai ver: Scorecard, pontos de atenção e as perguntas que virão na due diligence."
        : "Arraste o CIM, o teaser e o modelo financeiro e receba o Scorecard e o PIM em minutos. Depois, gere o Q&amp;A para o vendedor com um clique."),
      step(tab("study"), "Estudo Setorial", "Digite um setor e receba um relatório completo em PDF: mercado, players, tendências e riscos."),
      step(tab("peers"), "Transações", "Múltiplos de transações comparáveis a partir do CNPJ da empresa."),
      step(tab("legal"), "Raio-X Jurídico", "Passivos e sanções em bases oficiais antes de gastar com uma due diligence completa."),
      step('.tabs [data-tab="screening"][data-tabs]', "Prospecção", "Empresas da Receita Federal pelos critérios da sua tese, investidores (LPs e gestoras) e a lista de compradores."),
      step(tab("pedeals"), "Investidas PE", "Transações de private equity no Brasil por setor."),
      step(tab("history"), "Histórico", "Tudo o que você gerou fica salvo neste computador, com busca e filtros."),
      step("#enginePill", "Suas análises", "Quantas análises do plano você já usou neste mês. Cada análise conta assim que começa; se der erro antes de a IA trabalhar, ela não é descontada.", "left"),
      configStep(sell),
    ].filter((s) => !s.element || document.querySelector(s.element));
    const d = window.driver.js.driver({
      showProgress: true, progressText: "{{current}} de {{total}}", allowClose: true, smoothScroll: true,
      stagePadding: 6, stageRadius: 12, overlayOpacity: 0.55, popoverClass: "sf-tour",
      nextBtnText: "Próximo", prevBtnText: "Voltar", doneBtnText: "Começar a usar",
      steps,
      onDestroyed: () => { if (window.switchTab) window.switchTab("analyze"); },
    });
    d.drive();
  }

  // Último passo do tour: o que dá para ajustar em Config. Sem a aba (não deveria acontecer), fica só o "pronto".
  function configStep(sell) {
    const fim = "Depois, comece pela aba <b>Análise</b> com o CIM de um deal seu.";
    if (!document.querySelector('.tabs [data-tab="settings"]')) {
      return { popover: { title: "Tudo pronto!", description: fim + " Você pode refazer este tour em Configurações." } };
    }
    const web = document.documentElement.classList.contains("sfa-web");   // na web não há pasta da equipe
    const itens = [
      sell ? "<b>Boutique</b>: o nome que vai na capa dos relatórios ao cliente e o fee padrão dos mandatos." : null,
      "<b>Tese do fundo</b>: o múltiplo de EV/EBITDA, os limites do Scorecard, os deal-breakers que acendem o alerta e limites seus, como CAC.",
      web ? null : "<b>Equipe</b>: seu nome nas análises e o histórico compartilhado com o time, na nuvem do MergeDesk ou numa pasta da empresa.",
      "<b>Como você usa</b>: buy-side, sell-side ou os dois.",
      "Também: análises do mês, licença, privacidade e este tour, em <i>Assistente de configuração</i>.",
    ].filter(Boolean);
    return { element: '.tabs [data-tab="settings"]', popover: { title: "Configurações", side: "bottom", align: "end", popoverClass: "sf-tour sf-tour-wide",
      description: "Deixe o MergeDesk do jeito do seu fundo:<ul class=\"tr-cfg\">" + itens.map((t) => "<li>" + t + "</li>").join("") + "</ul>" + fim } };
  }

  // ---------------- 2. pronto ----------------
  function finish() {
    body(`<h2 id="obTitle">Tudo pronto!</h2>
      <p class="ob-lead">Veja como usar com os seus deals:</p>
      <ul class="ob-tips">
        <li><b>Análise</b> — arraste o CIM, o teaser e o modelo financeiro e clique em <i>Analisar empresa</i>.</li>
        <li><b>Estudo Setorial</b> — digite um setor e receba um relatório completo em PDF.</li>
        <li><b>Transações e Raio-X</b> — informe o CNPJ para ver múltiplos de mercado e riscos jurídicos.</li>
        <li><b>Histórico</b> — tudo o que você gerou fica salvo neste computador.</li>
      </ul>
      <p class="ob-note">Cada análise conta assim que começa. Se ela der erro antes de a IA começar a trabalhar, ela <b>não é descontada</b>; cancelar uma análise em andamento conta normalmente. Você acompanha as análises do mês em Configurações, onde também pode reabrir este assistente.</p>
      <div class="ob-actions"><button class="cta" id="obDone" type="button">Começar a usar</button></div>`);
    $("#obDone").onclick = () => { close(true); if (window.switchTab) window.switchTab("analyze"); };
  }

  function open(fromStart) {
    build(); $("#obWrap").classList.remove("hidden"); setStep(fromStart ? 0 : 0);
  }
  window.sfOpenOnboarding = open;

  // botão em Configurações
  const card = $("#licCard");
  const btn = document.createElement("button");
  btn.type = "button"; btn.className = "cta ghost"; btn.id = "obOpenBtn"; btn.textContent = "Assistente de configuração";
  btn.onclick = () => open(true);
  const row = card ? card.querySelector(".row") : null;
  if (row) row.appendChild(btn);

  // abre sozinho uma vez, quando a licença/teste estiver ativo e nada mais estiver na frente
  async function auto() {
    try {
      const ob = await api("/api/onboarding");
      if (ob.done) return;
      const lic = await api("/api/license");
      const blocked = lic.enforced && !lic.ok;
      const covered = ["#licLock", "#plWrap"].some((id) => { const e = $(id); return e && !e.classList.contains("hidden"); });
      if (blocked || covered) { setTimeout(auto, 3000); return; }
      open(true);
    } catch (e) { setTimeout(auto, 5000); }
  }
  setTimeout(auto, 1500);
})();
