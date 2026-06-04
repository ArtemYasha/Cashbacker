from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from services.db import add_user_event, card_belongs_to_user, get_card_details


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return

    await query.answer()
    data = query.data
    try:
        card_id = int(data.rsplit("_", 1)[1])
    except (IndexError, ValueError):
        await query.message.edit_text("Не удалось определить карту.")
        return

    user_id = query.from_user.id
    if not card_belongs_to_user(user_id, card_id):
        await query.message.edit_text("Эта карта не найдена в вашем профиле.")
        return

    details = get_card_details(card_id)
    card_title = f"{details['bank']} / {details['name']}" if details else "карта"

    if data.startswith("reminder_done_"):
        add_user_event(user_id, "reminder_done", card_title)
        text = f"✅ Отметил: по карте {card_title} категории уже обновлены."
    else:
        add_user_event(user_id, "reminder_later", card_title)
        text = f"⏰ Хорошо, оставил напоминание без изменений для карты {card_title}."

    await query.message.edit_text(
        text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🏠 Личный кабинет", callback_data="dashboard")],
            [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")],
        ])
    )
