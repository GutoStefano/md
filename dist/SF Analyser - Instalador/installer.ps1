# Instalador do SF Analyser (zero dependencia — usa so o PowerShell do Windows).
# Copia o .exe, cria atalhos, registra em "Adicionar/Remover programas" e grava o
# desinstalador. Os DADOS do usuario (%LOCALAPPDATA%\BatisAnalyser\data) NAO sao tocados.
param([Parameter(Mandatory=$true)][string]$Source)
$ErrorActionPreference = "Stop"

$AppName    = "SF Analyser"
$InstallDir = Join-Path $env:LOCALAPPDATA "BatisAnalyser"
$ExePath    = Join-Path $InstallDir "BatisAnalyser.exe"

Write-Host ""
Write-Host "  Instalando $AppName..." -ForegroundColor Cyan
Write-Host ""

if (-not (Test-Path -LiteralPath $Source)) {
  Write-Host "  ERRO: nao encontrei o arquivo BatisAnalyser.exe ao lado do instalador." -ForegroundColor Red
  exit 1
}

# 1) encerra qualquer instancia rodando (senao nao consegue sobrescrever)
Get-Process -Name "BatisAnalyser" -ErrorAction SilentlyContinue |
  Where-Object { $_.Path -and $_.Path.StartsWith($InstallDir, [System.StringComparison]::OrdinalIgnoreCase) } |
  Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 600

# 2) copia o exe para a pasta canonica (mantem data\ intacto)
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -LiteralPath $Source -Destination $ExePath -Force
$ver = (Get-Item $ExePath).VersionInfo.ProductVersion
if (-not $ver) { $ver = "1.0" }

# 3) grava o desinstalador (uninstall.ps1 + um .bat pra rodar facil)
$uninst = Join-Path $InstallDir "uninstall.ps1"
$uninstBody = @'
$InstallDir = Join-Path $env:LOCALAPPDATA "BatisAnalyser"
Get-Process -Name "BatisAnalyser" -ErrorAction SilentlyContinue |
  Where-Object { $_.Path -and $_.Path.StartsWith($InstallDir,[System.StringComparison]::OrdinalIgnoreCase) } |
  Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 400
$desk=[Environment]::GetFolderPath("Desktop"); $sm=[Environment]::GetFolderPath("Programs")
Remove-Item -LiteralPath (Join-Path $desk "SF Analyser.lnk") -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $sm   "SF Analyser.lnk") -ErrorAction SilentlyContinue
Remove-Item -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SFAnalyser" -Recurse -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $InstallDir "BatisAnalyser.exe") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $InstallDir "BatisAnalyser.exe.old") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $InstallDir "Desinstalar SF Analyser.bat") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $InstallDir "uninstall.ps1") -Force -ErrorAction SilentlyContinue
Write-Host "SF Analyser desinstalado. Seus dados foram mantidos em $InstallDir\data"
'@
Set-Content -LiteralPath $uninst -Value $uninstBody -Encoding UTF8
$batBody = "@echo off`r`ntitle Desinstalar SF Analyser`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0uninstall.ps1`"`r`necho.`r`npause`r`n"
Set-Content -LiteralPath (Join-Path $InstallDir "Desinstalar SF Analyser.bat") -Value $batBody -Encoding ASCII

# 4) atalhos (Area de Trabalho + Menu Iniciar)
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
  $lnk = $ws.CreateShortcut((Join-Path $dir "SF Analyser.lnk"))
  $lnk.TargetPath = $ExePath
  $lnk.WorkingDirectory = $InstallDir
  $lnk.IconLocation = "$ExePath,0"
  $lnk.Description = $AppName
  $lnk.Save()
}

# 5) registra em "Adicionar/Remover programas" (por-usuario, HKCU)
$reg = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SFAnalyser"
New-Item -Path $reg -Force | Out-Null
$sizeKB = [int]([math]::Round((Get-Item $ExePath).Length / 1KB))
Set-ItemProperty $reg "DisplayName"     $AppName
Set-ItemProperty $reg "DisplayVersion"  $ver
Set-ItemProperty $reg "Publisher"       $AppName
Set-ItemProperty $reg "DisplayIcon"     $ExePath
Set-ItemProperty $reg "InstallLocation" $InstallDir
Set-ItemProperty $reg "UninstallString" ("powershell -NoProfile -ExecutionPolicy Bypass -File `"$uninst`"")
Set-ItemProperty $reg "EstimatedSize"   $sizeKB -Type DWord
Set-ItemProperty $reg "NoModify" 1 -Type DWord
Set-ItemProperty $reg "NoRepair" 1 -Type DWord

Write-Host "  Instalado em: $InstallDir" -ForegroundColor Green
Write-Host "  Versao: $ver"
Write-Host "  Atalho 'SF Analyser' criado na Area de Trabalho e no Menu Iniciar."
Write-Host "  Para desinstalar: Configuracoes do Windows > Aplicativos > SF Analyser > Desinstalar."
Write-Host ""
Write-Host "  Abrindo o SF Analyser..." -ForegroundColor Cyan
Start-Process -FilePath $ExePath
