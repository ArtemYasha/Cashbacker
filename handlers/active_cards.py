import logging
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from telegram.ext import ContextTypes, CallbackContext
from services.db import (
    check_subscription, get_user_cards,
    get_card_categories, get_card_notifications, delete_card
)
from services.formatting import md
from services.ui import format_card_details, hide_main_menu, menu_button

logger = logging.getLogger(__name__)

async def view_card_details(query: CallbackQuery, card_id: int):
    await query.answer()

async def handle_active_cards(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user_id = update.effective_user.id
    sub_status = check_subscription(user_id)

    if sub_status not in ("active", "trial"):
        text = (
            "❌ Подписка не активна.\n\n"
            "Перейдите в «💳 Моя подписка», чтобы её оформить или продлить."
        )

        if update.message:
            await update.message.reply_text(text)
        else:
            await update.callback_query.message.edit_text(text)
        return

    cards = get_user_cards(user_id)
    if not cards:
        text = (
            "⚠️ У вас пока нет добавленных карт.\n\n"
            "Нажмите «🆕 Добавить новую карту» в главном меню."
        )

        if update.message:
            await update.message.reply_text(text)
        else:
            await update.callback_query.message.edit_text(text)
        return

    if update.message:
        await hide_main_menu(update, context)

    # Формируем кнопки
    btns = []
    for (card_id, bank, card_name, day_of_month) in cards:
        btn_txt = f"{bank} – {card_name} (до {day_of_month}-го)"
        btns.append([InlineKeyboardButton(
            btn_txt,
            callback_data=f"view_card_{card_id}"  # Убедитесь в правильном формате
        )])

    btns.append([InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")])

    markup = InlineKeyboardMarkup(btns)
    text = "💳 *Список добавленных карт*:"

    # Если командой -> reply_text, если колбэком -> edit_text
    if update.message:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=markup)
    else:
        await update.callback_query.message.edit_text(text, parse_mode="Markdown", reply_markup=markup)


async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    logger.info(f"Callback received: {query.data}")  # Логируем данные

    data = query.data
    try:
        if data.startswith("view_card_"):
            card_id = int(data.split("_")[2])
            await view_card_details(query, card_id)
        elif data.startswith("confirm_delete_"):
            cid = int(data.split("_")[2])
            await confirm_delete_card(query, cid)
        elif data.startswith("delete_card_"):
            cid = int(data.split("_")[2])
            await delete_selected_card(query, cid)
        elif data == "active_cards":
            await handle_active_cards(update, context)
        elif data == "go_menu":
            from handlers.start import handle_start
            await handle_start(update, context)
        else:
            logger.warning(f"Unknown callback data: {data}")
    except Exception as e:
        logger.error(f"Error in active_cards callback: {str(e)}")
        await query.message.edit_text("❌ Произошла ошибка. Попробуйте позже.")


async def view_card_details(query: CallbackQuery, card_id: int):
    user_id = query.from_user.id
    cards = get_user_cards(user_id)
    target = None
    for c in cards:
        if c[0] == card_id:
            target = c
            break

    if not target:
        await query.message.edit_text("❌ Карта не найдена.")
        return

    bank, c_name, day = target[1], target[2], target[3]
    text = format_card_details(bank, c_name, day, get_card_categories(card_id))
    notifications = get_card_notifications(card_id)
    if notifications:
        text += "\n\n*Напоминания:* " + ", ".join(f"за {days} дн." for days in notifications)

    btns = [
        [InlineKeyboardButton("✏️ Редактировать", callback_data=f"edit_card_{card_id}")],
        [InlineKeyboardButton("🗑 Удалить карту", callback_data=f"confirm_delete_{card_id}")],
        [InlineKeyboardButton("🔙 К списку карт", callback_data="active_cards")],
        [menu_button()]
        ]
        # ... остальной код ...

    await query.message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(btns))


async def confirm_delete_card(query: CallbackQuery, card_id: int):
    btns = [
        [InlineKeyboardButton("✅ Да, удалить", callback_data=f"delete_card_{card_id}")],
        [InlineKeyboardButton("❌ Отмена", callback_data=f"view_card_{card_id}")]
    ]
    text = "❌ Удалить карту?\nЭто действие необратимо."
    await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(btns))


async def delete_selected_card(query: CallbackQuery, card_id: int):
    user_id = query.from_user.id
    cards = get_user_cards(user_id)
    target = None
    for c in cards:
        if c[0] == card_id:
            target = c
            break

    if not target:
        await query.message.edit_text("❌ Карта не найдена.")
        return

    bank, c_name = target[1], target[2]
    delete_card(card_id)

    await query.message.edit_text(
        f"✅ Карта удалена:\n🏦 {md(bank)}\n💳 {md(c_name)}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 Вернуться к списку", callback_data="active_cards")]
        ])
    )
