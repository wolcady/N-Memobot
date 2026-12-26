@echo off
rem PC ACILISINDA (oturum acmadan) N-Memobot bekcisini baslatan zamanlanmis gorevi kurar.
rem Yonetici izni ve Windows sifren istenir (sifre yalniz Windows penceresine yazilir; sohbete/repoya girmez).
rem Kaldirmak icin: N_MEMOBOT_OTOBASLAT_KALDIR.bat.  Durum: powershell -File scripts\otobaslat.ps1 durum
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0otobaslat.ps1" kur
