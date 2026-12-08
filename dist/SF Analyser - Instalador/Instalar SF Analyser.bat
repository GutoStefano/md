@echo off
title Instalar SF Analyser
echo ============================================
echo    SF Analyser - Instalador
echo ============================================
echo.
echo Isto vai instalar o SF Analyser neste computador
echo e criar o atalho na Area de Trabalho.
echo.
pause
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer.ps1" -Source "%~dp0BatisAnalyser.exe"
if errorlevel 1 (
  echo.
  echo Ocorreu um erro na instalacao.
  pause
  exit /b 1
)
echo.
echo Instalacao concluida. Esta janela vai fechar.
timeout /t 4 >nul
