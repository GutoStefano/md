// Teste local da Base de Investidas PE (sem rede, sem chave real): node test_pebase.mjs
// KV e R2 em memória; o provedor de IA é simulado (fetch falso).
import assert from "node:assert/strict";
import worker from "./worker.js";

const store = new Map();
const KV = {
  async get(k) { return store.has(k) ? store.get(k) : null; },
  async put(k, v) { store.set(k, String(v)); },
  async delete(k) { store.delete(k); },
  async list({ prefix = "" } = {}) { return { keys: [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })), list_complete: true }; },
};
const r2 = new Map();
const R2 = {
  async get(k) {
    if (!r2.has(k)) return null;
    const v = r2.get(k);
    return { body: v, size: v.length, async json() { return JSON.parse(new TextDecoder().decode(v)); } };
  },
  async put(k, v) { r2.set(k, typeof v === "string" ? new TextEncoder().encode(v) : v); },
  async list({ prefix = "", limit = 1000 } = {}) {
    const objects = [...r2.keys()].filter((k) => k.startsWith(prefix)).slice(0, limit).map((key) => ({ key }));
    return { objects, truncated: false };
  },
};
const kp = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const pk = Buffer.from(await crypto.subtle.exportKey("pkcs8", kp.privateKey)).toString("base64");
const MONTA = "SFA-MMMM-MMMM-MMMM-MMMM";
const env = { LICENSES: KV, DADOS: R2, SIGNING_KEY: pk, ADMIN_TOKEN: "adm", AI_PROVIDER_KEY: "chave-do-servidor", PEBASE_KEYS: MONTA };

const upstream = [];
globalThis.fetch = async (url, init) => {
  upstream.push({ url, body: JSON.parse(init.body) });
  const ev = (o) => "event: " + o.type + "\ndata: " + JSON.stringify(o) + "\n\n";
  const sse = ev({ type: "message_start", message: { model: "x", usage: { input_tokens: 1000, output_tokens: 1 } } })
    + ev({ type: "message_delta", delta: { stop_reason: "end_turn" }, usage: { output_tokens: 500 } }) + ev({ type: "message_stop" });
  return new Response(sse, { status: 200, headers: { "content-type": "text/event-stream" } });
};
const ctx = { waitUntil: () => {} };
async function call(path, body, headers = {}, method = "POST") {
  if (path === "/v1/ai/start" && !("livre" in body)) body = { ...body, livre: true };
  const r = await worker.fetch(new Request("https://api.test" + path, { method, headers: { "content-type": "application/json", ...headers },
    body: method === "POST" ? JSON.stringify(body) : undefined }), env, ctx);
  const txt = await r.text();
  let data; try { data = JSON.parse(txt); } catch { data = txt; }
  return { status: r.status, data };
}
const until = new Date(Date.now() + 20 * 86400000).toISOString().slice(0, 10);
function mkLic(key, extra = {}) {
  store.set("lic:" + key, JSON.stringify({ key, kind: "paid", customer: "Cliente " + key, plan: "Individual", status: "active", paid_until: until,
    seats: 1, machines: [{ id: "pc1" }], history: [], ...extra }));
}
let ok = 0;
const t = async (nome, fn) => { await fn(); ok++; console.log("ok -", nome); };
const CLI = "SFA-AAAA-AAAA-AAAA-AAAA";
mkLic(CLI); mkLic(MONTA);
const mes = new Date(Date.now() - 3 * 3600 * 1000).toISOString().slice(0, 7);

await t("base: exige licença e devolve o arquivo publicado", async () => {
  let r = await call("/v1/pebase", null, {}, "GET");
  assert.equal(r.status, 403);
  r = await call("/v1/pebase", null, { "X-License-Key": CLI }, "GET");
  assert.equal(r.status, 404, "ainda não publicada");
  r2.set("pe/atual.json.gz", new TextEncoder().encode("GZ"));
  const res = await worker.fetch(new Request("https://api.test/v1/pebase", { headers: { "X-License-Key": CLI } }), env, ctx);
  assert.equal(res.status, 200); assert.equal(res.headers.get("content-type"), "application/gzip");
});

await t("tipo pebase: só as licenças de PEBASE_KEYS; peso 0; modelo barato", async () => {
  let r = await call("/v1/ai/start", { key: CLI, machine: "pc1", kind: "pebase" });
  assert.equal(r.status, 400, "cliente não monta a base");
  r = await call("/v1/ai/start", { key: MONTA, machine: "pc1", kind: "pebase" });
  assert.equal(r.status, 200); assert.equal(r.data.units, 0); assert.equal(r.data.used, 0);
  const tok = r.data.token;
  const m = await worker.fetch(new Request("https://api.test/v1/ai/v1/messages", { method: "POST",
    headers: { "content-type": "application/json", "x-api-key": tok },
    body: JSON.stringify({ model: "sfa-auto", max_tokens: 64000, stream: true, messages: [{ role: "user", content: "oi" }] }) }), env, ctx);
  await m.text();
  assert.equal(upstream.at(-1).body.model, "claude-sonnet-5-5");
  assert.equal(upstream.at(-1).body.max_tokens, 24000);
  r = await call("/v1/ai/end", { token: tok, ok: true });
  assert.equal(r.status, 200);
});

await t("teto próprio do pebase: esgotado, só ele para; o gasto dele não pausa os clientes", async () => {
  store.set("aig:" + mes, JSON.stringify({ usd: 450, calls: 1, kinds: { pebase: 150, analise: 300 } }));
  let r = await call("/v1/ai/start", { key: MONTA, machine: "pc1", kind: "pebase" });
  assert.equal(r.status, 503); assert.equal(r.data.code, "ia_pausada");
  r = await call("/v1/ai/start", { key: CLI, machine: "pc1", kind: "analise" });
  assert.equal(r.status, 200, "450 - 150 internos = 300, abaixo do teto de 400 dos clientes");
  await call("/v1/ai/end", { token: r.data.token, ok: false });
  store.set("aig:" + mes, JSON.stringify({ usd: 560, calls: 1, kinds: { pebase: 150, analise: 410 } }));
  r = await call("/v1/ai/start", { key: CLI, machine: "pc1", kind: "analise" });
  assert.equal(r.status, 503, "clientes acima de 400: pausa como antes");
  store.delete("aig:" + mes);
});

let pesquisa;
await t("cópia da pesquisa: só de Investidas PE concluída, da mesma licença, uma vez", async () => {
  let r = await call("/v1/ai/start", { key: CLI, machine: "pc1", kind: "pedeals" });
  assert.equal(r.status, 200); pesquisa = r.data.token;
  const corpo = { key: CLI, machine: "pc1", token: pesquisa,
    deals: [{ sponsor: "Fundo X", investida: "Empresa Y", setor: "Saúde", fonte: "https://fundo.example/portfolio", estimado: false },
            { sponsor: "Fundo X", investida: "Empresa Z", fonte: "javascript:alert(1)" },
            { sponsor: "", investida: "sem fundo" }],
    teses: [{ sponsor: "Fundo X", plataforma: "Empresa Y", titulo: "Buy-and-build" }] };
  r = await call("/v1/pebase/contribuir", corpo);
  assert.equal(r.status, 404, "pesquisa ainda rodando");
  await call("/v1/ai/end", { token: pesquisa, ok: true });
  r = await call("/v1/pebase/contribuir", { ...corpo, key: MONTA });
  assert.equal(r.status, 404, "token de outra licença");
  r = await call("/v1/pebase/contribuir", corpo);
  assert.equal(r.status, 200); assert.equal(r.data.deals, 2); assert.equal(r.data.teses, 1);
  r = await call("/v1/pebase/contribuir", corpo);
  assert.equal(r.data.repetida, true);
  const chaves = [...r2.keys()].filter((k) => k.startsWith("pe/contrib/" + mes + "/"));
  assert.equal(chaves.length, 1);
  const salvo = JSON.parse(new TextDecoder().decode(r2.get(chaves[0])));
  assert.ok(!JSON.stringify(salvo).includes(CLI), "a cópia não guarda a licença");
  assert.ok(!JSON.stringify(salvo).includes("pc1"), "nem o computador");
  const z = salvo.deals.find((d) => d.investida === "Empresa Z");
  assert.equal(z.fonte, ""); assert.equal(z.estimado, true, "link inválido vira estimativa");
});

await t("cópias: só quem monta a base lê; PEBASE_CONTRIB=off desliga", async () => {
  let r = await call("/v1/pebase/contrib?mes=" + mes, null, { "X-License-Key": CLI }, "GET");
  assert.equal(r.status, 404);
  r = await call("/v1/pebase/contrib?mes=" + mes, null, { "X-License-Key": MONTA }, "GET");
  assert.equal(r.status, 200); assert.equal(r.data.itens.length, 1); assert.equal(r.data.itens[0].deals[0].investida, "Empresa Y");
  env.PEBASE_CONTRIB = "off";
  r = await call("/v1/pebase/contribuir", { key: CLI, machine: "pc1", token: pesquisa, deals: [] });
  assert.equal(r.data.off, true);
  delete env.PEBASE_CONTRIB;
});

console.log(`\n${ok} testes da Base de Investidas PE passaram`);
