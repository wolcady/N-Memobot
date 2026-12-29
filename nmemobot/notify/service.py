"""N7-01 Telegram bildirim servisi + N7-04 'bot yanıt vermiyor' uyarısı.  Ayrı süreç: python -m nmemobot bildirim
(bekçi başlatır ve ayakta tutar; bot kilitlense de çalışır).  Emir/strateji yoluna DOKUNMAZ: yalnız dosya okur.

Kaynak: wolcady/Memobot notify/service.py + messages.py @ 4513deb (kurallar TAŞI; kaynak N-Memobot dosyaları):
  * işlem defteri data/ledger/trades_*.jsonl (giriş, kapanış, kill switch, risk kilitleri, korumasız kapatma,
    dış pozisyon, grup durumları, limit hatası, ROUND_TRIP)
  * bekçi olayları data/bekci_state.json (güncelleme, geri alma, asılı/sağlıksız yeniden başlatma)
  * sağlık: data/status/feed.json yaşı (bot yanıt vermiyor -> son bilinen açık pozisyonlar + stop durumu,
    data/status/execution.json) ve korumasız pozisyon (stop yok)
Gönderim: tek tek, >= 1,1 sn ara; ağ/5xx -> 5, 15, 45, 120, 300 sn yeniden dene (en çok 6); 429 -> Retry-After;
400/401/403/404 -> denenmez (ayar sorunu, UI'da görünür).  Olay kimliğiyle bir kez; ilk açılışta geçmiş gönderilmez.
Token: güvenli depo (DPAPI / AES-GCM), yanıtlarda maskeli; bot komut OKUMAZ (getUpdates yalnız sohbet bulmak için).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from nmemobot.core.secret_store import SecretStoreError, pick_backend
from nmemobot.notify.telegram import TOKEN_RE, TelegramClient, TelegramError

RETRY_S = (5, 15, 45, 120, 300)
MAX_ATTEMPTS = 6
MIN_GAP_S = 1.1
TAG = "TELEGRAM"
FEED_STALE_S = 120
# Haber kapsamı bu süreden eski yazıldıysa Actor yanıt vermiyor sayılır. En yavaş kaynak 1 saatte bir yoklanıyor
# ve persist 30 sn'de bir yazıyor; 20 dakika hem yanlış alarm vermeyecek kadar geniş, hem 29.12 sabahındaki
# 6 saatlik sessizliği erken yakalayacak kadar dar.
HABER_BAYAT_S = 1200
CATEGORIES = {"trade": ("İşlemler (giriş / kapanış)", True), "risk": ("Risk ve kill switch", True),
              "system": ("Sistem (bekçi, güncelleme, limit hatası)", True), "health": ("Sağlık (bot yanıt vermiyor, korumasız)", True),
              "rejects": ("Reddedilen niyetler", False), "quant": ("Onay adayı / sapma (drift)", True)}
DEFAULT = {"enabled": False, "chat_id": None, "chat_label": None,
           "categories": {k: v[1] for k, v in CATEGORIES.items()}}


def now_ms() -> int:
    return int(time.time() * 1000)


def _f(x, d=4):
    try:
        return f"{float(x):.{d}f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return "—"


def ledger_message(r: dict) -> tuple[str, str] | None:
    """(kategori, metin) ya da None.  Metin Türkçe, sayılar defterdeki gibi (uydurma yok)."""
    t = r.get("t")
    s = str(r.get("s") or r.get("sym") or "").removesuffix("-PERP")
    if t == "entry_submitted":
        return "trade", (f"🟢 GİRİŞ {s} {r.get('side')} · miktar {r.get('qty')} · ref {r.get('ref')} · stop {r.get('sl')}"
                         + (f" · hedef {r.get('tp')}" if r.get("tp") not in (None, "None") else "") + f"\nStrateji: {r.get('src')}")
    if t == "position_closed":
        net = r.get("net")
        ic = "✅" if (net or 0) > 0 else "🔴"
        return "trade", (f"{ic} KAPANDI {s} {r.get('side')} · net {_f(net, 2)} USDT · neden {r.get('why')}\n"
                         f"Giriş {_f(r.get('avg_px_open'))} → çıkış {_f(r.get('avg_px_close'))} · strateji {r.get('src')}")
    if t == "kill_switch":
        return "risk", "⛔ KILL SWITCH AÇIK: yeni giriş yok (kapanış serbest; kendiliğinden sıfırlanmaz)" if r.get("on") \
            else "Kill switch kapatıldı (kullanıcı)"
    if t == "risk_state" and r.get("code") in ("DRAWDOWN_LOCK", "DAILY_LOSS_LIMIT", "DRAWDOWN_REDUCED_RISK", "REDUCED", "NORMAL"):
        return "risk", f"⚠️ RİSK {r.get('code')} · özsermaye {_f(r.get('equity'), 2)} · mod {r.get('mode')}"
    if t == "risk_manual_reset":
        return "risk", f"Düşüş kilidi elle sıfırlandı ({r.get('by')})"
    if t == "unprotected_close":
        return "health", f"🚨 KORUMASIZ POZİSYON KAPATILDI {s} (30 sn'den uzun stop yoktu)"
    if t == "duplicate_position_records":               # mutabakat anomalisi: slotlar boşuna dolar
        return "health", (f"🚨 {s}: AYNI SEMBOLDE {r.get('n')} POZİSYON KAYDI ({', '.join(r.get('sides') or [])}). "
                          f"Kapatma emirleri reddedilebilir ve pozisyon slotları boşuna dolar; "
                          f"botun yeniden başlatılması gerekiyor.")
    if t == "unprotected_close_gaveup":                 # kapatma üst üste reddedildi: bot kendi başına çözemez
        return "health", (f"🚨 {s}: KORUMASIZ POZİSYON KAPATILAMIYOR ({r.get('tries')} deneme reddedildi). "
                          f"Pozisyon kaydı borsayla uyuşmuyor olabilir; botun yeniden başlatılması gerekebilir.")
    if t == "external_position":
        return "health", f"⚠️ Bot dışı pozisyon {s} {r.get('side')} {r.get('qty')} · politika {r.get('policy')}"
    if t == "limits_error":
        return "system", f"🚨 Risk ayarı geçersiz: yeni giriş DURDU — {r.get('why')}"
    if t == "group_state" and r.get("to") in ("ACTIVE", "CLOSED", "RECOVERY", "FAILED"):
        return "trade", f"Grup {r.get('gid')} ({r.get('src')}): {r.get('from')} → {r.get('to')} · {r.get('why')}"
    if t == "roundtrip_result":
        return "system", f"ROUND_TRIP {r.get('s')}: {r.get('result')} — {r.get('why')}"
    if t in ("intent_rejected", "group_rejected"):
        return "rejects", f"Niyet reddi {s or r.get('gid')} ({r.get('src')}): {r.get('why')}"
    return None


BEKCI_TR = {"ROLLED_BACK": "🚨 Bekçi yeni sürümü GERİ ALDI", "UPDATE_BLOCKED": "⚠️ Güncelleme durdu",
            "UPDATED": "Bot güncellendi (yeni sürüm sağlıklı)", "UPDATE_FAILED": "🚨 Güncelleme başarısız",
            "CRASHED": "🚨 Bot çöktü, bekçi yeniden başlatıyor"}


class NotifyService:
    def __init__(self, data_dir, transport=None, backend=None, reason=None, clock=now_ms, secrets_dir=None):
        self.d = Path(data_dir)
        self.transport, self.clock = transport, clock
        if backend is None and reason is None:
            backend, reason = pick_backend()
        self.backend, self.reason = backend, reason
        self.cred = Path(secrets_dir or (self.d / "secrets")) / "telegram.cred"
        self.settings_path = self.d / "settings" / "notify.json"
        self.state_path = self.d / "notify" / "state.json"
        self.settings = dict(DEFAULT)
        try:
            self.settings.update(json.loads(self.settings_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.state = {"offsets": {}, "bekci_seen_ms": None, "queue": [], "sent": 0, "last_error": None,
                      "feed_alert": False, "unprot": [], "initialized": False}
        try:
            self.state.update(json.loads(self.state_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    # ------------------------------------------------------------------ dosyalar / gizli bilgi
    def _save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _token(self) -> str | None:
        if self.backend is None or not self.cred.exists():
            return None
        d = json.loads(self.backend.decrypt(self.cred.read_bytes(), TAG).decode())
        return d.get("token") if d.get("tag") == TAG else None

    def save_token(self, token) -> tuple[int, dict]:
        t = str(token or "").strip()
        if not TOKEN_RE.match(t):
            return 400, {"error": "token biçimi geçersiz (BotFather: 123456:ABC…)"}
        if self.backend is None:
            return 409, {"error": "güvenli kalıcı saklama yok: " + (self.reason or "")}
        data = json.dumps({"token": t, "tag": TAG}).encode()
        enc = self.backend.encrypt(data, TAG)
        if self.backend.decrypt(enc, TAG) != data:
            return 409, {"error": "şifreleme doğrulaması başarısız"}
        self.cred.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cred.with_suffix(".tmp")
        tmp.write_bytes(enc)
        os.replace(tmp, self.cred)
        return 200, self.view()

    def update_settings(self, b) -> tuple[int, dict]:
        b = b if isinstance(b, dict) else {}
        new = dict(self.settings)
        if "enabled" in b:
            if not isinstance(b["enabled"], bool):
                return 400, {"error": "enabled true/false"}
            new["enabled"] = b["enabled"]
        if "chat_id" in b:
            c = b["chat_id"]
            if c is not None and not (isinstance(c, (int, str)) and str(c).lstrip("-").isdigit()):
                return 400, {"error": "chat_id sayı olmalı"}
            new["chat_id"] = None if c is None else int(c)
            new["chat_label"] = b.get("chat_label")
        if "categories" in b:
            cats = b["categories"]
            if not isinstance(cats, dict) or any(k not in CATEGORIES or not isinstance(v, bool) for k, v in cats.items()):
                return 400, {"error": f"kategoriler: {list(CATEGORIES)} -> true/false"}
            new["categories"] = {**new["categories"], **cats}
        if new["enabled"] and not new.get("chat_id"):
            return 400, {"error": "açmak için önce sohbet (chat_id) seçin"}
        self.settings = new
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.settings_path)
        return 200, self.view()

    def _client(self):
        tok = self._token()
        if not tok:
            raise TelegramError("UNAUTHORIZED", "token kayıtlı değil")
        return TelegramClient(tok, transport=self.transport)

    def test(self) -> tuple[int, dict]:
        try:
            c = self._client()
            me = c.get_me()
            if self.settings.get("chat_id"):
                c.send(self.settings["chat_id"], "N-Memobot test mesajı ✅ (bildirim kanalı çalışıyor)")
            return 200, {"ok": True, "bot": (me or {}).get("username"), "sent": bool(self.settings.get("chat_id"))}
        except (TelegramError, SecretStoreError) as e:
            return 502, {"error": str(e)}

    def find_chats(self) -> tuple[int, dict]:
        try:
            ups = self._client().get_updates() or []
        except (TelegramError, SecretStoreError) as e:
            return 502, {"error": str(e)}
        chats = {}
        for u in ups:
            ch = ((u.get("message") or {}).get("chat") or {})
            if ch.get("id") is not None:
                chats[ch["id"]] = {"chat_id": ch["id"], "label": ch.get("title") or ch.get("username") or ch.get("first_name"),
                                   "type": ch.get("type")}
        return 200, {"chats": list(chats.values()), "note": "bota Telegram'dan /start yazın, sonra yeniden arayın"}

    def view(self) -> dict:
        try:
            tok = self._token()
            terr = None
        except SecretStoreError as e:
            tok, terr = None, str(e)
        return {"settings": self.settings, "categories": {k: v[0] for k, v in CATEGORIES.items()},
                "token": {"stored": bool(tok), "masked": (tok.split(":")[0] + ":…" + tok[-4:]) if tok else None, "error": terr},
                "queue": [x["id"] for x in (self.state.get("queue") or [])][-50:], "sent": self.state.get("sent", 0),
                "last_error": self.state.get("last_error"), "persistent_available": self.backend is not None,
                "feed_alert": self.state.get("feed_alert"),
                "haber_alert": bool(self.state.get("haber_alert"))}

    # ------------------------------------------------------------------ olay toplama
    def _enqueue(self, eid, cat, text):
        if not self.settings.get("enabled") or not self.settings["categories"].get(cat, False):
            return                                       # kapalıyken biriktirilmez (açılınca eski olay seli olmaz)
        q = self.state.setdefault("queue", [])
        if any(x["id"] == eid for x in q):
            return
        q.append({"id": eid, "cat": cat, "text": text, "attempts": 0, "next_s": 0, "at_s": time.time()})
        del q[:-500]

    def collect(self, first_run: bool = False) -> None:
        ld = self.d / "ledger"
        offs = self.state.setdefault("offsets", {})
        for f in sorted(ld.glob("trades_*.jsonl")) if ld.exists() else []:
            size = f.stat().st_size
            pos = offs.get(f.name)
            if pos is None and first_run:
                offs[f.name] = size                      # ilk açılış: geçmiş gönderilmez
                continue
            pos = pos or 0
            if size < pos:
                pos = 0
            if size == pos:
                continue
            with open(f, "rb") as fh:
                fh.seek(pos)
                chunk = fh.read()
            end = chunk.rfind(b"\n") + 1                 # yarım satır sonraki tura kalır
            for i, ln in enumerate(chunk[:end].splitlines()):
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                m = ledger_message(r)
                if m:
                    self._enqueue(f"L:{f.name}:{pos}:{i}", *m)
            offs[f.name] = pos + end
        # bekçi olayları
        try:
            bs = json.loads((self.d / "bekci_state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            bs = {}
        seen = self.state.get("bekci_seen_ms")
        evs = bs.get("events") or []
        if seen is None and first_run:
            self.state["bekci_seen_ms"] = max([e.get("at_ms", 0) for e in evs] or [0])
        else:
            for e in evs:
                if e.get("at_ms", 0) > (seen or 0):
                    lbl = BEKCI_TR.get(e.get("kind"), e.get("kind"))
                    det = {k: v for k, v in e.items() if k not in ("kind", "at_ms", "tail")}
                    self._enqueue(f"B:{e.get('at_ms')}:{e.get('kind')}", "system", f"{lbl}: {json.dumps(det, ensure_ascii=False)[:300]}")
                    self.state["bekci_seen_ms"] = max(self.state.get("bekci_seen_ms") or 0, e.get("at_ms", 0))
        self._quant(first_run)
        self._health()

    def _quant(self, first_run: bool) -> None:
        """REP-005: data/status/drift.json (bildirim süreci 15 dk'da bir yazar) -> yeni onay adayı / sapma uyarısı."""
        try:
            dr = json.loads((self.d / "status" / "drift.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        day = time.strftime("%Y-%m-%d", time.gmtime((dr.get("at_ms") or 0) / 1000))
        seen = self.state.setdefault("quant_seen", [])
        items = [(f"C:{c.get('strategy_id')}:{c.get('version')}",
                  f"🧪 ONAY ADAYI {c.get('strategy_id')} v{c.get('version')} · OOS net % {_f(c.get('oos_net_pct'), 2)} · olgunluk "
                  f"{c.get('maturity') or '—'}\nCanlıya alma yalnız UI › Otomatik Backtest (kullanıcı onayı)") for c in dr.get("candidates") or []]
        items += [(f"D:{day}:{a.get('strategy_id')}:{a.get('code')}",
                   f"📉 SAPMA {a.get('strategy_id')}: {a.get('code')} — {a.get('detail')} (referans: {a.get('ref_source') or '—'})")
                  for a in dr.get("alerts") or []]
        for eid, text in items:
            if eid in seen:
                continue
            if not first_run:
                self._enqueue(eid, "quant", text)
            seen.append(eid)
        del seen[:-300]

    def _health(self) -> None:
        """N7-04: feed.json bayatsa 'bot yanıt vermiyor' (son bilinen açık pozisyonlar + stop); düzelince bildirim."""
        f = self.d / "status" / "feed.json"
        age = (time.time() - f.stat().st_mtime) if f.exists() else None
        stopped = (self.d / "control" / "durdur.flag").exists()
        bad = age is not None and age > FEED_STALE_S and not stopped
        try:
            ex = json.loads((self.d / "status" / "execution.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ex = {}
        poss = ex.get("positions") or []
        if bad and not self.state.get("feed_alert"):
            lines = [f"{p.get('symbol')} {p.get('side')} {p.get('qty')} · stop {p.get('stop') if p.get('stop') else 'YOK ⚠️'}"
                     for p in poss] or ["açık pozisyon yok (son anlık görüntü)"]
            self._enqueue(f"H:feed:{int(time.time() // 60)}", "health",
                          f"🚨 BOT YANIT VERMİYOR: veri sağlık dosyası {int(age)} sn güncellenmedi.\nSon bilinen pozisyonlar "
                          f"(stoplar Binance'te durur):\n" + "\n".join(lines))
            self.state["feed_alert"] = True
        elif not bad and self.state.get("feed_alert") and age is not None:
            self._enqueue(f"H:feedok:{int(time.time() // 60)}", "health", "✅ Bot yeniden yanıt veriyor (veri akışı güncel)")
            self.state["feed_alert"] = False
        if not bad:
            unp = sorted(p.get("symbol") for p in poss if p.get("own") and not p.get("protected"))
            for s in set(unp) - set(self.state.get("unprot") or []):
                self._enqueue(f"H:unprot:{s}:{int(time.time() // 60)}", "health", f"⚠️ {s} pozisyonunda STOP YOK (bekçi 30 sn sonra kapatır)")
            self.state["unprot"] = unp
        self._haber_sagligi(stopped)

    def _haber_sagligi(self, stopped: bool) -> None:
        """Haber Actor'ü yanıt vermiyorsa bildir — kapı ON ise bu YENİ GİRİŞ YOK demektir.

        29.12.2026 sabahı: Actor 01:50'den beri ölüydü, bot 07:48'de açıldı ve 6 saat boyunca kimse fark etmedi.
        Panel doğru gösteriyordu ama bakılmadıkça görünmüyor; kapı ON olduğu için 100 denetimin 98'i engellendi
        ve bot boşuna koştu. Panelde yazmak yetmez, haber verilmeli.
        """
        if stopped:
            self.state["haber_alert"] = False
            return
        f = self.d / "news" / "state.json"
        try:
            st = json.loads(f.read_text(encoding="utf-8"))
            at = st.get("at_ms")
            yas_s = (self.clock() - at) / 1000.0 if isinstance(at, (int, float)) else None
        except (OSError, ValueError, TypeError):
            at, yas_s = None, None
        # Kapı modu: ON ise kapsam bayatlığı doğrudan "giriş yok" demektir (news/gate.py sözleşmesi).
        try:
            kapi = (json.loads((self.d / "settings" / "news_gate.json").read_text(encoding="utf-8"))
                    .get("mode", "OFF"))
        except (OSError, ValueError, AttributeError):
            kapi = "OFF"
        dosya_var = f.exists()
        bad = dosya_var and (yas_s is None or yas_s > HABER_BAYAT_S)
        if not dosya_var:
            bad = False                                  # hiç kurulmamış kurulum: susturma yerine sessiz kal
        if bad and not self.state.get("haber_alert"):
            ek = ("\n⛔ Kapı ON: kapsam bayat sayıldığı için YENİ GİRİŞ AÇILMIYOR."
                  if str(kapi).upper() == "ON" else
                  "\nℹ️ Kapı OFF: girişler engellenmiyor, ama haber bağlamı olmadan karar veriliyor.")
            sure = f"{int(yas_s // 60)} dk" if yas_s is not None else "bilinmiyor"
            self._enqueue(f"H:haber:{int(time.time() // 60)}", "health",
                          f"🚨 HABER AJANI YANIT VERMİYOR: son kapsam yazımı {sure} önce.{ek}")
            self.state["haber_alert"] = True
        elif not bad and self.state.get("haber_alert") and dosya_var:
            self._enqueue(f"H:haberok:{int(time.time() // 60)}", "health",
                          "✅ Haber ajanı yeniden yanıt veriyor (kapsam güncel)")
            self.state["haber_alert"] = False

    # ------------------------------------------------------------------ gönderim
    def send_due(self, sleep=time.sleep) -> int:
        if not self.settings.get("enabled") or not self.settings.get("chat_id"):
            return 0
        q = self.state.get("queue") or []
        n = 0
        now = time.time()
        try:
            c = self._client()
        except (TelegramError, SecretStoreError) as e:
            self.state["last_error"] = str(e)
            return 0
        for it in list(q):
            if now - it.get("at_s", now) > 30 * 60:      # 30 dk'dan eski olay gönderilmez (eski kural)
                q.remove(it)
                continue
            if it["next_s"] > now:
                continue
            try:
                c.send(self.settings["chat_id"], it["text"])
                q.remove(it)
                n += 1
                self.state["sent"] = self.state.get("sent", 0) + 1
                self.state["last_error"] = None
                sleep(MIN_GAP_S)
            except TelegramError as e:
                it["attempts"] += 1
                self.state["last_error"] = str(e)
                if e.kind in ("BAD_REQUEST", "UNAUTHORIZED", "FORBIDDEN", "NOT_FOUND") or it["attempts"] >= MAX_ATTEMPTS:
                    q.remove(it)
                    if e.kind != "BAD_REQUEST":
                        break                                # ayar sorunu: diğerleri de gitmez, kuyrukta kalır
                    continue
                it["next_s"] = now + (e.retry_after if e.kind == "RATE_LIMIT" and e.retry_after else
                                      RETRY_S[min(it["attempts"] - 1, len(RETRY_S) - 1)])
                if e.kind in ("NETWORK", "SERVER", "RATE_LIMIT"):
                    break
        return n

    def tick(self, sleep=time.sleep) -> int:
        first = not self.state.get("initialized")
        self.collect(first_run=first)
        self.state["initialized"] = True
        n = self.send_due(sleep)
        self._save()
        return n


def write_drift(data_dir) -> dict:
    from nmemobot.reports.drift import compute
    from nmemobot.api.api import Api
    doc = compute(Api(data_dir))
    p = Path(data_dir) / "status" / "drift.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, p)
    return doc


def main(data_dir, secrets_dir=None) -> int:
    """Süreç döngüsü (bekçi başlatır).  Ayar dosyası her turda yeniden okunur."""
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
    except Exception:  # noqa: BLE001
        pass
    last_rep = last_drift = 0.0
    while True:
        try:
            NotifyService(data_dir, secrets_dir=secrets_dir).tick()
        except Exception as e:  # noqa: BLE001 - süreç ayakta kalır
            print(f"[bildirim] hata: {type(e).__name__}: {e}", flush=True)
        if time.time() - last_rep >= 60:                 # N7-02 günlük rapor zamanlayıcısı (aynı süreç)
            last_rep = time.time()
            try:
                from nmemobot.reports.service import ReportService
                for x in ReportService(data_dir, secrets_dir=secrets_dir).tick():
                    print(f"[rapor] {x}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[rapor] hata: {type(e).__name__}: {e}", flush=True)
        if time.time() - last_drift >= 900:              # REP-005 sapma/onay adayı durumu (15 dk)
            last_drift = time.time()
            try:
                write_drift(data_dir)
            except Exception as e:  # noqa: BLE001
                print(f"[drift] hata: {type(e).__name__}: {e}", flush=True)
        time.sleep(5)
