"""Modelo dos relatórios (Config › Modelo dos relatórios): logo, cores, fonte, textos e capa própria do fundo.

Três níveis, nesta ordem: o pessoal (só este computador), o do fundo (pasta ou nuvem da equipe) e o padrão
MergeDesk. Cada fundo tem o seu: o modelo fica no computador e na equipe, nunca vai para o MergeDesk.

Vale para todos os PDFs: a Análise (templates/analise.html, via deck_pdf) e os relatórios em A4
(templates/report.html, via report.build_report: estudo setorial, pipeline, diagnóstico de venda etc.).

O modelo do fundo segue o mesmo caminho do pipeline: cada computador grava o seu arquivo (modelo_fundo.json),
copiado para <pasta da equipe>/_modelo/ ou enviado à nuvem como _modelo_<computador>.json, e vale o salvo por
último. "Voltar ao padrão" do fundo grava um arquivo com {"apagado": true}, que vence os anteriores.
"""
from __future__ import annotations

import base64
import datetime as _dt
import io
import json
import re
import shutil
import tempfile
import threading
from pathlib import Path

from . import config

PESSOAL = config.DATA_DIR / "modelo_relatorio.json"
FUNDO_MEU = config.DATA_DIR / "modelo_fundo.json"          # o que ESTE computador salvou para o fundo
NUVEM = config.DATA_DIR / "equipe" / "modelo"               # modelos do fundo vindos dos colegas (nuvem), já decifrados
EXEMPLOS = config.DATA_DIR / "modelo_exemplos"              # PDFs de "Ver exemplo" (fora do Histórico)
TEAM_SUB = "_modelo"
CLOUD_PREFIX = "_modelo_"
EXEMPLO_PREFIX = "Exemplo_modelo_"

TITULO_PADRAO = "Preliminary Investment Memorandum"
AVISO_PADRAO = "Confidencial"
PADRAO = {
    "nome": "", "cor_principal": "#0F1F1A", "cor_destaque": "#1F6B4C", "fonte": "archivo",
    "titulo_analise": TITULO_PADRAO, "aviso": AVISO_PADRAO, "estilo_capa": "escura",
    "texto_pos": "esquerda", "texto_cor": "auto", "so_nome": False,
    "logo": None, "logo_claro": None, "capa_analise": None, "capa_relatorio": None,
    "fonte_arq": None, "fonte_arq_negrito": None, "ppt": None,
}
# Fontes do sistema: o nome vai para o CSS só por esta lista (nada digitado pelo usuário entra no CSS).
FONTES = {
    "archivo": ("Archivo (padrão do MergeDesk)", ""),
    "arial": ("Arial", "Arial, Helvetica, sans-serif"),
    "calibri": ("Calibri", "Calibri, Carlito, Arial, sans-serif"),
    "segoe": ("Segoe UI", '"Segoe UI", Arial, sans-serif'),
    "verdana": ("Verdana", "Verdana, Arial, sans-serif"),
    "georgia": ("Georgia", "Georgia, serif"),
    "garamond": ("Garamond", 'Garamond, "EB Garamond", Georgia, serif'),
    "times": ("Times New Roman", '"Times New Roman", Times, serif'),
    "propria": ("Fonte própria (arquivo do fundo)", ""),
}
ESTILOS = ("escura", "clara")
POSICOES = ("esquerda", "centro", "base")
CORES_TEXTO = ("auto", "claro", "escuro")
ARQUIVOS = ("logo", "logo_claro", "capa_analise", "capa_relatorio", "fonte_arq", "fonte_arq_negrito")

MAX_MB = {"logo": 4, "logo_claro": 4, "capa_analise": 20, "capa_relatorio": 20, "fonte_arq": 6, "fonte_arq_negrito": 6}
LOGO_MAX = (1400, 700)                                       # px: sobra para a capa impressa
CAPA_ALVO = {"capa_analise": (2400, 1350), "capa_relatorio": (1654, 2339)}   # 16:9 e A4 retrato
# Onde o texto da capa fica (frações da largura e da altura): a cor automática olha só essa área da arte.
AREAS = {"esquerda": (0.05, 0.30, 0.65, 0.80), "centro": (0.15, 0.30, 0.85, 0.72), "base": (0.05, 0.66, 0.65, 0.95)}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_lock = threading.Lock()


# ------------------------------------------------------------------ arquivos enviados (logo, capa, fonte)
def _bytes_de(data: str) -> bytes:
    s = str(data or "")
    if s.startswith("data:"):
        s = s.split(",", 1)[1] if "," in s else ""
    try:
        return base64.b64decode(s, validate=False)
    except Exception:  # noqa: BLE001
        raise ValueError("Não consegui ler o arquivo. Tente escolher de novo.")


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _e_svg(b: bytes) -> bool:
    cab = b[:600].lstrip().lower()
    return cab.startswith(b"<svg") or (cab.startswith(b"<?xml") and b"<svg" in b[:4000].lower())


def _svg_ok(b: bytes) -> bytes:
    """SVG só como imagem (<img>), onde script nunca roda; mesmo assim recusa os que trazem código ou links."""
    t = b.decode("utf-8", errors="ignore")
    if re.search(r"<\s*script|<\s*foreignobject|javascript:|\son[a-z]+\s*=|<!entity|xlink:href\s*=\s*[\"']\s*(?!#|data:image/)",
                 t, re.I):
        raise ValueError("Este SVG tem código ou links externos. Salve o logo como PNG e envie de novo.")
    return t.encode("utf-8")


def _luminancia(rgb) -> float:
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _pixels(im) -> list:
    """Os pontos da imagem (o getdata sai no Pillow 14; o substituto só existe do 12 em diante)."""
    f = getattr(im, "get_flattened_data", None)
    return list(f() if f else im.getdata())


def _abrir_imagem(b: bytes):
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(b))
        im.load()
    except Exception:  # noqa: BLE001
        raise ValueError("Esse arquivo não parece ser uma imagem. Use PNG ou JPG.")
    return im


def _logo(b: bytes) -> dict:
    if _e_svg(b):
        return {"mime": "image/svg+xml", "b64": _b64(_svg_ok(b)), "escuro": None, "w": 0, "h": 0}
    from PIL import Image
    im = _abrir_imagem(b).convert("RGBA")
    opaco = im.getchannel("A").getextrema()[0] > 250         # nenhum ponto transparente (ex.: JPG com fundo branco)
    caixa = im.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if caixa:
        im = im.crop(caixa)                                   # tira a sobra transparente em volta do logo
    im.thumbnail(LOGO_MAX, Image.LANCZOS)
    px = [p for p in _pixels(im.resize((min(im.width, 120), min(im.height, 60)))) if p[3] > 128]
    # "escuro" = precisa de fundo claro: logo escuro, ou imagem sem transparência (fundo branco do JPG),
    # que na capa escura fica melhor numa placa branca com margem do que como um retângulo solto.
    escuro = opaco or ((sum(_luminancia(p) for p in px) / len(px) < 0.35) if px else False)
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return {"mime": "image/png", "b64": _b64(out.getvalue()), "escuro": escuro, "w": im.width, "h": im.height}


def _capa(b: bytes, tipo: str) -> dict:
    from PIL import Image
    im = _abrir_imagem(b)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        fundo = Image.new("RGB", im.size, (255, 255, 255))
        fundo.paste(im, mask=im.getchannel("A"))
        im = fundo
    else:
        im = im.convert("RGB")
    aw, ah = CAPA_ALVO[tipo]
    if im.width < aw * 0.4:
        raise ValueError(f"A imagem é pequena demais para uma capa ({im.width} px de largura). "
                         f"Exporte com pelo menos {int(aw * 0.4)} px de largura.")
    escala = max(aw / im.width, ah / im.height)               # a capa cobre a página inteira: basta cobrir o alvo
    if escala < 1:
        im = im.resize((max(1, round(im.width * escala)), max(1, round(im.height * escala))), Image.LANCZOS)
    prop = abs((im.width / im.height) / (aw / ah) - 1) <= 0.04
    lum = {}
    peq = im.resize((160, int(160 * im.height / im.width) or 1))
    for k, (x0, y0, x1, y1) in AREAS.items():
        reg = peq.crop((int(x0 * peq.width), int(y0 * peq.height), int(x1 * peq.width), int(y1 * peq.height)))
        px = _pixels(reg)
        lum[k] = round(sum(_luminancia(p) for p in px) / len(px), 3) if px else 0.5
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    return {"mime": "image/jpeg", "b64": _b64(out.getvalue()), "w": im.width, "h": im.height,
            "proporcao_ok": prop, "lum": lum}


_FONTE_MAGICA = {b"\x00\x01\x00\x00": ("truetype", "font/ttf"), b"true": ("truetype", "font/ttf"),
                 b"OTTO": ("opentype", "font/otf"), b"wOFF": ("woff", "font/woff"), b"wOF2": ("woff2", "font/woff2")}


def _fonte(b: bytes, nome: str) -> dict:
    fmt = _FONTE_MAGICA.get(b[:4])
    if not fmt:
        raise ValueError("Esse arquivo não parece ser uma fonte. Use o arquivo .ttf, .otf ou .woff da fonte do fundo.")
    nm = re.sub(r"[^\w .()-]", "", Path(str(nome or "fonte")).name)[:60] or "fonte"
    return {"nome": nm, "fmt": fmt[0], "mime": fmt[1], "b64": _b64(b)}


def preparar_arquivo(tipo: str, nome: str, data: str) -> dict:
    """Confere e ajusta um arquivo escolhido na tela (logo, arte da capa ou fonte). Erro em ValueError, com o motivo."""
    if tipo not in ARQUIVOS:
        raise ValueError("Tipo de arquivo desconhecido.")
    b = _bytes_de(data)
    if not b:
        raise ValueError("O arquivo está vazio.")
    if len(b) > MAX_MB[tipo] * 1024 * 1024:
        raise ValueError(f"Arquivo grande demais (máximo de {MAX_MB[tipo]} MB).")
    if tipo in ("logo", "logo_claro"):
        return _logo(b)
    if tipo in CAPA_ALVO:
        return _capa(b, tipo)
    return _fonte(b, nome)


def _checar_arquivo(tipo: str, a) -> dict | None:
    """No salvar: o arquivo veio do preparar_arquivo, mas confere de novo o tipo, o tamanho e o conteúdo."""
    if not a:
        return None
    if not isinstance(a, dict) or not isinstance(a.get("b64"), str):
        raise ValueError("Um dos arquivos do modelo está corrompido. Escolha de novo.")
    b = _bytes_de(a["b64"])
    if not b or len(b) > MAX_MB[tipo] * 1024 * 1024:
        raise ValueError("Um dos arquivos do modelo está vazio ou grande demais.")
    if tipo in ("logo", "logo_claro"):
        if _e_svg(b):
            return {"mime": "image/svg+xml", "b64": _b64(_svg_ok(b)), "escuro": None, "w": 0, "h": 0}
        im = _abrir_imagem(b)
        if im.format != "PNG":
            return _logo(b)
        return {"mime": "image/png", "b64": a["b64"], "escuro": bool(a.get("escuro")), "w": im.width, "h": im.height}
    if tipo in CAPA_ALVO:
        im = _abrir_imagem(b)
        if im.format != "JPEG" or not isinstance(a.get("lum"), dict):
            return _capa(b, tipo)
        lum = {k: min(1.0, max(0.0, float(a["lum"].get(k, 0.5)))) for k in AREAS}
        return {"mime": "image/jpeg", "b64": a["b64"], "w": im.width, "h": im.height,
                "proporcao_ok": bool(a.get("proporcao_ok")), "lum": lum}
    return _fonte(b, a.get("nome") or "fonte")


# ------------------------------------------------------------------ desenho do PowerPoint (app/modelo_pptx.py)
CAMPOS_PPT = {"empresa", "data", "titulo", "numero", "area", "tipo", "subtitulo"}
_FONTE_OK = re.compile(r"[^\w .&+-]")


def _num(v, lo: float, hi: float, padrao: float = 0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return padrao
    return padrao if x != x else max(lo, min(hi, x))


def _img_ppt(a) -> dict | None:
    if not isinstance(a, dict) or not isinstance(a.get("b64"), str):
        return None
    try:
        b = _bytes_de(a["b64"])
        if not b or len(b) > 16 * 1024 * 1024:
            return None
        im = _abrir_imagem(b)
    except ValueError:                          # imagem estragada: fica sem o desenho, o resto do modelo vale
        return None
    if im.format not in ("PNG", "JPEG"):
        return None
    return {"mime": "image/png" if im.format == "PNG" else "image/jpeg", "b64": a["b64"], "w": im.width, "h": im.height}


def _texto_ppt(c: dict) -> dict:
    """Estilo de texto lido do PowerPoint, conferido (vai para o CSS: só valores seguros)."""
    cor = str(c.get("cor") or "").upper()
    pad = c.get("pad") if isinstance(c.get("pad"), list) else []
    return {
        "fonte": _FONTE_OK.sub("", str(c.get("fonte") or ""))[:60], "tam": _num(c.get("tam"), 3, 300, 16),
        "negrito": bool(c.get("negrito")), "italico": bool(c.get("italico")),
        "cor": cor if _HEX.match(cor) else "#000000",
        "alinhar": c.get("alinhar") if c.get("alinhar") in ("left", "center", "right", "justify") else "left",
        "ancora": c.get("ancora") if c.get("ancora") in ("top", "middle", "bottom") else "top",
        "caixa_alta": bool(c.get("caixa_alta")), "espaco": _num(c.get("espaco"), -20, 80),
        "pad": [_num(v, 0, 200) for v in pad[:4]] + [0] * (4 - len(pad[:4])),
        "quebra": bool(c.get("quebra", True)),
    }


def _campos_ppt(lista) -> list:
    out = []
    for c in (lista if isinstance(lista, list) else [])[:12]:
        if not isinstance(c, dict) or c.get("campo") not in CAMPOS_PPT:
            continue
        out.append({
            "campo": c["campo"], "x": _num(c.get("x"), -500, 3000), "y": _num(c.get("y"), -500, 3000),
            "w": _num(c.get("w"), 1, 3000, 100), "h": _num(c.get("h"), 1, 3000, 30), "rot": _num(c.get("rot"), -360, 360),
            **_texto_ppt(c),
            "modelo_texto": str(c.get("modelo_texto") or "{data}")[:80] if c["campo"] == "data" else "",
        })
    return out


# páginas dos relatórios em A4 (slide "MD_Pagina_A4_Interna"): o estilo de cada elemento, lido dos exemplos
EST_A4 = ("area", "h1", "texto", "h2", "th", "td", "td_alt", "h3", "h3_barra", "lista", "citacao", "citacao_barra",
          "kpi", "kpi_rotulo", "barra", "rodape", "numero")


def _fundo_ok(f) -> dict | None:
    if not isinstance(f, dict):
        return None
    if isinstance(f.get("grad"), list):
        par = []
        for p in f["grad"][:8]:
            if isinstance(p, (list, tuple)) and len(p) == 2 and _HEX.match(str(p[0]).upper()):
                par.append([str(p[0]).upper(), _num(p[1], 0, 100)])
        if len(par) >= 2:
            return {"grad": par, "ang": _num(f.get("ang"), 0, 360, 90)}
        if par:
            return {"cor": par[0][0]}
    c = str(f.get("cor") or "").upper()
    return {"cor": c} if _HEX.match(c) else None


def _estilos_a4(e) -> dict | None:
    if not isinstance(e, dict):
        return None
    out = {}
    for k in EST_A4:
        v = e.get(k)
        if not isinstance(v, dict):
            continue
        o = {"x": _num(v.get("x"), -500, 2000), "y": _num(v.get("y"), -500, 2000), "w": _num(v.get("w"), 0, 2000),
             "h": _num(v.get("h"), 0, 2000)}
        if v.get("tam") is not None:
            o.update(_texto_ppt(v))
        f = _fundo_ok(v.get("fundo"))
        if f:
            o["fundo"] = f
        ln = v.get("linha")
        if isinstance(ln, dict):
            cor = str(ln.get("cor") or "").upper()
            w = _num(ln.get("w"), 0, 20)
            if w == 0 or _HEX.match(cor):
                o["linha"] = {"cor": cor if _HEX.match(cor) else "", "w": w}
        if v.get("raio"):
            o["raio"] = _num(v.get("raio"), 0, 200)
        if k == "numero":
            t = str(v.get("modelo_texto") or "{n}")[:60]
            o["modelo_texto"] = t if "{n}" in t else (t + " {n}").strip()
        out[k] = o
    return out or None


def _checar_ppt(p) -> dict | None:
    """Desenho do PowerPoint: as imagens dos slides (PNG/JPEG) e o lugar/estilo das caixas que o app preenche."""
    if not isinstance(p, dict):
        return None
    out = {k: _img_ppt(p.get(k)) for k in ("capa", "pagina", "a4", "a4_inv", "pag_a4")}
    if not any(out.values()):
        return None
    for k in ("campos_capa", "campos_pagina", "campos_a4", "campos_a4_inv"):
        out[k] = _campos_ppt(p.get(k))
    out["estilos_a4"] = _estilos_a4(p.get("estilos_a4")) if out["pag_a4"] else None
    fonte = p.get("pptx")
    try:
        ok = isinstance(fonte, str) and len(fonte) < 30_000_000 and base64.b64decode(fonte[:8])[:2] == b"PK"
    except Exception:  # noqa: BLE001
        ok = False
    out["pptx"] = fonte if ok else None
    out["lido_em"] = str(p.get("lido_em") or "")[:25]
    return out


def estilo_campo(c: dict, reserva: str) -> str:
    """CSS (posição absoluta no espaço do PDF) de uma caixa preenchida pelo app no desenho do PowerPoint."""
    pad = c.get("pad") or [0, 0, 0, 0]
    just = {"top": "flex-start", "middle": "center", "bottom": "flex-end"}[c.get("ancora") or "top"]
    fonte = (f'"{c["fonte"]}", ' if c.get("fonte") else "") + reserva
    css = (f"position:absolute;left:{c['x']:.1f}px;top:{c['y']:.1f}px;width:{c['w']:.1f}px;height:{c['h']:.1f}px;"
           f"box-sizing:border-box;display:flex;flex-direction:column;justify-content:{just};"
           f"padding:{pad[1]:.1f}px {pad[2]:.1f}px {pad[3]:.1f}px {pad[0]:.1f}px;"
           f"font-family:{fonte};font-size:{c['tam']:.2f}px;line-height:1.15;color:{c['cor']};"
           f"font-weight:{700 if c.get('negrito') else 400};font-style:{'italic' if c.get('italico') else 'normal'};"
           f"text-align:{c.get('alinhar') or 'left'};letter-spacing:{c.get('espaco') or 0:.2f}px;"
           f"text-transform:{'uppercase' if c.get('caixa_alta') else 'none'};"
           f"white-space:{'normal' if c.get('quebra', True) else 'nowrap'};overflow:visible;z-index:3;")
    if c.get("rot"):
        css += f"transform:rotate({c['rot']:.1f}deg);transform-origin:center;"
    return css


def texto_campo(c: dict, valores: dict) -> str:
    v = str(valores.get(c["campo"]) or "")
    if c["campo"] == "data":
        return (c.get("modelo_texto") or "{data}").replace("{data}", v)
    return v


# ------------------------------------------------------------------ limpar e salvar
def _texto(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def limpar(d: dict) -> dict:
    """Modelo validado, só com os campos conhecidos. Erro em ValueError, com o motivo em português."""
    d = d if isinstance(d, dict) else {}
    m = {"nome": _texto(d.get("nome"), 80)}
    for k, rot in (("cor_principal", "principal"), ("cor_destaque", "de destaque")):
        v = str(d.get(k) or PADRAO[k]).strip()
        if not _HEX.match(v):
            raise ValueError(f"A cor {rot} precisa ser um código como #1F6B4C.")
        m[k] = v.upper()
    def opcao(k, validas, padrao):
        v = d.get(k)
        return v if isinstance(v, str) and v in validas else padrao
    m["fonte"] = opcao("fonte", FONTES, "archivo")
    m["titulo_analise"] = _texto(d.get("titulo_analise"), 80) or TITULO_PADRAO
    m["aviso"] = _texto(d.get("aviso"), 60) or AVISO_PADRAO
    m["estilo_capa"] = opcao("estilo_capa", ESTILOS, "escura")
    m["texto_pos"] = opcao("texto_pos", POSICOES, "esquerda")
    m["texto_cor"] = opcao("texto_cor", CORES_TEXTO, "auto")
    m["so_nome"] = bool(d.get("so_nome"))
    m["ppt"] = _checar_ppt(d.get("ppt"))
    for k in ARQUIVOS:
        m[k] = _checar_arquivo(k, d.get(k))
    if m["fonte"] == "propria" and not m["fonte_arq"]:
        raise ValueError("Escolha o arquivo da fonte do fundo, ou outra fonte da lista.")
    if m["fonte"] != "propria":
        m["fonte_arq"] = m["fonte_arq_negrito"] = None
    return m


def _agora() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _maquina() -> str:
    from . import pipeline
    return pipeline.machine()


def _gravar(p: Path, dado: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(dado, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def _ler(p: Path) -> dict | None:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _publicar_fundo(dado: dict) -> None:
    """Grava o modelo do fundo deste PC e manda para a equipe (pasta e/ou nuvem)."""
    _gravar(FUNDO_MEU, dado)
    td = config.team_dir()
    if td:
        try:
            if td.exists():
                _gravar(td / TEAM_SUB / f"{_maquina()}.json", dado)
        except Exception:  # noqa: BLE001
            pass
    try:
        from . import team_cloud
        team_cloud.sync_soon()
    except Exception:  # noqa: BLE001
        pass


def equipe_ativa() -> bool:
    """Há com quem compartilhar o modelo do fundo: pasta da equipe ou nuvem da equipe pronta."""
    if config.team_dir():
        return True
    try:
        from . import team_cloud
        return team_cloud.status().get("state") == "pronto"
    except Exception:  # noqa: BLE001
        return False


def salvar(d: dict, nivel: str) -> dict:
    """nivel: "pessoal" (só este computador) ou "fundo" (toda a equipe). Salvar para o fundo apaga o pessoal,
    para quem salvou passar a ver o mesmo modelo que os colegas."""
    m = limpar(d)
    if nivel not in ("pessoal", "fundo"):
        raise ValueError("Escolha para quem o modelo vale.")
    if nivel == "fundo" and not equipe_ativa():
        raise ValueError("Para valer para todo o fundo, configure primeiro a Equipe (pasta ou nuvem), mais abaixo.")
    m.update({"salvo_por": config.user_name(), "salvo_em": _agora(), "maquina": _maquina()})
    with _lock:
        if nivel == "pessoal":
            _gravar(PESSOAL, m)
        else:
            _publicar_fundo(m)
            PESSOAL.unlink(missing_ok=True)
    return estado()


def remover(nivel: str) -> dict:
    with _lock:
        if nivel == "pessoal":
            PESSOAL.unlink(missing_ok=True)
        elif nivel == "fundo":
            if do_fundo():
                _publicar_fundo({"apagado": True, "salvo_por": config.user_name(), "salvo_em": _agora(),
                                 "maquina": _maquina()})
        else:
            raise ValueError("Nível desconhecido.")
    return estado()


# ------------------------------------------------------------------ qual modelo vale
def _candidatos_fundo() -> list[Path]:
    files = [FUNDO_MEU]
    td = config.team_dir()
    if td:
        try:
            files += [f for f in (td / TEAM_SUB).glob("*.json") if f.name != f"{_maquina()}.json"]
        except Exception:  # noqa: BLE001
            pass
    try:
        files += [f for f in NUVEM.glob(CLOUD_PREFIX + "*.json") if f.name != f"{CLOUD_PREFIX}{_maquina()}.json"]
    except Exception:  # noqa: BLE001
        pass
    return files


def do_fundo() -> dict | None:
    """O modelo do fundo salvo por último em qualquer computador da equipe (None se for "voltar ao padrão")."""
    ult = None
    for f in _candidatos_fundo():
        d = _ler(f) if f.is_file() else None
        if d and d.get("salvo_em") and (ult is None or str(d["salvo_em"]) > str(ult["salvo_em"])):
            ult = d
    if not ult or ult.get("apagado"):
        return None
    try:
        return {**limpar(ult), **{k: ult.get(k) for k in ("salvo_por", "salvo_em", "maquina")}}
    except Exception:  # noqa: BLE001 — arquivo de outra versão ou estragado: fica o padrão
        return None


def pessoal() -> dict | None:
    d = _ler(PESSOAL) if PESSOAL.is_file() else None
    if not d:
        return None
    try:
        return {**limpar(d), **{k: d.get(k) for k in ("salvo_por", "salvo_em", "maquina")}}
    except Exception:  # noqa: BLE001
        return None


def atual() -> tuple[dict | None, str]:
    """(modelo, origem): o pessoal, senão o do fundo, senão (None, "padrao")."""
    m = pessoal()
    if m:
        return m, "pessoal"
    m = do_fundo()
    if m:
        return m, "fundo"
    return None, "padrao"


def _quem(m: dict | None) -> dict | None:
    if not m:
        return None
    return {"salvo_por": m.get("salvo_por") or "", "salvo_em": m.get("salvo_em") or "",
            "meu": m.get("maquina") == _maquina()}


def estado() -> dict:
    """O que a tela precisa: o modelo em uso (ou o padrão), de onde vem e as opções."""
    m, origem = atual()
    fundo = do_fundo()
    return {"origem": origem, "modelo": m or dict(PADRAO), "padrao": PADRAO,
            "pessoal": _quem(pessoal()), "fundo": _quem(fundo), "equipe": equipe_ativa(),
            "fontes": [{"id": k, "nome": v[0], "css": v[1]} for k, v in FONTES.items()],
            "limites_mb": MAX_MB}


# ------------------------------------------------------------------ cores
def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(c) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(x))) for x in c)


def _mistura(a: str, b: str, t: float) -> str:
    """t = quanto de b entra (0 = só a, 1 = só b)."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex([ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def lum(h: str) -> float:
    return _luminancia(_rgb(h))


def contraste(a: str, b: str) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _escurecer_ate(h: str, alvo: float = 4.5, fundo: str = "#FFFFFF") -> str:
    """Escurece a cor até ela ser lida em cima do fundo (contraste mínimo de texto)."""
    c, t = h, 0.0
    while contraste(c, fundo) < alvo and t < 1:
        t = round(t + 0.05, 2)
        c = _mistura(h, "#000000", t)
    return c


def paleta(m: dict) -> dict:
    """Cores derivadas das duas do fundo, sempre legíveis: texto escuro o bastante em fundo branco e,
    na capa, texto claro em cor escura ou escuro em cor clara."""
    p, d = m.get("cor_principal") or PADRAO["cor_principal"], m.get("cor_destaque") or PADRAO["cor_destaque"]
    tinta = _escurecer_ate(p, 7.0)
    verde = _escurecer_ate(d, 4.5)
    escura = lum(p) < 0.4                     # a capa na cor principal pede texto claro
    return {
        "tinta": tinta, "verde": verde, "menta": _mistura(d, "#FFFFFF", 0.35) if lum(d) < 0.5 else d,
        "cabec": _mistura(d, "#FFFFFF", 0.9), "painel": _mistura(p, "#FFFFFF", 0.95), "ftx": verde,
        "fundo_capa": p, "capa_txt": "#FFFFFF" if escura else "#111111",
        "capa_nm": _mistura(d, "#FFFFFF", 0.6) if escura else verde,
        "capa_ft": _mistura(p, "#FFFFFF", 0.55) if escura else _mistura(p, "#000000", 0.55),
        "capa_rg": _mistura(p, "#FFFFFF", 0.2) if escura else _mistura(p, "#000000", 0.18),
        "ink2": _mistura(tinta, "#FFFFFF", 0.22),
    }


def cores_proprias(m: dict) -> bool:
    return (m.get("cor_principal", "").upper() != PADRAO["cor_principal"]
            or m.get("cor_destaque", "").upper() != PADRAO["cor_destaque"])


def texto_claro(m: dict, tipo: str) -> bool:
    """Na capa com arte do fundo: texto claro ou escuro (automático pela área da arte onde o texto fica)."""
    if m.get("texto_cor") == "claro":
        return True
    if m.get("texto_cor") == "escuro":
        return False
    a = m.get(tipo) or {}
    return float((a.get("lum") or {}).get(m.get("texto_pos") or "esquerda", 0.5)) < 0.45


# ------------------------------------------------------------------ o que entra nos PDFs
def _data_uri(a: dict | None) -> str:
    return f"data:{a['mime']};base64,{a['b64']}" if a and a.get("b64") else ""


def font_faces(m: dict, familia: str = "MarcaFonte") -> str:
    out = []
    for k, peso in (("fonte_arq", 400), ("fonte_arq_negrito", 700)):
        a = m.get(k) if m.get("fonte") == "propria" else None
        if a:
            out.append(f'@font-face{{font-family:"{familia}";src:url(data:{a["mime"]};base64,{a["b64"]}) '
                       f'format("{a["fmt"]}");font-weight:{peso};font-display:block}}')
    if m.get("fonte") == "propria" and m.get("fonte_arq") and not m.get("fonte_arq_negrito"):
        a = m["fonte_arq"]                    # sem o negrito: o mesmo arquivo responde pelo 700 (o navegador engrossa)
        out.append(f'@font-face{{font-family:"{familia}";src:url(data:{a["mime"]};base64,{a["b64"]}) '
                   f'format("{a["fmt"]}");font-weight:700;font-synthesis:weight;font-display:block}}')
    return "\n".join(out)


def familia_css(m: dict, reserva: str) -> str:
    """font-family do corpo, ou "" quando fica a fonte padrão do relatório."""
    f = m.get("fonte") or "archivo"
    if f == "propria" and m.get("fonte_arq"):
        return f'"MarcaFonte", {reserva}'
    if f in FONTES and FONTES[f][1]:
        return f"{FONTES[f][1].rsplit(',', 1)[0]}, {reserva}"
    return ""


def logo_para_fundo(m: dict, fundo_escuro: bool) -> tuple[str, bool]:
    """(logo, precisa_de_placa): no fundo escuro usa a versão clara; sem ela, um logo escuro ganha uma placa branca."""
    if fundo_escuro and m.get("logo_claro"):
        return _data_uri(m["logo_claro"]), False
    lg = m.get("logo")
    if not lg:
        return "", False
    placa = fundo_escuro and lg.get("escuro") is not False      # SVG (sem leitura de cor) também ganha placa
    return _data_uri(lg), placa


def aplicar_analise(dados: dict, m: dict) -> dict:
    """Ajusta as páginas da Análise (deck_pdf.montar_dados) ao modelo: título, aviso e dados da marca para a página."""
    titulo = m.get("titulo_analise") or TITULO_PADRAO
    antigo = TITULO_PADRAO.upper()
    for s in dados.get("secoes", []):
        if s.get("topo") and s["topo"][0] == antigo:
            s["topo"] = [titulo.upper(), s["topo"][1]]
        if s.get("tipo") == "capa":
            s["titulo"] = titulo
            s["aviso"] = (m.get("aviso") or AVISO_PADRAO).upper()
    dados["titulo"] = dados.get("titulo", "").replace(TITULO_PADRAO, titulo)
    arte = bool(m.get("capa_analise"))                       # a arte do fundo já traz o logo: o app não põe outro
    clara = m.get("estilo_capa") == "clara" and not arte
    fundo_escuro = not clara and lum(m.get("cor_principal") or PADRAO["cor_principal"]) < 0.4
    logo_capa, placa = ("", False) if arte else logo_para_fundo(m, fundo_escuro)
    logo_pag, _ = logo_para_fundo(m, False)
    rodape = " · ".join(x for x in (m.get("nome"), m.get("aviso") or AVISO_PADRAO) if x)
    dados["marca"] = {"logo_capa": logo_capa, "placa": placa, "logo_pag": logo_pag, "rodape": rodape,
                      "arte": arte, "clara": clara, "pos": m.get("texto_pos") or "esquerda",
                      "so_nome": bool(m.get("so_nome")) and arte}
    ppt = m.get("ppt") or {}
    reserva = familia_css(m, '"ArchivoApp", Arial, sans-serif') or '"ArchivoApp", Arial, sans-serif'
    dados["marca"]["topo_titulo"] = titulo.upper()
    if ppt.get("capa"):
        dados["marca"]["ppt_capa"] = [{"campo": c["campo"], "css": estilo_campo(c, reserva), "modelo": c.get("modelo_texto", "")}
                                      for c in ppt.get("campos_capa") or []]
    if ppt.get("pagina"):
        dados["marca"]["ppt_pag"] = [{"campo": c["campo"], "css": estilo_campo(c, reserva) if c["campo"] != "area" else
                                      f"left:{c['x']:.1f}px;top:{c['y']:.1f}px;width:{c['w']:.1f}px;height:{c['h']:.1f}px;"}
                                     for c in ppt.get("campos_pagina") or []]
    return dados


def css_analise(m: dict) -> str:
    """CSS que entra no fim do <style> de templates/analise.html."""
    c = paleta(m)
    css = []
    if cores_proprias(m):
        css.append(":root{--tinta:%s;--verde:%s;--menta:%s;--cabec:%s;--painel:%s;--ftx:%s;--fundo-capa:%s;"
                   "--capa-tt:%s;--capa-nm:%s;--capa-ft:%s;--capa-rg:%s}"
                   % (c["tinta"], c["verde"], c["menta"], c["cabec"], c["painel"], c["ftx"], c["fundo_capa"],
                      c["capa_txt"], c["capa_nm"], c["capa_ft"], c["capa_rg"]))
    fam = familia_css(m, '"ArchivoApp", Arial, sans-serif')
    if fam:
        css.append("body{font-family:%s}" % fam)
    if m.get("capa_analise"):
        claro = texto_claro(m, "capa_analise")
        css.append('.capa.arte{background:#fff url("%s") center/cover no-repeat;'
                   "--capa-tt:%s;--capa-nm:%s;--capa-ft:%s;--capa-rg:%s}"
                   % (_data_uri(m["capa_analise"]), *(("#FFFFFF", "rgba(255,255,255,.88)", "rgba(255,255,255,.8)",
                                                        "rgba(255,255,255,.35)") if claro else
                                                       ("#111111", "#333333", "#444444", "rgba(0,0,0,.25)"))))
    ppt = m.get("ppt") or {}
    if ppt.get("capa"):
        css.append('.capa.ppt{background:#fff url("%s") center/100%% 100%% no-repeat}' % _data_uri(ppt["capa"]))
    if ppt.get("pagina"):
        css.append('.pg.ppt-pag{background:#fff url("%s") center/100%% 100%% no-repeat}' % _data_uri(ppt["pagina"]))
    return "\n".join([font_faces(m), *css])


def ctx_relatorio(m: dict, capa: str = "estudo", rodape: str = "") -> dict:
    """O que templates/report.html recebe do modelo (capa, rodapé, cores, fonte). capa: "estudo" ou "investidores"
    (relatório do pipeline e do processo de venda: a capa própria do PowerPoint, se houver). rodape: o texto do
    rodapé das páginas, quando o PowerPoint desenha as páginas em A4."""
    c = paleta(m)
    arte = bool(m.get("capa_relatorio"))
    escura = not arte and m.get("estilo_capa") != "clara"
    css = [font_faces(m)]
    if cores_proprias(m):
        css.append(":root{--ink:%s;--ink2:%s;--acc:%s}" % (c["tinta"], c["ink2"], c["verde"]))
    fam = familia_css(m, '"Manrope", "Segoe UI", Arial, sans-serif')
    if fam:
        css.append(":root{--sans:%s;--disp:%s}" % (fam, fam))
    if escura:
        css.append(".cover.escura{background:%s}.cover.escura::before{border-color:%s}"
                   ".cover.escura h1{color:%s}.cover.escura .eyebrow,.cover.escura .sub,.cover.escura .meta{color:%s}"
                   ".cover.escura .rule{background:%s}.cover.escura .conf{color:%s}"
                   % (c["fundo_capa"], c["capa_rg"], c["capa_txt"], c["capa_ft"], c["capa_nm"], c["capa_ft"]))
    if arte:
        claro = texto_claro(m, "capa_relatorio")
        t1, t2 = ("#FFFFFF", "rgba(255,255,255,.82)") if claro else ("#111111", "#3A3A3A")
        css.append('.cover.arte{background:#fff url("%s") center/cover no-repeat}.cover.arte::before{display:none}'
                   ".cover.arte h1{color:%s}.cover.arte .eyebrow,.cover.arte .sub,.cover.arte .meta,.cover.arte .conf{color:%s}"
                   ".cover.arte .rule{background:%s}" % (_data_uri(m["capa_relatorio"]), t1, t2, t1))
    logo, placa = ("", False) if arte else logo_para_fundo(m, escura and lum(m.get("cor_principal") or PADRAO["cor_principal"]) < 0.4)
    classes =" ".join(x for x in ("escura" if escura else "", "arte" if arte else "",
                                   f"pos-{m.get('texto_pos') or 'esquerda'}" if arte else "") if x)
    ppt_a4 = []
    ppt = m.get("ppt") or {}
    reserva = familia_css(m, _SANS) or _SANS
    inv = capa == "investidores" and ppt.get("a4_inv")
    if inv or ppt.get("a4"):                                  # capa A4 desenhada no PowerPoint
        css.append('.cover.ppt{background:#fff url("%s") center/100%% 100%% no-repeat;padding:0}.cover.ppt::before{display:none}'
                   % _data_uri(ppt["a4_inv"] if inv else ppt["a4"]))
        ppt_a4 = [{"campo": c["campo"], "css": estilo_campo(c, reserva), "modelo": c.get("modelo_texto", "")}
                  for c in ppt.get("campos_a4_inv" if inv else "campos_a4") or []]
        classes = "ppt"
    if ppt.get("pag_a4"):                                     # páginas em A4 desenhadas no PowerPoint
        css.append(css_pagina_a4(ppt, reserva, familia_css(m, _DISP) or _DISP, rodape))
    return {"css": "\n".join(x for x in css if x), "logo": logo, "placa": placa, "classes": classes,
            "nome": m.get("nome") or "", "aviso": m.get("aviso") or AVISO_PADRAO, "ppt_a4": ppt_a4}


_SANS = '"Manrope", "Segoe UI", Arial, sans-serif'
_DISP = "'Fraunces', Georgia, 'Times New Roman', serif"
A4_PX = (794, 1123)                                           # folha A4 em px do CSS (96 por polegada)
MARGENS_A4 = (75.6, 52.9, 90.7, 52.9)                         # 20 / 14 / 24 / 14 mm: as do templates/report.html


def _css_txt(s: str) -> str:
    """Texto dentro de content:"..." do CSS (sem fechar a string nem o <style>)."""
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(s or ""))
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\3c ")


def _bg(f: dict | None) -> str:
    if not f:
        return "transparent"
    if "grad" in f:
        return "linear-gradient(%.1fdeg,%s)" % (f["ang"], ",".join(f"{c} {p:.1f}%" for c, p in f["grad"]))
    return f["cor"]


def _cor_de(f: dict | None) -> str:
    """A cor de um preenchimento (a primeira do degradê)."""
    if not f:
        return ""
    return f["grad"][0][0] if "grad" in f else f["cor"]


def _txt(e: dict, reserva: str, bloco: bool = True) -> str:
    fonte = (f'"{e["fonte"]}", ' if e.get("fonte") else "") + reserva
    css = (f"font-family:{fonte};font-size:{e['tam']:.2f}px;color:{e['cor']};font-weight:{700 if e.get('negrito') else 400};"
           f"font-style:{'italic' if e.get('italico') else 'normal'};letter-spacing:{e.get('espaco') or 0:.2f}px;"
           f"text-transform:{'uppercase' if e.get('caixa_alta') else 'none'};")
    if bloco:
        css += f"text-align:{e.get('alinhar') or 'left'};"
    return css


def _pad(e: dict, minimo: float = 0) -> str:
    p = e.get("pad") or [0, 0, 0, 0]                          # esquerda, cima, direita, baixo
    return "padding:%.1fpx %.1fpx %.1fpx %.1fpx;" % (max(minimo, p[1]), max(minimo, p[2]), max(minimo, p[3]), max(minimo, p[0]))


def margens_a4(est: dict | None) -> tuple[float, float, float, float]:
    """(cima, direita, baixo, esquerda) em px: a área tracejada do PowerPoint, ou as margens padrão."""
    a = (est or {}).get("area")
    if not a:
        return MARGENS_A4
    W, H = A4_PX
    t, l = max(8.0, a["y"]), max(8.0, a["x"])
    r, b = max(8.0, W - a["x"] - a["w"]), max(8.0, H - a["y"] - a["h"])
    if W - l - r < 300 or H - t - b < 400:                    # área pequena demais para o texto: fica a padrão
        return MARGENS_A4
    return t, r, b, l


def css_pagina_a4(ppt: dict, corpo: str, titulo: str, rodape: str = "") -> str:
    """CSS das páginas dos relatórios em A4 desenhadas no PowerPoint: margens da área tracejada, o desenho como fundo
    de toda página (no @page, deslocado para cobrir a folha inteira), rodapé e número nas caixas de margem, e o estilo
    de cada elemento (títulos, faixa, tabela, citação, indicadores, barras)."""
    est = ppt.get("estilos_a4") or {}
    W, H = A4_PX
    T, R, B, L = margens_a4(est)
    pg = [f"margin:{T:.1f}px {R:.1f}px {B:.1f}px {L:.1f}px"]
    if ppt.get("pag_a4"):
        pg.append(f'background:url("{_data_uri(ppt["pag_a4"])}") {-L:.1f}px {-T:.1f}px/{W}px {H}px no-repeat')
    caixas = ["@bottom-left{content:none;border:0}", "@bottom-right{content:none;border:0}"]
    usadas = set()
    for campo in ("numero", "rodape"):
        e = est.get(campo)
        if not e or e.get("tam") is None:
            continue
        lado = "top" if e["y"] + e["h"] / 2 < H / 2 else "bottom"
        meio = e["x"] + e["w"] / 2
        col = "left" if meio < W / 3 else "right" if meio > 2 * W / 3 else "center"
        col = next((c for c in (col, "left", "center", "right") if (lado, c) not in usadas), col)   # 2 caixas no mesmo canto
        usadas.add((lado, col))
        if campo == "numero":
            a, _, b = (e.get("modelo_texto") or "{n}").partition("{n}")
            conteudo = f'"{_css_txt(a)}" counter(page) "{_css_txt(b)}"'
        else:
            conteudo = f'"{_css_txt(rodape)}"'
        p = e.get("pad") or [0, 0, 0, 0]
        topo = max(0.0, e["y"] + p[1] - (0 if lado == "top" else H - B))
        d = [f"content:{conteudo}", _txt(e, corpo, bloco=False), "vertical-align:top", f"padding-top:{topo:.1f}px",
             "white-space:nowrap", "overflow:hidden", "text-overflow:ellipsis", "border:0"]
        if col == "left":
            d += ["text-align:left", f"padding-left:{max(0.0, e['x'] + p[0] - L):.1f}px"]
        elif col == "right":
            d += ["text-align:right", f"padding-right:{max(0.0, (W - R) - (e['x'] + e['w']) + p[2]):.1f}px"]
        else:
            d.append("text-align:center")
        caixas.append("@%s-%s{%s}" % (lado, col, ";".join(x.rstrip(";") for x in d)))
    css = ["@page{%s;%s}" % (";".join(pg), "".join(caixas)),
           "@page :first{margin:0;background:none;%s}" % "".join(
               f"@{a}-{b}{{content:none;border:0}}" for a in ("top", "bottom") for b in ("left", "center", "right"))]
    t = est.get("texto")
    if t and t.get("tam") is not None:
        css.append(".content{%s}.content p{text-align:%s}" % (_txt(t, corpo, bloco=False), t.get("alinhar") or "justify"))
    li = est.get("lista")
    if li and li.get("tam") is not None:
        css.append(".content li{%s}" % _txt(li, corpo, bloco=False))
    e = est.get("h1")
    if e and e.get("tam") is not None:
        css.append(".content h1{%s}" % _txt(e, titulo))
    e = est.get("h2")
    if e and e.get("tam") is not None:
        raio = e.get("raio") or 0
        css.append(".content h2{%sbackground:%s;border-radius:%.1fpx;%s}" % (_txt(e, titulo), _bg(e.get("fundo")), raio,
                                                                           _pad(e, 2 if e.get("fundo") else 0)))
    e, barra = est.get("h3"), est.get("h3_barra")
    if e and e.get("tam") is not None:
        borda = "border-left:0;padding-left:0;"
        if barra and _cor_de(barra.get("fundo")):
            gap = min(40.0, max(2.0, e["x"] - (barra["x"] + barra["w"])))
            borda = "border-left:%.1fpx solid %s;padding-left:%.1fpx;" % (min(12.0, max(1.0, barra["w"])), _cor_de(barra["fundo"]), gap)
        css.append(".content h3{%s%s}" % (_txt(e, corpo), borda))
    e, barra = est.get("citacao"), est.get("citacao_barra")
    if e and e.get("tam") is not None:
        borda = "border-left:0;"
        if barra and _cor_de(barra.get("fundo")):
            borda = "border-left:%.1fpx solid %s;" % (min(12.0, max(1.0, barra["w"])), _cor_de(barra["fundo"]))
        css.append(".content blockquote{%sbackground:%s;%s%s}" % (_txt(e, corpo), _bg(e.get("fundo")), borda,
                                                                 _pad(e, 2 if e.get("fundo") else 0)))
    e = est.get("th")
    if e and e.get("tam") is not None:
        css.append("th{%sbackground:%s}" % (_txt(e, corpo), _bg(e.get("fundo"))))
    td, alt = est.get("td"), est.get("td_alt")
    if td and td.get("tam") is not None:
        css.append("td{%s}" % _txt(td, corpo, bloco=False))
    if td:
        css.append("tbody tr:nth-child(odd){background:%s}" % _bg(td.get("fundo")))
        ln = td.get("linha")
        if ln:
            css.append("td{border-bottom:%s}" % ("0" if not ln["w"] or not ln.get("cor") else "%.1fpx solid %s" % (min(4.0, ln["w"]), ln["cor"])))
    if alt:
        css.append("tbody tr:nth-child(even){background:%s}" % _bg(alt.get("fundo")))
    e = est.get("kpi")
    if e:
        ln = e.get("linha")
        borda = "border:%s;" % ("0" if not ln or not ln["w"] or not ln.get("cor") else "%.1fpx solid %s" % (min(4.0, ln["w"]), ln["cor"])) if ln else ""
        css.append(".r-kpi{background:%s;%sborder-radius:%.1fpx}" % (_bg(e.get("fundo")), borda, e.get("raio") or 0))
        if e.get("tam") is not None:
            css.append(".r-kpi-v{%s}" % _txt(e, titulo, bloco=False))
    e = est.get("kpi_rotulo")
    if e and e.get("tam") is not None:
        css.append(".r-kpi-r{%s}" % _txt(e, corpo, bloco=False))
    e = est.get("barra")
    if e and e.get("fundo"):
        css.append(".r-bar-f{background:%s;border-radius:%.1fpx}" % (_bg(e["fundo"]), e.get("raio") or 0))
    return "\n".join(css)


# ------------------------------------------------------------------ exemplo em PDF (botão "Ver exemplo")
def _analise_exemplo() -> dict:
    itens = lambda s: [f"{s} {i}: crescimento de 12% ao ano com contratos de 3 anos. [CIM, p. {i + 3}]" for i in range(1, 5)]
    return {
        "company_name": "Empresa Exemplo Ltda.", "date": _dt.date.today().strftime("%d/%m/%Y"),
        "verdict": "",                                        # a decisão é de uma pessoa: o exemplo sai "pendente"
        "business_description": "Empresa fictícia de serviços recorrentes para a indústria, usada só para mostrar o modelo.",
        "scorecard": {"recurring_revenue": {"answer": "Y"}, "leverage": {"answer": "N"}, "low_capex": {"answer": "Y"}},
        "slide2": {"key_considerations": itens("Consideração"), "questions": [f"Pergunta de exemplo {i}?" for i in range(1, 5)]},
        "slide3": {"bullets": itens("Ponto")},
        "pim": {"investment_thesis": itens("Tese")},
        "_meta": {"project": "Projeto Exemplo", "kind": "scorecard"},
    }


_MD_EXEMPLO = """# Visão geral do setor

Texto de exemplo para mostrar como ficam os títulos, o corpo e as tabelas no modelo do fundo.
Nenhum dado aqui é real.

## Tamanho do mercado

| Indicador | 2024 | 2025 |
|---|---:|---:|
| Receita do setor (R$ bi) | 12,4 | 13,9 |
| Empresas ativas | 8.120 | 8.430 |

### Principais tendências

- Consolidação de empresas regionais por grupos maiores.
- Contratos de serviço com prazo maior e reajuste anual.

> Destaque de exemplo, no estilo de citação do relatório.
"""


def _md_investidores() -> str:
    """Página de exemplo do relatório para investidores (números de exemplo, nenhum dado real)."""
    from .pipeline_report import _bars, _kpis, _table
    return "\n\n".join([
        "# Resumo do período",
        "Números de exemplo, só para mostrar o modelo. Nenhum dado aqui é real.",
        _kpis([("Empresas triadas", 42), ("Conversas iniciadas", 18), ("Propostas enviadas", 3)]),
        "## Funil de deals",
        _bars([("Triagem", 42, 42, "100% · 12 no período"), ("Conversa", 18, 42, "43% · 5 no período"),
               ("Proposta", 3, 42, "7% · 1 no período")]),
        "## Empresas em análise",
        _table(["Empresa", "Setor", "Etapa"], [["Empresa A", "Serviços industriais", "Due diligence"],
                                               ["Empresa B", "Educação", "Conversa"], ["Empresa C", "Saúde", "Triagem"]]),
        "> Próximo passo de exemplo: visita à Empresa A na segunda quinzena.",
    ])


def exemplo(d: dict) -> str:
    """PDF de exemplo com o modelo da tela (ainda sem salvar): capa e uma página da Análise, capa e uma página
    de estudo, capa e uma página do relatório para investidores. Fica fora do Histórico. Devolve o nome do arquivo."""
    from pypdf import PdfReader, PdfWriter
    from . import deck_pdf, report
    m = limpar(d)
    tmp = Path(tempfile.mkdtemp(prefix="mergedesk_modelo_"))
    try:
        dados = deck_pdf.montar_dados(_analise_exemplo())
        secs = dados["secoes"]
        capa = next(s for s in secs if s.get("tipo") == "capa")
        dados["secoes"] = [capa, secs[0], next(s for s in secs if s.get("titulo", "").startswith("1. Investment Thesis"))]
        aplicar_analise(dados, m)
        res = {}

        def analise():
            res["a"] = deck_pdf.renderizar(dados, tmp, "a", m=m)[0]

        def relatorio():
            hp = tmp / "r.html"
            hp.write_text(report.render_html("Setor de exemplo", _dt.date.today().strftime("%d/%m/%Y"), _MD_EXEMPLO,
                                             m=m), encoding="utf-8")
            res["r"] = (tmp / "r.pdf") if report._render_pdf(hp, tmp / "r.pdf") else None

        def investidores():
            hp = tmp / "i.html"
            hp.write_text(report.render_html("Pipeline de deals", _dt.date.today().strftime("%d/%m/%Y"), _md_investidores(),
                                             eyebrow="Relatório para investidores", subtitle="Período de exemplo",
                                             capa="investidores", m=m), encoding="utf-8")
            res["i"] = (tmp / "i.pdf") if report._render_pdf(hp, tmp / "i.pdf") else None

        ts = [threading.Thread(target=analise), threading.Thread(target=relatorio), threading.Thread(target=investidores)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        if not res.get("a") and not res.get("r") and not res.get("i"):
            raise ValueError("Não consegui gerar o PDF de exemplo (o Edge ou o Chrome não imprimiu). Tente de novo.")
        w = PdfWriter()
        for k in ("a", "r", "i"):
            if res.get(k):
                for i, pg in enumerate(PdfReader(str(res[k])).pages):
                    if k in ("r", "i") and i > 1:
                        break
                    w.add_page(pg)
        w.add_metadata({"/Title": "Exemplo do modelo dos relatórios", "/Author": m.get("nome") or "MergeDesk",
                        "/Creator": "MergeDesk", "/Producer": "MergeDesk"})
        EXEMPLOS.mkdir(parents=True, exist_ok=True)
        for velho in sorted(EXEMPLOS.glob(EXEMPLO_PREFIX + "*.pdf"))[:-2]:
            velho.unlink(missing_ok=True)                     # guarda só os mais recentes
        nome = f"{EXEMPLO_PREFIX}{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        with open(EXEMPLOS / nome, "wb") as fh:
            w.write(fh)
        return nome
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def arquivo_exemplo(nome: str) -> Path | None:
    safe = Path(str(nome or "")).name
    p = EXEMPLOS / safe
    return p if safe.startswith(EXEMPLO_PREFIX) and safe.endswith(".pdf") and p.is_file() else None
