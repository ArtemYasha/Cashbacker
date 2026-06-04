# Cashbacker

Telegram-бот для учета банковских карт, категорий кэшбэка и быстрого выбора самой выгодной карты для конкретной покупки.

## Возможности

- Добавление, просмотр, редактирование и удаление карт.
- Хранение категорий кэшбэка и процентов по каждой карте.
- Импорт категорий из текста или скриншота банковского приложения.
- Выбор выгодных категорий по нескольким скриншотам через RouterAI/Qwen с ручной привязкой скриншота к карте.
- Поиск лучшей карты по категории, магазину, синониму или похожему запросу.
- Подсказки по реальным категориям пользователя.
- Экран ближайших сбросов кэшбэка.
- Напоминания о сбросе категорий и окончании подписки.
- Подписка с пробным периодом и ручной проверкой оплаты.
- Отдельные админ-чаты для оплат, поддержки, рассылок и постов карт.
- Поддержка пользователей с историей обращений и статусами.
- Админские рассылки всем пользователям.
- Структурированные спецпредложения.
- Подборки дебетовых и кредитных карт.
- Ежедневные бэкапы SQLite-базы.
- Команда удаления пользовательских данных `/delete_me`.

## Быстрый старт

1. Установите Python 3.9+.

2. Установите зависимости:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   Если виртуального окружения нет:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Проверьте готовность проекта:

   ```powershell
   .\scripts\run_checks.cmd
   ```

4. Запустите бота:

   ```powershell
   .\scripts\start_bot.cmd
   ```

## Конфигурация

Основные переменные `.env`:

- `BOT_TOKEN` — токен Telegram-бота.
- `DB_PATH` — путь к SQLite-базе, по умолчанию `database.sqlite3`.
- `LOG_FILE` — файл логов.
- `SUBSCRIPTION_PRICE` — цена подписки за месяц.
- `TRIAL_PERIOD_DAYS` — длительность пробного периода.
- `PAYMENT_DETAILS` — платежные реквизиты в формате `Банк=номер;Банк=номер`.

Админские чаты:

- `ADMIN_PAYMENTS_CHAT_ID` — проверка оплат.
- `SUPPORT_CHAT_ID` — обращения пользователей.
- `ADMIN_POSTS_CHAT_ID` — рассылки и спецпредложения.
- `DEBIT_CARDS_CHAT_ID` — посты дебетовых карт.
- `CREDIT_CARDS_CHAT_ID` — посты кредитных карт.
- `ADMIN_CHAT_ID` — fallback для старой конфигурации.
- `ADMIN_USER_IDS` — Telegram ID администраторов через запятую.

Расписание:

- `NOTIFICATION_TIME` — ежедневная проверка уведомлений, формат `HH:MM`.
- `NOTIFICATION_TIMES` — варианты напоминаний о сбросе, например `0,1,2,3`.
- `SUBSCRIPTION_REMINDER_DAYS` — напоминания о конце подписки, например `3,1,0`.
- `BACKUP_TIME` — время ежедневного бэкапа.
- `BACKUP_KEEP_DAYS` — сколько дней хранить старые бэкапы.

Распознавание скриншотов:

- `OCR_PROVIDER` — режим распознавания: `local` для бесплатного локального Tesseract OCR, `openai` для платного OpenAI, `auto` для локального OCR с fallback.
- `TESSERACT_CMD` — путь к `tesseract.exe`.
- `TESSERACT_LANGS` — языки OCR, по умолчанию `rus+eng`.
- `TESSERACT_CONFIG` — параметры Tesseract, по умолчанию `--psm 6`.
- `OPENAI_API_KEY`, `OPENAI_OCR_MODEL`, `OPENAI_OCR_TIMEOUT` — необязательный платный fallback, если когда-нибудь понадобится более умное распознавание.

AI-подбор выгодных категорий:

- `AI_PROVIDER=mimo` — основной режим для кнопки «🧠 Выбрать выгодные категории».
- `MIMO_API_KEY` — ключ RouterAI.
- `MIMO_BASE_URL` — по умолчанию `https://routerai.ru/api/v1`.
- `MIMO_MODEL` — по умолчанию `qwen/qwen3.5-plus-20260420`.
- `AI_MAX_SCREENSHOTS` — максимум скриншотов за один анализ.

## Структура

- `main.py` — точка входа, регистрация команд и обработчиков.
- `config.py` — загрузка `.env` и общих настроек.
- `handlers/` — пользовательские и админские сценарии Telegram.
- `services/db.py` — SQLite, миграции и запросы.
- `services/admin.py` — проверка админских прав.
- `services/ui.py` — общие клавиатуры и форматирование сообщений.
- `services/dates.py` — расчет дат сброса кэшбэка.
- `services/scheduler.py` — напоминания и плановые задачи.
- `services/backups.py` — резервное копирование базы.
- `services/formatting.py` — безопасное Markdown-форматирование.
- `services/synonyms.py` — словарь, нормализация и fuzzy-поиск категорий.
- `services/category_import.py` — распознавание и импорт категорий кэшбэка.
- `data/synonyms.json` — локальный словарь категорий и синонимов.
- `docs/ADMIN_GUIDE.md` — инструкция по админке.
- `scripts/check_ready.py` — проверка готовности конфигурации, Telegram-чатов и базы.
- `scripts/run_checks.ps1` — полный локальный прогон проверок.
- `scripts/run_checks.cmd` — тот же прогон без PowerShell Execution Policy.
- `scripts/start_bot.ps1` — запуск бота.
- `scripts/start_bot.cmd` — запуск бота без PowerShell Execution Policy.
- `tests/` — unit-тесты ключевой логики.

## Пользовательские команды

- `/start`, `/menu` — главное меню.
- `/help` — краткая справка.
- `/cancel` — отменить текущий сценарий.
- `/choose_card` — выбрать карту для оплаты.
- `/category_plan` — выбрать выгодные категории по скриншотам.
- `/find категория` — найти лучшую карту по тексту.
- `/upcoming` — ближайшие сбросы кэшбэка.
- `/offers [категория]` — активные спецпредложения.
- `/notifications` — настройка уведомлений.
- `/about` — помощь и поддержка.
- `/delete_me` — удалить свои данные.

## Админские команды

Смотрите полную инструкцию в [docs/ADMIN_GUIDE.md](docs/ADMIN_GUIDE.md).

Коротко:

- `/chatid` — показать ID текущего чата и ваш user ID.
- `/adminhelp` — помощь по админке.
- `/status` — статистика бота.
- `/payments [pending|checking|approved|rejected|all]` — заявки оплат.
- `/support [open|answered|closed|all]` — обращения поддержки.
- `/reply request_id текст` — ответить пользователю.
- `/closesupport request_id` — закрыть обращение.
- `/posts`, `/delpost id` — рассылки.
- `/addoffer ...`, `/offerlist`, `/deloffer id` — спецпредложения.
- `/cards`, `/delcard id` — посты дебетовых/кредитных карт.

## Проверка

Тесты:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Синтаксис:

```powershell
.\.venv\Scripts\python.exe -m compileall -q main.py config.py handlers services tests
```

Импорт приложения:

```powershell
.\.venv\Scripts\python.exe -c "import main; print('main import ok')"
```

Полная проверка перед релизом:

```powershell
.\scripts\run_checks.cmd
```

Только проверка конфигурации и Telegram-чатов:

```powershell
.\.venv\Scripts\python.exe scripts\check_ready.py
```

## Что не хранить в репозитории

Не коммитьте:

- `.env`;
- `bot.log`;
- `database.sqlite3`;
- `database.db`;
- `backups/`;
- `.venv/`;
- `__pycache__/`;
- `.idea/`.

## Лицензия

Проект распространяется по лицензии MIT. См. [LICENSE](LICENSE).
