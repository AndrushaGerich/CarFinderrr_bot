#!/usr/bin/env bash
# Установка бота на VPS (Ubuntu 22.04/24.04 или Debian 12). Запуск от root:
#   curl -fsSL https://raw.githubusercontent.com/AndrushaGerich/CarFinderrr_bot/main/deploy/install.sh | bash
# Повторный запуск безопасен: обновит код и перезапустит бота, настройки сохранятся.
set -euo pipefail

REPO="https://github.com/AndrushaGerich/CarFinderrr_bot.git"
APP=/opt/carbot
DATA=/var/lib/carbot
ENV=/etc/carbot.env

say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
ask() { local v; read -r -p "$1" v </dev/tty; printf '%s' "$v"; }

[ "$(id -u)" -eq 0 ] || { echo "Запустите от root (или через sudo)"; exit 1; }

export DEBIAN_FRONTEND=noninteractive
if command -v git >/dev/null && command -v curl >/dev/null && python3 -c "import venv, ensurepip" 2>/dev/null; then
  say "Python и git уже установлены"
else
  say "Устанавливаю Python и git"
  # сбой зеркала Ubuntu («Mirror sync in progress») не должен останавливать установку
  apt-get update -qq || echo "Предупреждение: не все списки пакетов обновились, продолжаю"
  apt-get install -y -qq python3 python3-venv git curl ca-certificates >/dev/null
fi

say "Скачиваю бота"
id carbot >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin carbot
if [ -d "$APP/.git" ]; then
  git -C "$APP" fetch -q origin main && git -C "$APP" reset -q --hard origin/main
else
  git clone -q --depth 1 "$REPO" "$APP"
fi
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

mkdir -p "$DATA"
if [ ! -f "$DATA/seen.json" ] && [ -f "$APP/state/seen.json" ]; then
  cp "$APP/state/seen.json" "$DATA/seen.json"      # чтобы не прислать заново уже отправленное
fi
chown -R carbot:carbot "$DATA"

if [ ! -f "$ENV" ]; then
  say "Настройка Telegram"
  echo "Токен бота: в @BotFather → /mybots → ваш бот → API Token"
  TOKEN=$(ask "Вставьте токен: ")
  TOKEN=$(printf '%s' "$TOKEN" | tr -d '[:space:]')
  ME=$(curl -sS "https://api.telegram.org/bot$TOKEN/getMe" || true)
  case "$ME" in *'"ok":true'*) ;; *) echo "Токен не подошёл: $ME"; exit 1;; esac
  echo "Токен верный. Теперь отправьте своему боту в Telegram любое сообщение (например «привет»)."
  CHAT=""
  for i in $(seq 1 40); do
    UPD=$(curl -fsS "https://api.telegram.org/bot$TOKEN/getUpdates" || true)
    CHAT=$(printf '%s' "$UPD" | python3 -c 'import json,sys
d=json.load(sys.stdin)
ids=[u["message"]["chat"]["id"] for u in d.get("result",[]) if "message" in u]
print(ids[-1] if ids else "")' 2>/dev/null || true)
    [ -n "$CHAT" ] && break
    sleep 3
  done
  if [ -z "$CHAT" ]; then
    echo "Не дождался сообщения. Узнать chat_id можно у @userinfobot (число «Id»)."
    CHAT=$(ask "Введите chat_id: ")
  fi
  echo "chat_id = $CHAT"
  umask 077
  cat > "$ENV" <<CONF
TELEGRAM_BOT_TOKEN=$TOKEN
TELEGRAM_CHAT_ID=$CHAT
STATE_PATH=$DATA/seen.json
CHECK_INTERVAL=300
MAX_PER_RUN=40
MIN_PRICE_DROP=200
# REDIRECT_URL=https://<логин>.github.io/<репозиторий>/go.html
CONF
  chmod 600 "$ENV"
fi

say "Включаю службу"
cat > /etc/systemd/system/carbot.service <<UNIT
[Unit]
Description=CarFinder bot (999.md -> Telegram)
After=network-online.target
Wants=network-online.target

[Service]
User=carbot
WorkingDirectory=$APP
EnvironmentFile=$ENV
ExecStart=$APP/.venv/bin/python -m bot.daemon
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable -q carbot
systemctl restart carbot
sleep 15
systemctl --no-pager --lines=8 status carbot || true

say "Готово! В Telegram должно прийти «🖥 Бот запущен на сервере»."
echo "Посмотреть журнал:   journalctl -u carbot -f"
echo "Обновить бота:       повторно выполнить эту же команду установки"
echo "Остановить:          systemctl stop carbot"
