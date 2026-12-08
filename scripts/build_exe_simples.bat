@echo off
rem Rebuilds BatisAnalyser.exe (the desktop app).
rem Builds OFF OneDrive (avoids file locks) then copies the result to dist\.
rem Requires the dev runtime + pyinstaller:
rem   %LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe -m pip install pyinstaller
setlocal
set "PYEXE=%LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe"
set "B=%LOCALAPPDATA%\BatisAnalyser\_build"
cd /d "%~dp0.."
"%PYEXE%" "%CD%\scripts\sync_version_info.py"
rem Bootloader compilado por nos a partir do codigo do PyInstaller 6.22.2: o padrao do pip e o mesmo
rem de muito malware e dispara falso positivo em antivirus. Ver scripts\bootloader-6.22.2\README.txt.
"%PYEXE%" "%CD%\scripts\usar_bootloader.py" || exit /b 1
"%PYEXE%" -m PyInstaller --onefile --noconsole --name BatisAnalyser --noconfirm --clean ^
  --icon "%CD%\assets\batis_icon.ico" ^
  --version-file "%CD%\version_info.txt" ^
  --distpath "%B%\dist" --workpath "%B%\work" --specpath "%B%" ^
  --add-data "%CD%\assets\PIM_Template.pptx;assets" ^
  --add-data "%CD%\assets\Scorecard_Template.pptx;assets" ^
  --add-data "%CD%\assets\ibge_receita_po.json;assets" ^
  --add-data "%CD%\assets\cnae_classes.json;assets" ^
  --add-data "%CD%\assets\cnae_subclasses.json;assets" ^
  --add-data "%CD%\assets\rfb_municipios.json;assets" ^
  --add-data "%CD%\assets\fonts;assets\fonts" ^
  --add-data "%CD%\templates;templates" ^
  --add-data "%CD%\static;static" ^
  --hidden-import mcp_server --hidden-import mcp.server.stdio --hidden-import mcp.types ^
  --collect-submodules uvicorn --collect-data pptx ^
  --collect-all duckdb --collect-all pyarrow --collect-all pandas --collect-all rapidfuzz ^
  --hidden-import openpyxl --collect-submodules openpyxl ^
  --hidden-import cryptography.hazmat.primitives.asymmetric.ed25519 --collect-submodules cryptography ^
  --collect-all webview --collect-all pythonnet --collect-all clr_loader ^
  --hidden-import bottle --hidden-import proxy_tools --hidden-import clr ^
  --hidden-import webview.platforms.edgechromium ^
  --hidden-import app.pe_deals --hidden-import app.legal --hidden-import app.updater --hidden-import app.ai --hidden-import app.analyze --hidden-import anthropic ^
  --hidden-import app.home --hidden-import app.pubdata --hidden-import app.scoring --hidden-import app.rfb_download --hidden-import app.team_cloud --hidden-import app.pipeline --hidden-import app.pipeline_report --hidden-import app.investors --hidden-import app.buyers --hidden-import app.qa ^
  --hidden-import pytesseract ^
  --exclude-module typer --exclude-module tkinter ^
  batis_exe.py
if not exist dist mkdir dist
copy /y "%B%\dist\BatisAnalyser.exe" "dist\BatisAnalyser.exe"
echo.
echo Pronto: dist\BatisAnalyser.exe
pause
