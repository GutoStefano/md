# MergeDesk na web. Construir a partir da pasta do projeto:  docker build -f web/Dockerfile -t mergedesk-web .
# O arquivo .dockerignore, na pasta do projeto, mantém segredos e arquivos internos fora da imagem: copie-o junto.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      chromium fonts-dejavu-core fonts-liberation tesseract-ocr tesseract-ocr-por tini rclone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/sfa
COPY web/requirements.txt web/requirements.txt
RUN pip install --no-cache-dir -r web/requirements.txt

# só o que o app precisa para rodar (sem instalador, site, servidor de licenças ou scripts do PC)
COPY app app
COPY static static
COPY templates templates
COPY assets assets
COPY web web
# Trava: se um arquivo de segredos entrou na imagem (faltou o .dockerignore), a construção para aqui.
RUN if find /srv/sfa -name '*.env' | grep -q .; then echo 'Arquivo de segredos dentro da imagem: confira o .dockerignore'; exit 1; fi
# O Chromium só abre arquivos das pastas de relatórios: um relatório malicioso não consegue imprimir arquivos do servidor.
RUN mkdir -p /etc/chromium/policies/managed && cp web/chromium-politica.json /etc/chromium/policies/managed/mergedesk.json
# Código só do root: uma cópia feita no Windows chega com escrita para todos, e uma conta poderia mudar o app.
RUN chmod -R u=rwX,go=rX /srv/sfa \
    && sed -i 's/\r$//' web/chromium-pdf.sh web/chromium-relatorio.sh \
    && chmod 755 web/chromium-pdf.sh web/chromium-relatorio.sh \
    && python -m compileall -q app web

ENV SFA_ENV=prod \
    SFA_DATA_ROOT=/data \
    SFA_CHROMIUM=/srv/sfa/web/chromium-pdf.sh \
    SFA_CHROMIUM_JS=/srv/sfa/web/chromium-relatorio.sh \
    SFA_SHARED_RFB_DIR=/data/compartilhado/rfb \
    SFA_SHARED_INVESTORS_DIR=/data/compartilhado/investidores \
    PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8

EXPOSE 8080
ENTRYPOINT ["tini", "--"]
CMD ["python", "-m", "uvicorn", "web.gateway:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-access-log"]
