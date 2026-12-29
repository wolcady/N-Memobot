"""Diskten JSON okuma: bozuk dosya ÇÖKME değil, anlaşılır hata üretir.

29.12.2026 — niçin var: bir günde dört ayrı modülde aynı kusur bulundu (haber ``engine.json``, risk
``state.json``, koordinatör politikası, puan defteri).  Hepsinin deseni aynıydı::

    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        ...d.get("x")...
    except (OSError, ValueError):
        ...

Dosya bir NESNE değilse (``[1,2]``, ``"metin"``, ``3``) ``json.loads`` sorunsuz döner; patlama bir satır
sonra ``.get``/``.items`` çağrısında ``AttributeError`` olarak gelir ve o ``except`` onu **yakalamaz**.
Üç sonucu ölçüldü:

* ``risk_limits.json`` liste ise ``ExecutionCore.on_start`` düşüyordu → bot hiç açılmıyor, bekçi
  yeniden başlatıyor, aynı dosyayı okuyor: kurtulamayacağı döngü.
* Aynı dosya kontrol döngüsünde okunduğunda hata genel olarak yakalanıyor ama ``limits_error``
  **yazılmıyordu** → "bozuk ayar = yeni giriş durur" kuralı sessizce devre dışı kalıyordu.
* Bozuk puan defteri botu sinyal geldiği anda düşürüyordu (``score_for`` her kararda çağrılıyor).

Çözüm, her çağrı yerine ``AttributeError`` eklemek değil: okumayı **baştan** tip hatası üretmeyecek hale
getirmek.  Buradaki işlevler beklenen biçim tutmazsa ``JSONBicimHatasi`` atar; o da ``ValueError``
olduğundan mevcut ``except (OSError, ValueError)`` blokları hiç değişmeden doğru çalışır.

Kural (``tools/tarama.py`` bunu artık zorluyor): **diskten okunan her şey bozuk olabilir ve bozukluk
çökme değil, bilinmiyor/fail-closed üretmelidir.**
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = ["JSONBicimHatasi", "oku_nesne", "oku_liste", "coz_nesne", "satirlar"]


class JSONBicimHatasi(ValueError):
    """Dosya okundu ve JSON olarak çözüldü ama beklenen biçimde değil.

    ``ValueError`` türevi olması bilinçli: çağrı yerlerindeki ``except (OSError, ValueError)`` blokları
    bozuk biçimi de yakalasın, her birine ayrıca ``AttributeError`` yazmak gerekmesin.
    """


def coz_nesne(ham: str | bytes, *, ad: str = "JSON") -> dict[str, Any]:
    """Metni/baytı çöz ve bir NESNE olduğunu doğrula.  Değilse ``JSONBicimHatasi``.

    Ağdan ya da şifre çözücüden gelen gövdeler için; dosya için ``oku_nesne`` kullan.
    """
    d = json.loads(ham)
    if not isinstance(d, dict):
        raise JSONBicimHatasi(f"{ad} bir nesne değil ({type(d).__name__})")
    return d


def oku_nesne(path: str | Path, *, varsayilan: dict[str, Any] | None = None,
              ad: str | None = None) -> dict[str, Any]:
    """Dosyayı oku ve NESNE olarak döndür.

    * Dosya yoksa: ``varsayilan`` verilmişse onun **kopyası**, verilmemişse ``FileNotFoundError``.
      (Kopya, çağıranın varsayılanı kazara değiştirmesini engeller.)
    * JSON bozuksa: ``json.JSONDecodeError`` (``ValueError`` türevi).
    * JSON geçerli ama nesne değilse: ``JSONBicimHatasi`` — sessizce varsayılana DÖNÜLMEZ, çünkü
      kullanıcı ayarının yürürlükte olduğunu sanabilir.
    """
    p = Path(path)
    etiket = ad or p.name
    if not p.exists():
        if varsayilan is None:
            raise FileNotFoundError(str(p))
        return dict(varsayilan)
    return coz_nesne(p.read_text(encoding="utf-8"), ad=etiket)


def oku_liste(path: str | Path, *, varsayilan: list[Any] | None = None,
              ad: str | None = None) -> list[Any]:
    """Dosyayı oku ve LİSTE olarak döndür.  Kurallar ``oku_nesne`` ile aynı."""
    p = Path(path)
    etiket = ad or p.name
    if not p.exists():
        if varsayilan is None:
            raise FileNotFoundError(str(p))
        return list(varsayilan)
    d = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(d, list):
        raise JSONBicimHatasi(f"{etiket} bir liste değil ({type(d).__name__})")
    return d


def satirlar(path: str | Path, *, ad: str | None = None) -> tuple[list[dict[str, Any]], int]:
    """JSONL dosyasını oku: ``(kayıtlar, atlanan_satır_sayısı)``.

    Defterler (``trades_*.jsonl``, ``ledger.jsonl``, anlık görüntüler) eklemeli yazılır; süreç yazarken
    kesilirse **son satır yarım kalır**.  Tek yarım satırın tüm defteri okunamaz yapması yanlış: o satır
    atlanır, kaçı atlandığı DÖNER ki çağıran "defter boş" ile "defter kısmen bozuk"u ayırabilsin ve
    raporda gösterebilsin.  Nesne olmayan satırlar da (liste, sayı) atlanır.

    Dosya yoksa ``([], 0)``.  Okuma hatası (``OSError``) yukarı verilir: o, bozuk satır değil, erişim sorunu.
    """
    p = Path(path)
    if not p.exists():
        return [], 0
    kayitlar: list[dict[str, Any]] = []
    atlanan = 0
    for ln in p.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            atlanan += 1
            continue
        if not isinstance(r, dict):
            atlanan += 1
            continue
        kayitlar.append(r)
    return kayitlar, atlanan
