"""Motor de IA do MergeDesk (IA incluída na mensalidade).

Todas as chamadas de IA passam pelo servidor do MergeDesk (api.mergedesk.com.br/v1/ai). O app
nunca tem a chave do provedor:
- cada tarefa (análise, estudo setorial, Raio-X…) abre uma SESSÃO no servidor (/v1/ai/start) com a
  licença e o computador; o servidor confere a cota do mês e devolve um token que só vale para ela;
- as chamadas usam esse token (o servidor escolhe o modelo e limita tokens e buscas);
- a análise conta já no início; no fim a sessão é encerrada (/v1/ai/end) e só é devolvida se a IA
  nunca respondeu e nenhum pedido estava em andamento (erro sem custo). Cancelar não devolve.

`session(kind)` é usado pelo gerenciador de tarefas (jobs); as funções pegam a sessão da thread com
`current()`. `engine_run()` tem o mesmo formato do motor antigo (Claude Code local), então as
funções de pesquisa trocaram só a chamada.
"""
from __future__ import annotations

import contextlib
import os
import threading
import time

from . import config
from . import license as _lic

GATEWAY_PATH = "/v1/ai"
KINDS = {"analise", "setor", "raiox", "transacoes", "pedeals", "enrich", "qa", "receita", "nicho", "contato",
         "pebase"}   # pebase: montagem da Base de Investidas PE pelo MergeDesk (scripts/base_investidas.py)
MODEL = "sfa-auto"            # o servidor troca pelo modelo da vez
MODEL_FALLBACK = "sfa-fallback"   # modelo reserva (quando o principal recusa o material)

WEB_TOOLS = [{"type": "web_search_20260209", "name": "web_search"},
             {"type": "web_fetch_20260209", "name": "web_fetch"}]
WEB_TOOLS_BASIC = [{"type": "web_search_20250305", "name": "web_search"},
                   {"type": "web_fetch_20250910", "name": "web_fetch"}]
WRITE_TOOL = {
    "name": "Write",
    "description": "Entrega o arquivo de resultado pedido. Use UMA única vez, com o conteúdo completo do arquivo.",
    "input_schema": {"type": "object", "properties": {
        "file_path": {"type": "string", "description": "Nome do arquivo pedido (ex.: raiox.json)"},
        "content": {"type": "string", "description": "Conteúdo completo do arquivo"}},
        "required": ["file_path", "content"]},
}
SYSTEM = ("Você é o motor de pesquisa do MergeDesk, um app de análise de empresas para search funds e "
          "investidores no Brasil. Pesquise com web_search e web_fetch quando o pedido mandar, cite as "
          "fontes e não invente dados. Entregue o resultado chamando a ferramenta Write uma única vez, "
          "com o conteúdo completo do arquivo pedido. Escreva em português do Brasil.")

_TL = threading.local()


class AIError(RuntimeError):
    """Erro com mensagem pronta para o usuário (cota esgotada, IA em manutenção, sem internet…)."""

    def __init__(self, msg: str, code: str = "", detail: str = ""):
        super().__init__(msg)
        self.code = code
        self.detail = detail      # detalhe técnico do servidor (não é mostrado ao cliente)


def gateway_url() -> str:
    return _lic.server_url() + GATEWAY_PATH


def _ids() -> tuple[str, str]:
    st = _lic._load()
    key = _lic.norm_key(st.get("key") or _lic._key_from_cfg())
    return key, _lic.machine_id()


# ------------------------------------------------------------------ cota
_QUOTA = {"t": 0.0, "v": None}


def quota(force: bool = False) -> dict | None:
    """Análises usadas/limite do mês (cache de 60 s). None se não houver licença ou internet."""
    now = time.time()
    if not force and _QUOTA["v"] is not None and now - _QUOTA["t"] < 60:
        return _QUOTA["v"]
    key, machine = _ids()
    if not key or not _lic.enforced():
        return None
    try:
        code, d = _lic._post("/v1/ai/quota", {"key": key, "machine": machine}, timeout=8)
    except Exception:
        return _QUOTA["v"]
    if code == 200 and "limit" in d:
        _QUOTA.update(t=now, v=d)
        return d
    return _QUOTA["v"]


def _remember_quota(d: dict) -> None:
    if isinstance(d, dict) and "limit" in d:
        _QUOTA.update(t=time.time(), v={k: d.get(k) for k in ("used", "limit", "base", "extra", "period", "tier",
                                                                "today", "daily", "weights", "override")})


def check(kind: str) -> str | None:
    """Conferência rápida antes de enfileirar: devolve a mensagem de bloqueio ou None (sem internet = deixa seguir)."""
    q = quota()
    if not q:
        return None
    w = (q.get("weights") or {}).get(kind)
    w = 1 if w is None else int(w)                   # peso 0 (tarefa que não conta) não depende da cota
    if q.get("used", 0) + w > q.get("limit", 0):
        if q.get("tier") == "trial":
            return "Você usou as análises do teste grátis. Assine o MergeDesk para continuar."
        return (f"As análises do seu plano neste mês acabaram ({q.get('used')} de {q.get('limit')}). "
                "Compre um pacote extra ou aguarde a virada do mês.")
    if q.get("daily") and q.get("today", 0) + w > q["daily"]:
        return f"Limite diário de análises atingido ({q['daily']} por dia). Ele renova amanhã."
    return None


# ------------------------------------------------------------------ uma análise por vez em cada computador
MSG_OCUPADA = "Já existe uma análise rodando neste computador{}. Aguarde ela terminar para iniciar outra."
NOMES = {"setor": "Estudo Setorial", "raiox": "Raio-X Jurídico", "transacoes": "Transações",
         "pedeals": "Investidas PE", "enrich": "Enriquecimento", "qa": "Q&A", "receita": "Faturamento com IA",
         "nicho": "Busca de peers com IA", "contato": "Enriquecer contato"}


def _msg_ocupada(tipo: str = "") -> str:
    nome = NOMES.get(tipo, "")
    return MSG_OCUPADA.format(f" ({nome})" if nome else "")


class _TravaDoComputador:
    """Vale para toda tarefa que usa a IA, mesmo com o app aberto duas vezes. A trava é do sistema operacional,
    sobre um arquivo: se o app fechar ou travar, ela se solta sozinha, então nunca prende o cliente."""

    def __init__(self):
        self._mx = threading.Lock()
        self._fh = None
        self._tipo = ""

    @staticmethod
    def _travar_arquivo():
        """O arquivo travado; None se outro processo está com ele; False se não deu para usar o arquivo."""
        try:
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            fh = open(config.DATA_DIR / "ia_em_uso.lock", "a+b")
        except OSError:
            return False                               # problema de disco não pode impedir o cliente de trabalhar
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            fh.close()
            return None

    @staticmethod
    def _soltar_arquivo(fh) -> None:
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        fh.close()

    def ocupada(self) -> str:
        """A mensagem para o usuário se já há uma análise rodando; vazio se está livre."""
        with self._mx:
            if self._tipo:
                return _msg_ocupada(self._tipo)
            fh = self._travar_arquivo()
            if fh is None:
                return _msg_ocupada()
            if fh:
                self._soltar_arquivo(fh)
            return ""

    def entrar(self, kind: str) -> None:
        with self._mx:
            if self._tipo:
                raise AIError(_msg_ocupada(self._tipo), "analise_em_andamento")
            fh = self._travar_arquivo()
            if fh is None:
                raise AIError(_msg_ocupada(), "analise_em_andamento")
            self._fh, self._tipo = fh, kind

    def sair(self) -> None:
        with self._mx:
            if self._fh:
                self._soltar_arquivo(self._fh)
            self._fh, self._tipo = None, ""


_TRAVA = _TravaDoComputador()


def ocupada() -> str:
    return _TRAVA.ocupada()


# ------------------------------------------------------------------ sessão
class Session:
    def __init__(self, kind: str, sample: bool = False):
        if kind not in KINDS:
            raise ValueError(f"tipo de análise desconhecido: {kind}")
        key, machine = _ids()
        if not key:
            raise AIError(_lic.MSG_NO_KEY, "sem_licenca")
        try:
            # livre: este computador está com a trava, então uma sessão aberta no servidor sobrou de um fechamento abrupto
            code, d = _lic._post("/v1/ai/start", {"key": key, "machine": machine, "kind": kind, "sample": bool(sample),
                                                  "livre": True}, timeout=15)
        except Exception:
            raise AIError("Sem conexão com o servidor do MergeDesk. Verifique a internet e tente de novo.", "offline")
        if code != 200 or not d.get("token"):
            raise AIError(d.get("error") or f"Não foi possível iniciar a análise (erro {code}).", d.get("code", ""))
        _remember_quota(d)
        self.kind, self.token, self.key = kind, d["token"], key
        self.profile = d.get("profile") or {}
        self.ended = False
        from anthropic import Anthropic
        self.client = Anthropic(api_key=self.token, base_url=gateway_url(), timeout=1200.0, max_retries=2)

    @property
    def effort(self) -> str:
        return self.profile.get("effort") or "medium"

    @property
    def max_tokens(self) -> int:
        return int(self.profile.get("max_tokens") or 64000)

    @property
    def web_max(self) -> int:
        return int(self.profile.get("web_max") or 8)

    def end(self, ok: bool) -> None:
        if self.ended:
            return
        self.ended = True
        try:
            code, d = _lic._post("/v1/ai/end", {"token": self.token, "ok": bool(ok)}, timeout=15)
        except Exception:
            return
        if code == 200:
            _remember_quota(d)
            if d.get("license_token"):                 # teste grátis: atualiza as análises restantes
                try:
                    _lic._accept(d["license_token"], self.key)
                except Exception:
                    pass


@contextlib.contextmanager
def session(kind: str, sample: bool = False):
    """Abre a sessão de IA da tarefa (na thread atual) e encerra no fim: concluída ou falha. Uma por vez no computador."""
    _TRAVA.entrar(kind)
    try:
        s = Session(kind, sample=sample)
        _TL.s = s
        ok = False
        try:
            yield s
            ok = True
        finally:
            _TL.s = None
            s.end(ok)
    finally:
        _TRAVA.sair()


def current() -> Session:
    s = getattr(_TL, "s", None)
    if s is None:
        raise AIError("Sessão de IA não iniciada para esta tarefa.", "sem_sessao")
    return s


# ------------------------------------------------------------------ chamadas
def friendly(e: Exception) -> str:
    """Mensagem para o usuário a partir de um erro do SDK (o servidor já manda em português)."""
    msg = ""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        msg = ((body.get("error") or {}).get("message") or "")
    if not msg:
        raw = str(e)
        low = raw.lower()
        if "connection" in low or "timed out" in low:
            return "Sem conexão com o servidor do MergeDesk (ou ela caiu no meio da análise). Tente de novo."
        msg = "A IA do MergeDesk não conseguiu concluir agora. Tente de novo em alguns minutos."
    return msg


def stream(s: Session, *, system, tools, messages, prog=None, searches=None, model: str = MODEL,
           max_tokens: int | None = None, effort: str | None = None, deadline: float | None = None):
    """Uma chamada em streaming pelo servidor. Conta as buscas (progresso) e respeita o cancelamento."""
    from anthropic import APIStatusError, APIConnectionError
    from .claude_cli import is_canceled, CanceledError
    kw = dict(model=model, max_tokens=max_tokens or s.max_tokens, system=system, tools=tools,
              messages=messages, output_config={"effort": effort or s.effort})
    try:
        with s.client.messages.stream(**kw) as st:
            for ev in st:
                if is_canceled():
                    raise CanceledError("Análise cancelada.")
                if deadline and time.time() > deadline:
                    raise AIError("A pesquisa passou do tempo limite e foi interrompida. Tente de novo.", "timeout")
                if getattr(ev, "type", None) == "content_block_start":
                    blk = getattr(ev, "content_block", None)
                    if getattr(blk, "type", None) == "server_tool_use" and searches is not None:
                        searches["n"] += 1
                        if prog is not None:
                            q = (getattr(blk, "input", None) or {}).get("query", "") if isinstance(getattr(blk, "input", None), dict) else ""
                            pct = min(24 + searches["n"] * 5, 72)
                            prog.stage("Pesquisando…", pct, min(pct + 5, 76), (q or "")[:80])
            return st.get_final_message()
    except (CanceledError, AIError):
        raise
    except APIStatusError as e:
        body = getattr(e, "body", None)
        detail = ((body.get("error") or {}).get("detail") or "") if isinstance(body, dict) else ""
        raise AIError(friendly(e), getattr(e, "status_code", "") and str(e.status_code), detail)
    except APIConnectionError as e:
        raise AIError(friendly(e), "offline")


def _text(msg) -> str:
    return "\n".join(getattr(b, "text", "") for b in (msg.content or []) if getattr(b, "type", None) == "text").strip()


def _write_input(msg):
    for b in msg.content or []:
        if getattr(b, "type", None) == "tool_use" and getattr(b, "name", "") == "Write":
            return b
    return None


def _adapt(prompt: str) -> str:
    """Prompts escritos para o motor antigo citam as ferramentas dele; aqui elas se chamam web_search/web_fetch."""
    return (prompt.replace("WebSearch/WebFetch", "web_search/web_fetch")
                  .replace("WebSearch e WebFetch", "web_search e web_fetch")
                  .replace("WebSearch", "web_search").replace("WebFetch", "web_fetch"))


def engine_run(workdir: str, prompt: str, out_filename: str, prog, *, timeout: int = 1800,
               write_label: str = "Escrevendo…", effort: str | None = None):
    """Mesmo contrato do motor antigo: (texto_do_arquivo | None, último_texto, nº_de_buscas).

    Pesquisa na web pelo servidor do MergeDesk e devolve o arquivo que o prompt pede para salvar
    (a ferramenta Write). Também grava o arquivo em `workdir`, como o motor antigo fazia."""
    from pathlib import Path
    from . import claude_cli
    s = current()
    t0 = time.time()
    deadline = t0 + timeout
    searches = {"n": 0}
    tools = WEB_TOOLS + [WRITE_TOOL]
    messages = [{"role": "user", "content": _adapt(prompt)}]
    model, asked, refused, last_text = MODEL, False, False, ""
    prog.stage("Iniciando a pesquisa…", 4, 10)
    for _step in range(12):
        try:
            msg = stream(s, system=SYSTEM, tools=tools, messages=messages, prog=prog, searches=searches,
                         model=model, effort=effort, deadline=deadline)
        except AIError as e:
            # versão nova das ferramentas de busca indisponível: tenta a básica (uma vez)
            if tools[0]["type"] == WEB_TOOLS[0]["type"] and str(e.code) == "400" and "tool" in (e.detail + str(e)).lower():
                tools = WEB_TOOLS_BASIC + [WRITE_TOOL]
                continue
            raise
        last_text = _text(msg) or last_text
        w = _write_input(msg)
        if w is not None:
            content = (w.input or {}).get("content") or ""
            prog.stage(write_label, 90, 95)
            try:
                Path(workdir).mkdir(parents=True, exist_ok=True)
                (Path(workdir) / out_filename).write_text(content, encoding="utf-8")
            except Exception:
                pass
            _last_run(claude_cli, t0, searches["n"])
            return content, last_text, searches["n"]
        stop = getattr(msg, "stop_reason", None)
        if stop == "refusal" and not refused:
            refused, model = True, MODEL_FALLBACK            # recomeça no modelo reserva
            messages = [{"role": "user", "content": _adapt(prompt)}]
            searches["n"] = 0
            prog.note("Refazendo a pesquisa…")
            continue
        if stop == "refusal":
            raise AIError("A IA recusou processar este pedido. Tente reformular ou fale com o suporte.", "recusa")
        messages.append({"role": "assistant", "content": msg.content})
        if stop == "pause_turn":                             # pesquisa longa: o servidor pede para continuar
            continue
        if stop == "max_tokens":
            break
        if asked:
            break
        asked = True
        messages.append({"role": "user", "content": f"Agora chame a ferramenta Write com o arquivo '{out_filename}' completo."})
    _last_run(claude_cli, t0, searches["n"])
    return None, last_text, searches["n"]


def _last_run(claude_cli, t0: float, searches: int) -> None:
    """report.py lê o resumo da última execução daqui (tempo, buscas). Sem custo: a IA é do plano."""
    claude_cli.LAST_RUN.clear()
    claude_cli.LAST_RUN.update({"cost_usd": None, "input_tokens": None, "output_tokens": None, "tokens": None,
                                "duration_s": round(time.time() - t0), "searches": searches})
