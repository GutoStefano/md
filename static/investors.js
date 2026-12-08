/* Prospecção de investidores — base pública da CVM (quem investe em fundos de PE no Brasil).
   Duas visões: Investidores (LPs) e Gestoras de PE. Filtros por setor, estratégia, tamanho e perfil. */
(function () {
  const IV = { lens: "lps", sectors: new Set(), strats: new Set(), cotistas: new Set(), perfil: "", labels: null,
               rows: [], shown: 0, pollT: null, loaded: false, searched: false, lastFilters: null };
  const PAGE = 40;
  const COT_COLORS = { pf: "#7E939C", efpc: "#2E7D5B", rpps: "#5B6FA8", invnr: "#C27C2C", fundos: "#4C5F6B",
    segur: "#8E6BB5", financ: "#B4533F", corp: "#3F8C9C", outro: "#B0C2C6" };
  const PERFIL_TAG = { family: "Family office", gestora: "Gestora", banco: "Banco / private", prev: "Fundo de pensão", segur: "Seguradora" };

  const num = (v) => { const n = parseFloat(String(v || "").replace(/\./g, "").replace(",", ".")); return isFinite(n) ? n : 0; };
  function fmtMi(v) {
    v = +v || 0;
    if (v >= 1e9) return "R$ " + (v / 1e9).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " bi";
    if (v >= 1e6) return "R$ " + (v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: v >= 1e8 ? 0 : 1 }) + " mi";
    if (v > 0) return "R$ " + Math.round(v / 1e3).toLocaleString("pt-BR") + " mil";
    return "—";
  }
  const mesAno = (m) => (m ? ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"][+m.slice(4) - 1] + "/" + m.slice(0, 4) : "");
  const L = (kind, k) => {
    const list = (IV.labels && IV.labels[kind]) || [];
    const hit = list.find((x) => x[0] === k);
    if (!hit && kind === "sectors" && k === "custom") return customLabel();
    return hit ? hit[1] : k;
  };

  // ------------------------------------------------------------------ base (download / atualização)
  function renderBase(st) {
    const box = $("#ivBase"), b = st.base;
    if (st.state === "running") {
      box.className = "iv-base run";
      box.innerHTML = `<div class="iv-base-t"><span class="radar sm"></span><b>Montando a base de investidores…</b><span>${esc(st.msg || "")}</span></div>
        <div class="iv-bar"><i style="width:${Math.max(3, st.pct || 0)}%"></i></div>`;
      return;
    }
    if (!b) {
      box.className = "iv-base empty";
      box.innerHTML = `<div class="iv-base-ic">${ic("download", 20)}</div><div class="iv-base-txt"><b>Baixe a base pública de investidores</b>
        <span>Dados abertos da CVM: cadastro dos fundos de PE, cotistas por tipo e a carteira de todos os fundos do Brasil
        (cerca de 80 MB, uma vez). Grátis e não usa análises do plano.</span>
        ${st.state === "error" ? `<span class="iv-err">${esc(st.error)}</span>` : ""}</div>
        <button type="button" class="cta small" id="ivDl">${ic("download", 14)} Baixar base</button>`;
      $("#ivDl").onclick = startUpdate;
      return;
    }
    const old = b.age_days > 31;
    box.className = "iv-base ok" + (old ? " old" : "");
    box.innerHTML = `<div class="iv-base-ic">${ic("check", 18)}</div><div class="iv-base-txt"><b>Base da CVM · carteiras de ${mesAno(b.ref_month)}</b>
      <span>${b.n_lps.toLocaleString("pt-BR")} investidores · ${b.n_gps.toLocaleString("pt-BR")} gestoras · ${b.n_fips.toLocaleString("pt-BR")} fundos de PE
      · histórico desde ${mesAno((b.months || []).slice(-1)[0])}${old ? " · <em>tem mais de um mês</em>" : ""}</span>
      ${st.state === "error" ? `<span class="iv-err">${esc(st.error)}</span>` : ""}</div>
      <button type="button" class="lic-link" id="ivDl">${ic("refresh", 13)} Atualizar</button>`;
    $("#ivDl").onclick = startUpdate;
  }
  async function startUpdate() {
    try {
      const r = await fetch("/api/investors/update", { method: "POST" });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Não consegui começar o download.");
    } catch (e) { toast(e.message, "err"); return; }
    poll();
  }
  function poll() {
    clearInterval(IV.pollT);
    const tick = async () => {
      try {
        const st = await fetch("/api/investors/status").then((r) => r.json());
        IV.labels = st.labels || IV.labels;
        renderBase(st);
        if (st.state !== "running") {
          clearInterval(IV.pollT);
          if (st.state === "done") { toast("Base de investidores pronta", "ok"); search(); }
        }
      } catch (e) {}
    };
    tick(); IV.pollT = setInterval(tick, 1200);
  }

  // setor escrito à mão ("saneamento, pet"): vira mais um setor na busca
  const secTxt = () => (($("#ivSecTxt") || {}).value || "").trim();
  const customLabel = () => { const t = secTxt().replace(/\s*[,;/|]\s*/g, ", "); return t ? t.charAt(0).toUpperCase() + t.slice(1) : "Setor escrito"; };
  const hasSector = () => IV.sectors.size > 0 || secTxt().replace(/[^\p{L}\p{N}]/gu, "").length >= 3;
  const sectorKeys = () => [...IV.sectors, ...(hasSector() && secTxt() ? ["custom"] : [])];

  // ------------------------------------------------------------------ filtros
  function chip(k, label, set, cls = "") {
    return `<button type="button" class="iv-chip ${cls}${set.has(k) ? " on" : ""}" data-k="${esc(k)}">${esc(label)}</button>`;
  }
  function renderChips() {
    const lb = IV.labels;
    $("#ivSectors").innerHTML = lb.sectors.map(([k, v]) => chip(k, v, IV.sectors)).join("");
    $("#ivStrats").innerHTML = lb.strats.map(([k, v]) => chip(k, v, IV.strats)).join("");
    $("#ivCotistas").innerHTML = lb.cotistas.filter(([k]) => k !== "outro")
      .map(([k, v]) => `<button type="button" class="iv-chip${IV.cotistas.has(k) ? " on" : ""}" data-k="${k}"><i style="background:${COT_COLORS[k]}"></i>${esc(v)}</button>`).join("");
    $("#ivPerfis").innerHTML = `<button type="button" class="iv-chip${!IV.perfil ? " on" : ""}" data-k="">Todos os perfis</button>` +
      lb.perfis.map(([k, v]) => `<button type="button" class="iv-chip${IV.perfil === k ? " on" : ""}" data-k="${k}">${esc(v)}</button>`).join("");
  }
  function bindChips(sel, set) {
    $(sel).addEventListener("click", (e) => {
      const b = e.target.closest(".iv-chip"); if (!b) return;
      const k = b.dataset.k;
      if (set.has(k)) set.delete(k); else set.add(k);
      b.classList.toggle("on", set.has(k));
    });
  }
  function setLens(lens) {
    IV.lens = lens;
    $$(".iv-lens-b").forEach((b) => b.classList.toggle("on", b.dataset.lens === lens));
    $$(".iv-only-lps").forEach((e) => e.classList.toggle("hidden", lens !== "lps"));
    $$(".iv-only-gps").forEach((e) => e.classList.toggle("hidden", lens !== "gps"));
    $("#ivTotLbl").textContent = lens === "lps" ? "Total em fundos de PE (R$ mi)" : "Capital comprometido somando os fundos (R$ mi)";
    $("#ivSizeHint").textContent = (lens === "lps" ? "Quanto aplica hoje em fundos de PE, em R$ milhões."
      : "Tamanho dos fundos de PE da gestora, em R$ milhões.") + " Em branco, não filtra por tamanho";
    $("#ivFundsLbl").textContent = lens === "lps" ? "Mínimo de fundos de PE na carteira" : "Mínimo de fundos de PE ativos";
    $("#ivPerfHint").textContent = lens === "lps" ? "Tipo de investidor e se ele está investindo agora"
      : "Quem são os cotistas dos fundos e se a gestora lançou fundo recentemente";
    $("#ivBtn .cta-label").textContent = lens === "lps" ? "Buscar investidores" : "Buscar gestoras";
    if (IV.searched) search();
  }
  function filters() {
    return {
      lens: IV.lens, sectors: [...IV.sectors], sector_txt: secTxt(), strats: [...IV.strats], focus: $("#ivFocus").checked,
      equity_only: $("#ivEquity").checked, min_total: num($("#ivMinTot").value), max_total: num($("#ivMaxTot").value),
      min_ticket: num($("#ivMinTicket").value), min_funds: num($("#ivMinFunds").value), perfil: IV.perfil,
      recent: $("#ivRecent").checked, emerging: $("#ivEmerging").checked, own: $("#ivOwn").checked,
      period: $("#ivHist").checked ? "3a" : "atual", cotistas: [...IV.cotistas], since: num($("#ivSince").value),
      min_cot: num($("#ivMinCot").value), q: $("#ivQ").value.trim(), sort: IV.sort || "", limit: 1000,
    };
  }
  function resetFilters() {
    IV.sectors.clear(); IV.strats.clear(); IV.cotistas.clear(); IV.perfil = ""; IV.sort = "";
    ["#ivMinTot", "#ivMaxTot", "#ivMinTicket", "#ivMinFunds", "#ivSince", "#ivMinCot", "#ivQ", "#ivSecTxt"].forEach((s) => ($(s).value = ""));
    ["#ivFocus", "#ivRecent", "#ivEmerging", "#ivOwn"].forEach((s) => ($(s).checked = false));
    $("#ivEquity").checked = true; $("#ivHist").checked = true;
    renderChips();
  }

  // ------------------------------------------------------------------ resultado
  function sectorPills(list, max = 3) {
    if (!list || !list.length) return `<span class="iv-muted">setor não indicado</span>`;
    return list.slice(0, max).map(([k, p]) => `<span class="iv-sp${IV.sectors.has(k) || k === "custom" ? " hit" : ""}">${esc(L("sectors", k))}<b>${p}%</b></span>`).join("");
  }
  function mixBar(mix) {
    const ent = Object.entries(mix || {}).filter(([, v]) => v > 0.5).sort((a, b) => b[1] - a[1]);
    if (!ent.length) return `<span class="iv-muted">sem informe</span>`;
    const tot = ent.reduce((a, [, v]) => a + v, 0) || 1;
    const title = ent.map(([k, v]) => `${L("cotistas", k)}: ${v.toFixed(0)}%`).join("\n");
    return `<span class="iv-mix" title="${esc(title)}">${ent.map(([k, v]) => `<i style="width:${(100 * v / tot).toFixed(1)}%;background:${COT_COLORS[k] || "#999"}"></i>`).join("")}</span>
      <small class="iv-mix-l">${esc(L("cotistas", ent[0][0]))} ${ent[0][1].toFixed(0)}%</small>`;
  }
  const SORTS = {
    lps: [["", "Mais relevantes"], ["total", "Mais dinheiro em PE"], ["n_fips", "Mais fundos de PE"], ["ticket", "Maior ticket médio"],
          ["novos", "Mais ativos (fundos novos)"], ["n_gps", "Mais gestoras apoiadas"]],
    gps: [["", "Mais relevantes"], ["comprom", "Maior capital comprometido"], ["n_fips", "Mais fundos ativos"], ["ultimo", "Fundo mais recente"],
          ["cotistas", "Mais cotistas"], ["n_lps", "Mais investidores na base"]],
  };
  function renderResult(d) {
    const box = $("#ivResult"); box.classList.remove("hidden");
    IV.rows = d.rows || []; IV.shown = 0;
    const lps = d.lens === "lps", hasSec = hasSector();
    const secTxt = sectorKeys().map((k) => L("sectors", k)).join(", ");
    const head = lps
      ? `<tr><th>Investidor</th>${hasSec ? `<th class="r">Em ${esc(secTxt)}</th>` : ""}<th class="r">Em PE hoje</th><th class="r">Fundos</th><th class="r">Ticket médio</th><th>Setores</th><th class="r">Novos 12m</th><th>Gestoras que apoia</th></tr>`
      : `<tr><th>Gestora de PE</th>${hasSec ? `<th class="r">Em ${esc(secTxt)}</th>` : ""}<th class="r">Fundos ativos</th><th class="r">Capital comprometido</th><th class="r">Último fundo</th><th>Setores</th><th>Quem são os cotistas</th><th class="r">Investidores na base</th></tr>`;
    box.innerHTML = `<div class="iv-res-h">
        <div><b>${d.n.toLocaleString("pt-BR")} ${lps ? (d.n === 1 ? "investidor" : "investidores") : (d.n === 1 ? "gestora" : "gestoras")}</b>
        <span>${lps ? "com " + fmtMi(d.total) + " em fundos de PE" : fmtMi(d.total) + " em capital comprometido"} · carteiras de ${mesAno(d.ref_month)}</span></div>
        <div class="iv-res-a"><select id="ivSort" aria-label="Ordenar">${SORTS[d.lens].map(([k, v]) => `<option value="${k}"${(IV.sort || "") === k ? " selected" : ""}>${v}</option>`).join("")}</select>
        <button type="button" class="cta small ghost" id="ivExport">${ic("download", 14)} Exportar Excel</button></div></div>
      ${d.n ? `<div class="iv-table-wrap"><table class="iv-table"><thead>${head}</thead><tbody id="ivBody"></tbody></table></div>
      <div class="iv-more"><button type="button" class="cta small ghost hidden" id="ivMore">Mostrar mais</button></div>`
      : (d.custom && !d.n_custom ? emptyState("search", `Nenhum fundo de PE com “${esc(d.custom)}” no nome`, "O setor é indicado pelo nome de cada fundo na CVM. Tente outra palavra ou um termo mais curto (por exemplo “sanea” em vez de “saneamento básico”).")
        : emptyState("search", "Ninguém com esses filtros", "Tire um filtro (por exemplo o tamanho mínimo ou o foco no setor) e busque de novo."))}
      <div class="iv-note">${ic("alert", 13)} O setor é indicado pelo nome e pelo tipo de cada fundo de PE (por exemplo "Fiagro", "Agro", "Infraestrutura"). Investidor = gestora dos fundos que aplicam em fundos de PE; gestores pessoa física não aparecem. Confirme antes de contatar.</div>`;
    $("#ivSort").onchange = (e) => { IV.sort = e.target.value; search(); };
    $("#ivExport").onclick = exportXlsx;
    if (d.n) { $("#ivMore").onclick = more; more(); }
  }
  function rowHtml(r, i) {
    const lps = IV.lens === "lps", hasSec = hasSector();
    if (lps) {
      return `<tr class="iv-row" data-i="${i}"><td><div class="iv-name"><b>${esc(r.nome)}</b><span class="iv-tag ${r.perfil}">${PERFIL_TAG[r.perfil] || ""}</span></div></td>
        ${hasSec ? `<td class="r"><b>${fmtMi(r.sec_v)}</b></td>` : ""}
        <td class="r">${fmtMi(r.total)}</td><td class="r">${r.n_fips}${r.n_hist > r.n_fips ? `<small class="iv-muted"> +${r.n_hist - r.n_fips}</small>` : ""}</td>
        <td class="r">${fmtMi(r.ticket)}</td><td><div class="iv-sps">${sectorPills(r.setores)}</div></td>
        <td class="r">${r.novos ? `<span class="iv-new">${r.novos}</span>` : `<span class="iv-muted">0</span>`}</td>
        <td class="iv-gps">${esc(r.gps.slice(0, 2).join(" · "))}${r.n_gps > 2 ? ` <small class="iv-muted">+${r.n_gps - 2}</small>` : ""}</td></tr>`;
    }
    return `<tr class="iv-row" data-i="${i}"><td><div class="iv-name"><b>${esc(r.nome)}</b></div></td>
      ${hasSec ? `<td class="r"><b>${fmtMi(r.sec_v)}</b><small class="iv-muted"> · ${r.n_sec} ${r.n_sec === 1 ? "fundo" : "fundos"}</small></td>` : ""}
      <td class="r">${r.n_fips}</td><td class="r">${fmtMi(r.comprom)}</td><td class="r">${r.ultimo || "—"}</td>
      <td><div class="iv-sps">${sectorPills(r.setores)}</div></td><td class="iv-mixc">${mixBar(r.mix)}</td>
      <td class="r">${r.n_lps || `<span class="iv-muted">0</span>`}</td></tr>`;
  }
  function more() {
    const body = $("#ivBody"); if (!body) return;
    const next = IV.rows.slice(IV.shown, IV.shown + PAGE);
    body.insertAdjacentHTML("beforeend", next.map((r, j) => rowHtml(r, IV.shown + j)).join(""));
    IV.shown += next.length;
    $("#ivMore").classList.toggle("hidden", IV.shown >= IV.rows.length);
    $("#ivMore").textContent = `Mostrar mais (${(IV.rows.length - IV.shown).toLocaleString("pt-BR")})`;
  }
  async function toggleDetail(tr) {
    const nx = tr.nextElementSibling;
    if (nx && nx.classList.contains("iv-det")) { nx.remove(); tr.classList.remove("open"); return; }
    const r = IV.rows[+tr.dataset.i]; if (!r) return;
    tr.classList.add("open");
    const cols = tr.children.length;
    tr.insertAdjacentHTML("afterend", `<tr class="iv-det"><td colspan="${cols}"><div class="iv-det-in">${skelRows(2)}</div></td></tr>`);
    const cell = tr.nextElementSibling.querySelector(".iv-det-in");
    try {
      const d = await fetch("/api/investors/detail", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ lens: IV.lens, id: r.id, filters: IV.lastFilters || {} }) }).then((x) => { if (!x.ok) throw new Error(); return x.json(); });
      cell.innerHTML = IV.lens === "lps" ? lpDetail(r, d) : gpDetail(r, d);
    } catch (e) { cell.innerHTML = `<span class="iv-muted">Não consegui abrir o detalhe agora.</span>`; }
  }
  function lpDetail(r, d) {
    const st = (it) => it.novo ? `<span class="iv-st new">Novo em 12 meses</span>` : it.atual ? `<span class="iv-st">Na carteira</span>` : `<span class="iv-st old">Saiu (histórico)</span>`;
    const facts = [
      `<div><small>Perfil</small><b>${PERFIL_TAG[r.perfil] || "—"}</b><span>${r.pct_excl}% via fundos exclusivos</span></div>`,
      `<div><small>Em fundos de PE hoje</small><b>${fmtMi(r.total)}</b><span>maior posição ${fmtMi(r.maior)}</span></div>`,
      `<div><small>Fundos de PE</small><b>${r.n_fips} hoje</b><span>${r.n_hist} nos últimos 3 anos</span></div>`,
      `<div><small>Gestoras que apoia</small><b>${r.n_gps}</b><span>${r.emerg ? r.emerg + " fundo(s) de gestora estreante" : "nenhuma estreante"}</span></div>`,
    ].join("");
    return `<div class="iv-facts">${facts}</div>
      <table class="iv-sub-t"><thead><tr><th>Fundo de PE</th><th>Gestora do fundo</th><th>Setor indicado</th><th class="r">Posição atual</th><th>Situação</th></tr></thead><tbody>
      ${d.items.slice(0, 60).map((it) => `<tr><td>${esc(it.nome)}${it.own ? ` <small class="iv-muted">(própria)</small>` : ""}</td>
        <td><button type="button" class="iv-link" data-gp="${esc(it.gp)}">${esc(it.gp)}</button></td>
        <td>${it.setores.length ? esc(it.setores.join(", ")) : `<span class="iv-muted">—</span>`}</td>
        <td class="r">${it.atual ? fmtMi(it.v) : "—"}</td><td>${st(it)}</td></tr>`).join("")}</tbody></table>
      ${d.items.length > 60 ? `<div class="iv-muted iv-pad">e mais ${d.items.length - 60} fundos: veja todos no Excel.</div>` : ""}`;
  }
  function gpDetail(r, d) {
    const facts = [
      `<div><small>Fundos de PE</small><b>${r.n_fips} ativos</b><span>${r.n_total} no total · desde ${r.primeiro || "—"}</span></div>`,
      `<div><small>Capital comprometido</small><b>${fmtMi(r.comprom)}</b><span>patrimônio ${fmtMi(r.pl)}</span></div>`,
      `<div><small>Cotistas</small><b>${(r.cotistas || 0).toLocaleString("pt-BR")}</b><span>somando os fundos ativos</span></div>`,
      `<div><small>Investidores na base</small><b>${r.n_lps}</b><span>aplicam nos fundos dela</span></div>`,
    ].join("");
    const lps = (d.lps || []).length ? `<div class="iv-lps"><small>Investidores que aplicam nos fundos dela</small><div>${d.lps.map((n) =>
      `<button type="button" class="iv-chip sm" data-lp="${esc(n)}">${esc(n)}</button>`).join("")}</div></div>` : "";
    return `<div class="iv-facts">${facts}</div>${lps}
      <table class="iv-sub-t"><thead><tr><th>Fundo</th><th class="r">Ano</th><th class="r">Capital comprometido</th><th class="r">Cotistas</th><th>Setor indicado</th><th>Principais cotistas</th></tr></thead><tbody>
      ${d.items.slice(0, 60).map((it) => `<tr class="${it.ativo ? "" : "iv-off"}"><td>${esc(it.nome)}${it.ativo ? "" : ` <small class="iv-muted">(encerrado)</small>`}</td>
        <td class="r">${it.ano || "—"}</td><td class="r">${fmtMi(it.comprom)}</td><td class="r">${it.n_cot || "—"}</td>
        <td>${it.setores.length ? esc(it.setores.join(", ")) : `<span class="iv-muted">—</span>`}</td><td>${esc(it.cotistas.join(" · ")) || `<span class="iv-muted">—</span>`}</td></tr>`).join("")}</tbody></table>`;
  }

  async function search() {
    const btn = $("#ivBtn"); btn.disabled = true;
    const f = filters(); IV.lastFilters = f;
    try {
      const r = await fetch("/api/investors/search", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(f) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Não consegui buscar agora.");
      IV.searched = true;
      renderResult(d);
    } catch (e) { toast(e.message, "err"); }
    btn.disabled = false;
  }
  async function exportXlsx() {
    const b = $("#ivExport"); b.disabled = true; b.innerHTML = `<span class="btn-spin"></span>Gerando…`;
    try {
      const r = await fetch("/api/investors/export", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(IV.lastFilters || filters()) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Não consegui gerar o Excel.");
      b.disabled = false; b.innerHTML = `${ic("external", 14)} Abrir Excel`; b.dataset.open = d.output;
      b.onclick = null;
      toast(`Excel com ${d.n} ${IV.lens === "lps" ? "investidores" : "gestoras"} salvo no Histórico`, "ok");
      setTimeout(() => { if (b.isConnected) { delete b.dataset.open; b.innerHTML = `${ic("download", 14)} Exportar Excel`; b.onclick = exportXlsx; } }, 15000);
    } catch (e) { toast(e.message, "err"); b.disabled = false; b.innerHTML = `${ic("download", 14)} Exportar Excel`; }
  }

  // ------------------------------------------------------------------ entrada
  window.loadInvestors = async function () {
    try {
      const st = await fetch("/api/investors/status").then((r) => r.json());
      IV.labels = st.labels;
      renderBase(st);
      if (!IV.loaded) {
        IV.loaded = true;
        renderChips();
        bindChips("#ivSectors", IV.sectors); bindChips("#ivStrats", IV.strats); bindChips("#ivCotistas", IV.cotistas);
        $("#ivPerfis").addEventListener("click", (e) => {
          const b = e.target.closest(".iv-chip"); if (!b) return;
          IV.perfil = b.dataset.k; $$("#ivPerfis .iv-chip").forEach((x) => x.classList.toggle("on", x === b));
        });
        $$(".iv-lens-b").forEach((b) => b.addEventListener("click", () => { if (b.dataset.lens !== IV.lens) { IV.sort = ""; setLens(b.dataset.lens); } }));
        $("#ivBtn").addEventListener("click", () => {
          if (!$("#ivBase").classList.contains("ok")) { toast("Baixe a base de investidores primeiro", "err"); return; }
          search();
        });
        $("#ivReset").addEventListener("click", () => { resetFilters(); if (IV.searched) search(); });
        $("#ivQ").addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
        $("#ivSecTxt").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); if ($("#ivBase").classList.contains("ok")) search(); } });
        $("#ivResult").addEventListener("click", (e) => {
          const gp = e.target.closest("[data-gp]");
          if (gp) { e.stopPropagation(); resetFilters(); $("#ivQ").value = gp.dataset.gp; setLens("gps"); return; }
          const lp = e.target.closest("[data-lp]");
          if (lp) { e.stopPropagation(); resetFilters(); $("#ivQ").value = lp.dataset.lp; setLens("lps"); return; }
          const tr = e.target.closest("tr.iv-row");
          if (tr) toggleDetail(tr);
        });
      }
      if (st.state === "running") poll();
      else if (st.base && !IV.searched) search();
    } catch (e) {}
  };
})();
