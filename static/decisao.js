/* Decisão humana sobre a Análise: PASS (descartar) ou FURTHER EXPLORE (seguir). O app não decide (app/scoring.py);
   quem decide registra aqui, com comentário opcional. Vai para a equipe pelo pipeline, com nome e data, e o PDF é
   refeito com a decisão (app/decisao.py). Usado no resultado da análise e no Histórico: qualquer [data-dec] abre a janela.
   Depois de registrar, dispara o evento "decisao" na janela (o Histórico e o painel recarregam). */
(function () {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const quando = (iso) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    return m ? `${m[3]}/${m[2]}/${m[1]}` : "";
  };

  // o "selo" da decisão: decidido (PASS / FURTHER EXPLORE), automático (versão antiga do app) ou pendente
  window.decisaoHtml = function (it) {
    const d = it && it.decisao, f = esc(it.file);
    if (d && !d.auto && d.decisao) {
      const pass = d.decisao === "PASS";
      const tit = `Decidido por ${d.por || "alguém da equipe"} em ${quando(d.em)}${d.nota ? " — " + d.nota : ""}. Clique para mudar.`;
      return `<button type="button" class="dec-pill ${pass ? "pass" : "explore"}" data-dec="${f}" data-dec-atual="${esc(d.decisao)}" title="${esc(tit)}">${pass ? "PASS" : "FURTHER EXPLORE"}</button>`;
    }
    if (d && d.auto && d.decisao) {
      return `<button type="button" class="dec-pill auto" data-dec="${f}" title="Veredito calculado sozinho por uma versão anterior do app. Clique para registrar a decisão do comitê.">${d.decisao === "PASS" ? "PASS" : "EXPLORE"} · automático</button>`;
    }
    return `<button type="button" class="dec-pill pend" data-dec="${f}" title="Ninguém decidiu ainda. Clique para registrar a decisão.">Decidir: Pass ou Explore</button>`;
  };

  window.registrarDecisao = async function (arquivo, atual) {
    const opcoes = [
      { valor: "FURTHER EXPLORE", rotulo: "Further explore", sub: "Seguir com o deal" },
      { valor: "PASS", rotulo: "Pass", sub: "Descartar o deal" },
    ];
    if (atual) opcoes.push({ valor: "", rotulo: "Voltar para pendente", sub: "Desfaz a decisão registrada" });
    const r = await window.dlgEscolher({
      titulo: "Decisão sobre o deal",
      texto: "A decisão é do comitê: o MergeDesk mostra os dados e os deal-breakers da tese, mas não decide. "
        + "Ela fica registrada com o seu nome e a data, vai para a equipe, e o PDF é refeito com a decisão.",
      opcoes, nota: { placeholder: "Comentário para a equipe (opcional). Ex.: concentração de clientes alta demais." },
    });
    if (!r) return null;
    const resp = await fetch("/api/decisao", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ arquivo, decisao: r.valor, nota: r.nota }) });
    let d = {};
    try { d = await resp.json(); } catch (_) { /* sem corpo */ }
    if (!resp.ok) throw new Error(d.error || d.detail || "Não consegui registrar a decisão. Tente de novo.");
    return d;
  };

  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-dec]");
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    try {
      const d = await window.registrarDecisao(b.dataset.dec, b.dataset.decAtual || "");
      if (!d) return;
      // com a revisão do Scorecard aberta, o topo dela já mostra a decisão (e o toast cobriria os botões de baixo)
      if (window.toast && !document.querySelector(".rv-ov")) window.toast(d.decisao ? `Decisão registrada: ${d.decisao === "PASS" ? "PASS" : "FURTHER EXPLORE"}. O PDF está sendo refeito.`
        : "Decisão desfeita: a análise voltou para pendente.", "ok");
      window.dispatchEvent(new CustomEvent("decisao", { detail: d }));
    } catch (err) { if (window.toast) window.toast(err.message, "err"); }
  }, true);
})();
