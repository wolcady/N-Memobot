@echo off
rem Otomatik baslatmayi kaldirir (zamanlanmis gorev + eski Baslangic klasoru kisayolu).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0otobaslat.ps1" kaldir
