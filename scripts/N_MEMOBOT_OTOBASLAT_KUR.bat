@echo off
rem Windows'a giris yapildiginda N-Memobot bekcisi kendiliginden (kucultulmus pencerede) baslar.
rem Yonetici yetkisi GEREKMEZ: kullanicinin Baslangic klasorune bir kisayol eklenir.
rem Kaldirmak icin: N_MEMOBOT_OTOBASLAT_KALDIR.bat.  Kaynak: Memobot MEMOBOT_OTOBASLAT_KUR.bat @ 4513deb
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\N-Memobot.lnk');" ^
  "$s.TargetPath='%~dp0N_MEMOBOT_BEKCI.bat'; $s.Arguments='gizli'; $s.WorkingDirectory='%~dp0..'; $s.WindowStyle=7;" ^
  "$s.Description='N-Memobot bekci (otomatik baslatma)'; $s.Save(); Write-Host ('Kuruldu: '+$s.FullName)"
echo.
echo Windows'a giris yapildiginda N-Memobot kendiliginden baslayacak.
pause
