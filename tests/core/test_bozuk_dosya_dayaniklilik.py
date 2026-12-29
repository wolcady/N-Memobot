"""Bozuk durum/ayar dosyası: çökme değil, anlaşılır hata ve fail-closed.

29.12.2026 — bir günde dört modülde aynı kusur çıktıktan sonra (haber engine.json, risk state.json,
koordinatör politikası, puan defteri) tüm kod tabanı tarandı.  Ortak sebep: dosya JSON olarak geçerli ama
NESNE değilse (``[1,2]``, ``"metin"``, ``3``) ``json.loads`` sorunsuz döner ve patlama bir satır sonra
``.get``/``.items`` çağrısında ``AttributeError`` olarak gelir — çağrı yerlerindeki
``except (OSError, ValueError)`` bunu yakalamaz.

Buradaki testler o sınıfın tamamını sınar: önce yardımcının kendisini, sonra canlı yoldaki her dosyanın
bozuk biçimle ne yaptığını.  Ölçülen asıl vaka en altta: liste biçimli ``risk_limits.json``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nmemobot.core.jsonio import JSONBicimHatasi, coz_nesne, oku_liste, oku_nesne, satirlar

NESNE_OLMAYAN = ["[1, 2, 3]", '"metin"', "3", "3.5", "true", "null"]


# ---------------------------------------------------------------- yardımcı
def test_nesne_okunur(tmp_path: Path):
    p = tmp_path / "a.json"
    p.write_text('{"x": 1}', encoding="utf-8")
    assert oku_nesne(p) == {"x": 1}


@pytest.mark.parametrize("ham", NESNE_OLMAYAN)
def test_nesne_olmayan_valueerror_verir(tmp_path: Path, ham: str):
    """Asıl kusur: bunların hepsi geçerli JSON.  AttributeError DEĞİL, ValueError gelmeli ki
    mevcut `except (OSError, ValueError)` blokları çalışsın."""
    p = tmp_path / "a.json"
    p.write_text(ham, encoding="utf-8")
    with pytest.raises(ValueError):          # JSONBicimHatasi, ValueError türevi
        oku_nesne(p)


def test_bicim_hatasi_valueerror_turevi():
    assert issubclass(JSONBicimHatasi, ValueError)
    # AttributeError/TypeError DEĞİL: eski kusurun ta kendisi oydu
    assert not issubclass(JSONBicimHatasi, (AttributeError, TypeError))


def test_bozuk_json_valueerror(tmp_path: Path):
    p = tmp_path / "a.json"
    p.write_text("{bozuk", encoding="utf-8")
    with pytest.raises(ValueError):
        oku_nesne(p)


def test_dosya_yoksa_varsayilan_kopyasi(tmp_path: Path):
    vars_ = {"a": 1}
    d = oku_nesne(tmp_path / "yok.json", varsayilan=vars_)
    d["a"] = 999                              # çağıran değiştirse bile
    assert vars_ == {"a": 1}, "varsayılan sözlük paylaşılmamalı (kopya dönmeli)"


def test_dosya_yoksa_varsayilansiz_filenotfound(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        oku_nesne(tmp_path / "yok.json")


def test_nesne_olmayanda_sessizce_varsayilana_donulmez(tmp_path: Path):
    """Bozuk dosyada varsayılana dönmek YANLIŞ: kullanıcı kendi ayarının yürürlükte olduğunu sanır."""
    p = tmp_path / "a.json"
    p.write_text("[1,2]", encoding="utf-8")
    with pytest.raises(ValueError):
        oku_nesne(p, varsayilan={"a": 1})


def test_coz_nesne_bayt_ve_metin():
    assert coz_nesne(b'{"x": 1}') == {"x": 1}
    assert coz_nesne('{"x": 1}') == {"x": 1}
    with pytest.raises(JSONBicimHatasi):
        coz_nesne(b"[1,2]")


def test_oku_liste(tmp_path: Path):
    p = tmp_path / "a.json"
    p.write_text("[1,2]", encoding="utf-8")
    assert oku_liste(p) == [1, 2]
    p.write_text('{"x":1}', encoding="utf-8")
    with pytest.raises(JSONBicimHatasi):
        oku_liste(p)


# ---------------------------------------------------------------- JSONL
def test_satirlar_yarim_son_satiri_atlar(tmp_path: Path):
    """Defterler eklemeli yazılır; süreç yazarken kesilirse son satır yarım kalır.  Tek yarım satır
    tüm defteri okunamaz yapmamalı."""
    p = tmp_path / "d.jsonl"
    p.write_text('{"a":1}\n{"a":2}\n{"a":3', encoding="utf-8")
    kayitlar, atlanan = satirlar(p)
    assert [r["a"] for r in kayitlar] == [1, 2]
    assert atlanan == 1, "atlanan sayısı dönmeli: 'boş defter' ile 'kısmen bozuk' ayırt edilebilsin"


def test_satirlar_nesne_olmayan_satiri_atlar(tmp_path: Path):
    p = tmp_path / "d.jsonl"
    p.write_text('{"a":1}\n[1,2]\n5\n{"a":2}\n', encoding="utf-8")
    kayitlar, atlanan = satirlar(p)
    assert [r["a"] for r in kayitlar] == [1, 2]
    assert atlanan == 2


def test_satirlar_bos_satirlari_saymaz(tmp_path: Path):
    p = tmp_path / "d.jsonl"
    p.write_text('{"a":1}\n\n   \n{"a":2}\n', encoding="utf-8")
    kayitlar, atlanan = satirlar(p)
    assert len(kayitlar) == 2 and atlanan == 0


def test_satirlar_dosya_yoksa_bos(tmp_path: Path):
    assert satirlar(tmp_path / "yok.jsonl") == ([], 0)


# ---------------------------------------------------------------- risk limitleri (ÖLÇÜLEN VAKA)
def _limit_yaz(p: Path, lim: dict | None = None) -> None:
    from nmemobot.risk.limits import DEFAULTS, PROFILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": 2, "profiles": {PROFILE: {"limits": dict(lim or DEFAULTS), "version": 1}}}),
                 encoding="utf-8")


@pytest.mark.parametrize("ham", NESNE_OLMAYAN)
def test_liste_bicimli_risk_limits_limitserror_verir(tmp_path: Path, ham: str):
    """ÖLÇÜLEN KUSUR.  `read_profiles` doğrudan json.loads çağırıyordu; dosya nesne değilse `d.get`
    AttributeError atıyordu ve ÇAĞIRANLARIN HİÇBİRİ onu yakalamıyordu:

      * `effective`  -> except (ValueError, OSError)
      * `_user_leverage` -> except LimitsError

    Sonucu ikiydi: (1) ExecutionCore.on_start düşüyor, bot hiç açılmıyor, bekçi yeniden başlatıyor ve
    aynı dosyayı okuyor — kurtulamayacağı döngü; (2) kontrol döngüsünde hata genel yakalandığı için
    `limits_error` YAZILMIYOR, yani 'bozuk ayar = yeni giriş durur' kuralı sessizce devre dışı kalıyordu.
    """
    from nmemobot.risk.limits import LimitsError, effective
    p = tmp_path / "risk_limits.json"
    p.write_text(ham, encoding="utf-8")
    with pytest.raises(LimitsError):          # AttributeError DEĞİL
        effective(p)


def test_bozuk_risk_limits_kullanici_leverage_varsayilana_duser(tmp_path: Path):
    """`_user_leverage` yalnız LimitsError yakalıyor; biçim hatası artık oraya LimitsError olarak gelir,
    yani düğüm kurulabilir (eskiden AttributeError ile bot hiç açılmıyordu)."""
    from nmemobot.core.node import _user_leverage
    from nmemobot.risk.limits import DEFAULTS

    class _P:
        def __init__(self, d): self.data_dir = d
    class _E:
        risk_import_from = None
    class _S:
        def __init__(self, d): self.paths, self.execution = _P(d), _E()

    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "risk_limits.json").write_text("[1,2]", encoding="utf-8")
    assert _user_leverage(_S(tmp_path)) == int(DEFAULTS["leverage"])


def test_gecerli_risk_limits_hala_okunur(tmp_path: Path):
    """Savunma eklerken normal yol bozulmamalı."""
    from nmemobot.risk.limits import effective
    p = tmp_path / "risk_limits.json"
    _limit_yaz(p, {"leverage": 5})
    lim, info = effective(p)
    assert lim["leverage"] == 5 and info["version"] == 1


@pytest.mark.parametrize("ham", NESNE_OLMAYAN)
def test_import_legacy_bozuk_kaynagi_aktarmaz(tmp_path: Path, ham: str):
    """Eski bottan aktarım: bozuk kaynak sessizce aktarılmamalı.  ValueError yeterli — `on_start`
    bu çağrıyı `except Exception` ile sarıyor ve hatayı günlüğe yazıp bot açılmaya devam ediyor."""
    from nmemobot.risk.limits import import_legacy
    src = tmp_path / "eski.json"
    src.write_text(ham, encoding="utf-8")
    hedef = tmp_path / "yeni.json"
    with pytest.raises(ValueError):
        import_legacy(hedef, str(src))
    assert not hedef.exists(), "bozuk kaynak aktarılmamalı"


# ---------------------------------------------------------------- çalışma modları
@pytest.mark.parametrize("ham", NESNE_OLMAYAN)
def test_bozuk_execution_modes_valueerror(tmp_path: Path, ham: str):
    """`load_modes` try/except'siz `.items()` çağırıyordu.  `_reload_limits` içinden çağrılıyor ve
    oradaki except (LimitsError, ValueError, OSError) AttributeError'ı yakalamıyordu — yani bozuk
    execution_modes.json da botu açılışta düşürüyordu."""
    from nmemobot.execution.core import load_modes
    p = tmp_path / "execution_modes.json"
    p.write_text(ham, encoding="utf-8")
    with pytest.raises(ValueError):
        load_modes(p)


def test_gecerli_modes_okunur(tmp_path: Path):
    from nmemobot.execution.core import DEFAULT_MODES, load_modes
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"operator_confirm": True}), encoding="utf-8")
    d = load_modes(p)
    assert d["operator_confirm"] is True
    assert d["external_policy"] == DEFAULT_MODES["external_policy"], "verilmeyen mod varsayılanda kalmalı"


def test_modes_dosya_yoksa_varsayilan(tmp_path: Path):
    from nmemobot.execution.core import DEFAULT_MODES, load_modes
    assert load_modes(tmp_path / "yok.json") == DEFAULT_MODES


# ---------------------------------------------------------------- diğer canlı yol dosyaları
@pytest.mark.parametrize("ham", ["[1,2]", '"metin"', "3"])
def test_haber_kapisi_bozuk_dosyada_cokmez(tmp_path: Path, ham: str):
    """Kapı modu karar yolunda: bozuk dosya sinyal anında çökme üretmemeli."""
    from nmemobot.news.gate import read
    p = tmp_path / "news_gate.json"
    p.write_text(ham, encoding="utf-8")
    d, err = read(p)
    assert err, "hata bildirilmeli"
    assert isinstance(d, dict), "varsayılanlarla dönülmeli, çökülmemeli"


@pytest.mark.parametrize("ham", ["[1,2]", '"metin"'])
def test_puan_defteri_bozuk_dosyada_unrated(tmp_path: Path, ham: str):
    """`score_for` HER KARARDA çağrılıyor (strategies/host.py); bozuk defter botu sinyal anında
    düşürürdü.  Puansız strateji karara giremediği için UNRATED fail-closed yön."""
    from nmemobot.coordinator.scorebook import load, score_for
    p = tmp_path / "scorebook.json"
    p.write_text(ham, encoding="utf-8")
    d = load(p)
    assert d is None, "nesne olmayan defter None dönmeli (puanlar bilinmiyor)"
    assert score_for(d, "S20_SUPERTREND", "BTCUSDT", {})["status"] == "UNRATED"


@pytest.mark.parametrize("ham", ["[1,2]", '"metin"'])
def test_gruplar_bozuk_dosyada_bos_baslar(tmp_path: Path, ham: str):
    """S17/S19 grup durumu bozuksa gruplar boş başlar (çökme yok) — gölgede zaten kapalı."""
    from nmemobot.execution.groups import GroupMixin
    p = tmp_path / "groups.json"
    p.write_text(ham, encoding="utf-8")

    class _Cfg:
        data_dir = str(tmp_path)

    class _G(GroupMixin):
        config = _Cfg()

    (tmp_path / "execution").mkdir()
    (tmp_path / "execution" / "groups.json").write_text(ham, encoding="utf-8")
    g = _G()
    g._group_init()
    assert g.groups == {}, "bozuk grup durumu: gruplar boş başlar, çökme yok"
