@echo off
rem Windows girisinde otomatik baslatmayi kaldirir (Baslangic klasorundeki kisayolu siler).
powershell -NoProfile -Command "$p=[Environment]::GetFolderPath('Startup')+'\N-Memobot.lnk'; if(Test-Path $p){Remove-Item $p; Write-Host 'Kaldirildi.'}else{Write-Host 'Zaten kurulu degil.'}"
pause
