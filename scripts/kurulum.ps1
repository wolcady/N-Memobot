# N-Memobot kurulum (N0-02).  Repo kokunden calistirin:  powershell -ExecutionPolicy Bypass -File scripts\kurulum.ps1
# Yapar: Python 3.12 kontrolu -> .venv -> kilitli bagimliliklar (hash dogrulamali) -> testler -> ayar kontrolu.
# Anahtar SORMAZ; anahtar ayri adim:  .\.venv\Scripts\python.exe -m nmemobot anahtar
$ErrorActionPreference = "Continue"   # yerel komut stderr uyarilari PS 5.1de durdurmasin; cikis kodlari elle denetlenir
Set-Location (Split-Path -Parent $PSScriptRoot)
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

Write-Host "== N-Memobot kurulum ==" -ForegroundColor Cyan
Write-Host "Klasor: $(Get-Location)"

# 1) Python 3.12
$py = $null
try { $v = & py -3.12 -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null; if ($v -eq "3.12") { $py = @("py", "-3.12") } } catch {}
if (-not $py) {
    try { $v = & python -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null; if ($v -eq "3.12") { $py = @("python") } } catch {}
}
if (-not $py) { Write-Host "[HATA] Python 3.12 bulunamadi (py -3.12 / python)." -ForegroundColor Red; exit 1 }
Write-Host "Python 3.12 bulundu: $($py -join ' ')"

# 2) venv
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Sanal ortam olusturuluyor (.venv)..."
    if ($py.Count -gt 1) { & $py[0] $py[1] -m venv .venv } else { & $py[0] -m venv .venv }
}
$vpy = ".\.venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip --quiet
if ($LASTEXITCODE -ne 0) { Write-Host "[HATA] pip guncellenemedi" -ForegroundColor Red; exit 1 }

# 3) kilitli bagimliliklar (nautilus_trader 1.231.0 cp312 win_amd64 dahil, hash'ler zorunlu)
Write-Host "Bagimliliklar kuruluyor (requirements-win.lock, hash dogrulamali; nautilus ~110 MB)..."
& $vpy -m pip install --require-hashes --no-deps -r requirements-win.lock
if ($LASTEXITCODE -ne 0) { Write-Host "[HATA] bagimlilik kurulumu basarisiz" -ForegroundColor Red; exit 1 }
& $vpy -c "import nautilus_trader, sys; print('nautilus_trader', nautilus_trader.__version__, '| python', sys.version.split()[0])"

# 4) yerel ayar dosyasi (yoksa ornekten)
if (-not (Test-Path "config\config.local.yaml")) {
    Copy-Item "config\config.local.example.yaml" "config\config.local.yaml"
    Write-Host "config\config.local.yaml olusturuldu (ornekten; G:/H: yollari)."
}

# 5) testler
Write-Host "Testler..."
& $vpy -m pytest
if ($LASTEXITCODE -ne 0) { Write-Host "[HATA] testler basarisiz - botu baslatmayin, ciktiyi gonderin." -ForegroundColor Red; exit 1 }

# 6) ayar kontrolu
& $vpy -m nmemobot kontrol
Write-Host ""
Write-Host "Kurulum tamam. Siradaki:" -ForegroundColor Green
Write-Host "  1) Demo anahtari:   .\.venv\Scripts\python.exe -m nmemobot anahtar"
Write-Host "  2) Calistir:        powershell -ExecutionPolicy Bypass -File scripts\calistir.ps1"
