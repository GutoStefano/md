// Servidor de licenças LOCAL (o worker de verdade, KV em memória) para testar a versão web. Nada toca a produção.
import http from "node:http";
import fs from "node:fs";
import { pathToFileURL } from "node:url";
const worker = (await import(pathToFileURL("C:/Users/gutos/OneDrive/Desktop/BatisAnalyser/server/license-worker/worker.js").href)).default;
const store = new Map();
const KV = { async get(k) { return store.has(k) ? store.get(k) : null; }, async put(k, v) { store.set(k, String(v)); }, async delete(k) { store.delete(k); },
  async list({ prefix = "" } = {}) { return { keys: [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })), list_complete: true }; } };
const kp = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const pk = Buffer.from(await crypto.subtle.exportKey("pkcs8", kp.privateKey)).toString("base64");
fs.writeFileSync(process.argv[2], Buffer.from(await crypto.subtle.exportKey("raw", kp.publicKey)).toString("base64"));
const env = { LICENSES: KV, SIGNING_KEY: pk, ADMIN_TOKEN: "adm", RESEND_API_KEY: "falsa", NOTIFY_TO: "dono@sf.test", WEB_GATEWAY_SECRET: "segredo-teste", AI_PROVIDER_KEY: "falsa" };
const mails = [], realFetch = globalThis.fetch;
globalThis.fetch = async (url, init = {}) => {
  const u = String(url);
  if (u.includes("api.resend.com")) { mails.push(JSON.parse(init.body)); return Response.json({ id: "m" }); }
  // IA nunca é chamada de verdade: o teste chega até a leitura dos arquivos e para aqui.
  if (u.includes("anthropic.com")) return Response.json({ type: "error", error: { type: "invalid_request_error", message: "IA simulada" } }, { status: 400 });
  // Registros públicos do domínio, simulados: os domínios do teste não existem de verdade.
  if (u.includes("cloudflare-dns.com") || u.includes("dns.google")) return Response.json({ Status: 0, Answer: [{ type: 15, data: "10 aspmx.l.google.com." }] });
  if (u.includes("rdap")) return Response.json({ entities: [] });
  // Listas públicas de e-mail descartável: vazias aqui (o teste não depende da internet; a lista fixa do worker continua valendo).
  if (u.includes("disposable")) return new Response("");
  return realFetch(url, init);
};
http.createServer(async (req, res) => {
  if (req.url === "/_mails") { res.setHeader("content-type", "application/json"); return res.end(JSON.stringify(mails)); }
  if (req.url === "/_kv") { res.setHeader("content-type", "application/json"); return res.end(JSON.stringify(Object.fromEntries(store))); }
  const chunks = []; for await (const c of req) chunks.push(c);
  const h = {}; for (const [k, v] of Object.entries(req.headers)) if (typeof v === "string") h[k] = v;
  h["cf-connecting-ip"] = "203.0.113.7";
  const r = await worker.fetch(new Request("http://127.0.0.1:8899" + req.url, { method: req.method, headers: h, body: ["GET", "HEAD"].includes(req.method) ? undefined : Buffer.concat(chunks) }), env, { waitUntil() {} });
  res.statusCode = r.status; r.headers.forEach((v, k) => res.setHeader(k, v)); res.end(Buffer.from(await r.arrayBuffer()));
}).listen(8899, "127.0.0.1", () => console.log("harness pronto"));
