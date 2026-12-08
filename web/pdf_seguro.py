"""Trava dos relatórios impressos no servidor (estudos, Raio-X, pipeline...), que têm texto vindo do CIM e da IA.

A regra vai na própria página, antes de imprimir: nenhum script roda e nada é buscado fora, exceto as fontes do Google.
A opção do Chromium que desligaria o JavaScript (--blink-settings=scriptEnabled=false) faz a impressão falhar sem gerar
PDF, e --disable-javascript é ignorada, por isso a trava fica aqui. O relatório da Análise tem regra própria
(templates/analise.html), porque precisa de JavaScript para quebrar as páginas.
"""
from __future__ import annotations

import re
from pathlib import Path

_REFRESH = re.compile(r"<\s*meta\b[^>]*refresh[^>]*>", re.I | re.S)
_META = re.compile(r"<\s*meta(?=[\s/>])", re.I)
CSP = ("default-src 'none'; script-src 'none'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src data: https://fonts.gstatic.com; img-src data:; base-uri 'none'; form-action 'none'")
META = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'


def sem_redirecionamento(s: str) -> str:
    """A regra acima não impede a página de se redirecionar: um <meta refresh> vindo do texto da IA ou do CIM poderia abrir um
    arquivo do servidor, que sairia impresso no PDF. Por isso nenhum <meta> do corpo sobrevive."""
    s = _REFRESH.sub("", s)
    i = s.lower().find("</head>")
    return (s[:i] + _META.sub("&lt;meta", s[i:])) if i >= 0 else _META.sub("&lt;meta", s)


def proteger_html(path: Path) -> None:
    """Põe a regra no começo da página. O texto do relatório vem depois e não consegue afrouxá-la."""
    s = sem_redirecionamento(path.read_text(encoding="utf-8"))
    path.write_text(s.replace("<head>", "<head>" + META, 1) if "<head>" in s else META + s, encoding="utf-8")


def com_protecao(render):
    """Envolve o report._render_pdf do app."""
    def render_protegido(html_path: Path, pdf_path: Path) -> bool:
        proteger_html(Path(html_path))
        return render(html_path, pdf_path)
    return render_protegido
