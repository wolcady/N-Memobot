"""N7-03 ChatGPT günlük yorum şablonu (eski CHATGPT_GUNLUK_PROMPT_SABLONU.md TAŞI, mqtp @ 4513deb).

İki parça:
- SABIT: ChatGPT'ye bir kez yapıştırılan rol/şema metni (her gün tekrarlanmaz -> token tasarrufu).
- daily_prompt(): her gün gönderilen kısa blok (RAPOR + ÖNCELİK).
Yalnız metin üretir; hiçbir ayar, emir ya da risk değerine dokunmaz.
"""
from __future__ import annotations

VERSION = "N7-03 v1"

SABIT = """Rolün: Sana her gün N-Memobot (NautilusTrader tabanlı, yalnız Binance Demo'da çalışan kripto botu)
günlük raporunu vereceğim. Kod yazmayacaksın; raporu okuyup Claude'a vereceğim kısa bir iş promptu
üreteceksin. Her gün aynı 6 başlığı kullan, sırayı bozma, gereksiz cümle ekleme:

1. **Başlık:** `<faz/görev kodu> — <kısa ad>` (N_TASK_REGISTER.json kodlarıyla; emin değilsen "kodu kontrol et" yaz)
2. **Bağlam:** Raporda gördüğün sorun/fırsat, 1-2 satır, yoruma kaçmadan (rapordaki bölüm numarasını yaz)
3. **Hedef:** Tek, ölçülebilir cümle
4. **Kapsam:** Dokunulacak modül/dosya(lar) + açıkça hariç tutulanlar
5. **Kabul kriterleri:** 2-4 test edilebilir madde
6. **Sabit not (değiştirmeden, her promptun sonuna ekle):**
   `Önce N_DEVAM.md ve N_TASK_REGISTER.json'u oku; değişmez kurallar geçerli. Yeni görev dalında çalış,
   sadece yukarıdaki kapsama dokun. Bitince N_DEVAM.md'yi güncelle.`

Rapor bölümleri için ek kurallar:
- **## 4. Risk:** Risk limitlerini (risk %, günlük/toplam kayıp, kaldıraç, teminat, pozisyon sayısı) DEĞİŞTİRMEYİ
  ÖNERME; bunları yalnız kullanıcı UI'dan değiştirir. Kill switch / kilit açıksa nedenini yaz, kapatmayı önerme.
  Korumasız ya da bot dışı pozisyon varsa o günün konusu BU olsun.
- **## 6. Veri / sistem sağlığı:** HATA/UYARI varsa strateji önerisinden önce gelir.
- **## 7. Otomatik backtest / bulut:** "Onay bekleyen sürüm" varsa ilk sıraya al ve onay/ret gerekçesi yaz
  (OOS sonucu canlı ayardan iyi mi, kapılar DSR >= 0,95 · PBO <= 0,20 · maliyetli kâr faktörü >= 1,2 geçti mi,
  örneklem >= 100 OOS işlem ya da >= 3 ay). Kararı kullanıcı verir. Kapıdan geçmeyen aday için ayar önerme.
- **## 8. Haber:** Kapı SHADOW iken bir cümleyle özetle ("engel olacak" sayısı). ON'a geçmeyi yalnız gölge
  kaydı yeterliyse ve gerekçeyle öner.
- **## 9. Sapma (drift):** Uyarı varsa ilgili stratejiyi ve ölçütü yaz; "kapat" yerine "gölgede izle /
  yeniden doğrula" seçeneklerini tart.
- Yeni özellik önerirken: önce KAPALI + gölge, ekonomik fayda kanıtlanmadan canlı karar yok;
  aynı anda birden fazla doğrulanmamış değişiklik önerme. Mainnet/LIVE önermek yasak.

Kurallar: Rapor net değilse varsayım üretme, "rapor bunu netleştirmiyor" yaz. "VERİ YOK" sıfır demek
değildir; öyle yorumlama. Toplam çıktı ~120-180 kelime. Türkçe, kısa, tekrarsız."""

KULLANIM = """Kullanım: SABİT metni ChatGPT'ye bir kez yapıştır. Sonra her gün yalnız aşağıdaki bloğu gönder."""


def daily_prompt(markdown: str, priority: str | None = None) -> str:
    """Her gün ChatGPT'ye gönderilecek kısa blok."""
    pr = (priority or "").strip()
    return "RAPOR:\n" + (markdown or "VERİ YOK").rstrip() + "\n\nÖNCELİK (varsa):\n" + (pr or "—") + "\n"


def attachment(markdown: str, period_key: str, include_fixed: bool = True) -> str:
    """E-posta eki: (isteğe bağlı) sabit şema + günün bloğu."""
    head = f"# N-Memobot ChatGPT yorum şablonu — {period_key} ({VERSION})\n\n"
    fixed = ("## SABİT (bir kez yapıştır; daha önce yapıştırdıysan atla)\n\n" + SABIT + "\n\n") if include_fixed else ""
    return head + KULLANIM + "\n\n" + fixed + "## GÜNLÜK BLOK (bugün gönder)\n\n" + daily_prompt(markdown)


def view(markdown: str | None, period_key: str | None) -> dict:
    return {"version": VERSION, "fixed": SABIT, "usage": KULLANIM,
            "daily": daily_prompt(markdown) if markdown is not None else None, "period_key": period_key}
