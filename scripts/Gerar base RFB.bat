@echo off
title Gerar base de empresas (RFB) - BatisAnalyser
echo ============================================================
echo   Gerar a base de empresas da Receita para a Prospeccao
echo ============================================================
echo.
echo  - Baixa ~5 GB da Receita (precisa de internet no Brasil).
echo  - Usa varios GB temporarios e leva de 30 a 90 minutos.
echo  - NAO feche esta janela ate aparecer a palavra "Pronto".
echo.
pause

set "PYEXE=%LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe"
set "SCRIPT=%~dp0rfb_ingest.py"

echo.
echo Rodando... o progresso do download aparece abaixo. Aguarde.
echo.
"%PYEXE%" "%SCRIPT%"

echo.
echo ============================================================
echo   Terminou.
echo   - Se apareceu "Pronto: ...rfb_base.parquet" acima, deu certo:
echo     abra o BatisAnalyser e va na aba Prospeccao.
echo   - Se apareceu algum erro, tire um PRINT desta janela e me mande.
echo ============================================================
echo.
pause
