# N-Memobot N0 calistirma: emir gondermeyen TradingNode (Binance Demo hesap + mainnet veri).
#   powershell -ExecutionPolicy Bypass -File scripts\calistir.ps1            (Ctrl+C ile durur)
#   powershell -ExecutionPolicy Bypass -File scripts\calistir.ps1 -Sure 1200 (20 dk sonra temiz kapanir)
param([int]$Sure = 0)
$ErrorActionPreference = "Continue"   # yerel komut stderr uyarilari PS 5.1de durdurmasin; cikis kodlari elle denetlenir
Set-Location (Split-Path -Parent $PSScriptRoot)
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$vpy = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { Write-Host "[HATA] once scripts\kurulum.ps1" -ForegroundColor Red; exit 1 }
if ($Sure -gt 0) { & $vpy -m nmemobot calistir --sure $Sure } else { & $vpy -m nmemobot calistir }
exit $LASTEXITCODE
