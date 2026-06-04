from datetime import date

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes

from services.dates import next_reset_date
from services.db import check_subscription, get_user_cards
from services.ui import format_reset_line, hide_main_menu, menu_button


async def handle_upcoming(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if check_subscription(user_id) not in ("active", "trial"):
        await _reply(update, "❌ Подписка не активна. Оформите её в разделе «💳 Моя подписка».")
        return

    cards = get_user_cards(user_id)
    if not cards:
        await _reply(update, "Пока нет добавленных карт.")
        return

    today = date.today()
    horizon_days = 7
    upcoming = []
    for _, bank, card_name, day_of_month in cards:
        reset_at = next_reset_date(day_of_month, today)
        days_left = (reset_at - today).days
        if 0 <= days_left <= horizon_days:
            upcoming.append((reset_at, bank, card_name, day_of_month))

    if not upcoming:
        text = "В ближайшие 7 дней сбросов кэшбэка нет."
    else:
        upcoming.sort(key=lambda item: item[0])
        text = "⏳ *Скоро сбросится кэшбэк:*\n\n" + "\n".join(
            format_reset_line(*item) for item in upcoming
        )

    if update.message:
        await hide_main_menu(update, context)

    markup = InlineKeyboardMarkup([[menu_button()]])
    await _reply(update, text, reply_markup=markup, parse_mode="Markdown")


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await handle_upcoming(update, context)


async def _reply(update: Update, text: str, **kwargs):
    if update.message:
        await update.message.reply_text(text, **kwargs)
    else:
        await update.callback_query.message.edit_text(text, **kwargs)
