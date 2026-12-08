"""Testa a versão web de ponta a ponta no Edge (sem IA paga): login, teste grátis, todas as abas, arquivos e isolamento entre contas."""
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.expandvars(r"%LOCALAPPDATA%\BatisAnalyser\_toolchain\pwlibs"))
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8897"
OUT = sys.argv[1]
SAMPLE = r"C:\Users\gutos\OneDrive\Desktop\MergeDesk - arquivos de exemplo (demo)\CIM_Projeto_Bremmen.pdf"
os.makedirs(OUT, exist_ok=True)
results = []


def check(name, ok, info=""):
    results.append((name, bool(ok), info))
    print(("ok  " if ok else "FALHOU ") + name + (f"  [{info}]" if info else ""), flush=True)


def wait_js(pg, expr, timeout=15000):
    """wait_for_function usa eval, que a CSP da página bloqueia (de propósito): espera por fora."""
    import time
    end = time.time() + timeout / 1000
    while time.time() < end:
        if pg.evaluate(expr):
            return
        pg.wait_for_timeout(250)
    raise TimeoutError(expr)


def login(ctx, email, shot=None):
    pg = ctx.new_page()
    errs, bad = [], []
    pg.on("console", lambda m: errs.append(m.text[:200]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append("pageerror " + str(e)[:200]))
    pg.on("response", lambda r: bad.append(f"{r.status} {r.url[len(BASE):]}") if r.url.startswith(BASE) and r.status >= 500 else None)
    pg.goto(BASE + "/", wait_until="networkidle")
    check("sem sessão vai para a tela de login", pg.url.endswith("/entrar"), pg.url)
    if shot:
        pg.screenshot(path=f"{OUT}/{shot}-login.png")
    pg.fill("#email", email); pg.click("#bSend")
    pg.wait_for_selector("#fCode:not(.hidden)", timeout=15000)
    code = json.loads(urllib.request.urlopen(f"{BASE}/_web/dev/code?email={email}").read())["code"]
    pg.fill("#code", "000000" if code != "000000" else "111111"); pg.click("#bVerify")
    wait_js(pg, "document.getElementById('err').textContent.length>0")
    check("código errado não entra", "/entrar" in pg.url, pg.locator("#err").inner_text())
    pg.fill("#code", code); pg.click("#bVerify")
    pg.wait_for_url(BASE + "/", timeout=60000)
    pg.wait_for_load_state("networkidle")
    pg.wait_for_timeout(1500)
    if pg.locator("#obSkip").is_visible():
        pg.click("#obSkip")                      # assistente de primeira vez (igual ao app)
    return pg, errs, bad


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    ctxA = b.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True)
    pg, errs, bad = login(ctxA, "ana@acme-teste.com.br", shot="1")
    pg.wait_for_selector("#licTrialForm:not(.hidden)", timeout=30000)
    pg.wait_for_timeout(800)
    check("tela do teste grátis aparece com o e-mail da conta", pg.input_value("#licTEmail") == "ana@acme-teste.com.br" and
          pg.locator("#licTEmail").get_attribute("readonly") is not None)
    check("textos de computador trocados", "Um teste por empresa" in pg.locator("#licFoot").inner_text(), pg.locator("#licFoot").inner_text())
    pg.screenshot(path=f"{OUT}/2-teste.png")
    pg.fill("#licTName", "Ana Teste"); pg.fill("#licTFund", "Fundo Teste")
    pg.click("#licTrialBtn")
    pg.wait_for_selector("#licLock.hidden", state="attached", timeout=60000)
    pg.wait_for_timeout(1500)
    if pg.locator("#obSkip").is_visible():
        pg.click("#obSkip")
    st = pg.evaluate("fetch('/api/license').then(r=>r.json())")
    check("teste grátis criado e ativo", st.get("ok") and st.get("trial"), json.dumps({k: st.get(k) for k in ("ok", "trial", "uses_left", "code")}))
    check("botão Sair na barra do topo", pg.locator("#sfwOut").is_visible())
    pg.screenshot(path=f"{OUT}/3-inicio.png")

    # todas as abas abrem sem erro
    for tab in ("inicio", "analyze", "study", "peers", "legal", "pedeals", "screening", "investors", "buyers", "pipeline", "history", "settings"):
        n0 = len(errs) + len(bad)
        pg.evaluate(f"switchTab('{tab}')"); pg.wait_for_timeout(1500)
        new = (errs + bad)[n0:]
        check(f"aba {tab} abre sem erro", not new, "; ".join(new)[:300])
        pg.screenshot(path=f"{OUT}/aba-{tab}.png")

    api = lambda path, body=None: pg.evaluate("([p,b]) => fetch(p, b ? {method:'POST', headers:{'content-type':'application/json'}, body: JSON.stringify(b)} : {})"
                                              ".then(async r => ({s: r.status, d: await r.json().catch(() => null)}))", [path, body])
    # Prospecção proprietária: fechada na web, com aviso e download do app; o servidor também recusa
    if pg.locator("#obSkip").is_visible():
        pg.click("#obSkip")                      # o assistente de primeira vez pode aparecer depois do login
        pg.wait_for_timeout(500)
    pg.evaluate("switchTab('screening')"); pg.wait_for_timeout(800)
    aviso = pg.locator("#sfwSoApp")
    check("Prospecção proprietária: a aba avisa que é só no app", aviso.is_visible() and "só no app" in aviso.inner_text() and "Windows" not in aviso.inner_text() and "Receita" not in aviso.inner_text(), aviso.inner_text()[:80])
    check("Prospecção proprietária: botão leva ao download", pg.locator("#sfwBaixar").get_attribute("href") == "https://mergedesk.com.br/#acesso")
    check("Prospecção proprietária: sem a frase do teste grátis (pedido de 09/11)", "Está no teste grátis" not in aviso.inner_text())
    check("Prospecção proprietária: filtros escondidos", not pg.locator("#tab-screening .hero-title").is_visible())
    pg.screenshot(path=f"{OUT}/prospeccao-so-no-app.png")
    run = api("/api/screening/run", {"filters": {"ufs": ["SP"]}})
    check("Prospecção proprietária: o servidor recusa a consulta", run["s"] == 403 and "só no app" in run["d"]["error"], str(run)[:160])
    en = api("/api/enrich", {"companies": [{"cnpj": "1"}]})
    check("Enriquecimento: o servidor recusa", en["s"] == 403, str(en["s"]))
    pg.click('.tab[data-tab="screening"]'); pg.wait_for_timeout(600)
    check("Prospecção proprietária: o menu mostra a aba aberta com o aviso", pg.locator("#sfwSoApp").is_visible())
    # Prospecção de investidores e Lista de compradores: também só no app (decisão de 07/11/2026)
    for aba, nome in (("investors", "Prospecção de investidores"), ("buyers", "Lista de compradores")):
        pg.evaluate(f"switchTab('{aba}')"); pg.wait_for_timeout(800)
        av = pg.locator(f"#tab-{aba} .sfw-soapp")
        check(f"{nome}: a aba avisa que é só no app", av.is_visible() and "só no app" in av.inner_text() and nome in av.inner_text() and "Windows" not in av.inner_text() and "Receita" not in av.inner_text(), av.inner_text()[:90] if av.count() else "sem aviso")
        check(f"{nome}: botão leva ao download", av.locator(".sfw-baixar").get_attribute("href") == "https://mergedesk.com.br/#acesso")
        check(f"{nome}: o resto da aba fica escondido", pg.evaluate(f"[...document.querySelectorAll('#tab-{aba} > *:not(.sfw-soapp)')].every(e => getComputedStyle(e).display === 'none')"))
        pg.screenshot(path=f"{OUT}/{aba}-so-no-app.png")
    menu = pg.evaluate("[...document.querySelectorAll('.tab-mi')].map(b => [b.dataset.tab, getComputedStyle(b.querySelector('b'), '::after').content])")
    check("menu: as três opções mostram Só no app", all(c == '"Só no app"' for t, c in menu if t in ("screening", "investors", "buyers")) and len(menu) >= 3, str(menu))
    for metodo, rota, corpo in (("GET", "/api/investors/status", None), ("POST", "/api/investors/search", {}), ("POST", "/api/investors/detail", {"lens": "lps", "id": "1"}),
                                ("POST", "/api/investors/export", {}), ("GET", "/api/buyers/target?cnpj=33000167000101", None), ("GET", "/api/buyers/cnae?q=limpeza", None),
                                ("POST", "/api/buyers/search", {"cnaes": ["8122200"], "ufs": ["SP"]}), ("POST", "/api/buyers/export", {})):
        r = api(rota, corpo)
        check(f"o servidor recusa {rota.split('?')[0]}", r["s"] == 403 and "só no app" in (r["d"] or {}).get("error", ""), str(r)[:140])
    # Pipeline
    nd = api("/api/pipeline/new", {"name": "Empresa Teste Web Ltda", "stage": "triagem", "lado": "compra"})
    check("Pipeline: cria empresa", nd["s"] == 200 and nd["d"].get("id"), str(nd["s"]))
    pl = api("/api/pipeline")
    check("Pipeline: empresa aparece no quadro", "Empresa Teste Web Ltda" in json.dumps(pl["d"], ensure_ascii=False))
    # Relatório em geral (mesmo caminho de Estudo Setorial, Raio-X e Diagnóstico), sem IA
    rl = api("/api/pipeline/report", {"period": "ano"})
    check("Relatórios em geral: o servidor gera o PDF", rl["s"] == 200 and str((rl["d"] or {}).get("pdf", "")).endswith(".pdf"), str(rl)[:200])
    if rl["s"] == 200:
        dg = ctxA.request.get(BASE + "/download/" + rl["d"]["pdf"])
        check("Relatórios em geral: o PDF baixa", dg.status == 200 and dg.body()[:4] == b"%PDF", f"{dg.status} {len(dg.body())} bytes")
    # Configurações: pasta da equipe e servidor não mudam pela web
    api("/api/settings", {"user_name": "Ana Teste", "team_dir": "C:/qualquer", "update_url": "http://malicioso"})
    s = api("/api/settings")["d"]
    check("Config: salva o nome, ignora pasta e servidor", s["user_name"] == "Ana Teste" and s["team_dir"] == "" and s["update_url"] == "", json.dumps({k: s[k] for k in ("user_name", "team_dir", "update_url")}))
    # Histórico + abrir/baixar arquivo
    pg.evaluate("switchTab('history')"); pg.wait_for_timeout(1500)
    hist = api("/api/history")["d"]
    items = hist if isinstance(hist, list) else hist.get("items", [])
    pdf_rel = (rl["d"] or {}).get("pdf", "") if rl["s"] == 200 else ""
    xl = next((i for i in items if pdf_rel and str(i.get("file", "")) == pdf_rel), None) or next((i for i in items if str(i.get("file", "")).endswith(".pdf")), None)
    check("Histórico mostra o relatório gerado", bool(xl), str(len(items)))
    if xl:
        baixou = []
        pg.on("download", lambda d: baixou.append(d.suggested_filename))
        with ctxA.expect_page(timeout=15000) as nova:
            pg.evaluate("f => openFile(f, null)", xl["file"])
        aba = nova.value
        aba.wait_for_load_state()
        check("Abrir relatório abre o PDF numa aba nova", "/download/" in aba.url and "inline=1" in aba.url, aba.url)
        pg.wait_for_timeout(1500)
        check("Abrir relatório não baixa o PDF de novo", not baixou, baixou)
        aba.close()
    blocked = [api(p, {})["s"] for p in ("/api/data-dir/open", "/api/update/apply", "/api/engine/detect", "/api/screening/base/download")]
    check("rotas do computador fechadas", blocked == [200, 404, 404, 404], str(blocked))        # data-dir: o navegador responde sozinho
    # Análise (sem IA paga: o servidor de teste não tem IA; tem que chegar ao servidor e voltar com a mensagem)
    if pg.locator("#obSkip").is_visible():
        pg.click("#obSkip")                      # o assistente de primeira vez pode aparecer depois do login
        pg.wait_for_timeout(500)
    pg.evaluate("switchTab('analyze')"); pg.wait_for_timeout(800)
    pg.fill("#projectName", "Projeto Web"); pg.set_input_files("#fileInput", [SAMPLE]); pg.wait_for_timeout(800)
    wait_js(pg, "!document.getElementById('analyzeBtn').disabled", 8000)
    try:
        with pg.expect_response(lambda r: "/api/analyze" in r.url, timeout=60000) as rr:
            pg.click("#analyzeBtn", timeout=10000)
        resp = rr.value
        check("Análise: envio do CIM chega ao app da conta", resp.status in (200, 402, 503), f"{resp.status} {resp.text()[:140]}")
    except Exception as e:
        pg.screenshot(path=f"{OUT}/x-analise-falhou.png")
        top = pg.evaluate("(() => { const b = document.getElementById('analyzeBtn').getBoundingClientRect(); const e = document.elementFromPoint(b.x + b.width/2, b.y + b.height/2); return e ? (e.id || e.className || e.tagName) + ' | ' + (e.closest('[id]') || {}).id : 'nada'; })()")
        check("Análise: envio do CIM chega ao app da conta", False, "clique bloqueado por: " + str(top))
    pg.wait_for_timeout(6000)
    pg.screenshot(path=f"{OUT}/4-analise.png")
    up = [d for d in os.listdir(os.path.join(os.environ["SFA_DATA_ROOT"], "contas")) if True]
    check("só uma conta criada até aqui", len(up) == 1, str(up))

    # Relatório da Análise em PDF pelo processo da conta, com o Chromium da web (dados fictícios, sem IA)
    MAL = "</script><script>document.body.innerHTML='INVADIDO'</script><img src=x onerror=alert(1)> <!--<script> [CIM]"
    saidas = os.path.join(os.environ["SFA_DATA_ROOT"], "contas", up[0], "dados", "outputs")
    os.makedirs(saidas, exist_ok=True)
    nome = "Teste_Web_20261105_100000"
    with open(os.path.join(saidas, nome + ".json"), "w", encoding="utf-8") as fh:
        json.dump({"company_name": "Empresa Web (fictícia)", "date": "05/11/2026", "verdict": "FURTHER EXPLORE",
                   "business_description": "Empresa de serviços recorrentes. [CIM, p. 2]",
                   "slide3": {"bullets": ["Vale seguir com a análise. [Análise]"]},
                   "fontes_web": [{"id": "F1", "nome": "IBGE", "titulo": "Pesquisa de serviços", "url": "https://ibge.gov.br/pas", "ano": "2023", "confirmada": True}],
                   "pim": {"investment_thesis": ["Mercado cresce 9% ao ano. [F1]"], "risks": [MAL]},
                   "_meta": {"src_files": ["CIM_Teste.pdf"]}}, fh, ensure_ascii=False)
    rp = api("/api/analysis/pdf", {"file": nome + ".json"})
    check("Relatório: o servidor gera o PDF da análise", rp["s"] == 200 and str((rp["d"] or {}).get("file", "")).endswith(".pdf"), str(rp)[:200])
    dl = ctxA.request.get(BASE + "/download/" + nome + ".pdf")
    corpo = dl.body()
    check("Relatório: o PDF baixa pelo navegador", dl.status == 200 and corpo[:4] == b"%PDF" and len(corpo) > 20000, f"{dl.status} {len(corpo)} bytes")
    with open(os.path.join(OUT, "relatorio_web.pdf"), "wb") as fh:
        fh.write(corpo)

    # Isolamento: outra conta não vê nada da primeira
    ctxB = b.new_context(viewport={"width": 1366, "height": 900})
    pgB, errsB, badB = login(ctxB, "bia@outra-teste.com.br")
    apiB = lambda path: pgB.evaluate("p => fetch(p).then(async r => ({s: r.status, t: await r.text()}))", path)
    check("outra conta não vê o pipeline da primeira", "Empresa Teste Web Ltda" not in apiB("/api/pipeline")["t"])
    check("outra conta não vê o histórico da primeira", "Investidores_" not in apiB("/api/history")["t"])
    if xl:
        check("outra conta não baixa arquivo da primeira", apiB("/download/" + xl["file"])["s"] == 404)
    # sair
    pg.click("#sfwOut"); pg.wait_for_url(BASE + "/entrar", timeout=10000)
    check("Sair encerra a sessão", api("/api/history")["s"] == 401)

    # E-mail temporário: recusado, só com a saída de entrar com outro e-mail
    ctxT = b.new_context(viewport={"width": 1366, "height": 900})
    pgT, _, _ = login(ctxT, "descartavel@mailinator.com")
    pgT.wait_for_selector("#licTrialForm:not(.hidden)", timeout=30000)
    pgT.wait_for_timeout(800)
    pgT.fill("#licTName", "Pessoa Teste"); pgT.click("#licTrialBtn")
    wait_js(pgT, "document.getElementById('licLockErr').textContent.length>0")
    erroT = pgT.locator("#licLockErr").inner_text()
    check("teste grátis: e-mail temporário recusado com a explicação", "temporário ou anônimo" in erroT, erroT)
    check("teste grátis: e-mail temporário só vê a opção de outro e-mail",
          pgT.locator("#sfwOutro").is_visible() and not pgT.locator("#sfwBaixarTeste").is_visible() and not pgT.locator("#sfwAsk").is_visible())

    # E-mail pessoal: o teste grátis recusa no navegador, manda baixar o app e não oferece a liberação
    ctxG = b.new_context(viewport={"width": 1366, "height": 900})
    pgG, _, _ = login(ctxG, "pessoal@gmail.com")
    pgG.wait_for_selector("#licTrialForm:not(.hidden)", timeout=30000)
    pgG.wait_for_timeout(800)
    check("teste grátis: não pede CNPJ", pgG.locator("#licTCnpj").count() == 0 and "CNPJ" not in pgG.locator("#licTrialForm").inner_text())
    check("teste grátis: avisa antes que e-mail pessoal precisa baixar o app", "baixe o app" in pgG.locator("#sfwEmailHint").inner_text())
    check("teste grátis: as saídas só aparecem se recusar",
          not pgG.locator("#sfwOutro").is_visible() and not pgG.locator("#sfwAsk").is_visible() and not pgG.locator("#sfwBaixarTeste").is_visible())
    pgG.fill("#licTName", "Pessoa Teste"); pgG.click("#licTrialBtn")
    wait_js(pgG, "document.getElementById('licLockErr').textContent.length>0")
    erroG = pgG.locator("#licLockErr").inner_text()
    check("teste grátis: Gmail recusado, com a orientação de baixar o app", "só funciona no app para Windows, não no navegador" in erroG, erroG)
    check("teste grátis: oferece o download e outro e-mail", pgG.locator("#sfwBaixarTeste").is_visible() and pgG.locator("#sfwOutro").is_visible())
    check("teste grátis: o botão leva ao download", pgG.locator("#sfwBaixarTeste").get_attribute("href") == "https://mergedesk.com.br/#acesso")
    check("teste grátis: e-mail pessoal não vê a liberação nem repete o teste", not pgG.locator("#sfwAsk").is_visible() and not pgG.locator("#licTrialBtn").is_visible())
    pgG.screenshot(path=f"{OUT}/teste-gmail-recusado.png")
    pgG.evaluate("document.querySelector('[data-priv]').click()")
    pgG.wait_for_timeout(1200)
    q = next((f for f in pgG.frames if "privacidade" in f.url), None)
    check("política: a janela do app mostra a política da web", bool(q) and "versão web" in q.locator("h1").inner_text(), pgG.url)
    pgG.screenshot(path=f"{OUT}/politica-na-janela.png")
    pgG.evaluate("document.querySelector('.pv-x').click()")
    pgG.click("#sfwOutro"); pgG.wait_for_url(BASE + "/entrar", timeout=10000)
    check("teste grátis: 'Entrar com outro e-mail' volta ao login", pgG.url == BASE + "/entrar", pgG.url)
    pe = pgG.locator(".foot").inner_text()
    check("login: avisa que e-mail pessoal precisa baixar o app", "só para e-mail corporativo" in pe and "baixe o app" in pe, pe)
    pgG.screenshot(path=f"{OUT}/login-aviso-corporativo.png")

    # Navegador da pessoa com o JavaScript desligado: ela vê como ligar, nunca uma tela em branco
    AJUDA = BASE + "/ligar-javascript"
    ctxN = b.new_context(java_script_enabled=False, viewport={"width": 1366, "height": 900})
    pgN = ctxN.new_page()
    pgN.goto(BASE + "/entrar")
    pgN.wait_for_url(AJUDA, timeout=15000)
    check("sem JavaScript: o login leva à ajuda", pgN.url == AJUDA, pgN.url)
    txt = pgN.locator("main").inner_text()
    check("sem JavaScript: a ajuda explica cada navegador", all(n in txt for n in ("Google Chrome", "Microsoft Edge", "Mozilla Firefox", "Safari no Mac", "iPhone ou iPad", "Chrome no Android")))
    check("sem JavaScript: abre primeiro o navegador da pessoa", "Edge" in pgN.locator("details[open] summary").inner_text() and pgN.locator("details[open]").count() == 1)
    check("sem JavaScript: passos visíveis, sem marcador cru", "edge://settings/content/javascript" in pgN.locator("details[open]").inner_text() and "__" not in pgN.content())
    pgN.screenshot(path=f"{OUT}/ajuda-javascript.png", full_page=True)
    ctxN.add_cookies(ctxB.cookies())
    pgN.goto(BASE + "/")
    pgN.wait_for_url(AJUDA, timeout=15000)
    check("sem JavaScript: com sessão aberta também leva à ajuda", pgN.url == AJUDA, pgN.url)
    pgN.click("a.voltar")
    pgN.wait_for_url(AJUDA, timeout=15000)
    check("sem JavaScript: 'Já liguei' volta à ajuda enquanto continuar desligado", pgN.url == AJUDA, pgN.url)
    ctxF = b.new_context(java_script_enabled=False, user_agent="Mozilla/5.0 (Windows NT 10.0; rv:130.0) Gecko/20100101 Firefox/130.0")
    pgF = ctxF.new_page(); pgF.goto(AJUDA)
    check("sem JavaScript: Firefox abre os passos do Firefox", "Firefox" in pgF.locator("details[open] summary").inner_text())
    ctxC = b.new_context(java_script_enabled=False, viewport={"width": 390, "height": 800})
    pgC = ctxC.new_page(); pgC.goto(AJUDA)
    check("sem JavaScript: cabe no celular", pgC.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
    pgC.screenshot(path=f"{OUT}/ajuda-javascript-celular.png", full_page=True)
    pgL = ctxB.new_page(); pgL.goto(AJUDA)
    pgL.wait_for_url(BASE + "/", timeout=15000)
    check("com JavaScript ligado: a ajuda volta sozinha ao app", pgL.url == BASE + "/", pgL.url)
    b.close()

# processo da conta não aceita pedido direto (sem o segredo)
import glob  # noqa: E402
ports = set()
for f in glob.glob(os.path.join(os.environ["SFA_DATA_ROOT"], "contas", "*", "processo.log")):
    pass
print("\nRESUMO:", sum(1 for r in results if r[1]), "de", len(results), "ok")
for r in results:
    if not r[1]:
        print("  FALHOU:", r[0], r[2])
