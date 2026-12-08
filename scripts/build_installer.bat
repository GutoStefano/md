@echo off
rem Gera o instalador assistente do MergeDesk: dist\MergeDesk_Setup.exe
rem Faz tudo: instala PyInstaller e Inno Setup se faltarem, builda o exe e compila o setup.
setlocal enabledelayedexpansion
cd /d "%~dp0.."
set "PYEXE=%LOCALAPPDATA%\BatisAnalyser\runtime\python\python.exe"

echo ============================================
echo   Etapa 0/3 - Ferramentas
echo ============================================
"%PYEXE%" -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
  echo Instalando o PyInstaller ^(uma vez^)...
  "%PYEXE%" -m pip install pyinstaller
)

set "ISCC="
for %%P in (
  "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
  "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
  "%ProgramFiles%\Inno Setup 6\ISCC.exe"
) do if exist "%%~P" set "ISCC=%%~P"
where ISCC.exe >nul 2>&1 && for /f "delims=" %%I in ('where ISCC.exe') do set "ISCC=%%I"
if not defined ISCC (
  echo Inno Setup nao encontrado. Baixando o oficial ^(gratis, GitHub^)...
  powershell -NoProfile -Command "try{ Invoke-WebRequest -Uri 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_3/innosetup-6.7.3.exe' -OutFile $env:TEMP'\innosetup_sf.exe' -UseBasicParsing } catch { exit 1 }"
  if exist "%TEMP%\innosetup_sf.exe" (
    echo Instalando o Inno Setup ^(por-usuario, sem admin^)...
    "%TEMP%\innosetup_sf.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /SP-
    for %%P in ("%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe") do if exist "%%~P" set "ISCC=%%~P"
  )
)
if not defined ISCC (
  echo.
  echo Nao consegui preparar o Inno Setup automaticamente.
  echo Instale manualmente ^(gratis^): https://jrsoftware.org/isdl.php  e rode este .bat de novo.
  pause & exit /b 1
)
echo Inno Setup: "%ISCC%"

echo.
echo ============================================
echo   Etapa 1/3 - Gerando o executavel
echo ============================================
call "%~dp0build_exe.bat" <nul
if not exist "dist\MergeDesk.exe" (
  echo.
  echo ERRO: o build nao gerou dist\MergeDesk.exe.
  pause & exit /b 1
)

echo.
echo ============================================
echo   Etapa 2/3 - Compilando o instalador
echo ============================================
rem Compila numa pasta TEMP e move p/ dist. O Windows Defender costuma travar a
rem atualizacao do icone do Setup.exe (erro 110) quando ele esta escaneando a pasta
rem dist recem-preenchida com o exe grande; compilar fora e mover evita esse lock.
set "SETUP_TMP=%TEMP%\sfa_setup_out"
if exist "%SETUP_TMP%" rmdir /s /q "%SETUP_TMP%"
mkdir "%SETUP_TMP%"
set "APPVER=1.0.0"
for /f "tokens=2 delims==" %%V in ('findstr /b "__version__" "app\__init__.py"') do set "APPVER=%%~V"
set "APPVER=!APPVER: =!"
set "APPVER=!APPVER:"=!"
echo Versao do app: !APPVER!
set "SIGNARGS="
if not "%SFA_SEM_ASSINAR%"=="1" set SIGNARGS="/DSIGN" "/Ssfasign=%LOCALAPPDATA%\BatisAnalyser\_toolchain\signtool\bin\10.0.26100.0\x64\signtool.exe sign /sha1 97C82441B66B0245CC81B32332B1F6639064623F /fd sha256 /tr http://time.certum.pl /td sha256 /d $qMergeDesk$q /du https://mergedesk.com.br $f"
"%ISCC%" "/O%SETUP_TMP%" "/DMyAppVersion=!APPVER!" %SIGNARGS% "installer\MergeDesk.iss"
if not exist "%SETUP_TMP%\MergeDesk_Setup.exe" (
  echo.
  echo Falha na 1a tentativa; aguardando o antivirus e tentando de novo...
  ping -n 6 127.0.0.1 >nul
  "%ISCC%" "/O%SETUP_TMP%" "/DMyAppVersion=!APPVER!" %SIGNARGS% "installer\MergeDesk.iss"
)
if not exist "%SETUP_TMP%\MergeDesk_Setup.exe" (
  echo.
  echo ERRO ao compilar o instalador.
  pause & exit /b 1
)
rem Apaga o setup antigo ANTES de mover, senao um move travado (Defender) deixaria
rem o antigo e ele se passaria por novo. Tenta mover ate 4x, aguardando o antivirus.
del /f /q "dist\MergeDesk_Setup.exe" 2>nul
set MOVED=0
for /L %%N in (1,1,4) do (
  if "!MOVED!"=="0" (
    move /y "%SETUP_TMP%\MergeDesk_Setup.exe" "dist\MergeDesk_Setup.exe" >nul 2>&1
    if exist "dist\MergeDesk_Setup.exe" ( set MOVED=1 ) else ( ping -n 4 127.0.0.1 >nul )
  )
)
rmdir /s /q "%SETUP_TMP%" 2>nul
if not exist "dist\MergeDesk_Setup.exe" (
  echo.
  echo ERRO ao mover o instalador para dist ^(antivirus travando a pasta^).
  pause & exit /b 1
)

echo.
echo ============================================
echo   Etapa 3/3 - Pronto!
echo ============================================
echo   Instalador: dist\MergeDesk_Setup.exe
echo.
echo   Basta dar duplo-clique nesse arquivo: ele abre o assistente,
echo   instala o MergeDesk, cria o atalho e registra em
echo   "Adicionar/Remover programas" ^(para desinstalar quando quiser^).
echo.
pause
