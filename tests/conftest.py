"""N9: testler paket yapısını yansıtan alt klasörlerde; ortak yardımcılar (ui_fixture, ui_e2e_lib, news_fixtures,
parity_sim) ve fixtures/ ile ref/ tests/ kökünde kalır."""
import sys
from pathlib import Path

import pytest

_T = str(Path(__file__).resolve().parent)
if _T not in sys.path:
    sys.path.insert(0, _T)


@pytest.fixture(autouse=True)
def _binance_erisim_yoklamasi_kapali(monkeypatch):
    """Testler ağa ÇIKMAZ: bekçinin Binance erişim ön yoklaması varsayılan olarak 'erişim var' döner.

    29.12.2026: ön yoklama eklenince mevcut bekçi testleri her turda gerçek HTTP denemesi yapmaya başladı
    (tek koşuda 1010 deneme) ve süit zaman aşımına uğradı. Davranışı sınayan test bunu kendisi override eder.
    """
    try:
        from nmemobot.core import supervisor
    except Exception:                                  # noqa: BLE001 - modül yoksa yapacak bir şey yok
        return
    # Gerçek fonksiyonu sınamak isteyen test bunu kullanır (fixture autouse olduğu için adı gölgelenir).
    supervisor._binance_hazir_gercek = supervisor.binance_hazir
    monkeypatch.setattr(supervisor, "binance_hazir", lambda clock=None: (True, "test: yoklama kapalı"),
                        raising=False)
