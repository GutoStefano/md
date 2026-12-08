#!/bin/sh
# Sinal de vida do Supabase. O plano grátis pausa o projeto depois de 7 dias com pouca atividade no banco.
# O cron do servidor roda este script a cada 2 horas (veja "Supabase sem pausa" no COMO_PUBLICAR_WEB.md).
# Uma chamada por dia não bastou (o Supabase avisou da pausa em 25/11 com o sinal diário funcionando), então cada
# rodada faz uma gravação (função sinal_de_vida, que grava a hora numa tabela) e uma leitura (o login), 12 vezes por dia.
# Usa as chaves do próprio container da web, e o log só registra os códigos de resposta.
cd /srv/mergedesk || exit 1
docker compose -f web/vps/docker-compose.yml exec -T web python - <<'PY' >> /var/log/mergedesk-supabase.log 2>&1
import os, time
import httpx

url = os.environ["SUPABASE_URL"].rstrip("/")
h = {"apikey": os.environ["SUPABASE_ANON_KEY"], "content-type": "application/json"}
partes = []
with httpx.Client(timeout=30) as c:
    r = c.post(f"{url}/rest/v1/rpc/sinal_de_vida", headers=h, json={})
    partes.append(f"banco {r.status_code}" + (f" ({r.text.strip()[:40]})" if r.status_code == 200 else ""))
    a = c.get(f"{url}/auth/v1/health", headers=h)
    partes.append(f"login {a.status_code}")
print(time.strftime("%Y-%m-%d %H:%M:%S"), " · ".join(partes), flush=True)
PY
