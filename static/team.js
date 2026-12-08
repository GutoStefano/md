/* Equipe: nuvem do MergeDesk (criptografada de ponta a ponta) ou pasta da empresa.
   Cartão em Configurações + aviso de pedido de entrada + janela do código da equipe. */
(function () {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const post = (url, body) => fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body || {}) })
    .then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.error || d.detail || "Não foi possível concluir."); return d; });
  let ST = null, dismissed = {};

  function setMode(m) {
    document.querySelectorAll(".tm-seg button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.tm === m ? "true" : "false"));
    $("#tmNuvem").classList.toggle("hidden", m !== "nuvem");
    $("#tmPasta").classList.toggle("hidden", m !== "pasta");
  }

  function render(st) {
    ST = st;
    if (!$("#teamCard")) return;
    const mode = st.mode || "nuvem";
    if (!$("#teamCard").dataset.touched) setMode(mode);
    const s = st.state, devs = st.devices || [];
    const label = {
      pronto: ['ok', "Equipe conectada" + (st.team ? " · " + esc(st.team) : "") + (st.last_sync ? " · sincronizado " + esc(st.last_sync) : "") + (st.queue ? " · " + st.queue + " envio(s) na fila" : "")],
      pendente: ["wait", "Aguardando aprovação de um colega da equipe"],
      sem_equipe: ["", "A equipe na nuvem faz parte do plano <b>Fundo / Equipe</b>. No plano Individual, os relatórios ficam só neste computador."],
      erro: ["bad", esc(st.error || "Não consegui falar com a nuvem da equipe.")],
      desligado: ["", mode === "pasta" ? "Usando a pasta da sua empresa." : "Conectando…"],
    }[s] || ["", "Conectando…"];
    $("#tmState").innerHTML = `<span class="tm-dot ${label[0]}"></span><span>${label[1]}</span>` +
      (st.error && s === "pronto" ? `<span class="muted">· ${esc(st.error)}</span>` : "");
    $("#tmMembers").innerHTML = (s === "pronto" || s === "pendente") ? devs.map((d) =>
      `<div class="tm-row${d.status === "pending" ? " pend" : ""}"><span class="nm">${esc(d.person || d.name)}${d.person ? `<small>${esc(d.name)}</small>` : ""}${d.me ? ' <span class="muted">(este computador)</span>' : ""}</span>` +
      `<span class="st">${d.status === "active" ? "ativo" : "aguardando aprovação · código " + esc(d.fp)}</span>` +
      (d.status === "pending" && s === "pronto" && d.pub ? `<button type="button" class="cta small" data-ap="${esc(d.id)}">Aprovar</button><button type="button" class="cta small ghost" data-dn="${esc(d.id)}">Recusar</button>` : "") +
      `</div>`).join("") : "";
    $("#tmJoin").classList.toggle("hidden", s !== "pendente");
    $("#tmFp").textContent = st.my_fp || "";
    $("#tmUpAll").classList.toggle("hidden", s !== "pronto");
    $("#tmSync").classList.toggle("hidden", s === "sem_equipe" || mode === "pasta");
    banner(st);
    recovery(st);
  }

  function banner(st) {
    let b = $("#tmBanner");
    const pend = st.state === "pronto" ? (st.devices || []).filter((d) => d.status === "pending" && d.pub && !dismissed[d.id]) : [];
    if (!pend.length) { if (b) b.remove(); return; }
    const d = pend[0];
    if (!b) { b = document.createElement("div"); b.id = "tmBanner"; b.className = "tm-banner"; b.setAttribute("role", "alert"); document.body.appendChild(b); }
    b.innerHTML = `<b class="t">Novo computador quer entrar na equipe</b>` +
      `<span><b>${esc(d.person || d.name)}</b>${d.person ? " (computador " + esc(d.name) + ")" : ""} pediu acesso aos relatórios da equipe. Antes de aprovar, confirme com o colega que o código de segurança na tela dele é <b class="tm-fp">${esc(d.fp)}</b>.</span>` +
      `<div class="row"><button type="button" class="cta small" data-ap="${esc(d.id)}">Aprovar</button>` +
      `<button type="button" class="cta small ghost" data-dn="${esc(d.id)}">Recusar</button>` +
      `<button type="button" class="cta small ghost" data-later="${esc(d.id)}">Depois</button></div>`;
  }

  function recovery(st) {
    let w = $("#tmRecovery");
    if (!st.recovery_code) { if (w) w.remove(); return; }
    if (w) return;
    w = document.createElement("div");
    w.id = "tmRecovery"; w.className = "pl-wrap"; w.setAttribute("role", "dialog"); w.setAttribute("aria-modal", "true");
    w.innerHTML = `<div class="pl-box" style="width:min(560px,100%)"><div class="pl-eyebrow">Equipe criada</div><h2>Guarde o código da equipe</h2>` +
      `<p class="pl-sub">A equipe na nuvem do MergeDesk foi criada com criptografia de ponta a ponta. Este código é a <b>chave mestra</b> da equipe: ` +
      `serve para um colega entrar sem aprovação e para recuperar o acesso se todos os computadores forem trocados. ` +
      `<b>Nós não temos cópia dele</b> e ele não aparece de novo.</p>` +
      `<div class="tm-code" id="tmCodeShow">${esc(st.recovery_code)}</div>` +
      `<div class="row" style="justify-content:center;gap:8px"><button type="button" class="cta ghost" id="tmCopy">Copiar código</button>` +
      `<button type="button" class="cta" id="tmAck">Já guardei em local seguro</button></div>` +
      `<p class="lic-legal" style="margin-top:12px">Guarde num gerenciador de senhas ou num documento protegido. Quem tiver este código e uma licença da sua equipe consegue entrar.</p></div>`;
    document.body.appendChild(w);
    $("#tmCopy").onclick = () => { navigator.clipboard && navigator.clipboard.writeText(st.recovery_code).then(() => { $("#tmCopy").textContent = "Copiado"; }); };
    $("#tmAck").onclick = async () => {
      if (!(await dlgConfirmar({ titulo: "Guardou o código da equipe?", texto: "Ele não será mostrado de novo.", ok: "Já guardei" }))) return;
      render(await post("/api/team/recovery-ack"));
    };
  }

  async function load() {
    try { render(await fetch("/api/team").then((r) => r.json())); } catch (e) {}
  }

  document.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-ap],[data-dn],[data-later],[data-tm]");
    if (!t) return;
    try {
      if (t.dataset.tm) {
        const m = t.dataset.tm;
        $("#teamCard").dataset.touched = "1";
        setMode(m);
        if (m === "nuvem" && $("#teamDir").value) {        // volta para a nuvem: desliga a pasta
          if (!(await dlgConfirmar({ titulo: "Passar a usar a nuvem do MergeDesk?", ok: "Usar a nuvem",
            texto: "A pasta da empresa deixa de ser usada. Os arquivos dela não são apagados." }))) { setMode("pasta"); return; }
          $("#teamDir").value = "";
          await post("/api/settings", { team_dir: "" });
          render(await post("/api/team/refresh"));
        }
        return;
      }
      if (t.dataset.later) { dismissed[t.dataset.later] = 1; banner(ST); return; }
      t.disabled = true;
      if (t.dataset.ap) render(await post("/api/team/approve", { device: t.dataset.ap }));
      if (t.dataset.dn) {
        if (!(await dlgConfirmar({ titulo: "Recusar o acesso deste computador?", texto: "Ele não vai ver os dados da equipe.", ok: "Recusar", perigo: true }))) { t.disabled = false; return; }
        render(await post("/api/team/deny", { device: t.dataset.dn }));
      }
    } catch (err) { dlgAviso({ titulo: "Não deu certo", texto: err.message }); t.disabled = false; }
  });

  function wire() {
    if (!$("#teamCard")) return;
    $("#tmSync").onclick = async () => { const b = $("#tmSync"); b.disabled = true; try { render(await post("/api/team/refresh")); } catch (e) {} b.disabled = false; };
    $("#tmUpAll").onclick = async () => {
      if (!(await dlgConfirmar({ titulo: "Enviar os relatórios deste computador para a equipe?", ok: "Enviar",
        texto: "Eles vão criptografados e aparecem no Histórico dos colegas." }))) return;
      const d = await post("/api/team/upload-existing");
      dlgAviso({ titulo: d.queued ? "Envio na fila" : "Nada novo para enviar",
        texto: d.queued ? d.queued + " arquivo(s) entraram na fila de envio." : "Não há relatórios novos para enviar." });
      load();
    };
    $("#tmJoinBtn").onclick = async () => {
      const b = $("#tmJoinBtn"), err = $("#tmJoinErr");
      err.classList.add("hidden"); b.disabled = true; b.textContent = "Conferindo…";
      try { render(await post("/api/team/join", { code: $("#tmCode").value })); $("#tmCode").value = ""; }
      catch (e) { err.textContent = e.message; err.classList.remove("hidden"); }
      b.disabled = false; b.textContent = "Entrar na equipe";
    };
  }

  wire();
  load();
  setInterval(load, 60000);
  document.addEventListener("click", (e) => { if (e.target.closest('[data-tab="settings"]')) setTimeout(load, 200); });
})();
