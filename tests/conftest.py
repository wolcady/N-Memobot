"""N9: testler paket yapısını yansıtan alt klasörlerde; ortak yardımcılar (ui_fixture, ui_e2e_lib, news_fixtures,
parity_sim) ve fixtures/ ile ref/ tests/ kökünde kalır."""
import sys
from pathlib import Path

_T = str(Path(__file__).resolve().parent)
if _T not in sys.path:
    sys.path.insert(0, _T)
