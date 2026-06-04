from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from services.db import add_user, get_user_events
from services.formatting import md
from services.ui import hide_main_menu, menu_button


EVENT_LABELS = {
    "start": "Первый запуск",
    "card_added": "Добавлена карта",
    "cashback_updated": "Обновлён кэшбэк",
    "cashback_reminder": "Напоминание о сбросе",
    "subscription_paid": "Оплата подписки",
    "promo": "Промокод",
    "referral_bonus": "Реферальный бонус",
    "referral_join": "Регистрация по приглашению",
    "reminder_done": "Напоминание отмечено",
    "reminder_later": "Напоминание отложено",
}


async def handle_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id, user.username or "")
    events = get_user_events(user.id, limit=15)
    text = format_history(events)
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Личный кабинет", callback_data="dashboard")],
        [menu_button()],
    ])

    if update.message:
        await hide_main_menu(update, context)
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await update.callback_query.message.edit_text(text, parse_mode="Markdown", reply_markup=keyboard)


def format_history(events) -> str:
    lines = ["📜 *История действий*", ""]
    if not events:
        lines.append("История пока пустая. Здесь появятся добавленные карты, обновления кэшбэка, подписка и промокоды.")
        return "\n".join(lines)

    for event_type, details, created_at in events:
        label = EVENT_LABELS.get(event_type, event_type)
        when = _format_dt(created_at)
        if details:
            lines.append(f"• *{md(label)}* — {md(details)}")
        else:
            lines.append(f"• *{md(label)}*")
        lines.append(f"  {when}")

    return "\n".join(lines)


def _format_dt(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError):
        return value or ""
