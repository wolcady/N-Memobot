"""Eşlik simülatörü: strateji örneğini aynı mumlarla ve aynı basit pozisyon modeliyle çalıştırır (eski ve yeni kod)."""


def simulate(cls, xbar_cls, bars, params=None):
    s = cls("BTCUSDT", params or {}, "15m")
    pos, res = None, []
    for b in bars:
        x = xbar_cls(b[0], 900000, b[1], b[2], b[3], b[4], *(b[5:8] if len(b) > 5 else ()))
        r = s.on_bar(x, {"pos": pos, "t": b[0] + 900000, "market": None})
        if pos is None and r.result in ("LONG", "SHORT") and r.plan:
            pos = {"direction": r.result, "stop": r.plan["stop"], "entry": r.plan["entry_ref"], "open_ms": b[0]}
        elif pos is not None:
            if r.exit or r.reverse:
                pos = ({"direction": r.result, "stop": r.plan["stop"], "entry": r.plan["entry_ref"], "open_ms": b[0]}
                       if r.reverse and r.plan else None)
            elif r.stop_update is not None:
                pos["stop"] = r.stop_update
            elif (pos["direction"] == "LONG" and b[3] <= pos["stop"]) or (pos["direction"] == "SHORT" and b[2] >= pos["stop"]):
                pos = None
        res.append([r.result, r.plan and round(r.plan["stop"], 8), r.plan and r.plan.get("target_r"),
                    r.stop_update and round(r.stop_update, 8), bool(r.reverse), (r.exit or {}).get("reason"),
                    sorted(r.reason_codes)])
    return res
