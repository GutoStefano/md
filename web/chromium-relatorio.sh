#!/bin/sh
# Chromium que gera só o relatório da Análise (templates/analise.html). O layout dele mede o texto e quebra as páginas
# com JavaScript, então aqui ele roda. Nos outros relatórios (chromium-pdf.sh), a página barra o JavaScript (pdf_seguro.py).
# Texto vindo do CIM e da IA não vira código: entra como texto puro na página. E a rede fica fechada: nenhum endereço
# resolve e todo acesso, inclusive a este próprio servidor, vai para um proxy que não existe. As fontes estão dentro do HTML.
exec chromium --no-sandbox --disable-dev-shm-usage --disable-background-networking \
  --host-resolver-rules="MAP * ~NOTFOUND" \
  --proxy-server="http://127.0.0.1:9" --proxy-bypass-list="<-loopback>" \
  "$@"
