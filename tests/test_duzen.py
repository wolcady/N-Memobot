"""Repo düzeni kuralları: belgeler yerinde, bağlantılar sağlam, yeni strateji eksik bağlanmış olmasın.

Amaç yarın strateji eklerken 'nereye bakacağım' sorusunun cevabının doğru kalması (docs/STRATEJI_EKLEME.md).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ZORUNLU = ["README.md", "N_DEVAM.md", "CHANGELOG.md", "docs/README.md", "docs/KURALLAR.md",
           "docs/CALISMA_BICIMI.md", "docs/MIMARI.md", "docs/STRATEJI_EKLEME.md", "docs/plan/README.md"]


@pytest.mark.parametrize("rel", ZORUNLU)
def test_zorunlu_belgeler_var(rel):
    p = ROOT / rel
    assert p.exists() and len(p.read_text(encoding="utf-8")) > 200, rel


def test_belge_baglantilari_kirik_degil():
    kirik = []
    for p in list((ROOT / "docs").rglob("*.md")) + [ROOT / "README.md", ROOT / "N_DEVAM.md", ROOT / "CHANGELOG.md"]:
        for m in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", p.read_text(encoding="utf-8")):
            t = m.group(1).split("#")[0]
            if not t or t.startswith(("http://", "https://")):
                continue
            if not (p.parent / t).exists():
                kirik.append(f"{p.relative_to(ROOT)} -> {t}")
    assert not kirik, kirik


def test_her_strateji_arayuzde_adlandirilmis():
    """PORTED / GROUP_SIDS içindeki her strateji arayüzde açıklamasıyla görünür (api.STRAT_DESC)."""
    from nmemobot.api.api import STRAT_DESC
    from nmemobot.strategies.host import GROUP_SIDS, PORTED
    eksik = [s for s in list(PORTED) + list(GROUP_SIDS) if s[:3] not in STRAT_DESC]
    assert not eksik, f"STRAT_DESC'e eklenmemiş: {eksik} (bkz. docs/STRATEJI_EKLEME.md §7)"


def test_kurallar_tek_yerde():
    """Kural metni yalnız docs/KURALLAR.md'de dursun; N_DEVAM güncel duruma kalsın."""
    devam = (ROOT / "N_DEVAM.md").read_text(encoding="utf-8")
    basliklar = [l for l in devam.splitlines() if l.startswith("#")]
    assert not [b for b in basliklar if "kural" in b.lower()], \
        "kural bölümü N_DEVAM'a geri sızmış — docs/KURALLAR.md tek kaynak"
    assert "docs/KURALLAR.md" in devam
    assert len(devam) < 8000, "N_DEVAM büyüyor: tarihli kayıtlar docs/gunluk/ altına alınmalı"


def test_n9_simleri_kaldirildi():
    for eski in ("nmemobot/supervisor.py", "nmemobot/bekci.py"):
        assert not (ROOT / eski).exists(), f"{eski} geri gelmiş (canlı yol: nmemobot.core.bekci)"


def test_windows_baslatma_wsl_kurulumuna_bakiyor():
    """Bot WSL2'de koşuyor: Windows açılış görevi ve durdurma bayrağı WSL'e gitmeli (28.12 kesintisinin dersi).

    28.12.2026 sabahı bot 6,5 saat kapalı kaldı: zamanlanmış görev Windows'taki .venv'i arıyordu, WSL'i hiç
    uyandırmıyordu. Durdurma bayrağı da Windows klasörüne bırakılıyordu, bot onu görmüyordu."""
    sc = Path("scripts")
    oto = (sc / "otobaslat.ps1").read_text(encoding="utf-8")
    assert "N_MEMOBOT_WSL_BASLAT.bat" in oto, "açılış görevi WSL başlatıcıyı çağırmalı"
    assert "N_MEMOBOT_BEKCI.bat'" not in oto.split("$Bat =")[1].split("\n")[0]

    wsl = (sc / "N_MEMOBOT_WSL_BASLAT.bat").read_text(encoding="utf-8")
    assert "wsl.exe" in wsl and "systemctl --user start nmemobot-bekci" in wsl
    assert "NM_WSL_KULLANICI" in wsl and "NM_WSL_DAGITIM" in wsl      # dağıtım/kullanıcı değiştirilebilir
    assert ".venv\\Scripts" not in wsl                                 # Windows kurulumuna bakmamalı

    dur = (sc / "N_MEMOBOT_DURDUR.bat").read_text(encoding="utf-8")
    assert "wsl.exe" in dur and "~/n-memobot/data/control/durdur.flag" in dur
    assert 'mkdir "data\\control"' not in dur                          # Windows klasörüne bayrak bırakmamalı

    bek = (sc / "N_MEMOBOT_BEKCI.bat").read_text(encoding="utf-8")
    assert "N_MEMOBOT_WSL_BASLAT.bat" in bek                           # Windows .venv yoksa WSL'e yönlendirir
