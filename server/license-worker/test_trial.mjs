// Teste local das travas do teste grátis NA WEB e de que o teste do app não mudou (sem rede, sem chave real): node test_trial.mjs
// KV em memória; registros públicos do domínio (DNS e RDAP) e envio de e-mail simulados (fetch falso).
import assert from "node:assert/strict";
import worker from "./worker.js";

const store = new Map();
const KV = {
  async get(k) { return store.has(k) ? store.get(k) : null; },
  async put(k, v) { store.set(k, String(v)); },
  async delete(k) { store.delete(k); },
  async list({ prefix = "" } = {}) { return { keys: [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })), list_complete: true }; },
};
const kp = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const pk = Buffer.from(await crypto.subtle.exportKey("pkcs8", kp.privateKey)).toString("base64");
const SECRET = "segredo-do-gateway";
const baseEnv = { LICENSES: KV, SIGNING_KEY: pk, ADMIN_TOKEN: "adm", AI_PROVIDER_KEY: "k", RESEND_API_KEY: "r", NOTIFY_TO: "dono@sf.test", WEB_GATEWAY_SECRET: SECRET };
let env = { ...baseEnv };

const mails = [];
let lookups = [], dns = {}, rdap = {}, dnsFora = [], rdapFora = false;
const MX = (...hosts) => ({ Status: 0, Answer: hosts.map((h, i) => ({ type: 15, data: (i + 1) * 10 + " " + h + "." })) });
const TITULAR = (...docs) => ({ events: [{ eventAction: "registration", eventDate: new Date().toISOString() }],     // registrado agora
  entities: docs.length ? [{ roles: ["registrant"], publicIds: docs }, { roles: ["technical"], publicIds: [] }] : [] });
const CPF = { type: "cpf", identifier: "***.123.456-**" }, CNPJ = { type: "cnpj", identifier: "11.222.333/0001-81" };
const FILIAL = { type: "cnpj", identifier: "11.222.333/0002-62" }, CNPJ2 = { type: "cnpj", identifier: "11.444.777/0001-61" };
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url.includes("api.resend.com")) { mails.push(JSON.parse(init.body)); return Response.json({ id: "m" }); }
  if (url.includes("cloudflare-dns.com") || url.includes("dns.google")) {
    lookups.push(url);
    if (dnsFora.includes(url.includes("dns.google") ? "google" : "cloudflare")) throw new Error("fora do ar");
    return Response.json(dns[new URL(url).searchParams.get("name")] || MX("aspmx.l.google.com"));
  }
  if (url.includes("rdap")) {
    lookups.push(url);
    if (rdapFora) throw new Error("fora do ar");
    const a = rdap[url.split("/domain/")[1]] || TITULAR();
    return a === 404 ? new Response("", { status: 404 }) : Response.json(a);
  }
  if (url.includes("api.anthropic.com")) return Response.json({ id: "x", usage: { input_tokens: 1000, output_tokens: 100 }, content: [] });
  if (url.includes("disposable")) {                       // listas públicas de e-mail descartável, simuladas
    listasPedidas.push(url);
    if (listasFora) throw new Error("fora do ar");
    return new Response(url.includes("github.io") ? listaGrande : listaPequena);
  }
  return realFetch(url, init);
};
const muitos = Array.from({ length: 6000 }, (_, i) => "lixo" + i + ".example");
let listaGrande = ["# comentário", "en2ch.com", "gmail.com", "mergedesk.com.br", "Caixa-Rapida.NET", "nao é domínio", ...muitos].join("\r\n");
let listaPequena = ["outra-temp.org"].join("\n"), listasFora = false, listasPedidas = [];

const waits = [], ctx = { waitUntil: (p) => waits.push(p) };
let ipSeq = 0;
async function call(path, body, headers = {}, method = "POST") {
  const r = await worker.fetch(new Request("https://api.test" + path, { method, headers: { "content-type": "application/json",
    "cf-connecting-ip": "198.18." + (++ipSeq >> 8) + "." + (ipSeq & 255), ...headers }, body: method === "POST" ? JSON.stringify(body) : undefined }), env, ctx);
  await Promise.all(waits.splice(0));
  return { status: r.status, d: await r.json().catch(() => ({})) };
}
const admin = (path, body) => worker.fetch(new Request("https://api.test/admin/api/" + path, { method: "POST", headers: { Authorization: "Bearer adm", "content-type": "application/json" },
  body: JSON.stringify(body) }), env, ctx).then(async (r) => ({ status: r.status, d: await r.json() }));
let seq = 0;
const GW = { "x-web-secret": SECRET };
/** O que o servidor da versão web manda: o e-mail já confirmado pelo login, o id da conta e o IP de quem pediu. */
const web = (over = {}, ip = "200.1." + (seq >> 8) + "." + (seq & 255)) =>
  call("/v1/web/trial", { name: "Ana Lima", email: "ana@empresa" + (++seq) + ".com.br", fund: "Fundo", machine: "web:conta" + seq + "abcdef", client_ip: ip, ...over }, GW);
const pc = (over = {}) => call("/v1/trial", { machine: "pc" + (++seq), machine_name: "PC", name: "Ana Lima", email: "ana@pc" + seq + ".com.br", fund: "Fundo", version: "1.9.14", ...over });
const licKeys = () => [...store.keys()].filter((k) => k.startsWith("lic:"));
const reset = () => { store.clear(); mails.length = 0; env = { ...baseEnv }; lookups = []; dns = {}; rdap = {}; dnsFora = []; rdapFora = false; };
const historico = (key) => JSON.stringify(JSON.parse(store.get("lic:" + key)).history);

let passed = 0;
async function t(name, fn) { reset(); await fn(); passed++; console.log("ok - " + name); }

// ---------------------------------------------------------------- o app continua igual
await t("app: mesmas regras de sempre, sem conferir o domínio e sem limite por IP ou por dia", async () => {
  env.TRIAL_JSON = JSON.stringify({ new_per_day: 0, ip_per_30d: 0 });
  for (const email of ["a@gmail.com", "b@mailinator.com", "c@acme.com.br", "d@acme.com.br"]) {
    const r = await pc({ email });
    assert.equal(r.status, 200, email); assert.ok(r.d.token && r.d.key);
    assert.equal(JSON.parse(store.get("lic:" + r.d.key)).channel, undefined);
  }
  assert.equal(mails.length, 0); assert.equal(lookups.length, 0);
  assert.ok(![...store.keys()].some((k) => k.startsWith("trialip:") || k.startsWith("trialday:")));
});

await t("app: um teste por computador e por e-mail, com as mesmas respostas", async () => {
  const a = await pc({ machine: "m1", email: "ana@acme.com.br" });
  const again = await pc({ machine: "m1", email: "outra@acme.com.br" });
  assert.equal(again.d.existing, true); assert.equal(again.d.key, a.d.key);
  const dup = await pc({ machine: "m2", email: "ana@acme.com.br" });
  assert.equal(dup.status, 409);
  assert.equal(dup.d.error, "Este e-mail já usou o teste grátis. Para continuar, assine o MergeDesk ou fale com a nossa equipe.");
  assert.ok((await pc({ machine: "m3", email: "a.na@gmail.com" })).d.token);
  assert.ok((await pc({ machine: "m4", email: "ana@gmail.com" })).d.token, "no app, o Gmail com outros pontos segue valendo como antes");
});

await t("app: as análises do teste não entram no teto diário da web", async () => {
  env.TRIAL_JSON = JSON.stringify({ analyses_per_day: 0, usd_per_day: 0 });
  const r = await pc({ machine: "m1", email: "ana@acme.com.br" });
  assert.ok((await call("/v1/ai/start", { key: r.d.key, machine: "m1", kind: "analise" })).d.token);
  assert.ok(![...store.keys()].some((k) => k.startsWith("trialday:")));
});

// ---------------------------------------------------------------- app 1.9.18: código por e-mail antes de liberar o teste
const NOVO = "1.9.18";
const pedirCodigo = (over = {}) => call("/v1/trial/codigo", { machine: "n1", machine_name: "PC", name: "Ana Lima", email: "ana@acme.com.br", fund: "Fundo", version: NOVO, ...over });
const codigoDoEmail = (para) => { const m = [...mails].reverse().find((x) => x.to[0] === para); return m && (m.text.match(/\b(\d{6})\b/) || [])[1]; };
const voltarNoTempo = (email, s) => { const k = "trialcode:" + email, r = JSON.parse(store.get(k)); r.sent -= s * 1000; store.set(k, JSON.stringify(r)); };

await t("app novo: sem código não libera; o código chega por e-mail e libera uma vez", async () => {
  const sem = await pc({ machine: "n1", email: "ana@acme.com.br", version: NOVO });
  assert.equal(sem.status, 400); assert.equal(sem.d.code, "codigo_ausente");
  const r = await pedirCodigo();
  assert.equal(r.status, 200); assert.equal(r.d.code_sent, true);
  const m = mails.find((x) => x.to[0] === "ana@acme.com.br");
  assert.ok(m && /liberar o teste/.test(m.subject) && m.reply_to === "contato@mergedesk.com.br" && m.html.includes("ana@acme.com.br"));
  const cod = codigoDoEmail("ana@acme.com.br");
  assert.match(cod, /^\d{6}$/);
  assert.ok(!JSON.stringify([...store.values()]).includes(cod), "o código não fica guardado, só a marca dele");
  const errado = await pc({ machine: "n1", email: "ana@acme.com.br", version: NOVO, code: cod === "000000" ? "111111" : "000000" });
  assert.equal(errado.d.code, "codigo_errado");
  const outroPc = await pc({ machine: "n2", email: "ana@acme.com.br", version: NOVO, code: cod });
  assert.equal(outroPc.d.code, "codigo_errado", "o código vale só no computador que pediu");
  const ok = await pc({ machine: "n1", email: "ana@acme.com.br", version: NOVO, code: cod.slice(0, 3) + " " + cod.slice(3) });
  assert.equal(ok.status, 200); assert.ok(ok.d.token && ok.d.key);
  assert.ok(!store.has("trialcode:ana@acme.com.br"), "usado, o código some");
  const de_novo = await pc({ machine: "n1", email: "ana@acme.com.br", version: NOVO });
  assert.equal(de_novo.d.existing, true, "reinstalar no mesmo computador devolve o teste, sem código");
  assert.equal((await pedirCodigo()).d.code_sent, false);
  assert.equal((await pedirCodigo({ machine: "n9" })).d.code, "email_usado", "e-mail que já usou não recebe código");
});

await t("app novo: cinco tentativas, espera entre envios e teto por dia", async () => {
  await pedirCodigo();
  const cod = codigoDoEmail("ana@acme.com.br");
  for (let i = 0; i < 5; i++) assert.equal((await pc({ machine: "n1", email: "ana@acme.com.br", version: NOVO, code: "999999" === cod ? "888888" : "999999" })).d.code, "codigo_errado");
  assert.equal((await pc({ machine: "n1", email: "ana@acme.com.br", version: NOVO, code: cod })).d.code, "codigo_expirado", "depois de 5 erros, nem o certo vale");
  const cedo = await pedirCodigo();
  assert.equal(cedo.status, 200, "o registro sumiu junto com as tentativas");
  const rapido = await pedirCodigo();
  assert.equal(rapido.status, 429); assert.equal(rapido.d.code, "aguarde"); assert.match(rapido.d.error, /aguarde \d+ segundos/);
  for (let i = 0; i < 3; i++) { voltarNoTempo("ana@acme.com.br", 61); assert.equal((await pedirCodigo()).d.code_sent, true); }
  voltarNoTempo("ana@acme.com.br", 61);
  assert.equal((await pedirCodigo()).d.code, "limite_dia");
  assert.equal(mails.filter((x) => x.to[0] === "ana@acme.com.br").length, 5);
  const velho = JSON.parse(store.get("trialcode:ana@acme.com.br")); velho.exp = Date.now() - 1; store.set("trialcode:ana@acme.com.br", JSON.stringify(velho));
  assert.equal((await pc({ machine: "n1", email: "ana@acme.com.br", version: NOVO, code: codigoDoEmail("ana@acme.com.br") })).d.code, "codigo_expirado");
});

await t("app novo: sem e-mail enviado não fica código; versões antigas seguem sem código até a chave TRIAL_CODE_ALL", async () => {
  env.RESEND_API_KEY = "";
  const r = await pedirCodigo();
  assert.equal(r.status, 502); assert.ok(!store.has("trialcode:ana@acme.com.br"));
  env.RESEND_API_KEY = "r";
  assert.ok((await pc({ machine: "v1", email: "velho@acme.com.br", version: "1.9.17" })).d.token, "o instalador de hoje continua liberando");
  assert.equal((await pc({ machine: "v4", email: "dev@acme.com.br", version: "1.9.17", code: "" })).d.code, "codigo_ausente",
    "quem manda o campo do código é o app novo, qualquer que seja a versão");
  env.TRIAL_CODE_ALL = "1";
  assert.equal((await pc({ machine: "v2", email: "velho2@acme.com.br", version: "1.9.17" })).d.code, "codigo_ausente");
  assert.equal((await pc({ machine: "v3", email: "velho3@acme.com.br" })).d.code, "codigo_ausente", "sem versão também pede");
});

// ---------------------------------------------------------------- só o servidor da web entra
await t("web: sem o segredo do servidor da web, nada é criado", async () => {
  for (const h of [{}, { "x-web-secret": "errado" }]) {
    assert.equal((await call("/v1/web/trial", { name: "A", email: "a@b.com.br", machine: "web:abcdefgh" }, h)).status, 401);
    assert.equal((await call("/v1/web/trial/pedido", { name: "Ana", email: "a@b.com.br" }, h)).status, 401);
  }
  delete env.WEB_GATEWAY_SECRET;
  assert.equal((await web()).status, 401, "sem segredo configurado no Worker, a rota fica fechada");
  assert.equal(licKeys().length, 0);
});

// ---------------------------------------------------------------- registro único
await t("registro único: quem testou no app não testa na web, e vice-versa", async () => {
  await pc({ machine: "m1", email: "ana.lima@gmail.com" });
  assert.equal((await web({ email: "ana.lima@gmail.com" })).d.code, "ja_usou");
  assert.equal((await web({ email: "analima@gmail.com" })).d.code, "ja_usou", "o mesmo Gmail escrito de outro jeito");
  await pc({ machine: "m2", email: "bia@firma.com.br" });
  assert.equal((await web({ email: "caio@firma.com.br" })).d.code, "dominio_usado", "a empresa já testou no app");
  store.set("triale:velho@antiga.com.br", "SFA-OLD");
  assert.equal((await web({ email: "velho@antiga.com.br" })).d.code, "ja_usou");
  assert.ok((await web({ email: "dani@nova.com.br" })).d.token);
  assert.equal((await pc({ machine: "m3", email: "dani@nova.com.br" })).status, 409, "testou na web: o app recusa");
});

// ---------------------------------------------------------------- web
await t("web: cria o teste ligado à conta; o token é assinado e a chave não ativa em computador", async () => {
  const ok = await web({ email: "ana@acme.com.br", machine: "web:conta-ana-123" });
  assert.equal(ok.d.machine, "web:conta-ana-123");
  const [body, sig] = ok.d.token.split(".");
  const vk = await crypto.subtle.importKey("raw", await crypto.subtle.exportKey("raw", kp.publicKey), { name: "Ed25519" }, false, ["verify"]);
  assert.ok(await crypto.subtle.verify({ name: "Ed25519" }, vk, Buffer.from(sig, "base64url"), Buffer.from(body, "base64url")));
  const lic = JSON.parse(store.get("lic:" + ok.d.key));
  assert.equal(lic.kind, "trial"); assert.equal(lic.channel, "web"); assert.equal(lic.trial_via, "corporativo"); assert.equal(lic.max_uses, 3);
  assert.equal((await call("/v1/activate", { key: ok.d.key, machine: "pc-qualquer" })).d.code, "outro_computador");
  assert.ok((await call("/v1/activate", { key: ok.d.key, machine: "web:conta-ana-123" })).d.token, "a própria conta ativa");
  assert.ok((await call("/v1/ai/start", { key: ok.d.key, machine: ok.d.machine, kind: "analise" })).d.token, "roda análise");
  assert.equal((await web({ machine: "pc-sem-prefixo" })).status, 400);
});

await t("web: quem volta recebe o MESMO teste, sem gastar outro", async () => {
  const a = await web({ email: "ana@acme.com.br", machine: "web:conta-ana-123" });
  const b = await web({ email: "ana@acme.com.br", machine: "web:conta-ana-123" });
  assert.equal(b.d.existing, true); assert.equal(b.d.key, a.d.key); assert.equal(b.d.machine, a.d.machine);
  assert.equal(licKeys().length, 1);
});

await t("web: um teste por domínio; colega e subdomínio da mesma empresa são barrados", async () => {
  assert.ok((await web({ email: "ana@acme.com.br" })).d.token);
  assert.equal((await web({ email: "bia@acme.com.br" })).d.code, "dominio_usado");
  assert.equal((await web({ email: "caio@mail.acme.com.br" })).d.code, "dominio_usado");
  assert.ok((await web({ email: "ana@outraempresa.com.br" })).d.token);
});

await t("web: e-mail temporário é recusado, mesmo em subdomínio; a lista cresce pela variável TRIAL_JSON", async () => {
  for (const email of ["x@mailinator.com", "x@yopmail.com", "x@abc.mailinator.com", "x@temp-mail.org", "x@duck.com", "x@mozmail.com"]) {
    const r = await web({ email });
    assert.equal(r.d.code, "email_temporario", email);
    assert.match(r.d.error, /temporário ou anônimo/);
    assert.doesNotMatch(r.d.error, /app|liberação/);
  }
  env.TRIAL_JSON = JSON.stringify({ block_domains: ["novo-temp.com"] });
  assert.equal((await web({ email: "x@novo-temp.com" })).d.code, "email_temporario");
});

await t("web: e-mail pessoal é recusado em qualquer país, sem consultar nada; a mensagem manda baixar o app, e o app aceita", async () => {
  for (const email of ["ana@gmail.com", "ana@googlemail.com", "ana@hotmail.com", "ana@hotmail.pt", "ana@outlook.com.br", "ana@yahoo.co.uk",
    "ana@live.com.pt", "ana@uol.com.br", "ana@terra.com.br", "ana@icloud.com", "ana@proton.me"]) {
    const r = await web({ email });
    assert.equal(r.d.code, "email_pessoal", email);
    assert.match(r.d.error, /só funciona no app para Windows, não no navegador\. Baixe o app/);
    assert.doesNotMatch(r.d.error, /liberação/);
  }
  assert.equal(lookups.length, 0); assert.equal(licKeys().length, 0);
  assert.ok((await pc({ machine: "m1", email: "ana@gmail.com" })).d.token, "recusado na web, o mesmo e-mail testa no app");
});

await t("web: recusa o domínio que recebe e-mail por um serviço temporário; sem servidor de e-mail, quem barra é o login", async () => {
  dns["disfarcado.com.br"] = MX("mail.mailinator.com");
  assert.equal((await web({ email: "a@disfarcado.com.br" })).d.code, "email_temporario");
  env.TRIAL_JSON = JSON.stringify({ block_domains: ["servidor-suspeito.net"] });
  dns["outro.com.br"] = MX("mx1.servidor-suspeito.net");
  assert.equal((await web({ email: "a@outro.com.br" })).d.code, "email_temporario");
  dns["semservidor.com.br"] = { Status: 0 };
  dns["naoexiste.com.br"] = { Status: 3 };
  dns["recusa.com.br"] = { Status: 0, Answer: [{ type: 15, data: "0 ." }] };
  for (const d of ["semservidor", "naoexiste", "recusa"]) assert.ok((await web({ email: "a@" + d + ".com.br" })).d.token, d);
  lookups = [];
  assert.ok((await web({ email: "a@mail.firma.com.br" })).d.token);
  assert.ok(lookups.some((u) => u.includes("name=mail.firma.com.br")), "o e-mail é de mail.firma.com.br: é ele que se confere");
  assert.ok(lookups.some((u) => u.endsWith("rdap.registro.br/domain/firma.com.br")), "o registro é o do domínio principal");
});

await t("web: domínio em CPF passa, um teste por domínio, e nada do CPF fica gravado", async () => {
  rdap["pessoa.com.br"] = TITULAR(CPF);
  const r = await web({ email: "a@pessoa.com.br" });
  assert.ok(r.d.token);
  assert.equal(JSON.parse(store.get("lic:" + r.d.key)).trial_via, "corporativo");
  assert.equal((await web({ email: "b@pessoa.com.br" })).d.code, "dominio_usado");
  assert.ok(![...store.values()].some((v) => v.includes("123.456")), "nada do CPF fica gravado");
  assert.ok(![...store.keys()].some((k) => k.startsWith("trialc:")));
});

await t("web: no .br, um teste por CNPJ, mesmo em outra filial e outro domínio", async () => {
  rdap["novaempresa.com.br"] = TITULAR(CNPJ);
  const ok = await web({ email: "a@novaempresa.com.br" });
  assert.ok(ok.d.token, "empresa que acabou de registrar o domínio");
  assert.match(historico(ok.d.key), /domínio em CNPJ/);
  rdap["outrodominio.com.br"] = TITULAR(FILIAL);
  assert.equal((await web({ email: "b@outrodominio.com.br" })).d.code, "dominio_usado");
  rdap["terceira.com.br"] = TITULAR(CNPJ2);
  assert.ok((await web({ email: "c@terceira.com.br" })).d.token);
});

await t("web: domínio novo passa em qualquer extensão, e fora do .br não se consulta o registro", async () => {
  assert.ok((await web({ email: "a@recem.com.br" })).d.token);
  lookups = [];
  assert.ok((await web({ email: "a@recem.com" })).d.token);
  assert.ok((await web({ email: "a@fundo.io" })).d.token);
  assert.ok(!lookups.some((u) => u.includes("rdap")));
});

await t("web: fonte fora do ar não barra ninguém, e o histórico anota o que não foi conferido", async () => {
  dnsFora = ["cloudflare"];
  dns["reserva.com.br"] = MX("mail.mailinator.com");
  assert.equal((await web({ email: "a@reserva.com.br" })).d.code, "email_temporario", "sem a primeira fonte, usa a segunda");
  dnsFora = ["cloudflare", "google"]; rdapFora = true;
  const nada = await web({ email: "a@foradoar.com.br" });
  assert.match(historico(nada.d.key), /servidor de e-mail não conferido/);
  dnsFora = []; rdapFora = false; rdap["semrdap.com.br"] = 404;
  assert.ok((await web({ email: "a@semrdap.com.br" })).d.token);
  const tudo = await web({ email: "a@completo.com.br" });
  assert.doesNotMatch(historico(tudo.d.key), /não conferido/);
});

await t("web: quem é recusado não gasta o limite de rede nem o do dia", async () => {
  dns["disfarcado.com.br"] = MX("mail.mailinator.com");
  assert.equal((await web({ email: "a@disfarcado.com.br" }, "200.7.7.7")).d.code, "email_temporario");
  assert.equal((await web({ email: "a@gmail.com" }, "200.7.7.7")).d.code, "email_pessoal");
  assert.ok(![...store.keys()].some((k) => k.startsWith("trialip:") || k.startsWith("trialday:") || k.startsWith("triald:")));
});

await t("web: no máximo 3 testes novos por rede em 30 dias, sem gravar o IP; IPv6 conta pela rede", async () => {
  for (let i = 0; i < 3; i++) assert.ok((await web({ email: "a@firma" + i + ".com.br" }, "200.9.9.9")).d.token);
  assert.equal((await web({ email: "a@firma9.com.br" }, "200.9.9.9")).d.code, "ip_limite");
  assert.ok((await web({ email: "a@firma9.com.br" }, "200.9.9.10")).d.token);
  assert.ok(![...store.entries()].some(([k, v]) => k.includes("200.9.9.9") || v.includes("200.9.9.9")), "o IP não fica gravado");
  reset();
  for (let i = 0; i < 3; i++) assert.ok((await web({ email: "a@firma" + i + ".com.br" }, "2804:14c:65:abcd:" + i + "::1")).d.token);
  assert.equal((await web({ email: "b@firma9.com.br" }, "2804:14c:65:abcd:ffff::2")).d.code, "ip_limite");
});

await t("web: limite de testes novos por dia, com aviso por e-mail ao dono", async () => {
  env.TRIAL_JSON = JSON.stringify({ new_per_day: 5 });
  for (let i = 0; i < 5; i++) assert.ok((await web({ email: "a@novo" + i + ".com.br" }, "10.0.0." + i)).d.token);
  assert.ok(mails.some((m) => m.to[0] === "dono@sf.test" && /80%/.test(m.subject)));
  assert.ok(mails.some((m) => m.to[0] === "dono@sf.test" && /pausados/.test(m.subject)));
  assert.equal((await web({ email: "a@novo5.com.br" }, "10.0.0.5")).d.code, "limite_dia");
  assert.equal(mails.filter((m) => /pausados/.test(m.subject)).length, 1, "avisa uma vez só por dia");
  assert.ok((await pc({ machine: "m9", email: "z@pcnovo.com.br" })).d.token, "o app não entra nesse limite");
});

await t("web: limite de análises por dia, somando os testes da web; pagante e app seguem; falha sem gasto devolve", async () => {
  env.TRIAL_JSON = JSON.stringify({ analyses_per_day: 2 });
  const mk = (key, extra) => store.set("lic:" + key, JSON.stringify({ key, status: "active", plan: "Individual", kind: "paid", paid_until: "2099-12-31", machines: [{ id: "m-" + key }], history: [], ...extra }));
  const T = { kind: "trial", channel: "web", plan: "Teste", max_uses: 3, uses: 0 };
  mk("SFA-AAAA-AAAA-AAAA-AAAA", T); mk("SFA-BBBB-BBBB-BBBB-BBBB", T); mk("SFA-EEEE-EEEE-EEEE-EEEE", T);
  mk("SFA-CCCC-CCCC-CCCC-CCCC", {}); mk("SFA-DDDD-DDDD-DDDD-DDDD", { kind: "trial", plan: "Teste", max_uses: 3, uses: 0 });
  const start = (k) => call("/v1/ai/start", { key: k, machine: "m-" + k, kind: "analise" });
  const a1 = await start("SFA-AAAA-AAAA-AAAA-AAAA");
  assert.equal((await call("/v1/ai/end", { token: a1.d.token, ok: false })).status, 200);
  assert.ok((await start("SFA-AAAA-AAAA-AAAA-AAAA")).d.token && (await start("SFA-BBBB-BBBB-BBBB-BBBB")).d.token);
  const blocked = await start("SFA-EEEE-EEEE-EEEE-EEEE");           // outra conta: na mesma, seria a trava de uma análise por vez
  assert.equal(blocked.status, 429); assert.equal(blocked.d.code, "teste_limite_dia");
  assert.equal(JSON.parse(store.get("lic:SFA-EEEE-EEEE-EEEE-EEEE")).uses, 0, "a análise barrada não é descontada");
  assert.ok((await start("SFA-CCCC-CCCC-CCCC-CCCC")).d.token, "cliente pagante não é afetado");
  assert.ok((await start("SFA-DDDD-DDDD-DDDD-DDDD")).d.token, "teste do app não é afetado");
});

await t("web: limite de gasto de IA por dia", async () => {
  env.TRIAL_JSON = JSON.stringify({ usd_per_day: 0.001 });
  store.set("lic:SFA-AAAA-AAAA-AAAA-AAAA", JSON.stringify({ key: "SFA-AAAA-AAAA-AAAA-AAAA", kind: "trial", channel: "web", plan: "Teste", status: "active", max_uses: 3, uses: 0, paid_until: "2099-12-31", machines: [{ id: "m" }], history: [] }));
  const s = await call("/v1/ai/start", { key: "SFA-AAAA-AAAA-AAAA-AAAA", machine: "m", kind: "analise" });
  const up = await worker.fetch(new Request("https://api.test/v1/ai/v1/messages", { method: "POST", headers: { "content-type": "application/json", "x-api-key": s.d.token },
    body: JSON.stringify({ model: "x", max_tokens: 10, messages: [{ role: "user", content: "oi" }] }) }), env, ctx);
  assert.equal(up.status, 200); await up.text(); await Promise.all(waits.splice(0));
  await call("/v1/ai/end", { token: s.d.token, ok: true });
  assert.equal((await call("/v1/ai/start", { key: "SFA-AAAA-AAAA-AAAA-AAAA", machine: "m", kind: "analise" })).d.code, "teste_limite_dia");
});

await t("web: liberação manual; o pedido vira lead, o dono libera e a pessoa entra mesmo com Gmail", async () => {
  assert.equal((await call("/v1/web/trial/pedido", { name: "Caio", email: "caio@gmail.com", fund: "Search", msg: "Sou searcher" }, GW)).d.ok, true);
  assert.ok(mails.some((m) => m.to[0] === "dono@sf.test" && /Pedido de teste/.test(m.subject) && m.reply_to === "caio@gmail.com"));
  await call("/v1/web/trial/pedido", { name: "Caio", email: "caio@gmail.com" }, GW);
  assert.equal(mails.filter((m) => /Pedido de teste/.test(m.subject)).length, 1, "um pedido por dia");
  const lead = JSON.parse([...store.entries()].find(([k]) => k.startsWith("lead:"))[1]);
  assert.equal(lead.kind, "liberacao");
  assert.equal((await web({ email: "caio@gmail.com" })).d.code, "email_pessoal");
  assert.equal((await admin("trial-allow", { email: "caio@gmail.com", id: lead.id })).d.mailed, true);
  const ok = await web({ email: "caio@gmail.com" });
  assert.equal(JSON.parse(store.get("lic:" + ok.d.key)).trial_via, "liberado");
  assert.ok(!store.has("trialallow:caio@gmail.com"), "a liberação vale uma vez");
  assert.ok(!store.has("triald:gmail.com"), "o Gmail não vira domínio usado");
  assert.equal(lookups.length, 0, "liberado à mão não passa pela conferência do domínio");
  const res = await worker.fetch(new Request("https://api.test/admin/api/trial-allow", { method: "POST", body: "{}" }), env, ctx);
  assert.equal(res.status, 401, "liberar exige a senha do painel");
});

await t("site: quem escolhe o navegador fica marcado como lead da web, e o resto segue como download", async () => {
  await call("/v1/lead", { name: "Bia", fund: "Fundo", email: "bia@empresa.com.br", kind: "web" });
  await call("/v1/lead", { name: "Rui", fund: "Fundo", email: "rui@gmail.com" });
  await call("/v1/lead", { name: "Leo", fund: "Fundo", email: "leo@empresa.com.br", kind: "qualquer" });
  const leads = [...store.entries()].filter(([k]) => k.startsWith("lead:")).map(([, v]) => JSON.parse(v));
  const por = (n) => leads.find((l) => l.name === n).kind;
  assert.equal(por("Bia"), "web");
  assert.equal(por("Rui"), "download");
  assert.equal(por("Leo"), "download", "tipo desconhecido vira download");
  assert.ok(mails.some((m) => /teste grátis no navegador: Bia/.test(m.subject)));
  assert.ok(mails.some((m) => /teste grátis: Rui/.test(m.subject)));
});

await t("web: listas públicas de e-mail descartável, baixadas no primeiro uso e uma vez por semana", async () => {
  listasPedidas = [];
  const tmp = await web({ email: "ana@en2ch.com" });
  assert.equal(tmp.d.code, "email_temporario", "o domínio que passou no teste real agora é recusado");
  assert.equal(listasPedidas.length, 2, "KV vazio: baixa as duas listas na hora");
  const meta = JSON.parse(store.get("tempmail:meta"));
  assert.equal(meta.total, 6000 + 3);                      // en2ch, caixa-rapida.net, outra-temp.org e os 6000
  const lista = store.get("tempmail:lista").split("\n");
  assert.ok(lista.includes("caixa-rapida.net") && !lista.includes("gmail.com") && !lista.includes("mergedesk.com.br") && !lista.includes("nao é domínio"));
  assert.equal((await web({ email: "bia@outra-temp.org" })).d.code, "email_temporario", "a segunda lista também vale");
  assert.equal((await web({ email: "bia@sub.en2ch.com" })).d.code, "email_temporario", "subdomínio de domínio listado");
  assert.equal((await web({ email: "bia@gmail.com" })).d.code, "email_pessoal", "Gmail continua pessoal, não temporário");
  assert.ok((await web({ email: "bia@mergedesk.com.br" })).d.token, "os nossos domínios nunca são bloqueados");
  env.TRIAL_JSON = JSON.stringify({ allow_domains: ["en2ch.com"] });
  assert.ok((await web({ email: "caio@en2ch.com" })).d.token, "allow_domains no TRIAL_JSON libera um domínio que a lista errou");
  env = { ...baseEnv };
  assert.ok((await pc({ email: "app@en2ch.com" })).d.token, "no app, as regras continuam as de sempre");

  // a rotina automática: lista com mais de 7 dias é trocada; com menos, não
  listasPedidas = [];
  await worker.scheduled({}, env, ctx); await Promise.all(waits.splice(0));
  assert.equal(listasPedidas.length, 0, "lista nova não é baixada de novo");
  const velha = { ...JSON.parse(store.get("tempmail:meta")), updated: new Date(Date.now() - 8 * 86400000).toISOString() };
  store.set("tempmail:meta", JSON.stringify(velha));
  listasFora = true;
  await worker.scheduled({}, env, ctx); await Promise.all(waits.splice(0));
  assert.equal(JSON.parse(store.get("tempmail:meta")).updated, velha.updated, "fonte fora do ar: fica a lista anterior");
  assert.ok(store.get("tempmail:lista").includes("en2ch.com"));
  listasFora = false; listaGrande += "\nnova-temp.com";
  await worker.scheduled({}, env, ctx); await Promise.all(waits.splice(0));
  assert.ok(store.get("tempmail:lista").split("\n").includes("nova-temp.com"), "com mais de 7 dias, a rotina troca a lista");
  assert.notEqual(JSON.parse(store.get("tempmail:meta")).updated, velha.updated);
  const d = await (await worker.fetch(new Request("https://api.test/admin/api/licenses", { headers: { Authorization: "Bearer adm" } }), env, ctx)).json();
  assert.equal(d.temp_lista.total, 6000 + 4, "o painel mostra quantos domínios estão bloqueados");
});

await t("painel: mostra os números do dia, e o código da página continua válido", async () => {
  const d = await (await worker.fetch(new Request("https://api.test/admin/api/licenses", { headers: { Authorization: "Bearer adm" } }), env, ctx)).json();
  assert.equal(d.trial_day.max_units, 15);
  const html = await (await worker.fetch(new Request("https://api.test/admin"), env, ctx)).text();
  assert.ok(html.includes("Testes grátis na web hoje") && html.includes("Liberar teste"));
  for (const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) new Function(m[1]);
});

console.log("\n" + passed + " testes do teste grátis passaram");
