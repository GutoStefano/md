@echo off
title BatisAnalyser - Conectar Claude
setlocal enabledelayedexpansion
rem localiza a versao mais recente do motor do Claude
set "CLI="
for /f "delims=" %%i in ('dir /b /o-n "%APPDATA%\Claude\claude-code\*" 2^>nul') do (
  if not defined CLI set "CLI=%APPDATA%\Claude\claude-code\%%i\claude.exe"
)
if not exist "%CLI%" (
  echo Nao encontrei o Claude Code. Abra o app do Claude Desktop e tente de novo.
  pause & exit /b 1
)

echo ============================================================
echo  CONECTAR A SUA CONTA DO CLAUDE (uma unica vez)
echo ============================================================
echo  1) Vai abrir o navegador: faca login e autorize.
echo  2) Nao precisa copiar nada.
echo  3) Quando aparecer "logged in", volte ao app e clique
echo     "Verificar conexao".
echo ============================================================
echo.
"%CLI%" auth login --claudeai
echo.
echo ^>^>^> Pronto. Volte ao app e clique "Verificar conexao".
echo.
pause
