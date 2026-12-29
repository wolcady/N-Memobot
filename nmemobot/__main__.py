"""N-Memobot komut satırı.

  python -m nmemobot kontrol               ayarları doğrula, node yapılandırmasını üret (ağ yok)
  python -m nmemobot anahtar [--pano]      Demo API anahtarını gir (gizli giriş ya da panodan; DPAPI ile şifreli)
  python -m nmemobot anahtar-durum         saklı anahtarın maskeli bilgisi
  python -m nmemobot anahtar-sil           saklı Demo anahtarını sil
  python -m nmemobot yedekle               günlükleri paths.backup_dir'e kopyala (N0-07)
  python -m nmemobot gecmis indir|katalog   Binance Public Data -> G: arşivi -> ParquetDataCatalog (N1-05)
  python -m nmemobot n1-rapor [--saat 24]  N1 veri kabul raporu (data/metrics -> data/reports)
  python -m nmemobot calistir [--sure SN]  TradingNode'u başlat (emir yok); --sure verilirse SN saniye sonra temiz kapanır
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

STOP_FLAG_NAME = "durdur.flag"   # data/control/durdur.flag: bekçi / durdur betiği temiz kapanış ister


def _watch_stop_flag(loop, node, flag: Path, every_s: float = 2.0) -> None:
    """Durdurma bayrağı görülünce node'u temiz durdurur (Windows'ta alt sürece Ctrl+C göndermek güvenilir değil)."""
    def tick():
        if flag.exists():
            print(f"durdurma isteği: {flag.read_text(encoding='utf-8', errors='replace').strip()[:80]}")
            node.stop()
            return
        loop.call_later(every_s, tick)
    loop.call_later(every_s, tick)


def _settings(args):
    from nmemobot.core.settings import load_settings
    s = load_settings(args.config, args.local)
    # 29.12.2026: her CLI komutu (backtest, val, optimize, gecmis...) ayrı süreçtir ve yasak kaydı süreçler
    # arası TEK kanaldır. BinanceRest sekiz yerde data_dir VERİLMEDEN kuruluyordu; o örnekler kaydı ne okuyup
    # ne yazabildiği için yasak sürerken istek göndermeye devam ediyordu — ve erken istek yasağı UZATIYOR.
    # Ölçüldü: 21:12'de VAL koşusu yasak sürerken /fapi/v1/exchangeInfo gönderip 418 yedi.
    try:
        from nmemobot.data.binance_rest import BinanceRest
        BinanceRest.varsayilan_data_dir(str(s.paths.data_dir))
    except Exception:                                    # noqa: BLE001 - ayar okunduysa komut yine de koşsun
        pass
    return s


def cmd_kontrol(args) -> int:
    from nmemobot.core.node import build_node_config
    from nmemobot.core.secret_store import SecretStore

    s = _settings(args)
    cfg = build_node_config(s)
    store = SecretStore(str(s.paths.secrets_dir))
    info = store.info("DEMO") if store.persistent else {"stored": False}
    print("Ayar kaynakları :", ", ".join(s.sources))
    print("Trader          :", s.trader_id)
    print("Veri ortamı     :", s.binance.data_environment, "(anahtarsız)" if s.binance.data_environment == "MAINNET" else "")
    print("Emir/hesap      :", s.binance.exec_environment, "(kilitli)")
    print("Semboller       :", ", ".join(s.binance.instrument_ids))
    print("Emir            :", "AÇIK" if s.orders_enabled else "KAPALI (RiskEngine HALTED, strateji yok)")
    print("Actor'lar       :", ", ".join(a.actor_path for a in cfg.actors) or "-")
    print("Günlük klasörü  :", s.paths.log_dir)
    print("Anahtar deposu  :", store.backend.name if store.persistent else f"YOK ({store.reason})")
    print("Demo anahtarı   :", info.get("masked_key") if info.get("stored") else "GİRİLMEMİŞ")
    return 0


def _read_clipboard() -> str:
    """Windows panosunu okur (PowerShell Get-Clipboard). Ekrana/günlüğe hiçbir şey yazılmaz."""
    import subprocess
    p = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=15)
    return (p.stdout or "").strip()


def _clear_clipboard() -> None:
    import subprocess
    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ' '"], capture_output=True,
                   timeout=15)


def _ask_secrets(use_clipboard: bool) -> tuple[str, str]:
    if not use_clipboard:
        print("Yazdıklarınız/yapıştırdıklarınız ekranda GÖRÜNMEZ (yıldız da çıkmaz); yazıp Enter'a basın.")
        print("Yapıştırma çalışmıyorsa:  python -m nmemobot anahtar --pano")
        return getpass.getpass("API Key   : ").strip(), getpass.getpass("API Secret: ").strip()
    from nmemobot.core.secret_store import mask_key
    input("1) Binance sayfasında API KEY'i kopyalayın (Ctrl+C), sonra burada Enter'a basın... ")
    key = _read_clipboard()
    print(f"   okundu: {mask_key(key)} ({len(key)} karakter)")
    input("2) Şimdi SECRET KEY'i kopyalayın, sonra burada Enter'a basın... ")
    secret = _read_clipboard()
    print(f"   okundu: {len(secret)} karakter" + ("  [UYARI] API KEY ile aynı!" if secret == key else ""))
    _clear_clipboard()
    print("   pano temizlendi.")
    if secret == key:
        return key, ""
    return key, secret


def cmd_anahtar(args) -> int:
    from nmemobot.core.secret_store import SecretStore, SecretStoreError

    s = _settings(args)
    store = SecretStore(str(s.paths.secrets_dir))
    if not store.persistent:
        print(f"[HATA] güvenli saklama yok: {store.reason}")
        return 2
    print("Binance DEMO (demo.binance.com) API anahtarı.")
    key, secret = _ask_secrets(args.pano)
    if len(key) < 16 or len(secret) < 16:
        print("[HATA] anahtar/secret çok kısa; kaydedilmedi.")
        return 2
    try:
        info = store.save("DEMO", key, secret)
    except SecretStoreError as e:
        print(f"[HATA] {e}")
        return 2
    print(f"Kaydedildi: {info['masked_key']} ({info['backend']})")
    return 0


def cmd_anahtar_durum(args) -> int:
    from nmemobot.core.secret_store import SecretStore

    s = _settings(args)
    store = SecretStore(str(s.paths.secrets_dir))
    info = store.info("DEMO")
    print("Demo anahtarı:", f"{info['masked_key']} ({info['backend']})" if info["stored"] else "GİRİLMEMİŞ")
    return 0


def cmd_anahtar_sil(args) -> int:
    from nmemobot.core.secret_store import SecretStore

    s = _settings(args)
    print("Silindi." if SecretStore(str(s.paths.secrets_dir)).delete("DEMO") else "Saklı anahtar yoktu.")
    return 0


def cmd_yedekle(args) -> int:
    from nmemobot.core.backup import backup_logs

    r = backup_logs(_settings(args))
    print("Günlük yedeği:", r["status"], "|", r.get("reason") or
          f"{r['dest']} kopyalanan={r['copied']} aynı={r['skipped']} hata={len(r['failed'])}")
    for f in r.get("failed", []):
        print("  atlandı:", f)
    return 0 if r["status"] in ("TAMAM", "KAPALI") else 1


def cmd_n1_rapor(args) -> int:
    from nmemobot.reports.report_n1 import format_report, run

    s = _settings(args)
    rep, path = run(s.paths.data_dir, args.saat)
    print(format_report(rep))
    print(f"\nJSON: {path}")
    return 0


def cmd_n8_kontrol(args) -> int:
    from nmemobot.reports.report_n8 import format_preflight, preflight

    r = preflight(_settings(args))
    print(format_preflight(r))
    return 0 if r["ready"] else 1


def cmd_n8_rapor(args) -> int:
    from nmemobot.reports.report_n8 import format_report, run

    s = _settings(args)
    rep, path = run(s.paths.data_dir, args.gun)
    print(format_report(rep))
    print(f"\nJSON: {path}")
    return 0


def cmd_n8_kesinti(args) -> int:
    from nmemobot.reports.report_n8 import format_outage, outage_run, parse_local

    s = _settings(args)
    rep, path = outage_run(s.paths.data_dir, args.test, parse_local(args.baslangic), parse_local(args.bitis))
    print(format_outage(rep))
    print(f"\nJSON: {path}")
    return 0 if rep["overall"] in ("GEÇTİ", "BEKLİYOR") else 1


def _below_normal() -> None:
    """Ağır yerel iş canlı yolu boğmasın (MQTP_DONANIM kural 1)."""
    try:
        import psutil
        p = psutil.Process()
        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10)
    except Exception:
        pass


def _history_targets(args, s):
    import json as _json
    base = s.paths.archive_dir or (s.paths.data_dir / "archive")
    if args.semboller == "evren":
        p = s.paths.data_dir / "universe_archive" / "last_members.json"
        try:
            syms = sorted(set(oku_nesne(p, ad="last_members.json")["members"]) | set(s.binance.symbols))
        except (OSError, ValueError, KeyError):
            print("[UYARI] evren arşivi yok (bot henüz evren çekmedi); yalnız çekirdek semboller")
            syms = list(s.binance.symbols)
        # stratejilerin kendi sembolleri de (evren dışında kalanlar dahil; backtest için)
        for sp in (s.paths.data_dir / "settings" / "strategy_settings.json",
                   Path(s.execution.strategy_import_from) if s.execution.strategy_import_from else None):
            if sp is not None and sp.exists():
                try:
                    st = oku_nesne(sp, ad="strategy_settings.json").get("strategies") or {}
                    syms = sorted(set(syms) | {x for c in st.values() for x in (c.get("symbols") or [])})
                except (OSError, ValueError):
                    pass
                break
    else:
        syms = [x.strip().upper() for x in args.semboller.split(",") if x.strip()]
    ivs = [x.strip() for x in args.araliklar.split(",") if x.strip()]
    return base / "binance_public", base / "catalog", syms, ivs


def cmd_gecmis(args) -> int:
    import json as _json
    from datetime import datetime, timezone

    from nmemobot.data import history as H

    s = _settings(args)
    _below_normal()
    if args.islem == "evren-arsivi":                    # N5-06: listeden çıkmışlar dahil tarihsel ilk 100
        from nmemobot.data.universe_hist import build
        arch = Path(s.paths.archive_dir) if s.paths.archive_dir else s.paths.data_dir / "archive"
        end = args.bitis or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        r = build(str(arch), H.day_ms(args.baslangic), H.day_ms(end))
        print(_json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r["snapshots"] else 1
    dest, cat_dir, syms, ivs = _history_targets(args, s)
    if s.paths.archive_dir is None:
        print(f"[UYARI] paths.archive_dir ayarlı değil; {dest.parent} kullanılıyor (config.local.yaml: G:\\BotArchive\\N-Memobot)")
    print(f"{len(syms)} sembol, aralıklar {ivs}, hedef {dest}")
    if args.islem == "indir":
        end = args.bitis or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        dest.mkdir(parents=True, exist_ok=True)
        r = H.run(str(dest), syms, [f"klines:{iv}" for iv in ivs], H.day_ms(args.baslangic), H.day_ms(end),
                  workers=args.isci, min_free_gb=args.min_bos_gb, dry_run=args.deneme)
        print(_json.dumps({k: v for k, v in r.items() if k != "plan"}, ensure_ascii=False, indent=1))
        return 0 if not r["errors"] and not r["stopped"] else 1
    from nmemobot.data.binance_rest import BinanceRest, RestError
    from nmemobot.data.catalog import import_klines, precisions
    try:
        prec = precisions(BinanceRest("MAINNET").exchange_info())
    except RestError as e:
        print(f"[HATA] exchangeInfo alınamadı (fiyat hassasiyeti için gerekli): {e}")
        return 2
    r = import_klines(dest, cat_dir, syms, ivs, prec)
    print(_json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if not r["errors"] else 1


def performance_cpus(buf: bytes) -> list[int]:
    """GetLogicalProcessorInformationEx(RelationProcessorCore) çıktısından en yüksek verim sınıfındaki (P çekirdek)
    mantıksal işlemciler (grup 0).  Hibrit olmayan işlemcide (tek sınıf) boş liste: kısıtlama gerekmez."""
    import struct
    cores, off = [], 0
    while off + 8 <= len(buf):
        rel, size = struct.unpack_from("<II", buf, off)
        if size <= 0:
            break
        if rel == 0 and off + 42 <= len(buf):                    # RelationProcessorCore
            eff = buf[off + 9]
            mask, group = struct.unpack_from("<QH", buf, off + 32)
            if group == 0:
                cores.append((eff, mask))
        off += size
    classes = {e for e, _ in cores}
    if len(classes) < 2:
        return []
    top = max(classes)
    return sorted(i for e, m in cores if e == top for i in range(64) if m >> i & 1)


def _live_performance() -> str:
    """Bu PC botlara ayrıldı (kullanıcı 25.12.2026: 'tüm çekirdekleri öne at, en verimli şekilde ayarla').
    25.12.2026 hedef PC: olay döngüsü her dakika 500-900 ms geride; Windows 11 konsol sürecini EcoQoS ile kısıp
    E çekirdeğine atabiliyor.  Canlı süreç: güç kısıtlaması kapalı + HIGH öncelik + P çekirdeklerine sabit
    (i7-14700F: 8 P çekirdek / 16 mantıksal).  Ağır yan işler (yedek, geçmiş indirme) BELOW_NORMAL kalır."""
    if sys.platform != "win32":
        out = []                       # WSL2/Linux: çekirdek sınıfı seçimi VM içinden yapılamaz (Windows planlar);
        try:                           # yük 4 sürece bölündüğü için öncelik yeterli (bkz. docs/runbooks/WSL2_TASIMA.md)
            out.append(f"{len(os.sched_getaffinity(0))} mantıksal işlemci")
        except (AttributeError, OSError):
            pass
        try:
            import psutil
            psutil.Process().nice(-5)
            out.append("öncelik -5")
        except Exception as e:  # noqa: BLE001
            out.append(f"öncelik ayarlanamadı ({type(e).__name__}); systemd birimindeki Nice= geçerli")
        return "; ".join(out) or "varsayılan"
    out = []
    try:
        import ctypes
        from ctypes import wintypes

        class _PPTS(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        st = _PPTS(1, 0x1, 0x0)       # PROCESS_POWER_THROTTLING_EXECUTION_SPEED: kontrol bizde, kısıtlama kapalı
        ok = k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(st), ctypes.sizeof(st))
        out.append("güç kısıtlaması kapalı" if ok else f"güç kısıtlaması değiştirilemedi ({ctypes.get_last_error()})")
        n = wintypes.DWORD(0)
        k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(n))
        raw = ctypes.create_string_buffer(n.value)
        if n.value and k32.GetLogicalProcessorInformationEx(0, raw, ctypes.byref(n)):
            cpus = performance_cpus(raw.raw[:n.value])
            if cpus:
                import psutil
                psutil.Process().cpu_affinity(cpus)
                out.append(f"P çekirdekleri: {len(cpus)} mantıksal işlemci")
            else:
                out.append("hibrit değil: tüm çekirdekler")
    except Exception as e:  # noqa: BLE001
        out.append(f"çekirdek ayarı: {e}")
    try:
        import psutil
        psutil.Process().nice(psutil.HIGH_PRIORITY_CLASS)
        out.append("öncelik HIGH")
    except Exception as e:  # noqa: BLE001
        out.append(f"öncelik: {e}")
    return ", ".join(out)


def cmd_kill(args) -> int:
    from nmemobot.execution.core import kill_switch_on, set_kill_switch
    s = _settings(args)
    d = s.paths.data_dir / "control"
    if args.islem == "ac":
        set_kill_switch(d, True)
    elif args.islem == "kapat":
        set_kill_switch(d, False)
    print(f"kill switch: {'AÇIK (yeni giriş yok, kapanış serbest)' if kill_switch_on(d) else 'kapalı'}")
    return 0


def cmd_limit(args) -> int:
    """Risk limitlerini göster / ayarla (UI-V2 aynı dosyayı yazar).  Yukarı ya da aşağı: kullanıcı kararı.
    Değişiklik yön ile geçmişe yazılır; bot 2 sn içinde yeni değeri kullanır."""
    from nmemobot.risk.limits import FIELDS, LimitsError, effective, import_legacy, set_limits
    s = _settings(args)
    path = s.paths.data_dir / "settings" / "risk_limits.json"
    try:
        import_legacy(path, s.execution.risk_import_from)
        if args.ayar:
            ch = {}
            for kv in args.ayar:
                k, _, v = kv.partition("=")
                ch[k] = v
            set_limits(path, ch, by="KULLANICI:cli", note=args.not_ or "")
        lim, info = effective(path)
    except LimitsError as e:
        print(f"[HATA] {e}")
        return 2
    print(f"Risk limitleri (BINANCE_DEMO, sürüm {info.get('version')}, {info.get('source')}):")
    for k, (label, *_r) in FIELDS.items():
        print(f"  {k:30s} = {lim[k]:<10}  {label}")
    return 0


def cmd_takip(args) -> int:
    """Ortak takip eden stop ayarları (eski trailing-2; UI-V2 aynı dosyayı yazar).
    Genel: takip enabled=true activation_r=0.75 atr_mult=1.0 atr_period=14
    Strateji: takip --strateji S20_SUPERTREND mode=OFF | mode=CUSTOM activation_r=1.0 atr_mult=1.25 | mode=DEFAULT
    Değişiklik yeni açılan pozisyonlara uygulanır (açık pozisyon başladığı parametreyle sürer)."""
    import json as _json
    from nmemobot.risk.trailing import TrailingSettings
    s = _settings(args)
    path = s.paths.data_dir / "settings" / "trailing_stop.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    ts = TrailingSettings(path=str(path))
    if args.ayar:
        ch = {}
        for kv in args.ayar:
            k, _, v = kv.partition("=")
            lv = v.lower()
            ch[k] = True if lv == "true" else False if lv == "false" else (v.upper() if k == "mode" else
                                                                            float(v) if "." in v else int(v) if v.isdigit() else v)
        ok, errs, _ = ts.update(general=None if args.strateji else ch,
                                strategies={args.strateji: ch} if args.strateji else None)
        if not ok:
            print("[HATA] " + "; ".join(errs))
            return 2
    snap = ts.snapshot()
    print(f"Takip eden stop (sürüm {snap['version']}): {_json.dumps(snap['general'], ensure_ascii=False)}")
    for sid, o in sorted(snap["strategies"].items()):
        print(f"  {sid}: {_json.dumps(o, ensure_ascii=False)}")
    return 0


def cmd_mod(args) -> int:
    from nmemobot.execution.core import load_modes, save_modes
    s = _settings(args)
    path = s.paths.data_dir / "settings" / "execution_modes.json"
    if args.ayar:
        ch = {}
        for kv in args.ayar:
            k, _, v = kv.partition("=")
            ch[k] = {"true": True, "false": False}.get(v.lower(), v.upper())
        save_modes(path, ch, by="KULLANICI:cli")
    for k, v in load_modes(path).items():
        print(f"  {k} = {v}")
    return 0


def cmd_risk_sifirla(args) -> int:
    """Düşüş kilidini elle kaldırma isteği (yalnız kullanıcı; zirve güncel özsermayeye çekilir)."""
    from nmemobot.execution.core import write_request
    s = _settings(args)
    f = write_request(s.paths.data_dir / "control", "risk", "reset", {"by": "KULLANICI:cli", "note": args.not_ or ""})
    print(f"düşüş kilidi sıfırlama isteği yazıldı: {f}")
    return 0


def cmd_islem_ekle(args) -> int:
    """N2-09 Add Trade: elle işlem isteği (Risk'ten ve limitlerden geçer; korumalı açılır)."""
    from datetime import datetime, timezone
    from nmemobot.execution.core import INTENT_DIR, write_request
    s = _settings(args)
    payload = {"symbol": args.sembol.upper(), "side": args.yon.upper(), "ref_price": args.fiyat, "stop_price": args.stop,
               "take_profit": args.hedef, "source": "MANUEL", "reason": args.neden or ""}
    f = write_request(s.paths.data_dir / "control", INTENT_DIR,
                      f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{payload['symbol']}", payload)
    print(f"elle işlem isteği yazıldı: {f.name} (sonuç: data/ledger)")
    return 0


def cmd_onayla(args) -> int:
    """N2-09 Manuel Teyit: bekleyen niyetleri listele / onayla."""
    from nmemobot.execution.core import APPROVE_DIR, PENDING_DIR, write_request
    s = _settings(args)
    d = s.paths.data_dir / "control" / PENDING_DIR
    pend = sorted(p.stem for p in d.glob("*.json")) if d.exists() else []
    if not args.kimlik:
        print("Onay bekleyen:" if pend else "Onay bekleyen niyet yok.")
        for p in pend:
            print(" ", p)
        return 0
    if args.kimlik not in pend:
        print(f"[HATA] bekleyen niyet yok: {args.kimlik}")
        return 2
    write_request(s.paths.data_dir / "control", APPROVE_DIR, args.kimlik, {"by": "KULLANICI:cli"})
    print(f"onaylandı: {args.kimlik}")
    return 0


def cmd_kapat(args) -> int:
    from nmemobot.execution.core import request_close
    s = _settings(args)
    f = request_close(s.paths.data_dir / "control", None if args.sembol.upper() in ("HEPSI", "ALL") else args.sembol)
    print(f"kapatma isteği yazıldı: {f.name} (bot 2 sn içinde uygular; işlem defteri: data/ledger)")
    return 0


def cmd_demo_test(args) -> int:
    from nmemobot.execution.core import request_roundtrip
    s = _settings(args)
    if not s.orders_enabled:
        print("[HATA] orders.enabled=false: emir yolu kapalı, test çalışmaz")
        return 2
    f = request_roundtrip(s.paths.data_dir / "control", args.sembol)
    print(f"ROUND_TRIP isteği yazıldı: {f.name}. Sonuç: data/ledger (roundtrip_result) ve bot günlüğü [ROUND_TRIP]")
    return 0


def cmd_bildirim(args) -> int:
    """N7-01/N7-04 bildirim süreci (bekçi başlatır).  Yalnız dosya okur, Telegram'a gönderir; komut okumaz."""
    from nmemobot.notify.service import main
    s = _settings(args)
    return main(str(s.paths.data_dir), str(s.paths.secrets_dir))


def cmd_haber(args) -> int:
    """NEWS Haber Actor süreci (bekçi başlatır): resmî kaynakları yoklar -> data/news/state.json (gölge; emir/strateji yok)."""
    from nmemobot.news.actor import main
    return main(str(_settings(args).paths.data_dir))


def cmd_optimize(args) -> int:
    """N5-03: Otomatik Backtest (Optuna) + kabul kapıları + §9.3 olgunluk.  Hiçbir ayar yazmaz (N5-05 onayı)."""
    from nmemobot.research import backtest as B
    from nmemobot.research.optimize.runner import optimize
    from nmemobot.risk.limits import effective
    s = _settings(args)
    _below_normal()
    cat = args.katalog or str((Path(s.paths.archive_dir) if s.paths.archive_dir else s.paths.data_dir / "archive") / "catalog")
    sdir = s.paths.data_dir / "settings"
    syms = B.symbols_of(sdir, args.strateji)
    print(f"funding geçmişi alınıyor ({len(syms)} sembol)...")
    funding = B.fetch_funding(syms, args.baslangic, args.bitis)
    try:
        lim = effective(sdir / "risk_limits.json")[0]
    except Exception:  # noqa: BLE001
        lim = None
    spec = B.BacktestSpec(catalog_dir=cat, start=args.baslangic, end=args.bitis, settings_dir=str(sdir),
                          strategies=[args.strateji], balance_usdt=args.bakiye, funding=funding,
                          universe_data_dir=str(s.paths.data_dir), universe_archive_dir=str(
                              Path(s.paths.archive_dir) if s.paths.archive_dir else s.paths.data_dir / "archive"))
    res = optimize(spec, args.strateji, args.oos, n_trials=args.deneme, timeout_s=args.sure or None, risk_limits=lim,
                   out_dir=str(s.paths.data_dir / "tuning"),
                   on_trial=lambda i, n: print(f"  deneme {i}/{n}", flush=True) if i == 1 or i % 5 == 0 or i == n else None)
    g, m = res["gates"], res["maturity"]["candidate"]
    print(f"Kabul kapıları: {g['status']} {g['reasons']}")
    print(f"§9.3 olgunluk (aday): {m['status']} — " + ", ".join(f"{c['name']}={c['status']}" for c in m["checks"]))
    from nmemobot.research.optimize.tuner import Tuner
    rec = Tuner(s.paths.data_dir).process(res)
    if rec.get("version"):
        print(f"Yeni sürüm v{rec['version']} ONAY BEKLİYOR (UI: Otomatik Backtest -> canlıya al)")
    print(f"Rapor: {res.get('file')}  (ayar yazılmadı; uygulama 'canlıya al' onayıyla)")
    return 0


def cmd_val(args) -> int:
    """VAL-01..06: Kanıt Masası varyant koşuları. Ayar dosyaların DEĞİŞMEZ; yalnız rapor yazılır."""
    import json

    from nmemobot.research import backtest as B
    from nmemobot.research import val as V
    s = _settings(args)
    _below_normal()
    cat = args.katalog or str((Path(s.paths.archive_dir) if s.paths.archive_dir else s.paths.data_dir / "archive")
                              / "catalog")
    sdir = s.paths.data_dir / "settings"
    eksik = [f for f in ("strategy_settings.json", "risk_limits.json") if not (sdir / f).exists()]
    if eksik:
        print(f"[HATA] ayar dosyası yok: {', '.join(eksik)} ({sdir})\n"
              f"       VAL koşusu kayıtlı ayarlarla çalışır; önce botu bir kez açıp ayarları oluşturun.")
        return 2
    if not Path(cat).exists():
        print(f"[HATA] katalog yok: {cat}\n"
              f"       Geçmiş veri gerekiyor: python -m nmemobot gecmis ... (sonra katalog kurulumu)")
        return 2
    try:
        _sids, syms = B.wanted(sdir, [args.strateji], args.semboller.split(",") if args.semboller else None)
    except (OSError, ValueError, KeyError) as e:
        print(f"[HATA] ayarlar okunamadı ({type(e).__name__}): {e}")
        return 2
    if not _sids:
        print(f"[HATA] {args.strateji} ayarlarda yok ya da kapalı; izin listesini kontrol edin")
        return 2
    # --yalniz-maliyet ağ gerektirmez: funding yalnız gerçek koşuda indirilir (maliyet hesabı ayarlardan okunur).
    funding = None
    if not args.yalniz_maliyet:
        print(f"funding geçmişi alınıyor ({len(syms)} sembol)...")
        funding = B.fetch_funding(syms, args.baslangic, args.bitis)
    spec = B.BacktestSpec(
        catalog_dir=cat, start=args.baslangic, end=args.bitis, settings_dir=str(sdir),
        symbols=args.semboller.split(",") if args.semboller else None, balance_usdt=args.bakiye, funding=funding,
        out_dir=str(s.paths.data_dir / "reports" / "backtest"), universe_data_dir=str(s.paths.data_dir),
        universe_archive_dir=str(Path(s.paths.archive_dir) if s.paths.archive_dir else s.paths.data_dir / "archive"))

    maliyet = V.kosu_maliyeti(spec, args.strateji)
    print(f"planlanan koşu: {maliyet} (bütçe {args.butce})")
    if args.yalniz_maliyet:
        return 0
    rapor = V.tam_kosu(spec, args.strateji, butce=args.butce, tf=args.tf or None,
                       araclar=tuple(args.araclar.split(",")) if args.araclar else V.ARAC_SIRASI)
    if rapor.get("error"):
        print(f"[HATA] {rapor['error']}")
        return 2
    yol = s.paths.data_dir / "reports" / "val" / f"{args.strateji}_{args.baslangic}_{args.bitis}.json"
    V.yaz(rapor, yol)

    print(f"koşulan araçlar: {rapor['kosulan_araclar']}")
    for ad, sebep in (rapor.get("atlanan_araclar") or {}).items():
        print(f"  ATLANDI {ad}: {sebep}")
    print(f"gerçek koşu: {rapor['gercek_kosu']} | DSR deneme sayısı: {rapor['dsr_deneme_sayisi']}")
    k = rapor.get("karne") or {}
    if k:
        print(f"işlem: {k.get('islem')} | örnek yeterli: {k.get('ornek_yeterli')} | "
              f"ölçülemeyen: {k.get('olculemeyen')}")
    v = (rapor.get("sonuclar") or {}).get("varyant") or {}
    if v.get("en_kotu_net_degisim_yuzde") is not None:
        print(f"VAL-01 en kötü varyant: %{v['en_kotu_net_degisim_yuzde']} | işaret dönen: {v.get('isaret_donen')}")
    pr = (rapor.get("sonuclar") or {}).get("parametre") or {}
    if pr.get("en_kotu"):
        print(f"VAL-03 en kötü komşu: {pr['en_kotu']}")
    ab = (rapor.get("sonuclar") or {}).get("ablasyon") or {}
    if ab.get("etkisiz_kurallar"):
        print(f"VAL-02 etkisiz kurallar: {ab['etkisiz_kurallar']}")
    tr = (rapor.get("sonuclar") or {}).get("trailing") or {}
    if tr.get("en_iyi"):
        print(f"VAL-06 en iyi hücre: {tr['en_iyi']} | OFF'u geçen: {len(tr.get('off_u_gecen') or [])}")
    for ad, r in (rapor.get("sonuclar") or {}).items():
        for anahtar in ("hatalar",):
            if r.get(anahtar):
                print(f"  [{ad}] hata: {json.dumps(r[anahtar], ensure_ascii=False)[:200]}")
    print(f"Rapor: {yol}  (ayar yazılmadı; bu rapor ÖLÇER, karar vermez)")
    return 0


def cmd_backtest(args) -> int:
    """N5-01: canlıyla aynı kodla backtest (katalog + kayıtlı ayarlar; ayar dosyaların değişmez)."""
    from nmemobot.research import backtest as B
    s = _settings(args)
    _below_normal()
    cat = args.katalog or str((Path(s.paths.archive_dir) if s.paths.archive_dir else s.paths.data_dir / "archive") / "catalog")
    sdir = s.paths.data_dir / "settings"
    strats = args.stratejiler.split(",") if args.stratejiler else None
    syms_arg = args.semboller.split(",") if args.semboller else None
    _sids, syms = B.wanted(sdir, strats, syms_arg)
    print(f"funding geçmişi alınıyor ({len(syms)} sembol)...")
    funding = B.fetch_funding(syms, args.baslangic, args.bitis)
    rep = B.run(B.BacktestSpec(catalog_dir=cat, start=args.baslangic, end=args.bitis, settings_dir=str(sdir),
                               strategies=strats, symbols=syms_arg, balance_usdt=args.bakiye,
                               out_dir=str(s.paths.data_dir / "reports" / "backtest"), funding=funding,
                               universe_data_dir=str(s.paths.data_dir), universe_archive_dir=str(
                                   Path(s.paths.archive_dir) if s.paths.archive_dir else s.paths.data_dir / "archive")))
    if rep.get("error"):
        print(f"[HATA] {rep['error']}; atlanan: {rep.get('skipped')}")
        return 2
    cov = rep.get("coverage") or {}
    if cov and not cov.get("sufficient"):
        print(f"[UYARI] {cov['verdict']}: {cov['symbols_used']}/{cov['symbols_requested']} sembol "
              f"(%{cov['coverage_pct']}) — {cov['note']}")
    print(f"Backtest {args.baslangic} -> {args.bitis}: {rep['trades']} işlem, net {rep['net_usdt']} USDT, "
          f"bitiş bakiyesi {rep['end_balance_usdt']}, en büyük düşüş %{rep['max_drawdown_pct_closed']}"
          + (f"  ·  VERİ KAPSAMI %{cov.get('coverage_pct')}" if cov else ""))
    for sid, b in sorted(rep["by_strategy"].items()):
        m = b.get("maturity") or {}
        kalan = [k for k, v in (m.get("rows") or {}).items() if v == "FAILED"]
        kapi = f"  [{m.get('status')}{(': ' + ', '.join(kalan)) if kalan else ''}]" if m else ""
        print(f"  {sid:32s} işlem {b['trades']:4d}  kazanma {b['win_rate']}  PF {b['profit_factor']}  "
              f"net {b['net']}{kapi}")
    sh = rep.get("drawdown_lock_shadow") or {}
    if sh.get("count"):
        print(f"[RİSK] düşüş kilidi backtest'te uygulanmadı: eşik {sh['count']} kez aşıldı "
              f"(en kötü %{sh.get('worst_dd_pct')}) · canlıda bu, yeni girişleri durdurur ve elle açılır")
    w = rep.get("trade_window") or {}
    if w.get("note"):
        print(f"[UYARI] {w['note']}  ·  etkin gün {w.get('active_days')}/{w.get('window_days')}")
    if rep["by_strategy"]:
        print("  kapılar §9.3: AUTO_PASSED bile canlıya geçiş değildir (Demo tutarlılığı + yazılı onay); "
              "DSR/PBO yalnız optimizasyon koşusunda ölçülür")
    if rep["symbols_skipped"]:
        print(f"  atlanan semboller: {rep['symbols_skipped']}")
    rated = {k: v for k, v in (rep.get("scores") or {}).items() if v["status"] == "RATED"}
    print(f"Koordinatör puanı: {len(rated)} RATED / {len(rep.get('scores') or {})} (strateji|sembol)")
    if args.puanlari_kaydet:
        import json as _json
        from nmemobot.coordinator.scorebook import build
        ss = _json.loads((sdir / "strategy_settings.json").read_text(encoding="utf-8"))
        book = build(rep["closed_trades"], ss, funding=funding)
        p = s.paths.data_dir / "strategy" / "scores.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_json.dumps(book, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"puan defteri canlıya kaydedildi: {p} (koordinatör çakışmada bunu kullanır)")
    print(f"Rapor: {rep.get('files')}")
    return 0


def cmd_ui(args) -> int:
    """N6: UI-V2 sunucusu (ayrı süreç; bot döngüsüne dokunmaz).  Varsayılan http://127.0.0.1:8787/"""
    from nmemobot.api.server import main_from_settings
    return main_from_settings(_settings(args))


def cmd_calistir(args) -> int:
    from nmemobot.core.node import build_node, load_demo_credentials

    s = _settings(args)
    shard = getattr(args, "parca", 0) or 0
    k = s.market_data.shards
    print(f"Süreç (parça {shard}/{k}): {_live_performance()}")
    masked = load_demo_credentials(s) if shard == 0 else "yok (veri parçası, emir istemcisi yok)"
    print(f"N-Memobot N0 | veri={s.binance.data_environment} emir={s.binance.exec_environment} "
          f"anahtar={masked} | emir KAPALI | durdurmak için Ctrl+C")
    flag = s.paths.data_dir / "control" / STOP_FLAG_NAME
    if shard == 0 and flag.exists():       # önceki çalıştırmadan kalmış bayrak yeni açılışı durdurmasın
        try:
            os.remove(flag)
        except OSError:
            pass
    node = build_node(s, shard)
    loop = node.get_event_loop()
    _watch_stop_flag(loop, node, flag)
    if args.sure:
        loop.call_later(args.sure, node.stop)
    try:
        node.run()
    except KeyboardInterrupt:
        node.stop()
    finally:
        node.dispose()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="nmemobot")
    ap.add_argument("--config", default=None, help="config.yaml yolu (varsayılan config/config.yaml)")
    ap.add_argument("--local", default=None, help="config.local.yaml yolu")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("kontrol").set_defaults(fn=cmd_kontrol)
    key_p = sub.add_parser("anahtar")
    key_p.add_argument("--pano", action="store_true", help="anahtarı panodan (kopyala-Enter) oku")
    key_p.set_defaults(fn=cmd_anahtar)
    sub.add_parser("anahtar-durum").set_defaults(fn=cmd_anahtar_durum)
    sub.add_parser("anahtar-sil").set_defaults(fn=cmd_anahtar_sil)
    sub.add_parser("yedekle").set_defaults(fn=cmd_yedekle)
    gp = sub.add_parser("gecmis", help="Binance Public Data indir / kataloğa yaz (N1-05)")
    gp.add_argument("islem", choices=["indir", "katalog", "evren-arsivi"])
    gp.add_argument("--semboller", default="evren", help="evren (varsayılan) ya da BTCUSDT,ETHUSDT")
    gp.add_argument("--araliklar", default="15m,1h,4h")
    gp.add_argument("--baslangic", default="2024-01-01", help="YYYY-MM-DD (dahil)")
    gp.add_argument("--bitis", default=None, help="YYYY-MM-DD (hariç; varsayılan bugün)")
    gp.add_argument("--isci", type=int, default=3)
    gp.add_argument("--min-bos-gb", type=float, default=20.0)
    gp.add_argument("--deneme", action="store_true", help="indirmeden planı göster")
    gp.set_defaults(fn=cmd_gecmis)
    rp = sub.add_parser("n1-rapor")
    rp.add_argument("--saat", type=float, default=24.0, help="son kaç saat (varsayılan 24)")
    rp.set_defaults(fn=cmd_n1_rapor)
    sub.add_parser("n8-kontrol", help="N8: stratejileri tek seferde açma ön kontrolü (salt okunur)").set_defaults(fn=cmd_n8_kontrol)
    n8 = sub.add_parser("n8-rapor", help="N8: kesintisiz Demo kabul raporu")
    n8.add_argument("--gun", type=float, default=7.0)
    n8.set_defaults(fn=cmd_n8_rapor)
    kt = sub.add_parser("n8-kesinti", help="N8-02: kesinti testi ölçümü (salt okunur; kesintiyi kullanıcı yapar)")
    kt.add_argument("--test", required=True, choices=["KT-1", "KT-2", "KT-3"])
    kt.add_argument("--baslangic", required=True, help="kesinti başlangıcı, İstanbul saati: '2026-12-27 10:00'")
    kt.add_argument("--bitis", required=True, help="kesinti bitişi (bağlantı geri geldi / PC açıldı)")
    kt.set_defaults(fn=cmd_n8_kesinti)
    kp = sub.add_parser("kill-switch")
    kp.add_argument("islem", choices=["ac", "kapat", "durum"])
    kp.set_defaults(fn=cmd_kill)
    ip = sub.add_parser("islem-ekle")
    ip.add_argument("sembol")
    ip.add_argument("yon", choices=["LONG", "SHORT", "long", "short"])
    ip.add_argument("--fiyat", required=True, help="referans giriş fiyatı")
    ip.add_argument("--stop", required=True)
    ip.add_argument("--hedef", required=True)
    ip.add_argument("--neden", default="")
    ip.set_defaults(fn=cmd_islem_ekle)
    op = sub.add_parser("onayla")
    op.add_argument("kimlik", nargs="?")
    op.set_defaults(fn=cmd_onayla)
    lp = sub.add_parser("limit")
    lp.add_argument("ayar", nargs="*", help="ör. risk_per_trade_pct=1 leverage=5")
    lp.add_argument("--not", dest="not_", default="")
    lp.set_defaults(fn=cmd_limit)
    tp = sub.add_parser("takip")
    tp.add_argument("ayar", nargs="*", help="ör. activation_r=0.75 atr_mult=1.0 ya da --strateji S20_SUPERTREND mode=OFF")
    tp.add_argument("--strateji", default="")
    tp.set_defaults(fn=cmd_takip)
    mp = sub.add_parser("mod")
    mp.add_argument("ayar", nargs="*", help="ör. operator_confirm=false external_policy=REPORT")
    mp.set_defaults(fn=cmd_mod)
    rsp = sub.add_parser("risk-sifirla")
    rsp.add_argument("--not", dest="not_", default="")
    rsp.set_defaults(fn=cmd_risk_sifirla)
    cp = sub.add_parser("kapat")
    cp.add_argument("sembol", help="BTCUSDT ya da HEPSI")
    cp.set_defaults(fn=cmd_kapat)
    dp = sub.add_parser("demo-test")
    dp.add_argument("test", choices=["round-trip"])
    dp.add_argument("--sembol", default="BTCUSDT")
    dp.set_defaults(fn=cmd_demo_test)
    bp = sub.add_parser("backtest")
    bp.add_argument("--baslangic", required=True)
    bp.add_argument("--bitis", required=True)
    bp.add_argument("--stratejiler", default="")
    bp.add_argument("--semboller", default="")
    bp.add_argument("--bakiye", type=float, default=5000.0)
    bp.add_argument("--katalog", default="")
    bp.add_argument("--puanlari-kaydet", action="store_true", help="koordinatör puan defterini canlıya yaz")
    bp.set_defaults(fn=cmd_backtest)
    vp = sub.add_parser("val", help="VAL-01..06 Kanıt Masası varyant koşuları (ayarlar değişmez, rapor yazılır)")
    vp.add_argument("--strateji", required=True)
    vp.add_argument("--baslangic", required=True)
    vp.add_argument("--bitis", required=True)
    vp.add_argument("--semboller", default="")
    vp.add_argument("--bakiye", type=float, default=5000.0)
    vp.add_argument("--katalog", default="")
    vp.add_argument("--butce", type=int, default=40, help="toplam backtest koşusu sınırı")
    vp.add_argument("--araclar", default="", help="varyant,ablasyon,parametre,trailing (boş = hepsi)")
    vp.add_argument("--tf", default="", help="örneklem eşiği için zaman dilimi (ör. 15m)")
    vp.add_argument("--yalniz-maliyet", action="store_true", help="koşmadan yalnız planlanan koşu sayısını yaz")
    vp.set_defaults(fn=cmd_val)
    sub.add_parser("bildirim", help="N7 Telegram bildirim + günlük rapor süreci (bekçi başlatır)").set_defaults(fn=cmd_bildirim)
    sub.add_parser("haber", help="Haber Actor: resmî haber kaynakları (gölge; bekçi başlatır)").set_defaults(fn=cmd_haber)
    op = sub.add_parser("optimize", help="N5-03 Otomatik Backtest (Optuna) + kapılar")
    op.add_argument("--strateji", required=True)
    op.add_argument("--baslangic", required=True)
    op.add_argument("--oos", required=True, help="dokunulmamış OOS başlangıcı (arama bu tarihten önce)")
    op.add_argument("--bitis", required=True)
    op.add_argument("--deneme", type=int, default=50)
    op.add_argument("--sure", type=int, default=0, help="saniye; sonra yeni deneme başlatılmaz")
    op.add_argument("--bakiye", type=float, default=5000.0)
    op.add_argument("--katalog", default="")
    op.set_defaults(fn=cmd_optimize)
    sub.add_parser("ui", help="UI-V2 arayüzü (127.0.0.1:8787)").set_defaults(fn=cmd_ui)
    run = sub.add_parser("calistir")
    run.add_argument("--sure", type=int, default=0, help="saniye; verilirse sonra temiz kapanır")
    run.add_argument("--parca", type=int, default=0, help="çok süreç: parça numarası (0 = ana süreç)")
    run.set_defaults(fn=cmd_calistir)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except Exception as e:  # ayar/anahtar hataları kısa ve net
        from nmemobot.core.node import NodeBuildError
        from nmemobot.core.settings import SettingsError
        if isinstance(e, (SettingsError, NodeBuildError)):
            print(f"[HATA] {e}")
            return 2
        raise


if __name__ == "__main__":
    sys.exit(main())
