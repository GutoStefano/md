"use strict";
/* Autocomplete de setor: nichos curados + os 4 níveis da CNAE (IBGE), com as atividades que cada uma
   compreende (gerado por scripts/gerar_setores.py), tudo local.
   Usado no Estudo Setorial (#sectorInput) e no campo de setor dos Investidas PE
   (window.attachSectorSuggest(input, { plain: true, onPick })). */
(function () {
  let DATA = null, loading = null;
  const MAX = 12;
  const STOP = new Set(["de", "da", "do", "das", "dos", "e", "em", "a", "o", "as", "os", "no", "na", "nos", "nas", "para", "com", "ou", "por", "um", "uma"]);
  const norm = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // níveis da CNAE (IBGE): setor = divisão, subsetor = grupo, atividade = classe, atividade detalhada = subclasse
  const NIVEL = { d: "Setor", g: "Subsetor", c: "Atividade", s: "Atividade detalhada" };
  const fmtCod = (c) => c.length === 7 ? `${c.slice(0, 4)}-${c[4]}/${c.slice(5)}` : c.length === 5 ? `${c.slice(0, 4)}-${c[4]}` : c;

  function load() {
    if (loading) return loading;
    loading = Promise.all([
      fetch("/static/data/setores_nicho.json").then((r) => r.json()).catch(() => []),
      fetch("/static/data/setores_cnae.json").then((r) => r.json()).catch(() => ({})),
    ]).then(([nicho, cnae]) => {
      const div = cnae.div || {};
      DATA = [
        ...nicho.map((n) => ({ text: n, nn: norm(n), kws: null, grp: "Nicho sugerido", tip: "", fill: n, boost: 2 })),
        ...(cnae.itens || []).map(([n, nv, cod, kws]) => ({
          text: n, nn: norm(n), kws: kws && kws.length ? kws : null, kwn: kws && kws.length ? norm(kws.join(" | ")) : "",
          grp: `${NIVEL[nv] || "Atividade"} · CNAE ${fmtCod(cod)}`, tip: div[cod.slice(0, 2)] || "",
          fill: n + " no Brasil", boost: 0 })),
      ];
    });
    return loading;
  }

  // termos que não estão no nome: a primeira descrição do IBGE que tem todos eles (mostra por que a sugestão apareceu)
  function hint(it, faltam) {
    if (!faltam.length || !it.kws) return "";
    for (const k of it.kws) { const n = norm(k); if (faltam.every((t) => n.indexOf(t) >= 0)) return k; }
    for (const k of it.kws) { const n = norm(k); if (n.indexOf(faltam[0]) >= 0) return k; }
    return "";
  }

  function search(q) {
    const terms = norm(q).split(/\s+/).filter((t) => !STOP.has(t) && (t.length > 1 || /\d/.test(t)));
    if (!terms.length) return [];
    const out = [];
    for (const it of DATA) {
      let score = 0, ok = true; const faltam = [];
      for (const t of terms) {
        const i = it.nn.indexOf(t);
        if (i === 0) score += 6;
        else if (i > 0 && it.nn[i - 1] === " ") score += 4;
        else if (i > 0) score += 2;
        else if (it.kwn && it.kwn.indexOf(t) >= 0) { score += 1; faltam.push(t); }
        else { ok = false; break; }
      }
      if (ok) out.push({ it, faltam, score: score + it.boost - it.nn.length / 400 });
    }
    out.sort((a, b) => b.score - a.score);
    return out.slice(0, MAX).map((o) => ({ ...o.it, why: hint(o.it, o.faltam) }));
  }

  function hl(text, q) {
    const terms = norm(q).split(/\s+/).filter((t) => !STOP.has(t) && t.length > 1);
    const n = norm(text); const mark = new Array(text.length).fill(false);
    terms.forEach((t) => { let i = n.indexOf(t); while (i >= 0) { for (let k = i; k < i + t.length; k++) mark[k] = true; i = n.indexOf(t, i + t.length); } });
    let h = "", open = false;
    for (let i = 0; i < text.length; i++) {
      if (mark[i] && !open) { h += "<mark>"; open = true; }
      if (!mark[i] && open) { h += "</mark>"; open = false; }
      h += esc(text[i]);
    }
    return h + (open ? "</mark>" : "");
  }

  // opts.plain: preenche só o nome do setor (sem "no Brasil"); opts.onPick(valor): recebe a escolha
  function attach(input, opts = {}) {
    if (!input || input.dataset.sgOn) return;
    input.dataset.sgOn = "1";
    const host = input.closest("label") || input.parentElement;
    host.classList.add("sg-host");
    const box = document.createElement("div");
    box.className = "sg-box"; box.hidden = true; box.setAttribute("role", "listbox");
    host.appendChild(box);
    let active = -1, shown = [], justPicked = false;
    const show = (it) => (opts.plain ? it.text.replace(/\s+no Brasil$/i, "") : it.text);

    function close() { box.hidden = true; active = -1; }
    function paint() {
      box.querySelectorAll(".sg-item").forEach((e, i) => e.classList.toggle("on", i === active));
      const el = box.querySelector(".sg-item.on"); if (el) el.scrollIntoView({ block: "nearest" });
    }
    function pick(i) {
      const it = shown[i]; if (!it) return;
      const val = opts.plain ? show(it) : it.fill;
      close();
      if (opts.onPick) { input.value = ""; opts.onPick(val); input.focus(); return; }
      input.value = val;
      justPicked = true;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.focus();
    }
    async function update() {
      if (justPicked) { justPicked = false; close(); return; }
      const q = input.value.trim();
      if (q.length < 2) { close(); return; }
      await load();
      shown = search(q);
      if (!shown.length) { close(); return; }
      box.innerHTML = shown.map((it, i) =>
        `<div class="sg-item" role="option" data-i="${i}"${it.tip ? ` title="${esc(it.tip)}"` : ""}><span class="sg-m"><span class="sg-t">${hl(show(it), q)}</span>` +
        (it.why ? `<span class="sg-w">inclui: ${hl(it.why, q)}</span>` : "") + `</span><span class="sg-g">${esc(it.grp)}</span></div>`).join("");
      active = -1; box.hidden = false;
    }

    input.addEventListener("input", update);
    input.addEventListener("focus", () => { if (input.value.trim().length >= 2) update(); });
    input.addEventListener("keydown", (e) => {
      if (box.hidden) return;
      if (e.key === "ArrowDown") { e.preventDefault(); e.stopImmediatePropagation(); active = (active + 1) % shown.length; paint(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); e.stopImmediatePropagation(); active = (active - 1 + shown.length) % shown.length; paint(); }
      else if (e.key === "Enter" && active >= 0) { e.preventDefault(); e.stopImmediatePropagation(); pick(active); }
      else if (e.key === "Escape") { close(); }
      else if (e.key === "Tab") { close(); }
    });
    box.addEventListener("mousedown", (e) => {
      const el = e.target.closest(".sg-item"); if (!el) return;
      e.preventDefault(); pick(+el.dataset.i);
    });
    box.addEventListener("mousemove", (e) => {
      const el = e.target.closest(".sg-item"); if (el && +el.dataset.i !== active) { active = +el.dataset.i; paint(); }
    });
    document.addEventListener("click", (e) => { if (!host.contains(e.target)) close(); });
    input.addEventListener("blur", () => setTimeout(close, 120));
  }

  window.attachSectorSuggest = attach;
  attach(document.getElementById("sectorInput"));
})();
