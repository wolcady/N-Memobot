# ADR 0001 — Tek motor: NautilusTrader 1.231.0

**Durum:** kabul (N0, 24.12.2026)

**Bağlam.** Eski bot (wolcady/Memobot) kendi emir, risk ve backtest akışlarını taşıyordu; canlı ile backtest
arasında davranış farkı kaçınılmazdı.

**Karar.** Emir, pozisyon, risk motoru ve backtest tek çatıda: NautilusTrader. İkinci bir risk/emir/stop/backtest
motoru kurulmaz. Stratejiler ve risk kuralları eski bottan birebir taşınır, davranış altın fikstürlerle doğrulanır.

**Sonuç.** Canlı ve backtest aynı kodu çalıştırır. Bedeli: Nautilus'un kendi sınırlarına uyum gerekir
(bkz. ADR 0002, ADR 0003).
