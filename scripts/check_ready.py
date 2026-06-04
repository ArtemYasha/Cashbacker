import json
import os
import shutil
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"

REQUIRED_KEYS = [
    "BOT_TOKEN",
    "DEBIT_CARDS_CHAT_ID",
    "CREDIT_CARDS_CHAT_ID",
    "ADMIN_POSTS_CHAT_ID",
    "ADMIN_CHAT_ID",
    "ADMIN_PAYMENTS_CHAT_ID",
    "SUPPORT_CHAT_ID",
    "ADMIN_USER_IDS",
    "DB_PATH",
    "PAYMENT_DETAILS",
]

INT_KEYS = [
    "DEBIT_CARDS_CHAT_ID",
    "CREDIT_CARDS_CHAT_ID",
    "ADMIN_POSTS_CHAT_ID",
    "ADMIN_CHAT_ID",
    "ADMIN_PAYMENTS_CHAT_ID",
    "SUPPORT_CHAT_ID",
    "SUBSCRIPTION_PRICE",
    "TRIAL_PERIOD_DAYS",
    "BACKUP_KEEP_DAYS",
    "OPENAI_OCR_TIMEOUT",
    "AI_TIMEOUT",
    "AI_MAX_SCREENSHOTS",
    "MIMO_MAX_COMPLETION_TOKENS",
    "NOTIFICATION_CHANNEL_ID",
]

CHAT_KEYS = [
    "ADMIN_CHAT_ID",
    "ADMIN_PAYMENTS_CHAT_ID",
    "SUPPORT_CHAT_ID",
    "ADMIN_POSTS_CHAT_ID",
    "DEBIT_CARDS_CHAT_ID",
    "CREDIT_CARDS_CHAT_ID",
]


def main() -> int:
    report = ReadyReport()
    env = load_env()

    if not ENV_PATH.exists():
        report.error(f"Не найден файл {ENV_PATH}")
        report.print()
        return 1

    validate_env(env, report)
    validate_database(env, report)
    validate_telegram(env, report)
    validate_ocr(env, report)
    validate_ai(env, report)

    if env.get("SUPPORT_CHAT_ID") and env.get("SUPPORT_CHAT_ID") == env.get("ADMIN_PAYMENTS_CHAT_ID"):
        report.warn("SUPPORT_CHAT_ID совпадает с ADMIN_PAYMENTS_CHAT_ID. Для релиза лучше создать отдельный чат поддержки.")

    report.print()
    return 1 if report.errors else 0


class ReadyReport:
    def __init__(self):
        self.ok = []
        self.warnings = []
        self.errors = []

    def success(self, message: str):
        self.ok.append(message)

    def warn(self, message: str):
        self.warnings.append(message)

    def error(self, message: str):
        self.errors.append(message)

    def print(self):
        print("Cashbacker readiness check")
        print("")
        for message in self.ok:
            print(f"[OK] {message}")
        for message in self.warnings:
            print(f"[WARN] {message}")
        for message in self.errors:
            print(f"[ERROR] {message}")
        print("")
        if self.errors:
            print(f"Итог: есть критичные ошибки ({len(self.errors)}).")
        elif self.warnings:
            print(f"Итог: можно запускать, но есть предупреждения ({len(self.warnings)}).")
        else:
            print("Итог: проект готов к запуску.")


def load_env() -> dict[str, str]:
    env = {}
    if not ENV_PATH.exists():
        return env

    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def validate_env(env: dict[str, str], report: ReadyReport):
    missing = [key for key in REQUIRED_KEYS if not env.get(key)]
    if missing:
        report.error("Не заполнены обязательные переменные: " + ", ".join(missing))
    else:
        report.success(".env заполнен обязательными переменными.")

    placeholders = [
        key
        for key, value in env.items()
        if value.lower() in {"replace_me", "changeme", "todo", "none", "null"} or "replace_me" in value.lower()
    ]
    if placeholders:
        report.error("В .env остались заглушки: " + ", ".join(placeholders))

    for key in INT_KEYS:
        value = env.get(key)
        if value in (None, ""):
            continue
        try:
            int(value)
        except ValueError:
            report.error(f"{key} должен быть целым числом.")

    admin_ids = [item.strip() for item in env.get("ADMIN_USER_IDS", "").split(",") if item.strip()]
    if not admin_ids:
        report.error("ADMIN_USER_IDS пустой: админские команды не будут доступны.")
    elif not all(item.lstrip("-").isdigit() for item in admin_ids):
        report.error("ADMIN_USER_IDS должен быть списком чисел через запятую.")
    else:
        report.success(f"ADMIN_USER_IDS заполнен: {len(admin_ids)} админ(а).")

    payment_details = parse_payment_details(env.get("PAYMENT_DETAILS", ""))
    if payment_details:
        report.success(f"PAYMENT_DETAILS заполнен: {len(payment_details)} способ(а) оплаты.")
    else:
        report.error("PAYMENT_DETAILS пустой или задан в неверном формате.")


def validate_database(env: dict[str, str], report: ReadyReport):
    db_path = Path(env.get("DB_PATH", "database.sqlite3"))
    if not db_path.is_absolute():
        db_path = ROOT / db_path

    if not db_path.exists():
        report.warn(f"База {db_path.name} еще не создана. Она появится при первом запуске.")
        return

    try:
        conn = sqlite3.connect(db_path)
        try:
            quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
            if quick_check == "ok":
                report.success("SQLite quick_check прошел.")
            else:
                report.error(f"SQLite quick_check вернул: {quick_check}")

            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            expected = {
                "users",
                "cards",
                "categories",
                "notifications",
                "payment_requests",
                "support_requests",
                "user_events",
                "search_events",
                "promo_codes",
                "referrals",
                "card_templates",
            }
            missing = sorted(expected - tables)
            if missing:
                report.error("В базе не хватает таблиц: " + ", ".join(missing))
            else:
                report.success("Основные таблицы базы на месте.")
        finally:
            conn.close()
    except sqlite3.Error as exc:
        report.error(f"Не удалось проверить SQLite: {exc}")


def validate_telegram(env: dict[str, str], report: ReadyReport):
    token = env.get("BOT_TOKEN")
    if not token:
        return

    me = telegram_api(token, "getMe")
    if not me or not me.get("ok"):
        report.error("BOT_TOKEN не прошел проверку Telegram getMe.")
        return

    bot_username = me.get("result", {}).get("username") or "unknown"
    report.success(f"Telegram bot API доступен, бот: @{bot_username}.")

    for key in CHAT_KEYS:
        chat_id = env.get(key)
        if not chat_id or chat_id == "0":
            report.warn(f"{key} не задан.")
            continue

        chat = telegram_api(token, "getChat", chat_id=chat_id)
        if chat and chat.get("ok"):
            chat_type = chat.get("result", {}).get("type", "unknown")
            report.success(f"{key}: чат доступен ({chat_type}).")
        else:
            description = (chat or {}).get("description") or "нет ответа"
            migrate_to = (chat or {}).get("parameters", {}).get("migrate_to_chat_id")
            if migrate_to:
                report.error(f"{key}: чат мигрировал в supergroup. Замените значение на {migrate_to}.")
                continue
            report.error(f"{key}: Telegram не видит чат ({description}).")


def validate_ocr(env: dict[str, str], report: ReadyReport):
    provider = env.get("OCR_PROVIDER", "ai").lower()
    if provider in {"ai", "mimo", "qwen", "routerai", "xiaomi", "xiaomi-mimo"}:
        ai_provider = env.get("AI_PROVIDER", "mimo").lower()
        if ai_provider in {"mimo", "xiaomi", "mimo-v2", "qwen", "routerai"} and env.get("MIMO_API_KEY"):
            report.success("AI-распознавание скриншотов готово: используется RouterAI/Qwen вместо Tesseract.")
            return
        if ai_provider == "gemini" and (env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY")):
            report.success("AI-распознавание скриншотов готово: используется Gemini вместо Tesseract.")
            return
        report.warn("OCR_PROVIDER=ai, но ключ AI не задан. Распознавание скриншотов будет недоступно.")
        return

    if provider in {"local", "tesseract", "auto"}:
        tesseract_ok = validate_tesseract(env, report)
        if tesseract_ok:
            report.success("Бесплатное локальное OCR распознавание готово.")
            return
        if provider in {"local", "tesseract"}:
            return

    if provider in {"openai", "auto"}:
        if env.get("OPENAI_API_KEY"):
            report.success("OpenAI OCR настроен как дополнительный режим.")
        else:
            report.warn("OPENAI_API_KEY не задан. Это нормально для бесплатного локального OCR.")
        return

    report.error(f"Неизвестный OCR_PROVIDER={provider}. Используйте ai, local, auto или openai.")


def validate_ai(env: dict[str, str], report: ReadyReport):
    provider = env.get("AI_PROVIDER", "mimo").lower()
    if provider in {"", "none", "off"}:
        report.warn("AI_PROVIDER отключен: подбор категорий по скриншотам работать не будет.")
        return

    if provider in {"mimo", "xiaomi", "mimo-v2", "qwen", "routerai"}:
        if not env.get("MIMO_API_KEY"):
            report.warn("MIMO_API_KEY не задан: новая функция подбора категорий пока будет недоступна.")
            return

        model = env.get("MIMO_MODEL", "qwen/qwen3.5-plus-20260420")
        base_url = env.get("MIMO_BASE_URL", "https://routerai.ru/api/v1")
        report.success(f"RouterAI настроен для подбора категорий, модель: {model}, endpoint: {base_url}.")
        return

    if provider == "gemini":
        if not (env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY")):
            report.warn("GEMINI_API_KEY/GOOGLE_API_KEY не задан: новая функция подбора категорий пока будет недоступна.")
            return

        try:
            import google.genai  # noqa: F401
        except ImportError:
            report.error("Не установлена зависимость google-genai для Gemini API.")
            return

        model = env.get("GEMINI_MODEL", "gemini-3.5-flash")
        report.success(f"Gemini API настроен для подбора категорий, модель: {model}.")
        return

    report.error(f"Неизвестный AI_PROVIDER={provider}. Для подбора категорий используйте mimo или gemini.")


def validate_tesseract(env: dict[str, str], report: ReadyReport) -> bool:
    try:
        import PIL  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError as exc:
        report.error(f"Не хватает Python-зависимости для OCR: {exc.name}")
        return False

    command = env.get("TESSERACT_CMD") or "tesseract"
    executable = command if Path(command).exists() else shutil.which(command)
    if not executable:
        report.error("Tesseract OCR не найден. Проверьте TESSERACT_CMD.")
        return False

    try:
        result = subprocess.run(
            [executable, "--list-langs"],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        report.error(f"Не удалось проверить языки Tesseract OCR: {exc}")
        return False

    available = set(result.stdout.split())
    langs = [item.strip() for item in env.get("TESSERACT_LANGS", "rus+eng").split("+") if item.strip()]
    missing = [lang for lang in langs if lang not in available]
    if missing:
        report.error("В Tesseract нет языков: " + ", ".join(missing))
        return False

    return True


def telegram_api(token: str, method: str, **params):
    url = f"https://api.telegram.org/bot{token}/{method}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            return None
    except Exception:
        return None


def parse_payment_details(value: str):
    details = {}
    for item in value.split(";"):
        bank, separator, account = item.partition("=")
        if separator and bank.strip() and account.strip():
            details[bank.strip()] = account.strip()
    return details


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
