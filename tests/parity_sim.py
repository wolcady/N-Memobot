"""Eşlik simülatörü: strateji aynı 15m mumlarla, eski suite agent._Inst.feed mantığıyla (strateji aralığı + htf)
çalıştırılır; basit pozisyon modeli eski agent.position() alanlarıyla.  Eski kod için `feed_old` (eski _Inst.feed
satırlarının kopyası), yeni kod için nmemobot Runner kullanılır."""


class OldInst:                                     # wolcady/Memobot strategy_agent/suite/agent.py _Inst (filtre/grafik yok)
    def __init__(self, cls, agg_cls, symbol, tf):
        self.obj = cls(symbol, {}, tf)
        self.agg = agg_cls(tf)
        self.hagg = agg_cls(self.obj.htf) if self.obj.htf else None

    def feed(self, xb, ctx):
        self.obj.tick = ctx.get("tick")
        if self.hagg is not None:
            hb = self.hagg.add(xb)
            if hb is not None:
                self.obj.on_htf(hb)
        tb = self.agg.add(xb)
        if tb is None:
            return None
        return self.obj.on_bar(tb, ctx)


def simulate(make_inst, xbar_cls, bars, tick=None):
    inst = make_inst()
    pos, res = None, []
    for b in bars:
        x = xbar_cls(b[0], 900000, b[1], b[2], b[3], b[4], *(b[5:8] if len(b) > 5 else ()))
        r = inst.feed(x, {"pos": pos, "t": b[0] + 900000, "market": None, "warm": False, "tick": tick})
        if r is None:
            continue

        def mk(r, b):
            return {"position_id": f"P{b[0]}", "strategy_id": r.sid, "direction": r.result,
                    "avg_entry": r.plan["entry_ref"], "stop": r.plan["stop"], "target": r.plan.get("target_price"),
                    "state": "OPEN", "opened_ms": b[0] + 900000}
        if pos is None and r.result in ("LONG", "SHORT") and r.plan:
            pos = mk(r, b)
        elif pos is not None:
            if r.exit or r.reverse:
                pos = mk(r, b) if r.reverse and r.plan else None
            elif r.stop_update is not None:
                pos["stop"] = r.stop_update
            elif (pos["direction"] == "LONG" and b[3] <= pos["stop"]) or (pos["direction"] == "SHORT" and b[2] >= pos["stop"]):
                pos = None
        res.append([b[0], r.result, r.plan and round(r.plan["stop"], 8), r.plan and r.plan.get("target_r"),
                    r.stop_update and round(r.stop_update, 8), bool(r.reverse), (r.exit or {}).get("reason"),
                    sorted(r.reason_codes)])
    return res
