"""Çok bacaklı (PAIR / BASKET) grup yürütmesi - ExecutionCore'un parçası (aynı emir kapısı, aynı Risk, ikinci motor yok).

Kaynak: wolcady/Memobot execution_agent/group_engine.py @ 4513deb (güvenlik kuralları TAŞI; borsa çağrıları Nautilus).
Kurallar (eskiyle aynı):
  * grubun riski/teminatı/yuvaları TEK seferde ayrılır (risk.engine.evaluate_group) - ilk emirden ÖNCE
  * her fiziksel bacağın borsada kendi felaket stopu vardır (MARK, reduce-only); grup stopu tek koruma değildir
  * iki sembolde iki emir atomik sayılmaz: bir bacak reddedilir / süre dolar / kendi stopu dolarsa grup kurtarmaya
    girer (PAIR: kalan bacaklar reduce-only kapatılır; BASKET: yalnız o bacak düşer)
  * bacak sembolünde bekleyen emir ya da pozisyon varsa grup girişi reddedilir (tek yön modu pozisyonları birleştirir)
  * her durum geçişi işlem defterine yazılır; açık gruplar data/execution/groups.json'da (yeniden başlatma)
  * kill switch açıkken yeni grup yok; kapanış her zaman serbest
  * execution_modes.json multileg_enabled=false (varsayılan) iken hiçbir grup gönderilmez (GroupHost gölgede çalışır)
Durumlar: SUBMITTED -> ACTIVE -> CLOSING -> CLOSED ; SUBMITTED -> RECOVERY -> CLOSED/FAILED.
"""
from __future__ import annotations

import json
import os
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from nautilus_trader.model.enums import OrderSide, OrderType, TimeInForce, TriggerType
from nautilus_trader.model.identifiers import InstrumentId

GROUP_FILL_TIMEOUT_S = 30
TERMINAL = ("CLOSED", "FAILED")


class GroupMixin:
    # ------------------------------------------------------------------ durum
    def _group_init(self) -> None:
        self.groups_path = Path(self.config.data_dir) / "execution" / "groups.json"
        self.groups: dict[str, dict] = {}
        self._leg_group: dict[str, str] = {}
        try:
            d = json.loads(self.groups_path.read_text(encoding="utf-8")) if self.groups_path.exists() else {}
        except (OSError, ValueError):
            d = {}
        for gid, g in (d.get("groups") or {}).items():
            if g.get("state") not in TERMINAL:
                self.groups[gid] = g
                for s, lg in g["legs"].items():
                    if not lg.get("closed"):
                        self._leg_group[s] = gid

    def _groups_save(self) -> None:
        try:
            self.groups_path.parent.mkdir(parents=True, exist_ok=True)
            keep = {k: v for k, v in self.groups.items() if v.get("state") not in TERMINAL}
            tmp = self.groups_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"groups": keep}, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(tmp, self.groups_path)
        except OSError as e:
            self.log.error(f"[GRUP] groups.json yazılamadı: {e}")

    def _group_to(self, g: dict, state: str, why: str) -> None:
        prev = g["state"]
        g["state"], g["why"] = state, why
        g.setdefault("history", []).append({"at_ms": self.clock.timestamp_ns() // 1_000_000, "from": prev, "to": state,
                                            "why": why})
        self._ledger({"t": "group_state", "gid": g["group_id"], "src": g["strategy"], "from": prev, "to": state,
                      "why": why})
        self._groups_save()

    def _group_publish(self, event: str, g: dict, **kw) -> None:
        try:
            self.msgbus.publish(topic="nm.group", msg={"event": event, "group_id": g["group_id"], "key": g.get("key"),
                                                       "strategy": g["strategy"], **kw})
        except Exception as e:  # noqa: BLE001
            self.log.warning(f"[GRUP] nm.group yayınlanamadı: {e}")

    def groups_view(self) -> list[dict]:
        return [{k: g.get(k) for k in ("group_id", "strategy", "key", "signal_type", "state", "why", "legs", "at_ms",
                                       "planned_risk_usdt", "scale")} for g in self.groups.values()]

    # ------------------------------------------------------------------ giriş
    def submit_group(self, sig: dict) -> bool:
        from nmemobot.execution.core import IntentRejected, kill_switch_on, round_price
        from nmemobot.risk.engine import Filters, evaluate_group
        gid, sid = sig.get("group_id"), sig.get("strategy")
        legs = list(sig.get("legs") or [])
        now_ms = self.clock.timestamp_ns() // 1_000_000
        try:
            if not self.modes.get("multileg_enabled"):
                raise IntentRejected("MULTI_LEG_DISABLED: çok bacaklı yürütme kapalı (execution_modes.multileg_enabled)")
            if kill_switch_on(self.control_dir):
                raise IntentRejected("kill switch açık: yeni giriş yok")
            if not gid or gid in self.groups:
                raise IntentRejected(f"DUPLICATE_GROUP: {gid}")
            if self.limits_error or self.limits is None:
                raise IntentRejected(f"risk ayarı geçersiz: {self.limits_error}")
            pl = self.policy_lock_codes(now_ms) if hasattr(self, "policy_lock_codes") else []
            if pl:
                raise IntentRejected(f"Risk politikası: {', '.join(pl)}")
            insts, flt, brk = {}, {}, {}
            for lg in legs:
                s = lg["symbol"]
                iid = InstrumentId.from_str(f"{s}-PERP.BINANCE")
                inst = self.cache.instrument(iid)
                if inst is None:
                    raise IntentRejected(f"UNRATED: instrument yok ({iid})")
                if self.cache.orders_open(instrument_id=iid) or self.cache.orders_inflight(instrument_id=iid) or \
                        s in self._leg_group:
                    raise IntentRejected(f"{s}: bekleyen emir / başka grup var (çift giriş önlendi)")
                insts[s] = inst
                mq = inst.min_quantity.as_decimal() if inst.min_quantity else inst.size_increment.as_decimal()
                flt[s] = Filters(float(inst.size_increment.as_decimal()), float(mq),
                                 float(inst.min_notional.as_decimal()) if inst.min_notional else None,
                                 float(inst.max_quantity.as_decimal()) if inst.max_quantity else float("inf"))
                brk[s] = self._brackets_for(s)
            av = self.account_view()
            gb = {lg["symbol"]: self.guards.blocked(lg["symbol"], now_ms, sid) for lg in legs} if self.guards.enabled else {}
            dec = evaluate_group(legs=legs, acct=av, lim=self.limits, state=self.risk_state, filters=flt, brackets=brk,
                                 now_ms=now_ms, existing_symbols={p.symbol for p in av.positions},
                                 news_block=self._news_block_group(legs, sid), guard_blocks={k: v for k, v in gb.items() if v},
                                 caps=sig.get("caps"),
                                 active_groups=sum(1 for g in self.groups.values() if g["strategy"] == sid))
            self._ledger({"t": "risk_decision", "s": ",".join(lg["symbol"] for lg in legs), "side": "GROUP", "src": sid,
                          "gid": gid, "decision": dec.decision, "reasons": dec.reasons,
                          "qty": dec.detail.get("leg_quantities"), "binding": dec.detail.get("binding"),
                          "equity": dec.detail.get("equity"), "planned_risk_usdt": dec.detail.get("planned_risk_usdt"),
                          "scale": dec.detail.get("scale")})
            if not dec.approved:
                raise IntentRejected(f"Risk {dec.decision}: {', '.join(dec.reasons)}")
        except IntentRejected as e:
            self.log.warning(f"[GRUP REDDİ] {gid} ({sid}): {e}")
            self._ledger({"t": "group_rejected", "gid": gid, "src": sid, "why": str(e)})
            self._group_publish("REJECTED", {"group_id": gid, "key": sig.get("key"), "strategy": sid},
                                symbols=[lg["symbol"] for lg in legs], why=str(e))
            return False
        g = {"group_id": gid, "strategy": sid, "key": sig.get("key"), "signal_type": sig.get("signal_type"),
             "on_leg_stop": sig.get("on_leg_stop", "CLOSE_GROUP"), "state": "SUBMITTED", "why": "RISK_APPROVED",
             "at_ms": now_ms, "planned_risk_usdt": dec.detail.get("planned_risk_usdt"), "scale": dec.detail.get("scale"),
             "svc_state": sig.get("state"), "legs": {}}
        per_leg_risk = {s: v["reserved_risk"] for s, v in dec.detail["legs_detail"].items()}
        for lg in legs:
            s, inst = lg["symbol"], insts[lg["symbol"]]
            iid = inst.id
            step = inst.size_increment.as_decimal()
            qty = (Decimal(str(dec.detail["leg_quantities"][s])) / step).to_integral_value(rounding=ROUND_DOWN) * step
            long_ = lg["side"] == "LONG"
            tick = inst.price_increment.as_decimal()
            sl = round_price(Decimal(str(lg["stop"])), tick, side_up=not long_)
            tp = round_price(Decimal(str(lg["target"])), tick, side_up=long_) if lg.get("target") is not None else None
            orders = self._leg_orders(inst, long_, qty, sl, tp, [f"src:{sid}", f"grp:{gid}"])
            g["legs"][s] = {"side": lg["side"], "qty": float(qty), "sl": float(sl), "tp": float(tp) if tp else None,
                            "ref": float(lg["ref_price"]), "filled": False, "closed": False,
                            "entry_order": str(orders.orders[0].client_order_id)}
            self._leg_group[s] = gid
            self._planned_risk[s] = (float(per_leg_risk.get(s) or 0), sid)
            self._entry_meta[s] = (sid, "1h")
            self._entry_plan[s] = {"sl": float(sl), "tp": float(tp) if tp else None, "ref": float(lg["ref_price"]),
                                   "src": sid, "reason": f"GRUP {gid}", "qty": float(qty), "at_ms": now_ms, "group_id": gid}
            if self.cache.quote_tick(iid) is None:
                self.subscribe_quote_ticks(iid)
            self.submit_order_list(orders)
        self.groups[gid] = g
        self._ledger({"t": "group_submitted", "gid": gid, "src": sid, "type": g["signal_type"],
                      "legs": {s: {k: v[k] for k in ("side", "qty", "sl", "tp", "ref")} for s, v in g["legs"].items()},
                      "planned_risk_usdt": g["planned_risk_usdt"], "scale": g["scale"]})
        self._groups_save()
        self.log.info(f"[GRUP] {gid} gönderildi ({sid}, {len(legs)} bacak, ölçek {g['scale']:.3f})")
        return True

    def _leg_orders(self, inst, long_: bool, qty: Decimal, sl: Decimal, tp: Decimal | None, tags: list[str]):
        from nmemobot.execution.core import entry_with_stop, mark_price_stop
        kw = dict(instrument_id=inst.id, order_side=OrderSide.BUY if long_ else OrderSide.SELL,
                  quantity=inst.make_qty(qty), entry_order_type=OrderType.MARKET,
                  sl_order_type=OrderType.STOP_MARKET, sl_trigger_price=inst.make_price(sl),
                  sl_trigger_type=TriggerType.MARK_PRICE, time_in_force=TimeInForce.GTC, entry_tags=tags)
        if tp is not None:
            kw.update(tp_order_type=OrderType.MARKET_IF_TOUCHED, tp_trigger_price=inst.make_price(tp),
                      tp_trigger_type=TriggerType.MARK_PRICE)
            return mark_price_stop(self.order_factory.bracket(**kw))
        return entry_with_stop(self.order_factory, kw)

    def _news_block_group(self, legs, sid) -> dict:
        """N4-09 haber kapısı bağlandığında bacak başına engel kodu; kapalıyken boş."""
        fn = getattr(self, "news_block_for", None)
        return fn(legs, sid) if fn is not None else {}

    # ------------------------------------------------------------------ çıkış
    def close_group(self, gid: str, reason: str) -> int:
        g = self.groups.get(gid)
        if g is None or g["state"] in TERMINAL:
            return 0
        n = 0
        for s, lg in g["legs"].items():
            if not lg["closed"]:
                n += self.close_symbol(s, f"GRUP:{reason}")
                iid = InstrumentId.from_str(f"{s}-PERP.BINANCE")
                if not lg["filled"]:
                    self.cancel_all_orders(iid)
        self._group_to(g, "CLOSING", reason)
        self._group_maybe_done(g)
        return n

    def close_group_leg(self, gid: str, sym: str, reason: str) -> int:
        g = self.groups.get(gid)
        if g is None or sym not in g["legs"] or g["legs"][sym]["closed"]:
            return self.close_symbol(sym, f"STRATEJI:{reason}")
        return self.close_symbol(sym, f"GRUP:{reason}")

    # ------------------------------------------------------------------ olaylar (core'dan çağrılır)
    def _group_leg_opened(self, event) -> bool:
        sym = event.instrument_id.symbol.value.removesuffix("-PERP")
        gid = self._leg_group.get(sym)
        g = self.groups.get(gid) if gid else None
        if g is None:
            return False
        lg = g["legs"][sym]
        pos = self.cache.position(event.position_id)
        lg["filled"], lg["px"] = True, float(pos.avg_px_open) if pos else None
        lg["fill_qty"] = float(pos.quantity) if pos else None
        lg["opened_ms"] = event.ts_event // 1_000_000
        self._ledger({"t": "group_leg_filled", "gid": gid, "s": sym, "px": lg["px"], "qty": lg["fill_qty"],
                      "trail": "GRUP_BACAGI (takip stopu grup düzeyinde; bacak başına uygulanmaz)"})
        if g["state"] == "SUBMITTED" and all(x["filled"] for x in g["legs"].values()):
            self._group_to(g, "ACTIVE", "ALL_LEGS_FILLED")
            self._group_publish("OPENED", g, fills={s: {"px": x["px"], "qty": x["fill_qty"], "opened_ms": x["opened_ms"]}
                                                    for s, x in g["legs"].items()})
        elif g["on_leg_stop"] == "LEG_ONLY":
            self._group_publish("LEG_OPENED", g, symbol=sym, px=lg["px"], qty=lg["fill_qty"], opened_ms=lg["opened_ms"])
        self._groups_save()
        return True

    def _group_leg_closed(self, sym: str, why: str) -> None:
        gid = self._leg_group.pop(sym, None)
        g = self.groups.get(gid) if gid else None
        if g is None:
            return
        lg = g["legs"][sym]
        lg["closed"], lg["close_why"] = True, why
        self._ledger({"t": "group_leg_closed", "gid": gid, "s": sym, "why": why})
        if g["on_leg_stop"] == "LEG_ONLY":
            self._group_publish("LEG_CLOSED", g, symbol=sym, why=why)
        elif g["state"] in ("SUBMITTED", "ACTIVE"):
            self._group_to(g, "CLOSING", f"LEG_CLOSED:{sym}:{why}")
            for s, x in g["legs"].items():
                if not x["closed"]:
                    self.close_symbol(s, "GRUP:BACAK_KAPANDI")
                    if not x["filled"]:
                        self.cancel_all_orders(InstrumentId.from_str(f"{s}-PERP.BINANCE"))
        self._group_maybe_done(g)

    def _group_leg_failed(self, order_id: str, why: str) -> None:
        for g in self.groups.values():
            for s, lg in g["legs"].items():
                if lg.get("entry_order") == order_id and not lg["filled"]:
                    lg["closed"], lg["close_why"] = True, f"REJECTED:{why}"
                    self._leg_group.pop(s, None)
                    self._ledger({"t": "group_leg_failed", "gid": g["group_id"], "s": s, "why": why})
                    if g["on_leg_stop"] == "LEG_ONLY":
                        self._group_publish("LEG_CLOSED", g, symbol=s, why=f"REJECTED:{why}")
                    else:
                        self._group_recover(g, f"LEG_REJECTED:{s}")
                    self._group_maybe_done(g)
                    return

    def _group_recover(self, g: dict, why: str) -> None:
        if g["state"] in TERMINAL:
            return
        self._group_to(g, "RECOVERY", why)
        for s, x in g["legs"].items():
            if x["closed"]:
                continue
            iid = InstrumentId.from_str(f"{s}-PERP.BINANCE")
            if x["filled"]:
                self.close_symbol(s, "GRUP:KURTARMA")
            else:
                self.cancel_all_orders(iid)
                x["closed"], x["close_why"] = True, "CANCELED_RECOVERY"
                self._leg_group.pop(s, None)

    def _group_maybe_done(self, g: dict) -> None:
        if g["state"] in TERMINAL or not all(x["closed"] for x in g["legs"].values()):
            return
        filled_any = any(x["filled"] for x in g["legs"].values())
        self._group_to(g, "CLOSED" if filled_any else "FAILED", g.get("why") or "")
        self._group_publish("CLOSED" if filled_any else "REJECTED", g, symbols=list(g["legs"]), why=g.get("why"))

    def _groups_tick(self) -> None:
        now = self.clock.timestamp_ns() // 1_000_000
        for g in list(self.groups.values()):
            if g["state"] == "SUBMITTED" and (now - g["at_ms"]) / 1000 > GROUP_FILL_TIMEOUT_S and \
                    not all(x["filled"] or x["closed"] for x in g["legs"].values()):
                if g["on_leg_stop"] == "LEG_ONLY":
                    for s, x in g["legs"].items():
                        if not x["filled"] and not x["closed"]:
                            self.cancel_all_orders(InstrumentId.from_str(f"{s}-PERP.BINANCE"))
                            x["closed"], x["close_why"] = True, "LEG_TIMEOUT"
                            self._leg_group.pop(s, None)
                            self._group_publish("LEG_CLOSED", g, symbol=s, why="LEG_TIMEOUT")
                    self._group_to(g, "ACTIVE", "PARTIAL_BASKET_TIMEOUT")
                else:
                    self._group_recover(g, "LEG_TIMEOUT")
                self._group_maybe_done(g)
            elif g["state"] == "SUBMITTED" and g["on_leg_stop"] == "LEG_ONLY" and \
                    all(x["filled"] or x["closed"] for x in g["legs"].values()) and any(x["filled"] for x in g["legs"].values()):
                self._group_to(g, "ACTIVE", "BASKET_FILLED")
            elif g["state"] in ("CLOSING", "RECOVERY"):
                for s, x in g["legs"].items():          # pozisyonu kalmamış bacak (ör. kapanış olayı kaçtı) kapanmış sayılır
                    if not x["closed"] and x["filled"] and \
                            not self.cache.positions_open(instrument_id=InstrumentId.from_str(f"{s}-PERP.BINANCE")):
                        x["closed"], x["close_why"] = True, x.get("close_why") or "FLAT"
                        self._leg_group.pop(s, None)
                self._group_maybe_done(g)
