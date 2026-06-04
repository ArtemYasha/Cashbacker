import logging
import re

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationHandlerStop, CallbackContext, ContextTypes

from config import SUPPORT_CHAT_ID
from services.admin import is_admin_command_query, is_admin_command_update, is_admin_update, reject_admin_action
from services.db import (
    add_user,
    create_support_request,
    get_support_request,
    get_support_request_by_admin_message,
    get_support_requests,
    set_support_admin_message_id,
    set_support_request_status,
)
from services.formatting import md
from services.ui import hide_main_menu

logger = logging.getLogger(__name__)

SUPPORT_RE = re.compile(r"#support_request_(\d+)")
SUPPORT_REPLY_COMMAND_RE = re.compile(r"^/reply(?:@\w+)?\s+(\d+)\s+(.+)$", re.DOTALL)


def _help_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📌 Выбор карты", callback_data="about_search")],
        [InlineKeyboardButton("💳 Карты и категории", callback_data="about_cards")],
        [InlineKeyboardButton("🔔 Уведомления и сбросы", callback_data="about_notifications")],
        [InlineKeyboardButton("🎁 Предложения и подписка", callback_data="about_special_offers")],
        [InlineKeyboardButton("💬 Написать в поддержку", callback_data="support_start")],
        [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")],
    ])


def _back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Написать в поддержку", callback_data="support_start")],
        [InlineKeyboardButton("ℹ️ Помощь", callback_data="about")],
        [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")],
    ])


async def _send_or_edit(update: Update, text: str, reply_markup=None):
    if update.callback_query:
        await update.callback_query.message.edit_text(text, parse_mode="Markdown", reply_markup=reply_markup)
    else:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=reply_markup)


async def handle_about(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await hide_main_menu(update, context)

    text = (
        "ℹ️ *Помощь и поддержка*\n\n"
        "Кэшбекер помогает быстро понять, какой картой выгоднее платить прямо сейчас.\n\n"
        "Что умеет бот:\n"
        "• подбирает лучшую карту по категории, магазину или похожему запросу;\n"
        "• выбирает выгодные категории по нескольким банковским скриншотам;\n"
        "• понимает частые синонимы и опечатки;\n"
        "• показывает ваши карты, категории и проценты кэшбэка;\n"
        "• помогает обновлять категории после ежемесячного сброса вручную, текстом или по скриншоту;\n"
        "• напоминает о ближайшем сбросе категорий и окончании подписки;\n"
        "• хранит историю важных действий и показывает шаблоны популярных карт;\n"
        "• поддерживает промокоды и реферальные приглашения;\n"
        "• показывает спецпредложения и выгодные карты;\n"
        "• принимает оплату подписки и хранит статус заявки.\n\n"
        "Выберите раздел ниже или напишите в поддержку."
    )
    await _send_or_edit(update, text, reply_markup=_help_keyboard())


async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    data = query.data
    await query.answer()

    if data == "about":
        await handle_about(update, context)
    elif data in ("about_search", "about_features"):
        await _send_or_edit(
            update,
            "📌 *Выбор карты для оплаты*\n\n"
            "Нажмите «📌 Выбрать карту для оплаты» и напишите, где хотите платить: "
            "`АЗС`, `аптека`, `магнит`, `такси`, `кафе`.\n\n"
            "Бот ищет по вашим сохраненным категориям, учитывает синонимы и опечатки. "
            "Если не помните точное название, нажмите «📋 Мои категории» — бот покажет подсказки из ваших карт.",
            reply_markup=_back_keyboard()
        )
    elif data in ("about_cards", "about_add_card"):
        await _send_or_edit(
            update,
            "💳 *Карты и категории*\n\n"
            "В «🆕 Добавить новую карту» сохраните банк, название карты, день сброса и категории кэшбэка. "
            "Категории можно вводить по одной, вставить списком `АЗС 5%` или отправить скриншот из банка.\n\n"
            "В «🧠 Выбрать выгодные категории» отправьте скриншоты из разных банков. "
            "Бот покажет рекомендации по каждому скриншоту отдельно, а вы вручную выберете, какую карту обновить.\n\n"
            "В «🗂 Все добавленные карты» можно посмотреть, отредактировать или удалить карту.\n\n"
            "В «♻️ Обновить категории кэшбэка» удобно заменить категории после нового месяца тем же способом.",
            reply_markup=_back_keyboard()
        )
    elif data == "about_notifications":
        await _send_or_edit(
            update,
            "🔔 *Уведомления и сбросы*\n\n"
            "В «🔔 Настроить уведомления» выберите карту и за сколько дней напомнить о сбросе.\n\n"
            "В «⏳ Скоро сбросится» можно быстро посмотреть ближайшие даты по всем картам.\n\n"
            "Бот также напомнит, когда оплаченная подписка подходит к концу.",
            reply_markup=_back_keyboard()
        )
    elif data in ("about_special_offers", "about_subscription"):
        await _send_or_edit(
            update,
            "🎁 *Предложения и подписка*\n\n"
            "«🎁 Спецпредложения» показывает добавленные акции банков по категориям.\n\n"
            "«🔥 Оформить выгодную карту» открывает подборки дебетовых и кредитных карт.\n\n"
            "В «💳 Моя подписка» можно выбрать срок, отправить чек и дождаться подтверждения администратора.\n\n"
            "Если у вас есть промокод, активируйте его командой `/promo CODE`. "
            "Реферальная ссылка доступна по команде `/ref`.",
            reply_markup=_back_keyboard()
        )
    elif data == "support_start":
        await start_support_dialog(update, context)
    elif data == "support_cancel":
        context.user_data.pop("support_waiting_message", None)
        await _send_or_edit(update, "Обращение отменено.", reply_markup=_help_keyboard())
    elif data.startswith("support_close_"):
        await close_support_callback(update, context)


async def start_support_dialog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["support_waiting_message"] = True
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Отмена", callback_data="support_cancel")],
        [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")],
    ])
    await _send_or_edit(
        update,
        "💬 *Поддержка*\n\n"
        "Напишите вопрос одним сообщением. Можно приложить фото или скриншот.",
        reply_markup=keyboard
    )


async def handle_support_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _create_support_request_from_message(update, context)


async def handle_support_attachment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get("support_waiting_message"):
        return
    await _create_support_request_from_message(update, context)
    raise ApplicationHandlerStop


async def _create_support_request_from_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.message
    text = (message.text or message.caption or "").strip()
    photo_file_id = message.photo[-1].file_id if message.photo else None

    if not text and not photo_file_id:
        await message.reply_text("Напишите вопрос текстом или приложите скриншот.")
        return

    add_user(user.id, user.username or "")
    request_id = create_support_request(
        user_id=user.id,
        username=user.username or "",
        full_name=user.full_name or "",
        message_text=text,
        photo_file_id=photo_file_id,
    )
    admin_text = _format_support_admin_text(request_id, user.id, user.username, user.full_name, text)
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Закрыть", callback_data=f"support_close_{request_id}")]
    ])

    if photo_file_id:
        sent = await context.bot.send_photo(
            SUPPORT_CHAT_ID,
            photo=photo_file_id,
            caption=admin_text,
            parse_mode="Markdown",
            reply_markup=keyboard
        )
    else:
        sent = await context.bot.send_message(
            SUPPORT_CHAT_ID,
            admin_text,
            parse_mode="Markdown",
            reply_markup=keyboard
        )
    set_support_admin_message_id(request_id, sent.message_id)

    context.user_data.pop("support_waiting_message", None)
    await message.reply_text(
        f"✅ Обращение #{request_id} отправлено в поддержку. Ответ придет сюда."
    )


def _format_support_admin_text(request_id: int, user_id: int, username: str, full_name: str, text: str) -> str:
    username_text = f"@{md(username)}" if username else "не указан"
    message_text = md(text) if text else "фото без текста"
    return (
        f"💬 *Новое обращение #{request_id}*\n"
        f"#support_request_{request_id} #support_user_{user_id}\n\n"
        f"*Пользователь:* {md(full_name or 'без имени')}\n"
        f"*Username:* {username_text}\n"
        f"*ID:* `{user_id}`\n\n"
        f"*Сообщение:*\n{message_text}\n\n"
        f"Ответьте reply на это сообщение или используйте `/reply {request_id} текст ответа`."
    )


async def handle_admin_support_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, [SUPPORT_CHAT_ID]) or not update.message.reply_to_message:
        return

    replied = update.message.reply_to_message
    request = get_support_request_by_admin_message(replied.message_id)
    if not request:
        source_text = replied.text or replied.caption or ""
        match = SUPPORT_RE.search(source_text)
        request = get_support_request(int(match.group(1))) if match else None
    if not request:
        return

    reply_text = (update.message.text or "").strip()
    if not reply_text:
        return

    request_id, user_id = request[0], request[1]
    await _send_support_reply(context, request_id, user_id, reply_text)
    await update.message.reply_text(
        "✅ Ответ отправлен пользователю.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Закрыть обращение", callback_data=f"support_close_{request_id}")]])
    )
    raise ApplicationHandlerStop


async def handle_admin_support_command_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, SUPPORT_CHAT_ID):
        return

    text = (update.message.text or "").strip()
    match = SUPPORT_REPLY_COMMAND_RE.match(text)
    if not match:
        return

    request_id = int(match.group(1))
    reply_text = match.group(2).strip()
    request = get_support_request(request_id)
    if not request:
        await update.message.reply_text("Обращение не найдено.")
        raise ApplicationHandlerStop

    await _send_support_reply(context, request_id, request[1], reply_text)
    await update.message.reply_text(
        "✅ Ответ отправлен пользователю.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Закрыть обращение", callback_data=f"support_close_{request_id}")]])
    )
    raise ApplicationHandlerStop


async def cmd_support_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, SUPPORT_CHAT_ID):
        return

    if len(context.args) < 2:
        await update.message.reply_text("Формат: /reply request_id текст ответа")
        return

    try:
        request_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("request_id должен быть числом.")
        return

    request = get_support_request(request_id)
    if not request:
        await update.message.reply_text("Обращение не найдено.")
        return

    reply_text = " ".join(context.args[1:]).strip()
    await _send_support_reply(context, request_id, request[1], reply_text)
    await update.message.reply_text("✅ Ответ отправлен пользователю.")


async def _send_support_reply(context: ContextTypes.DEFAULT_TYPE, request_id: int, user_id: int, reply_text: str):
    await context.bot.send_message(
        user_id,
        f"💬 *Ответ поддержки по обращению #{request_id}:*\n\n{md(reply_text)}",
        parse_mode="Markdown"
    )
    set_support_request_status(request_id, "answered")


async def cmd_list_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, SUPPORT_CHAT_ID):
        return

    status = context.args[0] if context.args else "open"
    if status == "all":
        status = None

    requests = get_support_requests(status=status, limit=20)
    if not requests:
        await update.message.reply_text("Обращений поддержки пока нет.")
        return

    labels = {
        "open": "открыто",
        "answered": "отвечено",
        "closed": "закрыто",
    }
    lines = ["Последние обращения:"]
    buttons = []
    for request in requests:
        request_id, user_id, username, full_name, message_text, photo_file_id, request_status, _, created_at, _, _ = request
        preview = (message_text or "фото без текста").replace("\n", " ")[:60]
        label = labels.get(request_status, request_status)
        username_part = f"@{username}" if username else str(user_id)
        lines.append(f"#{request_id}: {username_part} — {label} — {preview}")
        if request_status != "closed":
            buttons.append([InlineKeyboardButton(f"Закрыть #{request_id}", callback_data=f"support_close_{request_id}")])

    await update.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons) if buttons else None)


async def cmd_close_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, SUPPORT_CHAT_ID):
        return

    if not context.args:
        await update.message.reply_text("Формат: /closesupport request_id")
        return
    try:
        request_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("request_id должен быть числом.")
        return

    ok = set_support_request_status(request_id, "closed")
    await update.message.reply_text("✅ Обращение закрыто." if ok else "Обращение не найдено.")


async def close_support_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin_command_query(query, SUPPORT_CHAT_ID):
        await reject_admin_action(query)
        return

    request_id = int(query.data.split("_")[-1])
    ok = set_support_request_status(request_id, "closed")
    await query.message.reply_text("✅ Обращение закрыто." if ok else "Обращение не найдено.")
