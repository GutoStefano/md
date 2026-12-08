@echo off
REM Roda a suite de testes com o runtime embeddable (zero dependencias extras).
REM Usa unittest da stdlib — nao precisa instalar pytest.
setlocal
set PY=%LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe
if not exist "%PY%" set PY=python
"%PY%" -m unittest discover -s "%~dp0tests" -t "%~dp0" -v
endlocal
