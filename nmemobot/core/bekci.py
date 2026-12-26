"""Bekçi başlatıcısı (çok küçük; güncellemede değişmesi gerekmez): nmemobot.core.supervisor'ı çalıştırır, o 76 ile
çıkarsa (kendi kodu güncellendi) yeni koduyla yeniden başlatır.
Kaynak: wolcady/Memobot tools/bekci.py @ 4513deb (TAŞI; modül yolu uyarlandı)."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    while True:
        p = subprocess.Popen([sys.executable, "-m", "nmemobot.core.supervisor"], cwd=ROOT)
        while True:
            try:
                rc = p.wait()
                break
            except KeyboardInterrupt:          # Ctrl+C bekçiye de gider: onun botu temiz kapatmasını bekle
                continue
        if rc != 76:
            return rc


if __name__ == "__main__":
    sys.exit(main())
