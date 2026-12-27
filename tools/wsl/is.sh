#!/usr/bin/env bash
# Uzun işleri (katalog, backtest) tek komutla başlat/izle/durdur — elle systemd-run yazmaya gerek kalmasın.
#   ./tools/wsl/is.sh durum                      -> hangi iş koşuyor
#   ./tools/wsl/is.sh katalog                    -> zip -> Parquet (servis)
#   ./tools/wsl/is.sh backtest 2026-10-01 2026-12-27   -> katalog koşuyorsa UYARIR, bitmişse başlatır
#   ./tools/wsl/is.sh izle backtest|katalog      -> canlı günlük
#   ./tools/wsl/is.sh dur  backtest|katalog
# Not: backtest ayar dosyalarını değiştirmez; puan defterine yazmak için ayrıca --puanlari-kaydet gerekir (verilmez).
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=./.venv/bin/python
islem="${1:-durum}"

birim() { echo "nmemobot-$1.service"; }
aktif() { systemctl --user is-active --quiet "$(birim "$1")"; }

case "$islem" in
  durum)
    for i in bekci gecmis katalog backtest; do
      d=$(systemctl --user is-active "$(birim "$i")" 2>/dev/null || true)   # inactive de 3 döndürür
      printf '%-10s %s\n' "$i" "${d:-yok}"
    done
    [ -f data/logs/katalog.log ] && echo "--- katalog son satır: $(tail -1 data/logs/katalog.log)"
    exit 0
    ;;
  katalog)
    aktif katalog && { echo "katalog zaten koşuyor"; exit 0; }
    systemctl --user start nmemobot-katalog
    echo "katalog başladı · izlemek için: $0 izle katalog"
    ;;
  backtest)
    bas="${2:-}"; bit="${3:-}"
    [ -n "$bas" ] && [ -n "$bit" ] || { echo "kullanım: $0 backtest BASLANGIC BITIS (YYYY-MM-DD)"; exit 2; }
    for d in "$bas" "$bit"; do
      [[ "$d" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "tarih YYYY-MM-DD olmalı: $d"; exit 2; }
    done
    if aktif katalog; then
      echo "DUR: katalog hâlâ koşuyor — şimdi başlatılan backtest eksik veriyle koşar (KAPSAM YETERSİZ)."
      echo "     bitmesini bekle:  $0 izle katalog     ·     yine de koşmak için: ZORLA=1 $0 backtest $bas $bit"
      [ "${ZORLA:-0}" = "1" ] || exit 1
    fi
    if aktif backtest; then
      echo "backtest zaten koşuyor — bitmesini bekle ($0 izle backtest) ya da $0 dur backtest"
      exit 0                                   # koşan işin üstüne yazma (systemd-run eskisini düşürür)
    fi
    systemctl --user reset-failed nmemobot-backtest 2>/dev/null || true
    systemd-run --user --unit=nmemobot-backtest --working-directory="$PWD" \
      --property=Nice=15 --property=IOSchedulingClass=idle \
      "$PWD/.venv/bin/python" -m nmemobot backtest --baslangic "$bas" --bitis "$bit"
    echo "backtest başladı ($bas -> $bit) · izlemek için: $0 izle backtest"
    ;;
  izle) journalctl --user -u "$(birim "${2:-backtest}")" -f ;;
  dur)  systemctl --user stop "$(birim "${2:?hangi iş}")" && echo "durduruldu: ${2}" ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
