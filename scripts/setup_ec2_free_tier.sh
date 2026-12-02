#!/usr/bin/env bash
# ==============================================================================
# Ordinal Legacy Bet Arena — 100% AWS Free-Tier EC2 Setup Script ($0.00/mo)
# Run on Ubuntu 24.04 LTS (t2.micro / t3.micro)
# ==============================================================================
set -e

echo "1. Updating system & installing Python, Git, and Caddy (free HTTPS)..."
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip git debian-keyring debian-archive-keyring apt-transport-https curl

# Install Caddy for automatic free Let's Encrypt HTTPS (replaces $16/mo ALB)
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt-get update -y
sudo apt-get install -y caddy

echo "2. Cloning repository..."
cd /home/ubuntu
if [ ! -d "ordinal-legacy-event-bot" ]; then
    git clone https://github.com/GamesDev-tg/ordinal-legacy-event-bot.git
fi
cd ordinal-legacy-event-bot

echo "3. Creating Python virtualenv & installing dependencies..."
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

echo "4. Creating systemd service so bot stays online 24/7..."
sudo tee /etc/systemd/system/ordinal-bot.service > /dev/null <<'EOF'
[Unit]
Description=Ordinal Legacy Bet Arena FastAPI & Telegram Bot
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/ordinal-legacy-event-bot
EnvironmentFile=/home/ubuntu/ordinal-legacy-event-bot/.env
ExecStart=/home/ubuntu/ordinal-legacy-event-bot/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable ordinal-bot
echo "Setup complete! Next:"
echo "  1) Create /home/ubuntu/ordinal-legacy-event-bot/.env with BOT_TOKEN, DATABASE_URL, ADMIN_TELEGRAM_IDS"
echo "  2) Configure /etc/caddy/Caddyfile with your domain (or sslip.io) -> reverse_proxy 127.0.0.1:8000"
echo "  3) Run: sudo systemctl start ordinal-bot && sudo systemctl restart caddy"
