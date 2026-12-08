/* Config › Modelo dos relatórios: logo, cores, fonte, textos e capa própria do fundo (app/modelo.py).
   Cada arquivo escolhido passa pelo servidor, que confere e ajusta, antes de entrar no rascunho da tela; só o botão
   "Salvar modelo" grava. "Ver exemplo em PDF" usa o rascunho, sem salvar. A prévia é aproximada (mesmas regras de
   cor do servidor, em miniatura); o exemplo em PDF é o resultado de verdade. */
(function () {
  const card = document.getElementById("modeloCard");
  if (!card) return;
  const $m = (s) => card.querySelector(s), $$m = (s) => Array.from(card.querySelectorAll(s));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const uri = (a) => (a && a.b64 ? `data:${a.mime};base64,${a.b64}` : "");
  const HEX = /^#[0-9a-fA-F]{6}$/;
  const ACEITA = { logo: ".png,.jpg,.jpeg,.svg,.webp", logo_claro: ".png,.jpg,.jpeg,.svg,.webp",
    capa_analise: ".png,.jpg,.jpeg,.webp", capa_relatorio: ".png,.jpg,.jpeg,.webp",
    fonte_arq: ".ttf,.otf,.woff,.woff2", fonte_arq_negrito: ".ttf,.otf,.woff,.woff2",
    pptx: ".pptx" };
  const PPT_MAX_MB = 40;
  const copia = (o) => JSON.parse(JSON.stringify(o));
  // texto de exemplo (o mesmo do PowerPoint, app/modelo_pptx.py): mostra onde vai texto, sem parecer linha ou faixa
  const PALAVRAS = ["textotextotexto", "textotexto", "textotextotextotexto", "texto", "textotextotexto", "textotexto", "textotextotexto"];
  const TX = (n) => Array.from({ length: Math.max(1, n) }, (_, i) => PALAVRAS[i % PALAVRAS.length]).join(" ");
  let E = null, M = null, nivel = "pessoal", ocupado = false, carregado = false;
  const P = {};   // partes da prévia, montadas uma vez

  async function api(url, body) {
    const r = await fetch(url, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    let d = {};
    try { d = await r.json(); } catch (_) { /* resposta sem corpo */ }
    if (!r.ok) throw new Error((d && typeof d.detail === "string" && d.detail) || "Não deu certo. Tente de novo.");
    return d;
  }
  function msg(t, tipo) {
    const el = $m("#mdMsg");
    el.textContent = t || "";
    el.className = "md-msg" + (tipo ? " " + tipo : "");
  }
  function trava(sim) {
    ocupado = sim;
    ["#mdSalvar", "#mdExemplo", "#mdPadrao", "#mdPptBtn", "#mdPptEnviar", "#mdPptNovo", "#mdPptSimples"].forEach((s) => { $m(s).disabled = sim; });
  }

  // ---- as mesmas contas de cor do servidor (app/modelo.py), para a prévia
  const canais = (h) => [1, 3, 5].map((i) => parseInt(h.substr(i, 2), 16));
  function lum(h) {
    const c = canais(h).map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function mix(a, b, t) {
    const x = canais(a), y = canais(b);
    return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("");
  }
  const contraste = (a, b) => { const l = [lum(a), lum(b)].sort((p, q) => q - p); return (l[0] + 0.05) / (l[1] + 0.05); };
  function escurecer(h, alvo) {
    let c = h, t = 0;
    while (contraste(c, "#ffffff") < alvo && t < 1) { t = Math.round((t + 0.05) * 100) / 100; c = mix(h, "#000000", t); }
    return c;
  }
  function quando(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso || "");
    return m ? `${m[3]}/${m[2]} às ${m[4]}:${m[5]}` : "";
  }

  // ---- estado e campos
  function status() {
    const s = $m("#mdStatus"), f = E.fundo || {};
    if (E.origem === "pessoal") s.textContent = "Em uso: seu modelo, só neste computador";
    else if (E.origem === "fundo") {
      s.textContent = "Em uso: modelo do fundo" + (f.meu ? ", salvo por você" : f.salvo_por ? ", salvo por " + f.salvo_por : "")
        + (f.salvo_em ? " em " + quando(f.salvo_em) : "");
    } else s.textContent = "Em uso: padrão MergeDesk";
    s.dataset.origem = E.origem;
    const b = $m("#mdPadrao");
    b.hidden = E.origem === "padrao";
    b.textContent = E.origem === "pessoal" ? (E.fundo ? "Usar o modelo do fundo" : "Voltar ao padrão MergeDesk")
      : "Voltar ao padrão para todo o fundo";
  }
  function seg(grupo, v) {
    $$m(`[data-grupo="${grupo}"] button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === v)));
  }
  function pintarArquivos() {
    $$m(".md-arq").forEach((box) => {
      const a = M[box.dataset.arq];
      const th = box.querySelector(".md-thumb"), fn = box.querySelector(".md-fnome");
      if (th) th.innerHTML = a ? `<img src="${uri(a)}" alt="" />` : "<em>—</em>";
      if (fn) fn.textContent = a ? a.nome || "arquivo escolhido" : "nenhum arquivo";
      box.querySelector("[data-remover]").hidden = !a;
      box.querySelector("[data-escolher]").textContent = a ? "Trocar…" : "Escolher…";
    });
    $m("#mdArteOpc").hidden = !(M.capa_analise || M.capa_relatorio);
    $m("#mdFonteArqs").hidden = M.fonte !== "propria";
  }
  function pintar() {
    $m("#mdNome").value = M.nome || "";
    [["1", "cor_principal"], ["2", "cor_destaque"]].forEach(([n, k]) => {
      $m("#mdCor" + n).value = M[k];
      $m("#mdCor" + n + "t").value = M[k];
    });
    $m("#mdFonte").innerHTML = (E.fontes || []).map((f) => `<option value="${esc(f.id)}">${esc(f.nome)}</option>`).join("");
    $m("#mdFonte").value = M.fonte || "archivo";
    $m("#mdTitulo").value = M.titulo_analise || "";
    $m("#mdAviso").value = M.aviso || "";
    $m("#mdSoNome").checked = !!M.so_nome;
    ["estilo_capa", "texto_pos", "texto_cor"].forEach((g) => seg(g, M[g]));
    seg("nivel", nivel);
    $m('[data-grupo="nivel"] [data-v="fundo"]').disabled = !E.equipe;
    $m("#mdFundoSub").textContent = E.equipe ? "todos da equipe recebem" : "configure a Equipe, mais abaixo";
    pintarArquivos();
    fonteNaPrevia();
    previa();
    status();
  }
  function ler() {
    M.nome = $m("#mdNome").value;
    M.titulo_analise = $m("#mdTitulo").value;
    M.aviso = $m("#mdAviso").value;
    M.fonte = $m("#mdFonte").value;
    M.so_nome = $m("#mdSoNome").checked;
  }

  // ---- prévia em miniatura (capa da Análise, uma página interna e a capa A4 dos estudos)
  function fonteNaPrevia() {
    let st = document.getElementById("mdFace");
    if (!st) { st = document.createElement("style"); st.id = "mdFace"; document.head.append(st); }
    const n = M.fonte === "propria" ? M.fonte_arq : null, b = M.fonte === "propria" ? M.fonte_arq_negrito : null;
    st.textContent = (n ? `@font-face{font-family:"MdPrevia";src:url(${uri(n)});font-weight:400}` : "")
      + (n ? `@font-face{font-family:"MdPrevia";src:url(${uri(b || n)});font-weight:700}` : "");
  }
  function familia() {
    if (M.fonte === "propria" && M.fonte_arq) return '"MdPrevia", Arial, sans-serif';
    const f = (E.fontes || []).find((x) => x.id === M.fonte);
    return f && f.css ? f.css : "Archivo, Arial, sans-serif";
  }
  function img(el, src) {
    if (el._src === src) return;
    el._src = src;
    if (src) el.src = src; else el.removeAttribute("src");
    el.hidden = !src;
  }
  function montarPrevia() {
    const capa = $m("#mdPrevCapa"), pag = $m("#mdPrevPag"), a4 = $m("#mdPrevA4");
    capa.innerHTML = '<img class="bg" alt="" hidden /><img class="lg" alt="" hidden /><div class="bl"><div class="nm">EMPRESA EXEMPLO</div>'
      + '<div class="tt"></div></div><div class="rg"></div><div class="ft"><span class="av"></span><span class="dt"></span></div><div class="ov"></div>';
    pag.innerHTML = '<div class="tp"><span class="e"></span><span class="d">EMPRESA EXEMPLO</span></div><div class="ru"></div>'
      + '<div class="h">1. Investment Thesis</div><ul>' + [92, 78, 86, 64].map((w) => `<li><i></i><span style="width:${w}%">${TX(12)}</span></li>`).join("")
      + '</ul><div class="rod"><img alt="" hidden /><span></span></div><div class="nu">05</div><div class="ov"></div>';
    const capaA4 = (ey, h, sb) => '<img class="bg" alt="" hidden /><img class="lg" alt="" hidden /><div class="cx">'
      + `<div class="ey">${ey}</div><div class="h">${h}</div><div class="ru"></div><div class="sb">${sb}</div></div>`
      + '<div class="mt"></div><div class="cf"></div><div class="ov"></div>';
    a4.innerHTML = capaA4("ESTUDO SETORIAL", "Setor de exemplo", "Mercado brasileiro");
    const a4i = $m("#mdPrevA4I"), a4p = $m("#mdPrevA4P");
    a4i.innerHTML = capaA4("RELATÓRIO PARA INVESTIDORES", "Pipeline de deals", "Período de exemplo");
    // página interna dos relatórios em A4: os mesmos elementos do exemplo (título, faixa, tabela, citação, indicadores)
    a4p.innerHTML = `<div class="ar"><div class="p1">Visão geral do setor</div><div class="ptx">${TX(16)}</div>`
      + '<div class="p2">Tamanho do mercado</div><div class="ptb"><div class="th"><span>Indicador</span><span>2025</span></div>'
      + `<div class="td"><span>${TX(1)}</span><span>13,9</span></div><div class="td z"><span>${TX(2)}</span><span>8.430</span></div></div>`
      + `<div class="p3">Principais tendências</div><div class="pli"><p>${TX(6)}</p><p>${TX(5)}</p></div><div class="pq">${TX(9)}</div>`
      + '<div class="pkp">' + ["42", "18", "3"].map((v, i) => `<div><b>${v}</b><i>${TX(i === 1 ? 2 : 1)}</i></div>`).join("") + "</div></div>"
      + '<div class="rod"><span class="r"></span><span class="n"></span></div>';
    Object.assign(P, { capa, pag, a4, a4i, a4p });
  }
  function logoPara(escuro) {
    if (escuro && M.logo_claro) return [uri(M.logo_claro), false];
    if (!M.logo) return ["", false];
    return [uri(M.logo), escuro && M.logo.escuro !== false];
  }
  function textoClaro(a) {
    if (M.texto_cor === "claro") return true;
    if (M.texto_cor === "escuro") return false;
    const l = ((a && a.lum) || {})[M.texto_pos || "esquerda"];
    return (l == null ? 0.5 : l) < 0.45;
  }
  const CLARO = { tt: "#ffffff", nm: "rgba(255,255,255,.88)", ft: "rgba(255,255,255,.8)", rg: "rgba(255,255,255,.35)" };
  const ESCURO = { tt: "#111111", nm: "#333333", ft: "#444444", rg: "rgba(0,0,0,.25)" };
  function vars(el, o) { Object.entries(o).forEach(([k, v]) => el.style.setProperty("--" + k, v)); }

  function previa() {
    if (!P.capa || !E) return;
    const p = HEX.test(M.cor_principal) ? M.cor_principal : E.padrao.cor_principal;
    const d = HEX.test(M.cor_destaque) ? M.cor_destaque : E.padrao.cor_destaque;
    const tinta = escurecer(p, 7), verde = escurecer(d, 4.5), menta = lum(d) < 0.5 ? mix(d, "#ffffff", 0.35) : d;
    const escura = lum(p) < 0.4;
    const fam = familia(), hoje = new Date().toLocaleDateString("pt-BR");
    const aviso = M.aviso || "Confidencial", nome = (M.nome || "").trim();

    // capa da Análise
    const c = P.capa, arte = M.capa_analise, clara = !arte && M.estilo_capa === "clara";
    c.className = "md-pc" + (arte ? " arte pos-" + (M.texto_pos || "esquerda") : "") + (clara ? " clara" : "");
    c.style.fontFamily = fam;
    c.style.background = arte ? "#fff" : clara ? "#fff" : p;
    vars(c, arte ? (textoClaro(arte) ? CLARO : ESCURO) : clara ? { tt: tinta, nm: verde, ft: "#7C8D86", rg: "#DFE6E2" }
      : { tt: escura ? "#ffffff" : "#111111", nm: escura ? mix(d, "#ffffff", 0.6) : verde,
        ft: escura ? mix(p, "#ffffff", 0.55) : mix(p, "#000000", 0.55), rg: escura ? mix(p, "#ffffff", 0.2) : mix(p, "#000000", 0.18) });
    c.style.setProperty("--faixa", p);
    img(c.querySelector(".bg"), uri(arte));
    const [lg, placa] = arte ? ["", false] : logoPara(!clara && escura);
    const lgc = c.querySelector(".lg");
    img(lgc, lg);
    lgc.classList.toggle("placa", placa);
    const tt = c.querySelector(".tt");
    tt.textContent = M.titulo_analise || E.padrao.titulo_analise;
    tt.hidden = !!(arte && M.so_nome);
    c.querySelector(".av").textContent = aviso.toUpperCase();
    c.querySelector(".dt").textContent = hoje;

    // página interna
    const g = P.pag;
    g.style.fontFamily = fam;
    vars(g, { tinta, verde, menta });
    g.querySelector(".e").textContent = (M.titulo_analise || E.padrao.titulo_analise).toUpperCase();
    const rod = g.querySelector(".rod");
    img(rod.querySelector("img"), uri(M.logo));
    rod.querySelector("span").textContent = [nome, aviso].filter(Boolean).join(" · ");

    // capas A4: a dos estudos e a dos relatórios para investidores (no modelo simples são iguais)
    const arte4 = M.capa_relatorio, escura4 = !arte4 && M.estilo_capa !== "clara";
    const cl4 = arte4 ? textoClaro(arte4) : escura4 ? escura : false;
    const [lg4, placa4] = arte4 ? ["", false] : logoPara(escura4 && escura);
    [P.a4, P.a4i].forEach((a) => {
      a.className = "md-pa4" + (arte4 ? " arte pos-" + (M.texto_pos || "esquerda") : "") + (escura4 ? " escura" : "");
      a.style.fontFamily = fam;
      a.style.background = arte4 ? "#fff" : escura4 ? p : "#F6F4EE";
      vars(a, cl4 ? { h: "#ffffff", t: "rgba(255,255,255,.82)", ru: arte4 ? "#ffffff" : mix(d, "#ffffff", 0.6) }
        : { h: arte4 ? "#111111" : tinta, t: arte4 ? "#3A3A3A" : "#7E939C", ru: arte4 ? "#111111" : verde });
      img(a.querySelector(".bg"), uri(arte4));
      const lga = a.querySelector(".lg");
      img(lga, lg4);
      lga.classList.toggle("placa", placa4);
      a.querySelector(".mt").innerHTML = `Data: ${esc(hoje)}` + (nome ? `<br />Preparado por ${esc(nome)}` : "");
      a.querySelector(".cf").textContent = aviso;
    });
    paginaA4(fam, tinta, verde, nome, aviso);
    previaPpt(fam, hoje);
  }

  // página interna dos relatórios em A4: no modelo simples, as cores do templates/report.html; com o PowerPoint, o
  // desenho de fundo e o estilo de cada exemplo (px da folha A4: 794 de largura)
  const PX = (v) => `${((Number(v) || 0) / 7.94).toFixed(3)}cqw`;
  const corDe = (f) => (f ? (f.grad ? f.grad[0][0] : f.cor) : "");
  function fundoCss(f) {
    if (!f) return "transparent";
    return f.grad ? `linear-gradient(${f.ang}deg,${f.grad.map(([c, q]) => `${c} ${q}%`).join(",")})` : f.cor;
  }
  function txtCss(e, fam) {
    if (!e || e.tam == null) return "";
    return `font-size:${PX(e.tam)};color:${e.cor};font-weight:${e.negrito ? 700 : 400};font-style:${e.italico ? "italic" : "normal"};`
      + `font-family:${e.fonte ? `"${e.fonte}", ` : ""}${fam};text-transform:${e.caixa_alta ? "uppercase" : "none"};`
      + `letter-spacing:${PX(e.espaco)};`;
  }
  function paginaA4(fam, tinta, verde, nome, aviso) {
    const g = P.a4p, q = (s) => g.querySelector(s), qq = (s) => Array.from(g.querySelectorAll(s));
    const pr = (M.cor_principal || "").toUpperCase() !== E.padrao.cor_principal.toUpperCase()
      || (M.cor_destaque || "").toUpperCase() !== E.padrao.cor_destaque.toUpperCase();
    const ink = pr ? tinta : "#2E3A44", ink2 = pr ? mix(tinta, "#ffffff", 0.22) : "#4C5F6B";
    vars(g, { ink, ink2, acc: pr ? verde : ink2, mut: "#7E939C", line: "#DDE4E1", surface: "#EEF1EF" });
    g.style.fontFamily = fam;
    const p = M.ppt || {}, est = p.pag_a4 ? (p.estilos_a4 || {}) : null;
    g.classList.toggle("pptp", !!est);
    g.style.background = est ? `#fff url(${uri(p.pag_a4)}) center/100% 100% no-repeat` : "#fff";
    const pos = (el, e) => { el.style.cssText = e ? `left:${PX(e.x)};top:${PX(e.y)};width:${PX(e.w)};height:${PX(e.h)};right:auto;bottom:auto;` : ""; };
    const css = (sel, txt) => qq(sel).forEach((el) => { el.style.cssText = est ? txt : ""; });
    pos(q(".ar"), est && est.area);
    const borda = (b, extra) => (b && b.fundo ? `border-left:${PX(Math.max(1, b.w))} solid ${corDe(b.fundo)};` : `border-left:0;${extra || ""}`);
    const linha = (ln) => (ln ? `border${ln === true ? "" : "-bottom"}:${ln.w && ln.cor ? `1px solid ${ln.cor}` : "0"};` : "");
    if (est) {
      css(".p1", txtCss(est.h1, fam));
      css(".ptx", est.texto ? txtCss(est.texto, fam) + `text-align:${est.texto.alinhar || "justify"};` : "");
      css(".pli", txtCss(est.lista || est.texto, fam));
      css(".p2", est.h2 ? txtCss(est.h2, fam) + `background:${fundoCss(est.h2.fundo)};border-radius:${PX(est.h2.raio)};` : "");
      css(".ptb .th", est.th ? txtCss(est.th, fam) + `background:${fundoCss(est.th.fundo)};` : "");
      css(".ptb .td:not(.z)", est.td ? txtCss(est.td, fam) + `background:${fundoCss(est.td.fundo)};` + linha(est.td.linha) : "");
      css(".ptb .td.z", est.td_alt ? txtCss(est.td_alt, fam) + `background:${fundoCss(est.td_alt.fundo)};` : "");
      css(".p3", est.h3 ? txtCss(est.h3, fam) + borda(est.h3_barra, "padding-left:0;") : "");
      css(".pq", est.citacao ? txtCss(est.citacao, fam) + `background:${fundoCss(est.citacao.fundo)};` + borda(est.citacao_barra) : "");
      css(".pkp div", est.kpi ? `background:${fundoCss(est.kpi.fundo)};border-radius:${PX(est.kpi.raio)};`
        + (est.kpi.linha ? `border:${est.kpi.linha.w && est.kpi.linha.cor ? `1px solid ${est.kpi.linha.cor}` : "0"};` : "") : "");
      css(".pkp b", txtCss(est.kpi, fam));
      css(".pkp i", txtCss(est.kpi_rotulo, fam));
    } else css(".p1, .ptx, .pli, .p2, .ptb .th, .ptb .td, .p3, .pq, .pkp div, .pkp b, .pkp i", "");
    const rod = q(".rod"), r = q(".rod .r"), n = q(".rod .n");
    rod.classList.toggle("livre", !!est);
    r.textContent = (nome ? nome + " · " : "") + "Estudo setorial — Setor de exemplo";
    n.textContent = est ? (est.numero ? (est.numero.modelo_texto || "{n}").replace("{n}", "2") : "") : aviso;
    [[r, est && est.rodape], [n, est && est.numero]].forEach(([el, e]) => {
      el.hidden = !!est && !e;
      el.style.cssText = est && e ? `position:absolute;left:${PX(e.x)};top:${PX(e.y)};width:${PX(e.w)};`
        + `text-align:${e.alinhar || "left"};${txtCss(e, fam)}` : "";
    });
  }

  // desenho do PowerPoint: a imagem do slide e os textos de exemplo no lugar e no estilo das caixas
  function sobrepor(box, img, campos, ref, valores, fam) {
    box.classList.toggle("ppt", !!img);
    const ov = box.querySelector(".ov");
    ov.innerHTML = "";
    if (!img) { if (box.classList.contains("md-pp")) box.style.background = ""; return; }   // a capa e a A4 a previa() repinta
    box.style.background = `#fff url(${uri(img)}) center/100% 100% no-repeat`;
    const u = (v) => `${(Number(v) || 0) / ref[0] * 100}cqw`;
    (campos || []).forEach((c) => {
      const d = document.createElement("div");
      const pad = c.pad || [0, 0, 0, 0];
      if (c.campo === "area") {
        d.className = "ov-area";
        d.style.cssText = `left:${u(c.x)};top:${u(c.y)};width:${u(c.w)};height:${u(c.h)}`;
        d.innerHTML = [92, 78, 86, 64, 80].map((w) => `<p style="width:${w}%">${TX(12)}</p>`).join("");
      } else {
        d.textContent = c.campo === "data" ? (c.modelo_texto || "{data}").replace("{data}", valores.data || "") : (valores[c.campo] || "");
        d.style.cssText = `left:${u(c.x)};top:${u(c.y)};width:${u(c.w)};height:${u(c.h)};`
          + `justify-content:${({ top: "flex-start", middle: "center", bottom: "flex-end" })[c.ancora] || "flex-start"};`
          + `padding:${u(pad[1])} ${u(pad[2])} ${u(pad[3])} ${u(pad[0])};font-size:${u(c.tam)};letter-spacing:${u(c.espaco)};`
          + `font-family:${c.fonte ? `"${c.fonte}", ` : ""}${fam};color:${c.cor};font-weight:${c.negrito ? 700 : 400};`
          + `font-style:${c.italico ? "italic" : "normal"};text-align:${c.alinhar || "left"};`
          + `text-transform:${c.caixa_alta ? "uppercase" : "none"};white-space:${c.quebra === false ? "nowrap" : "normal"};`
          + (c.rot ? `transform:rotate(${c.rot}deg);` : "");
      }
      ov.append(d);
    });
  }
  function previaPpt(fam, hoje) {
    const p = M.ppt || {};
    sobrepor(P.capa, p.capa, p.campos_capa, [1280, 720], { empresa: "EMPRESA EXEMPLO", data: hoje }, fam);
    sobrepor(P.pag, p.pagina, p.campos_pagina, [1280, 720], { empresa: "EMPRESA EXEMPLO", titulo: "1. Investment Thesis", numero: "05" }, fam);
    sobrepor(P.a4, p.a4, p.campos_a4, [794, 1123], { tipo: "Estudo setorial", titulo: "Setor de exemplo", subtitulo: "Mercado brasileiro", data: hoje }, fam);
    // PowerPoint antigo, sem o slide da capa para investidores: o relatório usa a capa dos estudos
    sobrepor(P.a4i, p.a4_inv || p.a4, p.a4_inv ? p.campos_a4_inv : p.campos_a4, [794, 1123],
      { tipo: "Relatório para investidores", titulo: "Pipeline de deals", subtitulo: "Período de exemplo", data: hoje }, fam);
    $m("#mdPptSimples").hidden = !M.ppt;
  }

  // ---- arquivos
  async function enviar(k, file) {
    const lim = (E.limites_mb || {})[k] || 5;
    if (file.size > lim * 1024 * 1024) { msg(`Arquivo grande demais (máximo de ${lim} MB).`, "err"); return; }
    msg("Conferindo o arquivo…");
    try {
      const dataUrl = await new Promise((ok, erro) => {
        const r = new FileReader();
        r.onload = () => ok(r.result);
        r.onerror = () => erro(new Error("Não consegui ler o arquivo. Tente de novo."));
        r.readAsDataURL(file);
      });
      const a = await api("/api/modelo/arquivo", { tipo: k, nome: file.name, data: dataUrl });
      M[k] = a;
      if (k === "fonte_arq" || k === "fonte_arq_negrito") { M.fonte = "propria"; $m("#mdFonte").value = "propria"; }
      pintarArquivos();
      fonteNaPrevia();
      previa();
      if (a.proporcao_ok === false) {
        msg(k === "capa_analise" ? "A imagem não está em 16:9: as bordas vão ser cortadas para cobrir a página."
          : "A imagem não está no formato A4 em pé: as bordas vão ser cortadas para cobrir a página.", "warn");
      } else msg("Arquivo pronto. Para guardar, clique em Salvar modelo.", "ok");
    } catch (e) { msg(e.message, "err"); }
  }

  // ---- PowerPoint editável (app/modelo_pptx.py): o app monta, o cliente edita e salva, o app relê (sem IA)
  let pptMtime = 0, pptTimer = null, pptLendo = false;
  function hora(ts) { const d = new Date(ts * 1000); return d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" }); }
  function painelPpt(titulo, itens, final) {
    const res = $m("#mdRefRes");
    res.innerHTML = `<b>${esc(titulo)}</b>` + (itens.length ? `<ul>${itens.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : "")
      + (final ? `<span>${final}</span>` : "");
    res.hidden = false;
  }
  function avisarPrevia() {
    $m("#mdPrevQuando").textContent = "· atualizada às " + new Date().toLocaleTimeString("pt-BR");
    const pv = $m(".md-prev");
    pv.classList.remove("md-flash");
    void pv.offsetWidth;
    pv.classList.add("md-flash");
  }
  function aplicarPpt(r, origem) {
    ler();
    Object.assign(M, r.campos || {});
    pintar();
    avisarPrevia();
    const itens = [...(r.avisos || [])];
    if (!M.logo && !M.logo_claro) itens.push("O PowerPoint ainda está com “SEU LOGO AQUI”: troque pelo logo do fundo (botão direito › Alterar imagem).");
    painelPpt(origem, itens, (M.ppt ? "A prévia ao lado mostra os seus slides: as capas, as páginas da Análise, as páginas "
      + "em A4 dos estudos e a capa para investidores vão sair assim. " : "A prévia ao lado já mostra o que veio do PowerPoint. ")
      + "Para guardar, clique em <b>Salvar modelo</b>.");
    msg("Modelo lido do PowerPoint. Confira e salve.", "ok");
  }
  let pptUlt = null;                 // o último pedido de leitura, para o botão "Ler de novo"
  async function lerPpt(corpo, origem) {
    if (pptLendo) return;
    pptLendo = true;
    pptUlt = { corpo: corpo || {}, origem };
    try {
      const r = await api("/api/modelo/powerpoint/ler", corpo || {});
      pptMtime = r.mtime || pptMtime;
      if (r.desenho_falhou) {
        // o PowerPoint não respondeu: nada muda no modelo (antes o app seguia sem o desenho e a edição se perdia)
        painelPpt("Não consegui ler o desenho do PowerPoint agora", r.avisos || [],
          'Nada foi alterado no modelo. <button type="button" class="btn sm" data-ppt-ler>Ler de novo</button>');
        msg("O PowerPoint não respondeu a tempo. Clique em Ler de novo.", "err");
        return;
      }
      aplicarPpt(r, origem);
    } catch (e) { msg(e.message, "err"); } finally { pptLendo = false; }
  }
  let pptVisto = 0;
  function vigiarPpt() {             // relê sozinho quando o PowerPoint salva o arquivo (data do arquivo muda)
    if (pptTimer) return;
    const t0 = Date.now();
    pptTimer = setInterval(async () => {
      if (Date.now() - t0 > 45 * 60 * 1000) { clearInterval(pptTimer); pptTimer = null; return; }
      if (!document.getElementById("tab-settings")?.classList.contains("active") || pptLendo || ocupado) return;
      try {
        const e = await api("/api/modelo/powerpoint");
        if (!e.existe || e.mtime <= pptMtime + 0.5) { pptVisto = 0; return; }
        // o PowerPoint ainda pode estar gravando: só lê quando a data do arquivo ficou parada por uma volta
        if (e.mtime !== pptVisto) { pptVisto = e.mtime; return; }
        pptVisto = 0;
        lerPpt({}, "Peguei o que você salvou no PowerPoint às " + hora(e.mtime));
      } catch (_) { /* sem resposta agora: tenta na próxima */ }
    }, 2500);
  }
  async function abrirPpt(recomecar) {
    if (ocupado || !M) return;
    ler();
    trava(true);
    msg("Montando o PowerPoint…");
    try {
      const e = await api("/api/modelo/powerpoint", { modelo: M, recomecar: recomecar === true });
      if (recomecar === true && !e.trocado) throw new Error("O PowerPoint do modelo está aberto. Feche o arquivo no PowerPoint e clique de novo.");
      pptMtime = e.mtime || 0;
      if (typeof window.openFile === "function") await window.openFile(e.arquivo);
      painelPpt("O modelo abriu no PowerPoint", [
        ...(e.avisos || []),
        "Troque o logo (botão direito › Alterar imagem), as cores (Preenchimento da forma), a fonte e os textos.",
        "As páginas em A4 têm um exemplo de cada elemento (título, faixa, tabela, citação…): mude o exemplo e todas as páginas seguem.",
        "Salve no PowerPoint (Ctrl+S): a prévia aqui se atualiza sozinha.",
        "O PowerPoint não abriu ou você salvou em outro lugar? Use “Enviar um PowerPoint salvo”.",
      ], "");
      msg("");
      vigiarPpt();
    } catch (err) { msg(err.message, "err"); } finally { trava(false); }
  }
  async function enviarPpt(file) {
    if (file.size > PPT_MAX_MB * 1024 * 1024) { msg(`Arquivo grande demais (máximo de ${PPT_MAX_MB} MB).`, "err"); return; }
    trava(true);
    msg("Lendo o PowerPoint…");
    try {
      const dataUrl = await new Promise((ok, erro) => {
        const r = new FileReader();
        r.onload = () => ok(r.result);
        r.onerror = () => erro(new Error("Não consegui ler o arquivo. Tente de novo."));
        r.readAsDataURL(file);
      });
      trava(false);
      await lerPpt({ nome: file.name, data: dataUrl }, "Peguei o que está no PowerPoint " + file.name);
    } catch (e) { msg(e.message, "err"); } finally { trava(false); }
  }

  // ---- ações
  async function carregar() {
    try {
      E = await api("/api/modelo");
      M = copia(E.modelo);
      nivel = E.origem === "fundo" || (E.origem === "padrao" && E.equipe) ? "fundo" : "pessoal";
      carregado = true;
      pintar();
    } catch (e) { $m("#mdStatus").textContent = "Não consegui carregar o modelo"; msg(e.message, "err"); }
  }
  async function salvar() {
    if (ocupado || !E) return;
    ler();
    for (const [k, rot] of [["cor_principal", "principal"], ["cor_destaque", "de destaque"]]) {
      if (!HEX.test(M[k] || "")) { msg(`A cor ${rot} precisa ser um código como #1F6B4C.`, "err"); return; }
    }
    if (nivel === "fundo" && !E.equipe) { msg("Para valer para todo o fundo, configure primeiro a Equipe, mais abaixo.", "err"); return; }
    trava(true);
    msg("Salvando…");
    try {
      E = await api("/api/modelo", { modelo: M, nivel });
      M = copia(E.modelo);
      pintar();
      const t = nivel === "fundo" ? "Modelo salvo para todo o fundo. Os colegas recebem em alguns minutos."
        : "Modelo salvo. Os próximos relatórios já saem com ele.";
      msg(t, "ok");
      if (window.toast) window.toast("Modelo dos relatórios salvo", "ok");
    } catch (e) { msg(e.message, "err"); } finally { trava(false); }
  }
  async function exemplo() {
    if (ocupado || !E) return;
    ler();
    trava(true);
    msg("Gerando o PDF de exemplo… leva alguns segundos.");
    try {
      const r = await api("/api/modelo/exemplo", { modelo: M });
      msg("Exemplo aberto. Nada foi salvo ainda.", "ok");
      if (typeof window.openFile === "function") window.openFile(r.arquivo);
    } catch (e) { msg(e.message, "err"); } finally { trava(false); }
  }
  async function padrao() {
    if (ocupado || !E) return;
    const doFundo = E.origem === "fundo";
    const usarFundo = E.origem === "pessoal" && E.fundo;
    const ok = await window.dlgConfirmar(doFundo ? {
      titulo: "Voltar ao padrão para todo o fundo?",
      texto: "Os relatórios de todos da equipe voltam ao modelo padrão do MergeDesk. Dá para montar o modelo de novo quando quiser.",
      ok: "Voltar ao padrão", perigo: true,
    } : {
      titulo: usarFundo ? "Usar o modelo do fundo?" : "Voltar ao padrão MergeDesk?",
      texto: usarFundo ? "O seu modelo deste computador é apagado e os seus relatórios passam a sair com o modelo do fundo."
        : "O seu modelo deste computador é apagado e os relatórios voltam ao padrão do MergeDesk.",
      ok: usarFundo ? "Usar o do fundo" : "Voltar ao padrão",
    });
    if (!ok) return;
    trava(true);
    try {
      E = await api("/api/modelo/remover", { nivel: doFundo ? "fundo" : "pessoal" });
      M = copia(E.modelo);
      nivel = E.origem === "fundo" || (E.origem === "padrao" && E.equipe) ? "fundo" : "pessoal";
      pintar();
      msg(doFundo ? "Pronto: o fundo voltou ao padrão." : usarFundo ? "Pronto: você está usando o modelo do fundo." : "Pronto: de volta ao padrão.", "ok");
    } catch (e) { msg(e.message, "err"); } finally { trava(false); }
  }

  // ---- eventos
  montarPrevia();
  ["#mdNome", "#mdTitulo", "#mdAviso"].forEach((s) => $m(s).addEventListener("input", () => { if (M) { ler(); previa(); } }));
  [["1", "cor_principal"], ["2", "cor_destaque"]].forEach(([n, k]) => {
    $m("#mdCor" + n).addEventListener("input", (e) => { if (!M) return; M[k] = e.target.value.toUpperCase(); $m("#mdCor" + n + "t").value = M[k]; previa(); });
    $m("#mdCor" + n + "t").addEventListener("input", (e) => {
      if (!M) return;
      let v = e.target.value.trim();
      if (v && v[0] !== "#") v = "#" + v;
      if (HEX.test(v)) { M[k] = v.toUpperCase(); $m("#mdCor" + n).value = M[k]; previa(); }
    });
    $m("#mdCor" + n + "t").addEventListener("change", (e) => { if (M) e.target.value = M[k]; });   // volta ao código válido
  });
  $m("#mdFonte").addEventListener("change", () => { if (!M) return; ler(); pintarArquivos(); fonteNaPrevia(); previa(); });
  $m("#mdSoNome").addEventListener("change", () => { if (!M) return; ler(); previa(); });
  card.addEventListener("click", (e) => {
    const b = e.target.closest("[data-grupo] button");
    if (b && M && !b.disabled) {
      const g = b.closest("[data-grupo]").dataset.grupo;
      if (g === "nivel") nivel = b.dataset.v; else M[g] = b.dataset.v;
      seg(g, b.dataset.v);
      previa();
      return;
    }
    const esc_ = e.target.closest("[data-escolher]");
    if (esc_ && M) {
      const k = esc_.closest("[data-arq]").dataset.arq, f = $m("#mdFile");
      f.accept = ACEITA[k] || "";
      f.dataset.k = k;
      f.value = "";
      f.click();
      return;
    }
    const rem = e.target.closest("[data-remover]");
    if (rem && M) {
      const k = rem.closest("[data-arq]").dataset.arq;
      M[k] = null;
      if (k === "fonte_arq") { M.fonte_arq_negrito = null; }
      pintarArquivos();
      fonteNaPrevia();
      previa();
      msg("Arquivo removido. Para guardar, clique em Salvar modelo.");
      return;
    }
    const fig = e.target.closest(".md-prev-a4s figure");
    if (fig) {                       // amplia a folha A4 clicada (as outras duas ficam em cima, lado a lado)
      const era = fig.classList.contains("grande");
      $$m(".md-prev-a4s figure").forEach((f) => f.classList.remove("grande"));
      fig.classList.toggle("grande", !era);
      return;
    }
    if (e.target.closest("[data-ppt-ler]") && M && pptUlt && !pptLendo) {
      msg("Lendo o PowerPoint de novo…");
      lerPpt(pptUlt.corpo, pptUlt.origem);
    }
  });
  $m("#mdFile").addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f || !M) return;
    if (e.target.dataset.k === "pptx") enviarPpt(f); else enviar(e.target.dataset.k, f);
  });
  $m("#mdPptBtn").addEventListener("click", () => abrirPpt(false));
  $m("#mdPptNovo").addEventListener("click", async () => {
    if (ocupado || !M) return;
    const ok = await window.dlgConfirmar({ titulo: "Começar um PowerPoint novo?",
      texto: "O PowerPoint do modelo é trocado por um novo, montado com as cores, o logo e os textos daqui. O desenho que está no modelo salvo só muda quando você salvar de novo.",
      ok: "Começar novo" });
    if (ok) abrirPpt(true);
  });
  $m("#mdPptSimples").addEventListener("click", () => {
    if (!M) return;
    M.ppt = null;
    pintar();
    painelPpt("Voltou ao modelo simples", [], "A capa e as páginas voltam ao layout do MergeDesk, com as cores, o logo e os textos daqui. Para guardar, clique em <b>Salvar modelo</b>.");
  });
  $m("#mdPptEnviar").addEventListener("click", () => {
    if (!M || ocupado) return;
    const f = $m("#mdFile");
    f.accept = ACEITA.pptx;
    f.dataset.k = "pptx";
    f.value = "";
    f.click();
  });
  $m("#mdSalvar").addEventListener("click", salvar);
  $m("#mdExemplo").addEventListener("click", exemplo);
  $m("#mdPadrao").addEventListener("click", padrao);

  // carrega ao abrir a Config (o modelo pode ter alguns MB de imagem: não pesa a abertura do app)
  let pedido = false;
  function quandoAbrir() { if (!pedido) { pedido = true; carregar(); } }
  document.addEventListener("click", (e) => {
    const t = e.target.closest(".tab, .tab-mi");
    if (t && t.dataset.tab === "settings") setTimeout(quandoAbrir, 0);
  });
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver((ents) => { if (ents.some((x) => x.isIntersecting)) { io.disconnect(); quandoAbrir(); } });
    io.observe(card);
  } else quandoAbrir();
  if (document.getElementById("tab-settings")?.classList.contains("active")) quandoAbrir();
})();
