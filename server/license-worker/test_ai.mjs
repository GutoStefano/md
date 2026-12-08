// Teste local do gateway de IA (sem rede, sem chave real): node test_ai.mjs
// KV em memória, chave de assinatura gerada na hora e o provedor de IA simulado (fetch falso).
import assert from "node:assert/strict";
import worker from "./worker.js";

const store = new Map(), meta = new Map();
const KV = {
  async get(k) { return store.has(k) ? store.get(k) : null; },
  async put(k, v, o) { store.set(k, String(v)); if (o && o.metadata) meta.set(k, o.metadata); else meta.delete(k); },
  async delete(k) { store.delete(k); meta.delete(k); },
  async list({ prefix = "" } = {}) { return { keys: [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name, metadata: meta.get(name) })), list_complete: true }; },
};
const kp = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const pk = Buffer.from(await crypto.subtle.exportKey("pkcs8", kp.privateKey)).toString("base64");
const env = { LICENSES: KV, SIGNING_KEY: pk, ADMIN_TOKEN: "adm", AI_PROVIDER_KEY: "chave-do-servidor" };

// provedor simulado: guarda o que recebeu e responde em SSE com uso fixo
const upstream = [];
let upstreamStatus = 200, upstreamMsg = "";
const searched = [];
const upstreamOnce = [];
const govCalls = [];
let govStatus = 200;          // respostas especiais, uma por chamada (na ordem)
const sseEv = (o) => "event: " + o.type + "\ndata: " + JSON.stringify(o) + "\n\n";
/** SSE entregue em pedaços pequenos (como na rede), opcionalmente avisando quando o app cancela. */
function chunked(text, size, onCancel) {
  const bytes = new TextEncoder().encode(text);
  let i = 0;
  return new ReadableStream({
    pull(c) { if (i >= bytes.length) { c.close(); return; } c.enqueue(bytes.slice(i, i + size)); i += size; },
    cancel() { onCancel && onCancel(); },
  });
}
globalThis.fetch = async (url, init) => {
  if (String(url).startsWith("https://serpapi.com/account.json")) {
    return new Response(JSON.stringify({ api_key: "serp-do-servidor", account_email: "dono@empresa.com", plan_name: "Free Plan",
      searches_per_month: 250, this_month_usage: 210, plan_searches_left: 40, extra_credits: 0, total_searches_left: 40,
      last_hour_searches: 2, account_rate_limit_per_hour: 50 }), { status: 200 });
  }
  if (String(url).startsWith("https://api.portaldatransparencia.gov.br/")) {
    govCalls.push({ url: String(url), headers: init.headers });
    if (govStatus !== 200) return new Response("{}", { status: govStatus });
    return new Response(JSON.stringify([{ tipoSancao: { descricaoResumida: "Suspensão" }, pessoa: { nome: "EMPRESA X" } }]), { status: 200 });
  }
  if (String(url).startsWith("https://serpapi.com/")) {
    searched.push(String(url));
    return new Response(JSON.stringify({ organic_results: [
      { title: "Mercado de laboratórios", link: "https://exemplo.com/a", snippet: "cresce 8%" },
      { title: "Sem link" }] }), { status: 200 });
  }
  upstream.push({ url, headers: init.headers, body: JSON.parse(init.body) });
  if (upstreamOnce.length) return upstreamOnce.shift()();
  if (upstreamStatus !== 200) return new Response(JSON.stringify({ type: "error", error: { type: upstreamStatus === 400 ? "invalid_request_error" : "overloaded_error", message: upstreamMsg || "Overloaded (provider name here)" } }), { status: upstreamStatus });
  const ev = (o) => "event: " + o.type + "\ndata: " + JSON.stringify(o) + "\n\n";
  const sse = ev({ type: "message_start", message: { model: "x", usage: { input_tokens: 1000, cache_creation_input_tokens: 0, cache_read_input_tokens: 0, output_tokens: 1 } } })
    + ev({ type: "content_block_delta", index: 0, delta: { type: "text_delta", text: "oi" } })
    + ev({ type: "message_delta", delta: { stop_reason: "end_turn" }, usage: { output_tokens: 500, server_tool_use: { web_search_requests: 2 } } })
    + ev({ type: "message_stop" });
  return new Response(sse, { status: 200, headers: { "content-type": "text/event-stream" } });
};

const waits = [];
const ctx = { waitUntil: (p) => waits.push(p) };
async function call(path, body, headers = {}) {
  // como o app atual, os testes avisam que nada mais roda no computador; os da trava passam livre: false (app antigo)
  if (path === "/v1/ai/start" && !("livre" in body)) body = { ...body, livre: true };
  const r = await worker.fetch(new Request("https://api.test" + path, { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body) }), env, ctx);
  const txt = await r.text();
  await Promise.all(waits.splice(0));
  let data; try { data = JSON.parse(txt); } catch { data = txt; }
  return { status: r.status, data };
}
async function admin(path, method = "GET", body) {
  const r = await worker.fetch(new Request("https://api.test/admin/api/" + path, { method, headers: { Authorization: "Bearer adm", "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), env, ctx);
  return { status: r.status, data: await r.json() };
}
const until = new Date(Date.now() + 20 * 86400000).toISOString().slice(0, 10);
async function mkLic(key, extra = {}) {
  store.set("lic:" + key, JSON.stringify({ key, kind: "paid", customer: "Cliente " + key, plan: "Individual", status: "active", paid_until: until, seats: 1,
    machines: [{ id: "pc1" }], history: [], ...extra }));
}
let ok = 0;
const t = async (nome, fn) => { await fn(); ok++; console.log("ok -", nome); };

await mkLic("SFA-AAAA-AAAA-AAAA-AAAA");
const L = { key: "SFA-AAAA-AAAA-AAAA-AAAA", machine: "pc1" };

await t("oferta: Individual R$ 690 (anual R$ 600/mês, 35) e Equipe R$ 2.490 (anual R$ 2.190/mês, 4 computadores, 115)", async () => {
  const r = await worker.fetch(new Request("https://api.test/v1/offer"), env, ctx);
  const o = await r.json(), [ind, eq] = o.plans;
  assert.equal(ind.founder_price, 690); assert.equal(ind.annual_price, 600); assert.equal(ind.analyses, 35);
  assert.equal(eq.founder_price, 2490); assert.equal(eq.annual_price, 2190); assert.equal(eq.seats, 4); assert.equal(eq.analyses, 115);
  assert.equal(o.annual_label, "economize até 13%");
});

let token;
await t("start reserva 1 análise e não revela a chave do servidor", async () => {
  const r = await call("/v1/ai/start", { ...L, kind: "analise" });
  assert.equal(r.status, 200); token = r.data.token;
  assert.match(token, /^sfa_[0-9a-f]{48}$/);
  assert.equal(r.data.used, 1); assert.equal(r.data.limit, 35);
  assert.ok(!JSON.stringify(r.data).includes("chave-do-servidor"));
});

await t("proxy: troca modelo, limita tokens e buscas, usa a chave do servidor e mede o custo", async () => {
  const r = await call("/v1/ai/v1/messages", { model: "qualquer", max_tokens: 999999, stream: true, speed: "fast",
    tools: [{ type: "web_search_20250305", name: "web_search", max_uses: 99 }], messages: [{ role: "user", content: "x" }] }, { "x-api-key": token });
  assert.equal(r.status, 200);
  const sent = upstream.at(-1);
  assert.equal(sent.headers["x-api-key"], "chave-do-servidor");
  assert.equal(sent.body.model, "claude-opus-5-5");
  assert.equal(sent.body.max_tokens, 64000);
  assert.equal(sent.body.tools[0].max_uses, 8);
  assert.equal(sent.body.speed, undefined);
  const job = JSON.parse(store.get("aij:" + token));
  // 1000 entrada x US$4 + 500 saída x US$20 (por milhão) + 2 buscas x US$0,01
  assert.ok(Math.abs(job.usd - (1000 * 4 + 500 * 20) / 1e6 - 0.02) < 1e-9, "custo " + job.usd);
  assert.equal(job.calls_ok, 1);
});

await t("modelo reserva só quando o app pede sfa-fallback", async () => {
  await call("/v1/ai/v1/messages", { model: "sfa-fallback", max_tokens: 10, stream: true, messages: [] }, { "x-api-key": token });
  assert.equal(upstream.at(-1).body.model, "claude-opus-4-8");
});

await t("end ok conta a análise na licença e devolve o token da licença", async () => {
  const r = await call("/v1/ai/end", { token, ok: true });
  assert.equal(r.status, 200); assert.equal(r.data.used, 1); assert.ok(r.data.license_token);
  const lic = JSON.parse(store.get("lic:" + L.key));
  assert.equal(lic.uses, 1); assert.equal(lic.uses_kind.analise, 1);
});

await t("token encerrado não chama mais a IA", async () => {
  const n = upstream.length;
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, messages: [] }, { "x-api-key": token });
  assert.equal(r.status, 401); assert.equal(upstream.length, n);
});

await t("falha antes de a IA responder devolve a análise", async () => {
  const s = await call("/v1/ai/start", { ...L, kind: "analise" });
  assert.equal(s.data.used, 2);
  const e = await call("/v1/ai/end", { token: s.data.token, ok: false });
  assert.equal(e.data.used, 1);
});

await t("cancelar depois de a IA responder conta a análise (sem devolução)", async () => {
  await mkLic("SFA-DDDD-DDDD-DDDD-DDDD", { machines: [{ id: "d1" }] });
  const D = { key: "SFA-DDDD-DDDD-DDDD-DDDD", machine: "d1" };
  const s = await call("/v1/ai/start", { ...D, kind: "analise" });
  const before = s.data.used;
  await call("/v1/ai/v1/messages", { max_tokens: 10, messages: [] }, { "x-api-key": s.data.token });
  const e = await call("/v1/ai/end", { token: s.data.token, ok: false });
  assert.equal(e.data.used, before, "a IA já tinha respondido: não devolve");
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, messages: [] }, { "x-api-key": s.data.token });
  assert.equal(r.status, 401, "sessão cancelada não chama mais a IA");
  const back = await call("/v1/ai/end", { token: s.data.token, ok: false });
  assert.equal(back.data.used, before, "encerrar de novo não devolve");
});

await t("cancelar com a IA processando conta a análise", async () => {
  const s = await call("/v1/ai/start", { key: "SFA-DDDD-DDDD-DDDD-DDDD", machine: "d1", kind: "analise" });
  const before = s.data.used;
  const key = [...store.keys()].find((k) => k === "aij:" + s.data.token);
  const j = JSON.parse(store.get(key)); j.calls = 1; j.inflight = 1; store.set(key, JSON.stringify(j));
  const e = await call("/v1/ai/end", { token: s.data.token, ok: false });
  assert.equal(e.data.used, before, "pedido em andamento = provedor cobrando: não devolve");
});

await t("teste grátis conta no clique (antes de terminar)", async () => {
  await mkLic("SFA-CCCC-CCCC-CCCC-CCCC", { kind: "trial", plan: "Teste", max_uses: 3, uses: 0, machines: [{ id: "c1" }] });
  const C = { key: "SFA-CCCC-CCCC-CCCC-CCCC", machine: "c1" };
  const s = await call("/v1/ai/start", { ...C, kind: "analise" });
  assert.equal(JSON.parse(store.get("lic:" + C.key)).uses, 1, "já contou ao começar");
  await call("/v1/ai/end", { token: s.data.token, ok: false });
  assert.equal(JSON.parse(store.get("lic:" + C.key)).uses, 0, "falhou sem chamar a IA: devolve");
});

await t("erro do provedor vira mensagem em português, sem nome do provedor", async () => {
  const s = await call("/v1/ai/start", { ...L, kind: "analise" });
  upstreamStatus = 529;
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [] }, { "x-api-key": s.data.token });
  upstreamStatus = 200;
  assert.equal(r.status, 503); assert.match(r.data.error.message, /MergeDesk/); assert.ok(!/provider/i.test(r.data.error.message));
  const e = await call("/v1/ai/end", { token: s.data.token, ok: false });
  assert.equal(e.data.used, s.data.used - 1, "o provedor recusou (não cobra): devolvida");
});

await t("estudo setorial conta 2", async () => {
  const s = await call("/v1/ai/start", { ...L, kind: "setor" });
  assert.equal(s.data.units, 2); assert.equal(s.data.used, 3);
  await call("/v1/ai/end", { token: s.data.token, ok: true });
});

await t("teto diário (15 no Individual)", async () => {
  let r;
  for (let i = 0; i < 20; i++) { r = await call("/v1/ai/start", { ...L, kind: "analise" }); if (r.status !== 200) break; await call("/v1/ai/end", { token: r.data.token, ok: true }); }
  assert.equal(r.status, 429); assert.equal(r.data.code, "limite_diario"); assert.equal(r.data.today, 15);
});

await t("cota do mês esgotada (cota fixada no painel = 16) e extras liberam", async () => {
  let a = await admin("licenses/" + L.key + "/ai", "POST", { quota: 16 });
  assert.equal(a.status, 200);
  store.set("aiu:" + L.key + ":" + new Date(Date.now() - 3 * 3600e3).toISOString().slice(0, 7),
    JSON.stringify({ units: 16, usd: 0, jobs: 16, kinds: {}, days: {} }));
  let r = await call("/v1/ai/start", { ...L, kind: "analise" });
  assert.equal(r.status, 402); assert.equal(r.data.code, "cota_esgotada");
  a = await admin("licenses/" + L.key + "/ai", "POST", { extra: 5 });
  r = await call("/v1/ai/start", { ...L, kind: "analise" });
  assert.equal(r.status, 200); assert.equal(r.data.limit, 21);
  a = await admin("licenses/" + L.key + "/ai", "POST", { quota: "" });
  const q = await call("/v1/ai/quota", L);
  assert.equal(q.data.limit, 40, "padrão 35 + 5 extras"); assert.equal(q.data.override, false);
});

await t("painel lista o uso de IA e o gasto do mês", async () => {
  const a = await admin("licenses");
  const l = a.data.licenses.find((x) => x.key === L.key);
  assert.ok(l.ai && l.ai.limit === 40);
  assert.ok(a.data.ai_month.usd > 0); assert.equal(a.data.ai_month.budget, 400);
});

await t("equipe: 115 por mês, contadas juntas para as chaves do grupo", async () => {
  await mkLic("SFA-BBBB-BBBB-BBBB-BBBB", { plan: "Fundo / Equipe", group: "grp_b", machines: [{ id: "b1" }] });
  await mkLic("SFA-CCCC-CCCC-CCCC-CCCC", { plan: "Fundo / Equipe", group: "grp_b", machines: [{ id: "c1" }] });
  store.set("group:grp_b", JSON.stringify(["SFA-BBBB-BBBB-BBBB-BBBB", "SFA-CCCC-CCCC-CCCC-CCCC"]));
  const r1 = await call("/v1/ai/start", { key: "SFA-BBBB-BBBB-BBBB-BBBB", machine: "b1", kind: "pedeals" });
  const r2 = await call("/v1/ai/start", { key: "SFA-CCCC-CCCC-CCCC-CCCC", machine: "c1", kind: "analise" });
  assert.equal(r1.data.limit, 115); assert.equal(r1.data.units, 2, "Investidas PE conta 2"); assert.equal(r2.data.used, 3);
});

await t("teste grátis: 3 análises no período todo", async () => {
  await mkLic("SFA-TTTT-TTTT-TTTT-TTTT", { kind: "trial", plan: "Teste", max_uses: 3, uses: 0, machines: [{ id: "t1" }] });
  const T = { key: "SFA-TTTT-TTTT-TTTT-TTTT", machine: "t1" };
  for (let i = 0; i < 3; i++) { const s = await call("/v1/ai/start", { ...T, kind: "analise" }); assert.equal(s.status, 200); await call("/v1/ai/end", { token: s.data.token, ok: true }); }
  const r = await call("/v1/ai/start", { ...T, kind: "analise" });
  assert.notEqual(r.status, 200);
});

await t("análise de exemplo descontinuada: o servidor recusa e nada é descontado", async () => {
  await mkLic("SFA-EEEE-EEEE-EEEE-EEEE", { kind: "trial", plan: "Teste", max_uses: 3, uses: 0, machines: [{ id: "e1" }] });
  const E = { key: "SFA-EEEE-EEEE-EEEE-EEEE", machine: "e1" };
  const s1 = await call("/v1/ai/start", { ...E, kind: "analise", sample: true });
  assert.equal(s1.status, 410); assert.equal(s1.data.code, "sem_exemplo");
  const s2 = await call("/v1/ai/start", { ...E, kind: "analise" });
  assert.equal(s2.data.units, 1); assert.equal(s2.data.used, 1, "a recusa não descontou nada");
});

await t("busca na web incluída: só no estudo setorial, 3 por estudo, chave do servidor", async () => {
  env.SEARCH_PROVIDER_KEY = "serp-do-servidor";
  await mkLic("SFA-SSSS-SSSS-SSSS-SSSS", { machines: [{ id: "s1" }] });
  const S = { key: "SFA-SSSS-SSSS-SSSS-SSSS", machine: "s1" };
  const st = await call("/v1/ai/start", { ...S, kind: "setor" });
  for (let i = 0; i < 3; i++) {
    const r = await call("/v1/ai/search", { q: "setor laboratórios Brasil", n: 5 }, { "x-api-key": st.data.token });
    assert.equal(r.status, 200); assert.equal(r.data.results.length, 1); assert.equal(r.data.results[0].url, "https://exemplo.com/a");
  }
  assert.ok(searched.at(-1).includes("api_key=serp-do-servidor"));
  assert.equal((await call("/v1/ai/search", { q: "x" }, { "x-api-key": st.data.token })).status, 429, "quarta busca barrada");
  const an = await call("/v1/ai/start", { ...S, kind: "analise" });
  assert.equal((await call("/v1/ai/search", { q: "x" }, { "x-api-key": an.data.token })).status, 429, "análise não usa a busca");
  assert.equal((await call("/v1/ai/search", { q: "x" }, { "x-api-key": "sfa_invalido" })).status, 401);
  const a = await admin("licenses");
  assert.equal(a.data.ai_month.searches, 3);
  delete env.SEARCH_PROVIDER_KEY;
  const st2 = await call("/v1/ai/start", { ...S, kind: "setor" });
  const off = await call("/v1/ai/search", { q: "x" }, { "x-api-key": st2.data.token });
  assert.equal(off.data.off, true); assert.equal(off.data.results.length, 0);
});

await t("painel: uso da conta de busca, sem expor a chave nem o e-mail", async () => {
  env.SEARCH_PROVIDER_KEY = "serp-do-servidor";
  const a = await admin("search-usage");
  assert.equal(a.status, 200);
  assert.equal(a.data.used, 210); assert.equal(a.data.limit, 250); assert.equal(a.data.left, 40); assert.equal(a.data.plan, "Free Plan");
  const raw = JSON.stringify(a.data);
  assert.ok(!raw.includes("serp-do-servidor") && !raw.includes("dono@empresa.com"));
  const r = await worker.fetch(new Request("https://api.test/admin/api/search-usage"), env, ctx);
  assert.equal(r.status, 401, "sem a senha do painel não mostra nada");
  delete env.SEARCH_PROVIDER_KEY;
  const b = await admin("search-usage");
  assert.ok(b.data.error);
});

await t("limite de gastos da conta do provedor: manutenção para o cliente, alerta no painel, some quando volta", async () => {
  const s1 = await call("/v1/ai/start", { ...L, kind: "analise" });
  upstreamStatus = 400; upstreamMsg = "You have reached your specified API usage limits. You will regain access on 2026-11-01.";
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [] }, { "x-api-key": s1.data.token });
  upstreamStatus = 200; upstreamMsg = "";
  assert.equal(r.status, 503); assert.match(r.data.error.message, /manutenção/);
  let a = await admin("licenses");
  assert.equal(a.data.ai_alert.reason, "limite de gastos atingido");
  await call("/v1/ai/end", { token: s1.data.token, ok: false });
  const s2 = await call("/v1/ai/start", { ...L, kind: "analise" });
  await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [] }, { "x-api-key": s2.data.token });
  a = await admin("licenses");
  assert.equal(a.data.ai_alert, null, "voltou a funcionar: alerta apagado");
  await call("/v1/ai/end", { token: s2.data.token, ok: true });
});

await t("custo: cache automático, página lida com teto de tamanho e esforço do servidor", async () => {
  await mkLic("SFA-PPPP-PPPP-PPPP-PPPP", { machines: [{ id: "p1" }] });
  const s = await call("/v1/ai/start", { key: "SFA-PPPP-PPPP-PPPP-PPPP", machine: "p1", kind: "pedeals" });
  await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, system: "instruções", output_config: { effort: "high" },
    tools: [{ type: "web_search_20260209", name: "web_search" }, { type: "web_fetch_20260209", name: "web_fetch", max_content_tokens: 999999 },
      { name: "Write", input_schema: { type: "object" } }], messages: [{ role: "user", content: "x" }] }, { "x-api-key": s.data.token });
  const b = upstream.at(-1).body;
  assert.deepEqual(b.system, [{ type: "text", text: "instruções", cache_control: { type: "ephemeral" } }]);
  assert.deepEqual(b.cache_control, { type: "ephemeral" });
  assert.equal(b.output_config.effort, "medium");
  assert.equal(b.tools[1].max_content_tokens, 30000); assert.equal(b.tools[1].max_uses, 12);
  assert.equal(b.tools[0].max_content_tokens, undefined); assert.equal(b.tools[2].max_uses, undefined);
  // análise já marca o próprio cache (instruções + documentos): mantém as marcas e só soma o automático
  const a = await call("/v1/ai/start", { key: "SFA-PPPP-PPPP-PPPP-PPPP", machine: "p1", kind: "analise" });
  const sys = [{ type: "text", text: "s", cache_control: { type: "ephemeral" } }];
  await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, system: sys, messages: [{ role: "user", content: [
    { type: "text", text: "doc", cache_control: { type: "ephemeral" } }, { type: "text", text: "pedido" }] }] }, { "x-api-key": a.data.token });
  assert.deepEqual(upstream.at(-1).body.system, sys);
  assert.deepEqual(upstream.at(-1).body.cache_control, { type: "ephemeral" });
});

await t("Q&A: conta 1 análise, sem busca na web e com teto de tokens próprio", async () => {
  await mkLic("SFA-QQQQ-QQQQ-QQQQ-QQQQ", { machines: [{ id: "q1" }] });
  const s = await call("/v1/ai/start", { key: "SFA-QQQQ-QQQQ-QQQQ-QQQQ", machine: "q1", kind: "qa" });
  assert.equal(s.data.units, 1);
  assert.equal(s.data.profile.web_max, 0);
  assert.equal(s.data.profile.max_tokens, 24000);
  await call("/v1/ai/v1/messages", { max_tokens: 64000, stream: true, system: "s",
    tools: [{ type: "web_search_20260209", name: "web_search", max_uses: 5 }, { name: "submit_qa", input_schema: { type: "object" } }],
    messages: [{ role: "user", content: "x" }] }, { "x-api-key": s.data.token });
  const b = upstream.at(-1).body;
  assert.deepEqual(b.tools.map((x) => x.name), ["submit_qa"], "a busca na web sai do pedido");
  assert.ok(b.max_tokens <= 24000);
  await call("/v1/ai/end", { token: s.data.token, ok: true });
});

await t("copiar o design: não conta nas análises nem no teste grátis, modelo barato, sem web e no máximo 10 por dia", async () => {
  await mkLic("SFA-DSGN-DSGN-DSGN-DSGN", { kind: "trial", plan: "Teste", max_uses: 3, uses: 0, machines: [{ id: "g1" }] });
  const G = { key: "SFA-DSGN-DSGN-DSGN-DSGN", machine: "g1" };
  const s = await call("/v1/ai/start", { ...G, kind: "design" });
  assert.equal(s.status, 200);
  assert.equal(s.data.units, 0);
  assert.equal(s.data.used, 0, "não desconta das análises");
  assert.equal(s.data.profile.web_max, 0);
  await call("/v1/ai/v1/messages", { max_tokens: 64000, stream: true, system: "s",
    tools: [{ type: "web_search_20260209", name: "web_search", max_uses: 5 }, { name: "entregar_design", input_schema: { type: "object" } }],
    messages: [{ role: "user", content: "x" }] }, { "x-api-key": s.data.token });
  const b = upstream.at(-1).body;
  assert.equal(b.model, "claude-sonnet-5-5");
  assert.deepEqual(b.tools.map((x) => x.name), ["entregar_design"], "a busca na web sai do pedido");
  assert.ok(b.max_tokens <= 4000);
  await call("/v1/ai/end", { token: s.data.token, ok: true });
  const lic = JSON.parse(store.get("lic:SFA-DSGN-DSGN-DSGN-DSGN"));
  assert.equal(+lic.uses || 0, 0, "o teste grátis continua com as 3 análises");
  for (let i = 1; i < 10; i++) {
    const r = await call("/v1/ai/start", { ...G, kind: "design" });
    assert.equal(r.status, 200, "cópia " + (i + 1));
    await call("/v1/ai/end", { token: r.data.token, ok: true });
  }
  const r11 = await call("/v1/ai/start", { ...G, kind: "design" });
  assert.equal(r11.status, 429);
  assert.match(r11.data.error, /10 por dia/);
  const an = await call("/v1/ai/start", { ...G, kind: "analise" });
  assert.equal(an.status, 200, "a análise de verdade continua liberada");
  assert.equal(an.data.used, 1);
  await call("/v1/ai/end", { token: an.data.token, ok: true });
});

await t("cache automático recusado pelo provedor: repete sem ele", async () => {
  const s = await call("/v1/ai/start", { key: "SFA-PPPP-PPPP-PPPP-PPPP", machine: "p1", kind: "setor" });
  upstreamOnce.push(() => new Response(JSON.stringify({ type: "error", error: { type: "invalid_request_error", message: "cache_control: Extra inputs are not permitted" } }), { status: 400 }));
  const n = upstream.length;
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, system: "x", messages: [{ role: "user", content: "x" }] }, { "x-api-key": s.data.token });
  assert.equal(r.status, 200); assert.equal(upstream.length, n + 2);
  assert.equal(upstream.at(-1).body.cache_control, undefined);
});

await t("medidor: pesquisa longa com páginas enormes é medida inteira e rápido", async () => {
  const s = await call("/v1/ai/start", { key: "SFA-PPPP-PPPP-PPPP-PPPP", machine: "p1", kind: "pedeals" });
  const page = "Portfolio company with a long description. ".repeat(70000);       // ~3 MB numa linha só
  let sse = sseEv({ type: "message_start", message: { usage: { input_tokens: 2000, cache_creation_input_tokens: 50000, cache_read_input_tokens: 400000, output_tokens: 1 } } });
  for (let i = 0; i < 4; i++) sse += sseEv({ type: "content_block_start", index: i, content_block: { type: "web_fetch_tool_result", content: { type: "web_fetch_result", url: "https://f.example/" + i, content: { type: "document", source: { type: "text", data: page } } } } });
  sse += sseEv({ type: "message_delta", delta: { stop_reason: "end_turn" }, usage: { input_tokens: 2000, cache_creation_input_tokens: 50000, cache_read_input_tokens: 400000, output_tokens: 20000, server_tool_use: { web_search_requests: 8, web_fetch_requests: 8 } } })
    + sseEv({ type: "message_stop" });
  upstreamOnce.push(() => new Response(chunked(sse, 1400), { status: 200, headers: { "content-type": "text/event-stream" } }));
  const t0 = Date.now();
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [{ role: "user", content: "x" }] }, { "x-api-key": s.data.token });
  const ms = Date.now() - t0;
  assert.equal(r.status, 200); assert.ok(String(r.data).length > 12e6, "o app recebe tudo");
  const job = JSON.parse(store.get("aij:" + s.data.token));
  const esperado = (2000 * 4 + 50000 * 4 * 1.25 + 400000 * 4 * 0.05 + 20000 * 20) / 1e6 + 8 * 0.01;
  assert.ok(Math.abs(job.usd - esperado) < 1e-6, "custo " + job.usd + " esperado " + esperado);
  assert.ok(ms < 5000, "medição em " + ms + " ms");
});

await t("medidor: app cancelou no meio — mede o que já veio e encerra a chamada ao provedor", async () => {
  const s = await call("/v1/ai/start", { key: "SFA-PPPP-PPPP-PPPP-PPPP", machine: "p1", kind: "pedeals" });
  let canceled = false;
  const sse = sseEv({ type: "message_start", message: { usage: { input_tokens: 100000, output_tokens: 1 } } })
    + sseEv({ type: "content_block_delta", index: 0, delta: { type: "text_delta", text: "x".repeat(200000) } });
  upstreamOnce.push(() => new Response(chunked(sse, 1000, () => { canceled = true; }), { status: 200, headers: { "content-type": "text/event-stream" } }));
  const r = await worker.fetch(new Request("https://api.test/v1/ai/v1/messages", { method: "POST", headers: { "content-type": "application/json", "x-api-key": s.data.token },
    body: JSON.stringify({ max_tokens: 10, stream: true, messages: [{ role: "user", content: "x" }] }) }), env, ctx);
  const rd = r.body.getReader();
  await rd.read(); await rd.read();
  await rd.cancel("app cancelou");
  await Promise.all(waits.splice(0));
  const job = JSON.parse(store.get("aij:" + s.data.token));
  assert.ok(Math.abs(job.usd - (100000 * 4 + 1 * 20) / 1e6) < 1e-9, "custo parcial " + job.usd);
  assert.equal(canceled, true, "chamada ao provedor encerrada");
});

await t("Investidas PE: uma rodada (até 8 fundos) por pesquisa; continuações do mesmo pedido seguem", async () => {
  await mkLic("SFA-RRRR-RRRR-RRRR-RRRR", { machines: [{ id: "r1" }] });
  const s = await call("/v1/ai/start", { key: "SFA-RRRR-RRRR-RRRR-RRRR", machine: "r1", kind: "pedeals" });
  const h = { "x-api-key": s.data.token }, r1 = [{ role: "user", content: "FUNDOS: 1..8" }];
  assert.equal((await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: r1 }, h)).status, 200);
  const cont = [...r1, { role: "assistant", content: [{ type: "text", text: "ok" }] }, { role: "user", content: "Agora chame Write" }];
  assert.equal((await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: cont }, h)).status, 200);
  const n = upstream.length;
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [{ role: "user", content: "FUNDOS: 9..16" }] }, h);
  assert.equal(r.status, 400); assert.match(r.data.error.message, /até 8 fundos/); assert.equal(upstream.length, n, "não chama a IA");
  const e = await call("/v1/ai/start", { key: "SFA-RRRR-RRRR-RRRR-RRRR", machine: "r1", kind: "setor" });
  const he = { "x-api-key": e.data.token };
  await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [{ role: "user", content: "a" }] }, he);
  assert.equal((await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [{ role: "user", content: "b" }] }, he)).status, 200, "outras funções não têm a trava");
});

await t("Portal da Transparência pelo servidor: chave do servidor, só consultas permitidas e licença obrigatória", async () => {
  const get = (path, h = {}) => worker.fetch(new Request("https://api.test" + path, { headers: h }), env, ctx);
  const H = { "x-sfa-key": L.key, "x-sfa-machine": "pc1" };
  let r = await get("/v1/gov/ceis?codigoSancionado=12345678000199", H);
  assert.equal(r.status, 503, "sem a chave no servidor: indisponível");
  env.TRANSPARENCIA_KEY = "gov-do-servidor";
  r = await get("/v1/gov/ceis?codigoSancionado=12345678000199&pagina=1&chave-api-dados=roubada&outro=x", H);
  assert.equal(r.status, 200);
  const arr = await r.json();
  assert.equal(arr[0].pessoa.nome, "EMPRESA X");
  const last = govCalls.at(-1);
  assert.equal(last.headers["chave-api-dados"], "gov-do-servidor");
  assert.equal(last.url, "https://api.portaldatransparencia.gov.br/api-de-dados/ceis?codigoSancionado=12345678000199&pagina=1");
  assert.equal((await get("/v1/gov/despesas/documentos?x=1", H)).status, 404, "consulta fora da lista");
  assert.equal((await get("/v1/gov/ceis?pagina=1", H)).status, 400, "sem filtro");
  assert.equal((await get("/v1/gov/ceis?codigoSancionado=1", {})).status, 404, "sem licença");
  assert.equal((await get("/v1/gov/ceis?codigoSancionado=1", { ...H, "x-sfa-machine": "outro" })).status, 409, "computador não vinculado");
  govStatus = 404;
  r = await get("/v1/gov/peps?nome=FULANO%20DE%20TAL", H);
  assert.equal(r.status, 200); assert.deepEqual(await r.json(), [], "404 da CGU = sem dados");
  govStatus = 401;
  r = await get("/v1/gov/cnep?codigoSancionado=12345678000199", H);
  await Promise.all(waits.splice(0));
  assert.equal(r.status, 503); assert.equal((await r.json()).code, "gov_off");
  let a = await admin("licenses");
  assert.equal(a.data.gov_alert.status, 401, "alerta no painel");
  govStatus = 200;
  r = await get("/v1/gov/contratos/cpf-cnpj?cpfCnpj=12345678000199", H);
  await Promise.all(waits.splice(0));
  assert.equal(r.status, 200);
  a = await admin("licenses");
  assert.equal(a.data.gov_alert, null, "voltou a funcionar: alerta apagado");
  delete env.TRANSPARENCIA_KEY;
});

await t("Bases de due diligence (PGFN, IBAMA, MTE): leitura parcial do R2 pela raiz do CNPJ", async () => {
  const get = (path, h = {}) => worker.fetch(new Request("https://api.test" + path, { headers: h }), env, ctx);
  const H = { "x-sfa-key": L.key, "x-sfa-machine": "pc1" };
  // monta uma base pequena no formato do scripts/publicar_bases_dd.py
  const objs = new Map();
  const linhas = [["11222333", { n: 3, v: 150000.5 }], ["11229999", { n: 1, v: 10 }], ["33000167", { n: 9, v: 9e6, aj: 2 }]];
  let txt = "", idx = {};
  for (const [raiz, rec] of linhas) {
    const line = raiz + "\t" + JSON.stringify(rec) + "\n", p4 = raiz.slice(0, 4);
    const off = Buffer.byteLength(txt);
    if (!idx[p4]) idx[p4] = [0, off, 0];
    idx[p4][2] += Buffer.byteLength(line); txt += line;
  }
  objs.set("dd/pgfn/2026T2/part-0.txt", txt);
  objs.set("dd/pgfn/2026T2/index.json", JSON.stringify(idx));
  objs.set("dd/pgfn/atual.json", JSON.stringify({ ver: "2026T2" }));
  objs.set("dd/mte/atual.json", JSON.stringify({ ver: "20261006" }));
  objs.set("dd/mte/20261006/index.json", JSON.stringify({}));
  env.DADOS = { async get(key, opts) {
    if (!objs.has(key)) return null;
    let body = objs.get(key);
    if (opts && opts.range) body = Buffer.from(body).subarray(opts.range.offset, opts.range.offset + opts.range.length).toString();
    return { text: async () => body };
  } };
  let r = await get("/v1/dd/11.222.333/0001-81", H);
  assert.equal(r.status, 200);
  let d = await r.json();
  assert.equal(d.raiz, "11222333");
  assert.deepEqual(d.bases.pgfn, { ver: "2026T2", rec: { n: 3, v: 150000.5 } });
  assert.deepEqual(d.bases.mte, { ver: "20261006", rec: null }, "não consta na lista");
  assert.equal(d.bases.ibama.off, true, "base ainda não publicada");
  d = await (await get("/v1/dd/33000167000101", H)).json();
  assert.equal(d.bases.pgfn.rec.aj, 2);
  d = await (await get("/v1/dd/11229999000100", H)).json();
  assert.equal(d.bases.pgfn.rec.n, 1, "mesmo prefixo, outra empresa");
  d = await (await get("/v1/dd/55555555000100", H)).json();
  assert.equal(d.bases.pgfn.rec, null, "prefixo que não existe");
  assert.equal((await get("/v1/dd/123", H)).status, 400);
  assert.equal((await get("/v1/dd/11222333000181", {})).status, 404, "sem licença");
  delete env.DADOS;
});

await t("sem plano interno de teste: ?plano=teste não muda a oferta nem abre checkout", async () => {
  const get = async (path) => (await worker.fetch(new Request("https://api.test" + path), env, ctx)).json();
  assert.ok(!(await get("/v1/offer?plano=teste")).plans.some((p) => p.id === "teste"));
});

await t("cobrança: anual usa o preço anual de cada plano (R$ 600 e R$ 2.190 por mês × 12); mensal Equipe R$ 2.490", async () => {
  const orig = globalThis.fetch, subs = [];
  globalThis.fetch = async (url, init) => {
    if (!String(url).includes("asaas.com")) return orig(url, init);
    const u = String(url), body = init && init.body ? JSON.parse(init.body) : null;
    if (u.endsWith("/subscriptions")) subs.push(body);
    const ans = u.includes("/customers?") ? { data: [] } : u.endsWith("/customers") ? { id: "cus_1" }
      : u.endsWith("/subscriptions") ? { id: "sub_" + subs.length } : u.includes("/payments") && !u.includes("pixQrCode") ? { data: [{ id: "pay_1", invoiceUrl: "https://x" }] }
      : { payload: "000201", encodedImage: "" };
    return new Response(JSON.stringify(ans), { status: 200 });
  };
  env.ASAAS_API_KEY = "$aact_test";
  try {
    const base = { name: "Cliente Teste", fund: "Fundo X", email: "a@b.com", method: "pix", cpfCnpj: "11.222.333/0001-81" };
    for (const [plan, cycle] of [["searcher", "anual"], ["fundo", "anual"], ["fundo", "mensal"]]) {
      const r = await call("/v1/checkout", { ...base, plan, cycle });
      assert.equal(r.status, 200, JSON.stringify(r.data));
    }
    assert.deepEqual(subs.map((x) => x.value), [7200, 26280, 2490]);
    assert.deepEqual(subs.map((x) => x.cycle), ["YEARLY", "YEARLY", "MONTHLY"]);
  } finally { globalThis.fetch = orig; delete env.ASAAS_API_KEY; }
});

await t("cobrança: CPF/CNPJ já cadastrado no Asaas (teste antigo) passa a ter o nome e o e-mail digitados agora", async () => {
  const orig = globalThis.fetch, puts = [], subs = [];
  let antigo = { id: "cus_old", name: "Nome De Um Teste", email: "teste-antigo@exemplo.com", company: "Outro Fundo", mobilePhone: "" };
  globalThis.fetch = async (url, init) => {
    if (!String(url).includes("asaas.com")) return orig(url, init);
    const u = String(url), body = init && init.body ? JSON.parse(init.body) : null, m = (init && init.method) || "GET";
    if (m === "PUT" && u.endsWith("/customers/cus_old")) { puts.push(body); antigo = { ...antigo, ...body }; return new Response(JSON.stringify(antigo), { status: 200 }); }
    if (u.endsWith("/subscriptions")) subs.push(body);
    const ans = u.includes("/customers?") ? { data: [antigo] } : u.endsWith("/subscriptions") ? { id: "sub_" + subs.length }
      : u.includes("/payments") && !u.includes("pixQrCode") ? { data: [{ id: "pay_1", invoiceUrl: "https://x" }] } : { payload: "000201", encodedImage: "" };
    return new Response(JSON.stringify(ans), { status: 200 });
  };
  env.ASAAS_API_KEY = "$aact_test";
  try {
    const pedido = { name: "Ana Compradora", fund: "Fundo Novo", email: "Ana@FundoNovo.com.br", phone: "(11) 98888-7777", method: "pix", cpfCnpj: "11.222.333/0001-81", plan: "searcher", cycle: "mensal" };
    const r = await call("/v1/checkout", pedido);
    assert.equal(r.status, 200, JSON.stringify(r.data));
    assert.equal(puts.length, 1, "o cadastro antigo é atualizado");
    assert.deepEqual(puts[0], { name: "Fundo Novo", email: "ana@fundonovo.com.br", externalReference: "ana@fundonovo.com.br", mobilePhone: "11988887777", company: "Fundo Novo" });
    assert.equal(subs[0].customer, "cus_old", "continua o mesmo cliente no Asaas (nada duplicado)");
    store.delete("pendoc:11222333000181");
    const r2 = await call("/v1/checkout", pedido);
    assert.equal(r2.status, 200, JSON.stringify(r2.data));
    assert.equal(puts.length, 1, "com os dados já iguais, nada é enviado de novo");
  } finally { globalThis.fetch = orig; delete env.ASAAS_API_KEY; }
});

await t("pagamento confirmado: a chave vai por e-mail ao comprador (e a renovação avisa de novo, sem duplicar)", async () => {
  const orig = globalThis.fetch, mails = [];
  globalThis.fetch = async (url, init) => {
    if (String(url).startsWith("https://api.resend.com/")) { mails.push(JSON.parse(init.body)); return new Response("{}", { status: 200 }); }
    return orig(url, init);
  };
  env.ASAAS_WEBHOOK_TOKEN = "tok"; env.RESEND_API_KEY = "re_x";
  const oid = "ord_mailtest";
  store.set("order:" + oid, JSON.stringify({ id: oid, status: "pending", plan: "fundo", plan_name: "Fundo / Equipe", cycle: "mensal", value: 2290,
    name: "Maria Souza", fund: "Fundo M", email: "maria@fundo.com", cpfCnpj: "11222333000181", subscription: "sub_m", customer: "cus_m" }));
  store.set("sub:sub_m", oid);
  const hook = (id, ev = "PAYMENT_RECEIVED") => call("/v1/asaas/webhook", { event: ev, payment: { id, subscription: "sub_m", value: 2290, billingType: "PIX" } }, { "asaas-access-token": "tok" });
  try {
    assert.equal((await hook("pay_m1")).status, 200);
    assert.equal(mails.length, 1);
    const m = mails[0], keys = JSON.parse(store.get("order:" + oid)).license_keys;
    assert.deepEqual(m.to, ["maria@fundo.com"]);
    assert.equal(keys.length, 4, "plano Equipe: 4 chaves");
    for (const k of keys) { assert.ok(m.html.includes(k)); assert.ok(m.text.includes(k)); }
    assert.match(m.subject, /Sua chave do MergeDesk/);
    assert.equal(m.reply_to, "contato@mergedesk.com.br");
    await hook("pay_m1");                                   // o Asaas reenviou o mesmo aviso
    assert.equal(mails.length, 1, "não manda duas vezes");
    await hook("pay_m2");                                   // renovação do mês seguinte
    assert.equal(mails.length, 2);
    assert.match(mails[1].subject, /renovado até/);
    const r = await admin("licenses/" + encodeURIComponent(keys[2]) + "/email", "POST", { to: "outra@fundo.com" });   // painel: reenviar
    assert.equal(r.status, 200);
    assert.deepEqual(mails[2].to, ["outra@fundo.com"]);
    for (const k of keys) assert.ok(mails[2].text.includes(k), "reenvia todas as chaves do grupo");
    delete env.RESEND_API_KEY;
    assert.equal((await admin("licenses/" + encodeURIComponent(keys[0]) + "/email", "POST", {})).status, 503);
    await hook("pay_m3");
    assert.equal(mails.length, 3, "sem a chave do Resend, não envia (e o pagamento segue aplicado)");
    assert.equal(JSON.parse(store.get("order:" + oid)).status, "paid");
  } finally { globalThis.fetch = orig; delete env.RESEND_API_KEY; delete env.ASAAS_WEBHOOK_TOKEN; }
});

await t("computador não vinculado e licença vencida são barrados", async () => {
  assert.equal((await call("/v1/ai/start", { key: L.key, machine: "outro", kind: "analise" })).status, 409);
  await mkLic("SFA-VVVV-VVVV-VVVV-VVVV", { paid_until: "2020-01-01", machines: [{ id: "v1" }] });
  assert.equal((await call("/v1/ai/start", { key: "SFA-VVVV-VVVV-VVVV-VVVV", machine: "v1", kind: "analise" })).status, 403);
});

await t("sem a chave do servidor configurada, a IA fica em manutenção", async () => {
  const k = env.AI_PROVIDER_KEY; delete env.AI_PROVIDER_KEY;
  const r = await call("/v1/ai/start", { ...L, kind: "analise" });
  env.AI_PROVIDER_KEY = k;
  assert.equal(r.status, 503); assert.equal(r.data.code, "ia_pausada");
});

await t("instalador leve no /instalador; completo e SHA-256 nas rotas próprias", async () => {
  const get = (path) => worker.fetch(new Request("https://api.test" + path), env, ctx);
  const enc = (txt) => new TextEncoder().encode(txt).buffer;
  store.set("dist:setup", JSON.stringify({ version: "9.9.9", size: 8, sha256: "a".repeat(64), parts: 1 }));
  store.set("dist:setup:0", enc("COMPLETO"));
  let r = await get("/instalador");
  assert.match(r.headers.get("content-disposition"), /MergeDesk_Setup\.exe/, "sem o leve publicado, entrega o completo");
  assert.equal(await r.text(), "COMPLETO");
  store.set("dist:leve", JSON.stringify({ version: "1.0", size: 4, sha256: "b".repeat(64), parts: 1 }));
  store.set("dist:leve:0", enc("LEVE"));
  r = await get("/instalador");
  assert.match(r.headers.get("content-disposition"), /MergeDesk_Instalador\.exe/);
  assert.equal(await r.text(), "LEVE");
  r = await get("/instalador/completo");
  assert.equal(await r.text(), "COMPLETO");
  r = await get("/instalador/sha256");
  assert.equal(await r.text(), "a".repeat(64));
  for (const k of ["dist:setup", "dist:setup:0", "dist:leve", "dist:leve:0"]) store.delete(k);
});

await t("uma análise por vez no computador: recusa a segunda sem descontar e libera ao terminar", async () => {
  await mkLic("SFA-UUUU-UUUU-UUUU-UUUU", { machines: [{ id: "u1" }, { id: "u2" }], seats: 2 });
  const U = { key: "SFA-UUUU-UUUU-UUUU-UUUU", machine: "u1", kind: "analise", livre: false };
  const a = await call("/v1/ai/start", U);
  assert.equal(a.status, 200); assert.equal(a.data.used, 1);
  for (const kind of ["analise", "setor", "qa"]) {
    const b = await call("/v1/ai/start", { ...U, kind });
    assert.equal(b.status, 409, kind); assert.equal(b.data.code, "analise_em_andamento");
    assert.equal(b.data.error, "Já existe uma análise rodando neste computador. Aguarde ela terminar para iniciar outra.");
  }
  const q = await call("/v1/ai/quota", { key: U.key, machine: "u1" });
  assert.equal(q.data.used, 1, "a recusa não desconta nada");
  assert.equal(JSON.parse(store.get("lic:" + U.key)).uses, 1);
  const outro = await call("/v1/ai/start", { ...U, machine: "u2" });
  assert.equal(outro.status, 200, "é por computador: o outro computador da mesma chave segue");
  await call("/v1/ai/end", { token: a.data.token, ok: true });
  assert.equal(store.has("aim:" + U.key + ":u1"), false, "terminou: a trava some");
  const c = await call("/v1/ai/start", U);
  assert.equal(c.status, 200, "terminou: libera a próxima");
  await call("/v1/ai/end", { token: c.data.token, ok: false });
  await call("/v1/ai/end", { token: outro.data.token, ok: true });
});

await t("app que fechou de repente: a sessão que sobrou é encerrada na hora, e devolvida se a IA não respondeu", async () => {
  await mkLic("SFA-XXXX-XXXX-XXXX-XXXX", { machines: [{ id: "x1" }] });
  const X = { key: "SFA-XXXX-XXXX-XXXX-XXXX", machine: "x1", kind: "analise" };
  const a = await call("/v1/ai/start", { ...X, livre: false });
  const b = await call("/v1/ai/start", { ...X, livre: true });
  assert.equal(b.status, 200); assert.equal(b.data.used, 1, "a anterior não chamou a IA: foi devolvida");
  assert.equal(JSON.parse(store.get("lic:" + X.key)).uses, 1, "a licença também conta só uma");
  const r = await call("/v1/ai/v1/messages", { max_tokens: 10, messages: [] }, { "x-api-key": a.data.token });
  assert.equal(r.status, 401, "a sessão antiga não chama mais a IA");
  await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [] }, { "x-api-key": b.data.token });
  const c = await call("/v1/ai/start", { ...X, livre: true });
  assert.equal(c.data.used, 2, "a IA já tinha respondido na anterior: continua contada");
  assert.equal(await call("/v1/ai/end", { token: b.data.token, ok: true }).then((x) => x.status), 200, "encerrar a sessão antiga depois é inofensivo");
  assert.equal(store.has("aim:" + X.key + ":x1"), true, "e não solta a trava da análise atual");
  await call("/v1/ai/end", { token: c.data.token, ok: true });
});

await t("app antigo que fechou de repente: libera quando a trava expira; análise longa renova a trava", async () => {
  await mkLic("SFA-YYYY-YYYY-YYYY-YYYY", { machines: [{ id: "y1" }] });
  const Y = { key: "SFA-YYYY-YYYY-YYYY-YYYY", machine: "y1", kind: "analise", livre: false }, lk = "aim:" + Y.key + ":y1";
  const ttls = [], put = KV.put;
  KV.put = (k, v, o) => { if (k === lk) ttls.push(o && o.expirationTtl); return put(k, v, o); };
  const a = await call("/v1/ai/start", Y);
  await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [] }, { "x-api-key": a.data.token });
  KV.put = put;
  assert.deepEqual(ttls, [1500, 1500], "25 minutos, renovados a cada etapa");
  assert.equal((await call("/v1/ai/start", Y)).status, 409);
  store.delete(lk);                                  // o KV apagou por expirar
  const b = await call("/v1/ai/start", Y);
  assert.equal(b.status, 200);
  await call("/v1/ai/end", { token: b.data.token, ok: true });
});

await t("limite da IA por minuto: pede 2 minutos; sobrecarga do provedor mantém o aviso próprio", async () => {
  await mkLic("SFA-ZZZZ-ZZZZ-ZZZZ-ZZZZ", { machines: [{ id: "z1" }] });
  const s = await call("/v1/ai/start", { key: "SFA-ZZZZ-ZZZZ-ZZZZ-ZZZZ", machine: "z1", kind: "analise" });
  upstreamStatus = 429;
  let r = await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [] }, { "x-api-key": s.data.token });
  assert.equal(r.status, 429); assert.equal(r.data.error.message, "Muitas análises ao mesmo tempo. Aguarde 2 minutos e tente de novo.");
  upstreamStatus = 529;
  r = await call("/v1/ai/v1/messages", { max_tokens: 10, stream: true, messages: [] }, { "x-api-key": s.data.token });
  upstreamStatus = 200;
  assert.equal(r.status, 503); assert.match(r.data.error.message, /muita procura/);
  const e = await call("/v1/ai/end", { token: s.data.token, ok: false });
  assert.equal(e.data.used, 0, "o provedor recusou (não cobra): devolvida");
  let ult;
  for (let i = 0; i < 182; i++) {
    ult = await worker.fetch(new Request("https://api.test/v1/ai/v1/messages", { method: "POST", headers: { "cf-connecting-ip": "203.0.113.9", "x-api-key": "sfa_x" }, body: "{}" }), env, ctx);
  }
  assert.equal(ult.status, 429);
  assert.equal((await ult.json()).error.message, "Muitas análises ao mesmo tempo. Aguarde 2 minutos e tente de novo.");
});

await t("custos da IA: cada análise fica registrada com aba, chamadas, tokens e US$ (painel admin)", async () => {
  const r = await admin("ai-costs");
  assert.equal(r.status, 200);
  const j = r.data.jobs.find((x) => x.kind === "analise" && x.calls >= 2);
  assert.ok(j, "análise com as 2 chamadas (principal + reserva) registrada");
  assert.ok(j.ended && j.ok && !j.refunded);
  assert.ok(j.usd > 0.02 && j.tin >= 1000 && j.tout >= 500, JSON.stringify(j));
  assert.ok(j.customer, "nome do cliente vem da licença");
  assert.ok(r.data.kinds.analise.n >= 1 && r.data.kinds.analise.avg > 0);
  const dev = r.data.jobs.filter((x) => x.refunded);
  assert.ok(dev.length >= 1 && dev.every((x) => x.calls === 0 && x.usd === 0), "devolvidas aparecem sem custo");
  const old = await admin("ai-costs?month=1999-01");
  assert.equal(old.data.jobs.length, 0);
});

console.log(`\n${ok} testes do gateway de IA passaram`);
