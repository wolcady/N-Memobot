@echo off
rem N-MEMOBOT DURDUR - cift tikla. Bota temiz kapanis bayragi birakir (bot 2 sn icinde gorur);
rem bekci botun kapandigini gorunce kendisi de kapanir. Bot 60 sn icinde kapanmazsa bekci sureci sonlandirir.
rem Acik pozisyonlar ve Binance'teki stop emirleri KAPATILMAZ, iptal edilmez.
cd /d "%~dp0.."
if not exist "data\control" mkdir "data\control"
(echo KULLANICI)>"data\control\durdur.flag"
echo Durdurma istegi birakildi (data\control\durdur.flag). Bot ve bekci birkac saniye icinde kapanir.
pause
