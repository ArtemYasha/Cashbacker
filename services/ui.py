from datetime import date

from telegram import InlineKeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove

from services.formatting import md


MAIN_MENU = [
    ["🏠 Личный кабинет"],
    ["📌 Выбрать карту для оплаты"],
    ["🧠 Выбрать выгодные категории"],
    ["🆕 Добавить новую карту", "♻️ Обновить категории кэшбэка"],
    ["🗂 Все добавленные карты", "⏳ Скоро сбросится"],
    ["🔔 Настроить уведомления", "🎁 Спецпредложения"],
    ["🔥 Оформить выгодную карту", "ℹ️ Помощь и поддержка"],
    ["💳 Моя подписка"],
]


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(MAIN_MENU, resize_keyboard=True)


def remove_menu_keyboard() -> ReplyKeyboardRemove:
    return ReplyKeyboardRemove()


async def hide_main_menu(update, context=None):
    chat = getattr(update, "effective_chat", None)
    if not chat or getattr(chat, "type", None) != "private":
        return

    try:
        if update.message:
            notice = await update.message.reply_text(
                "Открываю раздел...",
                reply_markup=remove_menu_keyboard()
            )
        elif context and update.callback_query:
            notice = await context.bot.send_message(
                chat_id=update.effective_user.id,
                text="Открываю раздел...",
                reply_markup=remove_menu_keyboard()
            )
        else:
            return
    except Exception:
        return

    try:
        await notice.delete()
    except Exception:
        pass


def menu_button(text: str = "🔙 В меню") -> InlineKeyboardButton:
    return InlineKeyboardButton(text, callback_data="go_menu")


def percent_text(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return str(int(number))
    return str(number).rstrip("0").rstrip(".")


def format_card_details(bank: str, card_name: str, day_of_month: int, categories) -> str:
    if categories:
        category_lines = [
            f"• *{md(category)}* — {percent_text(percent)}%"
            for category, percent in categories
        ]
    else:
        category_lines = ["• категорий пока нет"]

    return (
        f"💳 *{md(card_name)}*\n"
        f"🏦 {md(bank)}\n"
        f"📅 Сброс категорий: *{day_of_month}-го числа*\n\n"
        "*Категории кэшбэка:*\n"
        + "\n".join(category_lines)
    )


def format_best_card_result(category: str, cards) -> str:
    lines = [f"✅ Лучшие карты для категории *{md(category)}*:", ""]
    for bank, card_name, percent in cards:
        lines.append(f"• {md(bank)} — {md(card_name)}: *{percent_text(percent)}%*")
    return "\n".join(lines)


def format_reset_line(reset_at: date, bank: str, card_name: str, day_of_month: int) -> str:
    days_left = (reset_at - date.today()).days
    if days_left == 0:
        when = "сегодня"
    elif days_left == 1:
        when = "завтра"
    else:
        when = f"через {days_left} дн."

    return f"• *{reset_at.strftime('%d.%m')}* ({when}) — {md(bank)} / {md(card_name)}, сброс {day_of_month}-го"


def format_offer(offer) -> str:
    offer_id, bank, card_name, category, percent, valid_until, description, link = offer
    lines = [
        f"🎁 *#{offer_id} {md(bank)} — {md(card_name)}*",
        f"Категория: *{md(category)}*",
        f"Кэшбэк: *{percent_text(percent)}%*",
    ]
    if valid_until:
        lines.append(f"Действует до: *{md(valid_until)}*")
    if description:
        lines.append(md(description))
    if link:
        lines.append(md(link))
    return "\n".join(lines)
