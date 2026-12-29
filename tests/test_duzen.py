"""Repo düzeni kuralları: belgeler yerinde, bağlantılar sağlam, yeni strateji eksik bağlanmış olmasın.

Amaç yarın strateji eklerken 'nereye bakacağım' sorusunun cevabının doğru kalması (docs/STRATEJI_EKLEME.md).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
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


@pytest.mark.skipif(sys.platform == "win32",
                    reason="is.sh bir WSL/Linux betiği; Windows koşucusunda `bash` WSL saplamasına düşüyor "
                           "('no installed distributions') ve betik hiç çalışmıyor. Bot WSL'de koşuyor, "
                           "bu betiği Windows'ta sınamak anlamsız.")
def test_is_sh_val_komutu_dogrulamalari():
    """is.sh val: olgunluk kapılarının DSR/PBO ölçütünü dolduran optimizasyon koşusu (28.12).

    Elle systemd-run yazmak gerekmesin; tarih sırası ve deneme sayısı koşu başlamadan doğrulansın."""
    import subprocess
    sh = ["bash", "tools/wsl/is.sh"]

    def ko(*a):
        return subprocess.run(sh + list(a), capture_output=True, text=True)

    r = ko("val")
    assert r.returncode == 2 and "STRATEJI|hepsi" in r.stdout and "OOS_BASI" in r.stdout
    r = ko("val", "S20", "2026-10-01", "2024-01-01", "2026-12-27")       # ters sıra
    assert r.returncode == 2 and "BASLANGIC < OOS_BASI < BITIS" in r.stdout
    r = ko("val", "S20", "2024-01-01", "2026-10-01", "27-12-2026")       # biçim
    assert r.returncode == 2 and "YYYY-MM-DD" in r.stdout
    r = ko("val", "S20", "2024-01-01", "2026-10-01", "2026-12-27", "0")  # deneme
    assert r.returncode == 2 and "pozitif tam sayı" in r.stdout

    src = Path("tools/wsl/is.sh").read_text(encoding="utf-8")
    assert "nmemobot-val" in src and "--oos" in src
    assert 'aktif val && ' not in src and "val zaten koşuyor" in src     # koşan işin üstüne yazmaz
    assert "GROUP_SIDS" in src                                          # grup stratejileri 'hepsi'ye girmez
    assert "ayar yazılmaz" in src                                       # N5-05: uygulama onayla
    for i in ("durum)", "bekci gecmis katalog backtest val"):
        assert i in src


def test_ui_servisi_kurulumda_ve_bekciden_bagimsiz():
    """Arayüz kendi systemd servisinde: bot durdurulunca panel açık kalır (28.12 kullanıcı kararı)."""
    svc = Path("tools/wsl/nmemobot-ui.service").read_text(encoding="utf-8")
    assert "-m nmemobot ui" in svc and "Restart=always" in svc
    assert "EnvironmentFile" not in svc                      # arayüz borsaya bağlanmaz: anahtar istemez
    kur = Path("tools/wsl/kur.sh").read_text(encoding="utf-8")
    assert "nmemobot-ui.service" in kur and "enable nmemobot-ui.service" in kur

    sup = Path("nmemobot/core/supervisor.py").read_text(encoding="utf-8")
    assert "def restart_external_ui" in sup and "try-restart" in sup   # güncelleme sonrası arayüz de yenilenir
    assert "ui_listening" in sup                                      # portu dinleyen varsa ikinci arayüz açılmaz


def test_kaynak_dokumu_guncel():
    """N8-04/N9-07: eski repodan taşınan her dosya kayıtta olmalı (eski repo arşivlenmeden önce tek döküm).

    Yeni bir dosya 'Kaynak: <repo> ... @ <commit>' başlığıyla taşındığında bu test kırmızı yanar:
    `python tools/kaynak_dokumu.py` ile kayıt tazelenir."""
    import subprocess
    r = subprocess.run([sys.executable, "tools/kaynak_dokumu.py", "--kontrol"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    kayit = json.loads(Path("registers/N_PORT_REGISTER.json").read_text(encoding="utf-8"))
    assert kayit["ozet"]["dosya"] >= 49 and set(kayit["ozet"]["repolar"]) == {"wolcady/Memobot"}
    assert "Memobot-Hisse" in kayit["kural"] and "SİLİNMEZ" in kayit["kural"]
    assert kayit["ozet"]["turler"].get("BELİRSİZ") is None          # her dosyanın taşıma türü belli
    for yol, v in kayit["dosyalar"].items():
        assert v["commit"].startswith("4513deb"), yol              # tek kaynak sürüm
        assert v["tur"] in ("TAŞI", "SADELEŞTİRİLDİ", "UYARLANDI", "YENİ", "HAZIR"), (yol, v["tur"])


def test_tasima_kurali_belgede():
    """28.12 kullanıcı kuralı: taşıma olduğu gibi kopyalamak değil, sadeleştirip sağlamlaştırmaktır."""
    cb = Path("docs/CALISMA_BICIMI.md").read_text(encoding="utf-8")
    assert "Taşıma: olduğu gibi değil, sadeleştirerek" in cb
    assert "SADELEŞTİRİLDİ" in cb and "Davranış değişmez" in cb      # matematik/eşik/risk aynı kalır
    sys.path.insert(0, "tools")
    from kaynak_dokumu import tur_of
    assert tur_of("(SADELEŞTİRİLDİ)") == tur_of("(SADELESTIRILDI)") == "SADELEŞTİRİLDİ"


def test_kabuk_betikleri_calistirilabilir():
    """Her .sh dosyası depoda çalıştırılabilir (100755) olmalı.

    28.12.2026: `./tools/wsl/kur.sh` kullanıcıda "Permission denied" verdi — dosya 100644 olarak işlenmişti.
    Kurulum betiği çalışmayınca arayüz servisi kurulamadı ve bot her güncellemede arayüzü düşürmeye devam etti.
    Aynı depoda `is.sh` 100755'ti, yani kusur tek dosyadaydı ve kimse fark etmedi.
    """
    r = subprocess.run(["git", "ls-files", "-s"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    hatali = []
    for satir in r.stdout.splitlines():
        mod, _, _, yol = satir.split(maxsplit=3)
        if yol.endswith(".sh") and mod != "100755":
            hatali.append(f"{yol} ({mod})")
    assert not hatali, ("çalıştırma izni olmayan kabuk betikleri: " + ", ".join(hatali) +
                        " — düzeltme: git update-index --chmod=+x <yol>")
