# BatisAnalyser - installer. Sets up a portable Python runtime (no admin needed)
# under %LOCALAPPDATA%\BatisAnalyser\runtime and installs dependencies.
$ErrorActionPreference = "Stop"
$PyVersion = "3.12.7"
$AppRoot   = Split-Path -Parent $PSScriptRoot
$Runtime   = Join-Path $env:LOCALAPPDATA "BatisAnalyser\runtime"
$PyDir     = Join-Path $Runtime "python"
$PyExe     = Join-Path $PyDir "python.exe"

Write-Host "=== BatisAnalyser - instalacao ===" -ForegroundColor Cyan

if (-not (Test-Path $PyExe)) {
    Write-Host "Baixando Python $PyVersion (portatil)..." -ForegroundColor Yellow
    New-Item -ItemType Directory -Force -Path $Runtime | Out-Null
    $zip = Join-Path $env:TEMP "batis-python-embed.zip"
    Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip" -OutFile $zip
    if (Test-Path $PyDir) { Remove-Item -Recurse -Force $PyDir }
    Expand-Archive -Path $zip -DestinationPath $PyDir -Force
    Remove-Item $zip -Force

    # enable site-packages so pip works in the embeddable build
    $pth = Join-Path $PyDir "python312._pth"
    @"
python312.zip
.
Lib\site-packages
import site
"@ | Set-Content -Path $pth -Encoding ascii

    Write-Host "Instalando pip..." -ForegroundColor Yellow
    $getpip = Join-Path $env:TEMP "get-pip.py"
    Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getpip
    & $PyExe $getpip --no-warn-script-location
    Remove-Item $getpip -Force
} else {
    Write-Host "Runtime ja instalado em $PyDir" -ForegroundColor Green
}

Write-Host "Instalando dependencias..." -ForegroundColor Yellow
& $PyExe -m pip install --no-warn-script-location --disable-pip-version-check -r (Join-Path $AppRoot "requirements.txt")

Write-Host ""
Write-Host "Instalacao concluida! Use run.bat para abrir o BatisAnalyser." -ForegroundColor Green
