"""Tek (strateji, sembol) çalıştırıcısı: 15m -> strateji mum aralığı (+ üst zaman dilimi htf) -> on_bar -> filtreler.

Kaynak: wolcady/Memobot strategy_agent/suite/agent.py _Inst.feed @ 4513deb (TAŞI; karar grafiği kaydı (chart_spec)
UI-V2 ile gelecek, kararı değiştirmez).  Mumlar doğrulanmış kapanmış 15m'den kurulur (eski tf.Agg).
"""
from __future__ import annotations

import copy
import json

from nmemobot.strategies import optfilters as OF
from nmemobot.strategies.tf import Agg


class Runner:
    def __init__(self, cls, sid: str, symbol: str, entry: dict):
        self.sid, self.entry = sid, copy.deepcopy(entry)
        tf = entry.get("timeframe") or cls.default_tf
        self.obj = cls(symbol, entry.get("params") or {}, tf)
        self.agg = Agg(tf)
        self.hagg = Agg(self.obj.htf) if self.obj.htf else None
        self.seen = self.seen_htf = 0
        # OPT-003 D: isteğe bağlı giriş filtreleri; hepsi KAPALIYKEN None (strateji sonucu dokunulmaz)
        self.filt = OF.Filter(entry.get("opt_filters"), self.obj.tf_ms) if OF.key(entry.get("opt_filters")) else None

    @property
    def key(self):
        return (self.entry.get("timeframe"), json.dumps(self.entry.get("params") or {}, sort_keys=True),
                OF.key(self.entry.get("opt_filters")))

    def need_15m(self) -> int:
        return self.obj.need_15m()

    def reset(self) -> None:
        self.obj.reset()
        self.agg.reset()
        if self.hagg is not None:
            self.hagg.reset()
        self.seen = self.seen_htf = 0

    def feed(self, xb, ctx):
        """Bu 15m mum stratejinin aralığında bir mumu kapatıyorsa strateji sonucu, yoksa None."""
        self.obj.tick = ctx.get("tick")
        if self.hagg is not None:
            hb = self.hagg.add(xb)
            if hb is not None:
                self.obj.on_htf(hb)
                self.seen_htf += 1
        tb = self.agg.add(xb)
        if tb is None:
            return None
        self.seen += 1
        r = self.obj.on_bar(tb, ctx)
        if self.filt is not None:
            self.filt.update(tb)
            self.filt.apply(r, ctx.get("pos") is not None, tb)
        r._tb = tb
        return r
