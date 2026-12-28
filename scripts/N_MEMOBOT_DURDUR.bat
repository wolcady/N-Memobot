@echo off
setlocal EnableExtensions
rem N-MEMOBOT DURDUR - cift tikla. Bota temiz kapanis bayragi birakir (bot 2 sn icinde gorur);
rem bekci botun kapandigini gorunce kendisi de kapanir. Bot 60 sn icinde kapanmazsa bekci sureci sonlandirir.
rem Acik pozisyonlar ve Binance'teki stop emirleri KAPATILMAZ, iptal edilmez.
rem Bot WSL2 Ubuntu'da kostugu icin bayrak WSL icindeki ~/n-memobot/data/control/ klasorune birakilir;
rem Windows tarafindaki klasore birakilan bayragi bot gormez.
if not defined NM_WSL_KULLANICI set "NM_WSL_KULLANICI=memo"
if defined NM_WSL_DAGITIM (set "DAG=-d "%NM_WSL_DAGITIM%"") else (set "DAG=")

wsl.exe %DAG% -u "%NM_WSL_KULLANICI%" -e bash -lc "mkdir -p ~/n-memobot/data/control && printf 'KULLANICI\n' > ~/n-memobot/data/control/durdur.flag"
if errorlevel 1 (
  echo [HATA] bayrak birakilamadi. WSL acik mi? Elle: wsl.exe -u %NM_WSL_KULLANICI% -e bash -lc "printf 'KULLANICI\n' ^> ~/n-memobot/data/control/durdur.flag"
  pause
  exit /b 1
)
echo Durdurma istegi birakildi (WSL: ~/n-memobot/data/control/durdur.flag).
echo Bot ve bekci birkac saniye icinde kapanir. Servisi de kapatmak icin:
echo   wsl.exe %DAG% -u "%NM_WSL_KULLANICI%" -e systemctl --user stop nmemobot-bekci
pause
