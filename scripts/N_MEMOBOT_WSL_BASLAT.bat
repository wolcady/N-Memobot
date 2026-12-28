@echo off
setlocal EnableExtensions
rem ======================================================================
rem  N-MEMOBOT WSL BASLATICI
rem  Bot WSL2 Ubuntu icinde systemd kullanici servisi olarak kosar
rem  (nmemobot-bekci). Windows yeniden baslayinca WSL kendiliginden
rem  acilmaz; linger ayari dogru olsa bile calisacak systemd olmaz.
rem  Bu dosya WSL'i uyandirir ve servisi baslatir.
rem    Otomatik baslatma  : N_MEMOBOT_OTOBASLAT_KUR.bat (bir kez, yonetici)
rem    Durdurma           : N_MEMOBOT_DURDUR.bat
rem  Dagitim varsayilan WSL dagitimidir; baskasiysa NM_WSL_DAGITIM ortam
rem  degiskenini ayarla (wsl -l -v ile adini gorursun). Kullanici: memo.
rem ======================================================================
if not defined NM_WSL_KULLANICI set "NM_WSL_KULLANICI=memo"
if defined NM_WSL_DAGITIM (set "DAG=-d "%NM_WSL_DAGITIM%"") else (set "DAG=")
title N-Memobot (WSL baslatici)

wsl.exe -l -q >nul 2>&1
if errorlevel 1 (
  echo [HATA] wsl.exe calismadi: WSL kurulu ve calisir durumda mi?
  if /i not "%~1"=="gizli" pause
  exit /b 1
)

rem WSL'i uyandir ve servisi baslat (linger acikken zaten baslar; tekrari zararsiz).
wsl.exe %DAG% -u "%NM_WSL_KULLANICI%" -e systemctl --user start nmemobot-bekci
set "RC=%errorlevel%"
if not "%RC%"=="0" (
  echo [HATA] bekci baslatilamadi ^(kod %RC%^). Ayrinti icin:
  echo   wsl.exe %DAG% -u "%NM_WSL_KULLANICI%" -e systemctl --user status nmemobot-bekci --no-pager
  if /i not "%~1"=="gizli" pause
  exit /b %RC%
)

rem Bot ve arayuz 20 sn icinde ayaga kalkar; durumu dogrula.
timeout /t 20 /nobreak >nul
wsl.exe %DAG% -u "%NM_WSL_KULLANICI%" -e systemctl --user is-active nmemobot-bekci
if /i "%~1"=="gizli" exit /b 0
echo.
echo Bekci calisiyor. Panel: http://127.0.0.1:8899
pause
