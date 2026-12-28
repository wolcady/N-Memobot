#!/usr/bin/env bash
# N-Memobot WSL2 kurulumu (tekrar çalıştırılabilir; hiçbir şeyi silmez, anahtar istemez).
# Kullanım:  bash tools/wsl/kur.sh
# Ayrıntı:   docs/runbooks/WSL2_TASIMA.md
set -euo pipefail

ROOT="${NMEMOBOT_ROOT:-$HOME/n-memobot}"
ENVF="$HOME/.config/nmemobot/env"
UNIT="$HOME/.config/systemd/user/nmemobot-bekci.service"

echo "== 1/6 sistem paketleri"
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-dev build-essential git ca-certificates tzdata >/dev/null
sudo ln -snf /usr/share/zoneinfo/Europe/Istanbul /etc/localtime     # günlük/kilit İstanbul gününe göre

echo "== 2/6 depo"
if [ ! -d "$ROOT/.git" ]; then
  git clone -q https://github.com/wolcady/N-Memobot.git "$ROOT"
fi
cd "$ROOT"
git fetch -q origin main && git checkout -q main && git reset -q --hard origin/main
git log --oneline -1

echo "== 3/6 sanal ortam"
[ -d .venv ] || python3 -m venv .venv
./.venv/bin/python -m pip install -q --upgrade pip
./.venv/bin/python -m pip install -q -r requirements-linux.lock

echo "== 4/6 klasörler"
mkdir -p data/{status,control,logs,ledger,metrics,risk,strategy,settings,market,news,reports} "$(dirname "$ENVF")"
if [ ! -f "$ENVF" ]; then
  cat > "$ENVF" <<'EOF'
# Demo anahtarlarını BU dosyaya kendin yaz (sohbete/repoya girmez).  Mainnet anahtarı buraya yazılmaz.
BINANCE_DEMO_API_KEY=
BINANCE_DEMO_API_SECRET=
# Windows tarafındaki okuma aynası (durum dosyaları oraya kopyalanır):
NMEMOBOT_MIRROR_DIR=/mnt/c/Bots/N-Memobot/data
PYTHONUNBUFFERED=1
EOF
  chmod 600 "$ENVF"
  echo "   -> $ENVF oluşturuldu: anahtarları sen gir (nano $ENVF)"
fi

echo "== 5/6 systemd kullanıcı servisleri"
mkdir -p "$(dirname "$UNIT")"
install -m 644 tools/wsl/nmemobot-bekci.service "$UNIT"
install -m 644 tools/wsl/nmemobot-gecmis.service "$(dirname "$UNIT")/nmemobot-gecmis.service"
install -m 644 tools/wsl/nmemobot-katalog.service "$(dirname "$UNIT")/nmemobot-katalog.service"
install -m 644 tools/wsl/nmemobot-ui.service "$(dirname "$UNIT")/nmemobot-ui.service"
if [ -d /run/systemd/system ]; then
  systemctl --user daemon-reload
  systemctl --user enable nmemobot-bekci.service >/dev/null
  systemctl --user enable nmemobot-ui.service >/dev/null     # arayüz bot kapalıyken de açık kalsın
  sudo loginctl enable-linger "$USER" || true          # oturum kapansa da servis sürsün
  echo "   -> başlatmak için: systemctl --user start nmemobot-ui && systemctl --user start nmemobot-bekci"
  echo "      (arayüz kendi servisinde: bot durdurulunca panel açık kalır, bot oradan başlatılabilir)"
  echo "   -> geçmiş veri indirme (uzun sürer, kaldığı yerden devam eder): systemctl --user start nmemobot-gecmis"
  echo "   -> katalog kurulumu (indirme bitince): systemctl --user start nmemobot-katalog"
else
  echo "   -> systemd kapalı: /etc/wsl.conf içine [boot] systemd=true ekleyip 'wsl --shutdown' yapılmalı"
fi

echo "== 6/6 kontrol"
./.venv/bin/python -m pytest -q tests -x >/dev/null && echo "   testler: geçti"
./.venv/bin/python -c "from nautilus_trader.model.objects import QUANTITY_MAX; print('   Quantity üst sınırı:', QUANTITY_MAX)"
echo "Bitti. Anahtarlar girildiyse: systemctl --user start nmemobot-bekci"
