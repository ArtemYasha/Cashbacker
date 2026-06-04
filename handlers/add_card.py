import logging

from telegram.ext import CommandHandler
from handlers.update_cashback import handle_update_cashback

from telegram import (
    Update, ReplyKeyboardMarkup,
    InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardRemove
)
from telegram.ext import (
    ContextTypes, ConversationHandler, CallbackQueryHandler,
    MessageHandler, filters, CallbackContext
)

from services.db import (
    add_card, check_subscription,
    add_category, get_last_card_id, connect,
    create_tables,
    add_user,
    add_user_event,
    get_card_categories,
    delete_category,
    update_card,
    check_subscription
)
from services.synonyms import find_main_category
from services.formatting import md
from services.ui import main_menu_keyboard, remove_menu_keyboard
from services.category_import import format_import_result
from handlers.category_import import (
    confirm_import_keyboard,
    import_categories_from_photo,
    import_categories_from_text,
)

logger = logging.getLogger(__name__)

BANK_NAME, CARD_NAME, CASHBACK_DATE, ADD_CATEGORY, ADD_PERCENT, CONFIRM = range(6)
EDIT_CARD, EDIT_FIELD = range(2)


async def _entry_reply(update: Update, text: str, **kwargs):
    kwargs.setdefault("reply_markup", remove_menu_keyboard())
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(text, **kwargs)
    else:
        await update.message.reply_text(text, **kwargs)


async def handle_add_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get('in_conversation'):
        await _entry_reply(update, "⚠️ Завершите текущее действие!")
        return ConversationHandler.END
    context.user_data['in_conversation'] = True
    user_id = update.effective_user.id
    sub_status = check_subscription(user_id)
    if sub_status not in ("active", "trial"):
        await _entry_reply(
            update,
            "❌ Подписка не активна. Оформите подписку в разделе «💳 Моя подписка»."
        )
        context.user_data.clear()
        return ConversationHandler.END

    await _entry_reply(update, "🏦 Введите название банка для новой карты:")
    return BANK_NAME

async def get_bank_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bank = update.message.text.strip()
    if len(bank) < 2 or len(bank) > 50:
        await update.message.reply_text("❌ Название банка должно быть от 2 до 50 символов")
        return BANK_NAME
    context.user_data["bank_name"] = bank
    await update.message.reply_text("💳 Введите название карты:")
    return CARD_NAME

async def get_card_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["card_name"] = update.message.text.strip()
    await update.message.reply_text("📅 В какой день ежемесячно обновляются категории кэшбэка на этой карте? (1–31)")
    return CASHBACK_DATE

async def get_cashback_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        day = int(update.message.text.strip())
        if not (1 <= day <= 31):
            raise ValueError
    except ValueError:
        await update.message.reply_text("Введите число от 1 до 31.")
        return CASHBACK_DATE

    context.user_data["day_of_month"] = day
    await update.message.reply_text(
        "📌 Введите название первой категории кэшбэка или отправьте скриншот из банковского приложения.\n\n"
        "Можно также вставить несколько строк текстом, например:\n"
        "АЗС 5%\n"
        "Аптеки 3%"
    )
    return ADD_CATEGORY

async def get_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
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

    main_cat = find_main_category(user_input)

    if "categories" not in context.user_data:
        context.user_data["categories"] = []

    exist = [c[0] for c in context.user_data["categories"]]
    if main_cat in exist:
        await update.message.reply_text(f"Категория «{main_cat}» уже была добавлена. Введите другую.")
        return ADD_CATEGORY

    context.user_data["current_category"] = main_cat
    await update.message.reply_text("💰 Введите процент (0–100):")
    return ADD_PERCENT

async def get_percent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        p = float(update.message.text.replace(",", "."))
        if not (0 <= p <= 100):
            raise ValueError
    except ValueError:
        await update.message.reply_text("Процент должен быть числом от 0 до 100.")
        return ADD_PERCENT

    cat = context.user_data["current_category"]
    context.user_data["categories"].append((cat, p))
    del context.user_data["current_category"]

    reply_kb = ReplyKeyboardMarkup(
        [["➕ Добавить ещё категорию", "✅ Завершить"]],
        resize_keyboard=True
    )
    await update.message.reply_text(
        f"Категория «{cat}» ({p}%) добавлена! Что дальше?",
        reply_markup=reply_kb
    )
    return CONFIRM

async def confirm_categories(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip()
    if txt == "➕ Добавить ещё категорию":
        await update.message.reply_text("Введите название следующей категории:", reply_markup=ReplyKeyboardRemove())
        return ADD_CATEGORY
    else:
        return await finish_add_card(update, context)


async def import_categories_photo_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await import_categories_from_photo(update, context, ADD_CATEGORY, CONFIRM)

async def finish_add_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    bank = context.user_data["bank_name"]
    card_name = context.user_data["card_name"]
    day_of_month = context.user_data["day_of_month"]
    cats = context.user_data["categories"]

    add_card(user_id, bank, card_name, day_of_month)
    cid = get_last_card_id(user_id)

    cats_text = ""
    for (cat_name, p) in cats:
        add_category(cid, cat_name, p)
        cats_text += f"- {md(cat_name)}: {p}%\n"

    add_user_event(user_id, "card_added", f"{bank} / {card_name}: {len(cats)} категорий")

    context.user_data.clear()

    text_about_card = (
        "✅ *Карта успешно добавлена!*\n\n"
        f"🏦 {md(bank)}\n"
        f"💳 {md(card_name)}\n"
        f"📅 Кэшбэк до {day_of_month}-го числа.\n\n"
        f"Категории:\n{cats_text}\n\n"
        "Если хотите добавить ещё одну карту, вернитесь в меню и снова нажмите *«🆕 Добавить новую карту»*."
    )
    await update.message.reply_text(
        text_about_card,
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove()
    )

    buttons = [
        [InlineKeyboardButton("✏️ Редактировать", callback_data=f"edit_card_{cid}")],
        [InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")]
    ]
    await update.message.reply_text(
        "Что дальше?",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(buttons)
    )
    return ConversationHandler.END

async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()

    if query.data == "go_menu":
        from handlers.start import handle_start
        await query.message.edit_text("Возвращаемся в меню...")
        await handle_start(update, context)


async def handle_edit_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик начала редактирования карты"""
    context.user_data.clear()
    if not update.callback_query:
        await update.message.reply_text("Используйте кнопки редактирования")
        return ConversationHandler.END

    query = update.callback_query
    await query.answer()

    # Очищаем только необходимые данные
    context.user_data.clear()
    context.user_data['in_conversation'] = True
    context.user_data.setdefault('edit_stack', []).append(query.message.message_id)

    try:
        card_id = int(query.data.split("_")[2])
        conn = connect()
        cur = conn.cursor()

        # Проверка прав доступа
        cur.execute("SELECT user_id FROM cards WHERE card_id=?", (card_id,))
        result = cur.fetchone()
        if not result or result[0] != query.from_user.id:
            await query.message.edit_text("❌ Ошибка доступа")
            return ConversationHandler.END

        # Загрузка данных карты
        cur.execute("SELECT bank_name, card_name, day_of_month FROM cards WHERE card_id=?", (card_id,))
        bank, card_name, day = cur.fetchone()

        # Сохраняем данные в контексте
        context.user_data.update({
            "card_id": card_id,
            "bank": bank,
            "card_name": card_name,
            "day": day
        })

        # Создаем клавиатуру
        buttons = [
            [InlineKeyboardButton("🏦 Банк", callback_data="edit_bank"),
             InlineKeyboardButton("💳 Название", callback_data="edit_name")],
            [InlineKeyboardButton("📅 Дата сброса", callback_data="edit_day"),
             InlineKeyboardButton("📌 Категории", callback_data="edit_cats")],
            [InlineKeyboardButton("🔙 Отмена", callback_data="cancel_edit")]
        ]

        await query.message.edit_text(
            "✏️ Выберите параметр для редактирования:",
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        return EDIT_FIELD

    except Exception as e:
        logger.error(f"Edit error: {e}")
        await query.message.edit_text("❌ Ошибка редактирования")
        return ConversationHandler.END
    finally:
        if conn:
            conn.close()

async def edit_field(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data.startswith("edit_"):
        field = query.data.split("_")[1]
        context.user_data["edit_field"] = field

        if field == "cats":
            return await edit_categories(update, context)

        text = {
            "bank": "Введите новое название банка:",
            "name": "Введите новое название карты:",
            "day": "Введите новую дату сброса (1-31):"
        }.get(field)

        await query.message.edit_text(text)
        return EDIT_FIELD

async def cancel_process(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.edit_text(
        "❌ Редактирование отменено.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]])
    )
    context.user_data.clear()
    return ConversationHandler.END


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Действие отменено.", reply_markup=main_menu_keyboard())
    return ConversationHandler.END


async def save_edit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_data = context.user_data
    field = user_data.get("edit_field")
    value = update.message.text.strip()  # Получаем текст из сообщения

    if not field or "card_id" not in user_data:
        await update.message.reply_text("❌ Ошибка редактирования")
        user_data.clear()
        return ConversationHandler.END

    conn = None
    try:
        conn = connect()
        cur = conn.cursor()

        if field == "bank":
            cur.execute("UPDATE cards SET bank_name=? WHERE card_id=?",
                        (value, user_data["card_id"]))
        elif field == "name":
            cur.execute("UPDATE cards SET card_name=? WHERE card_id=?",
                        (value, user_data["card_id"]))
        elif field == "day":
            try:
                value = int(value)
                if not 1 <= value <= 31:
                    raise ValueError
                cur.execute("UPDATE cards SET day_of_month=? WHERE card_id=?",
                            (value, user_data["card_id"]))
            except ValueError:
                await update.message.reply_text("❌ Некорректный формат даты")
                return EDIT_FIELD

        conn.commit()
        await update.message.reply_text("✅ Изменения сохранены!")

        # Вместо возврата в handle_edit_card, отправляем обновленные данные
        card_id = user_data["card_id"]
        buttons = [
            [InlineKeyboardButton("✏️ Продолжить редактирование",
                                  callback_data=f"edit_card_{card_id}")],
            [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]
        ]
        await update.message.reply_text(
            "Что дальше?",
            reply_markup=InlineKeyboardMarkup(buttons)
        )

        return ConversationHandler.END  # Завершаем диалог

    except Exception as e:
        logger.error(f"Database error: {e}")
        await update.message.reply_text("❌ Ошибка сохранения")
        return ConversationHandler.END
    finally:
        if conn:
            conn.close()




async def edit_categories(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отображение меню редактирования категорий"""
    try:
        query = update.callback_query
        await query.answer()
        card_id = context.user_data["card_id"]
        categories = get_card_categories(card_id)

        # Создаем кнопки для категорий
        buttons = []
        for idx, (cat, percent) in enumerate(categories):
            buttons.append([
                InlineKeyboardButton(f"✏️ {cat} ({percent}%)", callback_data=f"edit_cat_{idx}"),
                InlineKeyboardButton(f"❌ Удалить", callback_data=f"del_cat_{idx}")
            ])

        # Добавляем дополнительные кнопки
        buttons += [
            [InlineKeyboardButton("➕ Добавить категорию", callback_data="add_cat")],
            [InlineKeyboardButton("🔙 Назад к редактированию", callback_data="back_edit")]
        ]

        await query.message.edit_text(
            "📝 Выберите действие:",
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        return "CATEGORY_ACTION"

    except Exception as e:
        logger.error(f"Error in edit_categories: {e}")
        await update.message.reply_text("❌ Ошибка отображения категорий")
        return ConversationHandler.END


async def handle_category_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка действий с категориями"""
    query = update.callback_query
    await query.answer()

    try:
        data = query.data

        if data.startswith("edit_cat_"):
            idx = int(data.split("_")[2])
            context.user_data["cat_idx"] = idx
            await query.message.reply_text("Введите новое название категории:")
            return "EDIT_CAT_NAME"

        elif data.startswith("del_cat_"):
            idx = int(data.split("_")[2])
            card_id = context.user_data["card_id"]
            cat_name = get_card_categories(card_id)[idx][0]

            delete_category(card_id, cat_name)

            # Кнопки после удаления
            buttons = [
                [InlineKeyboardButton("✏️ Продолжить редактирование", callback_data=f"edit_card_{card_id}")],
                [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]
            ]
            await query.message.reply_text(
                f"✅ Категория '{cat_name}' удалена!",
                reply_markup=InlineKeyboardMarkup(buttons)
            )
            return ConversationHandler.END

        elif data == "add_cat":
            await query.message.reply_text("Введите название новой категории:")
            return "NEW_CAT_NAME"

        elif data == "back_edit":
            await query.message.delete()  # Удаляем сообщение с категориями
            return await handle_edit_card(update, context)

    except Exception as e:
        logger.error(f"Category action error: {e}")
        await query.message.reply_text("❌ Произошла ошибка")
        return ConversationHandler.END

async def edit_category_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    new_name = update.message.text.strip()
    idx = context.user_data["cat_idx"]
    card_id = context.user_data["card_id"]
    old_name = get_card_categories(card_id)[idx][0]

    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE categories SET category_name=? WHERE card_id=? AND category_name=?",
            (new_name, card_id, old_name)
        )
        conn.commit()
        await update.message.reply_text("✅ Название обновлено! Введите новый процент:")
        return "EDIT_CAT_PERCENT"
    finally:
        conn.close()


async def edit_category_percent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обновление процента категории"""
    try:
        percent = float(update.message.text.replace(",", "."))
        if not 0 <= percent <= 100:
            raise ValueError

        idx = context.user_data["cat_idx"]
        card_id = context.user_data["card_id"]
        cat_name = get_card_categories(card_id)[idx][0]

        conn = connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "UPDATE categories SET percent=? WHERE card_id=? AND category_name=?",
                (percent, card_id, cat_name)
            )
            conn.commit()

            # Кнопки после обновления
            buttons = [
                [InlineKeyboardButton("✏️ Продолжить редактирование", callback_data=f"edit_card_{card_id}")],
                [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]
            ]
            await update.message.reply_text(
                "✅ Процент обновлен!",
                reply_markup=InlineKeyboardMarkup(buttons)
            )
            return ConversationHandler.END

        finally:
            conn.close()

    except ValueError:
        await update.message.reply_text("❌ Некорректный процент!")
        return "EDIT_CAT_PERCENT"
    except Exception as e:
        logger.error(f"Update percent error: {e}")
        await update.message.reply_text("❌ Ошибка обновления")
        return ConversationHandler.END


async def add_new_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_input = update.message.text.strip()
    main_cat = find_main_category(user_input)
    card_id = context.user_data["card_id"]

    existing = [c[0] for c in get_card_categories(card_id)]
    if main_cat in existing:
        await update.message.reply_text("❌ Категория уже существует")
        return "NEW_CAT_NAME"

    await update.message.reply_text("💰 Введите процент для новой категории:")
    context.user_data["new_category"] = main_cat
    return "NEW_CAT_PERCENT"


async def add_new_category_percent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Добавление процента для новой категории"""
    try:
        percent = float(update.message.text.replace(",", "."))
        if not 0 <= percent <= 100:
            raise ValueError

        card_id = context.user_data["card_id"]
        category = context.user_data["new_category"]
        add_category(card_id, category, percent)

        # Кнопки после успешного добавления
        buttons = [
            [InlineKeyboardButton("✏️ Продолжить редактирование", callback_data=f"edit_card_{card_id}")],
            [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]
        ]
        await update.message.reply_text(
            "✅ Категория добавлена!",
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        context.user_data.pop('in_conversation', None)  # Сбрасываем флаг
        return ConversationHandler.END

    except ValueError:
        await update.message.reply_text("❌ Некорректный процент!")
        return "NEW_CAT_PERCENT"
    except Exception as e:
        logger.error(f"Add category error: {e}")
        await update.message.reply_text("❌ Ошибка добавления категории")
        return ConversationHandler.END

add_card_handler = ConversationHandler(
    entry_points=[
        MessageHandler(filters.Regex("^🆕 Добавить новую карту$"), handle_add_card),
        CallbackQueryHandler(handle_add_card, pattern="^dashboard_add_card$"),
    ],
    states={
        BANK_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_bank_name)],
        CARD_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_card_name)],
        CASHBACK_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_cashback_date)],
        ADD_CATEGORY: [
            MessageHandler(filters.PHOTO | filters.Document.IMAGE, import_categories_photo_step),
            MessageHandler(filters.TEXT & ~filters.COMMAND, get_category),
        ],
        ADD_PERCENT: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_percent)],
        CONFIRM: [
            MessageHandler(filters.PHOTO | filters.Document.IMAGE, import_categories_photo_step),
            MessageHandler(filters.TEXT & ~filters.COMMAND, confirm_categories),
        ]
    },
    fallbacks=[CommandHandler("cancel", cancel_command)],
    map_to_parent={ConversationHandler.END: ConversationHandler.END}
)

edit_card_handler = ConversationHandler(
    entry_points=[CallbackQueryHandler(handle_edit_card, pattern=r"^edit_card_\d+$")],
    states={
        EDIT_FIELD: [
            MessageHandler(filters.TEXT & ~filters.COMMAND, save_edit),
            CallbackQueryHandler(edit_field, pattern=r"^edit_(bank|name|day|cats)$")
        ],
        "CATEGORY_ACTION": [
            CallbackQueryHandler(handle_category_action, pattern=r"^(edit_cat_\d+|del_cat_\d+|add_cat|back_edit)$")
        ],
        "EDIT_CAT_NAME": [
            MessageHandler(filters.TEXT & ~filters.COMMAND, edit_category_name)
        ],
        "EDIT_CAT_PERCENT": [
            MessageHandler(filters.TEXT & ~filters.COMMAND, edit_category_percent)
        ],
        "NEW_CAT_NAME": [
            MessageHandler(filters.TEXT & ~filters.COMMAND, add_new_category)
        ],
        "NEW_CAT_PERCENT": [
            MessageHandler(filters.TEXT & ~filters.COMMAND, add_new_category_percent)
        ]
    },
    fallbacks=[
        CommandHandler("cancel", cancel_command),
        CallbackQueryHandler(cancel_process, pattern="^cancel_edit$")
    ],
    map_to_parent={ConversationHandler.END: ConversationHandler.END},
    per_message=False
)
