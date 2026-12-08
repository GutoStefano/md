/* Privacidade (LGPD): janela com a política, pasta de dados e pedido de acesso/exclusão. */
(function () {
  const PRIVACY_EMAIL = "contato@mergedesk.com.br";   // encarregado (DPO) — mesmo e-mail da política
  const $ = (s) => document.querySelector(s);
  function openPolicy(ev) {
    if (ev) ev.preventDefault();
    let w = $("#pvWrap");
    if (!w) {
      w = document.createElement("div"); w.id = "pvWrap"; w.className = "pv-wrap hidden";
      w.setAttribute("role", "dialog"); w.setAttribute("aria-modal", "true"); w.setAttribute("aria-label", "Política de Privacidade");
      w.innerHTML = '<div class="pv-box"><button class="pv-x" type="button" aria-label="Fechar">×</button><iframe title="Política de Privacidade" src="/static/privacidade.html"></iframe></div>';
      document.body.appendChild(w);
      const close = () => w.classList.add("hidden");
      w.querySelector(".pv-x").onclick = close;
      w.addEventListener("click", (e) => { if (e.target === w) close(); });
      document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !w.classList.contains("hidden")) close(); });
    }
    w.classList.remove("hidden");
  }
  window.sfOpenPrivacy = openPolicy;
  document.addEventListener("click", (e) => { const a = e.target.closest("[data-priv]"); if (a) openPolicy(e); });
  const b1 = $("#privOpen"), b2 = $("#privFolder"), b3 = $("#privAsk");
  if (b1) b1.addEventListener("click", openPolicy);
  if (b2) b2.addEventListener("click", () => fetch("/api/data-dir/open", { method: "POST" }).catch(() => {}));
  if (b3) b3.addEventListener("click", () => {
    const body = ["Olá! Gostaria de exercer meus direitos previstos na LGPD (art. 18):", "",
      "[ ] Acesso aos meus dados", "[ ] Correção", "[ ] Exclusão", "[ ] Portabilidade", "",
      "E-mail usado no cadastro:", "Nome:", ""].join("\n");
    const url = "mailto:" + PRIVACY_EMAIL + "?subject=" + encodeURIComponent("LGPD — solicitação de titular") + "&body=" + encodeURIComponent(body);
    fetch("/api/open-url", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ url }) }).catch(() => {});
  });
})();
