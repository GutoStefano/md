# Liga o Asaas de PRODUÇÃO no servidor do MergeDesk.
# 1) pede a chave de API de produção (digitada escondida), confere que é de produção e envia como segredo ASAAS_API_KEY;
# 2) gera um token novo para o webhook, envia como ASAAS_WEBHOOK_TOKEN e deixa copiado (Ctrl+V no painel do Asaas).
# Nada é mostrado na tela nem gravado em arquivo.
$ErrorActionPreference = "Stop"
$env:PATH = "C:\nodert\node-v22.14.0-win-x64;$env:PATH"
Set-Location "C:\Users\gutos\OneDrive\Desktop\BatisAnalyser\server\license-worker"
$w = "$env:LOCALAPPDATA\BatisAnalyser\_toolchain\wr\node_modules\.bin\wrangler.cmd"
if (-not (Test-Path $w)) { Write-Host "Não achei o wrangler em $w" -ForegroundColor Red; exit 1 }

Write-Host ""
Write-Host "1/2  Cole a chave de API de PRODUÇÃO do Asaas (Integrações > Chaves de API) e aperte Enter." -ForegroundColor Cyan
$sec = Read-Host -AsSecureString "Chave"
$key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)).Trim()
if (-not $key.StartsWith('$aact_prod_')) {
  Write-Host "Essa chave não é de produção (a de produção começa com `$aact_prod_). Nada foi alterado." -ForegroundColor Red
  exit 1
}
$key | & $w secret put ASAAS_API_KEY | Out-Null
$key = $null
Write-Host "Chave de produção enviada ao servidor." -ForegroundColor Green

Write-Host ""
Write-Host "2/2  Gerando o token do webhook..." -ForegroundColor Cyan
$t = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
$t | & $w secret put ASAAS_WEBHOOK_TOKEN | Out-Null
Set-Clipboard $t
$t = $null
Write-Host "Token enviado ao servidor e COPIADO. Agora, no Asaas de produção: Integrações > Webhooks > Adicionar" -ForegroundColor Green
Write-Host "  URL: https://api.mergedesk.com.br/v1/asaas/webhook"
Write-Host "  Token de autenticação: Ctrl+V"
Write-Host "  Eventos: pagamento confirmado, recebido, estornado, chargeback solicitado, assinatura removida e inativada"
Write-Host ""
Write-Host "Pronto. Pode fechar esta aba." -ForegroundColor Green
