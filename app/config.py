"""Paths and persisted configuration.

Code + template live in the app folder (can sit on OneDrive). User data - the
API key, uploads and generated decks - lives under %LOCALAPPDATA% so secrets and
thousands of output files never get synced to the cloud.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import rede as _rede

_rede.instalar()          # conexões testam os endereços do servidor em paralelo (rede com parte dos endereços bloqueada)

if getattr(sys, "frozen", False):                          # running as a .exe
    APP_ROOT = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_ROOT))  # bundled data files
else:
    APP_ROOT = Path(__file__).resolve().parent.parent      # project root
    RESOURCE_DIR = APP_ROOT
ASSETS_DIR = RESOURCE_DIR / "assets"
TEMPLATE_PATH = ASSETS_DIR / "PIM_Template.pptx"

# user data dir (off OneDrive)
_local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
PASTA_APP = "MergeDesk"            # %LOCALAPPDATA%\MergeDesk\data
_PASTA_VELHA = "BatisAnalyser"     # nome até a 1.9.41: o cliente não pode ver esta pasta


def _trocar_caminhos_salvos(cfg_path: Path, velha: Path, nova: Path) -> None:
    """Caminhos salvos no config.json que apontavam para dentro da pasta antiga passam a apontar para a nova."""
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        v0 = str(velha).lower()
        mudou = False
        for k, v in list(cfg.items()):
            if isinstance(v, str) and (v.lower() == v0 or v.lower().startswith(v0 + os.sep)):
                cfg[k] = str(nova) + v[len(v0):]
                mudou = True
        if mudou:
            cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def pasta_de_dados(local: Path, migrar: bool, tentativas: int = 20) -> Path:
    """Pasta de dados do app: <local>\\MergeDesk\\data. Até a 1.9.41 era <local>\\BatisAnalyser\\data.

    Com migrar=True (o .exe instalado), a pasta antiga é renomeada para a nova. No mesmo disco, renomear é
    instantâneo e não copia nada. Depois disso, a pasta BatisAnalyser vazia é apagada. Se um arquivo estiver
    preso (por exemplo, a versão antiga ainda fechando depois da atualização), insiste por uns segundos. Se não
    conseguir, usa a pasta antiga desta vez e tenta de novo na próxima abertura: nada some.

    Com migrar=False (código-fonte, testes), não mexe em nada: usa a nova se existir, senão a antiga."""
    nova = local / PASTA_APP / "data"
    velha = local / _PASTA_VELHA / "data"
    if velha.is_dir() and not nova.exists():
        if not migrar:
            return velha
        for i in range(tentativas):
            try:
                nova.parent.mkdir(parents=True, exist_ok=True)
                os.rename(velha, nova)
                break
            except OSError:
                if i + 1 < tentativas:
                    time.sleep(0.25)
        else:
            return velha
        _trocar_caminhos_salvos(nova / "config.json", velha, nova)
    if migrar:
        try:
            velha.parent.rmdir()               # só apaga se estiver vazia
        except OSError:
            pass
    return nova


DATA_DIR = (Path(os.environ["BATIS_DATA_DIR"]) if os.environ.get("BATIS_DATA_DIR")
            else pasta_de_dados(Path(_local), migrar=bool(getattr(sys, "frozen", False))))
UPLOADS_DIR = DATA_DIR / "uploads"
OUTPUTS_DIR = DATA_DIR / "outputs"
CONFIG_PATH = DATA_DIR / "config.json"

DEFAULTS = {
    "analyst_initials": "PA",
    "user_name": "",          # nome de quem usa este PC: autor das análises no Histórico da equipe
    "fund_name": "",          # nome do fundo na capa do relatório do pipeline
    "boutique_nome": "",      # sell-side: nome da boutique/assessoria na capa dos relatórios ao cliente e do Diagnóstico
    "fee_padrao": "",         # sell-side: success fee (%) que entra nos mandatos novos
    "retainer_padrao": "",    # sell-side: retainer mensal (R$) que entra nos mandatos novos
    "ev_multiple": 5.0,
    "broker_followup_dias": 90,     # Brokers: dias sem contato até a boutique voltar para a fila "Recontatar"
    "broker_meta_semana": 10,       # Brokers: meta de boutiques contatadas por semana (a equipe toda)
    "broker_aviso_windows": True,   # Brokers: aviso do Windows ao abrir o app (fila e meta da semana)
    "broker_aviso_dia": "",         # Brokers: último dia em que o aviso apareceu (um por dia)
    "ui_theme": "light",      # "light" | "dark" (modo noturno, botão no canto superior direito)       # múltiplo EV/EBITDA usado como base de valuation (Scorecard, Início, pipeline)
    "mode": "pro",           # "pro" (free, Claude Code engine) | "api" (paid, fast)
    "engine_path": "",        # optional override for claude.exe (pro mode)
    "team_dir": "",           # shared folder (OneDrive/network) = team-wide history
    "onboarding_done": False, # assistente de primeira execução já concluído/pulado
    "license_key": "",        # chave de licença p/ baixar atualizações do servidor
    "update_url": "",         # endereço do servidor de atualização (vazio = padrão embutido)
    "screening_base": "",     # override do parquet da RFB (default: team_dir/rfb_base.parquet)
    # API mode (fast, Opus, hard token cap):
    "anthropic_api_key": "",
    "model": "claude-opus-5-5",
    "model_rev": 1,           # 1 = já passou pela troca Opus 4.x -> 5.5 (ver load_config)
    "effort": "medium",       # low|medium|high - medium foi o validado no Opus 5.5 (out/2026)
    "web_search_max_uses": 4, # hard cap so a run can't search endlessly
    "max_tokens": 24000,      # hard cap on output so a run can't blow up
    # busca externa (grátis c/ chave própria) p/ enriquecer as análises:
    "search_provider": "",    # "" (só o motor) | "brave" | "serpapi"
    "search_api_key": "",
    # Portal da Transparência (CGU) — chave grátis (gov.br) p/ o Raio-X Jurídico:
    # sanções (CEIS/CNEP), PEP dos sócios e contratos públicos por CNPJ.
    "transparencia_api_key": "",
    # Tese do fundo (Config › Tese do fundo): limites, deal-breakers (alerta) e régua do Scorecard; ver app/tese.py
    "tese": None,
    # Várias teses com nome (ex.: Tese de SaaS): [{"id", "tese"}] e o id da que está em uso; a em uso fica em "tese"
    "teses": [],
    "tese_ativa": "",
    # Para que lado o app trabalha (Config › Como você usa): "compra" (buy-side), "venda" (sell-side) ou "ambos".
    # Muda as etapas do pipeline, o painel inicial e os textos das ferramentas.
    "lado": "compra",
}


def lado() -> str:
    v = str(load_config().get("lado") or "compra")
    return v if v in ("compra", "venda", "ambos") else "compra"


def ensure_dirs() -> None:
    for d in (DATA_DIR, UPLOADS_DIR, OUTPUTS_DIR):
        d.mkdir(parents=True, exist_ok=True)


# Busca de contatos com Hunter/Apollo pela chave do cliente: saiu em 05/12/2026 (a 1.9.40 chegou a pedir a chave).
# Quem colou uma chave fica sem ela no arquivo na primeira leitura.
_OBSOLETAS = ("hunter_api_key", "apollo_api_key", "contatos_servicos", "contatos_verificar")


def load_config() -> dict:
    ensure_dirs()
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if any(k in saved for k in _OBSOLETAS):
                saved = {k: v for k, v in saved.items() if k not in _OBSOLETAS}
                CONFIG_PATH.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
            cfg.update(saved)
            # out/2026: Opus 5.5 custou 28% menos que o 4.8 com o mesmo veredito no teste. Troca uma
            # única vez quem estava num Opus 4.x; quem escolher outro modelo depois não é trocado de novo.
            if int(saved.get("model_rev") or 0) < 1:
                if str(saved.get("model") or "").startswith("claude-opus-4-"):
                    cfg["model"] = "claude-opus-5-5"
                cfg["model_rev"] = 1
                CONFIG_PATH.write_text(json.dumps({**saved, "model": cfg["model"], "model_rev": 1},
                                                  indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    # env var wins if set (handy for shared/server deploys)
    if os.environ.get("ANTHROPIC_API_KEY"):
        cfg["anthropic_api_key"] = os.environ["ANTHROPIC_API_KEY"]
    return cfg


def save_config(updates: dict) -> dict:
    cfg = load_config()
    for k in DEFAULTS:
        if k in updates and updates[k] is not None:
            cfg[k] = updates[k]
    ensure_dirs()
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False),
                           encoding="utf-8")
    return cfg


def ev_multiple() -> float:
    """Múltiplo EV/EBITDA da tese que vale agora (Config › Tese do fundo; cada tese tem o seu). Padrão: 5x.
    Numa análise com outra tese, é o daquela tese (tese.usando). O config["ev_multiple"] antigo (um só para o fundo)
    só serve para as teses salvas antes de dez/2026 herdarem o valor."""
    from . import tese
    return min(30.0, max(1.0, tese.multiplo()))


def fmt_multiple(m: float | None = None) -> str:
    """5.0 -> '5x' · 6.5 -> '6,5x'."""
    m = ev_multiple() if m is None else float(m)
    return f"{m:.1f}".rstrip("0").rstrip(".").replace(".", ",") + "x"


def user_name() -> str:
    """Nome de quem usa este computador (Configurações › Equipe), já limpo."""
    return " ".join(str(load_config().get("user_name") or "").split())[:60]


def analyst_initials() -> str:
    """Iniciais de quem fez a análise, tiradas do nome em Config › Equipe ("Augusto Silva" -> "AS").
    O campo "Iniciais do analista" saiu da tela em dez/2026; sem nome, ficam as iniciais salvas antes
    (menos o "PA" de exemplo que vinha de fábrica)."""
    partes = [p for p in re.split(r"[\s.\-]+", user_name())
              if p and p.lower() not in ("de", "da", "do", "das", "dos", "e", "di", "du", "van", "von")]
    letras = [p[0].upper() for p in partes if p[0].isalpha()]
    if letras:
        return letras[0] + (letras[-1] if len(letras) > 1 else "")
    ini = " ".join(str(load_config().get("analyst_initials") or "").split())[:6]
    return "" if ini == "PA" else ini


EQUIPE_ONEDRIVE = "MergeDesk-Equipe"            # pasta que o app cria sozinho no OneDrive
_EQUIPE_VELHA = "BatisAnalyser-Equipe"          # nome até a 1.9.41


def _pasta_equipe_nova(velha: Path) -> Path:
    """A pasta da equipe com o nome antigo (BatisAnalyser-Equipe) vira MergeDesk-Equipe, no mesmo lugar.
    Renomeia se só a antiga existe; se o arquivo estiver preso ou as duas existirem, segue com a que existe."""
    nova = velha.with_name(EQUIPE_ONEDRIVE)
    if nova.exists():
        return nova
    if not velha.exists():
        return nova
    if getattr(sys, "frozen", False):          # só o app instalado renomeia (código-fonte e testes não mexem)
        try:
            os.rename(velha, nova)
            return nova
        except OSError:
            pass
    return velha


def team_dir() -> Path | None:
    """Optional shared folder (OneDrive/network) that makes the history team-wide."""
    p = (load_config().get("team_dir") or "").strip()
    if not p:
        return None
    td = Path(p)
    if td.name.lower() == _EQUIPE_VELHA.lower():
        novo = _pasta_equipe_nova(td)
        if novo != td and novo.exists():
            save_config({"team_dir": str(novo)})
        return novo if novo.exists() else td
    return td


def output_dirs() -> list[Path]:
    """Where to look for generated reports: this PC, plus the team folder if set."""
    dirs = [OUTPUTS_DIR]
    cloud = DATA_DIR / "equipe" / "nuvem"            # relatórios dos colegas (equipe na nuvem, já decifrados)
    if cloud.is_dir():
        dirs.append(cloud)
    td = team_dir()
    try:
        if td and td.exists() and td.resolve() != OUTPUTS_DIR.resolve():
            dirs.append(td)
    except Exception:
        pass
    return dirs


def mirror_outputs(base: str, stamp: str) -> None:
    """Copy a finished report (all <base>_<stamp>.* files) to the team folder,
    so colleagues see it in their history. Best-effort; never raises."""
    td = team_dir()
    if not td:
        try:                                          # sem pasta da empresa: equipe na nuvem (criptografada)
            from .team_cloud import enqueue
            enqueue(base, stamp)
        except Exception:
            pass
        return
    try:
        td.mkdir(parents=True, exist_ok=True)
        for f in OUTPUTS_DIR.glob(f"{base}_{stamp}.*"):
            shutil.copy2(f, td / f.name)
        from .team_cloud import publish_name_to_folder
        publish_name_to_folder()                      # nome de quem usa este PC (Histórico dos colegas)
    except Exception:
        pass


def default_shared_dir() -> Path:
    """Pasta compartilhada da equipe. Usa a configurada; senão cria/usa automaticamente
    uma pasta 'MergeDesk-Equipe' no OneDrive do usuário (sem ele precisar escolher).
    Quem tinha a 'BatisAnalyser-Equipe' (até a 1.9.41) tem a pasta renomeada."""
    td = team_dir()
    if td:
        return td
    one = os.environ.get("OneDrive") or os.environ.get("OneDriveCommercial")
    if not one:
        h = Path.home() / "OneDrive"
        one = str(h) if h.exists() else None
    base = _pasta_equipe_nova(Path(one) / _EQUIPE_VELHA) if one else DATA_DIR
    try:
        base.mkdir(parents=True, exist_ok=True)
    except Exception:
        base = DATA_DIR
    return base


def _find_rfb_base(folder: Path) -> Path | None:
    """Acha o parquet da RFB mais recente na pasta (rfb_base*.parquet). Ignora lixo:
    diretórios/reparse-points e arquivos < 1MB (ex.: o 'rfb_base.parquet' de 1 byte que
    sobra de uma gravação falha do DuckDB no OneDrive). is_file()/stat lêem só metadados —
    NÃO hidratam arquivos 'somente na nuvem' do OneDrive."""
    try:
        cands = [p for p in folder.glob("rfb_base*.parquet")
                 if p.is_file() and p.stat().st_size > 1_000_000]
    except Exception:
        return None
    return max(cands, key=lambda p: p.stat().st_mtime) if cands else None


def screening_base_path() -> Path:
    """Parquet da RFB para o screening. Ordem de resolução:
    1) override 'screening_base' do config (se o arquivo existir);
    2) o rfb_base*.parquet mais recente na pasta compartilhada — ZERO config p/ a equipe,
       e o rebuild do mês seguinte (rfb_base_AAAAMM.parquet) é adotado automaticamente;
    3) fallback: <pasta compartilhada>/rfb_base.parquet."""
    p = (load_config().get("screening_base") or "").strip()
    if p and Path(p).is_file():
        return Path(p)
    shared = default_shared_dir()
    found = _find_rfb_base(shared)
    if found:
        return found
    # 4) base enxuta baixada do servidor do MergeDesk (clientes)
    try:
        from .rfb_download import local_info
        loc = local_info()
        if loc:
            return Path(loc["path"])
    except Exception:
        pass
    return shared / "rfb_base.parquet"


def has_api_key() -> bool:
    return bool(load_config().get("anthropic_api_key"))


def masked_key() -> str:
    key = load_config().get("anthropic_api_key", "")
    if not key:
        return ""
    return f"{key[:7]}…{key[-4:]}" if len(key) > 14 else "••••"
