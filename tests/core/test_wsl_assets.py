"""WSL2 taşıma dosyaları: servis birimi anahtar içermez, kurulum betiği Linux kilidini kullanır (N9/WSL2)."""
import sys
from pathlib import Path

import pytest

UNIT = Path("tools/wsl/nmemobot-bekci.service").read_text(encoding="utf-8")
KUR = Path("tools/wsl/kur.sh").read_text(encoding="utf-8")
WSLCFG = Path("tools/wsl/wslconfig.ornek").read_text(encoding="utf-8")


def test_unit_has_no_secret_values_and_restarts():
    for line in UNIT.splitlines():
        if line.startswith("Environment=") or "API_KEY=" in line and not line.startswith("#"):
            raise AssertionError(f"birimde anahtar olmaz: {line}")
    assert "EnvironmentFile=%h/.config/nmemobot/env" in UNIT
    assert "Restart=always" in UNIT and "KillSignal=SIGINT" in UNIT        # temiz kapanış (bot pozisyonu bırakmaz)


def test_setup_uses_linux_lock_and_runs_tests():
    assert "requirements-linux.lock" in KUR and "requirements-win.lock" not in KUR
    assert "pytest -q tests" in KUR and "chmod 600" in KUR
    assert "mainnet" not in KUR.lower() or "Mainnet anahtarı buraya yazılmaz" in KUR


def test_wslconfig_limits_memory_and_keeps_all_cpus():
    assert "autoMemoryReclaim=gradual" in WSLCFG and "memory=<RAM_GB>GB" in WSLCFG
    assert "processors=0" in WSLCFG and WSLCFG.count("\nnetworkingMode=mirrored") == 0   # mirrored varsayılan değil


GECMIS = Path("tools/wsl/nmemobot-gecmis.service").read_text(encoding="utf-8")


def test_history_unit_resumes_and_runs_low_priority():
    """Geçmiş indirme servisi: anahtar içermez, düşük öncelikli koşar, hatada yeniden dener, bitince durur."""
    for line in GECMIS.splitlines():
        if line.startswith("Environment=") and "PYTHONUNBUFFERED" not in line:
            raise AssertionError(f"birimde anahtar olmaz: {line}")
    assert "API_KEY" not in GECMIS and "SECRET" not in GECMIS          # indirme anahtarsız (herkese açık veri)
    assert "gecmis indir" in GECMIS and "--isci 4" in GECMIS
    assert "Restart=on-failure" in GECMIS and "Type=simple" in GECMIS  # başarıyla bitince yeniden başlamaz
    assert "Nice=15" in GECMIS and "IOSchedulingClass=idle" in GECMIS  # canlı botu yormasın
    assert "nmemobot-gecmis" in KUR                                    # kurulum betiği birimi kuruyor


KATALOG = Path("tools/wsl/nmemobot-katalog.service").read_text(encoding="utf-8")


def test_catalog_unit_resumes_and_runs_low_priority():
    """Katalog servisi: anahtarsız, düşük öncelikli, kesilirse kaldığı yerden devam (_imported.jsonl)."""
    assert "API_KEY" not in KATALOG and "SECRET" not in KATALOG
    assert "gecmis katalog" in KATALOG and "Type=simple" in KATALOG
    assert "Restart=on-failure" in KATALOG and "Nice=15" in KATALOG and "IOSchedulingClass=idle" in KATALOG
    assert "katalog.log" in KATALOG and "nmemobot-katalog" in KUR


IS = Path("tools/wsl/is.sh").read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform == "win32",
                    reason="is.sh bir WSL/Linux betiği; Windows koşucusunda `bash` WSL saplamasına düşüyor "
                           "('no installed distributions') ve betik hiç çalışmıyor.")
def test_job_helper_guards_dates_and_catalog(tmp_path):
    """is.sh: bozuk tarihi reddeder, katalog koşarken backtest'i kendiliğinden başlatmaz, puan yazmaz."""
    import os
    import subprocess
    assert "puanlari-kaydet" in IS and "verilmez" in IS            # canlı puan defterine yazılmaz
    assert "ZORLA" in IS and "KAPSAM YETERSİZ" in IS               # katalog koşarken uyarı + bilinçli zorlama
    env = {**os.environ, "PATH": os.environ["PATH"]}
    r = subprocess.run(["bash", "tools/wsl/is.sh", "backtest", "2026-10-01", "2026-12-277"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "YYYY-MM-DD" in r.stdout          # 27.12'deki yazım hatası artık yakalanıyor
    r = subprocess.run(["bash", "tools/wsl/is.sh", "backtest"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "kullanım" in r.stdout
