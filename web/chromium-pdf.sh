#!/bin/sh
# Chromium que gera os PDFs dos relatórios no servidor. Sem rede, exceto as fontes do Google.
# O JavaScript é barrado na própria página (web/pdf_seguro.py): as opções do Chromium para isso não servem,
# porque --blink-settings=scriptEnabled=false faz a impressão falhar e --disable-javascript é ignorada.
exec chromium --no-sandbox --disable-dev-shm-usage --disable-background-networking \
  --host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE fonts.googleapis.com , EXCLUDE fonts.gstatic.com" \
  "$@"
