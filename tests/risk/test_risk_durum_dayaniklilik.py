"""Risk durumunun kalıcılığı ve dayanıklılığı (29.12.2026 baştan okuma turu).

Risk motoru emir açılmadan önceki son kapıdır. İki kusur bulundu, ikisi de sessizdi:
  1. Yeni zirve diske yazılmıyordu → her yeniden başlatmada düşüş kilidi sıfırlanıyordu.
  2. Bozuk state.json motoru kurulamaz yapıyordu → bot açılışta düşüyor, bekçi yeniden başlatıyor, aynı dosyayı
     okuyor: kurtulamayacağı döngü (28-29 gecesi bot 15 kez yeniden başladı).
"""
import json

import pytest

from nmemobot.risk.engine import RiskState

LIM = {"drawdown_lock_pct": 10.0, "daily_loss_limit_pct": 5.0}
T0 = 1_798_000_000_000


@pytest.fixture
def yol(tmp_path):
    return tmp_path / "state.json"


def test_yeni_zirve_diske_yazilir(yol):
    s = RiskState(yol)
    s.update(1000.0, T0, LIM)
    s.update(1200.0, T0 + 100_000, LIM)
    assert json.loads(yol.read_text(encoding="utf-8"))["peak"] == 1200.0


def test_zirve_yeniden_baslatmayi_atlatir_ve_kilit_calisir(yol):
    """Ölçülen vaka: 1000 → 1200 → yeniden başlat → 1080'de %10 düşüş kilidi HİÇ devreye girmiyordu."""
    s = RiskState(yol)
    s.update(1000.0, T0, LIM)
    s.update(1200.0, T0 + 100_000, LIM)

    s2 = RiskState(yol)                       # bot yeniden başladı
    assert s2.peak == 1200.0, "zirve kaybolmuş: düşüş kilidi sıfırlanır"
    ch = s2.update(1080.0, T0 + 200_000, LIM)
    assert "DRAWDOWN_LOCK" in ch
    assert s2.dd_lock is not None


def test_dusus_kilidi_olmadan_zirve_guncel_ozsermayeye_cekilmez(yol):
    """Zirve kaybolursa güncel özsermaye yeni zirve sayılır ve düşüş HİÇ birikmez."""
    s = RiskState(yol)
    s.update(1000.0, T0, LIM)
    s.update(1500.0, T0 + 100_000, LIM)
    s2 = RiskState(yol)
    s2.update(1400.0, T0 + 200_000, LIM)
    assert s2.peak == 1500.0, "düşen özsermaye zirveyi aşağı çekmemeli"


def test_bozuk_dosya_sureci_dusurmez(yol):
    yol.write_text("bu json degil {", encoding="utf-8")
    s = RiskState(yol)                        # çökmemeli
    assert s.load_error and "JSONDecodeError" in s.load_error
    assert s.peak is None and s.dd_lock is None


def test_nesne_olmayan_dosya_dusurmez(yol):
    yol.write_text("[1,2,3]", encoding="utf-8")
    s = RiskState(yol)
    assert s.load_error and "nesne değil" in s.load_error


@pytest.mark.parametrize("bozuk", [{"peak": -5}, {"peak": "cok"}, {"peak": True}, {"day_start": 0},
                                   {"day_start": -1}])
def test_gecersiz_sayilar_bilinmiyor_sayilir(yol, bozuk):
    """Negatif/sıfır/metin zirve sessizce kabul edilirse düşüş hesabı saçmalar."""
    yol.write_text(json.dumps(bozuk), encoding="utf-8")
    s = RiskState(yol)
    for k in bozuk:
        assert getattr(s, k) is None, f"{k} geçersiz değerle yüklendi"
    assert s.load_error


def test_gecersiz_mod_normale_duser(yol):
    yol.write_text(json.dumps({"mode": "UYDURMA"}), encoding="utf-8")
    assert RiskState(yol).mode == "NORMAL"


def test_saglam_dosya_aynen_yuklenir(yol):
    doc = {"day_key": "2026-12-29", "day_start": 1000.0, "peak": 1234.5,
           "dd_lock": {"since_ms": T0}, "daily_lock_day": "2026-12-29", "mode": "REDUCED"}
    yol.write_text(json.dumps(doc), encoding="utf-8")
    s = RiskState(yol)
    assert s.load_error is None
    assert (s.peak, s.day_start, s.mode) == (1234.5, 1000.0, "REDUCED")
    assert s.dd_lock == {"since_ms": T0} and s.daily_lock_day == "2026-12-29"


def test_kilit_diske_yazilir_ve_geri_okunur(yol):
    """Düşüş kilidi yalnız elle sıfırlanır: yeniden başlatma onu kaldırmamalı."""
    s = RiskState(yol)
    s.update(1000.0, T0, LIM)
    s.update(850.0, T0 + 100_000, LIM)
    assert s.dd_lock is not None
    s2 = RiskState(yol)
    assert s2.dd_lock is not None, "yeniden başlatma düşüş kilidini kaldırdı"


def test_elle_sifirlama_kilidi_kaldirir_ve_zirveyi_ceker(yol):
    s = RiskState(yol)
    s.update(1000.0, T0, LIM)
    s.update(850.0, T0 + 100_000, LIM)
    s.manual_reset(850.0)
    assert s.dd_lock is None and s.peak == 850.0 and s.mode == "NORMAL"
    assert RiskState(yol).dd_lock is None
