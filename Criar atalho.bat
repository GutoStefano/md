@echo off
rem Cria um atalho do BatisAnalyser (com a logo) na Area de Trabalho.
set "EXE=%~dp0BatisAnalyser.exe"
if not exist "%EXE%" set "EXE=%~dp0dist\BatisAnalyser.exe"
if not exist "%EXE%" (
  echo BatisAnalyser.exe nao encontrado nesta pasta.
  pause & exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d=[Environment]::GetFolderPath('Desktop'); $w=New-Object -ComObject WScript.Shell; $l=$w.CreateShortcut((Join-Path $d 'BatisAnalyser.lnk')); $l.TargetPath='%EXE%'; $l.WorkingDirectory=(Split-Path '%EXE%'); $l.IconLocation='%EXE%,0'; $l.Description='BatisAnalyser - Scorecard + PIM (Batis Capital)'; $l.Save()"
echo.
echo Atalho criado na Area de Trabalho com a logo da Batis.
pause
