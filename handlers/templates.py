from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from services.admin import ADMIN_CHAT_IDS, is_admin_update
from services.category_import import parse_cashback_text
from services.db import (
    add_card,
    add_card_template,
    add_category,
    add_user,
    add_user_event,
    check_subscription,
    get_card_template,
    get_card_templates,
    get_last_card_id,
)
from services.formatting import md
from services.ui import hide_main_menu, menu_button


async def handle_templates(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id, user.username or "")
    rows = get_card_templates(limit=12)
    text = format_templates(rows)
    if update.effective_chat and update.effective_chat.type == "private":
        keyboard = _templates_keyboard(rows)
    else:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("Админ-панель", callback_data="admin_panel")]
        ])

    if update.message:
        await hide_main_menu(update, context)
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await update.callback_query.message.edit_text(text, parse_mode="Markdown", reply_markup=keyboard)


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        template_id = int(query.data.rsplit("_", 1)[1])
    except (IndexError, ValueError):
        await query.message.edit_text("Не удалось определить шаблон.")
        return

    user = query.from_user
    add_user(user.id, user.username or "")
    if check_subscription(user.id) not in ("active", "trial"):
        await query.message.edit_text(
            "❌ Подписка не активна. Шаблоны можно добавить после оформления подписки.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("💳 Подписка", callback_data="subscription")],
                [menu_button()],
            ])
        )
        return

    template = get_card_template(template_id)
    if not template:
        await query.message.edit_text("Шаблон не найден.", reply_markup=InlineKeyboardMarkup([[menu_button()]]))
        return

    _, bank, card_name, day, categories_text, _ = template
    parsed = parse_cashback_text(categories_text or "")
    add_card(user.id, bank, card_name, day)
    card_id = get_last_card_id(user.id)
    for item in parsed:
        add_category(card_id, item.category, item.percent)

    add_user_event(user.id, "card_added", f"{bank} / {card_name}: шаблон #{template_id}")
    lines = [
        "✅ *Карта добавлена по шаблону*",
        "",
        f"🏦 {md(bank)}",
        f"💳 {md(card_name)}",
        f"📅 Сброс: {day}-го",
        "",
        "Категории:",
    ]
    if parsed:
        lines.extend(f"• {md(item.category)}: {item.percent}%" for item in parsed)
    else:
        lines.append("• шаблон без распознанных категорий, добавьте их вручную")

    await query.message.edit_text(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✏️ Редактировать", callback_data=f"edit_card_{card_id}")],
            [InlineKeyboardButton("🏠 Личный кабинет", callback_data="dashboard")],
            [menu_button()],
        ])
    )


async def cmd_add_template(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    raw = update.message.text.partition(" ")[2].strip()
    parts = [part.strip() for part in raw.split("|")]
    if len(parts) != 4:
        await update.message.reply_text(
            "Используйте:\n/addtemplate банк | карта | день | категория 1%\\nкатегория 2%"
        )
        return

    bank, card_name, day_text, categories_text = parts
    try:
        day = int(day_text)
        if not 1 <= day <= 31:
            raise ValueError
    except ValueError:
        await update.message.reply_text("День сброса должен быть числом от 1 до 31.")
        return

    template_id = add_card_template(bank, card_name, day, categories_text)
    await update.message.reply_text(f"✅ Шаблон #{template_id} добавлен.")


def format_templates(rows) -> str:
    lines = ["📚 *Шаблоны карт*", ""]
    if not rows:
        lines.append("Шаблонов пока нет.")
        return "\n".join(lines)

    lines.append("Это быстрые ориентиры, чтобы легче заполнить карту и не вспоминать всё с нуля.")
    lines.append("")

    for template_id, bank, card_name, day, categories_text, _ in rows:
        lines.append(f"*#{template_id} {md(bank)} — {md(card_name)}*")
        lines.append(f"Сброс: {day}-го")
        if categories_text:
            for item in categories_text.splitlines()[:5]:
                item = item.strip()
                if item:
                    lines.append(f"• {md(item)}")
        lines.append("")

    return "\n".join(lines).strip()


def _templates_keyboard(rows) -> InlineKeyboardMarkup:
    buttons = []
    for template_id, bank, card_name, _, _, _ in rows[:10]:
        buttons.append([
            InlineKeyboardButton(f"➕ {bank} / {card_name}", callback_data=f"template_add_{template_id}")
        ])
    buttons.extend([
        [InlineKeyboardButton("🆕 Добавить карту вручную", callback_data="dashboard_add_card")],
        [InlineKeyboardButton("🏠 Личный кабинет", callback_data="dashboard")],
        [menu_button()],
    ])
    return InlineKeyboardMarkup(buttons)
