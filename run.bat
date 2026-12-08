@echo off
title BatisAnalyser
set "PYEXE=%LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe"

if not exist "%PYEXE%" (
  echo Runtime nao encontrado. Rode install.bat primeiro.
  echo.
  pause
  exit /b 1
)

cd /d "%~dp0"
echo BatisAnalyser rodando em http://127.0.0.1:8765
echo O navegador abrira automaticamente. Feche esta janela para encerrar.
echo.
"%PYEXE%" "%~dp0serve.py"

pause
