/* Como o app é usado: buy-side (comprar e investir), sell-side (vender e assessorar) ou os dois.
   A escolha fica em Config › Como você usa o MergeDesk (e no assistente de boas-vindas) e muda as etapas do
   pipeline, o painel inicial e os textos das ferramentas. No modo "os dois", as ferramentas falam com os dois lados. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  // textos do lado da venda; o texto original da página é o do lado da compra
  const SELL = [
    ["#tab-pipeline .hero-title", 'Mandatos <span class="grad">de venda</span>'],
    ["#tab-pipeline .pp-lead", "Cada mandato vai do <b>pitch</b> ao <b>closing</b>. Arraste os cartões entre as etapas e abra um cartão para ver os compradores abordados, os NDAs e as ofertas."],
    ["#tab-analyze .hero-title", 'Diagnóstico <span class="grad">de venda</span>'],
    ["#tab-analyze .lead", "Anexe o material da empresa do cliente (apresentação, DRE, modelo financeiro). O MergeDesk mostra a empresa <strong>como um comprador vai ver</strong>: a nota de prontidão para venda, o que derruba o preço e o plano de ação antes de ir a mercado."],
    ["#tab-study .lead", "Escolha o setor do mandato e o MergeDesk pesquisa o <strong>mercado brasileiro</strong> e entrega um <strong>relatório PDF</strong> no padrão de consultoria, pronto para o pitch e para o CIM."],
    ["#tab-peers .lead", "Informe o <strong>CNPJ</strong> da empresa do cliente. O MergeDesk busca <strong>transações de M&amp;A</strong> de empresas semelhantes e monta a tabela de <strong>múltiplos</strong> para o valuation do pitch e para alinhar a expectativa de preço."],
    ["#tab-legal .lead", "Informe o <strong>CNPJ</strong> do cliente e antecipe o que os compradores vão encontrar: a <strong>checagem rápida</strong> (grátis, na hora) ou o <strong>Raio-X completo</strong>, uma due diligence do vendedor com os passivos da empresa <strong>e dos sócios</strong>, com fonte em cada achado."],
    ["#tab-screening .hero-title", 'Prospecção <span class="grad">de clientes</span>'],
    ["#tab-screening .lead", "Encontre empresas para oferecer mandato na base da <strong>Receita Federal</strong>: por atividade, região, porte, idade e sucessão. O resultado sai num <strong>Excel</strong> e as escolhidas entram nos <strong>mandatos</strong> como pitch."],
    ["#tab-buyers .lead", "Para quem vender a empresa do seu cliente: <strong>compradores estratégicos</strong>, <strong>grupos que já consolidam o setor</strong> e <strong>fundos de PE</strong>, com a nota e o motivo de cada um. Leve os melhores direto para o mandato e acompanhe cada abordagem."],
    ["#tab-pedeals .lead", "Consulte as investidas de <strong>todos os fundos de uma vez</strong> ou pesquise até 8 fundos com IA, filtrando pelos <strong>setores</strong> do seu mandato. Veja quem já compra no setor (os <strong>compradores financeiros</strong> naturais da empresa do cliente) e <strong>como cada fundo fez crescer</strong> empresas parecidas: a base para a história de valor do mandato."],
    ['.tab-mi[data-tab="screening"] small', "Empresas para oferecer mandato"],
  ];
  const orig = new Map();
  // abas com ícone: troca o ícone e o nome sem apagar o ícone (o innerHTML levaria o ícone junto)
  const TABS = { pipeline: [["Pipeline", "columns"], ["Mandatos", "clipboardCheck"]],
                 analyze: [["Análise", "upload"], ["Diagnóstico", "activity"]] };
  function paintTabs(venda) {
    Object.keys(TABS).forEach((k) => {
      const [label, icon] = TABS[k][venda ? 1 : 0];
      $$(`.tabs .tab[data-tab="${k}"]`).forEach((el) => {          // só o botão da aba (o item do menu tem nome próprio)
        const caret = el.querySelector(".tab-caret");
        el.innerHTML = (window.ic ? window.ic(icon, 16) : "") + label;
        if (caret) el.appendChild(caret);
      });
    });
  }
  let LADO = "compra";

  function apply(lado) {
    LADO = ["compra", "venda", "ambos"].includes(lado) ? lado : "compra";
    window.sfLado = LADO;
    document.body.classList.toggle("lado-venda", LADO === "venda");
    document.body.classList.toggle("lado-ambos", LADO === "ambos");
    paintTabs(LADO === "venda");
    SELL.forEach(([sel, html]) => {
      $$(sel).forEach((el) => {
        if (!orig.has(el)) orig.set(el, el.innerHTML);
        el.innerHTML = LADO === "venda" ? html : orig.get(el);
      });
    });
    // no sell-side, a Lista de compradores vem primeiro no menu da Prospecção
    const menu = $(".tab-menu[aria-label='Prospecção']"), by = menu && $('.tab-mi[data-tab="buyers"]', menu);
    if (menu && by) menu.insertBefore(by, LADO === "venda" ? menu.firstChild : null);
    $$("[data-lado-opt]").forEach((b) => b.classList.toggle("on", b.dataset.ladoOpt === LADO));
    document.dispatchEvent(new CustomEvent("sf:lado", { detail: LADO }));
  }
  window.sfApplyLado = apply;

  async function save(lado) {
    const r = await fetch("/api/settings", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ lado }) });
    if (!r.ok) throw new Error("Não foi possível salvar.");
    apply(lado);
    if (window.loadPipeline) window.loadPipeline(true);
    if (window.loadHome) window.loadHome();
  }
  window.sfSaveLado = save;

  document.addEventListener("click", async (e) => {
    const b = e.target.closest && e.target.closest("[data-lado-opt]");
    if (!b || b.dataset.ladoOpt === LADO) return;
    try {
      await save(b.dataset.ladoOpt);
      if (window.toast) window.toast({ compra: "Modo buy-side ativado", venda: "Modo sell-side ativado", ambos: "Buy-side e sell-side ativados" }[LADO], "ok");
    } catch (err) { if (window.toast) window.toast(err.message, "err"); }
  });

  fetch("/api/settings").then((r) => r.json()).then((s) => apply(s.lado)).catch(() => apply("compra"));
})();
