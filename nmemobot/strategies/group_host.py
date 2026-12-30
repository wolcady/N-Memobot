"""S17 / S19 canlı servisi (ana süreç Actor'ü): saatlik karar -> çok bacaklı niyet -> ExecutionCore (Risk + kill switch).

Karar mantığı nmemobot.strategies.multileg (eski multileg_bt döngüsü, eşlik testli).  Bu Actor yalnız veri toplar ve
olayları iletir; emir vermez, Risk'i atlamaz.
  * Evren: strateji ayarındaki semboller; boşsa universe_archive/last_members.json ilk universe_size coin.
  * Mum: Binance'in kapanmış 1h mumu (EXTERNAL); backtest'te 15m mumlardan YALNIZ TAM saatler (eksik doldurulmaz).
  * Karar anı: saat kapanışından grace_s sonra (geç gelen mum sonraki karara kalır; geriye dönük karar yok).
  * execution_modes.json multileg_enabled=false (VARSAYILAN) -> GÖLGE: kararlar data/strategy/groups_shadow.jsonl'a
    yazılır, borsaya hiçbir şey gitmez; gölgede bacak stop/hedefleri saatlik mumla izlenir (backtest kuralı).
  * Açık: niyetler msgbus nm.strategy (group_entry / group_exit / group_leg_exit); doluş/kapanış nm.group'tan geri gelir.
  * Durum: data/status/groups.json (UI).
"""
from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

from nmemobot.core.jsonio import oku_nesne

from nautilus_trader.common.actor import Actor
from nautilus_trader.config import ActorConfig
from nautilus_trader.model.data import Bar, BarType
from nautilus_trader.model.identifiers import InstrumentId

from nmemobot.strategies import multileg as ML
from nmemobot.strategies.isinma import IsinmaKuyrugu

H = ML.H
Q = 900_000
SIDS = (ML.S17, ML.S19)


class GroupHostConfig(ActorConfig, frozen=True):
    data_dir: str = "data"
    allowed: tuple[str, ...] | None = None
    grace_s: int = 20
    aggregate_15m: bool = False          # backtest: katalogda 15m var; canlıda Binance 1h mumu
    warmup: bool = True
    reload_s: int = 10                   # ayar/durum yoklaması (backtest: seyrek)
    warmup_requests_per_s: int = 5       # ısınma tempo (499'luk parça = ağırlık 2); bkz. strategies/isinma.py
    members_data_dir: str | None = None  # N5-06 backtest: tarihsel evren üyeliği (canlı arşiv)
    members_archive_dir: str | None = None   # N5-06 backtest: yeniden kurulan arşiv (universe_hist)


def bar_tuple(bar: Bar) -> tuple:
    q = getattr(bar, "quote_volume", None)
    return (float(bar.open), float(bar.high), float(bar.low), float(bar.close),
            float(q) if q is not None else float(bar.volume) * float(bar.close))


class GroupHost(Actor):
    def __init__(self, config: GroupHostConfig) -> None:
        super().__init__(config)
        d = Path(config.data_dir)
        self.settings_path = d / "settings" / "strategy_settings.json"
        self.modes_path = d / "settings" / "execution_modes.json"
        self.status_path = d / "status" / "groups.json"
        self.shadow_path = d / "strategy" / "groups_shadow.jsonl"
        self.groups_path = d / "execution" / "groups.json"
        self.svc: dict[str, object] = {}
        self.universe: dict[str, list[str]] = {}
        self.bars: dict[str, dict[int, tuple]] = {}
        self._warm = IsinmaKuyrugu(config.warmup_requests_per_s)   # ağırlık bilinçli ısınma (isinma.py)
        self.q15: dict[str, dict[int, dict[int, tuple]]] = {}
        self.done_t: dict[str, int] = {}
        self.pending_t: set[int] = set()
        self._mtime = None
        self.not_running: dict[str, str] = {}
        self.last_events: list[dict] = []
        self.mfn = None
        if config.members_data_dir or config.members_archive_dir:
            from nmemobot.data.universe_hist import Membership
            self.mfn = Membership(config.members_data_dir, config.members_archive_dir).members_fn()

    # ------------------------------------------------------------------ yaşam döngüsü
    def on_start(self) -> None:
        self.msgbus.subscribe(topic="nm.group", handler=self._on_group)
        self._reload()
        self.clock.set_timer("group_host", timedelta(seconds=self.config.reload_s),
                             callback=lambda e: (self._reload(), self._status()))
        # Isınma ayrı ve sık tempoda: reload_s (10 sn) ısınma için fazla seyrek olurdu.
        self.clock.set_timer("group_warmup", timedelta(seconds=1), callback=lambda e: self._warm_tick())

    def _warm_tick(self) -> None:
        if not self._warm:
            return
        self._warm.bosalt(lambda bt, bas, son, lim: self.request_bars(bt, start=bas, end=son, limit=lim))
        if not self._warm:
            self.log.info(f"[GRUP] ısınma tamam: {self._warm.gonderilen} istek, "
                          f"{self._warm.harcanan_agirlik} ağırlık")

    def on_stop(self) -> None:
        if "group_host" in self.clock.timer_names:
            self.clock.cancel_timer("group_host")

    def enabled(self) -> bool:
        try:
            return bool(oku_nesne(self.modes_path, ad="execution_modes.json").get("multileg_enabled")) \
                if self.modes_path.exists() else False
        except (OSError, ValueError):
            return False

    def _members(self, n: int) -> list[str]:
        try:
            m = oku_nesne(Path(self.config.data_dir) / "universe_archive" / "last_members.json",
                          ad="last_members.json").get("members") or []
        except (OSError, ValueError):
            m = []
        return list(m)[:n]

    def _reload(self) -> None:
        m = self.settings_path.stat().st_mtime if self.settings_path.exists() else None
        if m == self._mtime:
            return
        self._mtime = m
        try:
            d = oku_nesne(self.settings_path, ad="strategy_settings.json") if m else {}
        except (OSError, ValueError) as e:
            self.log.error(f"[GRUP] strateji ayarı okunamadı, servisler aynen sürüyor: {e}")
            return
        self.not_running = {}
        want = {}
        for sid in SIDS:
            cfg = (d.get("strategies") or {}).get(sid) or {}
            if not cfg.get("active"):
                continue
            if self.config.allowed is not None and sid not in self.config.allowed:
                self.not_running[sid] = "Demo izin listesinde değil"
                continue
            want[sid] = cfg
        for sid in [s for s in self.svc if s not in want]:
            self.svc.pop(sid)
            self.log.info(f"[GRUP] durdu: {sid}")
        for sid, cfg in want.items():
            p = dict(cfg.get("params") or {})
            sig = json.dumps(p, sort_keys=True) + json.dumps(cfg.get("symbols") or [])
            if sid in self.svc and getattr(self.svc[sid], "_sig", None) == sig:
                continue
            if sid == ML.S17:
                svc = ML.S17Service(p, p.pop("budget_usdt", 10.0), p.pop("max_gross_usdt", 2000.0))
            else:
                svc = ML.S19Service(p, p.pop("gross_per_side_usdt", 1000.0))
            svc._sig = sig
            uni = list(cfg.get("symbols") or []) or self._members(int(svc.p["universe_size"]))
            uni = [s for s in uni if self.cache.instrument(InstrumentId.from_str(f"{s}-PERP.BINANCE")) is not None]
            if len(uni) < 2:
                self.not_running[sid] = "evren yok (universe_archive/last_members.json ya da strateji sembolleri)"
                self.log.warning(f"[GRUP] {sid}: {self.not_running[sid]}")
                continue
            self.svc[sid] = svc
            self.universe[sid] = sorted(uni)
            self._restore(sid, svc)
            self._subscribe(sorted(uni), svc.warm_hours())
            self.log.info(f"[GRUP] başladı: {sid} ({len(uni)} coin, ısınma {svc.warm_hours()} saat, "
                          f"{'AÇIK' if self.enabled() else 'GÖLGE'})")

    def _restore(self, sid, svc) -> None:
        """Yeniden başlatma: ExecutionCore'un açık grupları servis durumuna geri yüklenir (çift giriş yok)."""
        try:
            gs = oku_nesne(self.groups_path, ad="groups.json").get("groups") or {} \
                if self.groups_path.exists() else {}
        except (OSError, ValueError):
            gs = {}
        for g in gs.values():
            if g.get("strategy") != sid:
                continue
            if sid == ML.S17 and g.get("svc_state"):
                svc.restore(g["key"], g["svc_state"])
            elif sid == ML.S19:
                for s, lg in g["legs"].items():
                    if not lg.get("closed"):
                        svc.restore(s, {"side": lg["side"], "entry_ms": lg.get("opened_ms") or g["at_ms"],
                                        "entry": lg.get("px") or lg["ref"], "qty": lg.get("fill_qty") or lg["qty"],
                                        "stop": lg["sl"], "target": lg["tp"], "risk_usdt": None, "group_id": g["group_id"]})

    def _subscribe(self, syms, hours) -> None:
        now = self.clock.utc_now()
        for s in syms:
            if s in self.bars:
                continue
            self.bars[s] = {}
            if self.config.aggregate_15m:
                self.subscribe_bars(BarType.from_str(f"{s}-PERP.BINANCE-15-MINUTE-LAST-EXTERNAL"))
                continue
            bt = BarType.from_str(f"{s}-PERP.BINANCE-1-HOUR-LAST-EXTERNAL")
            self.subscribe_bars(bt)
            if self.config.warmup:
                # 30.12.2026: doğrudan istek atılıyordu, kuyruksuz ve limit 1500'e kadar çıkabiliyordu
                # (Binance klines ağırlığı >1000 limitte 10). 35 sembol tek döngüde fırlatılınca IP
                # yasaklanıyordu. Artık 499'luk parçalara bölünüp tempoyla gönderiliyor (bkz. isinma.py).
                self._warm.ekle(bt, now, hours + 2, 60)

    # ------------------------------------------------------------------ mumlar
    def on_historical_data(self, data) -> None:
        if isinstance(data, Bar):
            self._store(data, live=False)

    def on_bar(self, bar: Bar) -> None:
        self._store(bar, live=True)

    def _store(self, bar: Bar, live: bool) -> None:
        s = bar.bar_type.instrument_id.symbol.value.removesuffix("-PERP")
        if s not in self.bars:
            return
        close_ms = bar.ts_event // 1_000_000
        if self.config.aggregate_15m:
            o = (close_ms - 1) // Q * Q
            h = o - o % H
            q = self.q15.setdefault(s, {}).setdefault(h, {})
            q[o] = bar_tuple(bar)
            if len(q) < 4:
                return
            self.q15[s].pop(h)
            if any(h + i * Q not in q for i in range(4)):
                return
            cs = [q[h + i * Q] for i in range(4)]
            t, row = h, (cs[0][0], max(c[1] for c in cs), min(c[2] for c in cs), cs[3][3], sum(c[4] for c in cs))
        else:
            t, row = (close_ms - 1) // H * H, bar_tuple(bar)
        self.bars[s][t] = row
        keep = max((sv.warm_hours() for sv in self.svc.values()), default=800) + 50
        if len(self.bars[s]) > keep + 100:
            for k in sorted(self.bars[s])[: len(self.bars[s]) - keep]:
                self.bars[s].pop(k)
        if not live:
            return
        for tp in sorted(x for x in self.pending_t if x < t):      # sonraki saatin mumu geldi: bekleyen karar şimdi
            self._decide(tp)
        if t in self.pending_t or not all(self.done_t.get(sid, -1) < t for sid in self.svc):
            if t in self.pending_t and self._complete(t):
                self._decide(t)
            return
        self.pending_t.add(t)
        if self._complete(t):
            self._decide(t)
        elif self.config.grace_s > 0:
            self.clock.set_time_alert(f"group_t{t}", self.clock.utc_now() + timedelta(seconds=self.config.grace_s),
                                      callback=lambda e, t=t: self._decide(t) if t in self.pending_t else None)

    def _complete(self, t) -> bool:
        """Evrendeki tüm coinlerin t mumu geldi mi (gelmeyen coin o saatte işlem görmez; eksik doldurulmaz)."""
        syms = {s for sid in self.svc for s in self.universe.get(sid, [])}
        return bool(syms) and all(t in self.bars.get(s, {}) for s in syms)

    # ------------------------------------------------------------------ karar
    def _decide(self, t: int) -> None:
        self.pending_t.discard(t)
        live = self.enabled()
        for sid, svc in list(self.svc.items()):
            if self.done_t.get(sid, -1) >= t:
                continue
            self.done_t[sid] = t
            syms = [s for s in self.universe[sid] if s in self.bars]
            bars = self.bars
            nxt = t + H
            try:
                if sid == ML.S17:
                    hit = None if live else (lambda o, s, leg: self._hit17(o, s, leg, t))
                    ev = svc.step(bars, syms, t, nxt, next_ok=lambda s: True, price_fn=lambda s: self._px(s, t),
                                  hit_fn=hit, members_fn=self.mfn)
                else:
                    if not live:
                        ev0 = self._shadow_hits19(svc, t)
                    ev = svc.step(bars, syms, t, nxt, next_ok=lambda s: True, price_fn=lambda s: self._px(s, t),
                                  members_fn=self.mfn)
                    if not live:
                        ev = ev0 + ev
            except Exception as e:  # noqa: BLE001 - tek strateji hatası diğerini ve tekli stratejileri durdurmaz
                self.log.error(f"[GRUP] {sid} karar hatası ({t}): {type(e).__name__}: {e}")
                continue
            for e in ev:
                self._emit(sid, svc, e, live, t)
        self._status()

    def _px(self, s, t):
        r = self.bars.get(s, {}).get(t)
        return r[3] if r else None

    def _hit17(self, o, s, leg, t):
        r = self.bars.get(s, {}).get(t)
        if r is None:
            return False
        st, sd = o["stops"][leg], o["sides"][leg]
        return (sd == 1 and r[2] <= st) or (sd == -1 and r[1] >= st)

    def _shadow_hits19(self, svc, t) -> list[dict]:
        out = []
        for s, h in list(svc.hold.items()):
            r = self.bars.get(s, {}).get(t)
            if r is None or t < h["entry_ms"]:
                continue
            hi, lo = r[1], r[2]
            if h["side"] == "LONG":
                hit = "STOP" if lo <= h["stop"] else "TARGET" if hi >= h["target"] else None
            else:
                hit = "STOP" if hi >= h["stop"] else "TARGET" if lo <= h["target"] else None
            if hit:
                svc.on_leg_closed(s)
                out.append({"kind": "LEG_EXIT", "strategy": svc.sid, "symbol": s, "reason": hit,
                            "group_id": h["group_id"], "state": h, "shadow_hit": True})
        return out

    def _emit(self, sid, svc, e, live, t) -> None:
        rec = {"at_t": t, "live": live, **ML.jsonable({k: v for k, v in e.items() if k != "state"})}
        self.last_events = (self.last_events + [rec])[-30:]
        if not live:
            try:
                self.shadow_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.shadow_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except OSError as ex:
                self.log.error(f"[GRUP] gölge kaydı yazılamadı: {ex}")
            self.log.info(f"[GRUP GÖLGE] {sid} {e['kind']} {e.get('key') or e.get('symbol')} {e.get('reason', '')}")
            return
        if e["kind"] == "GROUP_ENTER":
            if sid == ML.S17:
                svc.mark_pending(e["key"])
            msg = {"kind": "group_entry", "symbol": e["legs"][0]["symbol"],
                   "group": {k: e.get(k) for k in ("group_id", "strategy", "key", "signal_type", "on_leg_stop", "legs")}
                   | {"state": ML.jsonable(e.get("state"))}}
        elif e["kind"] == "GROUP_EXIT":
            msg = {"kind": "group_exit", "symbol": None, "group_id": e["group_id"], "reason": e["reason"]}
        else:
            msg = {"kind": "group_leg_exit", "symbol": e["symbol"], "group_id": e["group_id"], "reason": e["reason"]}
        self.log.info(f"[GRUP] {sid} {e['kind']} {e.get('key') or e.get('symbol')} -> yürütme")
        self.msgbus.publish(topic="nm.strategy", msg=msg)

    # ------------------------------------------------------------------ yürütme geri bildirimi
    def _on_group(self, m: dict) -> None:
        sid, ev = m.get("strategy"), m.get("event")
        svc = self.svc.get(sid)
        if svc is None:
            return
        if sid == ML.S17:
            if ev == "OPENED":
                svc.on_opened(m.get("key"), m.get("fills"))
            elif ev in ("REJECTED", "CLOSED"):
                svc.on_closed(m.get("key"))
        else:
            if ev == "OPENED":
                for s, f in (m.get("fills") or {}).items():
                    svc.on_leg_opened(s, f["px"], f["qty"], f.get("opened_ms"))
            elif ev == "LEG_OPENED":
                svc.on_leg_opened(m["symbol"], m["px"], m["qty"], m.get("opened_ms"))
            elif ev == "LEG_CLOSED":
                svc.on_leg_closed(m["symbol"])
            elif ev == "REJECTED":
                svc.on_group_rejected(m.get("group_id"), set(m.get("symbols") or []) or None)
            elif ev == "CLOSED":
                for s in m.get("symbols") or []:
                    svc.on_leg_closed(s)
        self._status()

    def _status(self) -> None:
        try:
            self.status_path.parent.mkdir(parents=True, exist_ok=True)
            d = {"at_ms": self.clock.timestamp_ns() // 1_000_000, "mode": "LIVE" if self.enabled() else "SHADOW",
                 "services": {sid: {**svc.view(), "universe": len(self.universe.get(sid, [])),
                                    "last_decision_t": self.done_t.get(sid)} for sid, svc in self.svc.items()},
                 "not_running": self.not_running, "last_events": self.last_events}
            tmp = self.status_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(ML.jsonable(d), ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(tmp, self.status_path)
        except Exception as e:  # noqa: BLE001
            self.log.warning(f"[GRUP] durum yazılamadı: {e}")
