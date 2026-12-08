(function () {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const siteKey = ($("main").dataset.siteKey || "").replace(/^__SITE_KEY__$/, "");
  let token = "", widget = null, email = "";
  const err = (t) => { $("#err").textContent = t || ""; };

  if (siteKey) {                                    // verificação contra robôs (só quando as chaves estão configuradas)
    window.sfwTs = () => {
      widget = window.turnstile.render("#ts", { sitekey: siteKey, language: "pt-br", size: "flexible",
        callback: (t) => { token = t; }, "expired-callback": () => { token = ""; }, "error-callback": () => { token = ""; } });
    };
    const s = document.createElement("script");
    s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?onload=sfwTs&render=explicit";
    s.async = true; document.head.appendChild(s);
  }
  async function post(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || "Não foi possível continuar.");
    return d;
  }
  function busy(btn, on, label) { btn.disabled = on; btn.textContent = on ? "Aguarde…" : label; }

  $("#fEmail").addEventListener("submit", async (e) => {
    e.preventDefault(); err("");
    email = $("#email").value.trim().toLowerCase();
    if (siteKey && !token) { err("Aguarde a verificação de segurança terminar."); return; }
    busy($("#bSend"), true);
    try {
      await post("/_web/login/send", { email, turnstile: token });
      $("#sentTo").textContent = "Enviamos um código para " + email + ". Confira também a caixa de spam.";
      $("#fEmail").classList.add("hidden"); $("#fCode").classList.remove("hidden"); $("#code").value = ""; $("#code").focus();
    } catch (x) { err(x.message); }
    if (widget !== null && window.turnstile) { window.turnstile.reset(widget); token = ""; }
    busy($("#bSend"), false, "Enviar código");
  });
  $("#fCode").addEventListener("submit", async (e) => {
    e.preventDefault(); err("");
    busy($("#bVerify"), true);
    try { await post("/_web/login/verify", { email, code: $("#code").value }); window.location.href = "/"; return; }
    catch (x) { err(x.message); }
    busy($("#bVerify"), false, "Entrar");
  });
  $("#bBack").addEventListener("click", () => { err(""); $("#fCode").classList.add("hidden"); $("#fEmail").classList.remove("hidden"); $("#email").focus(); });
  $("#email").focus();
})();
