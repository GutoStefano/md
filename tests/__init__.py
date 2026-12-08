"""Os testes nunca usam o modelo dos relatórios salvo neste computador ou na pasta da equipe (app/modelo.py):
os arquivos do modelo vão para uma pasta temporária e a subpasta da equipe aponta para um nome que não existe.
tests/test_modelo.py troca esses caminhos de novo, caso a caso."""
import tempfile
from pathlib import Path

from app import modelo as _modelo

_tmp = Path(tempfile.mkdtemp(prefix="batis_teste_modelo_"))
_modelo.PESSOAL = _tmp / "modelo_relatorio.json"
_modelo.FUNDO_MEU = _tmp / "modelo_fundo.json"
_modelo.NUVEM = _tmp / "nuvem"
_modelo.EXEMPLOS = _tmp / "exemplos"
_modelo.TEAM_SUB = "_modelo_dos_testes"

from app import modelo_pptx as _modelo_pptx  # noqa: E402

_modelo_pptx.EDITAVEL = _tmp / "editavel"
