# Publica o BatisAnalyser.exe atual como "release" no repositório PRIVADO do GitHub.
# Os apps com licença válida passam a ver "Nova versão disponível" em até 5 minutos.
#
# Uso (PowerShell, na pasta do projeto, depois de rodar scripts\build_installer.bat):
#   $env:GH_PUBLISH_TOKEN = "github_pat_..."   # token com Contents: Read and write neste repo
#   $env:GH_REPO = "seu-usuario/nome-do-repo-privado"
#   .\scripts\publicar_atualizacao.ps1 -Notas "Correções no Início e novo autocomplete"
param([string]$Notas = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $env:GH_PUBLISH_TOKEN -or -not $env:GH_REPO) { throw "Defina GH_PUBLISH_TOKEN e GH_REPO (veja o topo deste arquivo)." }
$exe = Join-Path $root "dist\MergeDesk.exe"
if (-not (Test-Path $exe)) { throw "dist\MergeDesk.exe não existe. Rode scripts\build_installer.bat primeiro." }

$ver = ((Get-Content "app\__init__.py" -Raw) -replace '(?s).*__version__\s*=\s*"([^"]+)".*', '$1').Trim()
$sha = (Get-FileHash $exe -Algorithm SHA256).Hash.ToLower()
$h = @{ Authorization = "Bearer $($env:GH_PUBLISH_TOKEN)"; Accept = "application/vnd.github+json"; "User-Agent" = "sfa-publish" }
$api = "https://api.github.com/repos/$($env:GH_REPO)"

$body = @{ tag_name = "v$ver"; name = "MergeDesk $ver"; body = "$Notas`n`nsha256: $sha"; draft = $false; prerelease = $false } | ConvertTo-Json
Write-Host "Criando release v$ver..."
$rel = Invoke-RestMethod -Method Post -Uri "$api/releases" -Headers $h -Body $body -ContentType "application/json; charset=utf-8"

Write-Host "Enviando o executável ($([math]::Round((Get-Item $exe).Length/1MB,1)) MB)..."
$up = "https://uploads.github.com/repos/$($env:GH_REPO)/releases/$($rel.id)/assets?name=BatisAnalyser.exe"
Invoke-RestMethod -Method Post -Uri $up -Headers $h -InFile $exe -ContentType "application/octet-stream" | Out-Null

Write-Host "Pronto: v$ver publicada. sha256 $sha"
