# Liga o envio de e-mails aos clientes (chave da licença após o pagamento) pelo Resend.
# Pede a chave de API do Resend (escondida), confere o formato e envia como segredo RESEND_API_KEY. Nada fica na tela.
$ErrorActionPreference = "Stop"
$env:PATH = "C:\nodert\node-v22.14.0-win-x64;$env:PATH"
Set-Location "C:\Users\gutos\OneDrive\Desktop\BatisAnalyser\server\license-worker"
$w = "$env:LOCALAPPDATA\BatisAnalyser\_toolchain\wr\node_modules\.bin\wrangler.cmd"
if (-not (Test-Path $w)) { Write-Host "Não achei o wrangler em $w" -ForegroundColor Red; exit 1 }
Write-Host ""
Write-Host "Cole a chave de API do Resend (API Keys > Create API Key, permissão Sending access) e aperte Enter." -ForegroundColor Cyan
$sec = Read-Host -AsSecureString "Chave"
$key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)).Trim()
if (-not $key.StartsWith("re_")) { Write-Host "Essa chave não parece do Resend (começa com re_). Nada foi alterado." -ForegroundColor Red; exit 1 }
$key | & $w secret put RESEND_API_KEY | Out-Null
$key = $null
Write-Host "Chave do Resend enviada ao servidor. Os compradores passam a receber a chave por e-mail." -ForegroundColor Green
Write-Host "Pronto. Pode fechar esta aba." -ForegroundColor Green
