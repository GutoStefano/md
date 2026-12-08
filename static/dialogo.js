/* Janelas de confirmação, de texto e de aviso no visual do MergeDesk, no lugar das do navegador
   (e a mensagem clara quando uma resposta do servidor interno chega ilegível; ver MSG_ERRO_INTERNO)
   (confirm/prompt/alert mostravam "127.0.0.1:8765 diz"). Todas devolvem uma Promise:
     await dlgConfirmar({ titulo, texto, ok, cancelar, perigo })  -> true | false
     await dlgPerguntar({ titulo, texto, valor, placeholder, ok })  -> texto digitado | null (cancelou)
     await dlgAviso({ titulo, texto, ok })                          -> undefined
     await dlgEscolher({ titulo, texto, opcoes: [{ valor, rotulo, sub }], nota: { placeholder } })
                                                                    -> { valor, nota } | null (cancelou)
   Esc ou clique fora = cancelar. Em ação de excluir (perigo), o foco começa em Cancelar para um Enter não apagar nada. */
(function () {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const paragrafos = (t) => String(t || "").split(/\n{2,}/).map((p) => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");
  let aberta = null;

  function abrir(o, tipo) {
    if (aberta) aberta.fechar(tipo === "confirmar" ? false : null);        // uma janela por vez
    return new Promise((resolve) => {
      const ov = document.createElement("div");
      ov.className = "dlg-ov";
      const tid = "dlgT" + Date.now();
      let campo = tipo === "perguntar"
        ? `<input class="dlg-in" type="text" value="${esc(o.valor || "")}" placeholder="${esc(o.placeholder || "")}" maxlength="${o.max || 200}" spellcheck="false" autocomplete="off" />`
        : "";
      if (tipo === "escolher") {                                              // botões de escolha + comentário opcional
        campo = `<div class="dlg-ops">${(o.opcoes || []).map((op, i) =>
          `<button type="button" class="dlg-op${op.destaque ? " destaque" : ""}" data-i="${i}"><b>${esc(op.rotulo)}</b>${op.sub ? `<span>${esc(op.sub)}</span>` : ""}</button>`).join("")}</div>`
          + (o.nota ? `<textarea class="dlg-in dlg-nota" rows="2" maxlength="${o.nota.max || 300}" placeholder="${esc(o.nota.placeholder || "")}">${esc(o.nota.valor || "")}</textarea>` : "");
      }
      const cancelar = tipo === "aviso" ? "" : `<button type="button" class="dlg-b dlg-cancel">${esc(o.cancelar || "Cancelar")}</button>`;
      const okTxt = o.ok || (tipo === "aviso" ? "Entendi" : tipo === "perguntar" ? "Salvar" : "Confirmar");
      const okBtn = tipo === "escolher" ? "" : `<button type="button" class="dlg-b dlg-ok">${esc(okTxt)}</button>`;
      ov.innerHTML = `<div class="dlg${o.perigo ? " perigo" : ""}" role="${tipo === "aviso" ? "alertdialog" : "dialog"}" aria-modal="true" aria-labelledby="${tid}">
        ${o.titulo ? `<h3 id="${tid}">${esc(o.titulo)}</h3>` : ""}
        <div class="dlg-txt"${o.titulo ? "" : ` id="${tid}"`}>${paragrafos(o.texto)}</div>
        ${campo}
        <div class="dlg-acoes">${cancelar}${okBtn}</div></div>`;
      const antes = document.activeElement;
      let feito = false;
      const fechar = (valor) => {
        if (feito) return;
        feito = true; aberta = null;
        document.removeEventListener("keydown", tecla, true);
        ov.classList.add("saindo");
        setTimeout(() => ov.remove(), 140);
        if (antes && antes.focus) { try { antes.focus({ preventScroll: true }); } catch (e) {} }
        resolve(valor);
      };
      const confirmar = () => {
        if (tipo === "perguntar") fechar(ov.querySelector(".dlg-in").value);
        else fechar(tipo === "confirmar" ? true : undefined);
      };
      const cancelarF = () => fechar(tipo === "confirmar" ? false : (tipo === "perguntar" || tipo === "escolher") ? null : undefined);
      function tecla(e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancelarF(); return; }
        if (e.key === "Enter" && (tipo === "perguntar" ? e.target.matches(".dlg-in") : false)) { e.preventDefault(); confirmar(); return; }
        if (e.key === "Tab") {                                              // o foco fica dentro da janela
          const f = Array.from(ov.querySelectorAll("button, input, textarea"));
          const i = f.indexOf(document.activeElement);
          if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
          else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
        }
      }
      ov.addEventListener("mousedown", (e) => { if (e.target === ov) cancelarF(); });
      const bok = ov.querySelector(".dlg-ok"); if (bok) bok.addEventListener("click", confirmar);
      ov.querySelectorAll(".dlg-op").forEach((b) => b.addEventListener("click", () => {
        const nota = ov.querySelector(".dlg-nota");
        fechar({ valor: (o.opcoes || [])[+b.dataset.i].valor, nota: nota ? nota.value.trim() : "" });
      }));
      const bc = ov.querySelector(".dlg-cancel"); if (bc) bc.addEventListener("click", cancelarF);
      document.addEventListener("keydown", tecla, true);
      document.body.appendChild(ov);
      aberta = { fechar };
      requestAnimationFrame(() => {
        ov.classList.add("on");
        const inp = ov.querySelector(".dlg-in");
        if (tipo === "escolher") { const b0 = ov.querySelector(".dlg-op"); if (b0) b0.focus(); }
        else if (inp) { inp.focus(); inp.select(); }
        else (o.perigo && bc ? bc : ov.querySelector(".dlg-ok")).focus();
      });
    });
  }

  // Resposta que não é JSON (ex.: "Internal Server Error" em texto, página de erro de rede): em vez de
  // "Unexpected token 'I'… is not valid JSON", a tela mostra uma frase que o usuário entende. Vale para o app todo,
  // porque as telas leem a resposta com r.json() e mostram a mensagem do erro.
  window.MSG_ERRO_INTERNO = "O app teve um erro. Tente de novo; se o erro continuar, fale com a gente pelo e-mail contato@mergedesk.com.br.";
  if (window.Response && Response.prototype.json && !Response.prototype.json._amigavel) {
    const original = Response.prototype.json;
    const amigavel = async function () {
      try { return await original.call(this); }
      catch (e) { if (e instanceof SyntaxError) throw new Error(window.MSG_ERRO_INTERNO); throw e; }
    };
    amigavel._amigavel = true;
    Response.prototype.json = amigavel;
  }

  window.dlgConfirmar = (o) => abrir(typeof o === "string" ? { texto: o } : (o || {}), "confirmar");
  window.dlgPerguntar = (o) => abrir(typeof o === "string" ? { texto: o } : (o || {}), "perguntar");
  window.dlgAviso = (o) => abrir(typeof o === "string" ? { texto: o } : (o || {}), "aviso");
  window.dlgEscolher = (o) => abrir(o || {}, "escolher");
})();
