@echo off
rem Build PROTEGIDO do MergeDesk.exe (padrao desde 21/10/2026):
rem   modulos do app compilados para codigo de maquina (Nuitka), JavaScript ofuscado e PyInstaller com bootloader proprio.
rem   Detalhes em scripts\build_protegido.py. O build antigo (sem protecao) ficou em scripts\build_exe_simples.bat.
setlocal
cd /d "%~dp0.."
"%LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe" "%CD%\scripts\build_protegido.py" || (echo FALHOU & pause & exit /b 1)
echo.
echo Pronto: dist\MergeDesk.exe
pause
