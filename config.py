import logging
import os
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"

ENV_HELP = (
    f"Создайте файл {ENV_FILE} и заполните реальные значения."
)


def _load_dotenv(path: Path = ENV_FILE):
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Не задана обязательная переменная окружения {name}. {ENV_HELP}")
    return value


def _int_env(name: str, default: Optional[int] = None) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        if default is None:
            raise RuntimeError(f"Не задана обязательная переменная окружения {name}. {ENV_HELP}")
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise RuntimeError(f"Переменная окружения {name} должна быть целым числом") from exc


def _int_list_env(name: str, default: list[int]) -> list[int]:
    value = os.getenv(name)
    if not value:
        return default
    try:
        return [int(item.strip()) for item in value.split(",") if item.strip()]
    except ValueError as exc:
        raise RuntimeError(f"Переменная окружения {name} должна быть списком чисел через запятую") from exc


def _payment_details_env() -> dict[str, str]:
    value = os.getenv("PAYMENT_DETAILS", "")
    details = {}
    for item in value.split(";"):
        bank, separator, account = item.partition("=")
        if separator and bank.strip() and account.strip():
            details[bank.strip()] = account.strip()
    return details


_load_dotenv()

# ======= ОБЩИЕ НАСТРОЙКИ =======

TOKEN = _required("BOT_TOKEN")

DEBIT_CARDS_CHAT_ID = _int_env("DEBIT_CARDS_CHAT_ID")
CREDIT_CARDS_CHAT_ID = _int_env("CREDIT_CARDS_CHAT_ID")
ADMIN_POSTS_CHAT_ID = _int_env("ADMIN_POSTS_CHAT_ID")
ADMIN_CHAT_ID = _int_env("ADMIN_CHAT_ID")
ADMIN_PAYMENTS_CHAT_ID = _int_env("ADMIN_PAYMENTS_CHAT_ID", ADMIN_CHAT_ID)
SUPPORT_CHAT_ID = _int_env("SUPPORT_CHAT_ID", ADMIN_CHAT_ID)
ADMIN_USER_IDS = set(_int_list_env("ADMIN_USER_IDS", []))

LOGGING_LEVEL = getattr(logging, os.getenv("LOGGING_LEVEL", "INFO").upper(), logging.INFO)
DB_PATH = os.path.abspath(os.getenv("DB_PATH", "database.sqlite3"))

# ======= ПОДПИСКА =======
SUBSCRIPTION_PRICE = _int_env("SUBSCRIPTION_PRICE", 149)
TRIAL_PERIOD_DAYS = _int_env("TRIAL_PERIOD_DAYS", 30)

# ======= ПЛАТЁЖНЫЕ РЕКВИЗИТЫ =======
PAYMENT_DETAILS = _payment_details_env()
if not PAYMENT_DETAILS:
    raise RuntimeError(f"Не заданы платёжные реквизиты PAYMENT_DETAILS. {ENV_HELP}")

# ======= ДРУГИЕ =======
DATE_FORMAT = "%d.%m.%Y %H:%M"
CURRENCY = "₽"
LOG_FILE = os.getenv("LOG_FILE", "bot.log")
BACKUP_DIR = os.getenv("BACKUP_DIR", "backups")
BACKUP_TIME = os.getenv("BACKUP_TIME", "02:30")
BACKUP_KEEP_DAYS = _int_env("BACKUP_KEEP_DAYS", 14)

# ======= ДЛЯ СПЕЦПРЕДЛОЖЕНИЙ =======
SPECIAL_OFFERS_FILE = os.getenv("SPECIAL_OFFERS_FILE", "data/special_offers.csv")
SYNONYMS_FILE = os.getenv("SYNONYMS_FILE", "data/synonyms.json")

# ======= ДЛЯ УВЕДОМЛЕНИЙ =======
NOTIFICATION_TIME = os.getenv("NOTIFICATION_TIME", "10:00")
OFFERS_UPDATE_TIME = os.getenv("OFFERS_UPDATE_TIME", "03:00")
NOTIFICATION_TIMES = _int_list_env("NOTIFICATION_TIMES", [0, 1, 2, 3])
SUBSCRIPTION_REMINDER_DAYS = _int_list_env("SUBSCRIPTION_REMINDER_DAYS", [3, 1, 0])
NOTIFICATION_CHANNEL_ID = _int_env("NOTIFICATION_CHANNEL_ID", 0)

# ======= РАСПОЗНАВАНИЕ СКРИНШОТОВ КЭШБЭКА =======
OCR_PROVIDER = os.getenv("OCR_PROVIDER", "ai").lower()
TESSERACT_CMD = os.getenv("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
TESSERACT_LANGS = os.getenv("TESSERACT_LANGS", "rus+eng")
TESSERACT_CONFIG = os.getenv("TESSERACT_CONFIG", "--psm 6")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_OCR_MODEL = os.getenv("OPENAI_OCR_MODEL", "gpt-4.1-mini")
OPENAI_OCR_TIMEOUT = _int_env("OPENAI_OCR_TIMEOUT", 45)

# ======= НЕЙРОСЕТЬ ДЛЯ ПОДБОРА КАТЕГОРИЙ =======
AI_PROVIDER = os.getenv("AI_PROVIDER", "mimo").lower()
MIMO_API_KEY = os.getenv("MIMO_API_KEY", "")
MIMO_BASE_URL = os.getenv("MIMO_BASE_URL", "https://routerai.ru/api/v1")
MIMO_MODEL = os.getenv("MIMO_MODEL", "qwen/qwen3.5-plus-20260420")
MIMO_MAX_COMPLETION_TOKENS = _int_env("MIMO_MAX_COMPLETION_TOKENS", 4096)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
GEMINI_CHEAP_MODEL = os.getenv("GEMINI_CHEAP_MODEL", "gemini-3.1-flash-lite")
AI_TIMEOUT = _int_env("AI_TIMEOUT", 60)
AI_MAX_SCREENSHOTS = _int_env("AI_MAX_SCREENSHOTS", 10)
