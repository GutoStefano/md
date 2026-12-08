"""Gera o arquivo complementar de setores da Prospecção: rfb_setores_AAAAMM.parquet, ao lado da base da Receita.

O tamanho da operação em registros públicos de cada setor, por empresa (raiz de 8 dígitos do CNPJ):
- Saúde (CNES, DataSUS): unidades, profissionais de saúde, carga horária somada (em tempo integral), leitos e os
  equipamentos que definem o faturamento de clínicas de imagem, diálise, odontologia e radioterapia;
- Escolas (Censo Escolar, INEP): escolas privadas, matrículas da educação básica, docentes e demais funcionários;
- Faculdades (Censo da Educação Superior, INEP): matrículas presenciais e a distância, pela mantenedora (o Censo não
  traz o CNPJ: casamos o nome da mantenedora com a razão social, só quando aponta para uma única empresa);
- Transporte de carga (RNTRC, ANTT): situação, categoria, "equiparada a autônomo" (até 3 veículos) e o ano do primeiro
  registro. A ANTT não publica a frota por empresa;
- Provedores de internet (Anatel): acessos de banda larga fixa no último mês, de pessoa física e de pessoa jurídica;
- Planos de saúde (ANS): receita das operações de assistência à saúde no ano (balanço entregue à ANS);
- Hotéis e pousadas (Cadastur, Ministério do Turismo): unidades habitacionais (quartos) e leitos;
- Dívida emitida no mercado (CVM): debêntures, notas comerciais e notas promissórias dos últimos 5 anos;
- Produtos registrados na ANVISA e ativos: cosméticos, medicamentos, produtos para saúde, saneantes e alimentos;
- Inspeção federal (SIF, Ministério da Agricultura): estabelecimentos de carne, leite, pescado, ovos e mel, e para
  quantos países estão habilitados a exportar;
- Usinas (ANEEL): potência em operação (MW, pela participação de cada sócio) e o regime (registro, produção
  independente ou autoprodução);
- LinkedIn (base gratuita da People Data Labs, licença CC BY 4.0): faixa de funcionários declarada na página da
  empresa, endereço da página e ano de fundação. O arquivo free_company_dataset.csv.gz (baixado à mão no site da PDL,
  formulário com aceite dos termos) fica em %LOCALAPPDATA%/BatisAnalyser/dd_src/pdl. Casamos pelo domínio do site
  (do e-mail do cadastro), depois por nome + cidade e, por fim, pelo nome quando é único no país e não é genérico.

Uso: python scripts/rfb_setores_extra.py [--base rfb_base_AAAAMM.parquet] [--saida arquivo] [--sem-cnes]
Os arquivos de cada fonte são baixados para %TEMP%\\rfb_setores_fontes (cerca de 2,5 GB no total; o maior é a Anatel,
cerca de 1,1 GB, e o CNES, cerca de 750 MB) e reaproveitados se já estiverem lá.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

UA = {"User-Agent": "MergeDesk/1.0 (+https://mergedesk.com.br)"}
CENSO = "https://download.inep.gov.br/dados_abertos/microdados_censo_escolar_{ano}.zip"
CENSO_SUP = "https://download.inep.gov.br/microdados/microdados_censo_da_educacao_superior_{ano}.zip"
CNES = "ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_{mes}.ZIP"
ANTT_API = "https://dados.antt.gov.br/api/3/action/package_show?id=rntrc"
ANATEL = "https://www.anatel.gov.br/dadosabertos/paineis_de_dados/acessos/acessos_banda_larga_fixa.zip"
ANS_CADOP = "https://dadosabertos.ans.gov.br/FTP/PDA/operadoras_de_plano_de_saude_ativas/Relatorio_cadop.csv"
ANS_DC = "https://dadosabertos.ans.gov.br/FTP/PDA/demonstracoes_contabeis/{ano}/4T{ano}.zip"
CADASTUR_API = "https://dados.turismo.gov.br/api/3/action/package_show?id=meios-de-hospedagem"
CVM_OFERTAS = "https://dados.cvm.gov.br/dados/OFERTA/DISTRIB/DADOS/oferta_distribuicao.zip"
ANVISA = "https://dados.anvisa.gov.br/dados/CONSULTAS/PRODUTOS/TA_CONSULTA_{n}.CSV"
ANVISA_ARQ = ("COSMETICOS", "MEDICAMENTOS", "PRODUTOS_SAUDE", "SANEANTES", "ALIMENTOS")
MAPA = "https://dados.agricultura.gov.br/dataset/062166e3-b515-4274-8e7d-68aadd64b820/resource/"
SIF_REG = MAPA + "97277e92-264a-4dc0-9aea-f87b8ea93798/download/sigsifestabelecimentosregistradosnosif.csv"
SIF_HAB = MAPA + "fcb7f87d-0092-4a52-a44b-b3550747b4c2/download/sigsifestabelecimentosnacionais.csv"
ANEEL_AG = ("https://dadosabertos.aneel.gov.br/dataset/283a0172-3966-49e7-ae45-d2885ad17b03/resource/"
            "20ef769f-a072-489d-9df4-c834529f8a78/download/agentes-geracao-energia-eletrica.csv")
ANEEL_SIGA = ("https://dadosabertos.aneel.gov.br/dataset/6d90b77c-c5f5-4d81-bdec-7bc619494bb9/resource/"
              "11ec447d-698d-4ab8-977f-b424d5deee6a/download/siga-empreendimentos-geracao.csv")
# equipamentos do CNES (tbEquipamento): tipo e trecho da descrição
EQUIP = {"tc": ("1", "TOMOGRAFO COMPUTADORIZADO"), "rm": ("1", "RESSONANCIA MAGNETICA"), "pet": ("1", "PET/CT"),
         "mamo": ("1", "MAMOGRAFO"), "hemo": ("10", "HEMODIALISE - "), "odonto": ("7", "CADEIRA ODONTOLOGICA"),
         "acel": ("12", "ACELERADOR LINEAR")}


def baixar(url: str, dest: Path, timeout: int = 900) -> Path:
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    tmp = Path(str(dest) + ".part")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA) if url.startswith("http") else url, timeout=timeout) as r, \
            open(tmp, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    os.replace(tmp, dest)
    print(f"  {dest.name}: {dest.stat().st_size / 1e6:.0f} MB", flush=True)
    return dest


def _extrair(zp: Path, padrao: str, pasta: Path) -> Path | None:
    with zipfile.ZipFile(zp) as z:
        nomes = [n for n in z.namelist() if re.search(padrao, Path(n).name, re.I)]
        if not nomes:
            return None
        n = sorted(nomes)[-1]
        alvo = pasta / Path(n).name
        if not alvo.exists():
            with z.open(n) as src, open(alvo, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        return alvo


def _csv(f: Path, delim: str = ";", enc: str = "cp1252", solto: bool = False, pad: bool = False) -> str:
    g = str(f).replace("\\", "/").replace("'", "''")
    extra = (", strict_mode=false, max_line_size=20000000" if solto else "") + (", null_padding=true" if pad else "")
    return f"read_csv('{g}', delim='{delim}', quote='\"', header=true, all_varchar=true, encoding='{enc}', ignore_errors=true{extra})"


def _tabela_vazia(con, nome: str, cols: str) -> None:
    con.execute(f"CREATE TABLE IF NOT EXISTS {nome} ({cols})")


NORM = "regexp_replace(strip_accents(upper(COALESCE({c}, ''))), '[^A-Z0-9]', '', 'g')"


# ------------------------------------------------------------------ fontes
def escolas(con, zp: Path, pasta: Path) -> str:
    f = _extrair(zp, r"microdados_ed_basica_\d{4}\.csv$", pasta)
    if not f:
        raise SystemExit("Censo Escolar: arquivo da educação básica não encontrado no zip")
    ano = re.search(r"(\d{4})", f.name).group(1)
    staff = " + ".join(f"COALESCE(TRY_CAST({c} AS INT), 0)" for c in (
        "QT_PROF_ADMINISTRATIVOS", "QT_PROF_SERVICOS_GERAIS", "QT_PROF_COORDENADOR", "QT_PROF_ALIMENTACAO", "QT_PROF_PEDAGOGIA",
        "QT_PROF_SECRETARIO", "QT_PROF_SEGURANCA", "QT_PROF_MONITORES", "QT_PROF_GESTAO"))
    # a escola com CNPJ próprio conta para ele; sem CNPJ próprio, para a mantenedora
    con.execute(f"""CREATE TABLE esc AS
        SELECT substr(CASE WHEN length(regexp_replace(COALESCE(NU_CNPJ_ESCOLA_PRIVADA, ''), '\\D', '', 'g')) = 14
                           THEN regexp_replace(NU_CNPJ_ESCOLA_PRIVADA, '\\D', '', 'g')
                           ELSE regexp_replace(COALESCE(NU_CNPJ_MANTENEDORA, ''), '\\D', '', 'g') END, 1, 8) AS b,
               COUNT(*) AS n_esc, SUM(COALESCE(TRY_CAST(QT_MAT_BAS AS INT), 0)) AS mat,
               SUM(COALESCE(TRY_CAST(QT_DOC_BAS AS INT), 0)) AS doc, SUM({staff}) AS func
        FROM {_csv(f)} WHERE TP_DEPENDENCIA = '4' AND TP_SITUACAO_FUNCIONAMENTO = '1'
        GROUP BY 1 HAVING length(b) = 8 AND SUM(COALESCE(TRY_CAST(QT_MAT_BAS AS INT), 0)) > 0""")
    n = con.execute("SELECT COUNT(*), SUM(mat) FROM esc").fetchone()
    print(f"  Censo Escolar {ano}: {n[0]:,} empresas com escola privada, {int(n[1] or 0):,} matrículas", flush=True)
    return ano


def transporte(con, f: Path) -> str:
    m = re.search(r"(\d{2})_(\d{4})", f.name)
    ref = f"{m.group(2)}-{m.group(1)}" if m else ""
    con.execute(f"""CREATE TABLE tr AS
        SELECT substr(regexp_replace(cpfcnpjtransportador, '\\D', '', 'g'), 1, 8) AS b,
               max(CASE WHEN upper(situacao_rntrc) = 'ATIVO' THEN 1 ELSE 0 END) AS ativo,
               min(CASE WHEN upper(equiparado) LIKE 'S%' THEN 1 ELSE 0 END) AS equiparado,
               min(year(TRY_STRPTIME(data_primeiro_cadastro, '%d/%m/%Y'))) AS desde,
               arg_max(categoria_transportador, CASE WHEN upper(situacao_rntrc) = 'ATIVO' THEN 1 ELSE 0 END) AS cat
        FROM {_csv(f)} WHERE length(regexp_replace(cpfcnpjtransportador, '\\D', '', 'g')) = 14 GROUP BY 1""")
    n = con.execute("SELECT COUNT(*), SUM(ativo), SUM(CASE WHEN ativo = 1 AND equiparado = 1 THEN 1 ELSE 0 END) FROM tr").fetchone()
    print(f"  RNTRC {ref}: {n[0]:,} empresas, {int(n[1] or 0):,} ativas, {int(n[2] or 0):,} equiparadas a autônomo", flush=True)
    return ref


def saude(con, zp: Path, pasta: Path) -> str:
    est = _extrair(zp, r"^tbEstabelecimento\d{6}\.csv$", pasta)
    ch = _extrair(zp, r"^tbCargaHorariaSus\d{6}\.csv$", pasta)
    if not est or not ch:
        raise SystemExit("CNES: tbEstabelecimento ou tbCargaHorariaSus não encontrados no zip")
    ref = re.search(r"(\d{6})", est.name).group(1)
    lt = _extrair(zp, r"^rlEstabComplementar\d{6}\.csv$", pasta)
    cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_csv(est)}").fetchall()}
    cnpj_pj = "NU_CNPJ" if "NU_CNPJ" in cols else None
    cnpj_mant = "NU_CNPJ_MANTENEDORA" if "NU_CNPJ_MANTENEDORA" in cols else None
    cpj = f"regexp_replace(COALESCE({cnpj_pj}, ''), '\\D', '', 'g')" if cnpj_pj else "''"
    cmt = f"regexp_replace(COALESCE({cnpj_mant}, ''), '\\D', '', 'g')" if cnpj_mant else "''"
    con.execute(f"""CREATE TABLE und AS
        SELECT CO_UNIDADE AS u, substr(CASE WHEN length({cpj}) = 14 THEN {cpj} ELSE {cmt} END, 1, 8) AS b
        FROM {_csv(est)} WHERE length(CASE WHEN length({cpj}) = 14 THEN {cpj} ELSE {cmt} END) = 14""")
    ccols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_csv(ch)}").fetchall()}
    horas = " + ".join(f"COALESCE(TRY_CAST({c} AS INT), 0)" for c in ccols if c.startswith("QT_CARGA_HOR")) or "0"
    con.execute(f"""CREATE TABLE prof AS
        SELECT und.b, COUNT(DISTINCT c.CO_PROFISSIONAL_SUS) AS n_prof, SUM({horas}) AS horas
        FROM {_csv(ch)} c JOIN und ON und.u = c.CO_UNIDADE GROUP BY 1""")
    if lt:
        lcols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_csv(lt)}").fetchall()}
        qt = next((c for c in ("QT_EXIST", "QT_LEITO_EXIST", "QT_LEITOS") if c in lcols), None)
        if qt:
            con.execute(f"""CREATE TABLE leito AS SELECT und.b, SUM(COALESCE(TRY_CAST(l.{qt} AS INT), 0)) AS leitos
                FROM {_csv(lt)} l JOIN und ON und.u = l.CO_UNIDADE GROUP BY 1""")
    _tabela_vazia(con, "leito", "b VARCHAR, leitos BIGINT")
    con.execute("""CREATE TABLE sd AS
        SELECT und.b, COUNT(DISTINCT und.u) AS unidades, any_value(p.n_prof) AS n_prof, any_value(p.horas) AS horas, any_value(l.leitos) AS leitos
        FROM und LEFT JOIN prof p ON p.b = und.b LEFT JOIN leito l ON l.b = und.b GROUP BY und.b""")
    n = con.execute("SELECT COUNT(*), SUM(n_prof), SUM(leitos) FROM sd").fetchone()
    print(f"  CNES {ref}: {n[0]:,} empresas com unidade de saúde, {int(n[1] or 0):,} vínculos de profissionais, {int(n[2] or 0):,} leitos", flush=True)
    equipamentos(con, zp, pasta)
    return ref


def equipamentos(con, zp: Path, pasta: Path) -> None:
    rl = _extrair(zp, r"^rlEstabEquipamento\d{6}\.csv$", pasta)
    tb = _extrair(zp, r"^tbEquipamento\d{6}\.csv$", pasta)
    if not rl or not tb:
        _tabela_vazia(con, "eq", "b VARCHAR, " + ", ".join(f"{k} INTEGER" for k in EQUIP))
        return
    casos = []
    for k, (tipo, txt) in EQUIP.items():
        casos.append(f"SUM(CASE WHEN trim(r.CO_TIPO_EQUIPAMENTO) = '{tipo}' AND t.d LIKE '%{txt}%' AND t.d NOT LIKE '%SIMULADOR%' "
                     f"AND t.d NOT LIKE '%RESERVA%' AND t.d NOT LIKE '%PROCESSADORA%' THEN COALESCE(TRY_CAST(r.QT_EXISTENTE AS INT), 0) ELSE 0 END) AS {k}")
    con.execute(f"""CREATE TABLE eq AS
        WITH t AS (SELECT CO_EQUIPAMENTO AS c, trim(CO_TIPO_EQUIPAMENTO) AS tp, upper(DS_EQUIPAMENTO) AS d FROM {_csv(tb)})
        SELECT und.b, {', '.join(casos)}
        FROM {_csv(rl)} r JOIN t ON t.c = r.CO_EQUIPAMENTO AND t.tp = trim(r.CO_TIPO_EQUIPAMENTO)
        JOIN und ON und.u = r.CO_UNIDADE GROUP BY und.b""")
    n = con.execute("SELECT " + ", ".join(f"SUM({k})" for k in EQUIP) + " FROM eq").fetchone()
    print("  CNES equipamentos: " + ", ".join(f"{k} {int(v or 0):,}" for k, v in zip(EQUIP, n)), flush=True)


def anatel(con, zp: Path, pasta: Path) -> str:
    with zipfile.ZipFile(zp) as z:
        anos = sorted(n for n in z.namelist() if re.match(r"Acessos_Banda_Larga_Fixa_\d{4}_Colunas\.csv$", n))
    if not anos:
        _tabela_vazia(con, "isp", "b VARCHAR, pf BIGINT, pj BIGINT")
        return ""
    f = _extrair(zp, re.escape(anos[-1]) + "$", pasta)
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_csv(f, enc='utf-8')}").fetchall()]
    meses = [c for c in cols if re.match(r"^\d{4}-\d{2}$", c)]
    ult = meses[-1]
    con.execute(f"""CREATE TABLE isp AS SELECT substr(regexp_replace(CNPJ, '\\D', '', 'g'), 1, 8) AS b,
            SUM(CASE WHEN "Tipo de Pessoa" ILIKE '%sica%' THEN COALESCE(TRY_CAST("{ult}" AS BIGINT), 0) ELSE 0 END) AS pf,
            SUM(CASE WHEN "Tipo de Pessoa" ILIKE '%dica%' THEN COALESCE(TRY_CAST("{ult}" AS BIGINT), 0) ELSE 0 END) AS pj
        FROM {_csv(f, enc='utf-8')} WHERE length(regexp_replace(CNPJ, '\\D', '', 'g')) = 14 GROUP BY 1 HAVING pf + pj > 0""")
    n = con.execute("SELECT COUNT(*), SUM(pf + pj) FROM isp").fetchone()
    print(f"  Anatel {ult}: {n[0]:,} empresas com acessos de banda larga fixa ({int(n[1] or 0):,} acessos)", flush=True)
    f.unlink(missing_ok=True)
    return ult


def ans(con, cadop: Path, dc: Path, pasta: Path) -> str:
    csv = _extrair(dc, r"\d?T\d{4}\.csv$", pasta)
    if not csv:
        _tabela_vazia(con, "ans", "b VARCHAR, receita DOUBLE, modalidade VARCHAR")
        return ""
    ano = re.search(r"(\d{4})", csv.name).group(1)
    con.execute(f"""CREATE TABLE ans AS
        WITH op AS (SELECT REGISTRO_OPERADORA AS reg, substr(regexp_replace(CNPJ, '\\D', '', 'g'), 1, 8) AS b, any_value(MODALIDADE) AS modalidade
                    FROM {_csv(cadop, enc='utf-8')} GROUP BY 1, 2),
             dc AS (SELECT REG_ANS AS reg, SUM(TRY_CAST(replace(VL_SALDO_FINAL, ',', '.') AS DOUBLE)) AS v
                    FROM {_csv(csv)} WHERE CD_CONTA_CONTABIL IN ('31', '33') GROUP BY 1)
        SELECT op.b, SUM(dc.v) AS receita, any_value(op.modalidade) AS modalidade FROM op JOIN dc ON dc.reg = op.reg
        GROUP BY op.b HAVING SUM(dc.v) > 0""")
    n = con.execute("SELECT COUNT(*), SUM(receita) FROM ans").fetchone()
    print(f"  ANS {ano}: {n[0]:,} operadoras com receita (R$ {float(n[1] or 0) / 1e9:,.0f} bi)", flush=True)
    return ano


def cadastur(con, xlsx: Path) -> str:
    """Só campos da empresa: CNPJ, situação, quartos e leitos (o arquivo traz dados de pessoas, que não lemos)."""
    import openpyxl
    import pandas as pd
    wb = openpyxl.load_workbook(xlsx, read_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    cab = [str(c or "").strip() for c in next(it)]
    ix = {k: next((i for i, c in enumerate(cab) if c.lower().startswith(k)), None)
          for k in ("número de inscrição do cnpj", "situação cadastral", "unidade habitacionais", "leitos")}
    if None in ix.values():
        _tabela_vazia(con, "ht", "b VARCHAR, n BIGINT, uhs BIGINT, leitos BIGINT")
        return ""
    rows = []
    for r in it:
        cnpj = re.sub(r"\D", "", str(r[ix["número de inscrição do cnpj"]] or ""))
        if len(cnpj) != 14 or "regular" not in str(r[ix["situação cadastral"]] or "").lower():
            continue
        try:
            uh, lt = int(r[ix["unidade habitacionais"]] or 0), int(r[ix["leitos"]] or 0)
        except (TypeError, ValueError):
            continue
        if 0 < uh < 5000:
            rows.append((cnpj[:8], uh, lt))
    wb.close()
    con.register("ht_df", pd.DataFrame(rows, columns=["b", "uh", "lt"]))
    con.execute("CREATE TABLE ht AS SELECT b, COUNT(*) AS n, SUM(uh) AS uhs, SUM(lt) AS leitos FROM ht_df GROUP BY b")
    m = re.search(r"(\d)[-_ ]?trimestre[-_ ]?(\d{4})", xlsx.name, re.I)
    ref = f"{m.group(1)}º trimestre de {m.group(2)}" if m else ""
    n = con.execute("SELECT COUNT(*), SUM(uhs) FROM ht").fetchone()
    print(f"  Cadastur: {n[0]:,} empresas com meio de hospedagem ({int(n[1] or 0):,} quartos)", flush=True)
    return ref


def censo_superior(con, zp: Path, pasta: Path, base: Path) -> str:
    ies = _extrair(zp, r"MICRODADOS_ED_SUP_IES_\d{4}\.CSV$", pasta)
    cur = _extrair(zp, r"MICRODADOS_CADASTRO_CURSOS_\d{4}\.CSV$", pasta)
    if not ies or not cur:
        _tabela_vazia(con, "es", "b VARCHAR, ies BIGINT, pres BIGINT, ead BIGINT")
        return ""
    ano = re.search(r"(\d{4})", ies.name).group(1)
    b = str(base).replace("'", "''")
    con.execute(f"""CREATE TABLE es AS
        WITH i AS (SELECT CO_IES AS ies, {NORM.format(c='NO_MANTENEDORA')} AS nome FROM {_csv(ies)}
                   WHERE TP_CATEGORIA_ADMINISTRATIVA IN ('4', '5')),
             emp AS (SELECT {NORM.format(c='razao_social')} AS nome, any_value(substr(cnpj, 1, 8)) AS b, COUNT(DISTINCT substr(cnpj, 1, 8)) AS n
                     FROM read_parquet('{b}') WHERE matriz = 1 AND situacao = '02'
                       AND {NORM.format(c='razao_social')} IN (SELECT nome FROM i) GROUP BY 1),
             c AS (SELECT CO_IES AS ies, SUM(CASE WHEN TP_MODALIDADE_ENSINO = '1' THEN COALESCE(TRY_CAST(QT_MAT AS INT), 0) ELSE 0 END) AS pres,
                          SUM(CASE WHEN TP_MODALIDADE_ENSINO = '2' THEN COALESCE(TRY_CAST(QT_MAT AS INT), 0) ELSE 0 END) AS ead
                   FROM {_csv(cur)} GROUP BY 1)
        SELECT emp.b, COUNT(DISTINCT i.ies) AS ies, SUM(c.pres) AS pres, SUM(c.ead) AS ead
        FROM i JOIN emp ON emp.nome = i.nome AND emp.n = 1 JOIN c ON c.ies = i.ies GROUP BY emp.b HAVING SUM(c.pres) + SUM(c.ead) > 0""")
    n = con.execute("SELECT COUNT(*), SUM(pres), SUM(ead) FROM es").fetchone()
    print(f"  Censo Superior {ano}: {n[0]:,} mantenedoras casadas, {int(n[1] or 0):,} matrículas presenciais, {int(n[2] or 0):,} a distância", flush=True)
    cur.unlink(missing_ok=True)
    return ano


def ofertas_cvm(con, zp: Path, pasta: Path) -> None:
    hoje = _dt.date.today()
    desde = f"{hoje.year - 5}-01-01"
    partes = []
    a = _extrair(zp, r"^oferta_distribuicao\.csv$", pasta)
    if a:
        partes.append(f"""SELECT substr(regexp_replace(CNPJ_Emissor, '\\D', '', 'g'), 1, 8) AS b,
                TRY_CAST(Valor_Total AS DOUBLE) AS v,
                COALESCE(TRY_CAST(Data_Registro_Oferta AS DATE), TRY_CAST(Data_Inicio_Oferta AS DATE)) AS d
            FROM {_csv(a, solto=True, pad=True)} WHERE upper(strip_accents(COALESCE(Tipo_Ativo, ''))) SIMILAR TO '.*(DEBENTURE|NOTA COMERCIAL|NOTAS COMERCIAIS|NOTA PROMISSORIA).*'""")
    b2 = _extrair(zp, r"^oferta_resolucao_160\.csv$", pasta)
    if b2:
        partes.append(f"""SELECT substr(regexp_replace(CNPJ_Emissor, '\\D', '', 'g'), 1, 8) AS b,
                TRY_CAST(Valor_Total_Registrado AS DOUBLE) AS v, TRY_CAST(Data_Registro AS DATE) AS d
            FROM {_csv(b2, solto=True, pad=True)} WHERE upper(strip_accents(COALESCE(Valor_Mobiliario, ''))) SIMILAR TO '.*(DEBENTURE|NOTA COMERCIAL|NOTAS COMERCIAIS|NOTA PROMISSORIA).*'""")
    if not partes:
        _tabela_vazia(con, "of", "b VARCHAR, valor DOUBLE, ano INTEGER")
        return
    con.execute(f"""CREATE TABLE of AS SELECT b, SUM(v) AS valor, year(max(d)) AS ano
        FROM ({' UNION ALL '.join(partes)}) WHERE length(b) = 8 AND v > 0 AND d >= DATE '{desde}' GROUP BY b""")
    n = con.execute("SELECT COUNT(*), SUM(valor) FROM of").fetchone()
    print(f"  CVM ofertas de dívida desde {desde[:4]}: {n[0]:,} emissores (R$ {float(n[1] or 0) / 1e9:,.0f} bi)", flush=True)


def anvisa(con, pasta: Path) -> str:
    """Produtos ativos por empresa, em cada uma das cinco listas da ANVISA."""
    raiz = "substr(regexp_replace(COALESCE(NU_CNPJ_EMPRESA, ''), '\\D', '', 'g'), 1, 8)"
    hoje = _dt.date.today()
    regras = {"cosm": ("COSMETICOS", "ST_SITUACAO_PRODUTO = 'S'"),
              "med": ("MEDICAMENTOS", f"TRY_CAST(substr(VENCIMENTO, 3, 4) || substr(VENCIMENTO, 1, 2) AS INTEGER) >= {hoje.year * 100 + hoje.month}"),
              "saude": ("PRODUTOS_SAUDE", "SITUACAO_REGISTRO ILIKE 'v%lido'"),
              "san": ("SANEANTES", "ST_PRODUTO_ATIVO = 'S'"),
              "alim": ("ALIMENTOS", "SITUACAO_REGISTRO = 'Ativo'")}
    partes = []
    for k, (arq, cond) in regras.items():
        f = pasta / f"anvisa_{arq.lower()}.csv"
        if not f.exists():
            continue
        partes.append(f"SELECT {raiz} AS b, '{k}' AS k, COUNT(*) AS n FROM {_csv(f, solto=True)} WHERE {cond} GROUP BY 1")
    if not partes:
        _tabela_vazia(con, "av", "b VARCHAR, " + ", ".join(f"{k} BIGINT" for k in regras))
        return ""
    con.execute(f"""CREATE TABLE av AS SELECT b, {', '.join(f"SUM(CASE WHEN k = '{k}' THEN n ELSE 0 END) AS {k}" for k in regras)}
        FROM ({' UNION ALL '.join(partes)}) WHERE length(b) = 8 GROUP BY b""")
    n = con.execute("SELECT COUNT(*), " + ", ".join(f"SUM({k})" for k in regras) + " FROM av").fetchone()
    print(f"  ANVISA: {n[0]:,} empresas com produto ativo (" + ", ".join(f"{k} {int(v or 0):,}" for k, v in zip(regras, n[1:])) + ")", flush=True)
    return hoje.strftime("%m/%Y")


def sif(con, pasta: Path) -> str:
    """Estabelecimentos com inspeção federal (SIF) e países para os quais estão habilitados a exportar."""
    reg, hab = pasta / "mapa_sif_registrados.csv", pasta / "mapa_sif_habilitados.csv"
    if not reg.exists():
        _tabela_vazia(con, "sf", "b VARCHAR, n BIGINT, area VARCHAR, paises BIGINT")
        return ""
    con.execute(f"""CREATE TABLE sif_reg AS SELECT substr(regexp_replace(CPF_CNPJ, '\\D', '', 'g'), 1, 8) AS b, trim(NR_SIF) AS sif,
            upper(trim(AREA_CATEGORIA)) AS area
        FROM {_csv(reg, solto=True)} WHERE SITUACAO = 'A' AND length(regexp_replace(CPF_CNPJ, '\\D', '', 'g')) = 14""")
    if hab.exists():
        con.execute(f"""CREATE TABLE sif_hab AS SELECT trim(SIF) AS sif, COUNT(DISTINCT PAIS) AS paises
            FROM {_csv(hab, solto=True)} WHERE upper(PAIS) <> 'BRASIL' AND (DT_SUSPENSAO IS NULL OR DT_SUSPENSAO = '') GROUP BY 1""")
    else:
        con.execute("CREATE TABLE sif_hab (sif VARCHAR, paises BIGINT)")
    con.execute("""CREATE TABLE sf AS SELECT r.b, COUNT(DISTINCT r.sif) AS n, mode(r.area) AS area, COALESCE(max(h.paises), 0) AS paises
        FROM sif_reg r LEFT JOIN sif_hab h ON h.sif = r.sif GROUP BY r.b""")
    n = con.execute("SELECT COUNT(*), SUM(n), COUNT(*) FILTER (WHERE paises > 0) FROM sf").fetchone()
    print(f"  SIF: {n[0]:,} empresas, {int(n[1] or 0):,} estabelecimentos, {n[2]:,} habilitadas a exportar", flush=True)
    return _dt.date.today().strftime("%m/%Y")


def aneel(con, pasta: Path) -> str:
    """Potência em operação por empresa (MW × participação), das usinas registradas na ANEEL."""
    ag, sg = pasta / "aneel_agentes.csv", pasta / "aneel_siga.csv"
    if not ag.exists() or not sg.exists():
        _tabela_vazia(con, "ee", "b VARCHAR, mw DOUBLE, usinas BIGINT, regime VARCHAR")
        return ""
    con.execute(f"""CREATE TABLE ee AS
        WITH u AS (SELECT CodCEG AS ceg, TRY_CAST(replace(replace(MdaPotenciaOutorgadaKw, '.', ''), ',', '.') AS DOUBLE) AS kw
                   FROM {_csv(sg, enc='utf-8', solto=True)}),
             a AS (SELECT substr(regexp_replace(NumCPFCNPJ, '\\D', '', 'g'), 1, 8) AS b, CodCEG AS ceg,
                          TRY_CAST(replace(PctParticipacao, ',', '.') AS DOUBLE) / 100 AS pct,
                          CASE WHEN DscRegimeExploracao ILIKE 'Autoprodu%' THEN 'autoprodução'
                               WHEN DscRegimeExploracao ILIKE 'Produ%' THEN 'produção independente'
                               WHEN DscRegimeExploracao ILIKE 'Servi%' THEN 'serviço público' ELSE 'registro' END AS regime
                   FROM {_csv(ag, enc='utf-8', solto=True)}
                   WHERE DscFaseUsina ILIKE 'Opera%' AND length(regexp_replace(NumCPFCNPJ, '\\D', '', 'g')) = 14)
        SELECT a.b, SUM(COALESCE(u.kw, 0) * COALESCE(a.pct, 1)) / 1000 AS mw, COUNT(DISTINCT a.ceg) AS usinas, mode(a.regime) AS regime
        FROM a LEFT JOIN u ON u.ceg = a.ceg GROUP BY a.b""")
    n = con.execute("SELECT COUNT(*), SUM(mw) FROM ee").fetchone()
    print(f"  ANEEL: {n[0]:,} empresas com usina em operação ({float(n[1] or 0):,.0f} MW)", flush=True)
    return _dt.date.today().strftime("%m/%Y")


PDL_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BatisAnalyser" / "dd_src" / "pdl"
SUFIXOS = r"\b(LTDA|LIMITADA|S ?A|S/A|EIRELI|ME|EPP|CIA|COMPANHIA|SOCIEDADE|EMPRESARIA|SIMPLES|UNIPESSOAL|SLU|LTD|INC|THE)\b"


def _nome(c: str) -> str:
    """Nome normalizado para casar: sem acento, sem pontuação e sem as palavras de natureza jurídica."""
    return (f"trim(regexp_replace(regexp_replace(regexp_replace(strip_accents(upper(COALESCE({c}, ''))), '[^A-Z0-9 ]', ' ', 'g'), "
            f"'{SUFIXOS}', ' ', 'g'), ' +', ' ', 'g'))")


def linkedin(con, base: Path, pasta: Path = PDL_DIR) -> str:
    """Faixa de funcionários do LinkedIn (People Data Labs) casada com a base da Receita."""
    pq = pasta / "pdl_brasil.parquet"
    gz = pasta / "free_company_dataset.csv.gz"
    if gz.exists() and (not pq.exists() or pq.stat().st_mtime < gz.stat().st_mtime):
        g, o = str(gz).replace("\\", "/"), str(pq).replace("\\", "/")
        con.execute(f"""COPY (SELECT * FROM read_csv('{g}', header=true, all_varchar=true, ignore_errors=true)
            WHERE country = 'brazil') TO '{o}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    if not pq.exists():
        _tabela_vazia(con, "li", "b VARCHAR, size VARCHAR, url VARCHAR, founded INTEGER, via VARCHAR")
        return ""
    import pandas as pd
    mun = json.loads((RAIZ / "assets" / "rfb_municipios.json").read_text(encoding="utf-8")).get("m") or {}
    con.register("mun_df", pd.DataFrame(list(mun.items()), columns=["cod", "nome"]))
    q = str(pq).replace("\\", "/")
    b = str(base).replace("'", "''")
    prov = ",".join(f"'{d}'" for d in ("gmail.com", "hotmail.com", "outlook.com", "yahoo.com.br", "yahoo.com", "uol.com.br", "bol.com.br",
                                       "terra.com.br", "ig.com.br", "live.com", "icloud.com", "globo.com", "msn.com", "hotmail.com.br"))
    con.execute(f"""CREATE TABLE li_pdl AS SELECT size, linkedin_url AS url, TRY_CAST(founded AS INTEGER) AS founded,
            lower(split_part(regexp_replace(COALESCE(website, ''), '^(https?://)?(www\\.)?', ''), '/', 1)) AS dom,
            {_nome('name')} AS nm, {_nome('locality')} AS cid
        FROM read_parquet('{q}') WHERE size IS NOT NULL""")
    con.execute(f"""CREATE TABLE li_rfb AS SELECT substr(e.cnpj, 1, 8) AS b, COALESCE(e.capital_social, 0) AS cap,
            lower(split_part(COALESCE(e.email, ''), '@', 2)) AS dom, {_nome('e.nome_fantasia')} AS nf, {_nome('e.razao_social')} AS rs,
            {_nome('m.nome')} AS cid
        FROM read_parquet('{b}') e LEFT JOIN mun_df m ON m.cod = lpad(CAST(e.municipio AS VARCHAR), 4, '0')
        WHERE e.matriz = 1 AND e.situacao = '02'""")
    # 1) domínio do site: só domínio próprio, que aponte para no máximo 5 empresas (fica a de maior capital)
    con.execute(f"""CREATE TABLE li_dom AS
        WITH d AS (SELECT dom, COUNT(*) AS n FROM li_rfb WHERE dom <> '' AND dom NOT IN ({prov}) GROUP BY dom HAVING COUNT(*) <= 5),
             r AS (SELECT r.dom, arg_max(r.b, r.cap) AS b FROM li_rfb r JOIN d ON d.dom = r.dom GROUP BY r.dom),
             p AS (SELECT dom, any_value(size) AS size, any_value(url) AS url, any_value(founded) AS founded FROM li_pdl
                   WHERE dom <> '' GROUP BY dom HAVING COUNT(*) = 1)
        SELECT r.b, p.size, p.url, p.founded, 'domínio' AS via FROM r JOIN p ON p.dom = r.dom""")
    # 2) nome + cidade, únicos dos dois lados
    con.execute("""CREATE TABLE li_nc AS
        WITH p AS (SELECT nm, cid, any_value(size) AS size, any_value(url) AS url, any_value(founded) AS founded FROM li_pdl
                   WHERE length(nm) >= 4 AND cid <> '' GROUP BY nm, cid HAVING COUNT(*) = 1),
             r AS (SELECT k, cid, any_value(b) AS b FROM (SELECT b, nf AS k, cid FROM li_rfb WHERE nf <> '' UNION
                                                          SELECT b, rs AS k, cid FROM li_rfb WHERE rs <> '')
                   GROUP BY k, cid HAVING COUNT(DISTINCT b) = 1)
        SELECT r.b, p.size, p.url, p.founded, 'nome e cidade' AS via FROM p JOIN r ON r.k = p.nm AND r.cid = p.cid""")
    # 3) só o nome, quando é único no país, tem duas palavras ou mais e pelo menos 10 letras
    con.execute("""CREATE TABLE li_n AS
        WITH p AS (SELECT nm, any_value(size) AS size, any_value(url) AS url, any_value(founded) AS founded FROM li_pdl
                   WHERE length(nm) >= 10 AND nm LIKE '% %' GROUP BY nm HAVING COUNT(*) = 1),
             r AS (SELECT k, any_value(b) AS b FROM (SELECT b, nf AS k FROM li_rfb WHERE nf <> '' UNION SELECT b, rs AS k FROM li_rfb WHERE rs <> '')
                   GROUP BY k HAVING COUNT(DISTINCT b) = 1)
        SELECT r.b, p.size, p.url, p.founded, 'nome' AS via FROM p JOIN r ON r.k = p.nm""")
    con.execute("""CREATE TABLE li AS
        SELECT b, arg_min(size, o) AS size, arg_min(url, o) AS url, arg_min(founded, o) AS founded, arg_min(via, o) AS via FROM (
            SELECT *, 1 AS o FROM li_dom UNION ALL SELECT *, 2 FROM li_nc UNION ALL SELECT *, 3 FROM li_n) GROUP BY b""")
    n = con.execute("SELECT via, COUNT(*) FROM li GROUP BY 1 ORDER BY 2 DESC").fetchall()
    print("  LinkedIn (People Data Labs): " + ", ".join(f"{v} {c:,}" for v, c in n), flush=True)
    return _dt.date.fromtimestamp(pq.stat().st_mtime).strftime("%m/%Y")


# ------------------------------------------------------------------ montagem
def montar(base: Path, fontes: dict, saida: Path) -> dict:
    import duckdb
    trab = Path(tempfile.mkdtemp(prefix="rfb_setores_"))
    con = duckdb.connect(str(trab / "t.duckdb"))
    con.execute("PRAGMA threads=4")
    con.execute("PRAGMA memory_limit='6GB'")
    t0 = time.time()
    refs = {}
    try:
        b = str(base).replace("'", "''")
        con.execute(f"""CREATE TABLE emp AS SELECT DISTINCT substr(cnpj, 1, 8) AS b FROM read_parquet('{b}')
                        WHERE matriz = 1 AND situacao = '02'""")
        refs["ed"] = escolas(con, fontes["censo"], trab)
        if fontes.get("rntrc"):
            refs["tr"] = transporte(con, fontes["rntrc"])
        elif fontes.get("setores_antigo"):           # ANTT fora do ar: reaproveita o arquivo anterior
            v = str(fontes["setores_antigo"]).replace("'", "''")
            con.execute(f"""CREATE TABLE tr AS SELECT cnpj_basico AS b, tr_ativo AS ativo, tr_equiparado AS equiparado, tr_desde AS desde,
                tr_categoria AS cat FROM read_parquet('{v}') WHERE tr_ativo IS NOT NULL""")
            refs["tr"] = con.execute(f"SELECT any_value(tr_ref) FROM read_parquet('{v}') WHERE tr_ref IS NOT NULL").fetchone()[0] or ""
            print(f"  RNTRC: reaproveitado de {Path(fontes['setores_antigo']).name} ({refs['tr']})", flush=True)
        else:
            _tabela_vazia(con, "tr", "b VARCHAR, ativo INTEGER, equiparado INTEGER, desde INTEGER, cat VARCHAR")
        if fontes.get("cnes"):
            refs["sd"] = saude(con, fontes["cnes"], trab)
        else:
            _tabela_vazia(con, "sd", "b VARCHAR, unidades BIGINT, n_prof BIGINT, horas BIGINT, leitos BIGINT")
            _tabela_vazia(con, "eq", "b VARCHAR, " + ", ".join(f"{k} INTEGER" for k in EQUIP))
        etapas = [("isp", lambda: anatel(con, fontes["anatel"], trab), "b VARCHAR, pf BIGINT, pj BIGINT"),
                  ("ans", lambda: ans(con, fontes["ans_cadop"], fontes["ans_dc"], trab), "b VARCHAR, receita DOUBLE, modalidade VARCHAR"),
                  ("ht", lambda: cadastur(con, fontes["cadastur"]), "b VARCHAR, n BIGINT, uhs BIGINT, leitos BIGINT"),
                  ("es", lambda: censo_superior(con, fontes["censo_sup"], trab, base), "b VARCHAR, ies BIGINT, pres BIGINT, ead BIGINT"),
                  ("of", lambda: ofertas_cvm(con, fontes["cvm_ofertas"], trab), "b VARCHAR, valor DOUBLE, ano INTEGER"),
                  ("av", lambda: anvisa(con, fontes["pasta"]), "b VARCHAR, cosm BIGINT, med BIGINT, saude BIGINT, san BIGINT, alim BIGINT"),
                  ("sf", lambda: sif(con, fontes["pasta"]), "b VARCHAR, n BIGINT, area VARCHAR, paises BIGINT"),
                  ("ee", lambda: aneel(con, fontes["pasta"]), "b VARCHAR, mw DOUBLE, usinas BIGINT, regime VARCHAR"),
                  ("li", lambda: linkedin(con, base), "b VARCHAR, size VARCHAR, url VARCHAR, founded INTEGER, via VARCHAR")]
        for nome, fn, cols in etapas:
            try:
                refs[nome] = fn() if fontes.get({"isp": "anatel", "ans": "ans_dc", "ht": "cadastur", "es": "censo_sup",
                                                 "of": "cvm_ofertas", "av": "pasta", "sf": "pasta", "ee": "pasta", "li": "pasta"}[nome]) else ""
            except Exception as e:  # noqa: BLE001 — uma fonte fora do ar não derruba as outras
                print(f"  {nome}: falhou ({e})", flush=True)
                refs[nome] = ""
            _tabela_vazia(con, nome, cols)
        eqc = ", ".join(f"CAST(eq.{k} AS SMALLINT) AS sd_eq_{k}" for k in EQUIP)
        tmp_out = str(saida) + ".tmp"
        r = lambda k: (refs.get(k) or "").replace("'", "")  # noqa: E731
        con.execute(f"""COPY (
            SELECT emp.b AS cnpj_basico,
                   CAST(sd.unidades AS INTEGER) AS sd_unidades, CAST(sd.n_prof AS INTEGER) AS sd_prof,
                   CAST(round(sd.horas / 40.0, 1) AS FLOAT) AS sd_fte, CAST(sd.leitos AS INTEGER) AS sd_leitos,
                   CASE WHEN sd.b IS NOT NULL THEN '{r('sd')}' END AS sd_ref, {eqc},
                   CAST(esc.n_esc AS INTEGER) AS ed_escolas, CAST(esc.mat AS INTEGER) AS ed_matriculas,
                   CAST(esc.doc AS INTEGER) AS ed_docentes, CAST(esc.func AS INTEGER) AS ed_funcionarios,
                   CASE WHEN esc.b IS NOT NULL THEN '{r('ed')}' END AS ed_ano,
                   CAST(tr.ativo AS TINYINT) AS tr_ativo, CAST(tr.equiparado AS TINYINT) AS tr_equiparado,
                   CAST(tr.desde AS SMALLINT) AS tr_desde, tr.cat AS tr_categoria,
                   CASE WHEN tr.b IS NOT NULL THEN '{r('tr')}' END AS tr_ref,
                   CAST(isp.pf AS INTEGER) AS isp_pf, CAST(isp.pj AS INTEGER) AS isp_pj, CASE WHEN isp.b IS NOT NULL THEN '{r('isp')}' END AS isp_ref,
                   ans.receita AS ans_receita, ans.modalidade AS ans_modalidade, CASE WHEN ans.b IS NOT NULL THEN '{r('ans')}' END AS ans_ano,
                   CAST(ht.n AS INTEGER) AS ht_n, CAST(ht.uhs AS INTEGER) AS ht_uhs, CAST(ht.leitos AS INTEGER) AS ht_leitos,
                   CASE WHEN ht.b IS NOT NULL THEN '{r('ht')}' END AS ht_ref,
                   CAST(es.ies AS INTEGER) AS es_ies, CAST(es.pres AS INTEGER) AS es_pres, CAST(es.ead AS INTEGER) AS es_ead,
                   CASE WHEN es.b IS NOT NULL THEN '{r('es')}' END AS es_ano,
                   of.valor AS of_valor, CAST(of.ano AS SMALLINT) AS of_ano,
                   CAST(av.cosm AS INTEGER) AS av_cosm, CAST(av.med AS INTEGER) AS av_med, CAST(av.saude AS INTEGER) AS av_saude,
                   CAST(av.san AS INTEGER) AS av_san, CAST(av.alim AS INTEGER) AS av_alim,
                   CAST(sf.n AS SMALLINT) AS sif_n, sf.area AS sif_area, CAST(sf.paises AS SMALLINT) AS sif_paises,
                   CAST(ee.mw AS FLOAT) AS ee_mw, CAST(ee.usinas AS SMALLINT) AS ee_usinas, ee.regime AS ee_regime,
                   li.size AS li_size, li.url AS li_url, CAST(li.founded AS SMALLINT) AS li_fundada, li.via AS li_via,
                   CASE WHEN li.b IS NOT NULL THEN '{r('li')}' END AS li_ref
            FROM emp LEFT JOIN sd ON sd.b = emp.b LEFT JOIN eq ON eq.b = emp.b LEFT JOIN esc ON esc.b = emp.b LEFT JOIN tr ON tr.b = emp.b
                 LEFT JOIN isp ON isp.b = emp.b LEFT JOIN ans ON ans.b = emp.b LEFT JOIN ht ON ht.b = emp.b
                 LEFT JOIN es ON es.b = emp.b LEFT JOIN of ON of.b = emp.b
                 LEFT JOIN av ON av.b = emp.b LEFT JOIN sf ON sf.b = emp.b LEFT JOIN ee ON ee.b = emp.b LEFT JOIN li ON li.b = emp.b
            WHERE COALESCE(sd.b, esc.b, tr.b, isp.b, ans.b, ht.b, es.b, of.b, av.b, sf.b, ee.b, li.b) IS NOT NULL
        ) TO '{tmp_out.replace(chr(39), chr(39) * 2)}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        os.replace(tmp_out, saida)
        s = str(saida).replace("'", "''")
        q = con.execute(f"""SELECT COUNT(*), COUNT(sd_prof), COUNT(ed_matriculas), COUNT(tr_ativo), COUNT(isp_ref), COUNT(ans_receita),
                COUNT(ht_uhs), COUNT(es_ano), COUNT(of_valor), COUNT(sd_eq_tc) FILTER (WHERE sd_eq_tc + sd_eq_rm + sd_eq_hemo + sd_eq_odonto + sd_eq_acel > 0),
                COUNT(av_cosm), COUNT(sif_n), COUNT(ee_mw), COUNT(li_size)
            FROM read_parquet('{s}')""").fetchone()
        info = dict(zip(["empresas", "saude", "escolas", "transporte", "internet", "planos", "hoteis", "faculdades", "divida_cvm",
                         "com_equipamento", "anvisa", "sif", "usinas", "linkedin"], q))
        info["segundos"] = round(time.time() - t0)
        print("  " + ", ".join(f"{k}: {v:,}" for k, v in info.items()), flush=True)
        return info
    finally:
        con.close()
        shutil.rmtree(trab, ignore_errors=True)


def _tentar(nome, fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        print(f"  {nome}: {e}", flush=True)
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="")
    ap.add_argument("--sem-cnes", action="store_true", help="pula a saúde (o CNES tem cerca de 750 MB)")
    ap.add_argument("--saida", default="")
    a = ap.parse_args()
    if a.base:
        base = Path(a.base)
    else:
        from app import config
        base = config.screening_base_path()
    if not base.is_file():
        raise SystemExit(f"base não encontrada: {base}")
    m = re.search(r"(\d{6})", base.stem)
    saida = Path(a.saida) if a.saida else base.parent / f"rfb_setores_{m.group(1) if m else _dt.date.today().strftime('%Y%m')}.parquet"
    pasta = Path(tempfile.gettempdir()) / "rfb_setores_fontes"
    pasta.mkdir(parents=True, exist_ok=True)
    hoje = _dt.date.today()
    f: dict = {}

    def primeiro(nome, urls_dest):
        for url, dest in urls_dest:
            if dest.exists() and dest.stat().st_size > 1000:
                return dest
        for url, dest in urls_dest:
            r = _tentar(nome, lambda: baixar(url, dest, timeout=3600))
            if r:
                return r
        return None
    f["censo"] = primeiro("Censo Escolar", [(CENSO.format(ano=y), pasta / f"censo_{y}.zip") for y in (hoje.year - 1, hoje.year - 2)])
    f["censo_sup"] = primeiro("Censo Superior", [(CENSO_SUP.format(ano=y), pasta / f"censo_sup_{y}.zip") for y in (hoje.year - 1, hoje.year - 2, hoje.year - 3)])

    def rntrc():
        with urllib.request.urlopen(urllib.request.Request(ANTT_API, headers=UA), timeout=60) as r:
            res = [x for x in json.loads(r.read().decode("utf-8"))["result"]["resources"] if (x.get("format") or "").upper() == "CSV"]
        url = res[-1]["url"]
        return baixar(url, pasta / Path(url).name)
    f["rntrc"] = _tentar("RNTRC", rntrc)
    if not a.sem_cnes:
        meses = [(hoje.replace(day=1) - _dt.timedelta(days=28 * k)).strftime("%Y%m") for k in range(1, 4)]
        f["cnes"] = primeiro("CNES", [(CNES.format(mes=mm), pasta / f"cnes_{mm}.zip") for mm in meses])
    f["anatel"] = primeiro("Anatel", [(ANATEL, pasta / "anatel_blf.zip")])
    f["ans_cadop"] = primeiro("ANS operadoras", [(ANS_CADOP, pasta / "ans_cadop.csv")])
    f["ans_dc"] = primeiro("ANS balanços", [(ANS_DC.format(ano=y), pasta / f"ans_4T{y}.zip") for y in (hoje.year - 1, hoje.year - 2)])

    def cad():
        with urllib.request.urlopen(urllib.request.Request(CADASTUR_API, headers=UA), timeout=60) as r:
            res = [x for x in json.loads(r.read().decode("utf-8"))["result"]["resources"] if (x.get("format") or "").upper() in ("XLSX", "CSV")]
        url = res[-1]["url"]
        return baixar(url, pasta / ("cadastur_" + Path(url).name))
    f["cadastur"] = next(iter(sorted(pasta.glob("cadastur_*.xlsx"))), None) or _tentar("Cadastur", cad)
    f["cvm_ofertas"] = primeiro("CVM ofertas", [(CVM_OFERTAS, pasta / "cvm_ofertas.zip")])
    for n in ANVISA_ARQ:
        primeiro(f"ANVISA {n.lower()}", [(ANVISA.format(n=n), pasta / f"anvisa_{n.lower()}.csv")])
    primeiro("SIF registrados", [(SIF_REG, pasta / "mapa_sif_registrados.csv")])
    primeiro("SIF habilitados", [(SIF_HAB, pasta / "mapa_sif_habilitados.csv")])
    primeiro("ANEEL agentes", [(ANEEL_AG, pasta / "aneel_agentes.csv")])
    primeiro("ANEEL usinas", [(ANEEL_SIGA, pasta / "aneel_siga.csv")])
    f["pasta"] = pasta
    if not f.get("rntrc"):
        antigos = sorted(base.parent.glob("rfb_setores_*.parquet"))
        f["setores_antigo"] = antigos[-1] if antigos else None
    if not f.get("censo"):
        raise SystemExit("o Censo Escolar é obrigatório (não consegui baixar)")
    print(f"Base: {base.name} · saída: {saida}", flush=True)
    montar(base, f, saida)
    print(f"ok: {saida} ({saida.stat().st_size / 1e6:.1f} MB)", flush=True)


if __name__ == "__main__":
    main()
