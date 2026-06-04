from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackContext, ContextTypes

from config import (
    ADMIN_CHAT_ID,
    ADMIN_PAYMENTS_CHAT_ID,
    ADMIN_POSTS_CHAT_ID,
    CREDIT_CARDS_CHAT_ID,
    DB_PATH,
    DEBIT_CARDS_CHAT_ID,
    SUPPORT_CHAT_ID,
)
from services.admin import ADMIN_CHAT_IDS, is_admin_query, is_admin_update, reject_admin_action
from services.db import (
    connect,
    get_card_templates,
    get_admin_posts,
    get_admin_stats,
    get_best_cards_admin,
    get_offers,
    get_payment_requests,
    get_promo_codes,
    get_search_analytics,
    get_support_requests,
)


async def cmd_chat_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    user = update.effective_user
    await update.message.reply_text(
        f"Chat ID: `{chat.id}`\n"
        f"User ID: `{user.id}`",
        parse_mode="Markdown"
    )


async def cmd_admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    await update.message.reply_text(
        _admin_panel_text(),
        reply_markup=_admin_panel_keyboard()
    )


async def cmd_admin_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    await update.message.reply_text(
        _admin_help_text(),
        reply_markup=_admin_panel_keyboard()
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    await update.message.reply_text(_status_text())


async def cmd_search_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    await update.message.reply_text(_search_page()[0])


async def cmd_health(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    await update.message.reply_text(await _health_text(context))


async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    if not query:
        return

    if not is_admin_query(query, ADMIN_CHAT_IDS):
        await reject_admin_action(query)
        return

    await query.answer()
    data = query.data

    if data == "admin_panel":
        await _edit_admin_page(query, _admin_panel_text(), _admin_panel_keyboard())
    elif data == "admin_panel_status":
        await _edit_admin_page(query, _status_text(), _back_keyboard())
    elif data == "admin_panel_payments":
        text, keyboard = _payments_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_support":
        text, keyboard = _support_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_posts":
        text, keyboard = _posts_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_offers":
        text, keyboard = _offers_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_cards":
        text, keyboard = _cards_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_search":
        text, keyboard = _search_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_promos":
        text, keyboard = _promos_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_templates":
        text, keyboard = _templates_page()
        await _edit_admin_page(query, text, keyboard)
    elif data == "admin_panel_health":
        await _edit_admin_page(query, await _health_text(context), _back_keyboard())
    elif data == "admin_panel_help":
        await _edit_admin_page(query, _admin_help_text(), _back_keyboard())


def _admin_panel_text() -> str:
    stats = get_admin_stats()
    return (
        "Админ-панель Кэшбекера\n\n"
        f"Пользователи: {stats['users']}\n"
        f"Активные подписки: {stats['active_subscriptions']}\n"
        f"Открытые оплаты: {stats['open_payments']}\n"
        f"Открытая поддержка: {stats['open_support']}\n"
        f"Спецпредложения: {stats['offers']}\n\n"
        "Выберите раздел кнопками ниже."
    )


def _status_text() -> str:
    stats = get_admin_stats()
    return (
        "Статус бота\n\n"
        f"Пользователи: {stats['users']}\n"
        f"Активные подписки: {stats['active_subscriptions']}\n"
        f"Триал: {stats['trial_users']}\n"
        f"Карты пользователей: {stats['cards']}\n"
        f"Уведомления: {stats['notifications']}\n"
        f"Открытые оплаты: {stats['open_payments']}\n"
        f"Открытая поддержка: {stats['open_support']}\n"
        f"Спецпредложения: {stats['offers']}\n"
        f"Посты дебетовых карт: {stats['debit_posts']}\n"
        f"Посты кредитных карт: {stats['credit_posts']}\n"
        f"Поисковые события: {stats['search_events']}\n"
        f"Промокоды: {stats['promo_codes']}\n"
        f"Рефералы: {stats['referrals']}\n"
        f"Шаблоны карт: {stats['card_templates']}"
    )


def _payments_page():
    rows = get_payment_requests(status=None, limit=10)
    open_rows = [row for row in rows if row[4] in ("pending", "checking")]
    lines = ["Оплаты", ""]
    buttons = []

    if not open_rows:
        lines.append("Открытых заявок нет.")
    else:
        for request_id, user_id, months, price, status, _, created_at, _ in open_rows[:5]:
            lines.append(
                f"#{request_id}: user {user_id}, {months} мес., {price} ₽, {status}, {_short_dt(created_at)}"
            )
            buttons.append([
                InlineKeyboardButton(f"Подтвердить #{request_id}", callback_data=f"approve_payment_{request_id}"),
                InlineKeyboardButton(f"Отклонить #{request_id}", callback_data=f"reject_payment_{request_id}"),
            ])
        lines.append("")
        lines.append("Полный список: /payments all")

    buttons.append([InlineKeyboardButton("Назад", callback_data="admin_panel")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


def _support_page():
    rows = get_support_requests(status=None, limit=10)
    open_rows = [row for row in rows if row[6] in ("open", "answered")]
    lines = ["Поддержка", ""]
    buttons = []

    if not open_rows:
        lines.append("Открытых обращений нет.")
    else:
        for request in open_rows[:7]:
            request_id, user_id, username, full_name, message_text, _, status, _, created_at, _, _ = request
            name = f"@{username}" if username else full_name or str(user_id)
            preview = (message_text or "фото без текста").replace("\n", " ")[:55]
            lines.append(f"#{request_id}: {name}, {status}, {_short_dt(created_at)}")
            lines.append(f"  {preview}")
            buttons.append([InlineKeyboardButton(f"Закрыть #{request_id}", callback_data=f"support_close_{request_id}")])
        lines.append("")
        lines.append("Ответить: /reply номер текст")

    buttons.append([InlineKeyboardButton("Назад", callback_data="admin_panel")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


def _posts_page():
    rows = get_admin_posts(limit=10)
    lines = ["Рассылки", ""]
    buttons = []

    if not rows:
        lines.append("Сохранённых рассылок пока нет.")
    else:
        for post_id, text, photo_id, created_at in rows:
            preview = (text or "фото без подписи").replace("\n", " ")[:65]
            media = " + фото" if photo_id else ""
            lines.append(f"#{post_id}{media}: {preview}")
            buttons.append([InlineKeyboardButton(f"Удалить #{post_id}", callback_data=f"admin_post_confirm_delete_{post_id}")])

    buttons.append([InlineKeyboardButton("Назад", callback_data="admin_panel")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


def _offers_page():
    rows = get_offers(only_active=False, limit=10)
    lines = ["Спецпредложения", ""]
    buttons = []

    if not rows:
        lines.append("Спецпредложений пока нет.")
    else:
        for offer_id, bank, card_name, category, percent, valid_until, description, _ in rows:
            lines.append(f"#{offer_id}: {bank} / {card_name} / {category} / {percent}% до {valid_until}")
            preview = (description or "").replace("\n", " ")[:65]
            if preview:
                lines.append(f"  {preview}")
            buttons.append([InlineKeyboardButton(f"Удалить #{offer_id}", callback_data=f"admin_offer_delete_{offer_id}")])

    buttons.append([InlineKeyboardButton("Назад", callback_data="admin_panel")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


def _cards_page():
    lines = ["Посты карт", ""]
    buttons = []

    for card_type, title in (("debit", "Дебетовые"), ("credit", "Кредитные")):
        rows = get_best_cards_admin(card_type, limit=5)
        lines.append(f"{title}:")
        if not rows:
            lines.append("  пока нет")
            continue

        for local_id, text, photo_id, _ in rows:
            preview = (text or "фото без подписи").replace("\n", " ")[:60]
            media = " + фото" if photo_id else ""
            lines.append(f"  #{local_id}{media}: {preview}")
            buttons.append([
                InlineKeyboardButton(
                    f"Удалить #{local_id} ({card_type})",
                    callback_data=f"admin_card_confirm_delete_{card_type}_{local_id}"
                )
            ])
        lines.append("")

    buttons.append([InlineKeyboardButton("Назад", callback_data="admin_panel")])
    return "\n".join(lines).strip(), InlineKeyboardMarkup(buttons)


def _search_page():
    analytics = get_search_analytics(limit=10)
    lines = ["Поиск пользователей", ""]

    top_queries = analytics["top_queries"]
    top_misses = analytics["top_misses"]
    if not top_queries:
        lines.append("Поисковых событий пока нет.")
    else:
        lines.append("Частые запросы:")
        for query_key, total, misses in top_queries:
            miss_text = f", промахов {misses}" if misses else ""
            lines.append(f"• {query_key}: {total}{miss_text}")

    lines.append("")
    if top_misses:
        lines.append("Где пользователи не нашли кэшбэк:")
        for query_key, total in top_misses:
            lines.append(f"• {query_key}: {total}")
    else:
        lines.append("Промахов пока нет.")

    return "\n".join(lines), _back_keyboard()


def _promos_page():
    rows = get_promo_codes(limit=10)
    lines = ["Промокоды", ""]
    if not rows:
        lines.append("Промокодов пока нет. Создать: /addpromo CODE DAYS [LIMIT]")
    else:
        for code, days, max_uses, used_count, is_active, created_at in rows:
            limit = "без лимита" if max_uses is None else f"{used_count}/{max_uses}"
            status = "активен" if is_active else "выключен"
            lines.append(f"• {code}: +{days} дн., {limit}, {status}, {_short_dt(created_at)}")
        lines.append("")
        lines.append("Создать новый: /addpromo CODE DAYS [LIMIT]")

    return "\n".join(lines), _back_keyboard()


def _templates_page():
    rows = get_card_templates(limit=12)
    lines = ["Шаблоны карт", ""]
    if not rows:
        lines.append("Шаблонов пока нет.")
    else:
        for template_id, bank, card_name, day, categories_text, _ in rows:
            lines.append(f"#{template_id}: {bank} / {card_name}, сброс {day}-го")
            first_lines = [line.strip() for line in (categories_text or "").splitlines() if line.strip()]
            if first_lines:
                lines.append("  " + "; ".join(first_lines[:3]))
        lines.append("")
        lines.append("Добавить: /addtemplate банк | карта | день | категории")

    return "\n".join(lines), _back_keyboard()


async def _health_text(context: ContextTypes.DEFAULT_TYPE) -> str:
    lines = ["Health-check", ""]

    try:
        conn = connect()
        try:
            db_status = conn.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            conn.close()
        lines.append(f"✅ База: {db_status} ({DB_PATH})")
    except Exception as exc:
        lines.append(f"❌ База: {exc}")

    try:
        bot_info = await context.bot.get_me()
        lines.append(f"✅ Telegram API: @{bot_info.username}")
    except Exception as exc:
        lines.append(f"❌ Telegram API: {exc}")

    try:
        from services.scheduler import scheduler

        state = "запущен" if scheduler.running else "остановлен"
        jobs = len(scheduler.get_jobs()) if scheduler.running else 0
        lines.append(f"✅ Планировщик: {state}, задач {jobs}")
    except Exception as exc:
        lines.append(f"❌ Планировщик: {exc}")

    chat_rows = [
        ("ADMIN_CHAT_ID", ADMIN_CHAT_ID),
        ("ADMIN_PAYMENTS_CHAT_ID", ADMIN_PAYMENTS_CHAT_ID),
        ("SUPPORT_CHAT_ID", SUPPORT_CHAT_ID),
        ("ADMIN_POSTS_CHAT_ID", ADMIN_POSTS_CHAT_ID),
        ("DEBIT_CARDS_CHAT_ID", DEBIT_CARDS_CHAT_ID),
        ("CREDIT_CARDS_CHAT_ID", CREDIT_CARDS_CHAT_ID),
    ]
    lines.append("")
    lines.append("Служебные чаты:")
    for name, value in chat_rows:
        mark = "✅" if value else "❌"
        lines.append(f"{mark} {name}: {value}")

    return "\n".join(lines)


def _admin_help_text() -> str:
    return (
        "Админка Кэшбекера\n\n"
        "Чаты:\n"
        f"• Оплаты: {ADMIN_PAYMENTS_CHAT_ID}\n"
        f"• Поддержка: {SUPPORT_CHAT_ID}\n"
        f"• Рассылки/офферы: {ADMIN_POSTS_CHAT_ID}\n"
        f"• Дебетовые карты: {DEBIT_CARDS_CHAT_ID}\n"
        f"• Кредитные карты: {CREDIT_CARDS_CHAT_ID}\n"
        f"• Общий админ-чат для команд: {ADMIN_CHAT_ID}\n\n"
        "Главное:\n"
        "/admin — открыть панель с кнопками\n"
        "/status — статистика\n"
        "/health — техническая проверка бота\n"
        "/searchstats — аналитика поиска\n"
        "/payments [pending|checking|approved|rejected|all] — заявки оплат\n"
        "/support [open|answered|closed|all] — обращения поддержки\n"
        "/reply request_id текст — ответить пользователю\n"
        "/closesupport request_id — закрыть обращение\n"
        "/posts — последние рассылки\n"
        "/delpost id — удалить рассылку у пользователей\n"
        "/addpromo CODE DAYS [LIMIT] — создать промокод\n"
        "/promos — список промокодов\n"
        "/addtemplate банк | карта | день | категории — добавить шаблон карты\n"
        "/templates — показать шаблоны пользователю или админу\n"
        "/addoffer банк | карта | категория | процент | YYYY-MM-DD | описание | ссылка\n"
        "/offerlist — список спецпредложений\n"
        "/deloffer id — удалить спецпредложение\n"
        "/cards — список постов карт\n"
        "/delcard debit id или /delcard credit id — удалить пост карты из общего админ-чата\n\n"
        "Новые рассылки и посты карт публикуйте в профильные чаты. "
        "Рассылка сначала станет черновиком с кнопками отправки и отмены. "
        "Общий админ-чат нужен для команд и контроля."
    )


def _admin_panel_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Статус", callback_data="admin_panel_status"),
            InlineKeyboardButton("Оплаты", callback_data="admin_panel_payments"),
        ],
        [
            InlineKeyboardButton("Поддержка", callback_data="admin_panel_support"),
            InlineKeyboardButton("Рассылки", callback_data="admin_panel_posts"),
        ],
        [
            InlineKeyboardButton("Офферы", callback_data="admin_panel_offers"),
            InlineKeyboardButton("Карты", callback_data="admin_panel_cards"),
        ],
        [
            InlineKeyboardButton("Поиск", callback_data="admin_panel_search"),
            InlineKeyboardButton("Промо", callback_data="admin_panel_promos"),
        ],
        [
            InlineKeyboardButton("Шаблоны", callback_data="admin_panel_templates"),
            InlineKeyboardButton("Health", callback_data="admin_panel_health"),
        ],
        [InlineKeyboardButton("Команды", callback_data="admin_panel_help")],
    ])


def _back_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("Назад", callback_data="admin_panel")]])


async def _edit_admin_page(query, text: str, reply_markup: InlineKeyboardMarkup):
    await query.message.edit_text(text, reply_markup=reply_markup)


def _short_dt(value: str) -> str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value).strftime("%d.%m %H:%M")
    except ValueError:
        return value[:16]
