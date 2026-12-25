# Eski repodan kopyalanan dosyalar

Kaynak repo: `wolcady/Memobot` (yalnız okunur). Her satır: hedef ← kaynak @ commit · uyarlama.

| Hedef (N-Memobot) | Kaynak | Commit | Uyarlama |
|---|---|---|---|
| `nmemobot/secret_store.py` | `binance_link/secret_store.py` | mqtp @ 4513deb0816474dc1f30ed6af21dc878b85a32be | Yalnız `DEMO` ortamı; entropi/AAD öneki `nmemobot:`; ana anahtar değişkeni `NMEMOBOT_SECRET_KEY` |
| `.claude/agents/architect.md` | `.claude/agents/architect.md` | mqtp @ 4513deb | Spesifikasyon referansı `CLAUDE_NOTLAR.md` → `N_DEVAM.md, N-Memobot_Plan v1.0` |
| `.claude/agents/coder.md` | `.claude/agents/coder.md` | mqtp @ 4513deb | Aynen |
| `.claude/agents/grunt.md` | `.claude/agents/grunt.md` | mqtp @ 4513deb | Aynen |
| `docs/ref/MQTP_DONANIM.md` | `MQTP_DONANIM.md` | mqtp @ 4513deb | Aynen (referans; yollar eski bota göre) |
| `N_DEVAM.md` (çalışma kuralları bölümü) | `MQTP_DEVAM.md`, `CLAUDE_NOTLAR.md` | mqtp @ 4513deb | Kurallar özetlenerek aktarıldı |
| `nmemobot/supervisor.py` | `tools/supervisor.py` | mqtp @ 4513deb | Güncellemeyi bekçi yoklar (bot istemez); sağlık feed.json; durdur.flag ile temiz kapanış; hash'li pip; çift bekçi kilidi |
| `nmemobot/bekci.py` | `tools/bekci.py` | mqtp @ 4513deb | Modül yolu |
| `scripts/N_MEMOBOT_*.bat` | `MEMOBOT_BEKCI/DURDUR/OTOBASLAT_KUR/KALDIR.bat` | mqtp @ 4513deb | Yollar ve adlar; DURDUR bayrak bırakır |
| `nmemobot/universe.py` (build_universe, archive_universe) | `memobot/market.py` | mqtp @ 4513deb | Seçim saf fonksiyon + histerezis (select_members YENİ); abonelik Nautilus'ta |
| `nmemobot/report_n1.py` (eşikler/metrik adları) | `tools/data001_report.py` | mqtp @ 4513deb | Fikir/eşikler; kod YENİ (kaynak MarketData metrikleri) |
| `nmemobot/history.py` | `data_agent/bulk.py` + `data_agent/archive.py` (http, plan, checksum) | mqtp @ 4513deb | Tek modül; eski bağımlılıklar çıkarıldı; ağ aşaması basit sınıflandırma |
| `nmemobot/ui/static/index.html` | `ui/v2.html` | ui-v2 @ fde4a57 | Aynen; yalnız: başlık, köprü betiği etiketi, 4 örnek cümle/etiket metni, Takvim 'Ay' düğmesi işleyici + 'Yıl' BEKLİYOR (N6) |
| `nmemobot/ui/api.py` (uç adları + JSON şekilleri) | `memobot/api.py` + `UIV2_PLAN.md` uç kataloğu | ui-v2 @ fde4a57 | Şemalar aynı; kod YENİ (N-Memobot dosyalarından) |
