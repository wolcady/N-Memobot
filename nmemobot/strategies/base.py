"""Strateji sözleşmesi (Base, Res, P, cond): yalnız KAPANMIŞ mumlar, ham teknik sonuç LONG / SHORT / NONE / HOLD,
sahip olduğu pozisyon için çıkış / stop güncelleme (yalnız lehine) / ters çevirme.  Haber okumaz, boyutlandırmaz,
emir vermez: niyeti StrategyHost -> ExecutionCore (Risk) yürütür.

Kaynak: wolcady/Memobot strategy_agent/suite/strategies.py @ 4513deb (TAŞI: cond, Res, P, Base; değişiklik yok).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from nmemobot.strategies.tf import IV, TF_MS

def cond(name, passed, value=None, rule=None):
    return {"name": name, "passed": bool(passed), "value": None if value is None else round(float(value), 8)
            if isinstance(value, (int, float)) else value, "rule": rule}


@dataclass
class Res:
    sid: str
    result: str = "NONE"                     # LONG | SHORT | NONE | HOLD
    conditions: list = field(default_factory=list)
    reason_codes: list = field(default_factory=list)
    plan: dict | None = None
    exit: dict | None = None                 # {"reason": ...} for the owned position
    stop_update: float | None = None         # tighter stop for the owned position
    reverse: bool = False                    # close the owned position and enter the other way
    status: str = "EVALUATED"
    tf: str = "15m"
    bar_open_ms: int | None = None

    def to_dict(self):
        return {"strategy_id": self.sid, "strategy_version": None, "status": self.status,
                "timeframe": self.tf, "tf_bar_open_ms": self.bar_open_ms, "result": self.result,
                "conditions": self.conditions, "reason_codes": self.reason_codes, "plan": self.plan,
                "exit": self.exit, "stop_update": self.stop_update, "reverse": self.reverse}


def P(default, label, lo=None, hi=None, step=None, kind="float", choices=None):
    return {"default": default, "label": label, "min": lo, "max": hi, "step": step, "type": kind, "choices": choices}


class Base:
    sid = ""
    name = ""
    desc = ""
    rules: list[str] = []
    default_tf = "15m"
    tfs = ("15m", "30m", "1h", "2h", "4h")
    htf = None                               # extra time frame read by the strategy (fixed)
    PARAMS: dict = {}
    data_needs: list[str] = ["ohlc"]
    research = False                         # 11-15: research / backtest candidates (default OFF)
    available = True                         # False: cannot run in this build (reason below), cannot be activated
    bar_driven = True                        # False: not evaluated on 15m-built bars (S11: own 10-minute clock)
    unavailable_reason = None
    methodology = None                       # fixed methodology time frames [{timeframe, role}] (None: tf + htf)
    tick = None                              # symbol tickSize (exchangeInfo), set by the agent before each bar

    def __init__(self, symbol, params, tf):
        self.symbol, self.tf, self.tf_ms = symbol, tf, TF_MS[tf]
        self.p = {k: params.get(k, v["default"]) for k, v in self.PARAMS.items()}
        self.i = 0
        self.prev = None
        self.reset()

    def reset(self):
        self.i, self.prev = 0, None

    def need_bars(self) -> int:
        return 50

    def need_15m(self) -> int:
        n = self.need_bars() * (self.tf_ms // IV)
        if self.htf:
            n = max(n, self.need_htf() * (TF_MS[self.htf] // IV))
        return n + self.tf_ms // IV

    def need_htf(self) -> int:
        return 0

    def on_htf(self, b):
        pass

    def res(self, b, **kw) -> Res:
        r = Res(self.sid, tf=self.tf, bar_open_ms=b.open_ms)
        for k, v in kw.items():
            setattr(r, k, v)
        return r

    def plan(self, d, b, stop, target_r=None, target_price=None, setup=None, frozen=None, stop_rule=""):
        return {"direction": d, "entry_ref": b.c, "stop": stop, "target_r": target_r or None,
                "target_price": target_price, "setup_id": f"{self.sid}:{self.symbol}:{setup or b.open_ms}",
                "frozen": frozen or {}, "stop_rule": stop_rule, "timeframe": self.tf, "tf_bar_open_ms": b.open_ms}

    @staticmethod
    def side_ok(d, entry, stop):
        return stop < entry if d == "LONG" else stop > entry

    def on_bar(self, b, ctx) -> Res:
        raise NotImplementedError
