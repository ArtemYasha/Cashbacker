# Deploy на зарубежный VPS

Цель: бот работает для пользователей из России без VPN, а сам сервер находится в регионе, где доступны Telegram API и RouterAI API для модели Qwen.

## Рекомендуемый хостинг

Основной вариант: AdminVPS, локация Нидерланды, тариф Promo. Этого достаточно для Telegram polling, SQLite, Tesseract и вызовов RouterAI/Qwen API.

Запасной вариант: Timeweb Cloud, Амстердам или Франкфурт. Использовать, если на IP AdminVPS RouterAI/Qwen API не проходит smoke-test.

Перед переносом в продакшен обязательно проверить с самого VPS:

```bash
curl -s https://ipinfo.io
curl -s "https://api.telegram.org/bot$BOT_TOKEN/getMe"
```

RouterAI/Qwen smoke-test:

```bash
python - <<'PY'
import json
import os
import urllib.request

url = os.getenv("MIMO_BASE_URL", "https://routerai.ru/api/v1").rstrip("/") + "/chat/completions"
payload = {
    "model": os.getenv("MIMO_MODEL", "qwen/qwen3.5-plus-20260420"),
    "messages": [{"role": "user", "content": "Ответь одним словом: ok"}],
    "max_tokens": 16,
    "temperature": 0,
}
request = urllib.request.Request(
    url,
    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ["MIMO_API_KEY"]},
    method="POST",
)
with urllib.request.urlopen(request, timeout=30) as response:
    data = json.loads(response.read().decode("utf-8"))
print(data["choices"][0]["message"]["content"])
PY
```

Если RouterAI отвечает ошибкой доступа или биллинга, сначала проверьте API-ключ, баланс и доступность endpoint с этого VPS.

## Установка

```bash
sudo adduser --system --group --home /opt/cashbacker cashbacker
sudo apt update
sudo apt install -y python3 python3-venv python3-pip tesseract-ocr tesseract-ocr-rus git

sudo mkdir -p /opt/cashbacker
sudo chown cashbacker:cashbacker /opt/cashbacker
```

Загрузить проект в `/opt/cashbacker`, затем:

```bash
cd /opt/cashbacker
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
nano .env
```

Заполнить реальные значения `BOT_TOKEN`, chat id, платежные реквизиты и `MIMO_API_KEY`.

## Проверка

```bash
cd /opt/cashbacker
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m compileall -q main.py config.py handlers services tests
.venv/bin/python scripts/check_ready.py
```

## systemd

```bash
sudo cp docs/cashbacker.service.example /etc/systemd/system/cashbacker.service
sudo systemctl daemon-reload
sudo systemctl enable cashbacker
sudo systemctl start cashbacker
sudo systemctl status cashbacker
```

Логи:

```bash
journalctl -u cashbacker -f
```

## Бэкапы

Бот уже делает ежедневный бэкап SQLite через `services.scheduler`. Перед применением AI-рекомендаций также создается отдельный бэкап базы.

Ручной бэкап:

```bash
cd /opt/cashbacker
.venv/bin/python -c "from services.backups import backup_database; print(backup_database())"
```
