/**
 * MergeDesk — servidor de atualização (Cloudflare Worker, plano gratuito).
 *
 * O app só recebe o executável novo se enviar uma CHAVE DE LICENÇA válida.
 * O instalador fica num repositório PRIVADO do GitHub; o token de leitura vive
 * aqui como segredo e nunca vai para dentro do app.
 *
 * Variáveis (Worker > Settings > Variables, todas como "Secret"):
 *   GH_TOKEN      token do GitHub (fine-grained, só este repo, permissão Contents: Read)
 *   GH_REPO       "seu-usuario/nome-do-repo-privado"
 *   LICENSE_KEYS  chaves ativas, separadas por vírgula, no formato  chave:Nome
 *                 ex.: "k9f2-7xq1-aa31:Augusto,m4zp-81cd-77be:Leonardo"
 *                 Para revogar alguém, apague a chave dessa lista e salve.
 *
 * Rotas (header  X-License-Key: <chave>):
 *   GET /latest    -> { version, notes, size, sha256 }
 *   GET /download  -> o BatisAnalyser.exe da última release
 */

const ASSET_NAME = "BatisAnalyser.exe";

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

function sameKey(a, b) {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

function authorized(request, env) {
  const key = (request.headers.get("X-License-Key") || "").trim();
  if (!key) return 401;
  const ok = (env.LICENSE_KEYS || "")
    .split(",")
    .map((x) => x.split(":")[0].trim())
    .filter(Boolean)
    .some((k) => sameKey(k, key));
  return ok ? 200 : 403;
}

function gh(env, url, accept) {
  return fetch(url, {
    redirect: "manual",
    headers: {
      Authorization: `Bearer ${env.GH_TOKEN}`,
      Accept: accept || "application/vnd.github+json",
      "User-Agent": "mergedesk-update-worker",
      "X-GitHub-Api-Version": "2022-11-28",
    },
  });
}

async function latestRelease(env) {
  const r = await gh(env, `https://api.github.com/repos/${env.GH_REPO}/releases/latest`);
  if (!r.ok) throw new Error("release " + r.status);
  const rel = await r.json();
  const asset = (rel.assets || []).find((a) => a.name === ASSET_NAME);
  if (!asset) throw new Error("asset ausente");
  let sha = "";
  if (typeof asset.digest === "string" && asset.digest.startsWith("sha256:")) sha = asset.digest.slice(7);
  const m = /sha256:\s*([a-f0-9]{64})/i.exec(rel.body || "");
  if (!sha && m) sha = m[1].toLowerCase();
  const notes = (rel.body || "").replace(/sha256:\s*[a-f0-9]{64}/i, "").trim();
  return {
    version: String(rel.tag_name || "").replace(/^v/i, ""),
    notes,
    size: asset.size,
    sha256: sha,
    assetUrl: asset.url,
  };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "GET") return json({ error: "method" }, 405);
    if (url.pathname !== "/latest" && url.pathname !== "/download") return json({ error: "not found" }, 404);

    const auth = authorized(request, env);
    if (auth !== 200) return json({ error: auth === 401 ? "licença ausente" : "licença inválida" }, auth);

    try {
      const rel = await latestRelease(env);
      if (url.pathname === "/latest") {
        const { assetUrl, ...pub } = rel;
        return json(pub);
      }
      // /download: o GitHub responde 302 para uma URL assinada; seguimos SEM o token.
      let up = await gh(env, rel.assetUrl, "application/octet-stream");
      if (up.status >= 300 && up.status < 400) {
        up = await fetch(up.headers.get("location"), { headers: { "User-Agent": "mergedesk-update-worker" } });
      }
      if (!up.ok) return json({ error: "download " + up.status }, 502);
      const h = new Headers({
        "content-type": "application/octet-stream",
        "content-disposition": `attachment; filename="${ASSET_NAME}"`,
        "cache-control": "no-store",
      });
      const len = up.headers.get("content-length");
      if (len) h.set("content-length", len);
      return new Response(up.body, { status: 200, headers: h });
    } catch (e) {
      return json({ error: "indisponível" }, 502);
    }
  },
};
