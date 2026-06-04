import logging

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove
)
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
    CallbackQueryHandler,
    CallbackContext,
    CommandHandler
)

from services.db import (
    check_subscription,
    get_user_cards,
    get_card_categories,
    delete_category,
    add_category,
    add_user_event,
    get_card_details,
    connect,
    update_card  # если вам нужно
)
from services.synonyms import find_main_category
from services.formatting import md
from services.ui import hide_main_menu, main_menu_keyboard
from services.category_import import format_import_result
from handlers.category_import import (
    confirm_import_keyboard,
    import_categories_from_photo,
    import_categories_from_text,
)

logger = logging.getLogger(__name__)

# Шаги в ConversationHandler
SELECT_CARD, CONFIRM_RESET, ADD_CATEGORY, ADD_PERCENT, CONFIRM = range(5)


async def _entry_reply(update: Update, text: str, **kwargs):
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(text, **kwargs)
    else:
        await update.message.reply_text(text, **kwargs)


async def handle_update_cashback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Стартовый хендлер при «♻️ Обновить карту».
    Проверяем подписку, показываем список карт.
    """
    user_id = update.effective_user.id
    sub_status = check_subscription(user_id)
    if sub_status not in ("active", "trial"):
        await _entry_reply(update, "❌ Подписка не активна. Оформите подписку в разделе «💳 Моя подписка».")
        return ConversationHandler.END

    cards = get_user_cards(user_id)
    if not cards:
        await _entry_reply(update, "❌ У вас нет добавленных карт. Сначала добавьте карту.")
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["in_conversation"] = True

    # Собираем кнопки
    buttons = []
    for (card_id, bank, card_name, day_of_month) in cards:
        text_btn = f"{bank} – {card_name} (до {day_of_month}-го)"
        buttons.append([
            InlineKeyboardButton(text_btn, callback_data=f"uc_select_{card_id}")
        ])

    # Кнопка «Отмена»
    buttons.append([InlineKeyboardButton("🔙 Отмена", callback_data="uc_cancel")])

    await hide_main_menu(update, context)
    await _entry_reply(
        update,
        "♻️ Выберите карту, для которой хотите сбросить и заново задать категории кэшбэка:",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    return SELECT_CARD


async def select_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Пользователь нажал на конкретную карту (callback_data="uc_select_<card_id>").
    Спросим «Сбросить категории?» + «Отмена».
    """
    query = update.callback_query
    await query.answer()

    if query.data == "uc_cancel":
        context.user_data.clear()
        await query.message.edit_text("❌ Обновление кэшбэка отменено.")
        return ConversationHandler.END

    # Извлекаем card_id
    try:
        card_id = int(query.data.split("_")[2])
    except (IndexError, ValueError):
        context.user_data.clear()
        await query.message.edit_text("❌ Ошибка: не удалось извлечь card_id")
        return ConversationHandler.END

    # Проверка, что карта принадлежит пользователю
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM cards WHERE card_id=?", (card_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        context.user_data.clear()
        await query.message.edit_text("❌ Карта не найдена.")
        return ConversationHandler.END
    if row[0] != query.from_user.id:
        context.user_data.clear()
        await query.message.edit_text("❌ Это не ваша карта!")
        return ConversationHandler.END

    context.user_data["card_id"] = card_id

    # Текст подтверждения
    details = get_card_details(card_id)
    text = (
        f"Вы выбрали карту:\n"
        f"🏦 {details['bank']}\n"
        f"💳 {details['name']}\n\n"
        "Все старые категории будут удалены!\n"
        "Продолжить?"
    )
    kb = [
        [InlineKeyboardButton("✅ Да, сбросить", callback_data="uc_confirm")],
        [InlineKeyboardButton("❌ Отмена", callback_data="uc_cancel")]
    ]
    await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(kb))
    return CONFIRM_RESET


async def start_update_from_reminder(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    try:
        card_id = int(query.data.rsplit("_", 1)[1])
    except (IndexError, ValueError):
        await query.message.edit_text("❌ Не удалось определить карту.")
        return ConversationHandler.END

    user_id = query.from_user.id
    sub_status = check_subscription(user_id)
    if sub_status not in ("active", "trial"):
        await query.message.edit_text("❌ Подписка не активна. Оформите подписку в разделе «💳 Моя подписка».")
        return ConversationHandler.END

    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM cards WHERE card_id=?", (card_id,))
    row = cur.fetchone()
    conn.close()
    if not row or row[0] != user_id:
        await query.message.edit_text("❌ Эта карта не найдена в вашем профиле.")
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["in_conversation"] = True
    context.user_data["card_id"] = card_id

    details = get_card_details(card_id)
    text = (
        f"Обновляем категории для карты:\n"
        f"🏦 {details['bank']}\n"
        f"💳 {details['name']}\n\n"
        "Все старые категории будут удалены. Продолжить?"
    )
    buttons = [
        [InlineKeyboardButton("✅ Да, сбросить", callback_data="uc_confirm")],
        [InlineKeyboardButton("❌ Отмена", callback_data="uc_cancel")]
    ]
    await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons))
    return CONFIRM_RESET


async def confirm_reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Пользователь подтвердил «Сбросить категории».
    Удаляем все категории из БД, просим первую категорию.
    """
    query = update.callback_query
    await query.answer()

    if query.data == "uc_cancel":
        context.user_data.clear()
        await query.message.edit_text("❌ Обновление кэшбэка отменено.")
        return ConversationHandler.END

    card_id = context.user_data["card_id"]
    # Удаляем все категории
    conn = connect()
    cur = conn.cursor()
    cur.execute("DELETE FROM categories WHERE card_id=?", (card_id,))
    conn.commit()
    conn.close()

    context.user_data["categories"] = []  # Будем складывать сюда (cat_name, percent)
    await query.message.edit_text(
        "Все категории удалены! Введите название первой новой категории кэшбэка "
        "или отправьте скриншот из банковского приложения.\n\n"
        "Можно также вставить несколько строк текстом, например:\n"
        "АЗС 5%\n"
        "Аптеки 3%"
    )
    return ADD_CATEGORY


async def add_category_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Пользователь вводит текст названия категории.
    Используем find_main_category, проверяем дубль, просим ввести %.
    """
    user_input = update.message.text.strip()
    imported = import_categories_from_text(user_input, context)
    if imported:
        added, skipped = imported
        if added:
            await update.message.reply_text(
                format_import_result(added, skipped),
                parse_mode="Markdown",
                reply_markup=confirm_import_keyboard()
            )
        else:
            await update.message.reply_text(
                "Эти категории уже есть в списке. Можно добавить ещё или завершить.",
                reply_markup=confirm_import_keyboard()
            )
        return CONFIRM

    main_cat = find_main_category(user_input)  # ищем синоним, если есть

    if "categories" not in context.user_data:
        context.user_data["categories"] = []

    # Проверяем, нет ли уже такой категории
    existing = [c[0].lower() for c in context.user_data["categories"]]
    if main_cat.lower() in existing:
        await update.message.reply_text(f"Категория «{main_cat}» уже добавлена. Введите другую:")
        return ADD_CATEGORY

    context.user_data["current_category"] = main_cat
    await update.message.reply_text("💰 Введите процент (0–100):")
    return ADD_PERCENT


async def add_percent_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Пользователь вводит процент кэшбэка.
    Добавляем (cat, percent) во временный список, показываем кнопки «добавить ещё» / «завершить».
    """
    try:
        p = float(update.message.text.replace(",", "."))
        if not (0 <= p <= 100):
            raise ValueError
    except ValueError:
        await update.message.reply_text("Процент должен быть числом от 0 до 100! Повторите ввод:")
        return ADD_PERCENT

    cat = context.user_data["current_category"]
    context.user_data["categories"].append((cat, p))
    del context.user_data["current_category"]

    # Показываем кнопки (ReplyKeyboard)
    kb = ReplyKeyboardMarkup(
        keyboard=[["➕ Добавить ещё категорию", "✅ Завершить"]],
        resize_keyboard=True
    )
    await update.message.reply_text(
        f"Категория «{cat}» ({p}%) добавлена!\nДобавить ещё или завершить?",
        reply_markup=kb
    )
    return CONFIRM


async def confirm_categories(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip()
    if txt == "➕ Добавить ещё категорию":
        await update.message.reply_text("Введите название следующей категории:", reply_markup=ReplyKeyboardRemove())
        return ADD_CATEGORY
    else:
        # Сохраняем категории в БД
        card_id = context.user_data["card_id"]
        cats = context.user_data["categories"]

        conn = connect()
        cur = conn.cursor()
        for (cat_name, percent) in cats:
            cur.execute(
                "INSERT INTO categories (card_id, category_name, percent) VALUES (?, ?, ?)",
                (card_id, cat_name, percent)
            )
        from datetime import datetime
        cur.execute(
            "UPDATE cards SET categories_updated_at=? WHERE card_id=?",
            (datetime.now().isoformat(), card_id),
        )
        conn.commit()
        conn.close()

        # --- формируем развернутый текст:
        details = get_card_details(card_id)
        bank_name = details["bank"]
        card_name = details["name"]

        text_lines = []
        text_lines.append(f"✅ *Категории успешно обновлены* для карты *{md(bank_name)} – {md(card_name)}*!")
        text_lines.append("")
        text_lines.append("Теперь на карте такие категории кэшбэка:")
        for (cat_name, percent) in cats:
            text_lines.append(f"• *{md(cat_name)}*: {percent}%")

        final_text = "\n".join(text_lines)
        add_user_event(
            update.effective_user.id,
            "cashback_updated",
            f"{bank_name} / {card_name}: {len(cats)} категорий"
        )

        # Очищаем временные данные
        context.user_data.clear()

        # Кнопки после обновления
        buttons = [
            [InlineKeyboardButton("✏️ Редактировать", callback_data=f"edit_card_{card_id}")],
            [InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")]
        ]

        # Отправляем пользователю итог
        await update.message.reply_text(
            final_text,
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove()
        )
        await update.message.reply_text(
            "Что дальше?",
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        return ConversationHandler.END



async def import_categories_photo_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await import_categories_from_photo(update, context, ADD_CATEGORY, CONFIRM)


async def cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    query = update.callback_query
    if query:
        await query.answer()
        await query.message.edit_text("❌ Обновление кэшбэка отменено.\nВозвращаемся в меню...")
        from handlers.start import handle_start
        await handle_start(update, context)
    else:
        await update.message.reply_text("Обновление кэшбэка отменено.", reply_markup=main_menu_keyboard())

    return ConversationHandler.END


# Собираем ConversationHandler
update_cashback_handler = ConversationHandler(
    entry_points=[
        # Стартуем, если пользователь написал «♻️ Обновить карту» (через меню).
        MessageHandler(filters.Regex(r"^♻️ Обновить категории кэшбэка$"), handle_update_cashback),
        CallbackQueryHandler(handle_update_cashback, pattern="^dashboard_update_cashback$"),
        CallbackQueryHandler(start_update_from_reminder, pattern=r"^reminder_update_\d+$"),
    ],
    states={
        SELECT_CARD: [
            CallbackQueryHandler(select_card, pattern=r"^uc_select_\d+$"),
            CallbackQueryHandler(cancel_callback, pattern="^uc_cancel$")
        ],
        CONFIRM_RESET: [
            CallbackQueryHandler(confirm_reset, pattern="^uc_confirm$"),
            CallbackQueryHandler(cancel_callback, pattern="^uc_cancel$")
        ],
        ADD_CATEGORY: [
            MessageHandler(filters.PHOTO | filters.Document.IMAGE, import_categories_photo_step),
            MessageHandler(filters.TEXT & ~filters.COMMAND, add_category_step)
        ],
        ADD_PERCENT: [
            MessageHandler(filters.TEXT & ~filters.COMMAND, add_percent_step)
        ],
        CONFIRM: [
            MessageHandler(filters.PHOTO | filters.Document.IMAGE, import_categories_photo_step),
            MessageHandler(filters.TEXT & ~filters.COMMAND, confirm_categories)
        ]
    },
    fallbacks=[
        CommandHandler("cancel", cancel_callback),
        CallbackQueryHandler(cancel_callback, pattern="^uc_cancel$")
    ],
    allow_reentry=True,
    per_message=False
)
