#!/usr/bin/env bash
# Uzun işleri (katalog, backtest) tek komutla başlat/izle/durdur — elle systemd-run yazmaya gerek kalmasın.
#   ./tools/wsl/is.sh durum                      -> hangi iş koşuyor
#   ./tools/wsl/is.sh katalog                    -> zip -> Parquet (servis)
#   ./tools/wsl/is.sh backtest 2026-10-01 2026-12-27   -> katalog koşuyorsa UYARIR, bitmişse başlatır
#   ./tools/wsl/is.sh val S20_SUPERTREND 2024-01-01 2026-10-01 2026-12-27 [deneme]
#                                                -> N5-03 optimizasyon + DSR/PBO (olgunluk kapılarının eksik iki ölçütü)
#   ./tools/wsl/is.sh val hepsi 2024-01-01 2026-10-01 2026-12-27 [deneme]
#                                                -> taşınmış tek bacaklı stratejiler SIRAYLA (uzun sürer)
#   ./tools/wsl/is.sh izle backtest|katalog|val  -> canlı günlük
#   ./tools/wsl/is.sh dur  backtest|katalog|val
# Not: backtest ayar dosyalarını değiştirmez; puan defterine yazmak için ayrıca --puanlari-kaydet gerekir (verilmez).
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=./.venv/bin/python
islem="${1:-durum}"

birim() { echo "nmemobot-$1.service"; }
aktif() { systemctl --user is-active --quiet "$(birim "$1")"; }

case "$islem" in
  durum)
    for i in bekci gecmis katalog backtest val; do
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
  val)
    sid="${2:-}"; bas="${3:-}"; oos="${4:-}"; bit="${5:-}"; den="${6:-50}"
    [ -n "$sid" ] && [ -n "$bas" ] && [ -n "$oos" ] && [ -n "$bit" ] || {
      echo "kullanım: $0 val STRATEJI|hepsi BASLANGIC OOS_BASI BITIS [deneme]"
      echo "  örnek:  $0 val S20_SUPERTREND 2024-01-01 2026-10-01 2026-12-27 50"
      echo "  OOS_BASI: arama bu tarihten ÖNCEsinde yapılır; sonrası dokunulmamış doğrulama penceresidir."
      exit 2; }
    for d in "$bas" "$oos" "$bit"; do
      [[ "$d" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "tarih YYYY-MM-DD olmalı: $d"; exit 2; }
    done
    [[ "$bas" < "$oos" && "$oos" < "$bit" ]] || { echo "sıra şöyle olmalı: BASLANGIC < OOS_BASI < BITIS"; exit 2; }
    [[ "$den" =~ ^[0-9]+$ ]] && [ "$den" -ge 1 ] || { echo "deneme sayısı pozitif tam sayı olmalı: $den"; exit 2; }
    if aktif katalog; then
      echo "DUR: katalog hâlâ koşuyor — optimizasyon eksik veriyle koşar."
      echo "     bitmesini bekle:  $0 izle katalog     ·     yine de koşmak için: ZORLA=1 $0 val $sid $bas $oos $bit"
      [ "${ZORLA:-0}" = "1" ] || exit 1
    fi
    if aktif backtest; then
      echo "UYARI: backtest koşuyor; ikisi birlikte makineyi yorar ve ikisi de yavaşlar."
      echo "     bitmesini bekle:  $0 izle backtest    ·     yine de koşmak için: ZORLA=1 $0 val $sid $bas $oos $bit"
      [ "${ZORLA:-0}" = "1" ] || exit 1
    fi
    if aktif val; then
      echo "val zaten koşuyor — bitmesini bekle ($0 izle val) ya da $0 dur val"
      exit 0                                   # koşan işin üstüne yazma
    fi
    if [ "$sid" = "hepsi" ]; then
      liste=$($PY - <<'PYEOF'
from nmemobot.strategies.host import PORTED, GROUP_SIDS      # grup stratejileri tek tek optimize edilmez
print(" ".join(sorted(set(PORTED) - set(GROUP_SIDS))))
PYEOF
) || { echo "strateji listesi okunamadı"; exit 1; }
      [ -n "$liste" ] || { echo "taşınmış tek bacaklı strateji bulunamadı"; exit 1; }
      echo "sırayla koşacak ($(echo "$liste" | wc -w) strateji, her biri $den deneme): $liste"
      komut="for s in $liste; do echo \"=== \$s ===\"; $PWD/.venv/bin/python -m nmemobot optimize --strateji \$s --baslangic $bas --oos $oos --bitis $bit --deneme $den || echo \"[ATLANDI] \$s (hata)\"; done"
    else
      komut="$PWD/.venv/bin/python -m nmemobot optimize --strateji $sid --baslangic $bas --oos $oos --bitis $bit --deneme $den"
    fi
    systemctl --user reset-failed nmemobot-val 2>/dev/null || true
    systemd-run --user --unit=nmemobot-val --working-directory="$PWD" \
      --property=Nice=15 --property=IOSchedulingClass=idle \
      bash -lc "$komut"
    echo "val başladı ($sid · $bas -> $oos -> $bit · $den deneme) · izlemek için: $0 izle val"
    echo "NOT: ayar yazılmaz; yeni sürüm çıkarsa arayüzde 'canlıya al' onayını bekler."
    ;;
  izle) journalctl --user -u "$(birim "${2:-backtest}")" -f ;;
  dur)  systemctl --user stop "$(birim "${2:?hangi iş}")" && echo "durduruldu: ${2}" ;;
  *) sed -n '2,17p' "$0"; exit 2 ;;
esac
