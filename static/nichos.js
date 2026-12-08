"use strict";
/* Prospecção de empresas:
   1) Busca de CNAE por palavra no campo "CNAEs principais" (e no "Excluir CNAE secundário"): procura no nome e nas
      atividades oficiais de cada subclasse (IBGE/CONCLA, static/data/cnae_busca.json) e mostra quantas empresas cada
      CNAE tem com os filtros atuais (Receita) e quantos estabelecimentos de 20 a 249 empregados (RAIS).
   2) Explorador de nichos ("Onde procurar"): ranking de setores por empresas-alvo, pulverização, crescimento de
      empregos e sócios com 60+ (POST /api/nichos), com detalhe, Excel e o atalho "Buscar empresas". */
(function () {
  const nf = (v) => (v == null ? "—" : Number(v).toLocaleString("pt-BR"));
  const pc = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString("pt-BR", { maximumFractionDigits: d }) + "%");
  const brl = (v) => (v >= 1e9 ? "R$ " + (v / 1e9).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " bi"
    : v >= 1e6 ? "R$ " + (v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mi"
      : "R$ " + Math.round(v / 1e3).toLocaleString("pt-BR") + " mil");
  const norm = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  const STOP = new Set("de da do das dos e em a o as os no na nos nas para com ou por um uma ao aos sem sob".split(" "));
  const digits = (s) => String(s || "").replace(/\D/g, "");
  const fmtCode = (c) => (c.length === 7 ? `${c.slice(0, 4)}-${c[4]}/${c.slice(5)}` : c.length === 5 ? `${c.slice(0, 4)}-${c[4]}` : c);
  const escH = (s) => (typeof esc === "function" ? esc(s) : String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])));
  const icon = (n, s, w) => (typeof ic === "function" ? ic(n, s, w) : "");
  const VER = (() => {
    const s = document.querySelector('script[src*="/static/nichos.js"]');
    const m = s && s.src.match(/[?&]v=([^&]+)/);
    return m ? m[1] : "";
  })();
  const lsGet = (k) => { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (e) { return null; } };
  const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* sem armazenamento */ } };

  // =============================================================== índice de CNAEs (IBGE)
  const CN = { subs: [], by: {}, cls: {}, fonte: "" };
  let carregando = null;
  // palavras do índice já no singular aproximado: "laboratórios" e "laboratório" viram a mesma palavra
  const words = (s) => norm(s).split(" ").filter(Boolean).map(stem);
  function cnaeLoad() {
    if (carregando) return carregando;
    carregando = fetch("/static/data/cnae_busca.json" + (VER ? "?v=" + VER : ""))
      .then((r) => { if (!r.ok) throw new Error("índice"); return r.json(); })
      .then((d) => {
        CN.cls = d.cls || {};
        CN.fonte = d.fonte || "";
        CN.subs = (d.sub || []).map(([c, n, a, al]) => {
          const cl = c.slice(0, 5);
          const it = { c, n, a: a || [], al: al || [], cl, cn: CN.cls[cl] || "", nw: words(n), aw: (a || []).map(words),
            lw: (al || []).map(words), cw: words(CN.cls[cl] || "") };
          it.ns = " " + it.nw.join(" ") + " ";                     // frases já no singular, para achar a expressão inteira
          it.as = it.aw.map((w) => " " + w.join(" ") + " ");
          it.ls = it.lw.map((w) => " " + w.join(" ") + " ");
          CN.by[c] = it;
          return it;
        });
      })
      .catch(() => { carregando = null; });
    return carregando;
  }
  function stem(t) {
    for (const suf of ["oes", "aes", "es", "s"]) if (t.endsWith(suf) && t.length - suf.length >= 4) return t.slice(0, -suf.length);
    return t;
  }
  const termos = (q) => norm(q).split(" ").filter((t) => (t.length >= 2 || /\d/.test(t)) && !STOP.has(t)).map(stem);
  function bate(ws, t) {             // 2 = palavra igual, 1 = começa com o termo, 0 = não bate
    let m = 0;
    for (const w of ws) { if (w === t) return 2; if (w.startsWith(t)) m = 1; }
    return m;
  }
  const soCodigo = (q) => /^[\d\s.,;/-]+$/.test(q.trim()) && digits(q).length >= 2;

  /** Todas as subclasses que batem com TODAS as palavras: [{it, score, ativ}] (ativ = atividade que explica o acerto). */
  function cnaeSearch(q) {
    if (!CN.subs.length || !String(q || "").trim()) return [];
    if (soCodigo(q)) {
      const d = digits(q).slice(0, 7);
      return CN.subs.filter((it) => it.c.startsWith(d)).map((it) => ({ it, score: 100, ativ: "" }));
    }
    const ts = termos(q);
    if (!ts.length) return [];
    const frase = " " + ts.join(" ") + " ";
    const melhor = (listas, t) => { let m = 0; for (const ws of listas) { const h = bate(ws, t); if (h > m) m = h; if (m === 2) break; } return m; };
    const out = [];
    for (const it of CN.subs) {
      let score = 0, ok = true;
      for (const t of ts) {
        // nome e apelido de mercado pesam igual; atividade do IBGE um pouco menos; nome da classe é o último recurso
        const h = Math.max(bate(it.nw, t), melhor(it.lw, t));
        if (h) { score += h === 2 ? 10 : 6; continue; }
        const ha = melhor(it.aw, t);
        if (ha) { score += ha === 2 ? 7 : 4; continue; }
        if (bate(it.cw, t)) { score += 2; continue; }
        ok = false;
        break;
      }
      if (!ok) continue;
      if (it.ns.includes(frase) || it.ls.some((x) => x.includes(frase))) score += 8;     // a expressão inteira, palavra por palavra
      else if (it.as.some((x) => x.includes(frase))) score += 4;
      if (it.ls.includes(frase)) score += 4;                                              // o apelido é exatamente o que foi buscado
      if (it.nw[0] && ts.includes(it.nw[0])) score += 3;                                  // o nome começa pelo que foi buscado
      score -= it.nw.length * 0.15;                                                       // nome curto e direto vem antes
      let ativ = "";
      if (!ts.every((t) => bate(it.nw, t))) {          // o nome não explica sozinho: mostra o apelido ou a atividade que bateu
        let best = 0;
        it.lw.forEach((ws, i) => { const s = ts.reduce((n, t) => n + (bate(ws, t) ? 1 : 0), 0); if (s > best) { best = s; ativ = it.al[i]; } });
        if (best < ts.length) {
          it.aw.forEach((ws, i) => { const s = ts.reduce((n, t) => n + (bate(ws, t) ? 1 : 0), 0); if (s > best) { best = s; ativ = it.a[i]; } });
        }
      }
      out.push({ it, score, ativ });
    }
    return out;
  }
  window.cnaeLoad = cnaeLoad;
  window.cnaeSearch = cnaeSearch;

  function marca(texto, q) {          // destaca as palavras buscadas
    const ts = soCodigo(q) ? [] : termos(q);
    if (!ts.length) return escH(texto);
    return String(texto).split(/(\s+)/).map((w) => {
      const n = norm(w);
      return n && ts.some((t) => n.startsWith(t)) ? `<mark>${escH(w)}</mark>` : escH(w);
    }).join("");
  }

  // =============================================================== números da busca (Receita + RAIS, filtros atuais)
  const CT = { key: "", data: null, pend: null };
  function filtrosSemCnae() {
    try { const f = collectScreeningFilters(); delete f.cnae_in; return f; } catch (e) { return {}; }
  }
  function contagens() {
    const f = filtrosSemCnae(), key = JSON.stringify(f);
    if (CT.key === key && (CT.data || CT.pend)) return CT.pend || Promise.resolve(CT.data);
    CT.key = key;
    CT.data = null;
    CT.pend = fetch("/api/screening/cnae_contagens", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ filters: f }) })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (CT.key === key) { CT.data = d; CT.pend = null; } return d; })
      .catch(() => { if (CT.key === key) CT.pend = null; return null; });
    return CT.pend;
  }
  function soma(mapa, c, pega) {
    if (!mapa) return null;
    if (c.length >= 7) return mapa[c] ? pega(mapa[c]) : 0;
    let s = 0;
    for (const k in mapa) if (k.startsWith(c)) s += pega(mapa[k]);
    return s;
  }
  const nEmpresas = (c) => (CT.data && CT.data.base_ok ? soma(CT.data.por_cnae, c, (v) => v) : null);
  const nAlvos = (c) => (CT.data ? soma(CT.data.rais, c, (v) => v[0]) : null);

  // =============================================================== campo de CNAEs com busca por palavra
  function nomeCodigo(c) {
    if (CN.by[c]) return CN.by[c].n;
    if (c.length === 5 && CN.cls[c]) return CN.cls[c] + " (classe inteira)";
    if (c.length < 7) return "todas as atividades que começam com " + c;
    return "código não encontrado na CNAE";
  }
  function cnaePickField(f) {
    const prin = f.id === "cnae_in";
    const def = (f.default || []).map(digits).filter((c) => c.length >= 2).join(",");
    return `<div class="scr-fld scr-list cnp${prin ? " cnp-prin" : ""}" data-fid="${f.id}" data-default="${escH(def)}">
      <span class="scr-lbl" id="cnpL-${f.id}">${escH(f.label)}</span>
      <div class="cnp-wrap"><div class="cnp-box"><span class="cnp-chips"></span>
        <input type="text" class="cnp-in" placeholder="${prin ? "Digite uma atividade (ex.: laboratório) ou um código" : "Atividade ou código a excluir"}"
          autocomplete="off" spellcheck="false" role="combobox" aria-expanded="false" aria-autocomplete="list"
          aria-controls="cnpP-${f.id}" aria-labelledby="cnpL-${f.id}" /></div>
      <div class="cnp-pop hidden" id="cnpP-${f.id}" role="listbox"></div></div>
      <small>${prin ? "Vazio = todos os setores. A busca usa as atividades oficiais do IBGE e mostra quantas empresas cada CNAE tem com os filtros abaixo."
        : escH(f.hint || "")}</small></div>`;
  }
  function pintaChips(el, buscar = true) {
    const prin = el.classList.contains("cnp-prin");
    if (prin && buscar && (el._codes || []).length && !CT.data && !CT.pend) {     // números dos chips sem abrir a lista
      contagens().then(() => pintaChips(el, false));
    }
    el.querySelector(".cnp-chips").innerHTML = (el._codes || []).map((c) => {
      const nome = nomeCodigo(c), n = prin ? nEmpresas(c) : null;
      const curto = nome.length > 46 ? nome.slice(0, 44).trimEnd() + "…" : nome;
      return `<span class="cnp-chip${CN.by[c] || c.length < 7 ? "" : " cnp-bad"}" title="${escH(fmtCode(c) + " · " + nome)}">`
        + `<b>${fmtCode(c)}</b><span>${escH(curto)}</span>${n != null ? `<em>${nf(n)}</em>` : ""}`
        + `<button type="button" data-rm="${c}" aria-label="Remover ${fmtCode(c)}">${icon("x", 12, 2.2)}</button></span>`;
    }).join("");
  }
  function mudou(el) {
    pintaChips(el);
    el.dispatchEvent(new CustomEvent("cnp-change", { bubbles: true }));
  }
  function addCodigos(el, txt) {
    const novos = String(txt).split(/[,;\n]+|\s{2,}/).map(digits).filter((c) => c.length >= 2).map((c) => c.slice(0, 7));
    if (!novos.length) return false;
    el._codes = [...new Set([...(el._codes || []), ...novos])];
    mudou(el);
    return true;
  }
  function alterna(el, c) {
    const s = new Set(el._codes || []);
    if (s.has(c)) s.delete(c); else s.add(c);
    el._codes = [...s];
    mudou(el);
  }
  function fechaPop(el) {
    const pop = el.querySelector(".cnp-pop");
    if (pop.classList.contains("hidden")) return;
    pop.classList.add("hidden");
    el.querySelector(".cnp-in").setAttribute("aria-expanded", "false");
  }
  const EXEMPLOS = ["laboratório", "dedetização", "escola", "oficina mecânica", "software", "clínica veterinária", "transportadora", "embalagens"];

  function resultados(el, q) {
    let res = cnaeSearch(q);
    const prin = el.classList.contains("cnp-prin");
    res.sort((a, b) => b.score - a.score || ((prin ? (nEmpresas(b.it.c) || 0) - (nEmpresas(a.it.c) || 0) : 0)) || a.it.c.localeCompare(b.it.c));
    const linhas = res.map((r) => ({ c: r.it.c, nome: r.it.n, sub: r.ativ ? "inclui: " + r.ativ : r.it.cn, marcarSub: !!r.ativ }));
    const d = digits(q);
    if (soCodigo(q) && d.length >= 2 && d.length < 7 && res.length > 1) {   // classe, grupo ou divisão inteira
      linhas.unshift({ c: d, nome: d.length === 5 && CN.cls[d] ? CN.cls[d] : `Tudo o que começa com ${d}`,
        sub: `${res.length} subclasses de uma vez`, inteira: true });
    }
    return linhas;
  }
  function pintaPop(el) {
    const inp = el.querySelector(".cnp-in"), pop = el.querySelector(".cnp-pop"), q = inp.value.trim();
    const prin = el.classList.contains("cnp-prin");
    if (!CN.subs.length) { pop.innerHTML = `<div class="cnp-msg">Carregando as atividades do IBGE…</div>`; return; }
    if (!q) {
      pop.innerHTML = `<div class="cnp-msg">Digite o que a empresa faz, com as suas palavras. Experimente: `
        + EXEMPLOS.map((e) => `<button type="button" class="cnp-ex" data-ex="${escH(e)}">${escH(e)}</button>`).join(" ")
        + `<br><small>Também aceita códigos: 8640-2/02, a classe inteira (86402) ou uma lista separada por vírgula.</small></div>`;
      el._lista = [];
      return;
    }
    const linhas = resultados(el, q), sel = new Set(el._codes || []);
    el._lista = linhas.slice(0, 40);
    if (el._ativo >= el._lista.length) el._ativo = el._lista.length - 1;
    if (!linhas.length) {
      pop.innerHTML = `<div class="cnp-msg">Nenhuma atividade com “${escH(q)}”. Tente outra palavra ou um sinônimo (ex.: “dedetização” em vez de “pragas”), ou digite o código.</div>`;
      return;
    }
    const aguarda = prin && !CT.data;
    pop.innerHTML = el._lista.map((l, i) => {
      const on = sel.has(l.c), n = prin ? nEmpresas(l.c) : null, a = prin ? nAlvos(l.c) : null;
      return `<div class="cnp-opt${i === el._ativo ? " act" : ""}${on ? " sel" : ""}${l.inteira ? " cnp-cls" : ""}" role="option" aria-selected="${on}" id="${el.dataset.fid}-o${i}" data-c="${l.c}">`
        + `<span class="cnp-ck">${on ? icon("check", 14, 2.4) : ""}</span>`
        + `<span class="cnp-tx"><b>${marca(l.nome, q)}</b><small><span class="cnp-code">${fmtCode(l.c)}</span> · ${l.marcarSub ? marca(l.sub, q) : escH(l.sub)}</small></span>`
        + (prin ? `<span class="cnp-n"><b>${aguarda ? "…" : n == null ? "—" : nf(n)}</b><small>empresas</small></span>`
          + `<span class="cnp-n cnp-n2"><b>${aguarda ? "…" : a == null ? "—" : nf(a)}</b><small>de 20 a 249 empreg.</small></span>` : "")
        + `</div>`;
    }).join("")
      + `<div class="cnp-foot">${linhas.length > 40 ? `Mostrando 40 de ${nf(linhas.length)}; refine a busca. ` : ""}`
      + (prin ? (CT.data && !CT.data.base_ok ? "Baixe a base da Receita (topo da aba) para ver quantas empresas há em cada CNAE. "
        : "Empresas: Receita Federal, com os filtros atuais. ")
        + "De 20 a 249 empregados: estabelecimentos na RAIS (matriz e filiais contam separado)." : "Clique para marcar ou desmarcar.")
      + `</div>`;
    const act = pop.querySelector(".cnp-opt.act");
    inp.setAttribute("aria-activedescendant", act ? act.id : "");
    if (act) act.scrollIntoView({ block: "nearest" });
  }
  async function abrePop(el) {
    const pop = el.querySelector(".cnp-pop"), inp = el.querySelector(".cnp-in");
    if (el._ativo == null) el._ativo = 0;
    pop.classList.remove("hidden");
    inp.setAttribute("aria-expanded", "true");
    pintaPop(el);
    await cnaeLoad();
    pintaPop(el);
    if (el.classList.contains("cnp-prin")) {
      contagens().then(() => { if (!pop.classList.contains("hidden")) pintaPop(el); pintaChips(el, false); });
    }
  }
  function tecla(el, e) {
    const inp = el.querySelector(".cnp-in"), lista = el._lista || [];
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (el.querySelector(".cnp-pop").classList.contains("hidden")) { abrePop(el); return; }
      if (!lista.length) return;
      el._ativo = ((el._ativo || 0) + (e.key === "ArrowDown" ? 1 : -1) + lista.length) % lista.length;
      pintaPop(el);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const q = inp.value.trim();
      if (soCodigo(q) && digits(q).length === 7 || /[,;]/.test(q)) { if (addCodigos(el, q)) { inp.value = ""; pintaPop(el); } return; }
      const l = lista[el._ativo || 0];
      if (l) { alterna(el, l.c); pintaPop(el); }
    } else if (e.key === "Escape") {
      if (!el.querySelector(".cnp-pop").classList.contains("hidden")) { e.preventDefault(); fechaPop(el); }
    } else if (e.key === "Backspace" && !inp.value && (el._codes || []).length) {
      el._codes = el._codes.slice(0, -1);
      mudou(el);
    }
  }
  function cnaePickInit(root) {
    (root || document).querySelectorAll(".cnp").forEach((el) => {
      if (el._cnp) return;
      el._cnp = true;
      el._codes = (el.dataset.default || "").split(",").filter(Boolean);
      const inp = el.querySelector(".cnp-in"), pop = el.querySelector(".cnp-pop");
      pintaChips(el);
      let t = null;
      inp.addEventListener("input", () => { el._ativo = 0; clearTimeout(t); t = setTimeout(() => abrePop(el), 70); });
      inp.addEventListener("focus", () => abrePop(el));
      inp.addEventListener("keydown", (e) => tecla(el, e));
      inp.addEventListener("paste", (e) => {
        const txt = (e.clipboardData || window.clipboardData).getData("text") || "";
        if (/\d{4}/.test(txt) && /[,;\n]/.test(txt.trim())) { e.preventDefault(); addCodigos(el, txt); }
      });
      el.querySelector(".cnp-box").addEventListener("click", (e) => {
        const x = e.target.closest("[data-rm]");
        if (x) { el._codes = (el._codes || []).filter((c) => c !== x.dataset.rm); mudou(el); return; }
        inp.focus();
      });
      pop.addEventListener("mousedown", (e) => e.preventDefault());       // não tira o foco do campo
      pop.addEventListener("click", (e) => {
        const ex = e.target.closest("[data-ex]");
        if (ex) { inp.value = ex.dataset.ex; el._ativo = 0; abrePop(el); return; }
        const o = e.target.closest("[data-c]");
        if (o) { alterna(el, o.dataset.c); pintaPop(el); }
      });
    });
    cnaeLoad().then(() => (root || document).querySelectorAll(".cnp").forEach((el) => pintaChips(el)));
    // filtros mudaram (UF, chaves, idade…): atualiza os números dos CNAEs já escolhidos
    if (root && !root._cnpWatch) {
      root._cnpWatch = true;
      let tt = null;
      const atualiza = (e) => {
        if (e.target.closest && e.target.closest(".cnp")) return;
        if (e.type === "click" && !e.target.closest(".scr-regbtn, [data-uf-all], [data-uf-none]")) return;
        clearTimeout(tt);
        tt = setTimeout(() => {
          const el = root.querySelector(".cnp-prin");
          if (el && (el._codes || []).length) contagens().then(() => pintaChips(el, false));
        }, 500);
      };
      root.addEventListener("change", atualiza);
      root.addEventListener("input", atualiza);
      root.addEventListener("click", atualiza);
    }
  }
  document.addEventListener("click", (e) => {
    document.querySelectorAll(".cnp").forEach((el) => { if (!el.contains(e.target)) fechaPop(el); });
  });
  window.cnaePickField = cnaePickField;
  window.cnaePickInit = cnaePickInit;
  window.cnaePickValue = (el) => (el._codes || []).slice();

  // =============================================================== Explorador de nichos
  const CRIT = [["alvos", "Mais empresas-alvo"], ["pulv", "Mais pulverizado"], ["cresc", "Empregos crescendo"], ["suc", "Mais sócios com 60+"]];
  const salvo = lsGet("nx_estado") || {};
  const NX = {
    modo: ["nichos", "busca", "lista"].includes(salvo.modo) ? salvo.modo : "busca", nivel: salvo.nivel === "classe" ? "classe" : "subclasse",
    crit: Array.isArray(salvo.crit) && salvo.crit.length ? salvo.crit.filter((c) => CRIT.some(([k]) => k === c)) : CRIT.map(([k]) => k),
    sec: salvo.sec || "", min: Number.isFinite(salvo.min) ? salvo.min : 20, ufs: Array.isArray(salvo.ufs) ? salvo.ufs : null,
    q: "", data: null, sort: { k: "nota", d: -1 }, mostra: 60, aberto: "", poll: null, req: 0, montado: false, filtrados: [],
  };
  const guarda = () => lsSet("nx_estado", { modo: NX.modo, nivel: NX.nivel, crit: NX.crit, sec: NX.sec, min: NX.min, ufs: NX.ufs });

  function ufsDaBusca() {
    const box = document.querySelector('.scr-ufs[data-fid="ufs"]');
    return box ? Array.from(box.querySelectorAll("input:checked")).map((i) => i.value) : [];
  }
  const painelAtivo = () => { const p = document.getElementById("tab-screening"); return !!(p && p.classList.contains("active")); };
  function setModo(m, montar = true) {
    NX.modo = m === "busca" || m === "lista" ? m : "nichos";
    // "Buscar empresas" (topo) cobre tanto a busca quanto o Explorador (sub-aba dentro dele)
    document.querySelectorAll(".scr-modo-b").forEach((b) => {
      const on = b.dataset.modo === NX.modo || (b.dataset.modo === "busca" && NX.modo === "nichos");
      b.classList.toggle("on", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    const sub = document.getElementById("scrSub");
    if (sub) {
      const naBusca = NX.modo === "busca" || NX.modo === "nichos";
      sub.classList.toggle("hidden", !naBusca);
      sub.querySelectorAll(".scr-sub-b").forEach((x) => {
        const on = x.dataset.sub === NX.modo;
        x.classList.toggle("on", on);
        x.setAttribute("aria-selected", on ? "true" : "false");
      });
    }
    const v = document.getElementById("nxView"), b = document.getElementById("scrBusca");
    if (v) v.classList.toggle("hidden", NX.modo !== "nichos");
    if (b) b.classList.toggle("hidden", NX.modo !== "busca");
    const l = document.getElementById("plView");
    if (l) l.classList.toggle("hidden", NX.modo !== "lista");
    if (NX.modo === "nichos" && montar && painelAtivo()) monta();
    if (NX.modo === "lista" && montar && painelAtivo() && window.plAbrir) window.plAbrir();
    guarda();
  }
  window.nxAbrir = () => { if (NX.modo === "nichos") monta(); else if (NX.modo === "lista" && window.plAbrir) window.plAbrir(); };
  window.prospModo = (m) => setModo(m);

  function monta() {
    const v = document.getElementById("nxView"), aba = document.getElementById("tab-screening");
    if (!v || (aba && aba.classList.contains("sfw-bloq"))) return;      // na web a aba é só no app: não chama o servidor
    if (!NX.montado) {
      NX.montado = true;
      if (!NX.ufs) NX.ufs = ufsDaBusca();
      const regioes = (typeof SCR_REGIOES !== "undefined" ? SCR_REGIOES : []).map(([reg, lista]) =>
        `<div class="scr-reg"><button type="button" class="scr-regbtn" data-reg="${reg}">${reg}</button><div class="scr-chips">`
        + lista.map((u) => `<label class="scr-chip"><input type="checkbox" value="${u}" ${NX.ufs.includes(u) ? "checked" : ""}/>${u}</label>`).join("")
        + `</div></div>`).join("");
      v.innerHTML = `<div class="nx-card">
        <div class="nx-sec"><div class="nx-lbl">Onde <span id="nxUfN"></span> · <button type="button" class="lic-link" data-nx-uf="todas">todas</button> · <button type="button" class="lic-link" data-nx-uf="limpar">Brasil inteiro</button></div>
          <div class="scr-ufs nx-ufs">${regioes}</div></div>
        <div class="nx-sec nx-row">
          <label class="nx-f nx-fq"><span class="nx-lbl">Buscar setor</span><span class="nx-q">${icon("search", 15)}<input id="nxQ" type="search" placeholder="Ex.: laboratório, escola, software" autocomplete="off" spellcheck="false" /></span></label>
          <label class="nx-f"><span class="nx-lbl">Grande setor</span><select id="nxSec"><option value="">Todos</option></select></label>
          <div class="nx-f"><span class="nx-lbl">Detalhe</span><div class="nx-seg" role="group" aria-label="Nível da CNAE">
            <button type="button" data-nivel="subclasse">Subclasse</button><button type="button" data-nivel="classe">Classe</button></div></div>
          <label class="nx-f nx-fmin"><span class="nx-lbl">Mínimo de empresas-alvo</span><input id="nxMin" type="number" min="0" step="5" /></label>
        </div>
        <div class="nx-sec nx-crit"><span class="nx-lbl">A nota considera</span>
          ${CRIT.map(([k, t]) => `<label class="nx-cb"><input type="checkbox" value="${k}" ${NX.crit.includes(k) ? "checked" : ""}/><span>${t}</span></label>`).join("")}
          <button type="button" class="lic-link nx-como-b" aria-expanded="false">Como a nota é calculada</button>
          <div class="nx-como hidden">A nota compara os setores entre si, no recorte escolhido. Para cada critério ligado, o setor recebe a posição dele entre todos (0 = o pior, 100 = o melhor), e a nota é a média dessas posições. Assim, 80 quer dizer “melhor que cerca de 80% dos setores nesses critérios”.
            <ul><li><b>Empresas-alvo:</b> estabelecimentos de Ltda e S.A. com 20 a 249 empregados (RAIS).</li>
            <li><b>Pulverização:</b> vale o mais forte de dois sinais. Concentrado quando 40% ou mais dos empregos estão em estabelecimentos com 250+ (RAIS), ou quando as 10 maiores redes têm 15% ou mais das unidades ativas (Receita).</li>
            <li><b>Crescimento:</b> variação dos empregos de Ltda e S.A. contra o ano anterior (RAIS).</li>
            <li><b>Sócios com 60+:</b> parte das matrizes ativas fora do Simples com sócio de 61 anos ou mais (Receita): o ângulo de sucessão.</li></ul>
            Setores com poucas empresas-alvo ficam sem nota. Nenhum número é estimado: cada um vem da base indicada.</div>
        </div></div>
        <div id="nxStatus" class="nx-status hidden" role="status"></div>
        <div id="nxTabela" class="nx-tbl"></div>
        <div class="nx-foot"><small id="nxFonte"></small>
          <div class="nx-foot-b"><button type="button" id="nxXls" class="cta small">${icon("download", 14)} Baixar Excel</button></div></div>`;
      v.querySelector("#nxMin").value = NX.min;
      ligaControles(v);
      pintaControles();
    }
    if (!NX.data) busca();
  }

  function pintaControles() {
    const v = document.getElementById("nxView");
    if (!v) return;
    const box = v.querySelector(".nx-ufs"), all = box.querySelectorAll("input"), on = box.querySelectorAll("input:checked");
    v.querySelector("#nxUfN").textContent = !on.length || on.length === all.length ? "Brasil inteiro" : `${on.length} UF${on.length > 1 ? "s" : ""}`;
    box.querySelectorAll(".scr-reg").forEach((r) => {
      const ins = r.querySelectorAll("input"), ck = r.querySelectorAll("input:checked");
      r.querySelector(".scr-regbtn").classList.toggle("on", ins.length > 0 && ck.length === ins.length);
      r.querySelector(".scr-regbtn").classList.toggle("part", ck.length > 0 && ck.length < ins.length);
    });
    v.querySelectorAll("[data-nivel]").forEach((b) => b.classList.toggle("on", b.dataset.nivel === NX.nivel));
  }

  function ligaControles(v) {
    let tUf = null;
    const ufMudou = () => {
      NX.ufs = Array.from(v.querySelectorAll(".nx-ufs input:checked")).map((i) => i.value);
      pintaControles();
      guarda();
      clearTimeout(tUf);
      tUf = setTimeout(busca, 350);
    };
    v.addEventListener("click", (e) => {
      const reg = e.target.closest(".scr-regbtn");
      if (reg) {                                  // trata aqui para não mexer nas UFs da busca de empresas
        e.stopPropagation();
        const ins = reg.closest(".scr-reg").querySelectorAll("input"), todas = Array.from(ins).every((i) => i.checked);
        ins.forEach((i) => (i.checked = !todas));
        ufMudou();
        return;
      }
      const u = e.target.closest("[data-nx-uf]");
      if (u) { v.querySelectorAll(".nx-ufs input").forEach((i) => (i.checked = u.dataset.nxUf === "todas")); ufMudou(); return; }
      const nv = e.target.closest("[data-nivel]");
      if (nv && nv.dataset.nivel !== NX.nivel) { NX.nivel = nv.dataset.nivel; NX.aberto = ""; NX.mostra = 60; pintaControles(); guarda(); busca(); return; }
      const como = e.target.closest(".nx-como-b");
      if (como) {
        const box = v.querySelector(".nx-como"), abre = box.classList.contains("hidden");
        box.classList.toggle("hidden", !abre);
        como.setAttribute("aria-expanded", abre ? "true" : "false");
        return;
      }
      const th = e.target.closest("[data-sort]");
      if (th) {
        const k = th.dataset.sort;
        NX.sort = NX.sort.k === k ? { k, d: -NX.sort.d } : { k, d: k === "nome" || k === "conc" ? 1 : -1 };
        pinta();
        return;
      }
      const bus = e.target.closest("[data-nx-buscar]");
      if (bus) { e.stopPropagation(); paraBusca(bus.dataset.nxBuscar, false); return; }
      const add = e.target.closest("[data-nx-add]");
      if (add) { e.stopPropagation(); paraBusca(add.dataset.nxAdd, true); return; }
      const mais = e.target.closest("[data-nx-mais]");
      if (mais) { NX.mostra += 60; pinta(); return; }
      const menos = e.target.closest("[data-nx-min0]");
      if (menos) { NX.min = 0; v.querySelector("#nxMin").value = 0; guarda(); pinta(); return; }
      const tr = e.target.closest("tr.nx-r");
      if (tr) { NX.aberto = NX.aberto === tr.dataset.c ? "" : tr.dataset.c; pinta(); }
    });
    v.addEventListener("keydown", (e) => {
      const tr = e.target.closest && e.target.closest("tr.nx-r");
      if (tr && (e.key === "Enter" || e.key === " ") && e.target === tr) {
        e.preventDefault();
        NX.aberto = NX.aberto === tr.dataset.c ? "" : tr.dataset.c;
        pinta();
        const de = document.querySelector(`#nxTabela tr.nx-r[data-c="${tr.dataset.c}"]`);
        if (de) de.focus();
      }
    });
    v.querySelector(".nx-ufs").addEventListener("change", ufMudou);
    let tq = null;
    v.querySelector("#nxQ").addEventListener("input", (e) => {
      clearTimeout(tq);
      tq = setTimeout(() => { NX.q = e.target.value.trim(); NX.mostra = 60; cnaeLoad().then(pinta); }, 120);
    });
    v.querySelector("#nxSec").addEventListener("change", (e) => { NX.sec = e.target.value; NX.mostra = 60; guarda(); pinta(); });
    v.querySelector("#nxMin").addEventListener("input", (e) => { NX.min = Math.max(0, parseInt(e.target.value || "0", 10) || 0); NX.mostra = 60; guarda(); pinta(); });
    v.querySelector(".nx-crit").addEventListener("change", (e) => {
      if (!e.target.matches(".nx-cb input")) return;
      const marcados = Array.from(v.querySelectorAll(".nx-cb input:checked")).map((i) => i.value);
      if (!marcados.length) { e.target.checked = true; return; }        // pelo menos um critério
      NX.crit = marcados;
      guarda();
      pinta();
    });
    v.querySelector("#nxXls").addEventListener("click", baixaExcel);
  }

  async function busca() {
    const meu = ++NX.req;
    clearTimeout(NX.poll);
    estado(NX.data ? "" : "carregando");
    try {
      const r = await fetch("/api/nichos", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ufs: NX.ufs || [], nivel: NX.nivel }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || d.error || "Falha ao montar o ranking.");
      if (meu !== NX.req) return;
      NX.data = d;
      pintaSecoes();
      pinta();
      if (d.rfb && d.rfb.estado === "calculando") NX.poll = setTimeout(busca, 2500);
    } catch (e) {
      if (meu === NX.req) estado("erro", e.message);
    }
  }

  function pintaSecoes() {
    const sel = document.getElementById("nxSec"), d = NX.data;
    if (!sel || !d) return;
    const presentes = new Set(d.linhas.map((l) => l.secao));
    sel.innerHTML = `<option value="">Todos</option>` + Object.entries(d.secoes || {}).filter(([k]) => presentes.has(k))
      .map(([k, t]) => `<option value="${k}">${escH(t)}</option>`).join("");
    if (NX.sec && !presentes.has(NX.sec)) NX.sec = "";
    sel.value = NX.sec;
  }

  function estado(tipo, msg) {
    const s = document.getElementById("nxStatus"), d = NX.data;
    if (!s) return;
    let html = "";
    if (tipo === "carregando") html = `<span class="radar"></span>Montando o ranking de setores…`;
    else if (tipo === "erro") html = `${icon("alert", 15)} ${escH(msg || "Falha ao montar o ranking.")}`;
    else if (d && d.rfb) {
      const rf = d.rfb;
      if (rf.estado === "calculando") html = `<span class="radar"></span>Calculando sócios com 60+ e redes na base da Receita. Só na primeira vez; leva alguns segundos.`;
      else if (rf.estado === "sem_base") html = `${icon("alert", 15)} Sem a base da Receita neste computador, sócios com 60+ e redes ficam sem dado. Use “Baixar base” no topo da aba.`;
      else if (rf.estado === "erro") html = `${icon("alert", 15)} Não foi possível ler a base da Receita${rf.erro ? ": " + escH(rf.erro) : ""}. O ranking usa só a RAIS.`;
      else if (rf.estado === "pronto") {
        const pedidas = (d.ufs && d.ufs.length ? d.ufs : null);
        const fora = pedidas ? pedidas.filter((u) => !(rf.ufs_base || []).includes(u)) : [];
        if (fora.length || (!pedidas && (rf.ufs_base || []).length < 27))
          html = `${icon("alert", 15)} A base da Receita deste computador cobre ${escH((rf.ufs_base || []).join(", "))}. `
            + `Em ${pedidas ? escH(fora.join(", ")) : "outras UFs"}, sócios com 60+ e redes ficam de fora; os números da RAIS valem para todas.`;
      }
    }
    s.innerHTML = html;
    s.classList.toggle("hidden", !html);
  }

  function nota(l) {
    if (!NX.data || l.alvos < NX.data.min_alvos) return null;
    const v = NX.crit.map((k) => l.p[k]).filter((x) => x != null);
    if (!v.length || (NX.crit.length > 1 && v.length < 2)) return null;
    return Math.round((v.reduce((a, b) => a + b, 0) / v.length) * 100);
  }

  function filtra() {
    const d = NX.data;
    if (!d) return [];
    let ls = d.linhas;
    if (NX.sec) ls = ls.filter((l) => l.secao === NX.sec);
    if (NX.min > 0) ls = ls.filter((l) => l.alvos >= NX.min);
    NX.ativ = {};
    if (NX.q) {
      const res = cnaeSearch(NX.q), achou = new Set(res.map((r) => r.it.c));
      res.forEach((r) => {                     // a atividade que explica o acerto quando o nome não tem a palavra
        if (!r.ativ) return;
        if (!NX.ativ[r.it.c]) NX.ativ[r.it.c] = r.ativ;
        if (!NX.ativ[r.it.cl]) NX.ativ[r.it.cl] = r.ativ;
      });
      ls = ls.filter((l) => (d.nivel === "classe" ? (l.subs || []).some((s) => achou.has(s)) || achou.has(l.cnae) : achou.has(l.cnae)));
    }
    ls = ls.map((l) => ({ ...l, n: nota(l) }));
    const { k, d: dir } = NX.sort;
    const val = (l) => (k === "nota" ? l.n : k === "nome" ? l.nome : l[k]);
    ls.sort((a, b) => {
      const va = val(a), vb = val(b);
      if (va == null && vb == null) return b.alvos - a.alvos;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === "string") return va.localeCompare(vb, "pt-BR") * dir;
      return (va - vb) * dir || b.alvos - a.alvos;
    });
    return ls;
  }

  const PV = { Pulverizado: "ok", "Intermediário": "mid", Concentrado: "bad" };
  function cabecalho() {
    const s = NX.sort;
    const th = (k, t, cls = "", title = "") => `<th class="${cls}" scope="col"${s.k === k ? ` aria-sort="${s.d > 0 ? "ascending" : "descending"}"` : ""}>`
      + `<button type="button" data-sort="${k}"${title ? ` title="${escH(title)}"` : ""}>${t}${s.k === k ? `<i>${s.d > 0 ? "▲" : "▼"}</i>` : ""}</button></th>`;
    const ra = NX.data.rais || {};
    return `<thead><tr><th class="nx-pos" scope="col">#</th>${th("nome", "Setor")}${th("nota", "Nota", "nx-c")}`
      + th("alvos", "Empresas-alvo<small>20 a 249 empregados</small>", "nx-num", "Estabelecimentos de Ltda e S.A. com 20 a 249 empregados (RAIS)")
      + th("conc", "Pulverização", "", "O mais forte de dois sinais: empregos em estabelecimentos com 250+ e unidades nas 10 maiores redes")
      + th("var_emp", `Empregos<small>${ra.ano_anterior || "ano anterior"} → ${ra.ano || ""}</small>`, "nx-num")
      + th("salario", "Salário médio", "nx-num", "Remuneração média de dezembro (RAIS)")
      + th("rf_60", "Sócio 60+<small>das matrizes</small>", "nx-num", "Matrizes ativas Ltda e S.A. fora do Simples com sócio de 61 anos ou mais (Receita)")
      + `<th class="nx-act" scope="col"><span class="sr-only">Ação</span></th></tr></thead>`;
  }
  function detalhe(l) {
    const ra = NX.data.rais || {}, fx = l.faixas || [], max = Math.max(...fx, 1);
    const barras = (ra.faixas || []).map((f, i) => `<div class="nx-fx${i >= 3 && i <= 5 ? " alvo" : ""}"><span>${escH(f)}</span>`
      + `<i><em style="width:${Math.max(fx[i] ? 1.5 : 0, (fx[i] / max) * 100)}%"></em></i><b>${nf(fx[i])}</b></div>`).join("");
    const rec = l.rpo ? `<p>Receita por pessoa ocupada no IBGE (${escH(l.rpo_ref)}): <b>${brl(l.rpo)}</b>. Com 20 a 249 empregados, `
      + `uma empresa-alvo fatura algo entre <b>${brl(l.rpo * 20)}</b> e <b>${brl(l.rpo * 249)}</b> por ano (ordem de grandeza).</p>`
      : `<p class="nx-mut">O IBGE não publica receita por pessoa ocupada para esta atividade.</p>`;
    const ufs = (l.ufs_top || []).map(([u, n]) => `<span><b>${u}</b> ${nf(n)}</span>`).join("");
    const subs = NX.data.nivel === "classe" && (l.subs || []).length
      ? `<div class="nx-subs"><h4>Subclasses desta classe</h4>${l.subs.map((s) => `<span>${fmtCode(s)} ${escH((CN.by[s] || {}).n || "")}</span>`).join("")}</div>` : "";
    return `<tr class="nx-det"><td colspan="9"><div class="nx-det-g">
      <div><h4>Estabelecimentos por número de empregados <small>(RAIS ${ra.ano || ""}, Ltda e S.A.)</small></h4>${barras}
        <p class="nx-mut">Em destaque, as faixas das empresas-alvo. Matriz e cada filial contam separado.</p></div>
      <div><h4>Concentração</h4>
        <p><b>${pc(l.conc_emp)}</b> dos empregos estão em estabelecimentos com 250 ou mais empregados.</p>
        <p><b>${pc(l.conc_redes)}</b> das unidades ativas pertencem às 10 maiores redes (mesma raiz de CNPJ).</p>
        <h4>Faturamento de uma empresa-alvo</h4>${rec}
        ${l.rf_60 != null ? `<h4>Sucessão</h4><p><b>${pc(l.rf_60, 0)}</b> das ${nf(l.rf_n)} matrizes ativas fora do Simples têm sócio com 60 anos ou mais.</p>` : ""}
        ${ufs ? `<h4>Estados com mais empresas-alvo</h4><div class="nx-ufs-top">${ufs}</div>` : ""}</div></div>
      ${subs}
      <div class="nx-det-b"><button type="button" class="cta small" data-nx-buscar="${l.cnae}">${icon("search", 14)} Buscar empresas deste nicho</button>
        <button type="button" class="cta small ghost" data-nx-add="${l.cnae}">Adicionar à busca atual</button></div></td></tr>`;
  }
  function pinta() {
    const box = document.getElementById("nxTabela"), d = NX.data;
    if (!box || !d) return;
    estado("");
    const ls = filtra();
    NX.filtrados = ls;
    const maxA = Math.max(...ls.map((l) => l.alvos), 1);
    if (!ls.length) {
      box.innerHTML = `<div class="nx-vazio">Nenhum setor com esses filtros.${NX.min > 0 ? ` <button type="button" class="lic-link" data-nx-min0>Mostrar setores com menos de ${nf(NX.min)} empresas-alvo</button>` : ""}</div>`;
    } else {
      const linhas = ls.slice(0, NX.mostra).map((l, i) => {
        const tier = l.n == null ? "" : l.n >= 70 ? "a" : l.n >= 45 ? "b" : "c";
        const v = l.var_emp, sec = (d.secoes || {})[l.secao] || "";
        const pvTitle = `Empregos em estabelecimentos com 250+: ${pc(l.conc_emp)} · Unidades nas 10 maiores redes: ${pc(l.conc_redes)}`;
        const aberto = NX.aberto === l.cnae;
        return `<tr class="nx-r${aberto ? " open" : ""}" data-c="${l.cnae}" tabindex="0" aria-expanded="${aberto}">
          <td class="nx-pos">${i + 1}</td>
          <td class="nx-set"><b>${marca(l.nome, NX.q)}</b><small>${fmtCode(l.cnae)}${sec ? " · " + escH(sec) : ""}</small>${NX.q && NX.ativ[l.cnae] ? `<small class="nx-inc">inclui: ${marca(NX.ativ[l.cnae], NX.q)}</small>` : ""}</td>
          <td class="nx-c">${l.n == null ? `<span class="nx-nd" title="Poucas empresas-alvo para comparar">—</span>` : `<span class="nx-score s${tier}">${l.n}</span>`}</td>
          <td class="nx-num"><b>${nf(l.alvos)}</b><i class="nx-bar"><em style="width:${(l.alvos / maxA) * 100}%"></em></i></td>
          <td>${l.pulv ? `<span class="nx-pv ${PV[l.pulv]}" title="${escH(pvTitle)}">${l.pulv}</span>` : `<span class="nx-nd">—</span>`}</td>
          <td class="nx-num ${v == null ? "" : v > 0 ? "up" : v < 0 ? "down" : ""}">${v == null ? "—" : (v > 0 ? "+" : "") + pc(v)}</td>
          <td class="nx-num">${l.salario ? "R$ " + nf(Math.round(l.salario)) : "—"}</td>
          <td class="nx-num">${l.rf_60 != null ? `<b>${pc(l.rf_60, 0)}</b><small>de ${nf(l.rf_n)}</small>` : "—"}</td>
          <td class="nx-act"><button type="button" class="nx-go" data-nx-buscar="${l.cnae}" title="Buscar empresas deste nicho">Buscar ${icon("arrowRight", 13)}</button></td></tr>`
          + (aberto ? detalhe(l) : "");
      }).join("");
      box.innerHTML = `<div class="nx-cont"><table class="nx-t">${cabecalho()}<tbody>${linhas}</tbody></table></div>`
        + `<div class="nx-pag">${nf(Math.min(NX.mostra, ls.length))} de ${nf(ls.length)} setores`
        + (ls.length > NX.mostra ? ` · <button type="button" class="lic-link" data-nx-mais>mostrar mais</button>` : "") + `</div>`;
    }
    const ra = d.rais || {}, rf = d.rfb || {};
    const f = document.getElementById("nxFonte");
    if (f) f.textContent = `Fontes: ${ra.fonte || "RAIS"}, só Ltda e S.A.; `
      + (rf.estado === "pronto" ? `Receita Federal, Dados Abertos do CNPJ (${rf.base}); ` : "")
      + `IBGE, receita por pessoa ocupada e atividades da CNAE. A RAIS conta estabelecimentos (matriz e filiais separado) e não identifica empresas.`;
  }

  async function baixaExcel(e) {
    const b = e.currentTarget;
    if (!NX.data || b.disabled) return;
    b.disabled = true;
    const txt = b.innerHTML;
    b.innerHTML = `<span class="radar"></span> Gerando…`;
    try {
      const r = await fetch("/api/nichos/excel", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ufs: NX.ufs || [], nivel: NX.nivel, criterios: NX.crit, codigos: (NX.filtrados || []).map((l) => l.cnae) }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || d.error || "Falha ao gerar o Excel.");
      if (typeof saveDownload === "function") saveDownload(d.output, b);
      else window.location.href = "/download/" + encodeURIComponent(d.output);
    } catch (err) {
      if (typeof toast === "function") toast(err.message, "err");
    } finally {
      b.disabled = false;
      b.innerHTML = txt;
    }
  }

  function paraBusca(c, somar) {
    const l = (NX.data && NX.data.linhas.find((x) => x.cnae === c)) || {};
    setModo("busca");
    const alt = document.getElementById("scrAlt");      // a busca por CNAE fica recolhida: abre
    if (alt) alt.open = true;
    if (!somar) {                                   // leva junto as UFs do explorador
      const box = document.querySelector('.scr-ufs[data-fid="ufs"]');
      if (box) {
        const set = new Set(NX.ufs || []);
        box.querySelectorAll("input").forEach((i) => (i.checked = set.size ? set.has(i.value) : true));
        if (typeof scrSyncUfs === "function") scrSyncUfs();
      }
    }
    const el = document.querySelector('.cnp[data-fid="cnae_in"]');
    if (el) {
      el._codes = somar ? [...new Set([...(el._codes || []), c])] : [c];
      mudou(el);
      const sec = el.closest(".scr-sec") || el;
      sec.scrollIntoView({ behavior: "smooth", block: "start" });
      sec.classList.remove("nx-flash");
      void sec.offsetWidth;
      sec.classList.add("nx-flash");
    }
    if (typeof toast === "function") toast(`${fmtCode(c)} ${l.nome || ""} ${somar ? "entrou" : "está"} na busca. Ajuste os filtros e clique em Filtrar empresas.`, "ok");
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest(".scr-modo-b");
    if (b) { setModo(b.dataset.modo); return; }
    const s = e.target.closest(".scr-sub-b");
    if (s) setModo(s.dataset.sub);
  });
  function inicia() {
    if (!document.getElementById("nxView")) return;
    setModo(NX.modo, false);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", inicia); else inicia();
})();
