@echo off
rem Compila o INSTALADOR LEVE (dist\MergeDesk_Instalador.exe). So precisa rodar quando installer\MergeDesk_Instalador.iss mudar:
rem ele nao leva a versao do app, entao continua o mesmo arquivo entre as versoes (acumula reputacao no SmartScreen/Chrome).
setlocal
cd /d "%~dp0.."
set "ISCC="
for %%P in ("%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe") do if exist "%%~P" set "ISCC=%%~P"
if not defined ISCC ( echo Inno Setup nao encontrado: rode scripts\build_installer.bat uma vez. & exit /b 1 )
set "OUT=%TEMP%\sfa_leve_out"
if exist "%OUT%" rmdir /s /q "%OUT%"
mkdir "%OUT%"
set "SIGNARGS="
if not "%SFA_SEM_ASSINAR%"=="1" set SIGNARGS="/DSIGN" "/Ssfasign=%LOCALAPPDATA%\BatisAnalyser\_toolchain\signtool\bin\10.0.26100.0\x64\signtool.exe sign /sha1 97C82441B66B0245CC81B32332B1F6639064623F /fd sha256 /tr http://time.certum.pl /td sha256 /d $qMergeDesk$q /du https://mergedesk.com.br $f"
"%ISCC%" "/O%OUT%" %SIGNARGS% "installer\MergeDesk_Instalador.iss" || ( echo ERRO ao compilar & exit /b 1 )
if not exist dist mkdir dist
move /y "%OUT%\MergeDesk_Instalador.exe" "dist\MergeDesk_Instalador.exe" >nul
rmdir /s /q "%OUT%" 2>nul
echo Pronto: dist\MergeDesk_Instalador.exe
