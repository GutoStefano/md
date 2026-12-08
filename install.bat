@echo off
title BatisAnalyser - Instalacao
echo Instalando o BatisAnalyser. Isso pode levar alguns minutos na primeira vez...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1"
echo.
pause
