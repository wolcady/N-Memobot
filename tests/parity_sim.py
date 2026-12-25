"""Eşlik simülatörü: strateji örneğini aynı mumlarla ve aynı basit pozisyon modeliyle çalıştırır (eski ve yeni kod)."""


def simulate(cls, xbar_cls, bars, params=None, tick=None):
    s = cls("BTCUSDT", params or {}, "15m")
    if tick is not None:
        s.tick = tick
    pos, res = None, []
    for b in bars:
        x = xbar_cls(b[0], 900000, b[1], b[2], b[3], b[4], *(b[5:8] if len(b) > 5 else ()))
        r = s.on_bar(x, {"pos": pos, "t": b[0] + 900000, "market": None, "warm": False, "tick": tick})

        def mk(r, b):                    # eski suite agent.position() alanları
            return {"position_id": f"P{b[0]}", "strategy_id": s.sid, "direction": r.result,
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
        res.append([r.result, r.plan and round(r.plan["stop"], 8), r.plan and r.plan.get("target_r"),
                    r.stop_update and round(r.stop_update, 8), bool(r.reverse), (r.exit or {}).get("reason"),
                    sorted(r.reason_codes)])
    return res
