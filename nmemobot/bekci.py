"""N9 geçici yönlendirme (şim): eski modül yolu nmemobot.bekci -> nmemobot.core.bekci.
Çalışan bekçi güncelleme sırasında eski yolu çağırır (`-m nmemobot.bekci`); bir sürüm sonra silinir (N9 §4.1)."""
import sys

from nmemobot.core import bekci as _m

if __name__ == "__main__":
    sys.exit(_m.main())
sys.modules[__name__] = _m
