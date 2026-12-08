"use strict";
/* Painel "Início" — dashboard interativo do deal-flow (dados de /api/home). */
(function () {
  let HOME = null, PERIOD = "mes", MAP_SVG = null, FILTER_UF = null, FILTER_VERDICT = null, snapTimer = null;
  let ZOOM_UF = null; const MALHAS = {};                // zoom do mapa num estado (municípios do IBGE)
  const $h = (s, r) => (r || document).querySelector(s);

  const nfBR = (n) => Number(n).toLocaleString("pt-BR");
  const fmtUSD = (v) => v == null ? "—" : "US$ " + Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmtUSD0 = (v) => v == null ? "—" : "US$ " + Math.round(v).toLocaleString("pt-BR");
  const fmtBRLmi = (v) => {
    if (v == null) return "—"; const a = Math.abs(v);
    if (a >= 1e9) return "R$ " + (+(v / 1e9).toFixed(1)).toString().replace(".", ",") + " bi";
    if (a >= 1e6) return "R$ " + (+(v / 1e6).toFixed(1)).toString().replace(".", ",") + " mi";
    if (a >= 1e3) return "R$ " + Math.round(v / 1e3) + " mil";
    return "R$ " + Math.round(v);
  };
  const KIND = {
    scorecard: ["Scorecard", "t-ap"], transacoes: ["Transações", "t-tx"],
    raiox: ["Raio-X", "t-rx"], setor: ["Estudo", "t-es"],
    pedeals: ["Investidas PE", "t-pe"], prospeccao: ["Prospecção", "t-es"],
    qa: ["Q&A", "t-ap"], compradores: ["Compradores", "t-pe"], diagnostico: ["Diagnóstico", "t-ap"],
  };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function homeSkeleton() {
    const tiles = Array(4).fill('<div class="skel" style="height:72px"></div>').join("");
    return `<div class="hm-kpis">${tiles}</div>
      <div class="hm-grid">
        <div class="skel hm-g-map"></div>
        <div class="skel hm-g-chart"></div>
        <div class="skel hm-g-snap"></div>
        <div class="skel hm-g-stats"></div>
        <div class="skel hm-g-feed"></div>
      </div>`;
  }
  // cores dos gráficos e do mapa conforme o tema (claro / noturno)
  const DARK = () => document.documentElement.dataset.theme === "dark";
  const PAL = () => DARK()
    ? { track: "#2A3339", fe: "#8FA9B6", pass: "#C98B6B", grid: "#232B30", line: "#9FB7C3", grad: "#6F8792",
        dot: "#E4EAED", mkFill: "#9FB7C3", mkStroke: "#1C2328", map0: "#252C2B", mapA: [38, 64, 59], mapB: [126, 206, 180],
        mapStroke: "#141A19", shadow: "#000000", mun0: "#2B3533", munStroke: "#161C1B" }
    : { track: "#E7ECEA", fe: "#4C5F6B", pass: "#C98B6B", grid: "#EEF1EF", line: "#4C5F6B", grad: "#B0C2C6",
        dot: "#2E3A44", mkFill: "#4C5F6B", mkStroke: "#FDFCF9", map0: "#E8EDEB", mapA: [212, 231, 223], mapB: [20, 80, 70],
        mapStroke: "#F6F8F6", shadow: "#14403A", mun0: "#E3ECE8", munStroke: "#FFFFFF" };
  window.addEventListener("sf-theme", () => { if (HOME) { render(HOME); renderMap(HOME); } });

  async function loadHome(period) {
    PERIOD = period || PERIOD;
    const wrap = $h("#homeWrap"); if (!wrap) return;
    document.querySelectorAll("#hmPills .hm-pill").forEach((b) =>
      b.classList.toggle("active", b.dataset.period === PERIOD));
    if (!wrap.querySelector(".hm-kpis") || wrap.querySelector(".skel")) wrap.innerHTML = homeSkeleton();
    try {
      HOME = await fetch("/api/home?period=" + PERIOD).then((r) => r.json());
    } catch (e) {
      wrap.innerHTML = (window.emptyState
        ? window.emptyState("alert", "Não foi possível carregar o painel", "Verifique a conexão e tente de novo.")
        : '<div class="muted">Erro ao carregar o painel.</div>');
      return;
    }
    render(HOME);
    if (MAP_SVG == null) {
      MAP_SVG = await fetch("/static/brazil-uf.svg").then((r) => r.text()).catch(() => "");
    }
    renderMap(HOME, true);
    const st = $h("#hmStamp"); if (st) st.textContent = "· atualizado " + (HOME.gerado_em || "");
    loadMacro();
  }
  window.loadHome = loadHome;

  async function loadMacro() {
    const el = $h("#hmMacro"); if (!el) return;
    try {
      const m = await fetch("/api/macro").then((r) => r.json());
      const br = (v) => v.toFixed(2).replace(".", ",");
      const it = [];
      if (m.selic != null) it.push(`<span><b>Selic</b> ${br(m.selic)}%</span>`);
      if (m.ipca_12m != null) it.push(`<span><b>IPCA 12m</b> ${br(m.ipca_12m)}%</span>`);
      if (m.usd_brl != null) it.push(`<span><b>USD</b> R$ ${br(m.usd_brl)}</span>`);
      el.innerHTML = it.join('<i class="hm-macro-sep"></i>');
    } catch (e) { el.innerHTML = ""; }
  }

  document.addEventListener("click", (e) => {
    const p = e.target.closest("#hmPills .hm-pill");
    if (p) { loadHome(p.dataset.period); return; }
    const it = e.target.closest(".hm-feed .fitem");
    if (it && it.dataset.file && window.openFile) { openFile(it.dataset.file, null); return; }
    const clr = e.target.closest("#hmUfClear");
    if (clr) { FILTER_UF = null; FILTER_VERDICT = null; renderFeed(HOME); paintMapFilter(); paintVerdictFilter(); return; }
    const lr = e.target.closest(".hm-leg .hm-lr[data-verdict]");
    if (lr) {
      FILTER_VERDICT = FILTER_VERDICT === lr.dataset.verdict ? null : lr.dataset.verdict;
      FILTER_UF = null; paintMapFilter();
      renderFeed(HOME); paintVerdictFilter();
    }
  });
  function paintVerdictFilter() {
    document.querySelectorAll(".hm-leg .hm-lr[data-verdict]").forEach((r) =>
      r.classList.toggle("on", r.dataset.verdict === FILTER_VERDICT));
  }

  /* variação vs período anterior (▲ verde / ▼ vermelho) */
  function kpiDelta(delta, suffix) {
    if (delta == null || delta === 0) return "";
    const up = delta > 0;
    return `<span class="hm-delta ${up ? "up" : "down"}">${up ? "▲" : "▼"} ${up ? "+" : ""}${delta}${suffix || ""}</span>`;
  }

  /* faixa dos Brokers (buy-side): quem está para recontatar, ou a lista pronta para quem ainda não usou */
  function brokersBar(b) {
    if (!b) return "";
    const ic = window.ic ? window.ic("users", 16) : "", seta = window.ic ? window.ic("arrowRight", 14) : "";
    if (b.novo) {
      return `<button type="button" class="hm-bk novo" data-goto="brokers">${ic}<span><b>${b.n_padrao} boutiques de M&amp;A</b> já estão no app para você começar a buscar deals. Registre cada contato e o MergeDesk lembra do follow-up.</span><em>Ver brokers ${seta}</em></button>`;
    }
    const n = (b.vencido || 0) + (b.semana || 0), m = b.meta;
    if (!n && !b.aguardando && !(m && m.faltam)) return "";
    const partes = [b.vencido ? `<b>${b.vencido}</b> para recontatar agora` : "", b.semana ? `<b>${b.semana}</b> nos próximos 7 dias` : "",
      b.aguardando ? `<b>${b.aguardando}</b> aguardando resposta` : "",
      m ? `meta da semana <b>${m.feitas} de ${m.alvo}</b>` : ""].filter(Boolean).join(" · ");
    return `<button type="button" class="hm-bk${b.vencido ? " late" : ""}" data-goto="brokers">${ic}<span>Brokers: ${partes}</span><em>Ver a fila ${seta}</em></button>`;
  }

  /* ---------------- render principal ---------------- */
  function render(d) {
    const k = d.kpis, v = d.veredito, g = d.gasto;
    const evLbl = k.ev_medio_brl == null
      ? '<div class="hm-d">sem EBITDA informado ainda</div>'
      : '<div class="hm-d">' + (d.ev_mult_txt ? d.ev_mult_txt.replace("x", "×") + ' EBITDA médio' : 'múltiplo de cada tese') + ' · ' + k.ev_medio_n + ' alvos</div>';
    const q = d.ia, qLeft = q ? Math.max(0, (+q.limit || 0) - (+q.used || 0)) : null;
    const planLbl = !q
      ? '<div class="hm-d">sem conexão com o servidor agora</div>'
      : '<div class="hm-d">' + qLeft + (qLeft === 1 ? ' restante' : ' restantes') + (q.tier === "trial" ? ' no teste' : ' · renova dia 1') + '</div>';

    $h("#homeWrap").innerHTML = `
      <div class="hm-kpis">
        <div class="hm-tile" data-goto="history" data-kpi="analises"><div class="hm-lbl">Análises ${{ semana: "na semana", mes: "no mês", ano: "no ano" }[d.period] || "no período"}</div>
          <div class="hm-vrow"><div class="hm-v" data-num="${k.analises_periodo}">0</div>${kpiDelta(k.analises_delta, "")}</div>
          <div class="hm-d">vs. ${{ semana: "semana", mes: "mês", ano: "ano" }[d.period] || "período"} anterior</div></div>
        ${d.lado === "venda" && d.mandatos ? `
        <div class="hm-tile" data-goto="pipeline" data-kpi="mandatos"><div class="hm-lbl">Mandatos ativos</div>
          <div class="hm-v" data-num="${d.mandatos.ativos}">0</div>
          <div class="hm-d">${d.mandatos.pitch} em pitch · ${d.mandatos.vendidas} vendida${d.mandatos.vendidas === 1 ? "" : "s"}</div></div>
        <div class="hm-tile" data-goto="pipeline" data-kpi="compradores"><div class="hm-lbl">Compradores abordados</div>
          <div class="hm-v" data-num="${d.mandatos.abordados}">0</div>
          <div class="hm-d">${d.mandatos.nda} NDA${d.mandatos.nda === 1 ? "" : "s"} · ${d.mandatos.ofertas} oferta${d.mandatos.ofertas === 1 ? "" : "s"}${d.mandatos.fee ? " · fee em andamento " + fmtBRLmi(d.mandatos.fee) : ""}</div></div>` : `
        <div class="hm-tile" data-kpi="taxa"><div class="hm-lbl">Taxa de aprovação</div>
          <div class="hm-vrow"><div class="hm-v" data-num="${k.taxa_aprovacao.pct}" data-suf="%">0</div>${kpiDelta(k.taxa_aprovacao.delta, "pp")}</div>
          <div class="hm-d">${k.taxa_aprovacao.aprov} de ${k.taxa_aprovacao.total} avançaram</div></div>
        <div class="hm-tile" data-kpi="ev"><div class="hm-lbl">EV médio dos alvos</div>
          <div class="hm-v hm-v-txt"${k.ev_medio_brl != null ? ` data-num="${k.ev_medio_brl}" data-fmt="brl"` : ""}>${k.ev_medio_brl != null ? "R$ 0" : "—"}</div>${evLbl}</div>`}
        <div class="hm-tile" data-goto="settings" data-kpi="plano"><div class="hm-lbl">Análises do plano</div>
          <div class="hm-v hm-v-txt">${q ? (+q.used || 0) + " de " + (+q.limit || 0) : "—"}</div>${planLbl}</div>
      </div>
      ${brokersBar(d.brokers)}

      <div class="hm-grid">
        <div class="hm-panel hm-mapcard hm-g-map">
          <div class="hm-h"><span class="hm-t">Empresas analisadas · Brasil</span>
            <span class="hm-a" id="hmMapMeta">${d.mapa_total} ${d.mapa_total === 1 ? "empresa" : "empresas"} no mapa</span></div>
          <div id="hmMap" class="hm-map"><div class="skel" style="position:absolute;inset:10px"></div></div>
        </div>
        <div class="hm-panel hm-g-chart">
          <div class="hm-h"><span class="hm-t">${d.lado === "venda" ? "Empresas analisadas no tempo" : "Deals analisados no tempo"}</span><span class="hm-a">${d.timeseries.labels.length} ${d.timeseries.gran === "dia" ? "dias" : d.timeseries.gran === "mes" ? "meses" : "semanas"}</span></div>
          ${window.echarts ? '<div class="hm-echart" id="hmEChart"></div>' : areachart(d.timeseries)}
        </div>
        <div class="hm-g-snap">${snapCarousel(d.snapshots)}</div>
        <div class="hm-g-stats">
          <div class="hm-panel">
            <div class="hm-h"><span class="hm-t">Análises</span></div>
            <div class="hm-spend">
              <div class="hm-sp" title="Análises usadas${q && q.tier === "trial" ? " no teste" : " neste mês"}"><div class="hm-splbl">${q && q.tier === "trial" ? "No teste" : "Este mês"}</div><div class="hm-spv">${q ? (+q.used || 0) + " / " + (+q.limit || 0) : "—"}</div>
                <div class="hm-spd">análises usadas</div></div>
              <div class="hm-sp" title="${q && q.extra ? "Restantes, incluindo " + q.extra + " extras" : "Restantes no plano"}"><div class="hm-splbl">Restantes</div><div class="hm-spv">${q ? qLeft : "—"}</div>
                <div class="hm-spd">${q && q.extra ? "inclui " + q.extra + " extras" : "no plano"}</div></div>
              <div class="hm-sp" title="${q && q.daily ? "Usadas hoje (limite de " + q.daily + " por dia)" : "Usadas hoje"}"><div class="hm-splbl">Hoje</div><div class="hm-spv">${q ? (+q.today || 0) : "—"}</div>
                <div class="hm-spd">${q && q.daily ? "limite de " + q.daily + " por dia" : "análises"}</div></div>
            </div>
          </div>
          ${d.lado === "venda" && d.mandatos ? mandatesPanel(d.mandatos) : `<div class="hm-panel">
            <div class="hm-h"><span class="hm-t">Decisão</span></div>
            <div class="hm-donut">${window.echarts ? '<div class="hm-edonut" id="hmEDonut"></div>' : donut(v)}
              <div class="hm-leg">
                <div class="hm-lr" data-verdict="FURTHER EXPLORE" title="Filtrar Avança"><span>Avança</span><span class="hm-n">${v.explore}</span></div>
                <div class="hm-ltrack"><div class="hm-lfill" style="width:${(v.explore/((v.explore+v.pass)||1)*100).toFixed(1)}%"></div></div>
                <div class="hm-lr" data-verdict="PASS" title="Filtrar Pass"><span>Pass</span><span class="hm-n">${v.pass}</span></div>
                <div class="hm-ltrack"><div class="hm-lfill hm-lfill-pass" style="width:${(v.pass/((v.explore+v.pass)||1)*100).toFixed(1)}%"></div></div>
              </div>
            </div>
          </div>`}
        </div>
        <div class="hm-panel hm-g-feed">
          <div class="hm-h"><span class="hm-t">Atividade recente</span><span class="hm-a" id="hmFeedMeta"></span></div>
          <div class="hm-feed" id="hmFeed"></div>
        </div>
      </div>`;

    // count-up
    document.querySelectorAll("#homeWrap .hm-v[data-num]").forEach((el) =>
      animateNum(el, +el.dataset.num, el.dataset.suf || "", el.dataset.fmt));
    wireChart();
    initCharts(d);
    renderFeed(d);
    wireSnap();
    buildKpiTips(d);
  }

  // sell-side: no lugar do veredito de comprador, os mandatos por etapa e o fee ponderado (clique abre o quadro)
  function mandatesPanel(m) {
    const rows = (m.por_etapa || []).filter((r) => r.n), mx = Math.max(1, ...rows.map((r) => r.n));
    return `<div class="hm-panel hm-mands" data-goto="pipeline" title="Abrir os mandatos" role="link" tabindex="0">
      <div class="hm-h"><span class="hm-t">Mandatos</span><span class="hm-a">por etapa</span></div>
      ${rows.length ? `<div class="hm-mrows">${rows.map((r) => `<div class="hm-mr"><span>${esc(r.label)}</span><i><b style="width:${(100 * r.n / mx).toFixed(0)}%"></b></i><em>${r.n}</em></div>`).join("")}</div>`
        : `<div class="hm-mempty">Nenhum mandato ainda. Crie o primeiro em Mandatos.</div>`}
      <div class="hm-mfoot"><span>Fee ponderado</span><b>${esc(fmtBRLmi(m.ponderado || 0))}</b></div></div>`;
  }

  /* ---------------- gráficos animados (ECharts, static/vendor) ---------------- */
  // "Deals analisados no tempo" e a rosca do veredito. Sem a biblioteca, ficam os SVGs desenhados à mão (areachart/donut).
  let EC = [];
  const hexA = (hex, a) => {
    const h = hex.replace("#", ""), n = parseInt(h.length === 3 ? h.replace(/./g, "$&$&") : h, 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  };
  function initCharts(d) {
    EC.forEach((c) => { try { c.dispose(); } catch (e) {} }); EC = [];
    if (!window.echarts) return;
    const P = PAL(), dark = DARK(), txt = dark ? "#9FB0B8" : "#7E939C";
    // appendTo body: o balão sai por cima da borda do card (o card corta o que passa dele)
    const tip = { appendTo: "body", backgroundColor: dark ? "#1C2328" : "#2E3A44", borderWidth: 0, padding: [7, 11],
      textStyle: { color: "#F6F4EE", fontSize: 12, fontFamily: "Manrope, system-ui, sans-serif" },
      extraCssText: "border-radius:9px;box-shadow:0 12px 30px -10px rgba(0,0,0,.45)" };
    // o painel do Início se ajusta à altura da janela: cada gráfico redesenha no tamanho que sobrar (onResize = extra)
    // balão fora do card, mas sempre dentro da janela: perto do mouse e, se não couber de um lado, do outro
    const naJanela = (el) => (pt, _p, _dom, _rect, size) => {
      const b = el.getBoundingClientRect(), [w, h] = size.contentSize, m = 8;
      let x = pt[0] + 14, y = pt[1] - h - 12;
      if (b.left + x + w > innerWidth - m) x = pt[0] - w - 14;
      if (b.left + x < m) x = m - b.left;
      if (b.top + y < m) y = pt[1] + 16;
      if (b.top + y + h > innerHeight - m) y = innerHeight - m - h - b.top;
      return [x, y];
    };
    const make = (el, onResize) => {
      const c = echarts.init(el, null, { renderer: "svg" }); EC.push(c);
      if (window.ResizeObserver) new ResizeObserver(() => { c.resize(); if (onResize) onResize(); }).observe(el);
      return c;
    };
    const el = $h("#hmEChart");
    if (el) {
      const ts = d.timeseries, unit = ts.gran === "dia" ? "dia" : ts.gran === "mes" ? "mês" : "semana";
      make(el).setOption({
        animationDuration: 1000, animationEasing: "cubicOut",
        grid: { left: 22, right: 24, top: 12, bottom: 2, containLabel: true },     // painel baixo: sem números no eixo Y (valor no tooltip)
        tooltip: { ...tip, position: naJanela(el), trigger: "axis", axisPointer: { type: "line", lineStyle: { color: P.grad, width: 1 } },
          formatter: (p) => `<b>${p[0].value}</b> análise${p[0].value === 1 ? "" : "s"} · ${unit} de ${esc(p[0].axisValue)}` },
        xAxis: { type: "category", data: ts.labels, boundaryGap: false, axisLine: { show: false }, axisTick: { show: false },
          axisLabel: { color: txt, fontSize: 11, hideOverlap: true } },
        yAxis: { type: "value", minInterval: 1, splitNumber: 2, splitLine: { lineStyle: { color: P.grid } },
          axisLabel: { show: false } },
        series: [{ type: "line", data: ts.values, smooth: 0.35, symbol: "circle", symbolSize: 7,
          lineStyle: { width: 2.4, color: P.line }, itemStyle: { color: P.mkStroke, borderColor: P.mkFill, borderWidth: 2 },
          emphasis: { scale: 1.7, itemStyle: { color: P.mkFill } },
          areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1,
            [{ offset: 0, color: hexA(P.grad, 0.55) }, { offset: 1, color: hexA(P.grad, 0) }]) } }],
      });
    }
    const dn = $h("#hmEDonut");
    if (dn) {
      const v = d.veredito, tot = v.explore + v.pass, pct = tot ? Math.round(v.explore / tot * 100) : 0;
      const data = tot
        ? [{ name: "Avança", value: v.explore, verdict: "FURTHER EXPLORE", itemStyle: { color: P.fe } },
           { name: "Pass", value: v.pass, verdict: "PASS", itemStyle: { color: P.pass } }]
        : [{ name: "Sem Scorecards ainda", value: 1, itemStyle: { color: P.track } }];
      // o número do meio acompanha o tamanho da rosca (ela encolhe em janelas menores)
      const fit = () => {
        const s = Math.min(dn.clientWidth, dn.clientHeight) || 140, small = s < 130;   // rosca pequena: só o percentual, no centro
        c.setOption({ graphic: [
          { top: small ? "middle" : "39%", style: { font: `600 ${Math.max(16, Math.round(s * (small ? 0.24 : 0.2)))}px Fraunces, Georgia, serif` } },
          { style: { text: small ? "" : "taxa de aprovação", font: `500 ${Math.max(9, Math.round(s * 0.072 * 10) / 10)}px Manrope, system-ui, sans-serif` } }] });
      };
      const c = make(dn, fit);
      c.setOption({
        animationDuration: 1100, animationEasing: "cubicOut",
        tooltip: { ...tip, position: naJanela(dn), trigger: "item", show: !!tot,
          formatter: (p) => `<b>${esc(p.name)}</b> · ${p.value} (${Math.round(p.percent)}%)<br><span style="opacity:.7">clique para filtrar a atividade</span>` },
        graphic: [
          { type: "text", left: "center", top: "39%", style: { text: pct + "%", fill: dark ? "#E4EAED" : "#2E3A44",
            font: "600 30px Fraunces, Georgia, serif", textAlign: "center" } },
          { type: "text", left: "center", top: "58%", style: { text: "taxa de aprovação", fill: txt,
            font: "500 11px Manrope, system-ui, sans-serif", textAlign: "center" } },
        ],
        series: [{ type: "pie", radius: ["72%", "86%"], center: ["50%", "50%"], startAngle: 90, avoidLabelOverlap: false,
          label: { show: false }, labelLine: { show: false }, silent: !tot,
          itemStyle: { borderColor: dark ? "#1C2328" : "#FDFCF9", borderWidth: 3, borderRadius: 6 },
          emphasis: { scale: true, scaleSize: 5 }, data }],
      });
      fit();
      c.on("click", (p) => {                      // mesmo filtro da legenda: clicar em Avança/Pass filtra a atividade
        const vd = p.data && p.data.verdict; if (!vd) return;
        FILTER_VERDICT = FILTER_VERDICT === vd ? null : vd;
        FILTER_UF = null; paintMapFilter(); renderFeed(HOME); paintVerdictFilter();
      });
    }
  }

  /* ---------------- tooltips ricos nos KPIs ---------------- */
  let KPI_TIPS = {}, kpiTipEl = null;
  function buildKpiTips(d) {
    const k = d.kpis, t = k.taxa_aprovacao, per = { semana: "na semana", mes: "no mês", ano: "no ano" }[d.period] || "no período";
    const prevTxt = { semana: "semana", mes: "mês", ano: "ano" }[d.period] || "período";
    const dd = (x, suf) => x == null ? "estável" : (x > 0 ? "+" : "") + x + (suf || "");
    const x = k.extras || {};
    const row = (l, v) => `<div class="kt-row"><span>${l}</span><b>${v}</b></div>`;
    const who = (n) => `<div class="kt-who">${esc(n)}</div>`;
    const short = (n) => esc(String(n).length > 26 ? String(n).slice(0, 25) + "…" : n);
    const tipos = Object.entries(x.por_tipo || {}).sort((p, q) => q[1] - p[1]).slice(0, 5)
      .map(([kd, n]) => `<div class="kt-row kt-sub"><span>${(KIND[kd] || [kd])[0]}</span><b>${n}</b></div>`).join("");
    const nPass = Math.max(0, t.total - t.aprov);
    KPI_TIPS = {
      analises: `<b>Análises ${per}</b>
        ${row("Total no período", k.analises_periodo)}
        ${row("vs. " + prevTxt + " anterior", dd(k.analises_delta))}
        ${x.empresas ? row("Empresas distintas", x.empresas) : ""}
        ${tipos ? '<div class="kt-row kt-head"><span>Por tipo</span></div>' + tipos : ""}
        ${x.ultima ? row("Última análise", short(x.ultima.nome)) + row("Quando", x.ultima.quando) : ""}
        <div class="kt-note">${k.total_hist} relatório(s) no histórico total.</div>`,
      taxa: `<b>Taxa de aprovação</b>
        ${row("Avançaram", t.aprov + " de " + t.total + " (" + t.pct + "%)")}
        ${row("Descartadas (Pass)", nPass)}
        ${row("vs. " + prevTxt + " anterior", dd(t.delta, " pp"))}
        ${x.ult_aprov ? row("Último que avançou", short(x.ult_aprov.nome)) : ""}
        <div class="kt-note">Avançar = decisão Further explore registrada pela equipe. Considera só Scorecards.</div>`,
      ev: `<b>EV médio dos alvos</b>
        ${row("Alvos com EBITDA", k.ev_medio_n)}
        ${x.ev ? row("EBITDA médio", fmtBRLmi(x.ev.ebitda_medio)) + row("EV mediano", fmtBRLmi(x.ev.mediana))
          + row("Maior EV", fmtBRLmi(x.ev.max)) + who(x.ev.max_nome)
          + row("Menor EV", fmtBRLmi(x.ev.min)) + who(x.ev.min_nome) : ""}
        <div class="kt-note">EV de cada alvo = EBITDA × o múltiplo da tese usada na análise${HOME && HOME.ev_mult_txt ? " (hoje " + esc(HOME.ev_mult_txt.replace("x", "×")) + " em todos)" : ""}. Cada tese tem o seu múltiplo em Config › Tese do fundo.</div>`,
      plano: `<b>Análises do plano</b>
        ${HOME && HOME.ia ? row("Usadas", HOME.ia.used + " de " + HOME.ia.limit) + row("Hoje", (HOME.ia.today || 0) + (HOME.ia.daily ? " de " + HOME.ia.daily : "")) : row("Usadas", "—")}
        <div class="kt-note">A IA está incluída no plano. Análise de empresa, Q&amp;A, Raio-X e Transações contam 1; Estudo setorial e Investidas PE, 2; Enriquecimento, 3.</div>`,
    };
  }
  function kpiTip() {
    if (!kpiTipEl) { kpiTipEl = document.createElement("div"); kpiTipEl.className = "kpi-tip"; kpiTipEl.hidden = true; document.body.appendChild(kpiTipEl); }
    return kpiTipEl;
  }
  document.addEventListener("mouseover", (e) => {
    const tile = e.target.closest("#homeWrap .hm-tile[data-kpi]");
    if (!tile) return;
    const html = KPI_TIPS[tile.dataset.kpi]; if (!html) return;
    const el = kpiTip(); el.innerHTML = html; el.hidden = false;
    const r = tile.getBoundingClientRect(), w = 310;
    let left = r.left + r.width / 2 - w / 2;
    left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
    let top = r.bottom + 8;
    el.style.width = w + "px";
    if (top + el.offsetHeight > window.innerHeight - 8) top = Math.max(8, r.top - el.offsetHeight - 8);
    el.style.left = left + "px"; el.style.top = top + "px"; el.style.width = w + "px";
  });
  document.addEventListener("mouseout", (e) => {
    if (e.target.closest && e.target.closest("#homeWrap .hm-tile[data-kpi]") && kpiTipEl) {
      const to = e.relatedTarget;
      if (!to || !to.closest || !to.closest("#homeWrap .hm-tile[data-kpi]")) kpiTipEl.hidden = true;
    }
  });

  /* ---------------- KPIs ---------------- */
  function animateNum(el, target, suf, fmt) {
    const t0 = performance.now(), dur = 650;
    const show = fmt === "brl" ? fmtBRLmi : fmt === "usd" ? fmtUSD : (v, last) => (last ? target : Math.round(v)) + suf;
    const render = (v, last) => { el.textContent = fmt ? show(v) : show(v, last); };
    function step(t) {
      const p = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      render(target * e, p >= 1);
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
    // fallback: aba em background não dispara rAF — garante o valor final
    setTimeout(() => render(target, true), dur + 250);
  }

  /* ---------------- gauge ---------------- */
  function gaugeArc(pct) {
    const span = 300 * Math.max(0, Math.min(100, pct)) / 100;
    const end = (120 - span) * Math.PI / 180;
    const x = (60 + 50 * Math.cos(end)).toFixed(1), y = (60 + 50 * Math.sin(end)).toFixed(1);
    return `M35 103 A50 50 0 ${span > 180 ? 1 : 0} 0 ${x} ${y}`;
  }

  /* ---------------- donut ---------------- */
  function donut(v) {
    const tot = (v.pass + v.explore) || 1;
    const pFE = v.explore / tot * 100;
    const pPass = 100 - pFE;
    const circ = +(2 * Math.PI * 76).toFixed(2);
    const off  = +(circ / 4).toFixed(2);            // start at top
    const feArc   = +(pFE   / 100 * circ).toFixed(2);
    const passArc = +(pPass / 100 * circ).toFixed(2);
    const passOff = +(off - feArc).toFixed(2);
    return `<div class="hm-dctr"><svg viewBox="0 0 180 180" xmlns="http://www.w3.org/2000/svg">
      <circle cx="90" cy="90" r="76" fill="none" stroke="${PAL().track}" stroke-width="14"/>
      <circle cx="90" cy="90" r="76" fill="none" stroke="${PAL().fe}" stroke-width="14"
        stroke-dasharray="${feArc} ${passArc}" stroke-dashoffset="${off}"/>
      <circle cx="90" cy="90" r="76" fill="none" stroke="${PAL().pass}" stroke-width="14"
        stroke-dasharray="${passArc} ${feArc}" stroke-dashoffset="${passOff}"/>
      <text x="90" y="92" text-anchor="middle" class="hm-dnum">${Math.round(pFE)}%</text>
      <text x="90" y="112" text-anchor="middle" class="hm-dsub">taxa de aprovação</text>
    </svg></div>`;
  }

  /* ---------------- Investment Snapshot (carrossel) ---------------- */
  const SNAP_EXEMPLO = [
    { projeto: "Projeto Nexus", receita: 42300000, ebitda: 8100000, margem: 19.1, ev: 40500000, net_income: 4900000, verdict: "FURTHER EXPLORE", exemplo: true },
    { projeto: "Metalúrgica Andrade", receita: 80000000, ebitda: 14000000, margem: 17.5, ev: 70000000, net_income: 8200000, verdict: "PASS", exemplo: true },
    { projeto: "Padaria do Zé", receita: 12000000, ebitda: 2400000, margem: 20.0, ev: 12000000, net_income: 1600000, verdict: "FURTHER EXPLORE", exemplo: true },
  ];
  function snapRow(lbl, val, hi, cls) {
    return `<div class="hm-snaprow${hi ? " hm-snaphi" : ""}${cls ? " " + cls : ""}"><span>${lbl}</span><b>${val}</b></div>`;
  }
  function _snapVerdCls(v) {
    if (v === "FURTHER EXPLORE") return "hm-snverd-explore";
    if (v === "PASS") return "hm-snverd-pass";
    return "";
  }
  function _snapVerdLbl(v) {
    if (v === "FURTHER EXPLORE") return "Avança";
    if (v === "PASS") return "Pass";
    return v || "Pendente";
  }
  function snapCarousel(snaps) {
    const list = (snaps && snaps.length) ? snaps : SNAP_EXEMPLO;
    const exemplo = !(snaps && snaps.length);
    const cards = list.map((s) => {
      const verdLbl = _snapVerdLbl(s.verdict);
      const verdCls = _snapVerdCls(s.verdict);
      return `<div class="hm-snapcard">
        <div class="hm-snapname" title="${esc(s.projeto)}"><span class="hm-snaptxt">${esc(s.projeto)}</span>${s.uf ? `<span class="hm-snapuf">${s.uf}</span>` : ""}</div>
        ${snapRow("Receita", fmtBRLmi(s.receita))}
        ${snapRow("EBITDA", fmtBRLmi(s.ebitda))}
        ${snapRow("Margem EBITDA", s.margem != null ? String(s.margem).replace(".", ",") + "%" : "—")}
        ${snapRow("Lucro Líquido", fmtBRLmi(s.net_income))}
        ${snapRow("EV/EBITDA", (s.ebitda && s.ev) ? (s.ev / s.ebitda).toFixed(1) + "×" : "—", true)}
        ${snapRow("Decisão", esc(verdLbl), false, "hm-snverd " + verdCls)}
      </div>`;
    }).join("");
    const dots = list.map((_, i) => `<span class="hm-snapdot${i === 0 ? " on" : ""}" data-i="${i}"></span>`).join("");
    return `<div class="hm-panel hm-snap">
      <div class="hm-h"><span class="hm-t">Investment Snapshot</span>
        <span class="hm-a">${exemplo ? '<span class="hm-exbadge">exemplo</span>' : list.length + " projetos"}</span></div>
      <div class="hm-snapview"><div class="hm-snaptrack" id="hmSnapTrack">${cards}</div></div>
      <div class="hm-snapdots" id="hmSnapDots">${dots}</div>
    </div>`;
  }
  function wireSnap() {
    if (snapTimer) { clearInterval(snapTimer); snapTimer = null; }
    const track = $h("#hmSnapTrack"); if (!track) return;
    const n = track.children.length; if (n <= 1) return;
    // clona o 1º card ao fim → loop contínuo (avança sempre pra frente, sem a
    // "volta rápida" ao contrário ao chegar no último).
    if (!track.dataset.looped) {
      track.appendChild(track.children[0].cloneNode(true));
      track.dataset.looped = "1";
    }
    const dots = [...document.querySelectorAll("#hmSnapDots .hm-snapdot")];
    let i = 0, animating = false;
    const setDots = (idx) => dots.forEach((d, j) => d.classList.toggle("on", j === idx));
    const slideTo = (pos, animate) => {
      if (!animate) {
        track.style.transition = "none";
        track.style.transform = `translateX(${-pos * 100}%)`;
        void track.offsetWidth;                 // força reflow p/ o salto ser instantâneo
        track.style.transition = "";
      } else {
        track.style.transform = `translateX(${-pos * 100}%)`;
      }
    };
    const next = () => {
      if (animating) return;
      animating = true;
      const pos = i + 1;                         // pode chegar em n = o clone
      slideTo(pos, true);
      setDots(pos % n);
      const done = () => {
        track.removeEventListener("transitionend", done);
        if (pos >= n) { slideTo(0, false); i = 0; } else { i = pos; }
        animating = false;
      };
      track.addEventListener("transitionend", done);
    };
    const goTo = (idx) => { if (animating) return; slideTo(idx, true); setDots(idx); i = idx; };
    dots.forEach((d) => d.addEventListener("click", () => { goTo(+d.dataset.i); restart(); }));
    const start = () => { snapTimer = setInterval(next, 6000); };
    const restart = () => { if (snapTimer) clearInterval(snapTimer); start(); };
    const panel = track.closest(".hm-snap");
    panel.addEventListener("mouseenter", () => { if (snapTimer) { clearInterval(snapTimer); snapTimer = null; } });
    panel.addEventListener("mouseleave", start);
    start();
  }

  /* ---------------- área suave (line/area chart) ---------------- */
  function smoothPath(pts) {
    if (pts.length < 2) return pts.length ? `M${pts[0].x} ${pts[0].y}` : "";
    let d = `M${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      const c1x = p1.x + (p2.x - p0.x) / 6, c1y = p1.y + (p2.y - p0.y) / 6;
      const c2x = p2.x - (p3.x - p1.x) / 6, c2y = p2.y - (p3.y - p1.y) / 6;
      d += ` C${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`;
    }
    return d;
  }
  function areachart(ts) {
    const vals = ts.values, n = vals.length, max = Math.max(1, ...vals);
    const W = 640, H = 180, top = 16, bot = 150, padX = 14;
    const pts = vals.map((v, i) => ({
      x: n === 1 ? W / 2 : padX + (i / (n - 1)) * (W - 2 * padX),
      y: bot - (v / max) * (bot - top),
    }));
    const line = smoothPath(pts);
    const area = pts.length ? `${line} L${pts[pts.length - 1].x.toFixed(1)} ${H} L${pts[0].x.toFixed(1)} ${H} Z` : "";
    // elipses (não círculos): o SVG é esticado (preserveAspectRatio none), então o
    // raio vertical é compensado em wireChart p/ renderizarem REDONDOS.
    const markers = pts.map((p, i) => i === pts.length - 1
      ? `<ellipse class="hm-mk" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" rx="4.5" ry="4.5" data-r="4.5" vector-effect="non-scaling-stroke" fill="${PAL().mkFill}" stroke="${PAL().mkStroke}" stroke-width="1.5"/>`
      : `<ellipse class="hm-mk" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" rx="3.3" ry="3.3" data-r="3.3" vector-effect="non-scaling-stroke" fill="${PAL().mkStroke}" stroke="${PAL().mkFill}" stroke-width="2"/>`).join("");
    let cols = "";
    pts.forEach((p, i) => {
      cols += `<rect class="hm-col" x="${(i === 0 ? 0 : p.x - W / n / 2).toFixed(1)}" y="0" width="${(W / n).toFixed(1)}" height="${H}"
                 data-cx="${p.x.toFixed(1)}" data-cy="${p.y.toFixed(1)}" data-lbl="${esc(ts.labels[i])}" data-val="${vals[i]}"></rect>`;
    });
    return `<div class="hm-chartwrap"><svg class="hm-chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
        <defs>
          <linearGradient id="hmarea" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stop-color="${PAL().grad}" stop-opacity=".55"/><stop offset="1" stop-color="${PAL().grad}" stop-opacity="0"/></linearGradient>
        </defs>
        <g stroke="${PAL().grid}" stroke-width="1"><line x1="0" y1="45" x2="640" y2="45"/><line x1="0" y1="90" x2="640" y2="90"/><line x1="0" y1="135" x2="640" y2="135"/></g>
        <path d="${area}" fill="url(#hmarea)"/>
        <path d="${line}" fill="none" stroke="${PAL().line}" stroke-width="2.4" stroke-linejoin="round"/>
        ${markers}
        <ellipse class="hm-hoverdot" rx="5.5" ry="5.5" data-r="5.5" vector-effect="non-scaling-stroke" fill="${PAL().dot}" opacity="0"/>
        ${cols}
      </svg>
      <div class="hm-xax">${ts.labels.map((l) => `<span>${esc(l)}</span>`).join("")}</div>
      <div class="hm-ctip" id="hmCtip" hidden></div></div>`;
  }
  function fixRoundMarkers() {
    const svg = $h("#homeWrap .hm-chart"); if (!svg) return;
    const r = svg.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const k = (r.width / 640) / (r.height / 180);   // escala x / escala y
    svg.querySelectorAll(".hm-mk, .hm-hoverdot").forEach((e) => {
      const rad = +e.dataset.r || 4;
      e.setAttribute("rx", rad);
      e.setAttribute("ry", (rad * k).toFixed(2));    // raio vertical compensado → redondo
    });
  }
  function wireChart() {
    const box = $h("#homeWrap .hm-chartwrap"); if (!box) return;
    // roda em vários momentos: o layout flex só assenta a altura após alguns frames
    fixRoundMarkers();
    requestAnimationFrame(fixRoundMarkers);
    requestAnimationFrame(() => requestAnimationFrame(fixRoundMarkers));
    setTimeout(fixRoundMarkers, 150);
    setTimeout(fixRoundMarkers, 400);
    const svg = box.querySelector(".hm-chart");
    if (svg && window.ResizeObserver) new ResizeObserver(fixRoundMarkers).observe(svg);
    window.addEventListener("resize", fixRoundMarkers);
    const tip = $h("#hmCtip", box), dot = box.querySelector(".hm-hoverdot");
    box.querySelectorAll(".hm-col").forEach((c) => {
      c.addEventListener("mouseleave", () => { tip.hidden = true; if (dot) dot.setAttribute("opacity", "0"); });
      c.addEventListener("mousemove", (e) => {
        if (dot) { dot.setAttribute("cx", c.dataset.cx); dot.setAttribute("cy", c.dataset.cy); dot.setAttribute("opacity", "1"); }
        const r = box.getBoundingClientRect();
        tip.style.left = (e.clientX - r.left) + "px"; tip.style.top = (e.clientY - r.top) + "px";
        tip.innerHTML = `<b>${c.dataset.val}</b> análise${c.dataset.val === "1" ? "" : "s"} · ${c.dataset.lbl}`;
        tip.hidden = false;
      });
    });
  }

  /* ---------------- atividade ---------------- */
  function renderFeed(d) {
    const feed = $h("#hmFeed"); if (!feed) return;
    let items = d.atividade || [];
    if (FILTER_UF) items = items.filter((i) => i.uf === FILTER_UF);
    if (FILTER_VERDICT) items = items.filter((i) => (i.verdict || "").toUpperCase() === FILTER_VERDICT);
    // itens fixados (pin) sobem pro topo da home
    let pins = new Set();
    try { pins = new Set(JSON.parse(localStorage.getItem("sfa_pins") || "[]")); } catch (e) {}
    if (pins.size) items = items.slice().sort((a, b) => (pins.has(b.file) ? 1 : 0) - (pins.has(a.file) ? 1 : 0));
    items = items.slice(0, 30);
    const chip = FILTER_UF || (FILTER_VERDICT === "PASS" ? "PASS" : FILTER_VERDICT ? "Explore" : null);
    const meta = $h("#hmFeedMeta");
    if (meta) meta.innerHTML = chip
      ? `filtro <b>${chip}</b> <a href="#" id="hmUfClear" class="hm-x">${(window.ic ? window.ic("x", 12) : "")}</a>`
      : "clique p/ abrir";
    if (!items.length) {
      feed.innerHTML = (window.emptyState
        ? window.emptyState("clock", chip ? `Nada em ${chip}` : "Sem atividade ainda",
            chip ? "Nenhuma análise neste filtro." : "As análises da equipe aparecem aqui.")
        : `<div class="muted" style="padding:12px">Nada.</div>`);
      return;
    }
    feed.innerHTML = items.map((i) => {
      const kk = KIND[i.kind] || ["—", "t-es"];
      const cost = "";   // IA incluída no plano: o custo por análise não aparece para o cliente
      const star = pins.has(i.file) ? `<span class="fpin" title="Fixado">${window.ic ? window.ic("star", 11) : "★"}</span>` : "";
      return `<div class="fitem${pins.has(i.file) ? " pinned" : ""}" data-file="${esc(i.file)}" title="Abrir ${esc(i.file)}">
        <div><div class="fco">${star}${esc(i.company)}</div>
          <div class="fmt"><span class="tag ${kk[1]}">${kk[0]}${i.uf ? " · " + i.uf : ""}</span>
            <span class="fwhen">${esc(i.when)}${i.mine ? " · você" : (i.author || i.host) ? " · " + esc(i.author || i.host) : ""}</span></div></div>
        ${cost}</div>`;
    }).join("");
  }
  // re-renderiza o feed quando um pin muda (chamado pelo app.js)
  window.homeFeedRefresh = function () { if (typeof HOME !== "undefined" && HOME) renderFeed(HOME); };

  /* ---------------- mapa neon ---------------- */
  function ptsOf(d) {
    let xs = [], ys = [], cx = 0, cy = 0, m;
    const re = /([MmLlHhVvZz])([^MmLlHhVvZz]*)/g;
    while ((m = re.exec(d))) {
      const c = m[1], nums = (m[2].match(/-?\d*\.?\d+/g) || []).map(Number);
      if (c === "M" || c === "m") { for (let k = 0; k + 1 < nums.length; k += 2) { if (c === "M") { cx = nums[k]; cy = nums[k + 1]; } else { cx += nums[k]; cy += nums[k + 1]; } xs.push(cx); ys.push(cy); } }
      else if (c === "L" || c === "l") { for (let k = 0; k + 1 < nums.length; k += 2) { if (c === "L") { cx = nums[k]; cy = nums[k + 1]; } else { cx += nums[k]; cy += nums[k + 1]; } xs.push(cx); ys.push(cy); } }
      else if (c === "H" || c === "h") { for (const n of nums) { cx = c === "H" ? n : cx + n; xs.push(cx); ys.push(cy); } }
      else if (c === "V" || c === "v") { for (const n of nums) { cy = c === "V" ? n : cy + n; xs.push(cx); ys.push(cy); } }
    }
    return { xs, ys };
  }
  const UF_NAME = { AC: "Acre", AL: "Alagoas", AP: "Amapá", AM: "Amazonas", BA: "Bahia", CE: "Ceará", DF: "Distrito Federal", ES: "Espírito Santo", GO: "Goiás", MA: "Maranhão", MT: "Mato Grosso", MS: "Mato Grosso do Sul", MG: "Minas Gerais", PA: "Pará", PB: "Paraíba", PR: "Paraná", PE: "Pernambuco", PI: "Piauí", RJ: "Rio de Janeiro", RN: "Rio Grande do Norte", RS: "Rio Grande do Sul", RO: "Rondônia", RR: "Roraima", SC: "Santa Catarina", SP: "São Paulo", SE: "Sergipe", TO: "Tocantins" };
  // centróide geográfico aproximado de cada UF (lat, lon) — usado só p/ CALIBRAR a
  // projeção lat/long -> coordenadas do SVG (ajuste linear contra os centróides do
  // próprio SVG). Não precisa ser exato; um ajuste por mínimos quadrados nos 27 UFs
  // dá precisão de cidade suficiente pro mapa estilizado.
  const UF_LL = { AC: [-8.77, -70.55], AL: [-9.57, -36.78], AP: [1.41, -51.77], AM: [-3.47, -65.10], BA: [-12.96, -41.70], CE: [-5.20, -39.53], DF: [-15.83, -47.86], ES: [-19.19, -40.34], GO: [-15.98, -49.86], MA: [-5.42, -45.44], MT: [-12.64, -55.42], MS: [-20.51, -54.54], MG: [-18.10, -44.38], PA: [-3.79, -52.48], PB: [-7.28, -36.72], PR: [-24.89, -51.55], PE: [-8.38, -37.86], PI: [-6.60, -42.28], RJ: [-22.25, -42.66], RN: [-5.81, -36.59], RS: [-30.17, -53.50], RO: [-10.83, -63.34], RR: [1.99, -61.33], SC: [-27.45, -50.95], SP: [-22.19, -48.79], SE: [-10.57, -37.45], TO: [-9.46, -48.26] };
  // ajuste linear 1-D (mínimos quadrados): retorna f(v)=a*v+b
  function fit1d(vs, us) {
    const n = vs.length; if (n < 2) return (v) => v;
    const mv = vs.reduce((a, b) => a + b, 0) / n, mu = us.reduce((a, b) => a + b, 0) / n;
    let cov = 0, varr = 0;
    for (let i = 0; i < n; i++) { cov += (vs[i] - mv) * (us[i] - mu); varr += (vs[i] - mv) ** 2; }
    const a = varr ? cov / varr : 0, b = mu - a * mv;
    return (v) => a * v + b;
  }
  // constrói a projeção (lon,lat)->(x,y) do SVG a partir dos centróides por UF
  function mapProjection(cents) {
    const lon = [], lat = [], xs = [], ys = [];
    Object.keys(UF_LL).forEach((uf) => {
      if (!cents[uf]) return;
      lat.push(UF_LL[uf][0]); lon.push(UF_LL[uf][1]);
      xs.push(cents[uf][0]); ys.push(cents[uf][1]);
    });
    const fx = fit1d(lon, xs), fy = fit1d(lat, ys);
    return (la, lo) => [fx(lo), fy(la)];
  }

  // dez/2026: mapa com ranking ao lado, número dentro dos estados grandes, legenda, verde-petróleo da marca e
  // cidades com 3+ empresas num ponto só (abre ao passar o mouse). Sem linhas de rótulo.
  const CLU_MIN = 3;
  function mapCol(pal, mx) {
    return (v) => {
      if (!v) return pal.map0;
      const t = Math.pow(v / mx, 0.6);
      return "rgb(" + pal.mapA.map((x, i) => Math.round(x + (pal.mapB[i] - x) * t)).join(",") + ")";
    };
  }
  const pinCls = (v) => v === "PASS" ? "pass" : (v === "FURTHER EXPLORE" ? "explore" : "other");
  const pinAttrs = (p) => `data-company="${esc(p.company)}" data-city="${esc(p.city)}" data-uf="${p.uf}"
          data-verdict="${esc(p.verdict || "")}" data-file="${esc(p.file || "")}"`;
  // posições ao redor do centro do grupo: um anel até 10 empresas, espiral acima disso
  function ringPos(n) {
    const out = [];
    for (let i = 0; i < n; i++) {
      if (n <= 10) {
        const R = 16 + n * 2.2, a = -Math.PI / 2 + i * 2 * Math.PI / n;
        out.push([Math.cos(a) * R, Math.sin(a) * R]);
      } else {
        const r = 15 + 9 * Math.sqrt(i), a = i * 2.399;
        out.push([Math.cos(a) * r, Math.sin(a) * r]);
      }
    }
    return out;
  }

  function renderMap(d, animar) {
    const host = $h("#hmMap"); if (!host) return;
    if (!MAP_SVG) { host.innerHTML = '<div class="muted" style="padding:20px">Mapa indisponível.</div>'; return; }
    const doc = new DOMParser().parseFromString(MAP_SVG, "image/svg+xml");
    const paths = [...doc.querySelectorAll("path")].filter((p) => (p.id || "").startsWith("BR"));
    const states = paths.map((p) => ({ uf: p.id.slice(2), d: p.getAttribute("d") }));
    const cents = {};
    states.forEach((s) => {
      const q = ptsOf(s.d);
      cents[s.uf] = [q.xs.reduce((a, b) => a + b, 0) / q.xs.length, q.ys.reduce((a, b) => a + b, 0) / q.ys.length];
    });
    const mapa = d.mapa || {};
    const mx = Math.max(1, ...Object.values(mapa));
    const pal = PAL(), col = mapCol(pal, mx);
    const fills = states.map((s) => `<path d="${s.d}" data-uf="${s.uf}" fill="${col(mapa[s.uf] || 0)}"/>`).join("");
    const HIT = states.map((s) => `<path d="${s.d}" data-uf="${s.uf}" data-n="${mapa[s.uf] || 0}"/>`).join("");
    // pinos por empresa (localização real via geocoding) projetados no SVG
    const project = mapProjection(cents);
    const byCity = {};
    (d.pins || []).forEach((p) => {
      if (p.lat == null || p.lon == null) return;
      const k = p.city + "|" + p.uf;
      (byCity[k] = byCity[k] || []).push(p);
    });
    let dots = "", clus = "", pulsos = "";
    Object.values(byCity).forEach((group) => {
      const [bx, by] = project(group[0].lat, group[0].lon);
      if (group.length >= CLU_MIN) {          // cidade com 3+ empresas: um ponto com o número
        const pos = ringPos(group.length);
        const R = Math.max(...pos.map(([x, y]) => Math.hypot(x, y))) + 13;
        const filhos = group.map((p, i) => {
          const [dx, dy] = pos[i];
          return `<circle class="hm-pin ${pinCls(p.verdict)}" cx="${(bx + dx).toFixed(1)}" cy="${(by + dy).toFixed(1)}" r="6.5"
            style="--dx:${(-dx).toFixed(1)}px;--dy:${(-dy).toFixed(1)}px" ${pinAttrs(p)}/>`;
        }).join("");
        const nomes = group.map((p) => p.company).filter(Boolean);
        if (group.some((p) => p.recente)) pulsos += `<circle class="hm-pulse" cx="${bx.toFixed(1)}" cy="${by.toFixed(1)}" r="${group.length >= 10 ? 18 : 16}"/>`;
        clus += `<g class="hm-clu" data-city="${esc(group[0].city)}" data-uf="${group[0].uf}" data-n="${group.length}"
            data-r="${R.toFixed(1)}" data-r0="${group.length >= 10 ? 18 : 16}" data-x="${bx.toFixed(1)}" data-y="${by.toFixed(1)}" data-nomes="${esc(JSON.stringify(nomes))}">
          <circle class="hm-cluhit" cx="${bx.toFixed(1)}" cy="${by.toFixed(1)}" r="${group.length >= 10 ? 18 : 16}"/>
          <circle class="hm-cluback" cx="${bx.toFixed(1)}" cy="${by.toFixed(1)}" r="${(R - 4).toFixed(1)}"/>
          <g class="hm-clupins">${filhos}</g>
          <g class="hm-clubadge"><circle class="hm-clubg" cx="${bx.toFixed(1)}" cy="${by.toFixed(1)}" r="${group.length >= 10 ? 18 : 16}"/>
          <text class="hm-clun" x="${bx.toFixed(1)}" y="${(by + 0.5).toFixed(1)}" text-anchor="middle" dominant-baseline="central">${group.length}</text></g>
        </g>`;
        return;
      }
      group.forEach((p, i) => {
        // espiral leve p/ separar empresas na mesma cidade
        const ang = i * 2.399, rad = i ? 8 + (i - 1) * 3 : 0;
        const x = bx + Math.cos(ang) * rad, y = by + Math.sin(ang) * rad;
        dots += `<circle class="hm-pin ${pinCls(p.verdict)}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="6.5" ${pinAttrs(p)}/>`;
        if (p.recente) pulsos += `<circle class="hm-pulse" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="7.5"/>`;
      });
    });
    // ranking por estado (todos os que têm empresa), com barra proporcional ao maior
    const ranking = Object.entries(mapa).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const TOPO = 5;
    const topo = ranking.length > TOPO + 1 ? ranking.slice(0, TOPO) : ranking, resto = ranking.slice(topo.length);
    const linha = (uf, n) => `<button type="button" class="hm-rk" data-uf="${uf}" aria-label="${esc(UF_NAME[uf] || uf)}: ${n}. Filtrar a atividade">
        <span class="hm-rk-bar" style="width:${Math.max(6, Math.round(100 * n / mx))}%"></span>
        <span class="hm-rk-uf">${uf}</span><span class="hm-rk-nm">${esc(UF_NAME[uf] || "")}</span><span class="hm-rk-n">${n}</span></button>`;
    let rank = topo.map(([uf, n]) => linha(uf, n)).join("");
    if (resto.length) {
      const soma = resto.reduce((t, [, n]) => t + n, 0);
      rank += `<div class="hm-rk hm-rk-out" tabindex="0" data-ufs="${resto.map(([uf]) => uf).join(",")}"
          data-lista="${esc(resto.map(([uf, n]) => uf + " " + n).join(" · "))}">
        <span class="hm-rk-uf">+${resto.length}</span><span class="hm-rk-nm">outros estados</span><span class="hm-rk-n">${soma}</span></div>`;
    }
    const temPino = (d.pins || []).some((p) => p.lat != null), temRecente = (d.pins || []).some((p) => p.lat != null && p.recente);
    const sw = (cls) => `<svg viewBox="0 0 16 16" class="hm-lgsw"><circle class="hm-pin ${cls}" cx="8" cy="8" r="5"/></svg>`;
    const legenda = `<div class="hm-mleg">
        ${temPino ? `<span>${sw("explore")}Further Explore</span><span>${sw("pass")}PASS</span><span>${sw("other")}Sem decisão</span>
        <span><svg viewBox="0 0 20 20" class="hm-lgsw hm-lgclu"><circle class="hm-clubg" cx="10" cy="10" r="8"/><text class="hm-clun" x="10" y="10.5" text-anchor="middle" dominant-baseline="central">3</text></svg>3 ou mais na cidade</span>` : ""}
        ${temRecente ? `<span><svg viewBox="0 0 16 16" class="hm-lgsw"><circle class="hm-lgpulse" cx="8" cy="8" r="5.5"/><circle class="hm-pin explore" cx="8" cy="8" r="3"/></svg>Últimos 7 dias</span>` : ""}
        <span class="hm-lgesc">Empresas por estado <i style="background:linear-gradient(90deg,${col(Math.min(1, mx))},${col(mx)})"></i><b>1</b>–<b>${mx}</b></span>
      </div>`;
    host.innerHTML = `<div class="hm-mapwrap">
        <div class="hm-mapcol">
          <div class="hm-stage"><svg class="hm-brmap" viewBox="34 30 934 850" preserveAspectRatio="xMidYMid meet">
            <defs><filter id="hmshad" x="-8%" y="-8%" width="116%" height="116%">
              <feDropShadow dx="0" dy="7" stdDeviation="9" flood-color="${pal.shadow}" flood-opacity="${DARK() ? 0.5 : 0.14}"/></filter></defs>
            <g filter="url(#hmshad)"><g class="hm-choro" stroke="${pal.mapStroke}" stroke-width="1.4" stroke-linejoin="round">${fills}</g></g>
            <g class="hm-hit">${HIT}</g>
            <g class="hm-pulses">${pulsos}</g>
            <g class="hm-pins">${dots}${clus}</g>
          </svg></div>
          ${legenda}
        </div>
        ${rank ? `<div class="hm-rank"><div class="hm-rk-h">Por estado</div>${rank}</div>` : ""}
      </div><div class="hm-mtip" id="hmMtip" hidden></div>`;
    wireMap(host);
    if (animar) animarEntrada(host, mapa, d);
    if (ZOOM_UF) {                                      // repintou (tema, coordenadas novas) com um estado aberto
      if (FILTER_UF === ZOOM_UF) zoomUf(host, ZOOM_UF, d, true); else ZOOM_UF = null;
    }
    paintMapFilter();
    // aquece o geocoding em background se ainda faltam cidades sem coordenada
    maybeWarmGeo(d);
  }

  // ---- entrada: os estados ganham cor em sequência, os pinos aparecem um a um e o título conta (menos de 1 s)
  const poucoMovimento = () => !!(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  function animarEntrada(host, mapa, d) {
    const meta = $h("#hmMapMeta"), tot = +d.mapa_total || 0;
    if (poucoMovimento()) return;
    if (meta && tot) animateNum(meta, tot, tot === 1 ? " empresa no mapa" : " empresas no mapa");
    const pal = PAL();
    const ordem = Object.entries(mapa).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]).map(([uf]) => uf);
    const passo = Math.min(50, 380 / Math.max(1, ordem.length));
    const caminhos = ordem.map((uf) => host.querySelector(`.hm-choro path[data-uf="${uf}"]`)).filter(Boolean);
    caminhos.forEach((p, i) => { p.style.fill = pal.map0; p.style.transition = `fill .42s ease ${Math.round(i * passo)}ms`; });
    requestAnimationFrame(() => requestAnimationFrame(() => caminhos.forEach((p) => { p.style.fill = ""; })));
    const cy = (el) => +(el.getAttribute("cy") || (el.querySelector("circle") || el).getAttribute("cy") || 0);
    const pinos = [...host.querySelectorAll(".hm-stage .hm-pins > .hm-pin, .hm-stage .hm-pins > .hm-clu > .hm-clubadge")]
      .sort((a, b) => cy(a) - cy(b));                     // de cima para baixo
    const dp = Math.min(26, 420 / Math.max(1, pinos.length));
    pinos.forEach((el, i) => { el.style.animationDelay = `${Math.round(220 + i * dp)}ms`; el.classList.add("hm-in"); });
    setTimeout(() => pinos.forEach((el) => { el.classList.remove("hm-in"); el.style.animationDelay = ""; }), 1300);
  }

  // ---- zoom num estado: municípios do IBGE (baixados uma vez pelo app), pinos separados e botão "Brasil"
  const semAcento = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  function avisoZoom(stage, txt, ms) {
    let a = stage.querySelector(".hm-zmsg");
    if (!txt) { if (a) a.remove(); return; }
    if (!a) { a = document.createElement("div"); a.className = "hm-zmsg"; stage.appendChild(a); }
    a.textContent = txt;
    if (ms) setTimeout(() => { if (a.isConnected && a.textContent === txt) a.remove(); }, ms);
  }
  async function zoomUf(host, uf, d, instantaneo) {
    const stage = host.querySelector(".hm-stage"), main = stage && stage.querySelector(":scope > .hm-brmap");
    if (!stage || !main) return;
    ZOOM_UF = uf;
    const velho = stage.querySelector(".hm-zoom"); if (velho) velho.remove();
    const tip0 = host.querySelector("#hmMtip"); if (tip0) tip0.hidden = true;
    let malha = MALHAS[uf];
    if (!malha) {
      const espera = setTimeout(() => { if (ZOOM_UF === uf) avisoZoom(stage, "Abrindo os municípios…"); }, 300);  // só se demorar
      try { const r = await fetch("/api/malha/" + uf); malha = r.ok ? await r.json() : null; } catch (e) { malha = null; }
      clearTimeout(espera);
      if (malha && malha.mun) MALHAS[uf] = malha;
    }
    if (ZOOM_UF !== uf || !stage.isConnected) return;     // saiu ou trocou de estado enquanto baixava
    if (!malha || !malha.mun) { ZOOM_UF = null; avisoZoom(stage, "Não foi possível abrir os municípios agora. Confira a internet.", 4000); return; }
    avisoZoom(stage, "");
    // projeção simples (equiretangular com correção da latitude), encaixada numa caixa de 800
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    malha.mun.forEach((m) => m.g.forEach((r) => r.forEach(([x, y]) => {
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    })));
    const kx = Math.cos(((y0 + y1) / 2) * Math.PI / 180), esc0 = 800 / Math.max((x1 - x0) * kx, y1 - y0);
    const P = (lon, lat) => [(lon - x0) * kx * esc0, (y1 - lat) * esc0];
    const W = (x1 - x0) * kx * esc0, H = (y1 - y0) * esc0, pad = 36;
    const pins = (d.pins || []).filter((p) => p.uf === uf && p.lat != null && p.lon != null);
    const porNome = {};
    pins.forEach((p) => { const k = semAcento(p.city); porNome[k] = (porNome[k] || 0) + 1; });
    const pal = PAL(), colm = mapCol(pal, Math.max(1, ...Object.values(porNome)));
    const muns = malha.mun.map((m) => {
      const n = porNome[semAcento(m.nome)] || 0;
      const dd = m.g.map((r) => "M" + r.map(([x, y]) => P(x, y).map((v) => v.toFixed(1)).join(" ")).join("L") + "Z").join("");
      return `<path d="${dd}" data-nome="${esc(m.nome)}" data-n="${n}" fill="${n ? colm(n) : pal.mun0}"/>`;
    }).join("");
    const porCidade = {};
    pins.forEach((p) => (porCidade[semAcento(p.city)] = porCidade[semAcento(p.city)] || []).push(p));
    let pz = "", pul = "";
    Object.values(porCidade).forEach((g) => {
      const [bx, by] = P(g[0].lon, g[0].lat);
      g.forEach((p, i) => {                                // mesma cidade: espiral, um pino por empresa
        const r = i ? 12 + 8 * Math.sqrt(i - 1) : 0, a = i * 2.399;
        const x = (bx + Math.cos(a) * r).toFixed(1), y = (by + Math.sin(a) * r).toFixed(1);
        if (p.recente) pul += `<circle class="hm-pulse" cx="${x}" cy="${y}" r="7.5"/>`;
        pz += `<circle class="hm-pin ${pinCls(p.verdict)}" cx="${x}" cy="${y}" r="7.5" ${pinAttrs(p)}/>`;
      });
    });
    const n = (d.mapa || {})[uf] || 0;
    stage.insertAdjacentHTML("beforeend", `<div class="hm-zoom">
        <svg class="hm-brmap hm-zsvg" viewBox="${-pad} ${-pad} ${(W + 2 * pad).toFixed(1)} ${(H + 2 * pad).toFixed(1)}" preserveAspectRatio="xMidYMid meet">
          <g class="hm-muns" stroke="${pal.munStroke}" stroke-width="0.7" stroke-linejoin="round">${muns}</g>
          <g class="hm-pulses">${pul}</g><g class="hm-pins">${pz}</g></svg>
        <div class="hm-zhead"><button type="button" class="hm-zback" title="Voltar ao mapa do Brasil (Esc)">← Brasil</button>
          <span><b>${esc(UF_NAME[uf] || uf)}</b> · ${n} ${n === 1 ? "empresa" : "empresas"}</span></div></div>`);
    const z = stage.querySelector(".hm-zoom"), tip = host.querySelector("#hmMtip");
    z.querySelector(".hm-zback").addEventListener("click", voltarBrasil);
    const zsvg = z.querySelector(".hm-zsvg");
    zsvg.addEventListener("mousemove", (e) => {
      const p = e.target.closest && e.target.closest(".hm-muns path");
      if (!p) return;
      const k = +p.dataset.n;
      mapTip(host, tip, `<b>${esc(p.dataset.nome)}</b>${k ? ` · <span class="v">${k} ${k === 1 ? "empresa" : "empresas"}</span>` : ""}`, e.clientX, e.clientY);
    });
    zsvg.addEventListener("mouseleave", () => { if (tip) tip.hidden = true; });
    wirePins(host, tip, z);
    // o mapa do Brasil "voa" até o estado e some; o desenho com os municípios aparece no lugar
    const est = main.querySelector(`.hm-choro path[data-uf="${uf}"]`);
    if (instantaneo || poucoMovimento()) {
      main.style.transition = "none"; z.style.transition = "none";
    } else {
      main.style.transition = "";
      if (est) {
        // conta feita pelo viewBox (34 30 934 850, "meet"), sem depender de um zoom anterior ainda aplicado
        const bb = est.getBBox(), sw = stage.clientWidth, sh = stage.clientHeight;
        const s0 = Math.min(sw / 934, sh / 850), ox = (sw - 934 * s0) / 2, oy = (sh - 850 * s0) / 2;
        const k = Math.min(sw * 0.88 / Math.max(1, bb.width * s0), sh * 0.88 / Math.max(1, bb.height * s0));
        const cx = ox + (bb.x + bb.width / 2 - 34) * s0, cy = oy + (bb.y + bb.height / 2 - 30) * s0;
        main.style.transformOrigin = "0 0";
        main.style.transform = `translate(${(sw / 2 - cx * k).toFixed(1)}px,${(sh / 2 - cy * k).toFixed(1)}px) scale(${k.toFixed(3)})`;
      }
    }
    main.classList.add("hm-zoomed");
    requestAnimationFrame(() => requestAnimationFrame(() => z.classList.add("on")));
  }
  function sairZoom() {
    ZOOM_UF = null;
    const stage = $h("#hmMap .hm-stage"); if (!stage) return;
    const main = stage.querySelector(":scope > .hm-brmap"), z = stage.querySelector(".hm-zoom"), tip = $h("#hmMtip");
    avisoZoom(stage, ""); if (tip) tip.hidden = true;
    if (z) { z.style.transition = ""; z.classList.remove("on"); setTimeout(() => z.remove(), 380); }
    if (main) {
      main.style.transition = poucoMovimento() ? "none" : "transform .5s cubic-bezier(.4,0,.2,1), opacity .22s ease";
      main.classList.remove("hm-zoomed"); main.style.transform = "";
    }
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !e.defaultPrevented && ZOOM_UF && document.querySelector("#hmMap .hm-zoom")) voltarBrasil();
  });

  // pinos por empresa: tooltip com nome/cidade/decisão e clique p/ abrir a análise
  function wirePins(host, tip, root) {
    root.querySelectorAll(".hm-pins .hm-pin").forEach((p) => {
      p.addEventListener("mouseenter", () => p.classList.add("hot"));
      p.addEventListener("mouseleave", () => { p.classList.remove("hot"); if (tip) tip.hidden = true; });
      p.addEventListener("mousemove", (e) => {
        const v = p.dataset.verdict, vt = v === "PASS" ? "PASS" : (v === "FURTHER EXPLORE" ? "Further Explore" : "Sem decisão");
        mapTip(host, tip, `<b>${esc(p.dataset.company)}</b><br>${esc(p.dataset.city)} · ${p.dataset.uf} · <span class="v">${vt}</span>`, e.clientX, e.clientY);
      });
      p.addEventListener("click", (e) => {
        e.stopPropagation();
        if (p.dataset.file && window.openFile) openFile(p.dataset.file, null);
      });
    });
  }

  function mapTip(host, tip, html, clientX, clientY, acima) {
    if (!tip) return;
    tip.classList.toggle("up", !!acima);                  // grupo da cidade: a lista fica logo acima do anel
    const r = host.getBoundingClientRect();
    tip.style.left = (clientX - r.left) + "px"; tip.style.top = (clientY - r.top) + "px";
    tip.innerHTML = html; tip.hidden = false;
  }
  function hlUf(host, uf, on) {
    host.querySelectorAll(`.hm-hit path[data-uf="${uf}"], .hm-rk[data-uf="${uf}"]`).forEach((el) => el.classList.toggle("on", on));
  }
  function selectUf(uf) {
    if (FILTER_UF === uf) { voltarBrasil(); return; }
    FILTER_UF = uf; renderFeed(HOME); paintMapFilter();
    const host = $h("#hmMap"); if (host) zoomUf(host, uf, HOME, false);
  }
  function voltarBrasil() { FILTER_UF = null; renderFeed(HOME); paintMapFilter(); }

  function wireMap(host) {
    const tip = host.querySelector("#hmMtip");
    host.querySelectorAll(".hm-hit path").forEach((p) => {
      p.addEventListener("mouseenter", () => hlUf(host, p.dataset.uf, true));
      p.addEventListener("mouseleave", () => { hlUf(host, p.dataset.uf, false); if (tip) tip.hidden = true; });
      p.addEventListener("mousemove", (e) => {
        const uf = p.dataset.uf, n = p.dataset.n;
        mapTip(host, tip, `<b>${uf}</b> ${esc(UF_NAME[uf] || "")} · <span class="v">${n}</span> empresa${n === "1" ? "" : "s"}`, e.clientX, e.clientY);
      });
      p.addEventListener("click", () => selectUf(p.dataset.uf));
    });
    // ranking: passa o mouse = destaca o estado no mapa; clique = filtra a atividade (igual ao clique no mapa)
    host.querySelectorAll(".hm-rk-out").forEach((o) => {
      const ufs = (o.dataset.ufs || "").split(",").filter(Boolean);
      const liga = (on) => ufs.forEach((uf) => hlUf(host, uf, on));
      const mostra = () => {
        liga(true); o.classList.add("on");
        const r = o.getBoundingClientRect();
        mapTip(host, tip, `<span class="v">${esc(o.dataset.lista || "")}</span>`, r.left + r.width / 2, r.top, true);
      };
      const esconde = () => { liga(false); o.classList.remove("on"); if (tip) tip.hidden = true; };
      o.addEventListener("mouseenter", mostra); o.addEventListener("mouseleave", esconde);
      o.addEventListener("focus", mostra); o.addEventListener("blur", esconde);
    });
    host.querySelectorAll(".hm-rk[data-uf]").forEach((b) => {
      b.addEventListener("mouseenter", () => hlUf(host, b.dataset.uf, true));
      b.addEventListener("mouseleave", () => hlUf(host, b.dataset.uf, false));
      b.addEventListener("focus", () => hlUf(host, b.dataset.uf, true));
      b.addEventListener("blur", () => hlUf(host, b.dataset.uf, false));
      b.addEventListener("click", () => selectUf(b.dataset.uf));
    });
    wirePins(host, tip, host);
    // cidade com 3+ empresas: abre ao passar o mouse, com os nomes acima do grupo
    const svg = host.querySelector(".hm-brmap");
    host.querySelectorAll(".hm-clu").forEach((g) => {
      const hit = g.querySelector(".hm-cluhit");
      const lista = () => {
        let nomes = []; try { nomes = JSON.parse(g.dataset.nomes || "[]"); } catch (e) { /* sem nomes */ }
        const txt = nomes.slice(0, 6).map((x) => esc(x)).join("<br>") + (nomes.length > 6 ? `<br>e mais ${nomes.length - 6}` : "");
        const m = svg.getScreenCTM(), pt = new DOMPoint(+g.dataset.x, +g.dataset.y - +g.dataset.r).matrixTransform(m);
        mapTip(host, tip, `<b>${esc(g.dataset.city)} · ${g.dataset.uf}</b> · <span class="v">${g.dataset.n} empresas</span>${txt ? "<br>" + txt : ""}`, pt.x, pt.y, true);
      };
      const abrir = () => {
        if (g.classList.contains("open")) return;
        g.parentNode.appendChild(g);                       // por cima dos outros pinos
        g.classList.add("open"); hit.setAttribute("r", g.dataset.r);
        lista();
      };
      const fechar = () => { g.classList.remove("open"); hit.setAttribute("r", g.dataset.r0); if (tip) tip.hidden = true; };
      g.addEventListener("mouseenter", abrir);
      g.addEventListener("mouseleave", fechar);
      g.querySelectorAll(".hm-pin").forEach((p) => p.addEventListener("mouseleave", () => {
        if (g.classList.contains("open")) lista();         // volta a mostrar a lista do grupo
      }));
    });
  }
  // dispara o geocoding (Nominatim) em background e repinta o mapa conforme as
  // coordenadas chegam. Throttled no backend (1 req/s); aqui fazemos poucas passadas.
  let geoWarming = false;
  async function maybeWarmGeo(d) {
    if (geoWarming || !d || !(d.geo_pending > 0)) return;
    geoWarming = true;
    try {
      for (let pass = 0; pass < 6; pass++) {
        const r = await fetch("/api/geocode/warm", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ period: (HOME && HOME.period) || "mes", cap: 25 }),
        }).then((x) => x.json()).catch(() => null);
        if (!r || !r.coords) break;
        // injeta as coords novas nos pinos do HOME e repinta
        let filled = 0;
        (HOME.pins || []).forEach((p) => {
          const c = r.coords[(p.city || "").toLowerCase() + "|" + (p.uf || "").toUpperCase()];
          if (c && p.lat == null) { p.lat = c[0]; p.lon = c[1]; filled++; }
        });
        if (filled) { HOME.geo_pending = (HOME.pins || []).filter((p) => p.lat == null && p.city).length; renderMap(HOME); }
        if (!r.queried || r.queried === 0) break;      // nada mais a resolver
        if ((HOME.geo_pending || 0) <= 0) break;
      }
    } catch (e) {}
    geoWarming = false;
  }
  function paintMapFilter() {
    if (!FILTER_UF && ZOOM_UF) sairZoom();
    document.querySelectorAll("#hmMap .hm-hit path, #hmMap .hm-rk[data-uf]").forEach((p) =>
      p.classList.toggle("sel", !!FILTER_UF && p.dataset.uf === FILTER_UF));
  }
})();
