@echo off
title BatisAnalyser - Conector Claude Desktop
echo Instalando o conector do BatisAnalyser no app do Claude Desktop...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_mcp.ps1"
echo.
pause
