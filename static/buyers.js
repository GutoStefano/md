/* Lista de compradores — para quem vender uma empresa (sell-side, saída de PE, search fund).
   Três visões sobre bases públicas (Receita + CVM): estratégicos, grupos consolidadores e fundos de PE. */
(function () {
  const BY = { mode: "cnpj", target: null, core: [], comp: new Set(), compAll: [], fits: new Set(["mesma", "classe", "secundaria", "complementar"]),
               ufs: new Set(), lens: "strategic", fitView: "", res: null, rows: [], shown: 0, loaded: false, lastParams: null,
               acT: null, pollT: null };
  const PAGE = 40;
  const UFS = ["SP", "RJ", "MG", "ES", "PR", "SC", "RS"];
  const FITS = [["mesma", "Mesma atividade"], ["classe", "Atividade irmã"], ["secundaria", "Já faz como secundária"],
                ["complementar", "Atividade complementar"]];
  const FIT_LABEL = Object.fromEntries(FITS);
  const GTYPE = { fundo: "Fundo", holding: "Holding", operacional: "Empresa" };
  const FTYPE = { investida: ["Já investiu no setor", "inv"], tese: ["Tese no setor", "tese"], generalista: ["Generalista", "ger"] };
  const num = (v) => { const n = parseFloat(String(v || "").replace(/\./g, "").replace(",", ".")); return isFinite(n) ? n : 0; };
  const digits = (s) => String(s || "").replace(/\D/g, "");
  function fmtMi(v) {
    v = +v || 0;
    if (v >= 1e9) return "R$ " + (v / 1e9).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " bi";
    if (v >= 1e6) return "R$ " + (v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: v >= 1e8 ? 0 : 1 }) + " mi";
    if (v > 0) return "R$ " + Math.round(v / 1e3).toLocaleString("pt-BR") + " mil";
    return "—";
  }
  const fmtCnpj = (d) => { d = digits(d); return d.length === 14 ? `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}` : d; };
  const PORTE = { "01": "Microempresa", "03": "Pequeno porte", "05": "Demais (fora do Simples)" };
  async function api(url, body) {
    const r = await fetch(url, body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || "Não consegui fazer isso agora.");
    return d;
  }

  // ------------------------------------------------------------------ base de empresas (a mesma da Prospecção)
  async function renderBase() {
    const box = $("#byBase");
    let st;
    try { st = await api("/api/screening/schema"); } catch (e) { return; }
    const dl = st.download || {}, job = dl.job || {};
    if (job.running) {
      const pct = job.total ? Math.min(100, Math.round(job.done / job.total * 100)) : 0;
      BY.wasRunning = true;
      box.className = "iv-base run";
      box.innerHTML = `<div class="iv-base-t"><span class="radar sm"></span><b>${job.phase === "conferindo" ? "Conferindo a base…" : "Baixando a base de empresas…"}</b>
        <span>${pct}% · pode continuar usando o app</span></div><div class="iv-bar"><i style="width:${Math.max(3, pct)}%"></i></div>`;
      clearTimeout(BY.pollT); BY.pollT = setTimeout(renderBase, 1500);
      return;
    }
    if (!st.base_ok) {
      box.className = "iv-base empty";
      box.innerHTML = `<div class="iv-base-ic">${ic("download", 20)}</div><div class="iv-base-txt"><b>Baixe a base de empresas</b>
        <span>A mesma da Prospecção: empresas ativas da Receita Federal com atividade, porte, estabelecimentos e sócios pessoa jurídica.
        Grátis e não usa análises do plano.</span>${job.error ? `<span class="iv-err">${esc(job.error)}</span>` : ""}</div>
        <button type="button" class="cta small" id="byDl">${ic("download", 14)} Baixar base</button>`;
      $("#byDl").onclick = async () => {
        try { await api("/api/screening/base/download", {}); } catch (e) { toast(e.message, "err"); return; }
        renderBase();
      };
      return;
    }
    box.className = "iv-base ok";
    box.innerHTML = `<div class="iv-base-ic">${ic("check", 18)}</div><div class="iv-base-txt"><b>Base de empresas da Receita Federal pronta</b>
      <span>Cobre ${UFS.join(", ")} · compradores estratégicos e grupos vêm daqui · fundos de PE vêm da base da CVM (Prospecção de investidores)</span></div>`;
    if (BY.wasRunning) { BY.wasRunning = false; toast("Base de empresas pronta", "ok"); }
  }

  // ------------------------------------------------------------------ passo 1: empresa à venda
  function setMode(m) {
    BY.mode = m;
    $$(".by-mode button").forEach((b) => b.classList.toggle("on", b.dataset.mode === m));
    $("#byCnpjRow").classList.toggle("hidden", m !== "cnpj");
    $("#byTarget").classList.toggle("hidden", m !== "cnpj" || !BY.target);
    $("#byBigger").closest(".iv-sw").classList.toggle("hidden", m !== "cnpj");
    if (m === "setor") { BY.target = null; BY.compAll = []; BY.comp.clear(); renderComp(); }
  }
  async function readTarget(silent) {
    const c = digits($("#byCnpj").value);
    if (c.length !== 14) { if (!silent) toast("Digite os 14 dígitos do CNPJ", "err"); return null; }
    const b = $("#byRead"); b.disabled = true; b.innerHTML = `<span class="btn-spin"></span>Lendo…`;
    try {
      const t = await api("/api/buyers/target?cnpj=" + c);
      BY.target = t;
      BY.core = t.cnae ? [{ c: t.cnae, fmt: t.cnae_fmt, desc: t.cnae_desc }] : [];
      BY.compAll = t.sec || []; BY.comp.clear();
      renderTarget(); renderCore(); renderComp();
      return t;
    } catch (e) { toast(e.message, "err"); return null; }
    finally { b.disabled = false; b.textContent = "Ler empresa"; }
  }
  function renderTarget() {
    const t = BY.target, box = $("#byTarget");
    if (!t) { box.classList.add("hidden"); return; }
    box.classList.remove("hidden");
    const facts = [
      ["Atividade", `${esc(t.cnae_fmt)} · ${esc(t.cnae_desc || "")}`],
      ["Sede", `${esc(t.municipio || "")}${t.uf ? "/" + esc(t.uf) : ""}`],
      ["Estabelecimentos", `${t.n_estab}${t.ufs && t.ufs.length > 1 ? " em " + t.ufs.join(", ") : ""}`],
      ["Capital social", fmtMi(t.capital)],
      ["Porte", esc(PORTE[t.porte] || t.porte || "—") + (t.simples ? " · Simples" : "")],
      ["Idade", t.idade != null ? `${t.idade} anos` : "—"],
    ];
    box.innerHTML = `<div class="by-t-h"><div class="by-t-ic">${ic("building", 18)}</div><div><b>${esc(t.razao)}</b>
        <span>${esc(t.cnpj_fmt)}${t.fantasia ? " · " + esc(t.fantasia) : ""}${t.fonte === "receita" ? " · fora da base local: dados da Receita online" : ""}</span></div></div>
      <div class="by-t-f">${facts.map(([k, v]) => `<div><small>${k}</small><b>${v}</b></div>`).join("")}</div>
      ${t.grupos && t.grupos.length ? `<div class="by-t-g">${ic("users", 13)} Grupo da empresa: ${esc(t.grupos.join(" · "))} <em>(empresas desse grupo ficam de fora)</em></div>` : ""}`;
  }

  // ------------------------------------------------------------------ passo 2: atividades e encaixe
  function renderCore() {
    $("#byCore").innerHTML = BY.core.length
      ? BY.core.map((x, i) => `<span class="iv-chip on by-cn" title="${esc(x.desc || "")}"><b>${esc(x.fmt)}</b> ${esc((x.desc || "").slice(0, 46))}${(x.desc || "").length > 46 ? "…" : ""}
          <button type="button" class="by-x" data-rm="${i}" aria-label="Tirar">${ic("x", 11)}</button></span>`).join("")
      : `<span class="iv-muted by-empty">Leia a empresa pelo CNPJ ou adicione ao menos uma atividade.</span>`;
  }
  function renderComp() {
    $("#byCompWrap").classList.toggle("hidden", !BY.compAll.length);
    $("#byComp").innerHTML = BY.compAll.map((x) => `<button type="button" class="iv-chip${BY.comp.has(x.c) ? " on" : ""}" data-k="${x.c}" title="${esc(x.desc || "")}">
      <b>${esc(x.fmt)}</b> ${esc((x.desc || "").slice(0, 40))}${(x.desc || "").length > 40 ? "…" : ""}</button>`).join("");
    renderFits();
  }
  function renderFits() {
    $("#byFits").innerHTML = FITS.map(([k, v]) => {
      return `<button type="button" class="iv-chip${BY.fits.has(k) ? " on" : ""}" data-k="${k}">${v}</button>`;
    }).join("");
  }
  function renderUfs() {
    $("#byUfs").innerHTML = UFS.map((u) => `<button type="button" class="iv-chip${BY.ufs.has(u) ? " on" : ""}" data-k="${u}">${u}</button>`).join("");
  }
  async function cnaeSuggest() {
    const q = $("#byCnaeIn").value.trim(), list = $("#byCnaeList");
    if (q.length < 2) { list.classList.add("hidden"); return; }
    try {
      const d = await api("/api/buyers/cnae?q=" + encodeURIComponent(q));
      if (!d.items.length) { list.innerHTML = `<div class="by-ac-none">Nenhuma atividade encontrada</div>`; list.classList.remove("hidden"); return; }
      list.innerHTML = d.items.map((x) => `<button type="button" data-c="${x.c}" data-fmt="${esc(x.fmt)}" data-desc="${esc(x.desc)}"><b>${esc(x.fmt)}</b><span>${esc(x.desc)}</span></button>`).join("");
      list.classList.remove("hidden");
    } catch (e) {}
  }

  // ------------------------------------------------------------------ busca
  function params() {
    return {
      cnpj: BY.mode === "cnpj" && BY.target ? BY.target.cnpj : "", cnaes: BY.core.map((x) => x.c), comp: [...BY.comp],
      encaixes: [...BY.fits], ufs: [...BY.ufs], bigger: BY.mode === "cnpj" && $("#byBigger").checked,
      only_big: $("#byOnlyBig").checked, excl_group: $("#byExclGroup").checked,
      min_estab: num($("#byMinEstab").value), min_capital: num($("#byMinCap").value) * 1e6, q: $("#byQ").value.trim(),
    };
  }
  async function search() {
    if (!$("#byBase").classList.contains("ok")) { toast("Baixe a base de empresas primeiro", "err"); return; }
    if (BY.mode === "cnpj" && !BY.target && digits($("#byCnpj").value).length === 14) await readTarget(true);
    if (!BY.core.length) { toast(BY.mode === "cnpj" ? "Leia a empresa pelo CNPJ primeiro" : "Adicione ao menos uma atividade (CNAE)", "err"); return; }
    if (!BY.fits.size) { toast("Escolha ao menos um tipo de comprador estratégico", "err"); return; }
    const btn = $("#byBtn"); btn.disabled = true;
    const lbl = btn.querySelector(".cta-label"); lbl.textContent = "Procurando compradores…";
    const box = $("#byResult"); box.classList.remove("hidden");
    box.innerHTML = `<div class="by-loading"><span class="radar sm"></span><div><b>Cruzando a base de empresas e a base da CVM</b>
      <span>Atividade, porte, estabelecimentos, grupos e fundos de cada possível comprador. Leva alguns segundos.</span></div></div>`;
    try {
      const p = params(); BY.lastParams = p;
      BY.res = await api("/api/buyers/search", p);
      BY.fitView = "";
      renderResult();
    } catch (e) { box.innerHTML = `<div class="gc-err">${esc(e.message)}</div>`; }
    btn.disabled = false; lbl.textContent = "Encontrar compradores";
  }

  // ------------------------------------------------------------------ resultado
  function scorePill(s, strat) {
    const t = strat ? (s >= 60 ? "a" : s >= 45 ? "b" : "c") : (s >= 70 ? "a" : s >= 50 ? "b" : "c");   // estratégicos: nota puxada pela semelhança
    return `<span class="by-score ${t}" title="Nota de 0 a 100">${s}</span>`;
  }
  const ufChips = (ufs, hl) => `<span class="by-ufs">${(ufs || []).map((u) => `<i class="${u === hl ? "hl" : ""}">${u}</i>`).join("")}</span>`;
  function renderResult() {
    const d = BY.res, box = $("#byResult"), t = d.target;
    const nA = d.strategic.filter((r) => r.score >= 60).length;
    const lens = [
      ["strategic", "building", "Estratégicos", d.n_strategic, `${nA} com nota 60 ou mais`],
      ["groups", "users", "Grupos consolidadores", d.groups.length, "já controlam 2+ empresas do setor"],
      ["funds", "briefcase", "Fundos de PE", d.funds_base ? d.funds.length : "—", d.funds_base ? `${d.funds.filter((f) => f.tipo !== "generalista").length} com tese ou investida no setor` : "base da CVM não baixada"],
    ];
    box.innerHTML = `<div class="iv-res-h">
        <div><b>${t ? "Compradores para " + esc(t.razao) : "Compradores para " + esc(d.core.map((c) => c.desc || c.fmt).join(", "))}</b>
        <span>${d.n_sector.toLocaleString("pt-BR")} empresas do setor na base${d.n_bad ? ` · ${d.n_bad} em recuperação judicial ou falência ficaram de fora` : ""}${d.n_far ? ` · ${d.n_far.toLocaleString("pt-BR")} pouco parecidas ficaram de fora` : ""}</span></div>
        <div class="iv-res-a">${t ? `<button type="button" class="cta small" id="byToMandate" title="Leva os compradores com nota mais alta para o mandato desta empresa no Pipeline">${ic("columns", 14)} Levar ao mandato</button>` : ""}
          <button type="button" class="cta small ghost" id="byExport">${ic("download", 14)} Exportar Excel</button></div></div>
      <div class="iv-lens by-lens" role="tablist">${lens.map(([k, i, l, n, s]) => `<button type="button" class="iv-lens-b${BY.lens === k ? " on" : ""}" data-lens="${k}" role="tab">
        <span class="iv-lens-ic">${ic(i, 18)}</span><span><b>${l} <em class="by-n">${typeof n === "number" ? n.toLocaleString("pt-BR") : n}</em></b><small>${s}</small></span></button>`).join("")}</div>
      ${relNote(d)}
      <div id="byLensBody"></div>
      <div class="iv-note">${ic("alert", 13)} Bases públicas: Receita Federal (${UFS.join(", ")}) e CVM. Faturamento não existe nessas bases: porte, capital social e
        estabelecimentos são só indicação de tamanho. Nomes de sócios pessoa física não aparecem. Confirme antes de contatar.</div>`;
    $("#byExport").onclick = exportXlsx;
    if ($("#byToMandate")) $("#byToMandate").onclick = toMandate;
    renderLens();
  }
  function relNote(d) {
    const gen = (d.core || []).filter((c) => c.generico);
    const rel = (d.related || []).slice(0, 6);
    if (!gen.length && !rel.length) return "";
    return `<div class="by-rel">${gen.length ? `<p>${ic("alert", 13)} A atividade principal declarada (<b>${esc(gen.map((c) => c.desc || c.fmt).join(", "))}</b>) é genérica: muitas empresas de ramos diferentes usam o mesmo CNAE. A semelhança considerou as outras atividades e o ramo indicado no nome da empresa.</p>` : ""}
      ${rel.length ? `<p><small>Atividades que costumam andar junto com a da empresa (usadas para achar complementares):</small> ${rel.map((x) => `<span class="iv-chip sm" title="${esc(x.fmt)} · ${String(x.lift).replace(".", ",")}x mais comum">${esc((x.desc || x.fmt).slice(0, 44))}</span>`).join("")}</p>` : ""}</div>`;
  }
  // os melhores de cada grupo viram a lista de trabalho do mandato (Pipeline › Venda), com nota e motivo
  async function toMandate() {
    const d = BY.res, t = d.target, b = $("#byToMandate"); if (!t) return;
    const list = [].concat(
      d.strategic.filter((r) => r.score >= 45).slice(0, 25).map((r) => ({ name: r.fantasia || r.razao, cnpj: r.cnpj, tipo: "estrategico", score: r.score, motivo: (r.motivos || [])[0] || "" })),
      (d.groups || []).slice(0, 10).map((g) => ({ name: g.nome, cnpj: g.cnpj || "", tipo: "consolidador", score: g.score, motivo: (g.motivos || [])[0] || "" })),
      (d.funds || []).filter((f) => f.tipo !== "generalista").slice(0, 10).map((f) => ({ name: f.nome, cnpj: "", tipo: "fundo", score: f.score, motivo: (f.motivos || [])[0] || "" })));
    if (!list.length) { toast("Nenhum comprador com nota suficiente para levar ao mandato.", "err"); return; }
    b.disabled = true; b.innerHTML = `<span class="radar sm"></span> Levando…`;
    try {
      const r = await api("/api/pipeline/buyers", { name: t.fantasia || t.razao, cnpj: t.cnpj, buyers: list });
      toast(`${r.added} comprador(es) no mandato${r.existing ? ` · ${r.existing} já estavam lá` : ""}`, "ok");
      b.innerHTML = `${ic("external", 14)} Abrir o mandato`; b.disabled = false;
      b.onclick = () => { if (window.switchTab) window.switchTab("pipeline"); if (window.openDeal) window.openDeal({ id: r.id }); };
    } catch (e) { toast(e.message, "err"); b.disabled = false; b.innerHTML = `${ic("columns", 14)} Levar ao mandato`; }
  }
  function renderLens() {
    const d = BY.res, body = $("#byLensBody");
    $$(".by-lens .iv-lens-b").forEach((b) => b.classList.toggle("on", b.dataset.lens === BY.lens));
    if (BY.lens === "strategic") {
      const counts = d.by_fit || {};
      const tabs = [["", "Todos", d.n_strategic]].concat(FITS.filter(([k]) => counts[k]).map(([k, v]) => [k, v, counts[k]]));
      BY.rows = BY.fitView ? d.strategic.filter((r) => r.fit === BY.fitView) : d.strategic;
      body.innerHTML = `<div class="pe-seg by-fitseg">${tabs.map(([k, v, n]) => `<button type="button" data-fit="${k}" class="${BY.fitView === k ? "on" : ""}">${v} <small>${n.toLocaleString("pt-BR")}</small></button>`).join("")}</div>
        ${d.n_strategic > d.strategic.length ? `<div class="iv-muted by-cap">Mostrando os ${d.strategic.length} com nota mais alta de ${d.n_strategic.toLocaleString("pt-BR")}. O Excel leva todos.</div>` : ""}
        ${BY.rows.length ? `<div class="iv-table-wrap"><table class="iv-table"><thead><tr><th class="r">Nota</th><th>Comprador</th><th>Presença</th><th class="r">Estab.</th><th class="r">Capital social</th><th>Por que é comprador</th><th></th></tr></thead><tbody id="byBody"></tbody></table></div>
        <div class="iv-more"><button type="button" class="cta small ghost hidden" id="byMore">Mostrar mais</button></div>`
        : emptyState("search", "Nenhum comprador estratégico com esses filtros", "Tire o filtro de tamanho ou de UF, ou inclua outros tipos de encaixe.")}`;
    } else if (BY.lens === "groups") {
      BY.rows = d.groups;
      body.innerHTML = BY.rows.length ? `<div class="iv-table-wrap"><table class="iv-table"><thead><tr><th class="r">Nota</th><th>Grupo</th><th class="r">Empresas do setor</th><th class="r">Estab.</th><th>Presença</th><th>Por que é comprador</th></tr></thead><tbody id="byBody"></tbody></table></div>
        <div class="iv-more"><button type="button" class="cta small ghost hidden" id="byMore">Mostrar mais</button></div>`
        : emptyState("users", "Nenhum grupo com duas ou mais empresas do setor", "Inclua mais atividades (CNAEs) ou tire o filtro de UF.");
    } else {
      BY.rows = d.funds;
      if (!d.funds_base) {
        body.innerHTML = `<div class="iv-base empty by-cvm"><div class="iv-base-ic">${ic("download", 20)}</div><div class="iv-base-txt"><b>Baixe a base de fundos de PE da CVM</b>
          <span>A mesma da Prospecção de investidores (cerca de 80 MB, uma vez). Com ela, a lista traz as gestoras com tese ou investida no setor.</span></div>
          <button type="button" class="cta small" id="byCvm">${ic("download", 14)} Baixar base</button></div>`;
        $("#byCvm").onclick = startCvm;
        return;
      }
      body.innerHTML = BY.rows.length ? `${d.funds_base.sectors.length ? `<div class="iv-muted by-cap">Setor de PE considerado: ${esc(d.funds_base.sectors.join(", "))} (pelo nome e tipo de cada fundo)</div>` : `<div class="iv-muted by-cap">Este setor não tem fundos de PE com tese própria na CVM: a lista traz quem já investiu no setor e gestoras generalistas.</div>`}
        <div class="iv-table-wrap"><table class="iv-table"><thead><tr><th class="r">Nota</th><th>Gestora</th><th class="r">Fundos no setor</th><th class="r">Comprometido no setor</th><th class="r">Último fundo</th><th>Por que é comprador</th></tr></thead><tbody id="byBody"></tbody></table></div>
        <div class="iv-more"><button type="button" class="cta small ghost hidden" id="byMore">Mostrar mais</button></div>`
        : emptyState("briefcase", "Nenhuma gestora encontrada", "Inclua mais atividades (CNAEs).");
    }
    BY.shown = 0;
    if ($("#byMore")) { $("#byMore").onclick = more; more(); }
  }
  function why(list, n = 2) {
    const l = list || [];
    return `<ul class="by-why">${l.slice(0, n).map((w) => `<li>${esc(w)}</li>`).join("")}${l.length > n ? `<li class="iv-muted">+${l.length - n} motivo(s)</li>` : ""}</ul>`;
  }
  function rowHtml(r, i) {
    const tuf = BY.res.target && BY.res.target.uf;
    if (BY.lens === "strategic") {
      return `<tr class="iv-row" data-i="${i}"><td class="r">${scorePill(r.score, true)}</td>
        <td><div class="iv-name"><b>${esc(r.razao)}</b><span class="by-sub">${r.fantasia && r.fantasia !== r.razao ? esc(r.fantasia) + " · " : ""}${esc(r.municipio)}/${esc(r.uf)}</span>
          <span class="by-fit ${r.fit}">${esc(FIT_LABEL[r.fit] || r.fit)}</span>${r.similar != null ? `<span class="by-sim" title="Semelhança do perfil de atividades com a empresa à venda">${r.similar}% parecido</span>` : ""}</div></td>
        <td>${ufChips(r.ufs, tuf)}</td><td class="r">${r.n_estab.toLocaleString("pt-BR")}</td><td class="r">${fmtMi(r.capital)}</td>
        <td>${why(r.motivos)}</td>
        <td class="r"><button type="button" class="hist-act" title="Checagem rápida no Raio-X (grátis)" data-check="${r.cnpj}">${ic("shield", 15)}</button></td></tr>`;
    }
    if (BY.lens === "groups") {
      return `<tr class="iv-row" data-i="${i}"><td class="r">${scorePill(r.score)}</td>
        <td><div class="iv-name"><b>${esc(r.nome)}</b><span class="by-sub">${r.cnpj_fmt ? esc(r.cnpj_fmt) : "CNPJ fora da base"}${r.uf ? " · " + esc(r.uf) : ""}</span>
          <span class="by-fit g-${r.tipo}">${GTYPE[r.tipo]}</span>${r.do_alvo ? `<span class="by-fit alvo">Grupo da empresa à venda</span>` : ""}</div></td>
        <td class="r"><b>${r.n_emp}</b></td><td class="r">${r.n_estab.toLocaleString("pt-BR")}</td><td>${ufChips(r.ufs, tuf)}</td><td>${why(r.motivos)}</td></tr>`;
    }
    const ft = FTYPE[r.tipo] || ["", ""];
    return `<tr class="iv-row" data-i="${i}"><td class="r">${scorePill(r.score)}</td>
      <td><div class="iv-name"><b>${esc(r.nome)}</b><span class="by-sub">${r.n_fips} fundo(s) de PE ativos${r.n_lps ? ` · ${r.n_lps} investidores na base` : ""}</span>
        <span class="by-fit f-${ft[1]}">${ft[0]}</span></div></td>
      <td class="r">${r.n_sec || `<span class="iv-muted">0</span>`}</td><td class="r">${r.comprom_sec ? fmtMi(r.comprom_sec) : "—"}</td><td class="r">${r.ultimo || "—"}</td>
      <td>${why(r.motivos)}</td></tr>`;
  }
  function more() {
    const body = $("#byBody"); if (!body) return;
    const next = BY.rows.slice(BY.shown, BY.shown + PAGE);
    body.insertAdjacentHTML("beforeend", next.map((r, j) => rowHtml(r, BY.shown + j)).join(""));
    BY.shown += next.length;
    $("#byMore").classList.toggle("hidden", BY.shown >= BY.rows.length);
    $("#byMore").textContent = `Mostrar mais (${(BY.rows.length - BY.shown).toLocaleString("pt-BR")})`;
  }
  function detail(r) {
    if (BY.lens === "strategic") {
      const facts = [["CNPJ", esc(r.cnpj_fmt)], ["Atividade principal", `${esc(r.cnae)} · ${esc(r.cnae_desc)}`],
        ["Idade", r.idade != null ? r.idade + " anos" : "—"], ["Telefone cadastral", esc(r.telefone || "—")]];
      return `<div class="iv-facts">${facts.map(([k, v]) => `<div><small>${k}</small><b class="by-fb">${v}</b></div>`).join("")}</div>
        <div class="by-det-g"><div><small>Por que é comprador</small><ul class="by-why full">${r.motivos.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>
        ${r.grupos.length ? `<div><small>Grupo / holding por trás</small><div class="iv-chips">${r.grupos.map((g) => `<button type="button" class="iv-chip sm" data-grp="${esc(g)}">${esc(g)}</button>`).join("")}</div></div>` : ""}</div>
        <div class="by-det-a"><button type="button" class="cta small ghost" data-check="${r.cnpj}">${ic("shield", 14)} Checagem rápida (Raio-X)</button>
          <button type="button" class="lic-link" data-copy="${esc(r.cnpj_fmt)}">Copiar CNPJ</button>
          <small class="iv-muted">O telefone é o do cadastro na Receita e pode ser o do contador.</small></div>`;
    }
    if (BY.lens === "groups") {
      return `<div class="by-det-g"><div><small>Por que é comprador</small><ul class="by-why full">${r.motivos.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div></div>
        <table class="iv-sub-t"><thead><tr><th>Empresas do setor que já controla</th><th>CNPJ</th><th>UF</th><th>Encaixe</th><th class="r">Estab.</th><th class="r">Capital social</th></tr></thead><tbody>
        ${r.empresas.slice(0, 40).map((e) => `<tr><td>${esc(e.razao)}</td><td>${esc(e.cnpj_fmt)}</td><td>${esc(e.uf)}</td><td>${esc(e.fit)}</td><td class="r">${e.n_estab}</td><td class="r">${fmtMi(e.capital)}</td></tr>`).join("")}</tbody></table>
        ${r.cnpj_fmt ? `<div class="by-det-a"><button type="button" class="cta small ghost" data-check="${digits(r.cnpj_fmt)}">${ic("shield", 14)} Checagem rápida do grupo</button></div>` : ""}`;
    }
    const inv = r.investidas || [];
    return `<div class="by-det-g"><div><small>Por que é comprador</small><ul class="by-why full">${r.motivos.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>
      ${r.estrat.length ? `<div><small>Estratégias</small><div class="iv-sps">${r.estrat.map((e) => `<span class="iv-sp">${esc(e)}</span>`).join("")}</div></div>` : ""}</div>
      ${inv.length ? `<table class="iv-sub-t"><thead><tr><th>Investida no setor (Receita)</th><th>UF</th><th>Fundo</th><th>Via</th></tr></thead><tbody>
        ${inv.map((x) => `<tr><td>${esc(x.empresa)}</td><td>${esc(x.uf)}</td><td>${esc(x.fip)}</td><td>${esc(x.via || "direto")}</td></tr>`).join("")}</tbody></table>` : ""}
      ${(r.fundos_setor || []).length ? `<div class="by-det-g"><div><small>Fundos com tese no setor</small><div class="iv-muted">${r.fundos_setor.map(esc).join(" · ")}</div></div></div>` : ""}
      <div class="by-det-a"><button type="button" class="cta small ghost" data-gp="${esc(r.nome)}">${ic("briefcase", 14)} Ver na Prospecção de investidores</button></div>`;
  }
  function toggleDetail(tr) {
    const nx = tr.nextElementSibling;
    if (nx && nx.classList.contains("iv-det")) { nx.remove(); tr.classList.remove("open"); return; }
    const r = BY.rows[+tr.dataset.i]; if (!r) return;
    tr.classList.add("open");
    tr.insertAdjacentHTML("afterend", `<tr class="iv-det"><td colspan="${tr.children.length}"><div class="iv-det-in">${detail(r)}</div></td></tr>`);
  }
  async function exportXlsx() {
    const b = $("#byExport"); b.disabled = true; b.innerHTML = `<span class="btn-spin"></span>Gerando…`;
    try {
      const d = await api("/api/buyers/export", BY.lastParams || params());
      b.disabled = false; b.innerHTML = `${ic("external", 14)} Abrir Excel`; b.dataset.open = d.output; b.onclick = null;
      toast(`Excel com ${d.n.toLocaleString("pt-BR")} estratégicos, ${d.groups} grupos e ${d.funds} fundos salvo no Histórico` +
            (BY.res.target ? " e na pasta da empresa no Pipeline" : ""), "ok");
      setTimeout(() => { if (b.isConnected) { delete b.dataset.open; b.innerHTML = `${ic("download", 14)} Exportar Excel`; b.onclick = exportXlsx; } }, 15000);
    } catch (e) { toast(e.message, "err"); b.disabled = false; b.innerHTML = `${ic("download", 14)} Exportar Excel`; }
  }
  async function startCvm() {
    try { await api("/api/investors/update", {}); } catch (e) { toast(e.message, "err"); return; }
    const box = $("#byLensBody");
    const tick = async () => {
      try {
        const st = await api("/api/investors/status");
        if (st.state === "running") {
          box.innerHTML = `<div class="iv-base run"><div class="iv-base-t"><span class="radar sm"></span><b>Montando a base da CVM…</b><span>${esc(st.msg || "")}</span></div>
            <div class="iv-bar"><i style="width:${Math.max(3, st.pct || 0)}%"></i></div></div>`;
          setTimeout(tick, 1300);
        } else if (st.state === "done" || st.base) { toast("Base da CVM pronta", "ok"); BY.lens = "funds"; search(); }
        else box.innerHTML = `<div class="gc-err">${esc(st.error || "Não consegui baixar a base da CVM.")}</div>`;
      } catch (e) {}
    };
    tick();
  }
  function goCheck(cnpj) {
    switchTab("legal");
    setTimeout(() => {
      const el = $("#lgCnpj"); if (!el) return;
      el.value = fmtCnpj(cnpj); el.dispatchEvent(new Event("input", { bubbles: true }));
      const b = $("#gcBtn"); if (b) b.click();
    }, 250);
  }

  // ------------------------------------------------------------------ entrada
  function bind() {
    $$(".by-mode button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
    const inp = $("#byCnpj");
    inp.addEventListener("input", () => {
      const d = digits(inp.value).slice(0, 14);
      let f = d;
      if (d.length > 12) f = `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`;
      else if (d.length > 8) f = `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8)}`;
      else if (d.length > 5) f = `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5)}`;
      else if (d.length > 2) f = `${d.slice(0, 2)}.${d.slice(2)}`;
      inp.value = f;
      if (BY.target && BY.target.cnpj !== d) { BY.target = null; renderTarget(); }
      if (d.length === 14 && (!BY.target || BY.target.cnpj !== d)) readTarget(true);
    });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") readTarget(); });
    $("#byRead").addEventListener("click", () => readTarget());
    $("#byCore").addEventListener("click", (e) => {
      const x = e.target.closest("[data-rm]"); if (!x) return;
      BY.core.splice(+x.dataset.rm, 1); renderCore();
    });
    $("#byComp").addEventListener("click", (e) => {
      const b = e.target.closest(".iv-chip"); if (!b) return;
      const k = b.dataset.k;
      if (BY.comp.has(k)) BY.comp.delete(k); else BY.comp.add(k);
      b.classList.toggle("on", BY.comp.has(k)); renderFits();
    });
    $("#byFits").addEventListener("click", (e) => {
      const b = e.target.closest(".iv-chip"); if (!b || b.classList.contains("dis")) return;
      const k = b.dataset.k;
      if (BY.fits.has(k)) BY.fits.delete(k); else BY.fits.add(k);
      b.classList.toggle("on", BY.fits.has(k));
    });
    $("#byUfs").addEventListener("click", (e) => {
      const b = e.target.closest(".iv-chip"); if (!b) return;
      const k = b.dataset.k;
      if (BY.ufs.has(k)) BY.ufs.delete(k); else BY.ufs.add(k);
      b.classList.toggle("on", BY.ufs.has(k));
    });
    const ac = $("#byCnaeIn");
    ac.addEventListener("input", () => { clearTimeout(BY.acT); BY.acT = setTimeout(cnaeSuggest, 180); });
    ac.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { const f = $("#byCnaeList button"); if (f) { e.preventDefault(); f.click(); } }
      if (e.key === "Escape") $("#byCnaeList").classList.add("hidden");
    });
    ac.addEventListener("blur", () => setTimeout(() => $("#byCnaeList").classList.add("hidden"), 180));
    $("#byCnaeList").addEventListener("mousedown", (e) => e.preventDefault());
    $("#byCnaeList").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-c]"); if (!b) return;
      if (!BY.core.some((x) => x.c === b.dataset.c)) BY.core.push({ c: b.dataset.c, fmt: b.dataset.fmt, desc: b.dataset.desc });
      ac.value = ""; $("#byCnaeList").classList.add("hidden"); renderCore();
    });
    $("#byBtn").addEventListener("click", search);
    $("#byQ").addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
    $("#byResult").addEventListener("click", (e) => {
      const lb = e.target.closest(".by-lens .iv-lens-b");
      if (lb) { BY.lens = lb.dataset.lens; renderLens(); return; }
      const fs = e.target.closest(".by-fitseg button");
      if (fs) { BY.fitView = fs.dataset.fit; renderLens(); return; }
      const ck = e.target.closest("[data-check]");
      if (ck) { e.stopPropagation(); goCheck(ck.dataset.check); return; }
      const cp = e.target.closest("[data-copy]");
      if (cp) { e.stopPropagation(); navigator.clipboard.writeText(cp.dataset.copy).then(() => toast("CNPJ copiado", "ok")).catch(() => {}); return; }
      const gp = e.target.closest("[data-gp]");
      if (gp) { e.stopPropagation(); switchTab("investors"); setTimeout(() => { const q = $("#ivQ"); if (q) { q.value = gp.dataset.gp; const l = $('.iv-lens-b[data-lens="gps"]'); if (l) l.click(); } }, 300); return; }
      const grp = e.target.closest("[data-grp]");
      if (grp) {
        e.stopPropagation();
        const i = BY.res.groups.findIndex((g) => g.nome.toUpperCase() === grp.dataset.grp.toUpperCase());
        BY.lens = "groups"; renderLens();
        if (i >= 0) {
          while (BY.shown <= i && BY.shown < BY.rows.length) more();
          const tr = $(`#byBody tr.iv-row[data-i="${i}"]`); if (tr) { toggleDetail(tr); tr.scrollIntoView({ block: "center", behavior: "smooth" }); }
        } else toast("Esse grupo tem só uma empresa do setor na base", "ok");
        return;
      }
      const tr = e.target.closest("tr.iv-row"); if (tr) toggleDetail(tr);
    });
  }
  window.buyersFor = async function (cnpj) {
    if (!BY.loaded) await window.loadBuyers();
    setMode("cnpj");
    $("#byCnpj").value = cnpj; $("#byCnpj").dispatchEvent(new Event("input", { bubbles: true }));
    toast("Empresa preenchida. Confira as atividades e clique em Encontrar compradores.", "ok");
  };
  window.loadBuyers = async function () {
    if (!BY.loaded) {
      BY.loaded = true;
      bind(); renderCore(); renderFits(); renderUfs();
    }
    await renderBase();
  };
})();
