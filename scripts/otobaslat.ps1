# N-Memobot otomatik baslatma: Windows ACILISINDA (oturum acmadan) bekciyi baslatan zamanlanmis gorev.
#   kur    : gorevi kurar (yonetici izni ister; Windows sifren yalnizca bu PC'deki Windows penceresine yazilir,
#            gorev zamanlayicida saklanir; DPAPI ile sifreli Binance anahtari ayni kullanici olarak calistigi icin cozulur)
#   kaldir : gorevi ve eski Baslangic klasoru kisayolunu kaldirir
#   durum  : gorevin durumunu gosterir
# Elektrik kesintisi / Windows guncellemesi sonrasi PC acilinca bot 60 sn icinde kendiliginden baslar.
param([ValidateSet('kur','kaldir','durum')][string]$islem = 'durum')
$ErrorActionPreference = 'Stop'
$Ad = 'N-Memobot'
$Kok = Split-Path -Parent $PSScriptRoot
# Bot WSL2'de kosar: gorev WSL'i uyandirip systemd kullanici servisini baslatir (N_MEMOBOT_BEKCI.bat
# Windows kurulumu icindi ve WSL'de .venv\Scripts bulunamadigi icin sessizce cikiyordu).
$Bat = Join-Path $PSScriptRoot 'N_MEMOBOT_WSL_BASLAT.bat'
$Kisayol = [Environment]::GetFolderPath('Startup') + '\N-Memobot.lnk'

function Yonetici { ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) }
if ($islem -ne 'durum' -and -not (Yonetici)) {
  Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" $islem"
  exit
}
switch ($islem) {
  'kur' {
    $kul = "$env:USERDOMAIN\$env:USERNAME"
    $c = Get-Credential -UserName $kul -Message "N-Memobot: PC acilisinda botu bu kullaniciyla baslatmak icin Windows sifreni gir (yalniz Gorev Zamanlayici'da saklanir)."
    if (-not $c) { Write-Host 'Iptal.'; exit 1 }
    $act = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$Bat`" gizli" -WorkingDirectory $Kok
    $trg = New-ScheduledTaskTrigger -AtStartup
    $trg.Delay = 'PT60S'
    $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
           -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $Ad -Action $act -Trigger $trg -Settings $set -RunLevel Highest -Force `
      -User $c.UserName -Password $c.GetNetworkCredential().Password -Description 'N-Memobot bekci: WSL2 Ubuntu systemd servisi (PC acilisinda, oturum acmadan)' | Out-Null
    if (Test-Path $Kisayol) { Remove-Item $Kisayol; Write-Host 'Eski Baslangic kisayolu kaldirildi (cift baslatma olmasin).' }
    Write-Host "Kuruldu: '$Ad' gorevi PC acilisindan 60 sn sonra WSL'i uyandirip bekciyi baslatir (oturum acmak gerekmez)."
    Write-Host "Dagitim/kullanici varsayilani: Ubuntu / memo. Farkliysa gorevi kurmadan once NM_WSL_DAGITIM ve"
    Write-Host "NM_WSL_KULLANICI ortam degiskenlerini sistem geneli ayarla (wsl -l -v ile dagitim adini gorursun)."
    Write-Host 'Not: Windows sifreni degistirirsen bu komutu yeniden calistir.'
  }
  'kaldir' {
    if (Get-ScheduledTask -TaskName $Ad -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $Ad -Confirm:$false; Write-Host 'Gorev kaldirildi.' } else { Write-Host 'Gorev zaten yok.' }
    if (Test-Path $Kisayol) { Remove-Item $Kisayol; Write-Host 'Baslangic kisayolu kaldirildi.' }
  }
  'durum' {
    $t = Get-ScheduledTask -TaskName $Ad -ErrorAction SilentlyContinue
    if ($t) { $i = $t | Get-ScheduledTaskInfo; Write-Host "Gorev: $($t.State), son calisma $($i.LastRunTime), sonuc $($i.LastTaskResult), kullanici $($t.Principal.UserId), oturum $($t.Principal.LogonType)" }
    else { Write-Host 'Gorev yok (otomatik baslatma kurulu degil).' }
    Write-Host ('Baslangic kisayolu: ' + $(if (Test-Path $Kisayol) {'VAR'} else {'yok'}))
  }
}
if ($Host.Name -eq 'ConsoleHost' -and $islem -ne 'durum') { Read-Host 'Kapatmak icin Enter' | Out-Null }
