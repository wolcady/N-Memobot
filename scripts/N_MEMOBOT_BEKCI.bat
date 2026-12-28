@echo off
setlocal EnableExtensions
rem ======================================================================
rem  N-MEMOBOT BEKCI - botu baslatir ve gozetir:
rem    * bot cokerse yeniden baslatir (5 sn ... 5 dk artan bekleme)
rem    * calistigi dala (main) yeni commit gelirse botu temiz kapatir, ileri sarar,
rem      kilit dosyasi degistiyse pip (hash dogrulamali), yeniden baslatir
rem    * yeni surum saglikli acilmazsa bir onceki surume geri doner
rem  Durdurma: N_MEMOBOT_DURDUR.bat (bekci de kapanir) veya bu pencerede Ctrl+C.
rem  Windows girisinde otomatik baslatma: N_MEMOBOT_OTOBASLAT_KUR.bat
rem  Kaynak: wolcady/Memobot MEMOBOT_BEKCI.bat @ 4513deb (uyarlandi)
rem ======================================================================
title N-Memobot (bekci)
cd /d "%~dp0.."

rem Bot artik WSL2 Ubuntu icinde kosuyor (systemd servisi nmemobot-bekci). Bu dosya Windows kurulumu icindi;
rem WSL kurulumunda .venv\Scripts bulunamadigi icin sessizce cikiyordu. Windows .venv yoksa WSL baslaticiya gec.
if not exist ".venv\Scripts\python.exe" (
  if exist "%~dp0N_MEMOBOT_WSL_BASLAT.bat" (
    echo [BILGI] Windows kurulumu yok; bot WSL2'de kosuyor. WSL baslatici calistiriliyor...
    call "%~dp0N_MEMOBOT_WSL_BASLAT.bat" %*
    exit /b %errorlevel%
  )
)
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if not exist ".venv\Scripts\python.exe" (
  echo [HATA] .venv yok: once scripts\kurulum.ps1 calistirin.
  if /i not "%~1"=="gizli" pause
  exit /b 1
)
git --version >nul 2>&1
if errorlevel 1 echo [UYARI] git bulunamadi: bot calisir ama guncelleme yapilamaz.
".venv\Scripts\python.exe" -m nmemobot.core.bekci
set "RC=%errorlevel%"
if /i "%~1"=="gizli" exit /b %RC%
echo.
echo Bekci kapandi (kod %RC%). Ayrinti: data\bekci.log
pause
