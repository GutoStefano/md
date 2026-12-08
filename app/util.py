"""Small shared helpers (kept dependency-free so the connector .exe stays lean)."""
import re
import threading


def sanitize_company(name: str) -> str:
    """Filesystem-safe company name for output filenames."""
    name = re.sub(r"[^0-9A-Za-zÀ-ÿ _-]", "", (name or "").strip())
    name = re.sub(r"\s+", "_", name)
    return name[:60] or "Empresa"


_BAD_NAME = ("informação insuficiente", "informacao insuficiente", "não informado",
             "nao informado", "nome real", "não identificad", "nao identificad",
             "desconhecid", "n/a", "não consta", "nao consta")


def clean_company_name(name: str, project: str = "") -> str:
    """Resolve a sensible company name. If the model couldn't find the real name
    (placeholder / long paragraph), fall back to the project codename."""
    n = (name or "").strip()
    bad = (not n) or len(n) > 70 or any(w in n.lower() for w in _BAD_NAME)
    if bad:
        p = (project or "").strip()
        return p if p else "Empresa"
    return n


_UF_SIGLAS = {"AC","AL","AP","AM","BA","CE","DF","ES","GO","MA","MT","MS","MG",
              "PA","PB","PR","PE","PI","RJ","RN","RS","RO","RR","SC","SP","SE","TO"}
_UF_NOMES = {
    "acre":"AC","alagoas":"AL","amapa":"AP","amazonas":"AM","bahia":"BA","ceara":"CE",
    "distrito federal":"DF","espirito santo":"ES","goias":"GO","maranhao":"MA",
    "mato grosso do sul":"MS","mato grosso":"MT","minas gerais":"MG","para":"PA",
    "paraiba":"PB","parana":"PR","pernambuco":"PE","piaui":"PI","rio de janeiro":"RJ",
    "rio grande do norte":"RN","rio grande do sul":"RS","rondonia":"RO","roraima":"RR",
    "santa catarina":"SC","sao paulo":"SP","sergipe":"SE","tocantins":"TO",
}


def region_to_uf(s: str) -> str:
    """Extrai a sigla da UF de uma string de região livre (ex.: 'São Paulo/SP',
    'Belo Horizonte - MG', 'Paraná'). Retorna '' se não achar."""
    if not s:
        return ""
    raw = str(s)
    # 1) sigla explícita (SP, /RJ, - MG …)
    for m in re.findall(r"\b([A-Z]{2})\b", raw):
        if m in _UF_SIGLAS:
            return m
    # 2) nome do estado (sem acento, minúsculo)
    low = re.sub(r"[àáâãä]", "a", raw.lower())
    low = re.sub(r"[éêë]", "e", low); low = re.sub(r"[íï]", "i", low)
    low = re.sub(r"[óôõö]", "o", low); low = re.sub(r"[úü]", "u", low)
    low = re.sub(r"ç", "c", low)
    for nome, uf in sorted(_UF_NOMES.items(), key=lambda x: -len(x[0])):
        if nome in low:
            return uf
    return ""


class Progress:
    """Drives a smooth % progress bar.

    Backends call `stage(label, pct, cap)` at known milestones; a background
    thread gently creeps the percentage toward `cap` so the bar keeps moving
    during long phases (web search, composition) instead of looking frozen.
    """

    def __init__(self, cb=None):
        self._cb = cb
        self.pct = 1
        self.cap = 5
        self.label = "Iniciando…"
        self.detail = ""
        self._stop = threading.Event()
        threading.Thread(target=self._creep, daemon=True).start()

    def _creep(self):
        while not self._stop.wait(2.5):
            if self.pct < self.cap:
                self.pct = min(self.pct + 1, self.cap)
                self._emit()

    def stage(self, label, pct, cap, detail=""):
        self.label = label
        self.detail = detail
        self.pct = max(self.pct, int(pct))
        self.cap = int(cap)
        self._emit()

    def note(self, detail):
        self.detail = detail
        self._emit()

    def finish(self):
        self.pct = 100
        self.cap = 100
        self._emit()
        self._stop.set()

    def stop(self):
        self._stop.set()

    def _emit(self):
        if self._cb:
            try:
                self._cb(self.label, self.detail, self.pct)
            except Exception:
                pass
