/**
 * MergeDesk — servidor de LICENÇAS + ATUALIZAÇÕES + IA INCLUÍDA (Cloudflare Worker, plano Workers Paid).
 *
 * O que ele faz
 *   - Guarda as licenças (uma por cliente) num banco KV.
 *   - O app ativa a chave no computador do cliente (limite de computadores por chave)
 *     e confere a licença ao abrir e a cada poucas horas.
 *   - A resposta é ASSINADA (Ed25519): o app confere a assinatura com a chave pública
 *     embutida nele, então ninguém consegue "fabricar" uma licença editando arquivos.
 *   - Mensalidade vencida (passada a carência) ou licença suspensa => o app trava as análises.
 *   - Entrega as atualizações do app só para licenças ativas.
 *   - Painel de controle em /admin (criar chaves, renovar, suspender, liberar computadores).
 *
 * Configuração (Worker > Settings):
 *   KV binding   LICENSES      (namespace KV criado em Storage & Databases > KV)
 *   Secret       SIGNING_KEY   chave privada Ed25519 (PKCS8, base64) — arquivo SEGREDOS_NAO_COMPARTILHE.txt
 *   Secret       ADMIN_TOKEN   senha do painel /admin — mesmo arquivo
 *   (opcional) Secret GH_TOKEN e GH_REPO  — para distribuir atualizações a partir de um repo privado do GitHub
 *   (opcional) Variáveis SALES_URL e SALES_EMAIL — link e e-mail mostrados quando o teste grátis termina
 *   (pagamento) Secret ASAAS_API_KEY (chave da API do Asaas; $aact_hmlg_ = testes, $aact_prod_ = produção)
 *               Secret ASAAS_WEBHOOK_TOKEN (o mesmo token configurado no webhook do Asaas)
 *
 * Pagamento (Asaas): /v1/checkout cria cliente + assinatura recorrente (Pix ou cartão; sem boleto). No Pix devolve
 * o QR Code (mostrado na nossa própria tela); no cartão, o link da página segura do Asaas. Quando o Asaas avisa que pagou (/v1/asaas/webhook), a licença é criada ou renovada
 * sozinha — e, se veio do teste grátis do app, a MESMA chave vira assinatura e o app destrava sozinho.
 *
 * Teste grátis: o app pede nome, e-mail e fundo e chama /v1/trial. É UM teste por computador
 * (e por e-mail), limitado a TRIAL_USES análises completas ou TRIAL_DAYS dias, o que acabar primeiro.
 * Na web, /v1/web/trial tem travas próprias contra abuso (TRIAL_JSON) e só aceita o servidor da versão web (WEB_GATEWAY_SECRET).
 * O instalador público fica em /instalador (asset MergeDesk_Setup.exe da última release).
 */

const TOKEN_DAYS = 7;          // quanto tempo o app funciona sem internet depois da última conferência
const DEFAULT_GRACE = 5;       // dias de carência depois do vencimento antes de travar
const ASSET_NAME = "BatisAnalyser.exe";   // nome do arquivo nas releases antigas do GitHub (só a busca de reserva usa)
const EXE_NAME = "MergeDesk.exe";          // nome com que o programa é entregue (o cliente nunca vê o nome antigo)
const SETUP_NAME = "MergeDesk_Setup.exe";
const LEVE_NAME = "MergeDesk_Instalador.exe";   // instalador leve (~3 MB): é o que o site entrega; baixa o completo e confere o SHA-256
const TRIAL_DAYS = 5;
const TRIAL_USES = 3;

/**
 * OFERTA (planos e preços) — lida pelo site e pelo app em /v1/offer.
 * Para mudar preço, link de pagamento ou encerrar o preço promocional SEM gerar app novo:
 * crie a variável OFFER_JSON no Worker com um JSON no mesmo formato abaixo (só os campos que quiser mudar).
 * checkout: link de pagamento de cada plano/ciclo (Asaas, Stripe, Mercado Pago...). Vazio = o pedido vira
 * lead e você manda o link de pagamento manualmente.
 */
const DEFAULT_OFFER = {
  currency: "BRL",
  founder: { active: true, label: "", note: "" },   // preço promocional (sem selo na tela)
  annual_months_free: 1,          // só para apps antigos (até 1.9.5); os novos usam annual_price de cada plano
  annual_label: "economize até 13%",
  plans: [
    { id: "searcher", name: "Individual", tagline: "Para o profissional que tria deals toda semana.", price: 690, founder_price: 690, annual_price: 600, seats: 1, analyses: 35,
      features: ["IA integrada: 35 análises por mês, sem conta ou chave de terceiros", "Análise do CIM com Scorecard, PIM e red team",
                 "Q&A ao vendedor em Excel", "Estudo setorial, Transações e valuation", "Raio-X Jurídico com todas as bases públicas disponíveis",
                 "Prospecção de empresas por CNAE e Investidas PE", "Prospecção de investidores e Lista de compradores", "Pipeline de deals com a pasta de cada empresa",
                 "1 chave de acesso (1 computador)", "Atualizações automáticas incluídas", "Suporte por e-mail"],
      checkout: { mensal: "", anual: "" } },
    { id: "fundo", name: "Fundo / Equipe", tagline: "Para dupla de searchers, analistas e investidores.", price: 2490, founder_price: 2490, annual_price: 2190, seats: 4, analyses: 115, highlight: true,
      features: ["Tudo do Individual", "IA integrada: 115 análises por mês para a equipe", "4 chaves de acesso, uma por computador",
                 "Pipeline, histórico e painel compartilhados pela equipe", "Nuvem da equipe criptografada, sem configuração", "Responsável, notas e próximos passos em cada deal",
                 "Relatório do pipeline para investidores e comitê", "Onboarding guiado de 30 min", "Suporte prioritário"],
      checkout: { mensal: "", anual: "" } },
  ],
  enterprise: { name: "Personalizado", text: "Para equipes com mais de 4 pessoas ou mais análises por mês: plano sob medida, combinado direto com a gente.", cta: "Falar com a equipe" },
  analyses_note: "Estudo setorial e Investidas PE contam como 2 análises; Enriquecimento, como 3.",
  guarantee: "Cancele quando quiser. Sem fidelidade no plano mensal.",
};
function mergeOffer(base, over) {
  if (!over || typeof over !== "object") return base;
  const out = Array.isArray(base) ? base.slice() : { ...base };
  for (const k of Object.keys(over)) {
    out[k] = over[k] && typeof over[k] === "object" && !Array.isArray(over[k]) && base && typeof base[k] === "object" && !Array.isArray(base[k])
      ? mergeOffer(base[k], over[k]) : over[k];
  }
  return out;
}
function offer(env) {
  let over = null;
  try { over = env.OFFER_JSON ? JSON.parse(env.OFFER_JSON) : null; } catch { over = null; }
  const o = { ...mergeOffer(DEFAULT_OFFER, over) };    // cópia: sem override, mergeOffer devolve o próprio padrão
  o.sales_url = env.SALES_URL || ""; o.sales_email = env.SALES_EMAIL || "";
  o.online_payment = !!env.ASAAS_API_KEY;
  return o;
}
const KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

// ------------------------------------------------------------------ utilidades
function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}
function sameStr(a, b) {
  a = String(a || ""); b = String(b || "");
  if (a.length !== b.length || !a.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}
function normKey(k) {
  const raw = String(k || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  const body = raw.startsWith("SFA") ? raw.slice(3) : raw;
  if (body.length !== 16) return "";
  return "SFA-" + body.match(/.{4}/g).join("-");
}
function newKey() {
  const b = new Uint8Array(16); crypto.getRandomValues(b);
  let s = ""; for (const x of b) s += KEY_ALPHABET[x % KEY_ALPHABET.length];
  return "SFA-" + s.match(/.{4}/g).join("-");
}
const nowS = () => Math.floor(Date.now() / 1000);
const todayISO = () => new Date().toISOString().slice(0, 10);
function isoDate(s) { return /^\d{4}-\d{2}-\d{2}$/.test(String(s || "")) ? String(s) : ""; }
function endOfDayS(iso) { return Math.floor(Date.parse(iso + "T23:59:59-03:00") / 1000); } // fim do dia, horário de Brasília
function addMonths(iso, n) {
  const [y, m, d] = iso.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1 + n, 1));
  const last = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth() + 1, 0)).getUTCDate();
  t.setUTCDate(Math.min(d, last));
  return t.toISOString().slice(0, 10);
}
function b64(bytes) { let s = ""; for (const x of new Uint8Array(bytes)) s += String.fromCharCode(x); return btoa(s); }
function b64url(bytes) { return b64(bytes).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
function unb64(s) { const bin = atob(s); const out = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i); return out; }

// ------------------------------------------------------------------ banco (KV)
async function getLic(env, key) {
  if (!key) return null;
  const v = await env.LICENSES.get("lic:" + key);
  return v ? JSON.parse(v) : null;
}
async function putLic(env, lic) {
  lic.updated_at = new Date().toISOString();
  lic.history = (lic.history || []).slice(-60);
  await env.LICENSES.put("lic:" + lic.key, JSON.stringify(lic));
}
// Grupo = chaves de um mesmo cliente/assinatura (uma chave por computador)
const MAX_TRANSFERS_30D = 2;              // trocas de computador por chave em 30 dias (além da 1ª ativação)
async function groupKeys(env, lic) {
  if (!lic.group) return [lic.key];
  try { const v = JSON.parse((await env.LICENSES.get("group:" + lic.group)) || "[]"); return v.length ? v : [lic.key]; } catch { return [lic.key]; }
}
async function saveGroup(env, gid, keys) { await env.LICENSES.put("group:" + gid, JSON.stringify(keys)); }
async function groupLics(env, lic) {
  const keys = await groupKeys(env, lic);
  const all = await Promise.all(keys.map((k) => (k === lic.key ? lic : getLic(env, k))));
  return all.filter(Boolean);
}
async function newMember(env, base, gid, index) {
  let k = newKey(); while (await getLic(env, k)) k = newKey();
  const lic = { key: k, kind: base.kind || "paid", customer: base.customer, contact: base.contact || "", email: base.email || "",
    plan: base.plan, price: 0, seats: 1, grace_days: base.grace_days ?? DEFAULT_GRACE, notes: "", status: base.status || "active",
    paid_until: base.paid_until || "", group: gid, machines: [], created_at: new Date().toISOString(), history: [] };
  if (base.billing) lic.billing = base.billing;
  logEv(lic, "chave criada", "chave " + index + " do grupo");
  await putLic(env, lic);
  return lic;
}
/** Garante que o grupo da licença base tenha pelo menos n chaves. Devolve as licenças do grupo. */
async function ensureGroup(env, base, n) {
  if (!base.group) { base.group = "grp_" + base.key.replace(/[^A-Z0-9]/g, "").toLowerCase(); await saveGroup(env, base.group, [base.key]); }
  if ((+base.seats || 1) > 1) { base.seats = 1; base.machines = (base.machines || []).slice(0, 1); }   // modelo antigo (1 chave, N PCs) -> 1 por PC
  await putLic(env, base);
  const keys = await groupKeys(env, base);
  if (!keys.includes(base.key)) keys.unshift(base.key);
  while (keys.length < n) { const m = await newMember(env, base, base.group, keys.length + 1); keys.push(m.key); }
  await saveGroup(env, base.group, keys);
  return groupLics(env, base);
}

function logEv(lic, ev, detail) { (lic.history = lic.history || []).push({ ts: new Date().toISOString(), ev, detail: detail || "" }); }

/** Situação da licença agora. */
function state(lic, t = nowS()) {
  if (lic.kind === "trial") return trialState(lic, t);
  const grace = Number.isFinite(+lic.grace_days) ? +lic.grace_days : DEFAULT_GRACE;
  const paidEnd = lic.paid_until ? endOfDayS(lic.paid_until) : 0;
  const graceEnd = paidEnd + grace * 86400;
  const base = { paid_end: paidEnd, grace_end: graceEnd };
  if (lic.status === "suspended") return { ...base, ok: false, code: "suspensa", label: "Suspensa",
    msg: "Esta licença está suspensa. Fale com o suporte do MergeDesk para reativar." };
  if (lic.status === "canceled") return { ...base, ok: false, code: "cancelada", label: "Cancelada",
    msg: "Esta licença foi cancelada." };
  if (t <= paidEnd) return { ...base, ok: true, code: "em_dia", label: "Em dia", days_left: Math.floor((paidEnd - t) / 86400) };
  if (t <= graceEnd) return { ...base, ok: true, code: "carencia", label: "Em carência",
    days_left: Math.floor((graceEnd - t) / 86400),
    msg: "A mensalidade venceu. Regularize o pagamento para não ter o acesso bloqueado." };
  return { ...base, ok: false, code: "vencida", label: "Vencida",
    msg: "A mensalidade está vencida e o acesso foi bloqueado. Regularize o pagamento para voltar a usar." };
}

function trialState(lic, t) {
  const end = lic.paid_until ? endOfDayS(lic.paid_until) : 0;
  const max = +lic.max_uses || TRIAL_USES, used = +lic.uses || 0;
  const base = { paid_end: end, grace_end: end, trial: true, uses: used, max_uses: max, uses_left: Math.max(0, max - used) };
  if (lic.status === "suspended" || lic.status === "canceled")
    return { ...base, ok: false, code: "teste_encerrado", label: "Teste encerrado", msg: "Seu teste terminou. Assine o MergeDesk para continuar usando." };
  if (used >= max) return { ...base, ok: false, code: "teste_encerrado", label: "Teste encerrado",
    msg: "Seu teste terminou: você usou as " + max + " análises do período grátis. Assine o MergeDesk para continuar usando." };
  if (t > end) return { ...base, ok: false, code: "teste_encerrado", label: "Teste encerrado",
    msg: "Seu teste de " + TRIAL_DAYS + " dias terminou. Assine o MergeDesk para continuar usando." };
  return { ...base, ok: true, code: "teste", label: "Em teste", days_left: Math.floor((end - t) / 86400) };
}

// ------------------------------------------------------------------ assinatura
let _signKey = null;
async function signingKey(env) {
  if (!_signKey) _signKey = await crypto.subtle.importKey("pkcs8", unb64(env.SIGNING_KEY), { name: "Ed25519" }, false, ["sign"]);
  return _signKey;
}
async function makeToken(env, lic, machine) {
  const t = nowS(), st = state(lic, t);
  const payload = {
    v: 1, k: lic.key, m: machine, st: st.ok ? "active" : st.code, phase: st.code,
    cu: lic.customer || "", pl: lic.plan || "", pu: lic.paid_until || "", ge: st.grace_end,
    msg: st.msg || "", iat: t,
    tr: st.trial ? 1 : 0, ux: st.max_uses || 0, ul: st.uses_left ?? null,
    su: env.SALES_URL || "", se: env.SALES_EMAIL || "",
    em: lic.email || "", ct: lic.contact || "",
    exp: st.ok ? Math.min(t + TOKEN_DAYS * 86400, st.grace_end) : t + TOKEN_DAYS * 86400,
  };
  const body = new TextEncoder().encode(JSON.stringify(payload));
  const sig = await crypto.subtle.sign({ name: "Ed25519" }, await signingKey(env), body);
  return b64url(body) + "." + b64url(sig);
}

// ------------------------------------------------------------------ rotas do app
async function readBody(request) { try { return await request.json(); } catch { return {}; } }

async function apiActivate(request, env) {
  const b = await readBody(request);
  const key = normKey(b.key), machine = String(b.machine || "").slice(0, 64);
  if (!key) return json({ error: "Chave em formato inválido. Ela tem o formato SFA-XXXX-XXXX-XXXX-XXXX." }, 400);
  if (!machine) return json({ error: "Identificação do computador ausente." }, 400);
  const lic = await getLic(env, key);
  if (!lic) return json({ error: "Chave não encontrada. Confira se digitou certo." }, 404);
  if (lic.status === "canceled") return json({ error: "Esta licença foi cancelada." }, 403);
  lic.machines = lic.machines || [];
  let m = lic.machines.find((x) => x.id === machine);
  if (!m) {
    const seats = Math.max(1, +lic.seats || 1);   // chaves novas: sempre 1 (uma chave = um computador)
    if (lic.machines.length >= seats) {
      logEv(lic, "tentativa bloqueada", "outro computador: " + String(b.name || machine.slice(0, 8)).slice(0, 40));
      await putLic(env, lic);
      return json({ error: "Esta chave já está ativada em outro computador. Cada chave funciona em um único computador. " +
        "Se você trocou de computador, envie um e-mail para " + (env.SALES_EMAIL || "contato@mergedesk.com.br") +
        " com a sua chave para transferirmos a licença.", code: "outro_computador" }, 409);
    }
    const since = Date.now() - 30 * 86400000;
    const recent = (lic.activations || []).filter((ts) => Date.parse(ts) > since);
    if (lic.kind !== "trial" && recent.length >= MAX_TRANSFERS_30D + 1)
      return json({ error: "Esta chave atingiu o limite de trocas de computador deste mês. Fale com o suporte para liberar." }, 429);
    m = { id: machine, name: String(b.name || "").slice(0, 60), first_seen: new Date().toISOString() };
    lic.machines.push(m);
    lic.activations = recent.concat([m.first_seen]).slice(-10);
    logEv(lic, "ativação", m.name || machine.slice(0, 8));
  }
  m.last_seen = new Date().toISOString(); m.version = String(b.version || "").slice(0, 20);
  lic.last_seen = m.last_seen;
  await putLic(env, lic);
  return json({ token: await makeToken(env, lic, machine) });
}

async function apiCheck(request, env) {
  const b = await readBody(request);
  const key = normKey(b.key), machine = String(b.machine || "").slice(0, 64);
  const lic = await getLic(env, key);
  if (!lic) return json({ error: "Licença não encontrada.", code: "inexistente" }, 404);
  const m = (lic.machines || []).find((x) => x.id === machine);
  if (!m) return json({ error: "Este computador foi desvinculado da licença. Ative a chave novamente.", code: "desvinculado" }, 409);
  // pagamento do teste ainda pendente? confere direto no Asaas (rede de segurança se o webhook atrasar/falhar)
  if (lic.kind === "trial") {
    const oid = await env.LICENSES.get("pendkey:" + lic.key);
    if (oid) {
      const ov = await env.LICENSES.get("order:" + oid);
      if (ov) { const o = await reconcile(env, JSON.parse(ov)); if (o.status === "paid") return apiCheckFresh(env, key, machine, b); }
    }
  }
  // renovação: perto de vencer e com assinatura no Asaas? confere se o pagamento do mês já entrou
  if (lic.kind === "paid" && lic.billing && lic.billing.subscription && lic.paid_until && lic.paid_until <= isoPlusDays(2)) {
    if (await renewCheck(env, lic)) return apiCheckFresh(env, key, machine, b);
  }
  const ver = String(b.version || m.version || "").slice(0, 20);
  if (!m.last_seen || Date.now() - Date.parse(m.last_seen) > 30 * 60 * 1000 || ver !== m.version) {
    m.last_seen = new Date().toISOString(); m.version = ver; lic.last_seen = m.last_seen;
    await putLic(env, lic);
  }
  return json({ token: await makeToken(env, lic, machine) });
}
async function apiCheckFresh(env, key, machine, b) {
  const lic = await getLic(env, key);
  const m = (lic.machines || []).find((x) => x.id === machine);
  if (!m) return json({ error: "Este computador foi desvinculado da licença. Ative a chave novamente.", code: "desvinculado" }, 409);
  m.last_seen = new Date().toISOString(); m.version = String(b.version || m.version || "").slice(0, 20); lic.last_seen = m.last_seen;
  await putLic(env, lic);
  return json({ token: await makeToken(env, lic, machine) });
}

// ------------------------------------------------------------------ teste grátis no APP: código por e-mail (desde a 1.9.18)
// O app pede o código em /v1/trial/codigo e o manda junto no /v1/trial: prova que a caixa postal é da pessoa. As regras do teste
// continuam as mesmas (um por computador e por e-mail; e-mail pessoal vale). O mesmo computador que já tem teste não precisa de
// código: o /v1/trial devolve o teste dele. Versões até 1.9.17 seguem sem código até a variável TRIAL_CODE_ALL = "1" no Worker.
const TRIAL_CODE_MIN_VERSION = "1.9.18";
const TRIAL_CODE_TTL = 15 * 60, TRIAL_CODE_GAP = 60, TRIAL_CODE_DAY = 5, TRIAL_CODE_TRIES = 5;
const EMAIL_USADO = "Este e-mail já usou o teste grátis. Para continuar, assine o MergeDesk ou fale com a nossa equipe.";

function versionAtLeast(v, min) {
  const a = String(v || "").split(".").map((n) => parseInt(n, 10) || 0), b = min.split(".").map(Number);
  for (let i = 0; i < b.length; i++) if ((a[i] || 0) !== b[i]) return (a[i] || 0) > b[i];
  return true;
}
// O app que conhece o código sempre manda o campo `code` (mesmo vazio); os antigos não mandam.
const trialCodeRequired = (env, b) => env.TRIAL_CODE_ALL === "1" || Object.prototype.hasOwnProperty.call(b, "code")
  || versionAtLeast(b.version, TRIAL_CODE_MIN_VERSION);
async function trialCodeHash(env, email, code) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode("codigo-teste:" + (env.SIGNING_KEY || "sfa")), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(email + ":" + code));
  return Array.from(new Uint8Array(sig)).map((x) => x.toString(16).padStart(2, "0")).join("");
}
function trialInput(b) {
  const machine = String(b.machine || "").slice(0, 64);
  const name = String(b.name || "").trim().slice(0, 80), email = String(b.email || "").trim().toLowerCase().slice(0, 120);
  const fund = String(b.fund || "").trim().slice(0, 120);
  if (!machine) return { err: json({ error: "Identificação do computador ausente." }, 400) };
  if (name.length < 2) return { err: json({ error: "Informe seu nome." }, 400) };
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return { err: json({ error: "Informe um e-mail válido." }, 400) };
  return { machine, name, email, fund };
}
function trialCodeMail(code, email) {
  const html = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Seu código para liberar o teste do MergeDesk</title></head>
<body style="margin:0;padding:0;background-color:#EEF1EF;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:#EEF1EF;font-size:1px;line-height:1px;">Use este código no app para liberar o teste grátis. Ele vale por 15 minutos.</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#EEF1EF;"><tr><td align="center" style="padding:32px 16px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:520px;">
<tr><td style="padding:0 4px 18px;"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
<td style="padding-right:11px;vertical-align:middle;"><img src="https://mergedesk.com.br/assets/favicon-192.png" width="42" height="42" alt="" style="display:block;width:42px;height:42px;border:0;border-radius:10px;"></td>
<td style="vertical-align:middle;"><div style="font-family:Georgia,'Times New Roman',serif;font-size:21px;line-height:24px;font-weight:bold;color:#2E3A44;">MergeDesk</div>
<div style="font-family:Arial,Helvetica,sans-serif;font-size:9px;line-height:14px;letter-spacing:1.6px;color:#7E939C;">FINANCIAL MARKET INTELLIGENCE</div></td></tr></table></td></tr>
<tr><td style="padding:32px 32px 28px;background-color:#FDFCF9;border:1px solid #DDE4E1;border-radius:16px;font-family:Arial,Helvetica,sans-serif;color:#2E3A44;">
<h1 style="margin:0 0 10px;font-family:Georgia,'Times New Roman',serif;font-size:24px;line-height:30px;font-weight:bold;color:#2E3A44;">Seu código para liberar o teste</h1>
<p style="margin:0 0 22px;font-size:15px;line-height:23px;color:#4C5F6B;">Digite o código abaixo no app do MergeDesk para liberar o teste grátis com o <span style="white-space:nowrap;">e-mail</span> <strong style="color:#2E3A44;">${escHtml(email)}</strong>.</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr><td align="center" style="padding:20px 12px 18px;background-color:#EEF1EF;border:1px solid #DDE4E1;border-radius:12px;">
<div style="font-family:Consolas,'Courier New',monospace;font-size:36px;line-height:42px;font-weight:bold;letter-spacing:9px;color:#2E3A44;">${code}</div>
<div style="margin-top:6px;font-size:13px;line-height:19px;color:#4C5F6B;">Vale por 15 minutos e só pode ser usado uma vez.</div></td></tr></table>
<p style="margin:24px 0 8px;font-size:14px;line-height:21px;color:#4C5F6B;"><strong style="color:#2E3A44;">Não pediu este código?</strong> Pode ignorar este e-mail. Sem o código, ninguém libera o teste com o seu e-mail.</p>
<p style="margin:0;font-size:14px;line-height:21px;color:#4C5F6B;"><strong style="color:#2E3A44;">Não compartilhe este código.</strong> A equipe do MergeDesk nunca pede o código por telefone, e-mail ou WhatsApp.</p>
</td></tr>
<tr><td align="center" style="padding:20px 8px 0;font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:19px;color:#7E939C;">Precisa de ajuda? Escreva para <a href="mailto:contato@mergedesk.com.br" style="color:#4C5F6B;text-decoration:underline;">contato@mergedesk.com.br</a><br>
<a href="https://mergedesk.com.br" style="color:#7E939C;text-decoration:none;">mergedesk.com.br</a> · CNPJ 67.715.244/0001-21</td></tr>
</table></td></tr></table></body></html>`;
  const text = [`Seu código para liberar o teste do MergeDesk: ${code}`, "", `Digite este código no app para liberar o teste grátis com o e-mail ${email}.`,
    "Ele vale por 15 minutos e só pode ser usado uma vez.", "", "Não pediu este código? Pode ignorar este e-mail.",
    "Não compartilhe este código: a equipe do MergeDesk nunca pede o código por telefone, e-mail ou WhatsApp.", "",
    "Dúvidas: contato@mergedesk.com.br", "mergedesk.com.br · CNPJ 67.715.244/0001-21"].join("\n");
  return { html, text };
}

async function apiTrialCode(request, env) {
  const b = await readBody(request), inp = trialInput(b);
  if (inp.err) return inp.err;
  const { machine, email } = inp;
  if (await env.LICENSES.get("trialm:" + machine)) return json({ code_sent: false });     // o teste deste computador volta sem código
  if (await env.LICENSES.get("triale:" + email)) return json({ error: EMAIL_USADO, code: "email_usado" }, 409);
  const k = "trialcode:" + email, now = Date.now();
  let prev = null;
  try { prev = JSON.parse((await env.LICENSES.get(k)) || "null"); } catch {}
  if (prev && now - prev.sent < TRIAL_CODE_GAP * 1000) {
    const s = Math.ceil((TRIAL_CODE_GAP * 1000 - (now - prev.sent)) / 1000);
    return json({ error: `Um código acabou de ser enviado. Confira o seu e-mail (e a caixa de spam) ou aguarde ${s} segundos para pedir outro.`, code: "aguarde" }, 429);
  }
  const dk = "trialcoded:" + email + ":" + new Date(now).toISOString().slice(0, 10), enviados = +((await env.LICENSES.get(dk)) || 0);
  if (enviados >= TRIAL_CODE_DAY)
    return json({ error: "Muitos códigos pedidos hoje para este e-mail. Tente de novo amanhã ou fale com a nossa equipe.", code: "limite_dia" }, 429);
  const code = String(crypto.getRandomValues(new Uint32Array(1))[0] % 1000000).padStart(6, "0");
  await env.LICENSES.put(k, JSON.stringify({ h: await trialCodeHash(env, email, code), m: machine, sent: now, exp: now + TRIAL_CODE_TTL * 1000, tries: 0 }),
    { expirationTtl: TRIAL_CODE_TTL });
  const { html, text } = trialCodeMail(code, email);
  if (!(await customerEmail(env, email, "Seu código para liberar o teste do MergeDesk", html, text))) {
    await env.LICENSES.delete(k);
    return json({ error: "Não consegui enviar o e-mail agora. Confira o endereço e tente de novo em instantes.", code: "envio" }, 502);
  }
  await env.LICENSES.put(dk, String(enviados + 1), { expirationTtl: 86400 });
  return json({ code_sent: true });
}

/** null quando o código confere (e o apaga); senão, a resposta de erro. */
async function checkTrialCode(env, email, machine, code) {
  const k = "trialcode:" + email, now = Date.now();
  let rec = null;
  try { rec = JSON.parse((await env.LICENSES.get(k)) || "null"); } catch {}
  const digitado = String(code || "").replace(/\D/g, "");
  if (!digitado) return json({ error: "Digite o código que enviamos para o seu e-mail.", code: "codigo_ausente" }, 400);
  if (!rec || rec.exp < now) return json({ error: "Este código expirou. Peça um código novo.", code: "codigo_expirado" }, 400);
  if (rec.tries >= TRIAL_CODE_TRIES) {
    await env.LICENSES.delete(k);
    return json({ error: "Muitas tentativas com este código. Peça um código novo.", code: "codigo_expirado" }, 400);
  }
  if (rec.m !== machine || rec.h !== (await trialCodeHash(env, email, digitado))) {
    rec.tries += 1;
    await env.LICENSES.put(k, JSON.stringify(rec), { expirationTtl: Math.max(60, Math.ceil((rec.exp - now) / 1000)) });
    return json({ error: "Código incorreto. Confira o e-mail e digite de novo.", code: "codigo_errado" }, 400);
  }
  await env.LICENSES.delete(k);
  return null;
}

async function apiTrial(request, env) {
  const b = await readBody(request), inp = trialInput(b);
  if (inp.err) return inp.err;
  const { machine, name, email, fund } = inp;
  // um teste por computador: devolve o mesmo (com o uso que já teve), mesmo após reinstalar
  const prevKey = await env.LICENSES.get("trialm:" + machine);
  if (prevKey) {
    const prev = await getLic(env, prevKey);
    if (prev) {
      if (!(prev.machines || []).some((x) => x.id === machine)) {
        (prev.machines = prev.machines || []).push({ id: machine, name: String(b.machine_name || "").slice(0, 60), first_seen: new Date().toISOString(), last_seen: new Date().toISOString() });
        await putLic(env, prev);
      }
      return json({ token: await makeToken(env, prev, machine), key: prev.key, existing: true });
    }
  }
  if (await env.LICENSES.get("triale:" + email)) return json({ error: EMAIL_USADO }, 409);
  if (trialCodeRequired(env, b)) {
    const erro = await checkTrialCode(env, email, machine, b.code);
    if (erro) return erro;
  }
  let k = newKey(); while (await getLic(env, k)) k = newKey();
  const now = new Date().toISOString();
  const lic = { key: k, kind: "trial", customer: fund || name, contact: name, email, plan: "Teste", price: 0, seats: 1,
    grace_days: 0, notes: "", status: "active", paid_until: new Date(Date.now() + TRIAL_DAYS * 86400000).toISOString().slice(0, 10),
    max_uses: TRIAL_USES, uses: 0,
    machines: [{ id: machine, name: String(b.machine_name || "").slice(0, 60), first_seen: now, last_seen: now, version: String(b.version || "").slice(0, 20) }],
    created_at: now, last_seen: now, history: [] };
  logEv(lic, "teste iniciado", name + " <" + email + ">" + (fund ? " · " + fund : ""));
  await putLic(env, lic);
  await env.LICENSES.put("trialm:" + machine, k);
  await env.LICENSES.put("triale:" + email, k);
  await trialIndex(env, email, k);      // só anota para a web consultar: as regras do teste no app não mudam
  return json({ token: await makeToken(env, lic, machine), key: k });
}

// ------------------------------------------------------------------ teste grátis na WEB: travas contra abuso
// Só para /v1/web/trial; o teste do app (/v1/trial) segue com as regras dele. Recusa só e-mail pessoal, que é orientado a baixar o
// app, e e-mail temporário ou anônimo; domínio em CPF ou recém-registrado passa. Um teste por e-mail e por empresa, no mesmo registro
// do app. O código enviado por e-mail prova que a caixa postal é da pessoa, então fonte fora do ar não barra ninguém.
// O IP nunca é gravado: só uma marca embaralhada, que some em 30 dias.
// Ajustes sem publicar: variável TRIAL_JSON no Worker, só com os campos a mudar.
const TRIAL_DEFAULTS = {
  new_per_day: 25,              // testes novos por dia na web, somando todos
  analyses_per_day: 15,         // análises de teste por dia na web, somando todos (com o peso de cada tipo)
  usd_per_day: 20,              // gasto de IA dos testes da web por dia, somando todos
  ip_per_30d: 3,                // testes novos por rede (IP) em 30 dias
  code_ttl_s: 900, code_attempts: 5, code_sends_per_hour: 3,
  block_domains: [], free_domains: [],   // acrescentam às listas abaixo
  allow_domains: [],                     // tiram um domínio das listas públicas de e-mail temporário (se uma lista errar)
};
const TRIAL_KEEP = { expirationTtl: 730 * 86400 };   // registro por domínio, CNPJ do domínio e e-mail normalizado: 2 anos (Política de Privacidade)
const FREE_MAIL = new Set(("gmail.com googlemail.com hotmail.com hotmail.com.br outlook.com outlook.com.br live.com live.com.br msn.com " +
  "yahoo.com yahoo.com.br ymail.com rocketmail.com icloud.com me.com mac.com aol.com uol.com.br bol.com.br terra.com.br ig.com.br " +
  "globo.com globomail.com r7.com zipmail.com.br oi.com.br protonmail.com proton.me pm.me tutanota.com tuta.io tuta.com gmx.com gmx.net " +
  "zoho.com yandex.com yandex.ru mail.com mail.ru qq.com 163.com hey.com fastmail.com inbox.com " +
  "ibest.com.br pop.com.br click21.com.br superig.com.br brturbo.com.br veloxmail.com.br itelefonica.com.br " +
  "web.de freenet.de libero.it orange.fr wanadoo.fr laposte.net free.fr sfr.fr comcast.net verizon.net att.net sbcglobal.net " +
  "bellsouth.net cox.net charter.net btinternet.com sky.com mailfence.com posteo.de posteo.net runbox.com disroot.org riseup.net vivaldi.net").split(" "));
/** Os mesmos provedores em qualquer país: hotmail.pt, yahoo.co.uk, outlook.com.ar. */
const FREE_ANY_TLD = /^(gmail|googlemail|hotmail|outlook|live|msn|yahoo|ymail|rocketmail|aol|icloud|gmx|proton|protonmail|zoho|zohomail|yandex|mail|email|foxmail)\.[a-z]{2,}(\.[a-z]{2})?$/;
const TEMP_MAIL = new Set(("duck.com mozmail.com simplelogin.com simplelogin.co simplelogin.fr slmail.me aleeas.com anonaddy.com anonaddy.me addy.io " +
  "passmail.net passmail.com passinbox.com mail.tm mailgw.com " +
  "mailinator.com guerrillamail.com guerrillamail.net guerrillamail.org guerrillamail.biz guerrillamail.de grr.la sharklasers.com " +
  "spam4.me pokemail.net 10minutemail.com 10minutemail.net 10minemail.com 20minutemail.com tempmail.com temp-mail.org temp-mail.io tempmail.net " +
  "tempmail.dev tempmailo.com tempmail.plus tempr.email tempail.com tmpmail.org tmpmail.net tmail.ws yopmail.com yopmail.net yopmail.fr cool.fr.nf " +
  "dispostable.com trashmail.com trashmail.de trashmail.net trash-mail.com maildrop.cc getnada.com nada.email mohmal.com emailondeck.com " +
  "throwawaymail.com throwaway.email fakeinbox.com fakemail.net moakt.com mintemail.com mailnesia.com mytemp.email mailcatch.com mailnull.com " +
  "spamgourmet.com spambox.us dropmail.me burnermail.io inboxbear.com minuteinbox.com mail-temp.com luxusmail.org emltmp.com " +
  "harakirimail.com getairmail.com linshiyouxiang.net 1secmail.com 1secmail.net 1secmail.org crazymailing.com disposablemail.com " +
  "jephy-webmail.com").split(" "));   // 19/11/2026: teste da web criado por robô com esse domínio (fora das listas públicas)

// Listas públicas de e-mail descartável, mantidas pela comunidade, somadas à TEMP_MAIL (que tem os apelidos anônimos).
// A rotina automática baixa uma vez por semana e guarda no KV; cada cópia do Worker lê de lá e guarda na memória por 6 h.
// Provedor comum e os nossos domínios nunca entram, mesmo que uma lista erre; liberar um domínio: allow_domains no TRIAL_JSON.
// Fonte fora do ar ou lista quebrada: fica a anterior.
const TEMP_LISTAS = ["https://disposable.github.io/disposable-email-domains/domains.txt",
  "https://raw.githubusercontent.com/disposable-email-domains/disposable-email-domains/main/disposable_email_blocklist.conf"];
const TEMP_KEY = "tempmail:lista", TEMP_META = "tempmail:meta", TEMP_SEMANA = 7 * 86400000, TEMP_MIN = 5000;
const NUNCA_TEMP = new Set(["mergedesk.com.br", "sfanalyser.com.br", "batiscapital.com", "batiscapital.com.br"]);
let tempCache = { set: null, updated: null };
async function lerMetaTemp(env) { try { return JSON.parse((await env.LICENSES.get(TEMP_META)) || "null"); } catch { return null; } }
async function atualizarTempListas(env, forcar) {
  const meta = await lerMetaTemp(env);
  if (!forcar && meta && Date.now() - Date.parse(meta.updated) < TEMP_SEMANA) return meta;
  const doms = new Set(), fontes = [];
  for (const u of TEMP_LISTAS) {
    try {
      const r = await fetch(u, { headers: { "User-Agent": "mergedesk-license-worker" }, signal: AbortSignal.timeout(20000) });
      if (!r.ok) { fontes.push({ url: u, erro: r.status }); continue; }
      let n = 0;
      for (let d of (await r.text()).split(/\r?\n/)) {
        d = d.trim().toLowerCase();
        if (!d || d[0] === "#" || !/^[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/.test(d)) continue;
        if (FREE_MAIL.has(d) || FREE_ANY_TLD.test(d) || NUNCA_TEMP.has(d)) continue;
        doms.add(d); n++;
      }
      fontes.push({ url: u, dominios: n });
    } catch (e) { fontes.push({ url: u, erro: String(e).slice(0, 80) }); }
  }
  if (doms.size < TEMP_MIN) { console.log("listas de e-mail temporário não atualizadas:", JSON.stringify(fontes)); return meta; }
  const novo = { updated: new Date().toISOString(), total: doms.size, fontes };
  await env.LICENSES.put(TEMP_KEY, [...doms].join("\n"));
  await env.LICENSES.put(TEMP_META, JSON.stringify(novo));
  tempCache = { set: doms, updated: novo.updated };
  return novo;
}
/** Os domínios das listas da comunidade. A cópia na memória vale enquanto a data da lista no KV for a mesma.
 *  Sem lista no KV (logo depois de publicar): baixa na hora, no máximo uma vez a cada 10 minutos por cópia do Worker. */
async function tempListas(env) {
  const meta = await lerMetaTemp(env);
  if (meta && tempCache.set && tempCache.updated === meta.updated) return tempCache.set;
  if (meta) {
    const txt = await env.LICENSES.get(TEMP_KEY);
    if (txt) { tempCache = { set: new Set(txt.split("\n")), updated: meta.updated }; return tempCache.set; }
  }
  if (tempCache.tentou && Date.now() - tempCache.tentou < 600000) return tempCache.set || new Set();
  tempCache = { set: new Set(), updated: null, tentou: Date.now() };
  try { await atualizarTempListas(env, true); } catch (e) { console.log("listas de e-mail temporário:", String(e)); }
  return tempCache.set;
}

function trialCfg(env) {
  let over = null;
  try { over = env.TRIAL_JSON ? JSON.parse(env.TRIAL_JSON) : null; } catch { over = null; }
  return mergeOffer(TRIAL_DEFAULTS, over);
}
const trialErr = (error, code, status = 400) => json({ error, code }, status);
/** empresa.com.br de mail.empresa.com.br, para um subdomínio não valer como outra empresa. */
function baseDomain(d) {
  const p = String(d || "").split(".");
  const two = p.length > 2 && p[p.length - 1].length === 2 && /^(com|net|org|gov|edu|adv|eng|ind|inf|art|tur|agr|med|ong|srv|co|ac)$/.test(p[p.length - 2]);
  return p.slice(two ? -3 : -2).join(".");
}
/** A mesma caixa postal é o mesmo registro: ana.lima+x@gmail.com = analima@gmail.com. */
function normEmail(e) {
  let [u, d] = String(e || "").split("@");
  u = (u || "").split("+")[0];
  if (d === "gmail.com" || d === "googlemail.com") { u = u.replace(/\./g, ""); d = "gmail.com"; }
  return u + "@" + d;
}
const isFreeMail = (dom, base) => FREE_MAIL.has(dom) || FREE_MAIL.has(base) || FREE_ANY_TLD.test(base);
/** Anota um teste (do app ou da web) no registro que a web consulta. */
async function trialIndex(env, email, key) {
  await env.LICENSES.put("trialn:" + normEmail(email), key, TRIAL_KEEP);
  const dom = email.split("@")[1] || "", base = baseDomain(dom);
  if (!isFreeMail(dom, base)) await env.LICENSES.put("triald:" + base, key, TRIAL_KEEP);
}
/** E-mail temporário ou apelido anônimo: confere o endereço e também quem recebe as mensagens do domínio. */
function isTempMail(cfg, host, lista) {
  const base = baseDomain(host), extra = (cfg.block_domains || []).map((x) => String(x).toLowerCase());
  if (TEMP_MAIL.has(host) || TEMP_MAIL.has(base) || extra.includes(host) || extra.includes(base)) return true;
  const libera = (cfg.allow_domains || []).map((x) => String(x).toLowerCase());
  return !!lista && !libera.includes(host) && !libera.includes(base) && !NUNCA_TEMP.has(base) && (lista.has(host) || lista.has(base));
}
/** Servidores que recebem o e-mail do domínio: [] se ele não recebe e-mail, null se nenhuma fonte respondeu. */
async function mxHosts(dom) {
  const name = encodeURIComponent(dom);
  for (const [url, headers] of [
    ["https://cloudflare-dns.com/dns-query?type=MX&name=" + name, { accept: "application/dns-json" }],
    ["https://dns.google/resolve?type=MX&name=" + name, { accept: "application/json" }],
  ]) {
    try {
      const r = await fetch(url, { headers, signal: AbortSignal.timeout(4000) });
      if (!r.ok) continue;
      const d = await r.json();
      if (d.Status === 3) return [];              // o domínio não existe
      if (d.Status !== 0) continue;
      return (d.Answer || []).filter((a) => a.type === 15)
        .map((a) => String(a.data || "").trim().split(/\s+/).pop().replace(/\.$/, "").toLowerCase()).filter(Boolean);   // "0 ." = não recebe e-mail
    } catch {}
  }
  return null;
}
/** Raiz do CNPJ do titular, no registro público do .br (RDAP). "" se não houver: as outras extensões não mostram o titular, e o CPF vem mascarado e nunca é guardado. */
async function domainCnpj(base) {
  if (!base.endsWith(".br")) return "";
  try {
    const r = await fetch("https://rdap.registro.br/domain/" + base, { headers: { accept: "application/rdap+json", "User-Agent": "mergedesk-license-worker" }, signal: AbortSignal.timeout(5000) });
    if (!r.ok) return "";
    const d = await r.json();
    const titular = (d.entities || []).find((e) => (e.roles || []).includes("registrant"));
    const cnpj = ((titular && titular.publicIds) || []).find((p) => String(p.type || "").toLowerCase() === "cnpj");
    return cnpj ? String(cnpj.identifier || "").toUpperCase().replace(/[^0-9A-Z]/g, "").slice(0, 8) : "";
  } catch { return ""; }
}
const MSG_TEMPORARIO = "E-mail temporário ou anônimo não é aceito no teste. Entre com o e-mail da sua empresa.";
const MSG_PESSOAL = "Com e-mail pessoal, o teste grátis só funciona no app para Windows, não no navegador. Baixe o app ou entre com o e-mail da sua empresa.";
/** Recusa o domínio que recebe e-mail por um serviço temporário e o segundo teste da mesma empresa. Devolve {err} ou {cnpjRaiz, nota}. */
async function trialDomainCheck(env, cfg, dom, base) {
  const [mx, cnpjRaiz, lista] = await Promise.all([mxHosts(dom), domainCnpj(base), tempListas(env)]);
  if (mx && mx.some((h) => isTempMail(cfg, h, lista))) return { err: trialErr(MSG_TEMPORARIO, "email_temporario") };
  if (cnpjRaiz && await env.LICENSES.get("trialc:" + cnpjRaiz))
    return { err: trialErr("Sua empresa já usou o teste grátis. Para testar de novo, peça a liberação ou assine o MergeDesk.", "dominio_usado", 409) };
  return { cnpjRaiz, nota: [cnpjRaiz && "domínio em CNPJ", !mx && "servidor de e-mail não conferido"].filter(Boolean).join(" · ") };
}
async function hmacTag(env, text) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(env.IP_SALT || env.SIGNING_KEY || "sfa"), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return b64url(await crypto.subtle.sign("HMAC", key, enc.encode(text))).slice(0, 32);
}
/** Marca da rede de quem pede (IPv6: só a parte da rede, que é o que identifica a conexão). */
async function ipTag(env, ip) {
  ip = String(ip || "").trim();
  return ip ? hmacTag(env, ip.includes(":") ? ip.split(":").slice(0, 4).join(":") : ip) : "";
}
async function trialIpList(env, tag) {
  const since = Date.now() - 30 * 86400000;
  return ((await kvJson(env, "trialip:" + tag)) || []).filter((t) => t > since);
}
/** Só o servidor da versão web chama estas rotas: ele já confirmou o e-mail (login por código) e fez a verificação contra robôs. */
const webGatewayOk = (env, request) => !!env.WEB_GATEWAY_SECRET && sameStr(request.headers.get("x-web-secret") || "", env.WEB_GATEWAY_SECRET);

// contadores do dia (horário de Brasília), somando todos os testes da web
const trialDayKey = () => "trialday:" + brNow().slice(0, 10);
async function trialDayGet(env) { return (await kvJson(env, trialDayKey())) || { new: 0, units: 0, usd: 0 }; }
async function trialDayAdd(env, cfg, delta) {
  const d = await trialDayGet(env);
  for (const f of Object.keys(delta)) d[f] = Math.max(0, Math.round(((+d[f] || 0) + delta[f]) * 1e6) / 1e6);
  await env.LICENSES.put(trialDayKey(), JSON.stringify(d), { expirationTtl: 3 * 86400 });
  await trialWatch(env, cfg, d);
  return d;
}
/** Avisa o dono por e-mail (uma vez por dia em cada nível) ao chegar a 80% e a 100% de um limite. */
async function trialWatch(env, cfg, d, blocked) {
  const r = Math.max(d.new / cfg.new_per_day, d.units / cfg.analyses_per_day, d.usd / cfg.usd_per_day);
  const level = blocked || r >= 1 ? "100" : r >= 0.8 ? "80" : "";
  if (!level) return;
  const k = "trialalert:" + trialDayKey().slice(9) + ":" + level;
  if (await env.LICENSES.get(k)) return;
  await env.LICENSES.put(k, "1", { expirationTtl: 2 * 86400 });
  await notifyEmail(env, level === "100" ? "MergeDesk: testes grátis da web pausados até amanhã" : "MergeDesk: testes grátis da web em 80% do limite de hoje", [
    level === "100" ? "Os testes grátis da web atingiram um limite diário. O app e os clientes pagantes não são afetados." : "Os testes grátis da web passaram de 80% de um limite diário.", "",
    "Testes novos hoje: " + d.new + " de " + cfg.new_per_day, "Análises de teste hoje: " + d.units + " de " + cfg.analyses_per_day,
    "Gasto de IA dos testes hoje: US$ " + d.usd.toFixed(2) + " de US$ " + cfg.usd_per_day, "",
    "Se for procura de verdade, aumente o limite na variável TRIAL_JSON do Worker. Se parecer abuso, veja os testes recentes no painel: https://api.mergedesk.com.br/admin",
  ]);
}

/** Confere se este e-mail ainda pode testar. Devolve {err} ou os dados normalizados. */
async function trialScreen(env, cfg, email) {
  const nemail = normEmail(email), dom = email.split("@")[1] || "", base = baseDomain(dom);
  const out = { nemail, dom, base, via: "corporativo", allowed: false, existing: "" };
  if (await env.LICENSES.get("trialallow:" + nemail)) return { ...out, via: "liberado", allowed: true };
  const prevKey = await env.LICENSES.get("triale:" + email) || await env.LICENSES.get("trialn:" + nemail);
  if (prevKey) {
    const prev = await getLic(env, prevKey);          // voltou ao teste que já tem na web: o código prova que é a pessoa
    if (prev && prev.channel === "web") return { ...out, existing: prev.key };
    return { err: trialErr("Este e-mail já usou o teste grátis. Para continuar, assine o MergeDesk ou fale com a nossa equipe.", "ja_usou", 409) };
  }
  if (isTempMail(cfg, dom, await tempListas(env))) return { err: trialErr(MSG_TEMPORARIO, "email_temporario") };
  if (isFreeMail(dom, base) || (cfg.free_domains || []).map((x) => String(x).toLowerCase()).includes(base))
    return { err: trialErr(MSG_PESSOAL, "email_pessoal") };
  if (await env.LICENSES.get("triald:" + base))
    return { err: trialErr("Sua empresa já usou o teste grátis. Para testar de novo, peça a liberação ou assine o MergeDesk.", "dominio_usado", 409) };
  return out;
}

/** Cria o teste da web (ou devolve o que a pessoa já tem). O e-mail chega confirmado pelo login da versão web. */
async function apiWebTrial(request, env) {
  if (!webGatewayOk(env, request)) return json({ error: "Não autorizado." }, 401);
  const b = await readBody(request), cfg = trialCfg(env);
  const email = String(b.email || "").trim().toLowerCase().slice(0, 120), name = String(b.name || "").trim().slice(0, 80);
  const fund = String(b.fund || "").trim().slice(0, 120), machine = String(b.machine || "").slice(0, 64), ip = String(b.client_ip || "").slice(0, 64);
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return json({ error: "Informe um e-mail válido." }, 400);
  if (name.length < 2) return json({ error: "Informe seu nome." }, 400);
  if (!/^web:[\w-]{8,60}$/.test(machine)) return json({ error: "Identificação da conta ausente." }, 400);
  const s = await trialScreen(env, cfg, email);
  if (s.err) return s.err;
  if (s.existing) {
    const lic = await getLic(env, s.existing), m = lic.machines[0].id;
    return json({ token: await makeToken(env, lic, m), key: lic.key, machine: m, existing: true });
  }
  const LIBERA = " Tente de novo mais tarde ou peça a liberação do teste.";
  const tag = await ipTag(env, ip);
  let dominio = {};
  if (!s.allowed) {
    if (tag && (await trialIpList(env, tag)).length >= cfg.ip_per_30d)
      return trialErr("Vários testes já foram iniciados a partir desta rede." + LIBERA, "ip_limite", 429);
    const d = await trialDayGet(env);
    if (d.new >= cfg.new_per_day) {
      await trialWatch(env, cfg, d, true);
      return trialErr("Os testes grátis atingiram o limite de hoje." + LIBERA, "limite_dia", 429);
    }
    dominio = await trialDomainCheck(env, cfg, s.dom, s.base);
    if (dominio.err) return dominio.err;
  }
  if (s.allowed) await env.LICENSES.delete("trialallow:" + s.nemail);
  let k = newKey(); while (await getLic(env, k)) k = newKey();
  const now = new Date().toISOString();
  const lic = { key: k, kind: "trial", channel: "web", trial_via: s.via, customer: fund || name, contact: name, email, plan: "Teste", price: 0, seats: 1,
    grace_days: 0, notes: "", status: "active", paid_until: new Date(Date.now() + TRIAL_DAYS * 86400000).toISOString().slice(0, 10),
    max_uses: TRIAL_USES, uses: 0, machines: [{ id: machine, name: "Navegador", first_seen: now, last_seen: now, version: "web" }],
    created_at: now, last_seen: now, history: [] };
  logEv(lic, "teste iniciado na web", name + " <" + email + ">" + (fund ? " · " + fund : "") + " · " + s.via + (dominio.nota ? " · " + dominio.nota : ""));
  await putLic(env, lic);
  await env.LICENSES.put("triale:" + email, k);
  await trialIndex(env, email, k);
  if (dominio.cnpjRaiz) await env.LICENSES.put("trialc:" + dominio.cnpjRaiz, k, TRIAL_KEEP);
  if (tag) await env.LICENSES.put("trialip:" + tag, JSON.stringify((await trialIpList(env, tag)).concat(Date.now())), { expirationTtl: 30 * 86400 });
  await trialDayAdd(env, cfg, { new: 1 });
  return json({ token: await makeToken(env, lic, machine), key: k, machine });
}

/** Quem já usou o teste ou bateu em um limite pede a liberação: vira um lead no painel, com o botão Liberar teste. */
async function apiTrialRequest(request, env) {
  if (!webGatewayOk(env, request)) return json({ error: "Não autorizado." }, 401);
  const b = await readBody(request);
  const name = String(b.name || "").trim().slice(0, 80), email = String(b.email || "").trim().toLowerCase().slice(0, 120);
  const fund = String(b.fund || "").trim().slice(0, 120), msg = String(b.msg || "").trim().slice(0, 600);
  if (name.length < 2) return json({ error: "Informe seu nome." }, 400);
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return json({ error: "Informe um e-mail válido." }, 400);
  const once = "trialpedido:" + normEmail(email);
  if (await env.LICENSES.get(once)) return json({ ok: true });
  await env.LICENSES.put(once, "1", { expirationTtl: 86400 });
  const ts = new Date().toISOString(), id = ts + ":" + newKey().slice(-4);
  await env.LICENSES.put("lead:" + id, JSON.stringify({ id, name, fund, email, msg, kind: "liberacao", ts, origin: "web" }), { expirationTtl: 60 * 60 * 24 * 730 });
  await notifyEmail(env, `Pedido de teste grátis na web: ${name} (${fund || "—"})`, ["Alguém pediu a liberação do teste grátis na web.", "", `Nome: ${name}`, `Fundo/empresa: ${fund || "—"}`,
    `E-mail: ${email}`, msg ? `Mensagem: ${msg}` : "", "", "Para liberar: painel > aba Leads do site > Liberar teste. https://api.mergedesk.com.br/admin"], email);
  return json({ ok: true });
}

/** Licenças antigas: reconstrói o uso por tipo e por mês a partir do histórico (o que não couber vira "outros"). */
function usageInit(lic) {
  if (lic.uses_kind && lic.uses_month) return;
  const kinds = {}, months = {};
  let counted = 0, first = "", last = "";
  for (const h of lic.history || []) {
    if (h.ev !== "análise concluída") continue;
    const k = (String(h.detail || "").trim().split(/\s+/)[0] || "outros").toLowerCase();
    kinds[k] = (kinds[k] || 0) + 1; months[String(h.ts).slice(0, 7)] = (months[String(h.ts).slice(0, 7)] || 0) + 1;
    counted++; first = first || h.ts; last = h.ts;
  }
  const rest = (+lic.uses || 0) - counted;
  if (rest > 0) kinds.outros = (kinds.outros || 0) + rest;
  lic.uses_kind = kinds; lic.uses_month = months;
  if (first) lic.first_use = lic.first_use || first;
  if (last) lic.last_use = lic.last_use || last;
}

async function apiUse(request, env) {
  const b = await readBody(request);
  const key = normKey(b.key), machine = String(b.machine || "").slice(0, 64);
  const lic = await getLic(env, key);
  if (!lic) return json({ error: "Licença não encontrada." }, 404);
  if (!(lic.machines || []).some((x) => x.id === machine)) return json({ error: "Computador não vinculado." }, 409);
  const n = Math.min(10, Math.max(1, parseInt(b.count, 10) || 1));
  usageInit(lic);
  const kind = (String(b.kind || "").slice(0, 20).replace(/[^a-z_]/gi, "") || "outros").toLowerCase();
  const now = new Date().toISOString(), month = now.slice(0, 7);
  lic.uses = (+lic.uses || 0) + n;
  lic.uses_kind[kind] = (+lic.uses_kind[kind] || 0) + n;
  lic.uses_month[month] = (+lic.uses_month[month] || 0) + n;
  lic.first_use = lic.first_use || now; lic.last_use = now;
  lic.last_seen = now;
  logEv(lic, "análise concluída", String(b.kind || "").slice(0, 20) + (lic.kind === "trial" ? " (" + lic.uses + "/" + (lic.max_uses || TRIAL_USES) + ")" : ""));
  await putLic(env, lic);
  return json({ token: await makeToken(env, lic, machine) });
}

// ------------------------------------------------------------------ IA incluída na mensalidade
// O app nunca vê a chave da IA. Para cada análise ele pede /v1/ai/start (licença + computador + tipo):
// o servidor confere a cota do mês, reserva as análises e devolve uma senha temporária (token) que só
// vale para ESSA análise. As chamadas da IA passam por /v1/ai/v1/messages com esse token; o servidor
// troca o modelo pelo definido aqui, limita tokens e buscas, repassa para o provedor com a chave
// guardada (secret AI_PROVIDER_KEY) e mede o custo real. No fim, /v1/ai/end confirma ou devolve a
// reserva (falha antes de qualquer resposta da IA = análise não descontada).
// Ajustes sem publicar o app: variável AI_JSON no Worker com só os campos a mudar (mesmo formato).
const AI_DEFAULTS = {
  enabled: true,
  monthly_budget_usd: 400,            // teto de gasto com IA no mês, somando todos os clientes
  quota: { individual: 35, equipe: 115, trial: 3 },      // análises por mês (teste: no período todo)
  daily: { individual: 15, equipe: 50, trial: 3 },       // teto por dia (anti-abuso)
  weights: { analise: 1, raiox: 1, transacoes: 1, setor: 2, pedeals: 2, enrich: 3, qa: 1, receita: 1, nicho: 1, contato: 1, design: 0, pebase: 0 },   // out/2026: acima de ~US$ 1,70 por tarefa conta 2 (estudo setorial: 2 desde 25/10)
  prices: {                          // US$ por milhão de tokens: [entrada, saída, leitura do cache (fração da entrada)]
    "claude-opus-5-5": [4, 20, 0.05], "claude-opus-4-8": [5, 25, 0.1], "claude-sonnet-5-5": [2, 10, 0.05],
  },
  web_search_usd: 0.01, web_fetch_usd: 0,
  // fetch_tokens = teto de tokens por página lida na web (o excesso de páginas gigantes é cortado)
  // one_round = só um pedido por tarefa (o texto é a mensagem mostrada se o app tentar uma segunda rodada)
  kinds: {
    analise:    { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "medium", max_tokens: 64000, web_max: 8,  max_calls: 6,  max_usd: 4 },
    setor:      { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "medium", max_tokens: 64000, web_max: 15, max_calls: 12, max_usd: 6, fetch_tokens: 30000 },
    raiox:      { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "medium", max_tokens: 64000, web_max: 20, max_calls: 12, max_usd: 6, fetch_tokens: 30000 },
    transacoes: { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "medium", max_tokens: 64000, web_max: 15, max_calls: 12, max_usd: 6, fetch_tokens: 30000 },
    pedeals:    { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "medium", max_tokens: 64000, web_max: 12, max_calls: 10, max_usd: 8, fetch_tokens: 30000,
                  one_round: "Cada pesquisa de Investidas PE cobre até 8 fundos. Para os demais, faça uma nova pesquisa." },
    enrich:     { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "low",    max_tokens: 64000, web_max: 60, max_calls: 12, max_usd: 10, fetch_tokens: 15000 },
    // Q&A: só lê a análise (e o texto dos documentos), sem busca na web
    qa:         { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "medium", max_tokens: 24000, web_max: 0,  max_calls: 3,  max_usd: 2 },
    // faturamento de UMA empresa da Prospecção: poucas buscas, esforço baixo
    receita:    { model: "claude-opus-5-5", fallback: "claude-opus-4-8", effort: "low",    max_tokens: 16000, web_max: 8,  max_calls: 4,  max_usd: 1.5, fetch_tokens: 12000 },
    // Enriquecer contato de UMA empresa (dez/2026): e-mail profissional do sócio publicado em outras páginas; modelo barato,
    // poucas buscas; o app confere cada página citada. Estimativa: ~US$ 0,10 a 0,15 por empresa
    contato:    { model: "claude-sonnet-5-5", fallback: "claude-opus-4-8", effort: "low",  max_tokens: 8000,  web_max: 5,  max_calls: 3,  max_usd: 0.5, fetch_tokens: 10000 },
    // busca de peers por subsetor: só traduz a frase em palavras + CNAEs; modelo barato, quase sem busca
    nicho:      { model: "claude-sonnet-5-5", fallback: "claude-opus-4-8", effort: "low",  max_tokens: 10000, web_max: 4,  max_calls: 4,  max_usd: 0.4, fetch_tokens: 10000 },   // 02/12: ele manteve 4 buscas e teto 0,40 (6 e 0,70 ficaram de fora)
    // copiar o design de um documento do fundo (Config › Modelo dos relatórios): olha 2 páginas, sem web; peso 0 = não conta
    // nas análises do mês; max_per_day segura o abuso (por licença)
    design:     { model: "claude-sonnet-5-5", fallback: "claude-opus-4-8", effort: "low",  max_tokens: 4000,  web_max: 0,  max_calls: 2,  max_usd: 0.4, max_per_day: 10 },
    // Base de Investidas PE (dez/2026): o MergeDesk monta a lista do portfólio de cada fundo (scripts/base_investidas.py).
    // Interno: só as licenças da variável PEBASE_KEYS; peso 0; teto próprio no mês (teto_mes_usd), fora do teto dos
    // clientes (monthly_budget_usd), para a montagem nunca pausar a IA de quem paga. Estimativa: US$ 0,30 a 0,60 por fundo.
    pebase:     { model: "claude-sonnet-5-5", fallback: "claude-opus-4-8", effort: "low",  max_tokens: 24000, web_max: 6,  max_calls: 5,  max_usd: 0.8, fetch_tokens: 25000,
                  so_chaves: "PEBASE_KEYS", teto_mes_usd: 150 },
  },
  job_ttl_s: 4 * 3600,
  // busca na web incluída (fontes iniciais do Estudo Setorial): chave do provedor no secret SEARCH_PROVIDER_KEY
  search: { per_job: { setor: 3 }, monthly_cap: 1000 },
};
const AI_UPSTREAM = "https://api.anthropic.com/v1/messages";
const AI_CHEIO = "Muitas análises ao mesmo tempo. Aguarde 2 minutos e tente de novo.";
const AI_OCUPADO = "Já existe uma análise rodando neste computador. Aguarde ela terminar para iniciar outra.";
// Uma análise por vez em cada computador. A trava some ao encerrar a análise. O app novo avisa quando nada mais roda
// no computador (livre), o que resolve na hora o caso de ele ter fechado de repente; app antigo espera este prazo.
const AI_LOCK_TTL_S = 25 * 60;
const aiLockKey = (key, machine) => "aim:" + key + ":" + machine;

function aiCfg(env) {
  let over = null;
  try { over = env.AI_JSON ? JSON.parse(env.AI_JSON) : null; } catch { over = null; }
  return mergeOffer(AI_DEFAULTS, over);
}
const brNow = () => new Date(Date.now() - 3 * 3600 * 1000).toISOString();   // horário de Brasília
const aiMonth = () => brNow().slice(0, 7);
const aiDay = () => brNow().slice(8, 10);
async function kvJson(env, k) { try { return JSON.parse((await env.LICENSES.get(k)) || "null"); } catch { return null; } }
function aiTier(lic, nkeys) {
  if (lic.kind === "trial") return "trial";
  return /equipe|fundo/i.test(lic.plan || "") || nkeys > 1 ? "equipe" : "individual";
}
function randHex(n) { const a = new Uint8Array(n); crypto.getRandomValues(a); return [...a].map((x) => x.toString(16).padStart(2, "0")).join(""); }
/** Erro no formato da API de IA (o SDK do app entende), com mensagem em português e sem citar o provedor. */
function aiErr(status, type, message, detail) {
  const error = detail ? { type, message, detail } : { type, message };
  return new Response(JSON.stringify({ type: "error", error }),
    { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
}
async function aiAccount(env, lic, cfg) {
  const keys = await groupKeys(env, lic);
  const tier = aiTier(lic, keys.length), gid = lic.group || lic.key;
  const period = tier === "trial" ? "trial" : aiMonth();
  const over = await env.LICENSES.get("aiq:" + gid);                 // cota fixada no painel
  const extra = tier === "trial" ? 0 : (parseInt(await env.LICENSES.get("aix:" + gid + ":" + period), 10) || 0);
  const base = over !== null && over !== "" ? (parseInt(over, 10) || 0) : (tier === "trial" ? (+lic.max_uses || cfg.quota.trial) : cfg.quota[tier]);
  const ukey = "aiu:" + gid + ":" + period;
  const u = (await kvJson(env, ukey)) || { units: 0, usd: 0, jobs: 0, refunds: 0, kinds: {}, days: {} };
  const override = over !== null && over !== "";
  return { tier, gid, period, ukey, u, limit: base + extra, base, extra, override, daily: cfg.daily[tier] || 0 };
}
function aiSummary(a, cfg) {
  return { used: a.u.units, limit: a.limit, base: a.base, extra: a.extra, override: !!a.override, period: a.period, tier: a.tier,
    today: a.u.days[aiDay()] || 0, daily: a.daily, weights: cfg.weights };
}
async function aiLic(env, b) {
  const key = normKey(b.key), machine = String(b.machine || "").slice(0, 64);
  const lic = await getLic(env, key);
  if (!lic) return { err: json({ error: "Licença não encontrada.", code: "inexistente" }, 404) };
  if (!(lic.machines || []).some((x) => x.id === machine)) return { err: json({ error: "Este computador não está vinculado à licença.", code: "desvinculado" }, 409) };
  return { lic, machine };
}

async function apiAiQuota(request, env) {
  const cfg = aiCfg(env), r = await aiLic(env, await readBody(request));
  if (r.err) return r.err;
  return json(aiSummary(await aiAccount(env, r.lic, cfg), cfg));
}

async function apiAiStart(request, env) {
  const cfg = aiCfg(env), b = await readBody(request);
  const kind = String(b.kind || ""), kc = cfg.kinds[kind];
  if (!kc) return json({ error: "Tipo de análise inválido." }, 400);
  if (kc.so_chaves && !chavesDe(env, kc.so_chaves).includes(normKey(b.key))) return json({ error: "Tipo de análise inválido." }, 400);
  if (!cfg.enabled || !env.AI_PROVIDER_KEY) return json({ error: "A IA do MergeDesk está em manutenção. Tente de novo em alguns minutos.", code: "ia_pausada" }, 503);
  const r = await aiLic(env, b);
  if (r.err) return r.err;
  let { lic } = r;
  const { machine } = r, st = state(lic);
  if (!st.ok) return json({ error: st.msg || "Licença inativa.", code: st.code }, 403);
  const lockKey = aiLockKey(lic.key, machine), held = await kvJson(env, lockKey);
  if (held && held.token) {
    const old = await kvJson(env, "aij:" + held.token);
    if (old && !old.ended) {
      if (!b.livre) return json({ error: AI_OCUPADO, code: "analise_em_andamento" }, 409);
      await aiFinish(env, cfg, held.token, old, false);     // sobrou de um fechamento abrupto: encerra e segue
      lic = await getLic(env, lic.key);
    }
  }
  const g = (await kvJson(env, "aig:" + aiMonth())) || { usd: 0, units: 0, jobs: 0 };
  const gk = g.kinds || {};
  // tarefas internas (teto_mes_usd) têm teto próprio e não entram no teto dos clientes
  const interno = Object.entries(cfg.kinds).filter(([, k]) => k.teto_mes_usd).reduce((t, [n]) => t + (+gk[n] || 0), 0);
  if (kc.teto_mes_usd ? (+gk[kind] || 0) >= kc.teto_mes_usd : (+g.usd || 0) - interno >= cfg.monthly_budget_usd)
    return json({ error: "A IA do MergeDesk está em manutenção. Tente de novo mais tarde.", code: "ia_pausada" }, 503);
  const a = await aiAccount(env, lic, cfg), day = aiDay();
  // a análise de EXEMPLO do assistente foi descontinuada (out/2026): gastava IA sem contar; apps antigos recebem esta mensagem
  if (b.sample) return json({ error: "A análise de exemplo não está mais disponível. Anexe o CIM de uma empresa na aba Análise.", code: "sem_exemplo" }, 410);
  const units = Math.max(0, +(cfg.weights[kind] ?? 1));        // 0 = tarefa que não conta nas análises (ex.: design)
  const dk = day + ":" + kind;
  if (kc.max_per_day && ((a.u.dk || {})[dk] || 0) >= kc.max_per_day)
    return json({ error: "Limite de hoje para esta tarefa atingido (" + kc.max_per_day + " por dia). Ele renova amanhã.", code: "limite_diario", ...aiSummary(a, cfg) }, 429);
  if (units > 0 && a.u.units + units > a.limit) {
    const msg = a.tier === "trial"
      ? "Você usou as análises do teste grátis. Assine o MergeDesk para continuar."
      : "As análises do seu plano neste mês acabaram (" + a.u.units + " de " + a.limit + "). Compre um pacote extra ou aguarde a virada do mês.";
    return json({ error: msg, code: "cota_esgotada", ...aiSummary(a, cfg) }, 402);
  }
  if (units > 0 && a.daily && (a.u.days[day] || 0) + units > a.daily)
    return json({ error: "Limite diário de análises atingido (" + a.daily + " por dia). Ele renova amanhã.", code: "limite_diario", ...aiSummary(a, cfg) }, 429);
  const tc = trialCfg(env), webTrial = a.tier === "trial" && lic.channel === "web";
  if (webTrial) {                                   // teto do dia somando os testes da web (o app e os pagantes não passam por aqui)
    const td = await trialDayGet(env);
    if (td.units + units > tc.analyses_per_day || td.usd >= tc.usd_per_day) {
      await trialWatch(env, tc, td, true);
      return json({ error: "Os testes grátis atingiram o limite de hoje. Tente de novo amanhã ou fale com a nossa equipe. Nada foi descontado do seu teste.", code: "teste_limite_dia", ...aiSummary(a, cfg) }, 429);
    }
  }
  const token = "sfa_" + randHex(24);
  const job = { id: token.slice(4, 16), key: lic.key, gid: a.gid, machine, kind, units, tier: a.tier, period: a.period, day,
    month: aiMonth(), calls: 0, calls_ok: 0, usd: 0, created: new Date().toISOString(), ended: false, web: webTrial };
  await env.LICENSES.put("aij:" + token, JSON.stringify(job), { expirationTtl: cfg.job_ttl_s });
  await env.LICENSES.put(lockKey, JSON.stringify({ token, kind, at: job.created }), { expirationTtl: AI_LOCK_TTL_S });
  a.u.units += units; a.u.jobs++; a.u.kinds[kind] = (a.u.kinds[kind] || 0) + units; a.u.days[day] = (a.u.days[day] || 0) + units;
  if (kc.max_per_day) { a.u.dk = Object.fromEntries(Object.entries(a.u.dk || {}).filter(([k2]) => k2.startsWith(day + ":"))); a.u.dk[dk] = (a.u.dk[dk] || 0) + 1; }
  await env.LICENSES.put(a.ukey, JSON.stringify(a.u), { expirationTtl: 400 * 86400 });
  if (webTrial) await trialDayAdd(env, tc, { units });
  // conta na licença JÁ NO CLIQUE (teste grátis "X de 3" e painel): cancelar não devolve, só falha sem gasto de IA
  usageInit(lic);
  const now = new Date().toISOString(), month = now.slice(0, 7);
  if (units > 0) {                                  // tarefa de peso 0 não gasta o "X de 3" do teste nem entra no uso do mês
    lic.uses = (+lic.uses || 0) + 1;
    lic.uses_kind[kind] = (+lic.uses_kind[kind] || 0) + 1;
    lic.uses_month[month] = (+lic.uses_month[month] || 0) + 1;
  }
  lic.first_use = lic.first_use || now; lic.last_use = now; lic.last_seen = now;
  logEv(lic, "análise iniciada", kind + (lic.kind === "trial" ? " (" + lic.uses + "/" + (lic.max_uses || TRIAL_USES) + ")" : ""));
  await putLic(env, lic);
  return json({ token, job: job.id, units, profile: { effort: kc.effort, max_tokens: kc.max_tokens, web_max: kc.web_max },
    ...aiSummary(a, cfg) });
}

async function apiAiEnd(request, env) {
  const cfg = aiCfg(env), b = await readBody(request), token = String(b.token || "");
  const job = token.startsWith("sfa_") ? await kvJson(env, "aij:" + token) : null;
  if (!job) return json({ error: "Análise não encontrada." }, 404);
  const lic = await aiFinish(env, cfg, token, job, !!b.ok);
  const out = lic ? aiSummary(await aiAccount(env, lic, cfg), cfg) : {};
  if (lic) out.license_token = await makeToken(env, lic, job.machine);
  return json(out);
}

/** Encerra a análise: confirma ou devolve a reserva e solta a trava do computador. Devolve a licença atualizada. */
async function aiFinish(env, cfg, token, job, ok) {
  const lic = await getLic(env, job.key);
  if (!job.ended) {
    job.ended = true; job.ok = ok; job.ended_at = new Date().toISOString();
    await env.LICENSES.put("aij:" + token, JSON.stringify(job), { expirationTtl: cfg.job_ttl_s });
    const ukey = "aiu:" + job.gid + ":" + job.period, u = await kvJson(env, ukey);
    // devolve SÓ se não houve gasto: a IA nunca respondeu com sucesso e nenhum pedido estava em andamento.
    // Cancelar com a IA processando (ou depois de ela responder) conta a análise: o provedor já cobrou.
    const refund = !job.ok && (job.calls_ok || 0) === 0 && (job.inflight || 0) === 0;
    try { await aiLogEnd(env, job, refund); } catch {}
    if (refund && u) {
      u.units = Math.max(0, u.units - job.units); u.refunds = (u.refunds || 0) + 1;
      u.kinds[job.kind] = Math.max(0, (u.kinds[job.kind] || 0) - job.units);
      u.days[job.day] = Math.max(0, (u.days[job.day] || 0) - job.units);
      await env.LICENSES.put(ukey, JSON.stringify(u), { expirationTtl: 400 * 86400 });
      if (job.web && job.day === aiDay()) await trialDayAdd(env, trialCfg(env), { units: -job.units });
    }
    if (lic && job.units > 0) {
      usageInit(lic);
      if (refund) {                                  // desfaz a contagem do clique
        const month = String(job.created || "").slice(0, 7);
        lic.uses = Math.max(0, (+lic.uses || 0) - 1);
        lic.uses_kind[job.kind] = Math.max(0, (+lic.uses_kind[job.kind] || 0) - 1);
        if (month) lic.uses_month[month] = Math.max(0, (+lic.uses_month[month] || 0) - 1);
        logEv(lic, "análise devolvida", job.kind + " (falhou sem gasto de IA)");
      } else {
        logEv(lic, job.ok ? "análise concluída" : "análise interrompida (contada)", job.kind);
      }
      await putLic(env, lic);
    }
  }
  const lk = aiLockKey(job.key, job.machine), cur = await kvJson(env, lk);
  if (cur && cur.token === token) await env.LICENSES.delete(lk);
  return lic;
}

/** Custo (US$) de um objeto usage da IA. */
function aiCost(cfg, model, u) {
  const p = cfg.prices[model] || cfg.prices[Object.keys(cfg.prices)[0]];
  const i = +u.input_tokens || 0, o = +u.output_tokens || 0, cw = +u.cache_creation_input_tokens || 0, cr = +u.cache_read_input_tokens || 0;
  const stu = u.server_tool_use || {};
  return (i * p[0] + cw * p[0] * 1.25 + cr * p[0] * p[2] + o * p[1]) / 1e6
    + (+stu.web_search_requests || 0) * cfg.web_search_usd + (+stu.web_fetch_requests || 0) * cfg.web_fetch_usd;
}
// Registro de custo POR ANÁLISE (painel admin > Custos da IA). Uma chave por chamada à IA e uma no fim da análise;
// os números vão nos METADADOS da chave, então a listagem já traz tudo sem leituras extras. Guardado 400 dias.
const AIL_TTL = 400 * 86400;
function ailKey(job, suffix) { return "ail:" + (job.month || aiMonth()) + ":" + job.created + ":" + job.id + ":" + suffix; }
async function aiLogCall(env, job, model, u, usd) {
  const stu = u.server_tool_use || {};
  const md = { j: job.id, c: job.created, k: job.kind, key: job.key, t: job.tier, m: model, usd: Math.round(usd * 1e6) / 1e6,
    i: +u.input_tokens || 0, o: +u.output_tokens || 0, cr: +u.cache_read_input_tokens || 0, cw: +u.cache_creation_input_tokens || 0,
    ws: +stu.web_search_requests || 0, wf: +stu.web_fetch_requests || 0 };
  await env.LICENSES.put(ailKey(job, Date.now().toString(36) + randHex(3)), "", { metadata: md, expirationTtl: AIL_TTL });
}
async function aiLogEnd(env, job, refund) {
  const dur = Math.max(0, Math.round((Date.parse(job.ended_at) - Date.parse(job.created)) / 1000)) || 0;
  await env.LICENSES.put(ailKey(job, "end"), "", { metadata: { j: job.id, c: job.created, k: job.kind, key: job.key, t: job.tier,
    ok: !!job.ok, rf: !!refund, un: job.units, s: +job.searches || 0, dur }, expirationTtl: AIL_TTL });
}
async function aiCosts(env, month) {
  const jobs = {}; let cursor;
  do {
    const page = await env.LICENSES.list({ prefix: "ail:" + month + ":", cursor });
    for (const k of page.keys) {
      const m = k.metadata || {}; if (!m.j) continue;
      const j = jobs[m.j] || (jobs[m.j] = { id: m.j, kind: m.k, key: m.key, tier: m.t, created: m.c, usd: 0, calls: 0,
        tin: 0, tout: 0, tcache: 0, web: 0, models: [], ended: false });
      if (k.name.endsWith(":end")) Object.assign(j, { ended: true, ok: m.ok, refunded: m.rf, units: m.un, searches: m.s, dur: m.dur });
      else {
        j.calls++; j.usd += +m.usd || 0; j.tin += (m.i || 0) + (m.cw || 0); j.tcache += m.cr || 0; j.tout += m.o || 0;
        j.web += (m.ws || 0) + (m.wf || 0); if (m.m && !j.models.includes(m.m)) j.models.push(m.m);
      }
    }
    cursor = page.list_complete ? null : page.cursor;
  } while (cursor);
  const list = Object.values(jobs);
  const names = {};
  await Promise.all([...new Set(list.map((j) => j.key).filter(Boolean))].map(async (k) => {
    const l = await getLic(env, k); names[k] = l ? l.customer : "";
  }));
  const kinds = {};
  for (const j of list) {
    j.usd = Math.round(j.usd * 1e4) / 1e4; j.customer = names[j.key] || "";
    if (!j.calls) continue;
    const s = kinds[j.kind] || (kinds[j.kind] = { n: 0, usd: 0, min: null, max: 0 });
    s.n++; s.usd += j.usd; s.min = s.min === null ? j.usd : Math.min(s.min, j.usd); s.max = Math.max(s.max, j.usd);
  }
  for (const s of Object.values(kinds)) { s.usd = Math.round(s.usd * 1e4) / 1e4; s.avg = Math.round(s.usd / s.n * 1e4) / 1e4; }
  list.sort((a, b) => String(b.created).localeCompare(String(a.created)));
  return { month, jobs: list, kinds, total: Math.round(list.reduce((t, j) => t + j.usd, 0) * 1e4) / 1e4 };
}
async function aiMeter(env, cfg, token, model, usage) {
  const usd = aiCost(cfg, model, usage || {});
  const job = await kvJson(env, "aij:" + token);
  if (job) { try { await aiLogCall(env, job, model, usage || {}, usd); } catch {} }
  if (job) { job.usd = Math.round(((+job.usd || 0) + usd) * 1e6) / 1e6; await env.LICENSES.put("aij:" + token, JSON.stringify(job), { expirationTtl: cfg.job_ttl_s }); }
  const gid = job ? job.gid : "?", period = job ? job.period : aiMonth();
  const ukey = "aiu:" + gid + ":" + period, u = await kvJson(env, ukey);
  if (u) { u.usd = Math.round(((+u.usd || 0) + usd) * 1e6) / 1e6; await env.LICENSES.put(ukey, JSON.stringify(u), { expirationTtl: 400 * 86400 }); }
  if (job && job.web) await trialDayAdd(env, trialCfg(env), { usd });
  const gk = "aig:" + aiMonth(), g = (await kvJson(env, gk)) || { usd: 0, calls: 0, kinds: {} };
  g.usd = Math.round(((+g.usd || 0) + usd) * 1e6) / 1e6; g.calls = (g.calls || 0) + 1;
  if (job) g.kinds[job.kind] = Math.round(((g.kinds[job.kind] || 0) + usd) * 1e6) / 1e6;
  await env.LICENSES.put(gk, JSON.stringify(g), { expirationTtl: 400 * 86400 });
}
/** Soma o uso lendo o SSE em tempo linear: só guarda as linhas de message_start/message_delta.
 *  (As linhas com páginas lidas na web chegam a vários MB; acumular e reprocurar nelas travava o medidor.) */
function sseUsage() {
  let usage = {}, line = "", keep = true, ev = "";
  const done = (l) => {
    if (l.startsWith("event:")) { ev = l.slice(6).trim(); return; }
    if (!l.startsWith("data:") || (ev !== "message_start" && ev !== "message_delta")) return;
    try {
      const o = JSON.parse(l.slice(5));
      if (o.type === "message_start" && o.message && o.message.usage) usage = { ...o.message.usage };
      else if (o.type === "message_delta" && o.usage) usage = { ...usage, ...Object.fromEntries(Object.entries(o.usage).filter(([, v]) => v !== null)) };
    } catch {}
  };
  return {
    push(txt) {
      let pos = 0;
      while (pos < txt.length) {
        const nl = txt.indexOf("\n", pos), end = nl < 0 ? txt.length : nl;
        if (keep) {
          line += txt.slice(pos, end);
          // linha que não é event: nem data: de uso (ex.: resultado de busca) é descartada sem acumular
          if (line.length >= 24 && !line.startsWith("event:") && !(line.startsWith("data:") && (ev === "message_start" || ev === "message_delta"))) keep = false;
        }
        if (nl < 0) break;
        if (keep) done(line.replace(/\r$/, ""));
        line = ""; keep = true; pos = nl + 1;
      }
    },
    usage: () => usage,
  };
}
/** Repassa o stream da IA ao app e mede o uso no caminho (sem cópia paralela que pode ficar para trás).
 *  Se o app cancelar no meio, mede o que já veio e encerra a chamada ao provedor na hora. */
function aiMeteredStream(env, cfg, token, model, body, ctx) {
  const reader = body.getReader(), dec = new TextDecoder(), p = sseUsage();
  let metered = false;
  const finish = () => { if (!metered) { metered = true; ctx.waitUntil(aiMeter(env, cfg, token, model, p.usage())); } };
  return new ReadableStream({
    async pull(ctrl) {
      try {
        const { value, done } = await reader.read();
        if (done) { p.push(dec.decode()); finish(); ctrl.close(); return; }
        p.push(dec.decode(value, { stream: true }));
        ctrl.enqueue(value);
      } catch (e) { finish(); ctrl.error(e); }
    },
    cancel(reason) { finish(); return reader.cancel(reason).catch(() => {}); },
  });
}
/** Ajustes de custo decididos no servidor (valem para todas as versões do app):
 *  - esforço do raciocínio = o do tipo de análise;
 *  - teto de tamanho por página lida na web (páginas gigantes são cortadas);
 *  - cache do pedido: as etapas internas de busca releem o que já foi lido a ~5% do preço. */
function aiTune(body, kc) {
  body.output_config = { ...(body.output_config || {}), effort: kc.effort };
  if (Array.isArray(body.tools) && !kc.web_max)          // tipo sem busca na web (ex.: Q&A): tira as ferramentas de web
    body.tools = body.tools.filter((t) => !(t && /^web_(search|fetch)_/.test(String(t.type || ""))));
  if (Array.isArray(body.tools)) body.tools = body.tools.map((t) => {
    if (!t || !/^web_(search|fetch)_/.test(String(t.type || ""))) return t;
    const o = { ...t, max_uses: Math.min(+t.max_uses || kc.web_max, kc.web_max) };
    if (/^web_fetch_/.test(t.type) && kc.fetch_tokens) o.max_content_tokens = Math.min(+t.max_content_tokens || kc.fetch_tokens, kc.fetch_tokens);
    return o;
  });
  const marks = (JSON.stringify([body.system || "", body.tools || [], body.messages || []]).match(/"cache_control"/g) || []).length;
  if (!marks && typeof body.system === "string" && body.system)
    body.system = [{ type: "text", text: body.system, cache_control: { type: "ephemeral" } }];
  else if (!marks && Array.isArray(body.system) && body.system.length && typeof body.system.at(-1) === "object")
    body.system = [...body.system.slice(0, -1), { ...body.system.at(-1), cache_control: { type: "ephemeral" } }];
  if (!body.cache_control && marks < 4) body.cache_control = { type: "ephemeral" };    // cache automático da conversa
  return body;
}

/** Busca na web incluída: o app manda o termo com o token da sessão de IA; a chave do provedor fica aqui. */
async function apiAiSearch(request, env) {
  const cfg = aiCfg(env), token = request.headers.get("x-api-key") || "";
  const job = token.startsWith("sfa_") ? await kvJson(env, "aij:" + token) : null;
  if (!job || job.ended) return json({ error: "Sessão de análise inválida ou encerrada.", results: [] }, 401);
  const per = ((cfg.search || {}).per_job || {})[job.kind] || 0;
  if (!per || (+job.searches || 0) >= per) return json({ error: "Limite de buscas desta análise.", results: [] }, 429);
  if (!env.SEARCH_PROVIDER_KEY) return json({ results: [], off: true });
  const gk = "aig:" + aiMonth(), g = (await kvJson(env, gk)) || { usd: 0, calls: 0, kinds: {} };
  if ((+g.searches || 0) >= ((cfg.search || {}).monthly_cap || 0)) return json({ results: [], off: true });
  const b = await readBody(request);
  const q = String(b.q || "").replace(/\s+/g, " ").trim().slice(0, 200), n = Math.min(10, Math.max(1, parseInt(b.n, 10) || 5));
  if (!q) return json({ error: "Termo de busca vazio.", results: [] }, 400);
  job.searches = (+job.searches || 0) + 1;
  await env.LICENSES.put("aij:" + token, JSON.stringify(job), { expirationTtl: cfg.job_ttl_s });
  g.searches = (+g.searches || 0) + 1;
  await env.LICENSES.put(gk, JSON.stringify(g), { expirationTtl: 400 * 86400 });
  const url = "https://serpapi.com/search.json?" + new URLSearchParams({ q, api_key: env.SEARCH_PROVIDER_KEY, engine: "google", num: String(n), hl: "pt", gl: "br" });
  let data = null;
  try { const r = await fetch(url); if (r.ok) data = await r.json(); } catch {}
  const results = ((data && data.organic_results) || []).slice(0, n)
    .map((r) => ({ title: r.title || "", url: r.link || "", snippet: r.snippet || "" }))
    .filter((r) => r.url && r.title);
  return json({ results });
}

// ------------------------------------------------------------------ Portal da Transparência (CGU) com a chave do servidor
// O app consulta por aqui sanções (CEIS/CNEP), PEP dos sócios e contratos públicos federais; a chave fica no secret
// TRANSPARENCIA_KEY. Limite da CGU por chave: ~400 consultas/min de dia (180 em algumas) e quem passa fica 8 h suspenso.
// Por isso: só estas 4 consultas, cache de 12 h, teto global e por licença bem abaixo do limite.
const GOV_BASE = "https://api.portaldatransparencia.gov.br/api-de-dados/";
const GOV_PATHS = { "ceis": ["codigoSancionado", "pagina"], "cnep": ["codigoSancionado", "pagina"],
  "peps": ["nome", "cpf", "pagina"], "contratos/cpf-cnpj": ["cpfCnpj", "pagina"] };
const GOV_LIMITS = { RL_GOV: [60, 60], RL_GOVALL: [150, 60] };      // [máximo, janela em s]: por licença e no total
const GOV_BUSY = "Muitas consultas ao Portal da Transparência agora. Tente de novo em um minuto.";
async function govLimited(env, licKey) {
  const now = Date.now();
  for (const [name, [max, win]] of Object.entries(GOV_LIMITS)) {
    const k = name + ":" + (name === "RL_GOV" ? licKey : "all");
    const arr = (_hits.get(k) || []).filter((t) => now - t < win * 1000);
    arr.push(now); _hits.set(k, arr);
    if (arr.length > max) return true;
    const rl = env[name];
    if (rl && rl.limit) { try { const r = await rl.limit({ key: name === "RL_GOV" ? licKey : "all" }); if (!r.success) return true; } catch {} }
  }
  return false;
}
async function govAlert(env, status) {
  const prev = await kvJson(env, "govalert");
  const now = new Date().toISOString();
  await env.LICENSES.put("govalert", JSON.stringify({ ts: now, status, since: (prev && prev.since) || now, mailed: (prev && prev.mailed) || "" }),
    { expirationTtl: 2 * 86400 });
  if (prev && prev.mailed && Date.now() - Date.parse(prev.mailed) < 12 * 3600 * 1000) return;
  await notifyEmail(env, "MergeDesk: chave do Portal da Transparência recusada", [
    "A CGU recusou a chave do Portal da Transparência (HTTP " + status + ").", "",
    "Enquanto isso, a checagem rápida e o bloco de governo do Raio-X ficam indisponíveis para os clientes.",
    "Pode ser suspensão de 8 h por excesso de consultas, ou a chave foi trocada/desativada.",
    "O que fazer: gere um novo token em portaldatransparencia.gov.br/api-de-dados e grave no servidor com",
    "wrangler secret put TRANSPARENCIA_KEY (no terminal).",
  ]);
  const cur = await kvJson(env, "govalert");
  if (cur) { cur.mailed = now; await env.LICENSES.put("govalert", JSON.stringify(cur), { expirationTtl: 2 * 86400 }); }
}
async function apiGov(request, env, ctx, sub) {
  if (!env.TRANSPARENCIA_KEY) return json({ error: "Consulta ao Portal da Transparência indisponível agora.", code: "gov_off" }, 503);
  const r = await aiLic(env, { key: request.headers.get("x-sfa-key"), machine: request.headers.get("x-sfa-machine") });
  if (r.err) return r.err;
  const st = state(r.lic);
  if (!st.ok) return json({ error: st.msg || "Licença inativa.", code: st.code }, 403);
  const allow = GOV_PATHS[sub];
  if (!allow) return json({ error: "Consulta não permitida." }, 404);
  const u = new URL(request.url), q = new URLSearchParams();
  for (const k of allow) { const v = (u.searchParams.get(k) || "").trim(); if (v) q.set(k, v.slice(0, 120)); }
  if (![...q.keys()].some((k) => k !== "pagina")) return json({ error: "Informe o filtro da consulta." }, 400);
  const target = GOV_BASE + sub + "?" + q.toString();
  const cache = typeof caches !== "undefined" ? caches.default : null, ck = new Request(target);
  if (cache) {
    const hit = await cache.match(ck);
    if (hit) return new Response(await hit.text(), { status: 200, headers: { "content-type": "application/json; charset=utf-8", "x-cache": "hit" } });
  }
  if (await govLimited(env, r.lic.key)) return json({ error: GOV_BUSY, code: "gov_busy" }, 429);
  let up = null;
  for (let i = 0; i < 2; i++) {
    try {
      up = await fetch(target, { headers: { "chave-api-dados": env.TRANSPARENCIA_KEY, accept: "application/json", "user-agent": "MergeDesk/1.0" } });
    } catch { up = null; }
    if (up && up.status !== 429 && up.status < 500) break;
    if (i === 0) await new Promise((res) => setTimeout(res, 1200));
  }
  if (!up || up.status >= 500) return json({ error: "O Portal da Transparência não respondeu. Tente de novo em alguns minutos.", code: "gov_down" }, 503);
  if (up.status === 401 || up.status === 403) {
    ctx.waitUntil(govAlert(env, up.status));
    return json({ error: "Consulta ao Portal da Transparência indisponível agora.", code: "gov_off" }, 503);
  }
  if (up.status === 429) return json({ error: GOV_BUSY, code: "gov_busy" }, 429);
  const body = up.ok ? await up.text() : "[]";                         // 400/404 = sem dados para esse filtro
  if (up.ok) {
    if (cache) ctx.waitUntil(cache.put(ck, new Response(body, { headers: { "content-type": "application/json", "cache-control": "public, max-age=43200" } })));
    if (await env.LICENSES.get("govalert")) ctx.waitUntil(env.LICENSES.delete("govalert"));   // voltou a funcionar
  }
  return new Response(body, { status: 200, headers: { "content-type": "application/json; charset=utf-8" } });
}

// ------------------------------------------------------------------ bases de due diligence no R2 (PGFN, IBAMA, MTE)
// scripts/publicar_bases_dd.py grava dd/<base>/<ver>/part-N.txt (linhas "RAIZ8\tjson" em ordem), o índice
// dd/<base>/<ver>/index.json = {prefixo4: [parte, início, tamanho]} e, por último, dd/<base>/atual.json.
// Aqui lemos só o pedaço do prefixo da empresa pedida (leitura parcial do R2): rápido e barato.
const DD_BASES = ["pgfn", "ibama", "mte"];
const _dd = new Map();                                   // cache por instância: base -> {t, meta, index}
async function ddMeta(env, base) {
  const c = _dd.get(base);
  if (c && Date.now() - c.t < 10 * 60 * 1000) return c;
  const mo = await env.DADOS.get(`dd/${base}/atual.json`);
  let v = { t: Date.now(), meta: null, index: null };
  if (mo) {
    const meta = JSON.parse(await mo.text());
    const io = await env.DADOS.get(`dd/${base}/${meta.ver}/index.json`);
    v = { t: Date.now(), meta, index: io ? JSON.parse(await io.text()) : {} };
  }
  _dd.set(base, v);
  return v;
}
async function ddFind(env, base, raiz) {
  const { meta, index } = await ddMeta(env, base);
  if (!meta) return { off: true };
  const out = { ver: meta.ver, rec: null };
  const loc = index[raiz.slice(0, 4)];
  if (!loc) return out;
  const o = await env.DADOS.get(`dd/${base}/${meta.ver}/part-${loc[0]}.txt`, { range: { offset: loc[1], length: loc[2] } });
  if (!o) return out;
  const txt = await o.text(), key = raiz + "\t";
  let i = txt.startsWith(key) ? 0 : txt.indexOf("\n" + key);
  if (i < 0) return out;
  if (i > 0) i += 1;
  const end = txt.indexOf("\n", i);
  try { out.rec = JSON.parse(txt.slice(i + key.length, end < 0 ? txt.length : end)); } catch { out.rec = null; }
  return out;
}
async function apiDd(request, env, cnpj) {
  const r = await aiLic(env, { key: request.headers.get("x-sfa-key"), machine: request.headers.get("x-sfa-machine") });
  if (r.err) return r.err;
  const st = state(r.lic);
  if (!st.ok) return json({ error: st.msg || "Licença inativa.", code: st.code }, 403);
  if (!env.DADOS) return json({ error: "Bases de due diligence indisponíveis agora." }, 503);
  const d = String(cnpj || "").replace(/\D/g, "");
  if (d.length !== 14 && d.length !== 8) return json({ error: "Informe um CNPJ válido (14 dígitos)." }, 400);
  const now = Date.now(), k = "DD:" + r.lic.key, arr = (_hits.get(k) || []).filter((t) => now - t < 60000);
  arr.push(now); _hits.set(k, arr);
  if (arr.length > 120) return json({ error: "Muitas consultas seguidas. Tente de novo em um minuto.", code: "dd_busy" }, 429);
  const raiz = d.slice(0, 8), out = { cnpj: d, raiz, bases: {} };
  await Promise.all(DD_BASES.map(async (b) => {
    try { out.bases[b] = await ddFind(env, b, raiz); } catch { out.bases[b] = { erro: true }; }
  }));
  return json(out);
}

/** A conta do provedor de IA parou (limite de gastos ou crédito): marca no painel e avisa por e-mail (1x a cada 12 h). */
async function aiAlert(env, reason, detail) {
  const prev = await kvJson(env, "aialert");
  const now = new Date().toISOString();
  await env.LICENSES.put("aialert", JSON.stringify({ ts: now, reason, detail: String(detail || "").slice(0, 300),
    since: (prev && prev.since) || now, mailed: (prev && prev.mailed) || "" }), { expirationTtl: 2 * 86400 });
  if (prev && prev.mailed && Date.now() - Date.parse(prev.mailed) < 12 * 3600 * 1000) return;
  await notifyEmail(env, "MergeDesk: IA parada (" + reason + ")", [
    "A IA do MergeDesk está recusando as análises dos clientes.", "",
    "Motivo: " + reason + ".", "Detalhe técnico: " + String(detail || "").slice(0, 300), "",
    "O que fazer: no console do provedor de IA, aumente o limite de gastos ou adicione crédito na conta/workspace do MergeDesk.",
    "Enquanto isso, os clientes veem a mensagem de manutenção e as análises que falham não são descontadas.",
  ]);
  const cur = await kvJson(env, "aialert");
  if (cur) { cur.mailed = now; await env.LICENSES.put("aialert", JSON.stringify(cur), { expirationTtl: 2 * 86400 }); }
}

async function apiAiMessages(request, env, ctx) {
  const cfg = aiCfg(env), token = request.headers.get("x-api-key") || "";
  const job = token.startsWith("sfa_") ? await kvJson(env, "aij:" + token) : null;
  if (!job || job.ended) return aiErr(401, "authentication_error", "Sessão de análise inválida ou encerrada. Tente de novo.");
  const kc = cfg.kinds[job.kind];
  if (!kc || !env.AI_PROVIDER_KEY || !cfg.enabled) return aiErr(503, "api_error", "A IA do MergeDesk está em manutenção. Tente de novo em alguns minutos.");
  if (job.calls >= kc.max_calls) return aiErr(429, "rate_limit_error", "Esta análise atingiu o limite de etapas. Tente de novo.");
  if (job.usd >= kc.max_usd) return aiErr(429, "rate_limit_error", "Esta análise atingiu o limite de processamento. Tente de novo.");
  let body;
  try { body = await request.json(); } catch { return aiErr(400, "invalid_request_error", "Pedido inválido."); }
  if (kc.one_round) {        // uma pesquisa = um pedido (Investidas PE: até 8 fundos); continuações do mesmo pedido seguem
    const first = Array.isArray(body.messages) && body.messages[0] ? JSON.stringify(body.messages[0].content) : "";
    let h = 0x811c9dc5;
    for (let i = 0; i < first.length; i++) h = Math.imul(h ^ first.charCodeAt(i), 16777619);
    const fp = (h >>> 0).toString(16);
    if (job.fp && job.fp !== fp) return aiErr(400, "invalid_request_error", kc.one_round);
    if (!job.fp) job.fp = fp;
  }
  // o servidor decide o modelo: "sfa-fallback" = modelo reserva (quando o principal recusa o material)
  const model = body.model === "sfa-fallback" ? kc.fallback : kc.model;
  body.model = model;
  body.max_tokens = Math.min(+body.max_tokens || kc.max_tokens, kc.max_tokens);
  delete body.speed; delete body.service_tier; delete body.fallbacks;
  aiTune(body, kc);
  {                                                 // relê: a análise pode ter sido encerrada enquanto o pedido chegava
    const fresh = await kvJson(env, "aij:" + token);
    if (!fresh || fresh.ended) return aiErr(401, "authentication_error", "Sessão de análise inválida ou encerrada. Tente de novo.");
    if (job.fp && !fresh.fp) fresh.fp = job.fp;     // trava de "uma rodada" (Investidas PE)
    fresh.calls = (+fresh.calls || 0) + 1; fresh.inflight = (+fresh.inflight || 0) + 1;
    await env.LICENSES.put("aij:" + token, JSON.stringify(fresh), { expirationTtl: cfg.job_ttl_s });
    await env.LICENSES.put(aiLockKey(fresh.key, fresh.machine), JSON.stringify({ token, kind: fresh.kind, at: fresh.created }),
      { expirationTtl: AI_LOCK_TTL_S });            // análise longa: renova a trava a cada etapa
  }
  const settle = async (ok) => {                    // pedido terminou: tira o "em andamento" sem apagar o "encerrada"
    const fresh = await kvJson(env, "aij:" + token);
    if (!fresh) return;
    fresh.inflight = Math.max(0, (+fresh.inflight || 0) - 1);
    if (ok) fresh.calls_ok = (+fresh.calls_ok || 0) + 1;
    await env.LICENSES.put("aij:" + token, JSON.stringify(fresh), { expirationTtl: cfg.job_ttl_s });
  };
  const headers = { "content-type": "application/json", "x-api-key": env.AI_PROVIDER_KEY,
    "anthropic-version": request.headers.get("anthropic-version") || "2023-06-01" };
  const beta = request.headers.get("anthropic-beta");
  if (beta) headers["anthropic-beta"] = beta;
  let up;
  try {
    up = await fetch(AI_UPSTREAM, { method: "POST", headers, body: JSON.stringify(body) });
    if (up.status === 400 && body.cache_control) {           // cache automático recusado: repete sem ele (400 não é cobrado)
      const txt = await up.clone().text();
      if (/cache_control/i.test(txt)) { delete body.cache_control; up = await fetch(AI_UPSTREAM, { method: "POST", headers, body: JSON.stringify(body) }); }
    }
  }
  catch { await settle(false); return aiErr(529, "overloaded_error", "Não consegui falar com a IA agora. Tente de novo em alguns minutos."); }
  if (!up.ok) {
    await settle(false);
    let type = "api_error", detail = "";
    try { const e = (await up.json()).error || {}; type = e.type || type; detail = String(e.message || ""); } catch {}
    // detalhe técnico (sem nomes de fornecedor) para o app decidir o que fazer; o cliente vê só a mensagem
    detail = detail.replace(/anthropic|claude/gi, "provedor").slice(0, 300);
    if (/usage limit|credit balance|billing|spend limit/i.test(detail)) {      // problema da NOSSA conta, não do pedido
      ctx.waitUntil(aiAlert(env, /credit/i.test(detail) ? "sem crédito na conta" : "limite de gastos atingido", detail));
      return aiErr(503, "api_error", "A IA do MergeDesk está em manutenção. Tente de novo mais tarde.");
    }
    const msg = up.status === 429 ? AI_CHEIO
      : up.status === 529 || up.status >= 500 ? "A IA do MergeDesk está com muita procura agora. Tente de novo em alguns minutos."
      : up.status === 400 ? "A IA não conseguiu processar este pedido (" + type + ")."
      : "A IA do MergeDesk está em manutenção. Tente de novo em alguns minutos.";
    return aiErr(up.status === 400 ? 400 : up.status === 429 ? 429 : 503, type, msg, up.status === 400 ? detail : "");
  }
  await settle(true);
  if (await env.LICENSES.get("aialert")) ctx.waitUntil(env.LICENSES.delete("aialert"));   // voltou a funcionar
  if (body.stream && up.body) {
    return new Response(aiMeteredStream(env, cfg, token, model, up.body, ctx),
      { status: 200, headers: { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store" } });
  }
  const data = await up.json();
  ctx.waitUntil(aiMeter(env, cfg, token, model, data.usage));
  return json(data);
}

const CORS = { "access-control-allow-origin": "*", "access-control-allow-methods": "GET, POST, OPTIONS", "access-control-allow-headers": "content-type" };
// ------------------------------------------------------------------ aviso por e-mail para o dono (vendas, leads, alertas)
// Pelo Resend (não depende de onde o domínio recebe e-mail: desde out/2026 o recebimento vai para o Google Workspace);
// sem a chave do Resend, ou se ele falhar, tenta o Cloudflare Email Routing (binding NOTIFY), o caminho antigo.
function b64utf8(str) { let bin = ""; for (const x of new TextEncoder().encode(str)) bin += String.fromCharCode(x); return btoa(bin); }
async function notifyEmail(env, subject, lines, replyTo) {
  if (!env.NOTIFY_TO) return;
  const okReply = replyTo && /^[^\s@<>"]+@[^\s@<>"]+$/.test(replyTo);
  if (env.RESEND_API_KEY) {
    try {
      const r = await fetch("https://api.resend.com/emails", {
        method: "POST", headers: { Authorization: "Bearer " + env.RESEND_API_KEY, "content-type": "application/json" },
        body: JSON.stringify({ from: `MergeDesk <${env.NOTIFY_FROM || "avisos@mergedesk.com.br"}>`, to: [env.NOTIFY_TO],
          ...(okReply ? { reply_to: replyTo } : {}), subject, text: lines.filter(Boolean).join("\n") }) });
      if (r.ok) return;
      console.log("aviso pelo Resend falhou:", r.status, (await r.text()).slice(0, 200));
    } catch (e) { console.log("aviso pelo Resend falhou:", String(e)); }
  }
  if (!env.NOTIFY) return;
  try {
    const { EmailMessage } = await import("cloudflare:email");
    const from = env.NOTIFY_FROM || "avisos@mergedesk.com.br";
    const body = lines.filter(Boolean).join("\r\n");
    const raw = [
      `From: "MergeDesk" <${from}>`, `To: ${env.NOTIFY_TO}`,
      replyTo && /^[^\s@<>"]+@[^\s@<>"]+$/.test(replyTo) ? `Reply-To: ${replyTo}` : "",
      `Subject: =?UTF-8?B?${b64utf8(subject)}?=`, `Date: ${new Date().toUTCString()}`,
      `Message-ID: <${crypto.randomUUID()}@mergedesk.com.br>`, "MIME-Version: 1.0",
      "Content-Type: text/plain; charset=utf-8", "Content-Transfer-Encoding: base64", "",
      b64utf8(body).replace(/.{76}/g, "$&\r\n"),
    ].filter((l, i) => l !== "" || i > 2).join("\r\n");
    await env.NOTIFY.send(new EmailMessage(from, env.NOTIFY_TO, raw));
  } catch (e) { console.log("aviso por e-mail falhou:", String(e)); }
}
/** E-mail para o CLIENTE (qualquer endereço) pelo Resend. Secret RESEND_API_KEY; sem ela, não envia (e não quebra nada). */
async function customerEmail(env, to, subject, html, text) {
  if (!env.RESEND_API_KEY || !/^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]{2,}$/.test(to || "")) return false;
  try {
    const r = await fetch("https://api.resend.com/emails", {
      method: "POST", headers: { Authorization: "Bearer " + env.RESEND_API_KEY, "content-type": "application/json" },
      body: JSON.stringify({ from: env.MAIL_FROM || "MergeDesk <licencas@mergedesk.com.br>", to: [to],
        reply_to: env.SALES_EMAIL || "contato@mergedesk.com.br", subject, html, text }) });
    if (!r.ok) console.log("e-mail ao cliente falhou:", r.status, (await r.text()).slice(0, 200));
    return r.ok;
  } catch (e) { console.log("e-mail ao cliente falhou:", String(e)); return false; }
}
const escHtml = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const brDate = (iso) => String(iso || "").split("-").reverse().join("/");

/** Depois do pagamento: manda a(s) chave(s) ao comprador (1º pagamento) ou o aviso de renovação. */
async function mailLicense(env, order, first) {
  const keys = order.license_keys && order.license_keys.length ? order.license_keys : [order.license_key].filter(Boolean);
  if (!keys.length || !order.email) return false;
  const lic = await getLic(env, keys[0]);
  const until = brDate(lic && lic.paid_until), nome = String(order.name || "").split(" ")[0] || "olá";
  const plano = order.plan_name || "MergeDesk", ciclo = order.cycle === "anual" ? "anual" : "mensal";
  const sup = env.SALES_EMAIL || "contato@mergedesk.com.br";
  const multi = keys.length > 1;
  const keyRows = keys.map((k, i) => `<tr><td style="padding:6px 0;color:#5b6770;font-size:13px">${multi ? "Computador " + (i + 1) : "Sua chave"}</td>` +
    `<td style="padding:6px 0 6px 14px"><code style="font:600 16px/1.4 Consolas,monospace;letter-spacing:.5px;background:#EEF3F4;padding:4px 10px;border-radius:6px;color:#0E1119">${escHtml(k)}</code></td></tr>`).join("");
  const subject = first ? `Sua chave do MergeDesk (${plano})` : `Pagamento confirmado: MergeDesk renovado até ${until}`;
  const intro = first
    ? `Recebemos o seu pagamento do plano <b>${escHtml(plano)}</b> (${ciclo}). ${multi ? "Estas são as suas chaves de acesso, uma por computador:" : "Esta é a sua chave de acesso:"}`
    : `Recebemos o pagamento da renovação do plano <b>${escHtml(plano)}</b>. ${multi ? "As suas chaves continuam as mesmas:" : "A sua chave continua a mesma:"}`;
  const steps = first ? `<ol style="margin:16px 0 0;padding-left:20px;color:#2b3640;font-size:14px;line-height:1.7">
      <li>Se ainda não tem o app, baixe em <a href="https://mergedesk.com.br/#acesso" style="color:#2F6C78">mergedesk.com.br</a> e instale.</li>
      <li>Abra o MergeDesk, clique em <b>Já tenho uma chave de assinatura</b> (ou em <b>Ativar assinatura</b>, se você estava no teste grátis) e cole a chave${multi ? " (cada computador usa uma chave diferente)" : ""}.</li>
      <li>Pronto: as análises do plano já estão liberadas. Veja o <a href="https://mergedesk.com.br/tutorial" style="color:#2F6C78">tutorial</a> se precisar.</li></ol>` : "";
  const html = `<div style="font-family:Segoe UI,Arial,sans-serif;max-width:560px;margin:0 auto;color:#0E1119">
    <div style="background:#0E1119;color:#fff;padding:18px 22px;border-radius:12px 12px 0 0;font:600 18px Segoe UI,Arial">MergeDesk</div>
    <div style="border:1px solid #E3E8EA;border-top:0;border-radius:0 0 12px 12px;padding:22px">
      <p style="margin:0 0 12px;font-size:15px">Olá, ${escHtml(nome)}!</p>
      <p style="margin:0 0 12px;font-size:14px;line-height:1.6;color:#2b3640">${intro}</p>
      <table style="border-collapse:collapse">${keyRows}</table>
      <p style="margin:14px 0 0;font-size:14px;color:#2b3640">Válida até <b>${escHtml(until)}</b>, com renovação automática pelo mesmo meio de pagamento.</p>
      ${steps}
      <p style="margin:18px 0 0;font-size:12.5px;color:#5b6770;line-height:1.6">Guarde este e-mail. A chave é pessoal: não compartilhe. Dúvidas ou troca de computador: responda este e-mail ou escreva para ${escHtml(sup)}.</p>
    </div></div>`;
  const text = [`Olá, ${nome}!`, "", first ? `Recebemos o seu pagamento do plano ${plano} (${ciclo}).` : `Recebemos o pagamento da renovação do plano ${plano}.`,
    "", ...keys.map((k, i) => (multi ? `Computador ${i + 1}: ` : "Sua chave: ") + k), "", `Válida até ${until}, com renovação automática.`,
    first ? "\nComo ativar: baixe o app em mergedesk.com.br, abra, clique em Já tenho uma chave de assinatura e cole a chave." : "",
    "", `Dúvidas: ${sup}`].join("\n");
  return customerEmail(env, order.email, subject, html, text);
}
const brTime = (iso) => new Date(iso).toLocaleString("pt-BR", { timeZone: "America/Sao_Paulo" });

async function apiLead(request, env) {
  let b = {};
  try { b = JSON.parse(await request.text()); } catch {}
  const name = String(b.name || "").trim().slice(0, 80), fund = String(b.fund || "").trim().slice(0, 120);
  const email = String(b.email || "").trim().toLowerCase().slice(0, 120), msg = String(b.msg || "").trim().slice(0, 1500);
  const kind = b.kind === "order" ? "order" : b.kind === "web" ? "web" : "download";
  const plan = String(b.plan || "").slice(0, 30), cycle = String(b.cycle || "").slice(0, 10);
  const phone = String(b.phone || "").slice(0, 30), cnpj = String(b.cnpj || "").slice(0, 20);
  if (name.length < 2 || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email))
    return new Response(JSON.stringify({ error: "dados inválidos" }), { status: 400, headers: { ...CORS, "content-type": "application/json" } });
  const id = new Date().toISOString() + ":" + newKey().slice(-4);
  const ts = new Date().toISOString();
  await env.LICENSES.put("lead:" + id, JSON.stringify({ id, name, fund, email, msg, kind, plan, cycle, phone, cnpj, ts,
    origin: request.headers.get("origin") || "" }), { expirationTtl: 60 * 60 * 24 * 730 });
  await notifyEmail(env,
    kind === "order" ? `Novo pedido no site: ${name} (${fund || "—"})` : `Novo cadastro para o teste grátis${kind === "web" ? " no navegador" : ""}: ${name} (${fund || "—"})`,
    [kind === "order" ? "Alguém iniciou um pedido de assinatura no site." : kind === "web" ? "Alguém se cadastrou no site para usar o MergeDesk no navegador (teste grátis)." : "Alguém se cadastrou no site para baixar o MergeDesk (teste grátis).",
     "", `Nome: ${name}`, `Fundo/empresa: ${fund || "—"}`, `E-mail: ${email}`, phone ? `WhatsApp: ${phone}` : "",
     plan ? `Plano: ${plan} ${cycle || ""}` : "", msg ? `Mensagem: ${msg}` : "", `Data: ${brTime(ts)}`,
     "", "Responda este e-mail para falar direto com a pessoa.", "Todos os contatos: https://api.mergedesk.com.br/admin (aba Leads do site)"],
    email);
  return new Response(JSON.stringify({ ok: true }), { headers: { ...CORS, "content-type": "application/json" } });
}


// ------------------------------------------------------------------ pagamento (Asaas)
function asaasBase(env) {
  const k = String(env.ASAAS_API_KEY || "");
  return (env.ASAAS_ENV === "production" || k.startsWith("$aact_prod_")) ? "https://api.asaas.com/v3" : "https://api-sandbox.asaas.com/v3";
}
async function asaas(env, method, path, body) {
  const r = await fetch(asaasBase(env) + path, { method, headers: { access_token: env.ASAAS_API_KEY, "content-type": "application/json",
    "User-Agent": "mergedesk-license-worker" }, body: body === undefined ? undefined : JSON.stringify(body) });
  let d = {}; try { d = await r.json(); } catch {}
  if (!r.ok) {
    const msg = (d.errors && d.errors[0] && d.errors[0].description) || ("Asaas " + r.status);
    const e = new Error(msg); e.status = r.status; throw e;
  }
  return d;
}
function onlyDigits(s) { return String(s || "").replace(/\D/g, ""); }
function cors(obj, status = 200) {
  return new Response(JSON.stringify(obj), { status, headers: { ...CORS, "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
}
function planOf(env, id) { return (offer(env).plans || []).find((p) => p.id === id); }
function chargeFor(env, pl, cycle) {
  const o = offer(env), f = o.founder && o.founder.active && pl.founder_price, m = f ? pl.founder_price : pl.price;
  if (cycle === "anual" && pl.annual_price) return Math.round(pl.annual_price * 12 * 100) / 100;   // preço anual próprio (R$/mês × 12)
  return cycle === "anual" ? Math.round(m * (12 - (o.annual_months_free || 0)) * 100) / 100 : m;
}

async function apiCheckout(request, env) {
  if (!env.ASAAS_API_KEY) return cors({ error: "Pagamento online ainda não configurado. Fale com a nossa equipe." }, 503);
  let b = {}; try { b = JSON.parse(await request.text()); } catch {}
  const pl = planOf(env, String(b.plan || "")), cycle = b.cycle === "anual" ? "anual" : "mensal";
  if (!pl) return cors({ error: "Plano inválido." }, 400);
  const name = String(b.name || "").trim().slice(0, 80), fund = String(b.fund || "").trim().slice(0, 120);
  const email = String(b.email || "").trim().toLowerCase().slice(0, 120), doc = onlyDigits(b.cpfCnpj);
  const phone = onlyDigits(b.phone).slice(0, 13);
  const method = b.method === "card" ? "card" : "pix";   // sem boleto
  if (name.length < 2) return cors({ error: "Informe seu nome." }, 400);
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return cors({ error: "Informe um e-mail válido." }, 400);
  if (doc.length !== 11 && doc.length !== 14) return cors({ error: "Informe um CPF ou CNPJ válido para a cobrança." }, 400);
  // licença do app (teste grátis ou assinatura vencida): o pagamento vai para a MESMA chave
  let licKey = "";
  const k = normKey(b.key), machine = String(b.machine || "");
  if (k && machine) { const lic = await getLic(env, k); if (lic && (lic.machines || []).some((x) => x.id === machine)) licKey = k; }
  const id = "ord_" + newKey().replace(/[^A-Z0-9]/g, "").toLowerCase();
  let renewKeys = null;
  try {
    // já existe assinatura deste CPF/CNPJ?
    const actId = await env.LICENSES.get("subdoc:" + doc);
    const actV = actId ? await env.LICENSES.get("order:" + actId) : null;
    if (actV) {
      const act = JSON.parse(actV);
      const grp = act.status === "paid" ? await orderGroup(env, act) : [];
      const until = grp.length ? grp[0].paid_until || "" : "";
      if (until && until >= todayISO() && grp[0].status !== "suspended")
        return cors({ error: "Já existe uma assinatura ativa para este CPF/CNPJ (válida até " + until.split("-").reverse().join("/") +
          "). Para mudar de plano ou adicionar computadores, fale com " + (env.SALES_EMAIL || "contato@mergedesk.com.br") + "." }, 409);
      // assinatura antiga vencida: cancela a cobrança recorrente antiga e renova as MESMAS chaves
      if (act.subscription) { try { await asaas(env, "DELETE", "/subscriptions/" + act.subscription); } catch {} }
      if (grp.length) renewKeys = grp.map((l) => l.key);
    }
    // pedido anterior ainda não pago (ex.: trocou de Pix para cartão): cancela para não cobrar em dobro
    const pendId = await env.LICENSES.get("pendoc:" + doc);
    const pendV = pendId ? await env.LICENSES.get("order:" + pendId) : null;
    if (pendV) {
      const old = await reconcile(env, JSON.parse(pendV), true);
      if (old.status === "paid")
        return cors({ error: "O pagamento do seu pedido anterior acabou de ser confirmado. Veja a sua chave em mergedesk.com.br/obrigado?order=" + old.id }, 409);
      if (old.status === "pending") await cancelOrder(env, old, "replaced");
    }
    let cust = null;
    const found = await asaas(env, "GET", "/customers?cpfCnpj=" + doc);
    if (found.data && found.data.length) {
      cust = found.data[0];
      // Cadastro de um pedido antigo (ou de um teste) com o mesmo CPF/CNPJ: passa a valer o que a pessoa digitou agora,
      // senão a página do Asaas mostra o nome antigo e as cobranças vão para o e-mail antigo. Só manda o que mudou.
      const novo = { name: fund || name, email, externalReference: email, ...(phone ? { mobilePhone: phone } : {}), ...(fund ? { company: fund } : {}) };
      const mudou = cust.name !== novo.name || String(cust.email || "").toLowerCase() !== email || (phone && cust.mobilePhone !== phone) || (fund && cust.company !== fund);
      if (mudou) {
        try { cust = { ...cust, ...(await asaas(env, "PUT", "/customers/" + cust.id, novo)) }; }
        catch (e) { console.log("cliente do Asaas não atualizado:", String((e && e.message) || e)); }
      }
    } else cust = await asaas(env, "POST", "/customers", { name: fund || name, email, cpfCnpj: doc, mobilePhone: phone || undefined,
      company: fund || undefined, externalReference: email, notificationDisabled: false });
    const value = chargeFor(env, pl, cycle);
    const sub = await asaas(env, "POST", "/subscriptions", { customer: cust.id, billingType: method === "card" ? "CREDIT_CARD" : "PIX", value,
      nextDueDate: todayISO(), cycle: cycle === "anual" ? "YEARLY" : "MONTHLY",
      description: "MergeDesk — " + pl.name + " (" + cycle + ")", externalReference: id });
    const pays = await asaas(env, "GET", "/subscriptions/" + sub.id + "/payments");
    const first = (pays.data || [])[0] || {};
    let pix = null;
    if (method === "pix" && first.id) {
      try {
        const q = await asaas(env, "GET", "/payments/" + first.id + "/pixQrCode");
        if (q && q.payload) pix = { image: q.encodedImage || "", payload: q.payload, expires: q.expirationDate || "" };
      } catch {}
    }
    const order = { id, status: "pending", plan: pl.id, plan_name: pl.name, cycle, value, name, fund, email, cpfCnpj: doc, phone,
      license_key: licKey, license_keys: renewKeys || undefined, customer: cust.id, subscription: sub.id, invoice_url: first.invoiceUrl || "", method, payment: first.id || "", pix, created_at: new Date().toISOString() };
    await env.LICENSES.put("order:" + id, JSON.stringify(order));
    await env.LICENSES.put("sub:" + sub.id, id);
    await env.LICENSES.put("pend:" + id, order.created_at, { expirationTtl: 60 * 60 * 24 * 30 });
    await env.LICENSES.put("pendoc:" + doc, id, { expirationTtl: 60 * 60 * 24 * 30 });
    if (licKey) await env.LICENSES.put("pendkey:" + licKey, id, { expirationTtl: 60 * 60 * 24 * 30 });
    const leadId = order.created_at + ":" + id.slice(-4);
    await env.LICENSES.put("lead:" + leadId, JSON.stringify({ id: leadId, kind: "order", order: id,
      plan: pl.id, cycle, name, fund, email, phone, cnpj: doc, ts: order.created_at }), { expirationTtl: 60 * 60 * 24 * 730 });
    return cors({ order: id, invoice_url: order.invoice_url, method, pix, value, plan: pl.name, cycle });
  } catch (e) {
    return cors({ error: "Não foi possível gerar a cobrança: " + (e.message || "erro no Asaas") }, 502);
  }
}

async function apiOrder(env, id) {
  const v = await env.LICENSES.get("order:" + String(id || "").slice(0, 40));
  if (!v) return cors({ error: "Pedido não encontrado." }, 404);
  const o = await reconcile(env, JSON.parse(v));
  const paid = o.status === "paid";
  return cors({ status: o.status, plan: o.plan_name, cycle: o.cycle, value: o.value, invoice_url: o.invoice_url,
    method: o.method || "", pix: paid ? null : (o.pix || null),
    license_key: paid ? o.license_key : "", license_keys: paid ? (o.license_keys || [o.license_key]) : [] });
}

async function applyPayment(env, order, pay) {
  const pl = planOf(env, order.plan) || { name: order.plan_name || order.plan, price: order.value, seats: 1 };
  const months = order.cycle === "anual" ? 12 : 1, n = Math.max(1, pl.seats || 1);
  const firstKey = (order.license_keys && order.license_keys[0]) || order.license_key;
  let base = firstKey ? await getLic(env, firstKey) : null;
  if (!base) {
    let k = newKey(); while (await getLic(env, k)) k = newKey();
    base = { key: k, kind: "paid", customer: order.fund || order.name, contact: order.name, email: order.email, plan: pl.name,
      price: 0, seats: 1, grace_days: DEFAULT_GRACE, notes: "", status: "active", paid_until: "", machines: [],
      created_at: new Date().toISOString(), history: [] };
    logEv(base, "criada pelo pagamento", "Asaas · " + pl.name + " " + order.cycle);
    await putLic(env, base);
  }
  if (pay.id && (base.paid_ids || []).includes(pay.id)) return base;   // já aplicado
  if (base.kind === "trial") {
    base.kind = "paid"; delete base.max_uses; base.paid_until = "";
    logEv(base, "teste convertido em assinatura", pl.name + " " + order.cycle);
  }
  base.plan = pl.name;
  const group = await ensureGroup(env, base, n);
  const start = base.paid_until && base.paid_until > todayISO() ? base.paid_until : todayISO();
  const until = addMonths(start, months);
  const billing = { provider: "asaas", customer: order.customer, subscription: order.subscription, cycle: order.cycle,
    last_payment: pay.id || "", last_paid_at: new Date().toISOString(), value: pay.value || order.value };
  const monthly = order.cycle === "anual" ? Math.round(order.value / 12) : order.value;
  for (const [i, lic] of group.entries()) {
    const prev = lic.paid_until;
    Object.assign(lic, { kind: "paid", plan: pl.name, status: "active", seats: 1, grace_days: DEFAULT_GRACE, paid_until: until,
      billing, price: i === 0 ? monthly : 0, customer: base.customer, contact: base.contact, email: base.email });
    delete lic.max_uses;
    if (pay.id) lic.paid_ids = [...(lic.paid_ids || []), pay.id].slice(-40);
    logEv(lic, "pagamento confirmado", "Asaas " + (pay.billingType || "") + " · " + (prev || "—") + " → " + until);
    await putLic(env, lic);
  }
  const keys = group.map((l) => l.key);
  if (order.status !== "paid" || JSON.stringify(order.license_keys || []) !== JSON.stringify(keys)) {
    order.status = "paid"; order.license_key = keys[0]; order.license_keys = keys; order.paid_at = order.paid_at || new Date().toISOString();
    await env.LICENSES.put("order:" + order.id, JSON.stringify(order));
  }
  await clearPending(env, order);
  if (order.cpfCnpj) await env.LICENSES.put("subdoc:" + order.cpfCnpj, order.id);
  return base;
}

const PAID_STATUS = ["RECEIVED", "CONFIRMED", "RECEIVED_IN_CASH"];
const _recon = new Map();   // limita consultas ao Asaas por pedido (por instância)

/** Aplica um pagamento recebido (webhook ou conciliação), sem duplicar. */
async function settle(env, order, pay) {
  if (pay.id && await env.LICENSES.get("payev:" + pay.id)) return null;
  if (order.value && pay.value != null && Number(pay.value) + 0.01 < Number(order.value)) {
    order.review = "valor pago (" + pay.value + ") menor que o do pedido (" + order.value + ")";
    await env.LICENSES.put("order:" + order.id, JSON.stringify(order));
    return null;
  }
  const first = order.status !== "paid";
  const lic = await applyPayment(env, order, pay);
  if (pay.id) await env.LICENSES.put("payev:" + pay.id, lic.key, { expirationTtl: 60 * 60 * 24 * 400 });
  try { await mailLicense(env, order, first); } catch {}   // chave por e-mail ao comprador (ou aviso de renovação)
  return lic;
}

/** Pedido pendente: confere no Asaas se já foi pago (rede de segurança caso o webhook falhe ou atrase). */
async function reconcile(env, order, force) {
  if (!order || order.status !== "pending" || !order.subscription || !env.ASAAS_API_KEY) return order;
  const last = _recon.get(order.id) || 0;
  if (!force && Date.now() - last < 15000) return order;
  _recon.set(order.id, Date.now());
  try {
    const pays = await asaas(env, "GET", "/subscriptions/" + order.subscription + "/payments");
    const p = (pays.data || []).find((x) => PAID_STATUS.includes(x.status));
    if (p) {
      await settle(env, order, p);
      const nv = await env.LICENSES.get("order:" + order.id);
      if (nv) return JSON.parse(nv);
    }
  } catch {}
  return order;
}

function isoPlusDays(n) { return new Date(Date.now() + n * 86400000).toISOString().slice(0, 10); }

/** Assinatura ativa perto de vencer: aplica pagamentos de renovação que o webhook não entregou. */
async function renewCheck(env, lic) {
  const sid = lic.billing.subscription, last = _recon.get("r:" + sid) || 0;
  if (Date.now() - last < 10 * 60 * 1000 || !env.ASAAS_API_KEY) return false;
  _recon.set("r:" + sid, Date.now());
  try {
    const oid = await env.LICENSES.get("sub:" + sid), ov = oid ? await env.LICENSES.get("order:" + oid) : null;
    if (!ov) return false;
    const order = JSON.parse(ov), pays = await asaas(env, "GET", "/subscriptions/" + sid + "/payments");
    let applied = false;
    for (const p of (pays.data || []).filter((x) => PAID_STATUS.includes(x.status)).reverse()) {
      if ((lic.paid_ids || []).includes(p.id)) continue;
      if (await settle(env, order, p)) applied = true;
    }
    return applied;
  } catch { return false; }
}

/** Rotina agendada: confere renovações das assinaturas que vencem nos próximos 2 dias. */
async function sweepRenewals(env) {
  let cursor; const lim = isoPlusDays(2);
  do {
    const page = await env.LICENSES.list({ prefix: "subdoc:", cursor });
    for (const k of page.keys) {
      const oid = await env.LICENSES.get(k.name), ov = oid ? await env.LICENSES.get("order:" + oid) : null;
      if (!ov) continue;
      const o = JSON.parse(ov), key = (o.license_keys && o.license_keys[0]) || o.license_key;
      const lic = key ? await getLic(env, key) : null;
      if (lic && lic.billing && lic.billing.subscription && lic.paid_until && lic.paid_until <= lim && lic.status !== "suspended") await renewCheck(env, lic);
    }
    cursor = page.list_complete ? null : page.cursor;
  } while (cursor);
}

async function clearPending(env, order) {
  await env.LICENSES.delete("pend:" + order.id);
  if (order.cpfCnpj && (await env.LICENSES.get("pendoc:" + order.cpfCnpj)) === order.id) await env.LICENSES.delete("pendoc:" + order.cpfCnpj);
  if (order.license_key && (await env.LICENSES.get("pendkey:" + order.license_key)) === order.id) await env.LICENSES.delete("pendkey:" + order.license_key);
}

/** Cancela no Asaas a assinatura de um pedido que nunca foi pago (sem cobranças futuras). */
async function cancelOrder(env, order, status) {
  if (order.subscription) { try { await asaas(env, "DELETE", "/subscriptions/" + order.subscription); } catch {} }
  order.status = status; order.closed_at = new Date().toISOString(); order.pix = null;
  await env.LICENSES.put("order:" + order.id, JSON.stringify(order));
  await clearPending(env, order);
}

/** Rotina agendada: concilia pedidos pendentes e cancela os abandonados há mais de 3 dias. */
async function sweepPending(env) {
  let cursor;
  do {
    const page = await env.LICENSES.list({ prefix: "pend:", cursor });
    for (const k of page.keys) {
      const id = k.name.slice(5), ov = await env.LICENSES.get("order:" + id);
      if (!ov) { await env.LICENSES.delete(k.name); continue; }
      let o = JSON.parse(ov);
      if (o.status !== "pending") { await clearPending(env, o); continue; }
      o = await reconcile(env, o, true);
      if (o.status === "pending" && Date.now() - Date.parse(o.created_at) > 3 * 24 * 3600 * 1000) await cancelOrder(env, o, "expired");
    }
    cursor = page.list_complete ? null : page.cursor;
  } while (cursor);
}

async function orderGroup(env, order) {
  const first = (order.license_keys && order.license_keys[0]) || order.license_key;
  const lic = first ? await getLic(env, first) : null;
  return lic ? groupLics(env, lic) : [];
}

async function apiAsaasWebhook(request, env) {
  if (!env.ASAAS_WEBHOOK_TOKEN || !sameStr(request.headers.get("asaas-access-token"), env.ASAAS_WEBHOOK_TOKEN))
    return json({ error: "não autorizado" }, 401);
  let b = {}; try { b = await request.json(); } catch {}
  const ev = String(b.event || ""), pay = b.payment || {};
  try {
    const orderId = pay.externalReference && String(pay.externalReference).startsWith("ord_") ? pay.externalReference
      : (pay.subscription ? await env.LICENSES.get("sub:" + pay.subscription) : null);
    const ov = orderId ? await env.LICENSES.get("order:" + orderId) : null;
    if (!ov) return json({ ok: true, ignored: "pedido desconhecido" });
    const order = JSON.parse(ov);
    if (ev === "PAYMENT_CONFIRMED" || ev === "PAYMENT_RECEIVED") {
      if (order.status === "replaced" || order.status === "expired") {
        // pagou um pedido que já tínhamos cancelado (raro): aplica mesmo assim — o cliente pagou
        order.status = "pending";
      }
      const lic = await settle(env, order, pay);
      return json({ ok: true, license: lic ? lic.key : null, duplicate: !lic });
    }
    if (order.status !== "paid") return json({ ok: true, ignored: "pedido não pago" });
    if (ev === "PAYMENT_REFUNDED" || ev === "PAYMENT_CHARGEBACK_REQUESTED") {
      for (const lic of await orderGroup(env, order)) {
        lic.status = "suspended"; logEv(lic, "suspensa automaticamente", ev === "PAYMENT_REFUNDED" ? "pagamento estornado" : "chargeback"); await putLic(env, lic);
      }
      return json({ ok: true });
    }
    if (ev === "SUBSCRIPTION_DELETED" || ev === "SUBSCRIPTION_INACTIVATED") {
      for (const lic of await orderGroup(env, order)) {
        logEv(lic, "assinatura cancelada no Asaas", "acesso segue até " + (lic.paid_until || "—")); await putLic(env, lic);
      }
      return json({ ok: true });
    }
    return json({ ok: true, ignored: ev });
  } catch (e) {
    return json({ error: "falha ao processar" }, 500);   // o Asaas reenvia depois
  }
}

async function apiGroup(request, env) {
  const b = await readBody(request);
  const lic = await getLic(env, normKey(b.key));
  const machine = String(b.machine || "");
  if (!lic || !(lic.machines || []).some((x) => x.id === machine)) return json({ error: "Licença não vinculada a este computador." }, 403);
  const group = await groupLics(env, lic);
  return json({ keys: group.map((l, i) => ({ n: i + 1, key: l.key, this: l.key === lic.key,
    in_use: (l.machines || []).length > 0, machine_name: l.key === lic.key ? "este computador" : ((l.machines || [])[0] || {}).name || "" })) });
}

async function apiDeactivate(request, env) {
  // A chave fica presa ao computador: o cliente não desativa sozinho (evita rodízio entre computadores).
  // Teste grátis e licenças pagas só trocam de computador pelo painel (Liberar o computador).
  return json({ error: "A troca de computador é feita pelo suporte: envie um e-mail para " + (env.SALES_EMAIL || "contato@mergedesk.com.br") + "." }, 403);
  // eslint-disable-next-line no-unreachable
  const b = await readBody(request);
  const key = normKey(b.key), machine = String(b.machine || "").slice(0, 64);
  const lic = await getLic(env, key);
  if (!lic) return json({ ok: true });
  const before = (lic.machines || []).length;
  lic.machines = (lic.machines || []).filter((x) => x.id !== machine);
  if (lic.machines.length !== before) { logEv(lic, "desativação", machine.slice(0, 8)); await putLic(env, lic); }
  return json({ ok: true });
}

// ------------------------------------------------------------------ atualizações (repo privado do GitHub)
function gh(env, url, accept) {
  return fetch(url, { redirect: "manual", headers: {
    Authorization: `Bearer ${env.GH_TOKEN}`, Accept: accept || "application/vnd.github+json",
    "User-Agent": "mergedesk-license-worker", "X-GitHub-Api-Version": "2022-11-28" } });
}
async function latestRelease(env) {
  const r = await gh(env, `https://api.github.com/repos/${env.GH_REPO}/releases/latest`);
  if (!r.ok) throw new Error("release " + r.status);
  const rel = await r.json();
  const asset = (rel.assets || []).find((a) => a.name === ASSET_NAME);
  if (!asset) throw new Error("asset ausente");
  let sha = "";
  if (typeof asset.digest === "string" && asset.digest.startsWith("sha256:")) sha = asset.digest.slice(7);
  const mm = /sha256:\s*([a-f0-9]{64})/i.exec(rel.body || "");
  if (!sha && mm) sha = mm[1].toLowerCase();
  return { version: String(rel.tag_name || "").replace(/^v/i, ""), notes: (rel.body || "").replace(/sha256:\s*[a-f0-9]{64}/i, "").trim(),
           size: asset.size, sha256: sha, assetUrl: asset.url };
}
// Arquivos de distribuição guardados no próprio KV, em partes de até 20 MB
// (dist:<nome> = {version, size, sha256, parts, notes}; dist:<nome>:<i> = bytes). Publicados por scripts/publicar_versao.py
async function kvMeta(env, name) { try { return JSON.parse((await env.LICENSES.get("dist:" + name)) || "null"); } catch { return null; } }
async function kvFile(env, name, filename) {
  const meta = await kvMeta(env, name);
  if (!meta || !meta.parts) return null;
  const { readable, writable } = new TransformStream();
  (async () => {
    const w = writable.getWriter();
    try {
      for (let i = 0; i < meta.parts; i++) {
        const part = await env.LICENSES.get("dist:" + name + ":" + i, { type: "arrayBuffer" });
        if (!part) throw new Error("parte ausente " + i);
        await w.write(new Uint8Array(part));
      }
      await w.close();
    } catch (e) { try { await w.abort(e); } catch {} }
  })();
  return new Response(readable, { headers: { "content-type": "application/octet-stream",
    "content-disposition": 'attachment; filename="' + filename + '"', "content-length": String(meta.size), "cache-control": "no-store" } });
}

/** /instalador = instalador leve (se publicado); /instalador/completo = o instalador inteiro; /instalador/sha256 = hash do inteiro. */
async function apiInstallerRoute(env, p) {
  if (p === "/instalador/sha256") {
    const m = await kvMeta(env, "setup");
    if (!m || !m.sha256) return json({ error: "instalador ainda não publicado" }, 404);
    return new Response(m.sha256, { headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
  }
  if (p === "/instalador") {
    const leve = await kvFile(env, "leve", LEVE_NAME);
    if (leve) return leve;
  }
  return apiInstaller(env);
}

async function apiInstaller(env) {
  const fromKv = await kvFile(env, "setup", SETUP_NAME);
  if (fromKv) return fromKv;
  if (!env.GH_TOKEN || !env.GH_REPO) return json({ error: "download ainda não configurado" }, 503);
  try {
    const r = await gh(env, "https://api.github.com/repos/" + env.GH_REPO + "/releases/latest");
    if (!r.ok) return json({ error: "indisponível" }, 502);
    const rel = await r.json();
    const asset = (rel.assets || []).find((a) => a.name === SETUP_NAME);
    if (!asset) return json({ error: "instalador ausente" }, 404);
    let up = await gh(env, asset.url, "application/octet-stream");
    if (up.status >= 300 && up.status < 400) up = await fetch(up.headers.get("location"), { headers: { "User-Agent": "mergedesk-license-worker" } });
    if (!up.ok) return json({ error: "download " + up.status }, 502);
    const h = new Headers({ "content-type": "application/octet-stream", "content-disposition": 'attachment; filename="' + SETUP_NAME + '"', "cache-control": "no-store" });
    const len = up.headers.get("content-length"); if (len) h.set("content-length", len);
    return new Response(up.body, { status: 200, headers: h });
  } catch (e) { return json({ error: "indisponível" }, 502); }
}

// ------------------------------------------------------------------ base de empresas (Prospecção) no R2
// rfb/atual.json = {version, size, sha256, rows, label, parts:[{size, sha256}]}; partes em rfb/<versão>/part-<i>
async function apiRfb(request, env, p) {
  const lic = await getLic(env, normKey(request.headers.get("X-License-Key")));
  if (!lic || !state(lic).ok) return json({ error: "Licença inválida ou inativa." }, 403);
  if (!env.DADOS) return json({ error: "Base de empresas indisponível no momento." }, 503);
  if (p === "/v1/rfb/meta") {
    const o = await env.DADOS.get("rfb/atual.json");
    if (!o) return json({ error: "Base ainda não publicada." }, 404);
    return new Response(o.body, { headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
  }
  const m = /^\/v1\/rfb\/(\d{6})\/part\/(\d{1,3})$/.exec(p);
  if (!m) return json({ error: "not found" }, 404);
  const o = await env.DADOS.get(`rfb/${m[1]}/part-${m[2]}`);
  if (!o) return json({ error: "Parte não encontrada." }, 404);
  return new Response(o.body, { headers: { "content-type": "application/octet-stream", "content-length": String(o.size), "cache-control": "no-store" } });
}

// ------------------------------------------------------------------ base de apoio da aba Transações no R2
// tx/atual.json.gz (scripts/publicar_base_transacoes.py): fatos relevantes de M&A da CVM, múltiplos das listadas e Damodaran
async function apiTxBase(request, env) {
  const lic = await getLic(env, normKey(request.headers.get("X-License-Key")));
  if (!lic || !state(lic).ok) return json({ error: "Licença inválida ou inativa." }, 403);
  if (!env.DADOS) return json({ error: "Base indisponível no momento." }, 503);
  const o = await env.DADOS.get("tx/atual.json.gz");
  if (!o) return json({ error: "Base ainda não publicada." }, 404);
  return new Response(o.body, { headers: { "content-type": "application/gzip", "content-length": String(o.size), "cache-control": "no-store" } });
}

// ------------------------------------------------------------------ Base de Investidas PE no R2 (dez/2026)
// pe/atual.json.gz (scripts/base_investidas.py): investidas de todos os fundos do catálogo, cada uma com a fonte.
// O app baixa a cada 7 dias e consulta todos os fundos de uma vez, sem IA.
// Pesquisas com IA dos clientes (Investidas PE) mandam uma cópia: pe/contrib/<AAAA-MM>/<id>.json, SEM licença nem
// computador (só dados públicos dos fundos). O MergeDesk confere cada linha antes de juntar à base publicada.
// Variáveis: PEBASE_KEYS (licenças que montam a base e leem as cópias) · PEBASE_CONTRIB = "off" desliga as cópias.
function chavesDe(env, nome) {
  return String(env[nome] || "").split(/[\s,;]+/).map(normKey).filter(Boolean);
}
async function apiPeBase(request, env) {
  const lic = await getLic(env, normKey(request.headers.get("X-License-Key")));
  if (!lic || !state(lic).ok) return json({ error: "Licença inválida ou inativa." }, 403);
  if (!env.DADOS) return json({ error: "Base indisponível no momento." }, 503);
  const o = await env.DADOS.get("pe/atual.json.gz");
  if (!o) return json({ error: "Base ainda não publicada." }, 404);
  return new Response(o.body, { headers: { "content-type": "application/gzip", "content-length": String(o.size), "cache-control": "no-store" } });
}
const peTxt = (v, n) => String(v ?? "").replace(/[\u0000-\u001f]+/g, " ").trim().slice(0, n);
const peUrl = (v) => { const u = peTxt(v, 500); return /^https?:\/\/\S+$/i.test(u) ? u : ""; };
function peDeal(d) {
  if (!d || typeof d !== "object") return null;
  const out = { sponsor: peTxt(d.sponsor, 120), investida: peTxt(d.investida || d.deal, 160) };
  if (!out.sponsor || !out.investida) return null;
  for (const [k, n] of [["deal", 160], ["setor", 80], ["subsetor", 200], ["descricao", 600], ["papel", 40], ["plataforma", 160],
                        ["pais", 60], ["data_aquisicao", 20], ["status", 40], ["data_exit", 20]]) out[k] = peTxt(d[k], n);
  out.site = peUrl(d.site); out.fonte = peUrl(d.fonte);
  out.estimado = !out.fonte || d.estimado === true;
  return out;
}
function peTese(t) {
  if (!t || typeof t !== "object") return null;
  try {
    const s = JSON.stringify(t);
    return s.length <= 40000 ? JSON.parse(s) : null;            // a tese vai como veio do app (o MergeDesk confere antes de publicar)
  } catch { return null; }
}
async function apiPeContrib(request, env) {
  if (env.PEBASE_CONTRIB === "off") return json({ ok: false, off: true });
  if (!env.DADOS) return json({ error: "Armazenamento indisponível." }, 503);
  const b = await readBody(request), r = await aiLic(env, b);
  if (r.err) return r.err;
  const token = String(b.token || ""), job = token.startsWith("sfa_") ? await kvJson(env, "aij:" + token) : null;
  // só uma cópia por pesquisa de Investidas PE concluída desta licença
  if (!job || job.kind !== "pedeals" || job.key !== r.lic.key || !job.ended || !job.ok) return json({ error: "Pesquisa não encontrada." }, 404);
  if (job.contrib) return json({ ok: true, repetida: true });
  const deals = (Array.isArray(b.deals) ? b.deals : []).slice(0, 400).map(peDeal).filter(Boolean);
  const teses = (Array.isArray(b.teses) ? b.teses : []).slice(0, 16).map(peTese).filter(Boolean);
  if (!deals.length && !teses.length) return json({ ok: true, vazia: true });
  const mes = aiMonth(), id = job.id;
  await env.DADOS.put(`pe/contrib/${mes}/${id}.json`, JSON.stringify({ data: new Date().toISOString(), deals, teses }),
    { httpMetadata: { contentType: "application/json" } });
  job.contrib = true;
  await env.LICENSES.put("aij:" + token, JSON.stringify(job), { expirationTtl: aiCfg(env).job_ttl_s });
  return json({ ok: true, deals: deals.length, teses: teses.length });
}
// cópias recebidas no mês (só para quem monta a base): ?mes=AAAA-MM&cursor=...
async function apiPeContribList(request, env) {
  const key = normKey(request.headers.get("X-License-Key"));
  if (!key || !chavesDe(env, "PEBASE_KEYS").includes(key)) return json({ error: "not found" }, 404);
  if (!env.DADOS) return json({ error: "Armazenamento indisponível." }, 503);
  const url = new URL(request.url), mes = /^\d{4}-\d{2}$/.test(url.searchParams.get("mes") || "") ? url.searchParams.get("mes") : aiMonth();
  const lst = await env.DADOS.list({ prefix: `pe/contrib/${mes}/`, cursor: url.searchParams.get("cursor") || undefined, limit: 50 });
  const itens = [];
  for (const o of lst.objects) {
    const g = await env.DADOS.get(o.key);
    if (!g) continue;
    try { itens.push({ id: o.key, ...(await g.json()) }); } catch {}
  }
  return json({ mes, itens, cursor: lst.truncated ? lst.cursor : null });
}

// ------------------------------------------------------------------ equipe na nuvem (criptografia de ponta a ponta)
// O servidor NUNCA vê conteúdo, nomes de arquivo nem a chave da equipe: só blocos cifrados com ids aleatórios.
// KV tdev:<gid> = [{id, name, pub, fp, status: active|pending, added_at, approved_by}]
// KV tkey:<gid> = {wraps: {deviceId: b64}, recovery: {salt, wrap}, verifier, created_at}
// R2 team/<gid>/obj/<id> (blob cifrado; customMetadata.by = computador) · team/<gid>/del/<id> (lápide)
async function teamAuth(env, key, machine) {
  const lic = await getLic(env, normKey(key));
  if (!lic || !state(lic).ok) return { err: json({ error: "Licença inválida ou inativa." }, 403) };
  if (!(lic.machines || []).some((m) => m.id === machine)) return { err: json({ error: "Computador não vinculado a esta licença." }, 403) };
  const keys = await groupKeys(env, lic);
  if (!lic.group || keys.length < 2) return { err: json({ error: "A equipe na nuvem faz parte do plano Fundo / Equipe.", code: "sem_equipe" }, 403) };
  if (!env.DADOS) return { err: json({ error: "Armazenamento indisponível no momento." }, 503) };
  return { lic, gid: lic.group };
}
async function teamDevs(env, gid) { try { return JSON.parse((await env.LICENSES.get("tdev:" + gid)) || "[]"); } catch { return []; } }
async function teamKey(env, gid) { try { return JSON.parse((await env.LICENSES.get("tkey:" + gid)) || "null"); } catch { return null; } }
const B64 = /^[A-Za-z0-9+/=_-]{16,4096}$/;

async function apiTeam(request, env, p) {
  const bin = p === "/v1/team/put" || p.startsWith("/v1/team/get/");
  let b = {};
  if (!bin) { try { b = await request.json(); } catch { b = {}; } }
  const key = bin ? request.headers.get("X-License-Key") : b.key;
  const machine = String((bin ? request.headers.get("X-Machine") : b.machine) || "").slice(0, 64);
  const a = await teamAuth(env, key, machine);
  if (a.err) return a.err;
  const gid = a.gid;
  let devs = await teamDevs(env, gid);
  // computador que saiu da licença (troca de PC pelo suporte) sai da equipe e perde a chave embrulhada
  const valid = new Set((await groupLics(env, a.lic)).flatMap((l) => (l.machines || []).map((m) => m.id)));
  const stale = devs.filter((d) => !valid.has(d.id));
  if (stale.length) {
    devs = devs.filter((d) => valid.has(d.id));
    await env.LICENSES.put("tdev:" + gid, JSON.stringify(devs));
    const tk0 = await teamKey(env, gid);
    if (tk0 && tk0.wraps) { for (const d of stale) delete tk0.wraps[d.id]; await env.LICENSES.put("tkey:" + gid, JSON.stringify(tk0)); }
  }
  const me = devs.find((d) => d.id === machine);
  const active = !!(me && me.status === "active");

  if (p === "/v1/team/status") {
    const tk = await teamKey(env, gid);
    // nome de quem usa o computador (Configurações › Equipe), para a lista da equipe e o Histórico
    const person = String(b.person || "").replace(/\s+/g, " ").trim().slice(0, 60);
    if (!me) {                                             // primeiro contato deste computador: registra a chave pública
      if (!B64.test(String(b.pub || ""))) return json({ error: "Chave pública inválida." }, 400);
      devs.push({ id: machine, name: String(b.name || "Computador").slice(0, 60), person, pub: b.pub, fp: String(b.fp || "").slice(0, 40),
        status: "pending", added_at: new Date().toISOString() });
      await env.LICENSES.put("tdev:" + gid, JSON.stringify(devs));
    } else if (b.person !== undefined && (me.person || "") !== person) {
      me.person = person;
      await env.LICENSES.put("tdev:" + gid, JSON.stringify(devs));
    }
    const mine = devs.find((d) => d.id === machine);
    return json({ team: gid.slice(-6).toUpperCase(), has_key: !!tk, me: mine.status,
      wrap: tk && tk.wraps ? tk.wraps[machine] || null : null,
      devices: devs.map((d) => ({ id: d.id, name: d.name, person: d.person || "", fp: d.fp, status: d.status, me: d.id === machine,
        pub: mine.status === "active" && d.status === "pending" ? d.pub : undefined })) });
  }
  if (p === "/v1/team/init") {                             // primeiro computador cria a chave da equipe
    if (await teamKey(env, gid)) return json({ error: "A equipe já foi criada." }, 409);
    if (!me || !B64.test(String(b.wrap || "")) || !b.recovery || !B64.test(String(b.recovery.wrap || "")) || !B64.test(String(b.verifier || "")))
      return json({ error: "Dados inválidos." }, 400);
    await env.LICENSES.put("tkey:" + gid, JSON.stringify({ wraps: { [machine]: b.wrap },
      recovery: { salt: String(b.recovery.salt || "").slice(0, 64), wrap: b.recovery.wrap }, verifier: b.verifier, created_at: new Date().toISOString() }));
    devs = devs.map((d) => d.id === machine ? { ...d, status: "active", approved_by: "criador" } : d);
    await env.LICENSES.put("tdev:" + gid, JSON.stringify(devs));
    return json({ ok: true });
  }
  if (p === "/v1/team/recovery") {                         // blob da recuperação (cifrado com o código da equipe)
    const tk = await teamKey(env, gid);
    if (!tk || !tk.recovery) return json({ error: "Equipe ainda não criada." }, 404);
    return json({ salt: tk.recovery.salt, wrap: tk.recovery.wrap });
  }
  if (p === "/v1/team/join") {                             // entrou com o código: prova que conhece a chave (verificador)
    const tk = await teamKey(env, gid);
    if (!tk || !me || !B64.test(String(b.wrap || ""))) return json({ error: "Dados inválidos." }, 400);
    if (!sameStr(String(b.verifier || ""), tk.verifier)) return json({ error: "Código da equipe incorreto." }, 403);
    tk.wraps[machine] = b.wrap;
    await env.LICENSES.put("tkey:" + gid, JSON.stringify(tk));
    devs = devs.map((d) => d.id === machine ? { ...d, status: "active", approved_by: "código da equipe" } : d);
    await env.LICENSES.put("tdev:" + gid, JSON.stringify(devs));
    return json({ ok: true });
  }
  if (!active) return json({ error: "Este computador ainda não foi aprovado na equipe.", code: "pendente" }, 403);

  if (p === "/v1/team/approve" || p === "/v1/team/deny") {
    const t = devs.find((d) => d.id === String(b.device || ""));
    if (!t || t.status !== "pending") return json({ error: "Pedido não encontrado." }, 404);
    if (p === "/v1/team/deny") {
      devs = devs.filter((d) => d.id !== t.id);
    } else {
      if (!B64.test(String(b.wrap || ""))) return json({ error: "Dados inválidos." }, 400);
      const tk = await teamKey(env, gid);
      tk.wraps[t.id] = b.wrap;
      await env.LICENSES.put("tkey:" + gid, JSON.stringify(tk));
      devs = devs.map((d) => d.id === t.id ? { ...d, status: "active", approved_by: me.name } : d);
    }
    await env.LICENSES.put("tdev:" + gid, JSON.stringify(devs));
    return json({ ok: true });
  }
  if (p === "/v1/team/list") {
    const out = { objects: [], deleted: [] };
    for (const [pre, arr] of [["obj/", out.objects], ["del/", out.deleted]]) {
      let cursor;
      do {
        const r = await env.DADOS.list({ prefix: `team/${gid}/${pre}`, cursor, include: ["customMetadata"] });
        for (const o of r.objects) arr.push(pre === "obj/" ? { id: o.key.split("/").pop(), size: o.size,
          ts: o.uploaded.toISOString(), by: (o.customMetadata || {}).by || "" } : o.key.split("/").pop());
        cursor = r.truncated ? r.cursor : null;
      } while (cursor);
    }
    return json(out);
  }
  if (p === "/v1/team/put") {
    const id = String(request.headers.get("X-Obj-Id") || "");
    if (!/^[a-f0-9]{32}$/.test(id)) return json({ error: "id inválido" }, 400);
    const len = +(request.headers.get("content-length") || 0);
    if (!len || len > 95 * 1024 * 1024) return json({ error: "Arquivo vazio ou grande demais." }, 413);
    // só quem criou o objeto pode substituí-lo (o pipeline de cada PC é reenviado quando muda)
    const prev = await env.DADOS.head(`team/${gid}/obj/${id}`);
    if (prev && (prev.customMetadata || {}).by && prev.customMetadata.by !== machine)
      return json({ error: "Este arquivo pertence a outro computador da equipe." }, 403);
    await env.DADOS.put(`team/${gid}/obj/${id}`, request.body, { customMetadata: { by: machine } });
    return json({ ok: true });
  }
  if (p.startsWith("/v1/team/get/")) {
    const id = p.slice(13);
    if (!/^[a-f0-9]{32}$/.test(id)) return json({ error: "id inválido" }, 400);
    const o = await env.DADOS.get(`team/${gid}/obj/${id}`);
    if (!o) return json({ error: "não encontrado" }, 404);
    return new Response(o.body, { headers: { "content-type": "application/octet-stream", "content-length": String(o.size), "cache-control": "no-store" } });
  }
  if (p === "/v1/team/del") {                              // só quem enviou apaga; deixa lápide p/ os colegas
    const id = String(b.id || "");
    if (!/^[a-f0-9]{32}$/.test(id)) return json({ error: "id inválido" }, 400);
    const h = await env.DADOS.head(`team/${gid}/obj/${id}`);
    if (!h) return json({ ok: true });
    if ((h.customMetadata || {}).by !== machine) return json({ error: "Só quem gerou o relatório pode apagá-lo da equipe." }, 403);
    await env.DADOS.delete(`team/${gid}/obj/${id}`);
    await env.DADOS.put(`team/${gid}/del/${id}`, "", { customMetadata: { by: machine } });
    return json({ ok: true });
  }
  return json({ error: "not found" }, 404);
}

async function apiUpdates(request, env, path) {
  const lic = await getLic(env, normKey(request.headers.get("X-License-Key")));
  if (!lic) return json({ error: "licença inválida" }, 403);
  // teste encerrado ou assinatura vencida também atualizam (para receber correções do pagamento);
  // o uso do app continua travado pela licença. Só licença cancelada/suspensa fica sem atualização.
  if (lic.status === "canceled" || lic.status === "suspended") return json({ error: "licença inativa" }, 403);
  const meta = await kvMeta(env, "exe");
  if (meta) {
    if (path === "/latest") return json({ version: meta.version, notes: meta.notes || "", size: meta.size, sha256: meta.sha256 });
    const f = await kvFile(env, "exe", EXE_NAME);
    if (f) return f;
  }
  if (!env.GH_TOKEN || !env.GH_REPO) return json({ error: "atualizações não configuradas" }, 503);
  try {
    const rel = await latestRelease(env);
    if (path === "/latest") { const { assetUrl, ...pub } = rel; return json(pub); }
    let up = await gh(env, rel.assetUrl, "application/octet-stream");
    if (up.status >= 300 && up.status < 400) up = await fetch(up.headers.get("location"), { headers: { "User-Agent": "mergedesk-license-worker" } });
    if (!up.ok) return json({ error: "download " + up.status }, 502);
    const h = new Headers({ "content-type": "application/octet-stream", "content-disposition": `attachment; filename="${EXE_NAME}"`, "cache-control": "no-store" });
    const len = up.headers.get("content-length"); if (len) h.set("content-length", len);
    return new Response(up.body, { status: 200, headers: h });
  } catch (e) { return json({ error: "indisponível" }, 502); }
}

// ------------------------------------------------------------------ painel (admin)
function adminOK(request, env) {
  const h = request.headers.get("Authorization") || "";
  return !!env.ADMIN_TOKEN && sameStr(h.replace(/^Bearer\s+/i, ""), env.ADMIN_TOKEN);
}
function view(lic, gpos) {
  const st = state(lic);
  usageInit(lic);
  return { ...lic, gpos: gpos || null, state: { ok: st.ok, code: st.code, label: st.label, days_left: st.days_left ?? null,
    trial: !!st.trial, uses: st.uses ?? null, max_uses: st.max_uses ?? null } };
}
function cleanFields(b) {
  const out = {};
  if (b.customer !== undefined) out.customer = String(b.customer).trim().slice(0, 120);
  if (b.email !== undefined) out.email = String(b.email).trim().slice(0, 120);
  if (b.plan !== undefined) out.plan = String(b.plan).trim().slice(0, 40);
  if (b.price !== undefined) out.price = Math.max(0, Math.round(+b.price * 100) / 100 || 0);
  if (b.seats !== undefined) out.seats = Math.min(50, Math.max(1, parseInt(b.seats, 10) || 1));
  if (b.grace_days !== undefined) out.grace_days = Math.min(60, Math.max(0, parseInt(b.grace_days, 10) || 0));
  if (b.notes !== undefined) out.notes = String(b.notes).slice(0, 1000);
  if (b.paid_until !== undefined && isoDate(b.paid_until)) out.paid_until = isoDate(b.paid_until);
  if (b.status !== undefined && ["active", "suspended", "canceled"].includes(b.status)) out.status = b.status;
  return out;
}
async function adminApi(request, env, path) {
  if (!adminOK(request, env)) return json({ error: "Senha do painel incorreta." }, 401);
  const parts = path.split("/").filter(Boolean); // admin, api, licenses, [key], [action]
  if (parts[2] === "leads" && request.method === "DELETE" && parts[3]) {
    await env.LICENSES.delete("lead:" + decodeURIComponent(parts[3]));   // pedido de exclusão (LGPD)
    return json({ ok: true });
  }
  if (parts[2] === "trial-allow" && request.method === "POST") {      // botão Liberar teste: vale por 30 dias e só para este e-mail
    const b = await readBody(request), email = String(b.email || "").trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return json({ error: "E-mail inválido." }, 400);
    await env.LICENSES.put("trialallow:" + normEmail(email), "1", { expirationTtl: 30 * 86400 });
    if (b.id) {
      const l = await kvJson(env, "lead:" + b.id);
      if (l) { l.allowed = new Date().toISOString(); await env.LICENSES.put("lead:" + b.id, JSON.stringify(l), { expirationTtl: 60 * 60 * 24 * 730 }); }
    }
    const mailed = await customerEmail(env, email, "Seu teste do MergeDesk foi liberado",
      `<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:0 auto;color:#0E1119"><p style="font-size:14px;line-height:1.6">Seu teste grátis do MergeDesk na web foi liberado. Entre em <a href="https://mergedesk.com.br" style="color:#2F6C78">mergedesk.com.br</a> com este mesmo e-mail e confirme o código que enviaremos.</p></div>`,
      "Seu teste grátis do MergeDesk na web foi liberado. Entre em mergedesk.com.br com este mesmo e-mail e confirme o código que enviaremos.");
    return json({ ok: true, mailed });
  }
  if (parts[2] === "leads" && request.method === "GET") {
    const out = []; let cursor;
    do {
      const page = await env.LICENSES.list({ prefix: "lead:", cursor });
      const vals = await Promise.all(page.keys.map((k) => env.LICENSES.get(k.name)));
      for (const v of vals) if (v) out.push(JSON.parse(v));
      cursor = page.list_complete ? null : page.cursor;
    } while (cursor);
    const trials = await Promise.all(out.map((l) => env.LICENSES.get("triale:" + l.email)));
    const orders = await Promise.all(out.map((l) => l.order ? env.LICENSES.get("order:" + l.order) : null));
    out.forEach((l, i) => { l.started_trial = !!trials[i]; if (orders[i]) { const o = JSON.parse(orders[i]); l.order_status = o.status; l.license_key = o.license_key || ""; } });
    out.sort((a, b) => String(b.ts).localeCompare(String(a.ts)));
    return json({ leads: out });
  }
  if (parts[2] === "ai-costs" && request.method === "GET") {
    const mq = new URL(request.url).searchParams.get("month") || "";
    return json(await aiCosts(env, /^\d{4}-\d{2}$/.test(mq) ? mq : aiMonth()));
  }
  if (parts[2] === "search-usage" && request.method === "GET") {
    // conta do provedor de busca (SerpApi): a consulta da conta é grátis e não gasta buscas.
    // Só os números saem daqui: a chave e o e-mail da conta nunca vão para o painel.
    const g = (await kvJson(env, "aig:" + aiMonth())) || {};
    const out = { ours_month: +g.searches || 0, month: aiMonth(), cap: (aiCfg(env).search || {}).monthly_cap || 0 };
    if (!env.SEARCH_PROVIDER_KEY) return json({ ...out, error: "Chave do provedor de busca não configurada no servidor." });
    try {
      const r = await fetch("https://serpapi.com/account.json?" + new URLSearchParams({ api_key: env.SEARCH_PROVIDER_KEY }));
      const a = r.ok ? await r.json() : null;
      if (!a) return json({ ...out, error: "O provedor de busca não respondeu (" + r.status + ")." });
      return json({ ...out, plan: a.plan_name || "", limit: +a.searches_per_month || 0, used: +a.this_month_usage || 0,
        left: +a.plan_searches_left || 0, extra: +a.extra_credits || 0, total_left: +a.total_searches_left || 0,
        last_hour: +a.last_hour_searches || 0, hour_limit: +a.account_rate_limit_per_hour || 0 });
    } catch { return json({ ...out, error: "Não consegui consultar o provedor de busca agora." }); }
  }
  if (parts[2] !== "licenses") return json({ error: "not found" }, 404);
  const key = parts[3] ? normKey(decodeURIComponent(parts[3])) : "";
  const action = parts[4] || "";

  if (!key && request.method === "GET") {
    const raw = []; let cursor;
    do {
      const page = await env.LICENSES.list({ prefix: "lic:", cursor });
      const vals = await Promise.all(page.keys.map((k) => env.LICENSES.get(k.name)));
      for (const v of vals) if (v) raw.push(JSON.parse(v));
      cursor = page.list_complete ? null : page.cursor;
    } while (cursor);
    const groups = {};
    await Promise.all([...new Set(raw.filter((l) => l.group).map((l) => l.group))].map(async (g) => {
      try { groups[g] = JSON.parse((await env.LICENSES.get("group:" + g)) || "[]"); } catch { groups[g] = []; }
    }));
    const out = raw.map((l) => {
      const keys = l.group ? groups[l.group] || [] : [];
      return view(l, keys.length > 1 ? { n: keys.indexOf(l.key) + 1, of: keys.length } : null);
    });
    out.sort((a, b) => String(a.customer).localeCompare(String(b.customer), "pt-BR") || ((a.gpos && a.gpos.n) || 0) - ((b.gpos && b.gpos.n) || 0));
    // uso da IA incluída: por grupo (equipe) no mês, e o gasto total do mês
    const cfg = aiCfg(env), first = {}, ai = {};
    for (const l of raw) if (!first[l.group || l.key]) first[l.group || l.key] = l;
    await Promise.all(Object.entries(first).map(async ([gid, l]) => { try { ai[gid] = aiSummary(await aiAccount(env, l, cfg), cfg); } catch {} }));
    out.forEach((l) => { l.ai = ai[l.group || l.key] || null; });
    const g = (await kvJson(env, "aig:" + aiMonth())) || { usd: 0, calls: 0, kinds: {} };
    const tc = trialCfg(env);
    return json({ licenses: out, today: todayISO(), ai_month: { ...g, month: aiMonth(), budget: cfg.monthly_budget_usd },
      ai_alert: await kvJson(env, "aialert"), gov_alert: await kvJson(env, "govalert"),
      trial_day: { ...(await trialDayGet(env)), max_new: tc.new_per_day, max_units: tc.analyses_per_day, max_usd: tc.usd_per_day },
      temp_lista: await lerMetaTemp(env) });
  }
  if (!key && request.method === "POST") {
    const b = await readBody(request); const f = cleanFields(b);
    if (!f.customer) return json({ error: "Informe o nome do cliente." }, 400);
    let k = newKey(); while (await getLic(env, k)) k = newKey();
    const months = Math.min(36, Math.max(0, parseInt(b.months, 10) || 0));
    const n = f.seats || 1;   // número de computadores = número de chaves
    const lic = { key: k, customer: f.customer, email: f.email || "", plan: f.plan || "Individual", price: f.price || 0,
      seats: 1, grace_days: f.grace_days ?? DEFAULT_GRACE, notes: f.notes || "", status: "active",
      paid_until: f.paid_until || addMonths(todayISO(), months || 1), machines: [], created_at: new Date().toISOString(), history: [] };
    logEv(lic, "criada", `pago até ${lic.paid_until}`);
    await putLic(env, lic);
    const group = n > 1 ? await ensureGroup(env, lic, n) : [lic];
    return json({ license: view(lic), keys: group.map((l) => l.key) });
  }
  const lic = await getLic(env, key);
  if (!lic) return json({ error: "Licença não encontrada." }, 404);
  if (request.method === "DELETE") {
    await env.LICENSES.delete("lic:" + key);
    if (lic.group) { const ks = (await groupKeys(env, lic)).filter((x) => x !== key); if (ks.length) await saveGroup(env, lic.group, ks); else await env.LICENSES.delete("group:" + lic.group); }
    for (const m of lic.machines || []) if ((await env.LICENSES.get("trialm:" + m.id)) === key) await env.LICENSES.delete("trialm:" + m.id);
    return json({ ok: true });
  }
  const b = await readBody(request);
  if (action === "update") {
    const f = cleanFields(b); delete f.seats;
    const shared = {}; for (const k of ["customer", "email", "plan", "grace_days", "paid_until", "status"]) if (f[k] !== undefined) shared[k] = f[k];
    for (const g of await groupLics(env, lic)) {     // situação, vencimento e dados do cliente valem para todas as chaves
      if (shared.status && shared.status !== g.status) logEv(g, shared.status === "active" ? "reativada" : shared.status === "suspended" ? "suspensa" : "cancelada");
      if (shared.paid_until && shared.paid_until !== g.paid_until) logEv(g, "vencimento alterado", `${g.paid_until} → ${shared.paid_until}`);
      Object.assign(g, shared);
      if (g.key === lic.key) { if (f.price !== undefined) g.price = f.price; if (f.notes !== undefined) g.notes = f.notes; }
      if (g.key !== lic.key) await putLic(env, g);
    }
  } else if (action === "extend") {
    const n = Math.min(36, Math.max(1, parseInt(b.months, 10) || 1));
    const base = lic.paid_until && lic.paid_until > todayISO() ? lic.paid_until : todayISO();
    const until = addMonths(base, n);
    for (const g of await groupLics(env, lic)) {
      const prev = g.paid_until; g.paid_until = until;
      if (g.status === "suspended") g.status = "active";
      logEv(g, "renovada", `+${n} mês(es): ${prev || "—"} → ${until}`);
      if (g.key !== lic.key) await putLic(env, g);
    }
  } else if (action === "group-with") {
    // junta OUTRA licença ao grupo desta (mesmo cliente/equipe): renovação, vencimento e equipe na nuvem passam a ser do grupo
    const other = await getLic(env, normKey(b.key));
    if (!other) return json({ error: "Chave não encontrada." }, 404);
    if (other.key === lic.key) return json({ error: "Escolha uma chave diferente." }, 400);
    if (!lic.group) { lic.group = "grp_" + newKey().replace(/[^A-Z0-9]/g, "").toLowerCase(); await saveGroup(env, lic.group, [lic.key]); }
    if (other.group === lic.group) return json({ error: "Essas chaves já estão no mesmo grupo." }, 409);
    if (other.group) {                                      // sai do grupo antigo
      const rest = (await groupKeys(env, other)).filter((k) => k !== other.key);
      if (rest.length) await saveGroup(env, other.group, rest); else await env.LICENSES.delete("group:" + other.group);
    }
    const keys = await groupKeys(env, lic);
    if (!keys.includes(lic.key)) keys.unshift(lic.key);
    keys.push(other.key);
    await saveGroup(env, lic.group, keys);
    other.group = lic.group;
    logEv(other, "agrupada", "com " + lic.key + " (" + (lic.customer || "") + ")");
    logEv(lic, "agrupada", "recebeu " + other.key + " (" + (other.customer || "") + ")");
    await putLic(env, other);
  } else if (action === "ungroup") {
    if (!lic.group) return json({ error: "Esta chave não está em grupo." }, 400);
    const rest = (await groupKeys(env, lic)).filter((k) => k !== lic.key);
    if (rest.length) await saveGroup(env, lic.group, rest); else await env.LICENSES.delete("group:" + lic.group);
    logEv(lic, "saiu do grupo", rest.length ? "o grupo segue com " + rest.length + " chave(s)" : "");
    lic.group = "grp_" + newKey().replace(/[^A-Z0-9]/g, "").toLowerCase();
    await saveGroup(env, lic.group, [lic.key]);
  } else if (action === "add-keys") {
    const n = Math.min(49, Math.max(1, parseInt(b.count, 10) || 1));
    const cur = (await groupKeys(env, lic)).length;
    const group = await ensureGroup(env, lic, cur + n);
    return json({ license: view(lic), keys: group.map((l) => l.key) });
  } else if (action === "email") {
    // reenvia a(s) chave(s) por e-mail ao cliente (ex.: "não recebi a minha chave")
    if (!env.RESEND_API_KEY) return json({ error: "Envio de e-mail ainda não configurado (falta a chave do Resend)." }, 503);
    const sid = lic.billing && lic.billing.subscription, oid = sid ? await env.LICENSES.get("sub:" + sid) : null;
    const ov = oid ? await env.LICENSES.get("order:" + oid) : null;
    const keys = (await groupLics(env, lic)).map((g) => g.key);
    const order = ov ? JSON.parse(ov) : { license_keys: keys, email: lic.email, name: lic.contact || lic.customer, plan_name: lic.plan, cycle: "mensal" };
    order.license_keys = keys;
    if (b.to) order.email = String(b.to).trim();
    if (!order.email) return json({ error: "Esta licença não tem e-mail cadastrado." }, 400);
    const sent = await mailLicense(env, order, true);
    if (sent) { logEv(lic, "chave enviada por e-mail", order.email); await putLic(env, lic); }
    return sent ? json({ ok: true, to: order.email }) : json({ error: "O envio falhou. Confira o domínio no Resend." }, 502);
  } else if (action === "convert") {
    const n = Math.min(36, Math.max(1, parseInt(b.months, 10) || 1));
    lic.kind = "paid"; lic.plan = String(b.plan || "Individual").slice(0, 40); lic.price = Math.max(0, +b.price || 0);
    lic.grace_days = DEFAULT_GRACE; lic.status = "active"; delete lic.max_uses;
    lic.paid_until = addMonths(todayISO(), n);
    logEv(lic, "convertido em assinatura", lic.plan + " · pago até " + lic.paid_until);
  } else if (action === "ai") {
    // cota de IA do grupo (vazio = padrão do plano) e análises extras no mês (pacote comprado, cortesia)
    const gid = lic.group || lic.key;
    if (b.quota !== undefined) {
      if (b.quota === "" || b.quota === null) await env.LICENSES.delete("aiq:" + gid);
      else await env.LICENSES.put("aiq:" + gid, String(Math.max(0, parseInt(b.quota, 10) || 0)));
      logEv(lic, "cota de IA alterada", b.quota === "" || b.quota === null ? "padrão do plano" : String(b.quota) + " por mês");
    }
    const add = parseInt(b.extra, 10) || 0;
    if (add) {
      const k = "aix:" + gid + ":" + aiMonth(), cur = parseInt(await env.LICENSES.get(k), 10) || 0;
      await env.LICENSES.put(k, String(Math.max(0, cur + add)), { expirationTtl: 400 * 86400 });
      logEv(lic, "análises extras", (add > 0 ? "+" : "") + add + " em " + aiMonth());
    }
  } else if (action === "reset-machines") {
    lic.machines = []; lic.activations = []; logEv(lic, "computador liberado pelo suporte");
  } else if (action === "remove-machine") {
    lic.machines = (lic.machines || []).filter((x) => x.id !== b.machine); lic.activations = []; logEv(lic, "computador removido pelo suporte", String(b.machine || "").slice(0, 8));
  } else return json({ error: "ação desconhecida" }, 400);
  await putLic(env, lic);
  return json({ license: view(lic) });
}

const ADMIN_HTML = String.raw`<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Acesso restrito</title>
<meta name="robots" content="noindex,nofollow">
<style>
:root{--bg:#F4F2EE;--card:#fff;--ink:#16202A;--mut:#6B7680;--line:#E2DED6;--green:#2E6B4F;--mint:#8FDCAF;--warn:#B7791F;--bad:#B3473A;--dark:#10221B}
[hidden]{display:none!important}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{background:var(--dark);color:#fff;padding:18px 28px;display:flex;align-items:center;gap:16px;flex-wrap:wrap}
header h1{font-size:18px;margin:0;font-weight:600;letter-spacing:.01em}header small{color:var(--mint);letter-spacing:.18em;font-size:11px;text-transform:uppercase}
header .sp{flex:1}button,.btn{font:inherit;border:1px solid var(--line);background:#fff;color:var(--ink);padding:8px 14px;border-radius:9px;cursor:pointer}
button:hover{border-color:var(--green)}button.pri{background:var(--green);border-color:var(--green);color:#fff}button.pri:hover{filter:brightness(1.08)}
button.dang{color:var(--bad)}button.sm{padding:5px 10px;font-size:12.5px}
main{max-width:1240px;margin:0 auto;padding:24px 20px 60px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:20px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}.kpi b{display:block;font-size:24px;margin-top:4px}.kpi span{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.08em}
.bar{display:flex;gap:10px;align-items:center;margin-bottom:12px;flex-wrap:wrap}.bar input{flex:1;min-width:200px}
input,select,textarea{font:inherit;border:1px solid var(--line);border-radius:9px;padding:8px 11px;background:#fff;color:var(--ink);width:100%}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}
th,td{padding:11px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{font-size:11.5px;text-transform:uppercase;letter-spacing:.08em;color:var(--mut);background:#FAF9F6}
tr:last-child td{border-bottom:0}td .sub{color:var(--mut);font-size:12px}
.key{font-family:ui-monospace,Consolas,monospace;font-size:12.5px;cursor:pointer;white-space:nowrap}.key:hover{color:var(--green)}
.pill{display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600}
.p-em_dia{background:#E3F4EA;color:var(--green)}.p-teste{background:#E6EEF8;color:#2F5B8A}.p-teste_encerrado{background:#EEE;color:#555}.p-carencia{background:#FBF0DC;color:var(--warn)}.p-vencida,.p-suspensa,.p-cancelada{background:#F8E3E0;color:var(--bad)}
.acts{display:flex;gap:6px;flex-wrap:wrap}
dialog{border:0;border-radius:16px;padding:0;width:min(560px,94vw);box-shadow:0 30px 80px rgba(0,0,0,.35)}
dialog form{padding:22px 24px;display:grid;gap:12px}dialog h2{margin:0 0 4px;font-size:18px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px}label{display:grid;gap:5px;font-size:12.5px;color:var(--mut)}
.row{display:flex;gap:10px;justify-content:flex-end;margin-top:6px}
#login{max-width:420px;margin:12vh auto;background:#fff;border:1px solid var(--line);border-radius:16px;padding:28px;display:grid;gap:12px}
.mach{font-size:12px;color:var(--mut)}.mach div{display:flex;gap:6px;align-items:center}.x{border:0;background:none;color:var(--bad);cursor:pointer;padding:0 4px}
.ustats{display:flex;gap:18px;flex-wrap:wrap;margin-bottom:8px}.ustats div{display:grid}.ustats b{font-size:18px}.ustats span{font-size:11.5px;color:var(--mut)}
.ukind{display:grid;gap:4px;margin:6px 0 10px}.ukind div{display:flex;justify-content:space-between;border-bottom:1px dashed var(--line);padding:3px 0}
.umon{display:flex;gap:10px;align-items:flex-end;height:86px}.umon div{display:grid;justify-items:center;gap:2px;font-size:11px;color:var(--mut)}.umon i{display:block;width:22px;background:#2E6B4F;border-radius:4px 4px 0 0;min-height:2px}.umon b{color:var(--ink,#14171F);font-size:12px}
.grp{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:#FAF9F6;font-size:13px}.grp .key{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--mut)}
.hist{max-height:220px;overflow:auto;font-size:12.5px;border:1px solid var(--line);border-radius:10px;padding:8px 10px;background:#FAF9F6}
#toast{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);background:var(--dark);color:#fff;padding:10px 16px;border-radius:10px;opacity:0;transition:.25s;pointer-events:none}#toast.on{opacity:1}
.empty{padding:40px;text-align:center;color:var(--mut)}
.tabs{display:flex;gap:6px;margin:0 0 14px}.tabs button{border-radius:999px}.tabs button.on{background:var(--dark);color:#fff;border-color:var(--dark)}
.yes{color:var(--green);font-weight:600}.no{color:var(--mut)}
@media(max-width:820px){.hide-m{display:none}.grid2{grid-template-columns:1fr}}
.srch{display:flex;flex-direction:column;gap:6px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;margin:0 0 14px}
.aialert{display:flex;flex-direction:column;gap:4px;background:#FBEAE7;border:1px solid var(--bad);color:#6E2219;border-radius:14px;padding:14px 16px;margin:0 0 14px}
.aialert span{font-size:13px}.aialert .sub{color:#8A4A42;font-size:12px}
.srch>b{font-size:14px}.srch span{font-size:13px}.srch .sub{color:var(--mut);font-size:12px}
.sbar{height:8px;border-radius:999px;background:#ECE9E2;overflow:hidden}.sbar i{display:block;height:100%;background:var(--green)}
.srch.warn .sbar i{background:var(--warn)}.srch.bad .sbar i{background:var(--bad)}.srch.warn,.srch.bad{border-color:var(--warn)}
</style></head><body>
<header><div><small>MergeDesk</small><h1>Licenças e mensalidades</h1></div><span class="sp"></span>
<button id="bNew" class="pri" hidden>+ Nova licença</button><button id="bOut" hidden>Sair</button></header>
<div id="login"><h2 style="margin:0">Acesso restrito</h2>
<input id="pw" type="password" placeholder="Senha" autocomplete="current-password"><button class="pri" id="bLogin">Entrar</button><div id="lerr" style="color:var(--bad)"></div></div>
<main id="app" hidden>
<div class="kpis" id="kpis"></div>
<div id="aiAlert" class="aialert" hidden></div>
<div id="govAlert" class="aialert" hidden></div>
<div id="trialBar" class="srch" hidden></div>
<div id="srch" class="srch" hidden></div>
<div class="bar"><input id="q" placeholder="Buscar por cliente, e-mail, chave ou marca d’água (SFA1-…)"><select id="fst" style="width:auto"><option value="">Todas</option><option value="em_dia">Em dia</option><option value="carencia">Em carência</option><option value="vencida">Vencidas</option><option value="suspensa">Suspensas</option><option value="cancelada">Canceladas</option><option value="testes">Testes grátis</option><option value="teste_encerrado">Testes encerrados (leads)</option></select><button id="bCsv">Exportar CSV</button></div>
<div class="tabs"><button id="tLic" class="on" type="button">Licenças</button><button id="tLead" type="button">Leads do site <span id="leadN"></span></button><button id="tCost" type="button">Custos da IA</button></div>
<div id="costBox" hidden><div class="bar"><input id="cMon" type="month" style="width:auto"><button id="bCostCsv">Exportar CSV</button><span class="sub" id="cNote"></span></div>
<div class="kpis" id="cKpis"></div>
<table><thead><tr><th>Aba</th><th>Análises</th><th>Total (US$)</th><th>Média (US$)</th><th>Mínimo</th><th>Máximo</th></tr></thead><tbody id="cKinds"></tbody></table>
<h3 style="margin:22px 0 8px;font-size:15px">Cada análise</h3>
<table><thead><tr><th>Data</th><th>Cliente</th><th>Aba</th><th>Resultado</th><th class="hide-m">Chamadas</th><th class="hide-m">Tokens (entrada / cache / saída)</th><th class="hide-m">Buscas</th><th class="hide-m">Tempo</th><th>US$</th></tr></thead><tbody id="cRows"></tbody></table></div>
<div id="leadsBox" hidden><div class="bar"><input id="lq" placeholder="Buscar lead por nome, fundo ou e-mail…"><button id="bLeadCsv">Exportar CSV</button></div>
<table><thead><tr><th>Data</th><th>Nome</th><th>Fundo / empresa</th><th>E-mail</th><th>Origem</th><th>Iniciou o teste?</th><th class="hide-m">Detalhes</th><th></th></tr></thead><tbody id="lrows"></tbody></table></div>
<div id="licBox">
<table><thead><tr><th>Cliente</th><th>Chave</th><th>Situação</th><th>Pago até</th><th class="hide-m">Computadores</th><th>Análises</th><th class="hide-m">Plano</th><th>Ações</th></tr></thead><tbody id="rows"></tbody></table>
</div>
</main>
<dialog id="dlg"><form method="dialog" id="frm">
<h2 id="dTitle">Nova licença</h2>
<label>Cliente (fundo ou pessoa)<input name="customer" required></label>
<div class="grid2"><label>E-mail<input name="email" type="email"></label><label>Plano<select name="plan"><option>Individual</option><option>Fundo / Equipe</option><option>Interno</option><option>Teste</option></select></label></div>
<div class="grid2"><label>Valor mensal (R$)<input name="price" type="number" min="0" step="0.01"></label><label id="lSeats">Computadores (1 chave por computador)<input name="seats" type="number" min="1" max="50" value="1"></label></div>
<div class="grid2"><label id="lMonths">Meses pagos agora<input name="months" type="number" min="0" max="36" value="1"></label><label>Pago até<input name="paid_until" type="date"></label></div>
<div class="grid2"><label>Dias de carência após vencer<input name="grace_days" type="number" min="0" max="60" value="5"></label><label id="lStatus">Situação<select name="status"><option value="active">Ativa</option><option value="suspended">Suspensa</option><option value="canceled">Cancelada</option></select></label></div>
<label>Observações<textarea name="notes" rows="2"></textarea></label>
<div id="dExtra"></div>
<div class="row"><button value="cancel" type="button" id="bCancel">Cancelar</button><button class="pri" id="bSave" type="submit">Salvar</button></div>
</form></dialog>
<div id="toast"></div>
<script>
var T = sessionStorage.getItem("sfa_admin") || "", ALL = [], EDIT = null;
function $(s){return document.querySelector(s)}
function toast(t){var e=$("#toast");e.textContent=t;e.classList.add("on");setTimeout(function(){e.classList.remove("on")},2200)}
function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function br(d){if(!d)return"—";var p=d.split("-");return p[2]+"/"+p[1]+"/"+p[0]}
function money(v){return (+v||0).toLocaleString("pt-BR",{style:"currency",currency:"BRL"})}
async function api(path,opt){opt=opt||{};opt.headers=Object.assign({"Authorization":"Bearer "+T,"content-type":"application/json"},opt.headers||{});
  var r=await fetch("/admin/api/"+path,opt);var d=await r.json().catch(function(){return{}});
  if(r.status===401){logout();throw new Error(d.error||"Senha incorreta")} if(!r.ok)throw new Error(d.error||("Erro "+r.status));return d}
function logout(){T="";sessionStorage.removeItem("sfa_admin");$("#app").hidden=true;$("#bNew").hidden=true;$("#bOut").hidden=true;$("#login").hidden=false}
var LEADS=[];
function renderLeads(){var q=$("#lq").value.trim().toLowerCase();var L=LEADS.filter(function(l){return!q||(l.name+" "+l.fund+" "+l.email).toLowerCase().indexOf(q)>=0});
  $("#leadN").textContent=LEADS.length?"("+LEADS.length+")":"";
  $("#lrows").innerHTML=L.length?L.map(function(l){return'<tr><td>'+new Date(l.ts).toLocaleString("pt-BR")+'</td><td><b>'+esc(l.name)+'</b></td><td>'+esc(l.fund)+'</td><td>'+esc(l.email)+'</td><td>'+(l.kind==="liberacao"?'<span class="pill p-carencia">Pedido de teste</span>':l.kind==="order"?'<span class="pill '+(l.order_status==="paid"?"p-em_dia":"p-carencia")+'">'+(l.order_status==="paid"?"Pago: ":"Pedido: ")+esc(l.plan)+" "+esc(l.cycle)+'</span>':l.kind==="web"?'Navegador':'Download')+'</td><td>'+(l.started_trial?'<span class="yes">Sim</span>':'<span class="no">Ainda não</span>')+'</td><td class="hide-m sub">'+esc([l.phone,l.cnpj,l.msg].filter(Boolean).join(" · "))+'</td><td>'+(l.kind==="liberacao"?(l.allowed?'<span class="yes">Liberado</span> ':'<button class="sm" data-al="'+esc(l.email)+'" data-alid="'+esc(l.id)+'">Liberar teste</button> '):'')+'<button class="sm dang" title="Apagar este contato (pedido de exclusão LGPD)" data-dl="'+esc(l.id)+'">Apagar</button></td></tr>'}).join(""):'<tr><td colspan="8" class="empty">Nenhum lead ainda.</td></tr>'}
async function loadLeads(){try{var d=await api("leads");LEADS=d.leads;renderLeads()}catch(e){}}
var AIM=null;
async function loadSearch(){var b=$("#srch");try{var d=await api("search-usage");
  if(d.error&&!d.limit){b.hidden=false;b.className="srch";b.innerHTML="<b>Busca web (SerpAPI)</b><span>"+esc(d.error)+"</span>";return}
  var pct=d.limit?Math.round(d.used/d.limit*100):0,lv=pct>=90?"bad":pct>=80?"warn":"";
  b.hidden=false;b.className="srch "+lv;
  b.innerHTML="<b>Busca web (SerpAPI)</b>"+
    '<div class="sbar"><i style="width:'+Math.min(100,pct)+'%"></i></div>'+
    "<span><b>"+d.used+" de "+d.limit+"</b> buscas no mês ("+pct+"%) · "+d.left+" restantes"+(d.extra?" · +"+d.extra+" créditos extras":"")+" · plano "+esc(d.plan||"—")+"</span>"+
    "<span class=\"sub\">Pelo app novo neste mês: "+d.ours_month+" (teto de segurança "+d.cap+"). Última hora: "+d.last_hour+" de "+d.hour_limit+". "+
    (lv==="bad"?"<b>Quase no limite: considere o plano pago.</b>":lv==="warn"?"<b>Passou de 80% do plano.</b>":"")+"</span>"}
  catch(e){b.hidden=true}}
async function markTags(){try{var enc=new TextEncoder();for(var i=0;i<ALL.length;i++){var l=ALL[i];if(l._mk||!l.key)continue;var h=await crypto.subtle.digest("SHA-256",enc.encode(String(l.key).toUpperCase()));l._mk=Array.from(new Uint8Array(h)).map(function(b){return b.toString(16).padStart(2,"0")}).join("").slice(0,12)}}catch(e){}}
async function load(){var d=await api("licenses");ALL=d.licenses;markTags();AIM=d.ai_month||null;loadSearch();
  var td=d.trial_day,tb=$("#trialBar");if(td){var tr=Math.max(td.new/td.max_new,td.units/td.max_units,td.usd/td.max_usd);tb.hidden=false;tb.className="srch "+(tr>=1?"bad":tr>=.8?"warn":"");
    tb.innerHTML="<b>Testes grátis na web hoje</b><span>"+td.new+" de "+td.max_new+" novos · "+td.units+" de "+td.max_units+" análises · US$ "+(+td.usd).toFixed(2)+" de US$ "+td.max_usd+"</span><span class=\"sub\">"+(tr>=1?"<b>Limite atingido: testes da web pausados até amanhã.</b> O app e os clientes pagantes não são afetados. ":"")+(d.temp_lista?"E-mails temporários bloqueados: "+(+d.temp_lista.total).toLocaleString("pt-BR")+" domínios, lista de "+new Date(d.temp_lista.updated).toLocaleDateString("pt-BR")+".":"")+"</span>"}
  var al=d.ai_alert,ab=$("#aiAlert");if(al){ab.hidden=false;ab.innerHTML="<b>IA parada: "+esc(al.reason)+"</b><span>Desde "+new Date(al.since).toLocaleString("pt-BR")+". Os clientes veem a mensagem de manutenção. Aumente o limite de gastos ou adicione crédito no console do provedor de IA; o alerta some sozinho na próxima análise que funcionar.</span><span class=\"sub\">"+esc(al.detail||"")+"</span>"}else ab.hidden=true;var ga=d.gov_alert,gb=$("#govAlert");if(ga){gb.hidden=false;gb.innerHTML="<b>Portal da Transparência recusou a chave (HTTP "+esc(String(ga.status))+")</b><span>Desde "+new Date(ga.since).toLocaleString("pt-BR")+". A checagem rápida e o bloco de governo do Raio-X ficam indisponíveis. Pode ser suspensão de 8 h por excesso de consultas; se continuar, gere um novo token na CGU e grave com wrangler secret put TRANSPARENCIA_KEY.</span>"}else gb.hidden=true;loadLeads();$("#login").hidden=true;$("#app").hidden=false;$("#bNew").hidden=false;$("#bOut").hidden=false;render()}
function render(){
  var q=$("#q").value.trim().toLowerCase(),f=$("#fst").value;
  var MK=/^sfa1-([0-9a-f]{12})/.exec(q||"");      // marca d'água de um arquivo (SFA1-...): acha a licença que gerou
  var L=ALL.filter(function(l){return(!f||l.state.code===f||(f==="testes"&&l.kind==="trial"))&&(!q||(MK?l._mk===MK[1]:(l.customer+" "+l.email+" "+l.key).toLowerCase().indexOf(q)>=0))});
  var paid=ALL.filter(function(l){return l.kind!=="trial"}),act=paid.filter(function(l){return l.state.ok}),mrr=act.reduce(function(s,l){return s+(+l.price||0)},0);
  var tri=ALL.filter(function(l){return l.kind==="trial"});
  var soon=ALL.filter(function(l){return l.state.code==="em_dia"&&l.state.days_left!=null&&l.state.days_left<=7}).length;
  var MON=new Date().toISOString().slice(0,7),useM=ALL.reduce(function(s,l){return s+(+((l.uses_month||{})[MON])||0)},0),useT=ALL.reduce(function(s,l){return s+(+l.uses||0)},0);
  $("#kpis").innerHTML=[["Ativas",act.length],["Análises no mês",useM],["Análises no total",useT],["Receita mensal (ativas)",money(mrr)],["Vencem em 7 dias",soon],["Em carência",ALL.filter(function(l){return l.state.code==="carencia"}).length],["Bloqueadas",paid.filter(function(l){return!l.state.ok}).length],["Testes ativos",tri.filter(function(l){return l.state.ok}).length],["Testes encerrados",tri.filter(function(l){return!l.state.ok}).length],["IA no mês",AIM?"US$ "+(+AIM.usd||0).toFixed(2)+" de "+(+AIM.budget||0):"—"],["Buscas web no mês",AIM?(+AIM.searches||0):"—"]]
    .map(function(k){return'<div class="kpi"><span>'+k[0]+'</span><b>'+k[1]+'</b></div>'}).join("");
  if(!L.length){$("#rows").innerHTML='<tr><td colspan="8" class="empty">'+(ALL.length?"Nada encontrado.":"Nenhuma licença ainda. Clique em <b>+ Nova licença</b>.")+'</td></tr>';return}
  $("#rows").innerHTML=L.map(function(l){
    var st=l.state,tl=st.trial?(" · "+(st.uses||0)+"/"+(st.max_uses||3)+" análises"+(st.ok&&st.days_left!=null?" · "+st.days_left+"d":"")):"",dl=st.trial?tl:st.days_left!=null?(st.code==="carencia"?" · bloqueia em "+st.days_left+"d":(st.days_left<=7?" · vence em "+st.days_left+"d":"")):"";
    var ms=(l.machines||[]).map(function(m){return'<div>'+esc(m.name||m.id.slice(0,8))+' <span title="último acesso">· '+(m.last_seen?new Date(m.last_seen).toLocaleDateString("pt-BR"):"")+'</span><button class="x" title="Remover este computador" data-rm="'+esc(l.key)+'|'+esc(m.id)+'">×</button></div>'}).join("")||"—";
    return'<tr><td><b>'+esc(l.customer)+'</b><div class="sub">'+(l.contact&&l.contact!==l.customer?esc(l.contact)+" · ":"")+esc(l.email||"")+'</div></td>'+
      '<td><span class="key" data-copy="'+esc(l.key)+'" title="Clique para copiar">'+esc(l.key)+'</span>'+(l.gpos?'<div class="sub">chave '+l.gpos.n+' de '+l.gpos.of+'</div>':'')+'</td>'+
      '<td><span class="pill p-'+st.code+'">'+st.label+'</span><div class="sub">'+dl+'</div></td>'+
      '<td>'+br(l.paid_until)+(l.billing?'<div class="sub">Asaas · '+esc(l.billing.cycle||"")+(l.billing.last_paid_at?" · pago "+new Date(l.billing.last_paid_at).toLocaleDateString("pt-BR"):"")+'</div>':"")+'</td>'+
      '<td class="hide-m mach">'+ms+'<div class="sub">'+((l.machines||[]).length?"em uso":"livre")+'</div></td>'+useCell(l)+
      '<td class="hide-m">'+esc(l.plan||"")+'<div class="sub">'+(l.price?money(l.price)+"/mês":"")+'</div></td>'+
      '<td><div class="acts">'+(l.kind==="trial"?'<button class="sm pri" data-conv="'+esc(l.key)+'">Converter em assinatura</button>':'<button class="sm pri" data-ext="'+esc(l.key)+'">+1 mês</button>')+'<button class="sm" data-edit="'+esc(l.key)+'">Editar</button>'+
      (l.status==="suspended"?'<button class="sm" data-st="'+esc(l.key)+'|active">Reativar</button>':'<button class="sm dang" data-st="'+esc(l.key)+'|suspended">Suspender</button>')+'</div></td></tr>'}).join("");
}
var KLBL={analise:"Análise de empresa (Scorecard/PIM)",scorecard:"Análise de empresa (Scorecard/PIM)",setor:"Estudo setorial",transacoes:"Transações comparáveis",raiox:"Raio-X jurídico",pedeals:"Investidas PE",enrich:"Enriquecimento de empresas",contato:"Enriquecer contato",outros:"Sem tipo (antigas)"};
function useCell(l){var m=(l.uses_month||{})[new Date().toISOString().slice(0,7)]||0;return'<td><b>'+(+l.uses||0)+'</b><div class="sub">'+(m?m+" no mês":"nenhuma no mês")+(l.last_use?" · última "+new Date(l.last_use).toLocaleDateString("pt-BR"):"")+'</div>'+(l.ai?'<div class="sub">IA: '+l.ai.used+' de '+l.ai.limit+(l.ai.tier==="trial"?" (teste)":" no mês")+'</div>':'')+'</td>'}
function usageHtml(l){
  var k=l.uses_kind||{},mo=l.uses_month||{},keys=Object.keys(k).sort(function(a,b){return k[b]-k[a]});
  var months=[],d=new Date();for(var i=5;i>=0;i--){var x=new Date(d.getFullYear(),d.getMonth()-i,1);months.push(x.toISOString().slice(0,7))}
  var mx=Math.max(1,Math.max.apply(null,months.map(function(m){return mo[m]||0})));
  var mates=ALL.filter(function(x){return l.group&&x.group===l.group}),gt=mates.reduce(function(s,x){return s+(+x.uses||0)},0);
  return'<label>Uso</label><div class="grp"><div class="ustats"><div><b>'+(+l.uses||0)+'</b><span>análises no total</span></div><div><b>'+(mo[months[5]]||0)+'</b><span>neste mês</span></div>'+
    '<div><b>'+(l.last_use?new Date(l.last_use).toLocaleDateString("pt-BR"):"—")+'</b><span>última análise</span></div>'+(mates.length>1?'<div><b>'+gt+'</b><span>no grupo ('+mates.length+' chaves)</span></div>':'')+'</div>'+
    (keys.length?'<div class="ukind">'+keys.map(function(x){return'<div><span>'+esc(KLBL[x]||x)+'</span><b>'+k[x]+'</b></div>'}).join("")+'</div>':'<div class="sub">Nenhuma análise registrada ainda.</div>')+
    '<div class="umon">'+months.map(function(m){var v=mo[m]||0;return'<div title="'+v+' análise(s)"><i style="height:'+Math.round(v/mx*48)+'px"></i><b>'+v+'</b><span>'+m.slice(5)+"/"+m.slice(2,4)+'</span></div>'}).join("")+'</div>'+
    '<div class="sub" style="margin-top:8px">Computadores: '+((l.machines||[]).map(function(m){return esc(m.name||m.id.slice(0,8))+(m.version?" · v"+esc(m.version):"")+(m.last_seen?" · visto "+new Date(m.last_seen).toLocaleDateString("pt-BR"):"")}).join(" | ")||"nenhum ativado")+
    ' · Criada em '+(l.created_at?new Date(l.created_at).toLocaleDateString("pt-BR"):"—")+'</div></div>'}
function aiHtml(l){var a=l.ai;if(!a)return"";
  return'<label>IA incluída</label><div class="grp"><div class="ustats"><div><b>'+a.used+' de '+a.limit+'</b><span>'+(a.tier==="trial"?"no teste":"análises no mês")+'</span></div><div><b>'+a.today+' de '+a.daily+'</b><span>hoje</span></div>'+
  (a.extra?'<div><b>+'+a.extra+'</b><span>extras no mês</span></div>':'')+'</div>'+
  '<div class="row" style="gap:8px;margin-top:8px"><input id="aiQ" placeholder="Cota mensal (vazio = padrão do plano)" value="'+(a.override?a.base:"")+'" style="flex:1"><input id="aiX" type="number" placeholder="+ extras no mês" style="width:140px"><button type="button" class="sm pri" id="bAi">Salvar</button></div>'+
  '<div class="sub">Padrão: Individual 35, Equipe 115 por mês. Estudo setorial e Investidas PE contam 2; Enriquecimento, 3; o resto, 1. Extras valem só neste mês.</div></div>'}
function openDlg(l){EDIT=l||null;var f=$("#frm");f.reset();$("#dTitle").textContent=l?"Editar licença":"Nova licença";
  $("#lMonths").style.display=l?"none":"";$("#lStatus").style.display=l?"":"none";$("#lSeats").style.display=l?"none":"";
  if(l){["customer","email","plan","price","seats","paid_until","grace_days","notes","status"].forEach(function(k){if(f[k])f[k].value=l[k]==null?"":l[k]});
    var mates=ALL.filter(function(x){return l.group&&x.group===l.group&&x.key!==l.key});
    var others=ALL.filter(function(x){return x.key!==l.key&&!(l.group&&x.group===l.group)}).sort(function(a,b){return String(a.customer).localeCompare(String(b.customer))});
    $("#dExtra").innerHTML='<label>Chave<input readonly value="'+esc(l.key)+'"></label>'+
      usageHtml(l)+aiHtml(l)+'<label>Grupo (mesmo cliente / mesma equipe)</label><div class="grp">'+
      (mates.length?'<div class="sub">No grupo com: '+mates.map(function(x){return '<b>'+esc(x.customer)+'</b> <span class="key">'+esc(x.key)+'</span>'}).join(" · ")+'</div>':'<div class="sub">Esta chave está sozinha.</div>')+
      '<div class="row" style="gap:8px;margin-top:8px"><select id="gSel" style="flex:1"><option value="">Agrupar com a chave de…</option>'+
      others.map(function(x){return '<option value="'+esc(x.key)+'">'+esc(x.customer)+' · '+esc(x.contact||x.email||"")+' · …'+esc(x.key.slice(-4))+'</option>'}).join("")+
      '</select><button type="button" class="sm pri" id="bGroup">Agrupar</button>'+(mates.length?'<button type="button" class="sm" id="bUngroup">Tirar do grupo</button>':'')+'</div></div>'+
      '<label>Histórico</label><div class="hist">'+(l.history||[]).slice().reverse().map(function(h){return new Date(h.ts).toLocaleString("pt-BR")+" — <b>"+esc(h.ev)+"</b> "+esc(h.detail)}).join("<br>")+'</div>'+
      '<div class="row" style="justify-content:space-between"><button type="button" class="sm" id="bAddKeys">+ Adicionar chaves a este cliente</button><button type="button" class="sm" id="bMail">Enviar chave por e-mail</button><button type="button" class="sm" id="bReset">Liberar o computador</button><button type="button" class="sm dang" id="bDel">Excluir licença</button></div>';
    $("#bGroup").onclick=async function(){var k=$("#gSel").value;if(!k){alert("Escolha a chave que vai entrar no grupo.");return}
      var o=ALL.find(function(x){return x.key===k})||{};
      if(!confirm("Colocar a chave de "+(o.customer||k)+" no mesmo grupo de "+l.customer+"?\n\nNo mesmo grupo: renovar, mudar vencimento ou suspender vale para todas as chaves, e os computadores podem usar a mesma equipe na nuvem (cada computador novo ainda precisa ser aprovado por um colega)."))return;
      await act(api("licenses/"+encodeURIComponent(l.key)+"/group-with",{method:"POST",body:JSON.stringify({key:k})}),"Chaves agrupadas");$("#dlg").close()};
    var bu=$("#bUngroup");if(bu)bu.onclick=async function(){if(!confirm("Tirar esta chave do grupo? Ela volta a ser independente e o computador dela sai da equipe na nuvem."))return;
      await act(api("licenses/"+encodeURIComponent(l.key)+"/ungroup",{method:"POST",body:"{}"}),"Chave fora do grupo");$("#dlg").close()};
    $("#bAddKeys").onclick=async function(){var q=prompt("Quantas chaves novas (1 por computador)?","1");if(!q)return;try{var d=await api("licenses/"+encodeURIComponent(l.key)+"/add-keys",{method:"POST",body:JSON.stringify({count:q})});$("#dlg").close();await load();prompt("Chaves deste cliente (envie uma para cada computador):",d.keys.join("  "))}catch(e){alert(e.message)}};
    $("#bAi").onclick=async function(){var b={},q=$("#aiQ").value.trim(),x=parseInt($("#aiX").value,10)||0;if(q!==(l.ai.override?String(l.ai.base):""))b.quota=q;if(x)b.extra=x;
      if(!Object.keys(b).length){alert("Nada para salvar.");return}await act(api("licenses/"+encodeURIComponent(l.key)+"/ai",{method:"POST",body:JSON.stringify(b)}),"IA atualizada");$("#dlg").close()};
    $("#bMail").onclick=async function(){var to=prompt("Enviar a chave para qual e-mail?",l.email||"");if(!to)return;await act(api("licenses/"+encodeURIComponent(l.key)+"/email",{method:"POST",body:JSON.stringify({to:to})}),"Chave enviada para "+to)};
    $("#bReset").onclick=async function(){if(!confirm("Liberar o computador desta chave? Use quando o cliente trocar de computador: o computador antigo para de funcionar e a chave pode ser ativada no novo."))return;await act(api("licenses/"+encodeURIComponent(l.key)+"/reset-machines",{method:"POST",body:"{}"}),"Computadores liberados");$("#dlg").close()};
    $("#bDel").onclick=async function(){if(!confirm("Excluir DEFINITIVAMENTE a licença de "+l.customer+"? O app do cliente para de funcionar."))return;await act(api("licenses/"+encodeURIComponent(l.key),{method:"DELETE"}),"Licença excluída");$("#dlg").close()};
  }else $("#dExtra").innerHTML="";
  $("#dlg").showModal()}
async function act(p,msg){try{await p;toast(msg);await load()}catch(e){alert(e.message)}}
$("#frm").addEventListener("submit",async function(ev){ev.preventDefault();var f=ev.target,b={};
  ["customer","email","plan","price","seats","paid_until","grace_days","notes"].forEach(function(k){if(f[k].value!=="")b[k]=f[k].value});
  if(EDIT){b.status=f.status.value;await act(api("licenses/"+encodeURIComponent(EDIT.key)+"/update",{method:"POST",body:JSON.stringify(b)}),"Licença salva")}
  else{b.months=f.months.value;try{var d=await api("licenses",{method:"POST",body:JSON.stringify(b)});await load();
    prompt(d.keys&&d.keys.length>1?"Licença criada com "+d.keys.length+" chaves (1 por computador). Copie e envie ao cliente:":"Licença criada. Copie a chave e envie ao cliente:",(d.keys||[d.license.key]).join("  "))}catch(e){alert(e.message);return}}
  $("#dlg").close()});
$("#bCancel").onclick=function(){$("#dlg").close()};
$("#bNew").onclick=function(){openDlg(null)};
$("#bOut").onclick=logout;
$("#q").oninput=render;$("#fst").onchange=render;$("#lq").oninput=renderLeads;
$("#lrows").addEventListener("click",function(e){var mail=e.target.dataset&&e.target.dataset.al;
  if(mail){if(!confirm("Liberar o teste grátis para "+mail+"? A pessoa recebe um e-mail avisando."))return;
    api("trial-allow",{method:"POST",body:JSON.stringify({email:mail,id:e.target.dataset.alid})}).then(function(d){toast(d.mailed?"Liberado e avisado por e-mail":"Liberado, mas o e-mail falhou: avise a pessoa");loadLeads()}).catch(function(err){alert(err.message)});return}
  var id=e.target.dataset&&e.target.dataset.dl;if(!id)return;
  if(!confirm("Apagar definitivamente este contato? Use para atender pedidos de exclusão (LGPD)."))return;
  api("leads/"+encodeURIComponent(id),{method:"DELETE"}).then(function(){toast("Contato apagado");loadLeads()}).catch(function(err){alert(err.message)})});
function tab(t){[["tLic","licBox"],["tLead","leadsBox"],["tCost","costBox"]].forEach(function(x){$("#"+x[0]).classList.toggle("on",x[0]===t);$("#"+x[1]).hidden=x[0]!==t})}
$("#tLic").onclick=function(){tab("tLic")};
$("#tLead").onclick=function(){tab("tLead");loadLeads()};
$("#tCost").onclick=function(){tab("tCost");loadCosts()};
var KL={analise:"Análise (CIM)",setor:"Análise Setorial",raiox:"Raio-X",transacoes:"Transações / múltiplos",pedeals:"Investidas PE",enrich:"Enriquecer empresas",qa:"Q&A",receita:"Faturamento com IA",nicho:"Busca de peers",contato:"Enriquecer contato",design:"Design do relatório"},COST=null;
function usd(v){return v==null?"—":(+v).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2})}
function kt(n){n=+n||0;return n>=1e6?(n/1e6).toFixed(1)+" mi":n>=1e3?Math.round(n/1e3)+" mil":String(n)}
async function loadCosts(){var m=$("#cMon");if(!m.value)m.value=new Date().toISOString().slice(0,7);
  try{var d=COST=await api("ai-costs?month="+m.value);}catch(e){toast(e.message);return}
  var J=d.jobs,done=J.filter(function(j){return j.calls}),avg=done.length?d.total/done.length:0;
  $("#cNote").textContent="Custo estimado pela tabela de preços do servidor; o valor cobrado de fato fica no console do provedor de IA. Registro desde 24/10/2026.";
  $("#cKpis").innerHTML=[["Gasto no mês","US$ "+usd(d.total)],["Análises com IA",done.length],["Custo médio","US$ "+usd(avg)],["Devolvidas (sem gasto)",J.filter(function(j){return j.refunded}).length],["Mais cara","US$ "+usd(done.reduce(function(a,j){return Math.max(a,j.usd)},0))]]
    .map(function(k){return'<div class="kpi"><span>'+k[0]+'</span><b>'+k[1]+'</b></div>'}).join("");
  var K=Object.keys(d.kinds).sort(function(a,b){return d.kinds[b].usd-d.kinds[a].usd});
  $("#cKinds").innerHTML=K.length?K.map(function(k){var s=d.kinds[k];return'<tr><td><b>'+esc(KL[k]||k)+'</b></td><td>'+s.n+'</td><td>'+usd(s.usd)+'</td><td><b>'+usd(s.avg)+'</b></td><td>'+usd(s.min)+'</td><td>'+usd(s.max)+'</td></tr>'}).join(""):'<tr><td colspan="6" class="empty">Nenhuma análise registrada neste mês.</td></tr>';
  $("#cRows").innerHTML=J.length?J.map(function(j){var r=!j.ended?'<span class="pill p-carencia">Em andamento / sem fim</span>':j.refunded?'<span class="pill p-teste_encerrado">Devolvida</span>':j.ok?'<span class="pill p-em_dia">Concluída</span>':'<span class="pill p-vencida">Interrompida (contada)</span>';
    return'<tr><td>'+new Date(j.created).toLocaleString("pt-BR")+'</td><td>'+esc(j.customer||"—")+(j.tier==="trial"?' <span class="sub">(teste)</span>':'')+'</td><td>'+esc(KL[j.kind]||j.kind)+'</td><td>'+r+'</td><td class="hide-m">'+j.calls+'</td><td class="hide-m">'+kt(j.tin)+" / "+kt(j.tcache)+" / "+kt(j.tout)+'</td><td class="hide-m">'+(j.web+(+j.searches||0))+'</td><td class="hide-m">'+(j.dur!=null?Math.round(j.dur/60*10)/10+" min":"—")+'</td><td><b>'+usd(j.usd)+'</b></td></tr>'}).join(""):'<tr><td colspan="9" class="empty">Nenhuma análise registrada neste mês.</td></tr>'}
$("#cMon").onchange=loadCosts;
$("#bCostCsv").onclick=function(){if(!COST)return;var rows=[["data","cliente","aba","resultado","chamadas","tokens_entrada","tokens_cache","tokens_saida","buscas","segundos","usd"]].concat(COST.jobs.map(function(j){return[j.created,j.customer,KL[j.kind]||j.kind,!j.ended?"sem fim":j.refunded?"devolvida":j.ok?"concluida":"interrompida",j.calls,j.tin,j.tcache,j.tout,j.web+(+j.searches||0),j.dur==null?"":j.dur,String(j.usd).replace(".",",")]}));
  var csv=rows.map(function(r){return r.map(function(v){v=String(v==null?"":v);return/[;"\n]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v}).join(";")}).join("\n");
  var a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv"}));a.download="custos_ia_"+COST.month+".csv";a.click()};
$("#bLeadCsv").onclick=function(){var head=["data","origem","plano","ciclo","nome","fundo","email","telefone","cnpj","iniciou_teste","mensagem"];
  var rows=LEADS.map(function(l){return[l.ts,l.kind==="order"?"pedido":l.kind==="web"?"navegador":"download",l.plan||"",l.cycle||"",l.name,l.fund,l.email,l.phone||"",l.cnpj||"",l.started_trial?"sim":"nao",l.msg||""].map(function(v){return'"'+String(v==null?"":v).replace(/"/g,'""')+'"'}).join(";")});
  var blob=new Blob(["\ufeff"+head.join(";")+"\n"+rows.join("\n")],{type:"text/csv"});var a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="leads-site.csv";a.click()};
$("#rows").addEventListener("click",function(e){var t=e.target;
  if(t.dataset.copy){navigator.clipboard.writeText(t.dataset.copy).then(function(){toast("Chave copiada")})}
  if(t.dataset.ext){act(api("licenses/"+encodeURIComponent(t.dataset.ext)+"/extend",{method:"POST",body:JSON.stringify({months:1})}),"Renovada por +1 mês")}
  if(t.dataset.conv){var pr=prompt("Valor mensal (R$) da assinatura:","790");if(pr===null)return;
    act(api("licenses/"+encodeURIComponent(t.dataset.conv)+"/convert",{method:"POST",body:JSON.stringify({months:1,plan:"Individual",price:pr.replace(",",".")})}),"Convertido em assinatura (1 mês pago)")}
  if(t.dataset.edit){openDlg(ALL.find(function(l){return l.key===t.dataset.edit}))}
  if(t.dataset.st){var p=t.dataset.st.split("|");if(p[1]==="suspended"&&!confirm("Suspender esta licença? O app do cliente trava na próxima conferência (em até algumas horas)."))return;
    act(api("licenses/"+encodeURIComponent(p[0])+"/update",{method:"POST",body:JSON.stringify({status:p[1]})}),p[1]==="active"?"Licença reativada":"Licença suspensa")}
  if(t.dataset.rm){var r=t.dataset.rm.split("|");if(!confirm("Remover este computador da licença?"))return;
    act(api("licenses/"+encodeURIComponent(r[0])+"/remove-machine",{method:"POST",body:JSON.stringify({machine:r[1]})}),"Computador removido")}
});
$("#bCsv").onclick=function(){var head=["cliente","contato","email","chave","tipo","plano","valor","situacao","pago_ate","analises_usadas","computadores","limite","criada_em"];
  var rows=ALL.map(function(l){return[l.customer,l.contact||"",l.email,l.key,l.kind==="trial"?"teste":"assinatura",l.plan,l.price,l.state.label,l.paid_until,l.uses||0,(l.machines||[]).length,l.seats,(l.created_at||"").slice(0,10)].map(function(v){return'"'+String(v==null?"":v).replace(/"/g,'""')+'"'}).join(";")});
  var blob=new Blob(["﻿"+head.join(";")+"\n"+rows.join("\n")],{type:"text/csv"});var a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="licencas.csv";a.click()};
async function login(){T=$("#pw").value.trim();$("#lerr").textContent="";try{await load();sessionStorage.setItem("sfa_admin",T)}catch(e){$("#lerr").textContent=e.message}}
$("#bLogin").onclick=login;$("#pw").addEventListener("keydown",function(e){if(e.key==="Enter")login()});
if(T)load().catch(function(){logout()});
</script></body></html>`;

// ------------------------------------------------------------------ roteador
// limite por IP: memória da instância (rápido) + KV no checkout (vale entre instâncias)
const _hits = new Map();
const LIMITS = { RL_PAY: [8, 600], RL_FORM: [15, 60], RL_ADMIN: [60, 60], RL_TEAM: [240, 60], RL_AI: [180, 60] };   // [máximo, janela em s]
async function limited(env, name, request) {
  const ip = request.headers.get("cf-connecting-ip") || "x", [max, win] = LIMITS[name] || [30, 60];
  const now = Date.now(), k = name + ":" + ip, arr = (_hits.get(k) || []).filter((t) => now - t < win * 1000);
  arr.push(now); _hits.set(k, arr);
  if (_hits.size > 5000) _hits.clear();
  if (arr.length > max) return true;
  if (name === "RL_PAY") {
    const kk = "rl:" + ip, n = parseInt((await env.LICENSES.get(kk)) || "0", 10) + 1;
    await env.LICENSES.put(kk, String(n), { expirationTtl: win });
    if (n > max) return true;
  }
  const rl = env[name];
  if (rl && rl.limit) { try { const r = await rl.limit({ key: ip }); if (!r.success) return true; } catch {} }
  return false;
}
const SLOW = "Muitas tentativas em pouco tempo. Aguarde um minuto e tente de novo.";

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(sweepPending(env).then(() => sweepRenewals(env)));
    ctx.waitUntil(atualizarTempListas(env, false).catch((e) => console.log("listas de e-mail temporário:", String(e))));
  },
  async fetch(request, env, ctx) {
    const url = new URL(request.url), p = url.pathname.replace(/\/+$/, "") || "/";
    try {
      if (request.method === "POST" && p === "/v1/checkout" && await limited(env, "RL_PAY", request)) return cors({ error: SLOW }, 429);
      if (request.method === "POST" && (p === "/v1/lead" || p === "/v1/trial" || p === "/v1/trial/codigo" || p === "/v1/web/trial" || p === "/v1/web/trial/pedido" || p === "/v1/activate") && await limited(env, "RL_FORM", request))
        return cors({ error: SLOW }, 429);
      if (p.startsWith("/admin/api/") && await limited(env, "RL_ADMIN", request)) return json({ error: SLOW }, 429);
      if (p === "/admin") return new Response(ADMIN_HTML, { headers: {
        "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "x-frame-options": "DENY",
        "content-security-policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'" } });
      if (p.startsWith("/admin/api/")) return await adminApi(request, env, p);
      if (request.method === "POST" && p === "/v1/activate") return await apiActivate(request, env);
      if (request.method === "POST" && p === "/v1/check") return await apiCheck(request, env);
      if (request.method === "POST" && p === "/v1/deactivate") return await apiDeactivate(request, env);
      if (request.method === "POST" && p === "/v1/group") return await apiGroup(request, env);
      if (request.method === "POST" && p === "/v1/trial") return await apiTrial(request, env);
      if (request.method === "POST" && p === "/v1/trial/codigo") return await apiTrialCode(request, env);
      if (request.method === "POST" && p === "/v1/web/trial") return await apiWebTrial(request, env);
      if (request.method === "POST" && p === "/v1/web/trial/pedido") return await apiTrialRequest(request, env);
      if (p === "/v1/lead" && request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
      if ((p === "/v1/checkout" || p.startsWith("/v1/order/")) && request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
      if (p === "/v1/checkout" && request.method === "POST") return await apiCheckout(request, env);
      if (p.startsWith("/v1/order/") && request.method === "GET") return await apiOrder(env, decodeURIComponent(p.slice(10)));
      if (p === "/v1/asaas/webhook" && request.method === "POST") return await apiAsaasWebhook(request, env);
      if (p === "/v1/lead" && request.method === "POST") return await apiLead(request, env);
      if (request.method === "POST" && p === "/v1/use") return await apiUse(request, env);
      if (request.method === "POST" && p.startsWith("/v1/ai/")) {
        if (await limited(env, "RL_AI", request)) return aiErr(429, "rate_limit_error", AI_CHEIO);
        if (p === "/v1/ai/v1/messages") return await apiAiMessages(request, env, ctx);
        if (p === "/v1/ai/start") return await apiAiStart(request, env);
        if (p === "/v1/ai/end") return await apiAiEnd(request, env);
        if (p === "/v1/ai/quota") return await apiAiQuota(request, env);
        if (p === "/v1/ai/search") return await apiAiSearch(request, env);
      }
      if (request.method === "GET" && p.startsWith("/v1/gov/")) return await apiGov(request, env, ctx, p.slice(8));
      if (request.method === "GET" && p.startsWith("/v1/dd/")) return await apiDd(request, env, p.slice(7));
      if (request.method === "GET" && (p === "/instalador" || p === "/instalador/completo" || p === "/instalador/sha256")) return await apiInstallerRoute(env, p);
      if (request.method === "GET" && (p === "/latest" || p === "/download")) return await apiUpdates(request, env, p);
      if (request.method === "GET" && p.startsWith("/v1/rfb/")) return await apiRfb(request, env, p);
      if (request.method === "GET" && p === "/v1/txbase") return await apiTxBase(request, env);
      if (request.method === "GET" && p === "/v1/pebase") return await apiPeBase(request, env);
      if (request.method === "GET" && p === "/v1/pebase/contrib") return await apiPeContribList(request, env);
      if (request.method === "POST" && p === "/v1/pebase/contribuir") {
        if (await limited(env, "RL_FORM", request)) return json({ error: SLOW }, 429);
        return await apiPeContrib(request, env);
      }
      if (p.startsWith("/v1/team/") && (request.method === "POST" || (request.method === "GET" && p.startsWith("/v1/team/get/")))) {
        if (await limited(env, "RL_TEAM", request)) return json({ error: SLOW }, 429);
        return await apiTeam(request, env, p);
      }
      if (p === "/v1/offer" && request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
      if (p === "/v1/offer") {
        const o = offer(env), ua = /(?:MergeDesk|SFAnalyser)\/(\d+)\.(\d+)\.(\d+)/.exec(request.headers.get("user-agent") || "");
        // apps até 1.4.3 têm a janela de pagamento com defeito: pagam pela página do site (que funciona)
        if (ua && (+ua[1] * 1e6 + +ua[2] * 1e3 + +ua[3]) < 1004004) o.online_payment = false;
        return new Response(JSON.stringify(o), { headers: { ...CORS, "content-type": "application/json; charset=utf-8", "cache-control": ua ? "no-store" : "public, max-age=300" } });
      }
      if (p === "/") return json({ service: "MergeDesk licenças", ok: true });
      return json({ error: "not found" }, 404);
    } catch (e) {
      return json({ error: "erro interno" }, 500);
    }
  },
};
