import logging
from datetime import datetime

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes

from config import ADMIN_POSTS_CHAT_ID
from services.admin import is_admin_command_query, is_admin_command_update, reject_admin_action
from services.db import add_offer, delete_offer, get_offer_categories, get_offers
from services.synonyms import find_main_category
from services.ui import format_offer, hide_main_menu, menu_button

logger = logging.getLogger(__name__)


async def handle_offers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await hide_main_menu(update, context)

    query_text = " ".join(context.args).strip() if getattr(context, "args", None) else ""
    if query_text:
        category = find_main_category(query_text)
        await _show_offers(update, context, category=category)
        return

    categories = get_offer_categories()
    if not categories:
        await _reply(
            update,
            "Пока нет активных спецпредложений.",
            reply_markup=InlineKeyboardMarkup([[menu_button()]])
        )
        return

    mapping = {str(idx): category for idx, category in enumerate(categories)}
    context.user_data["offer_category_mapping"] = mapping

    buttons = [
        [InlineKeyboardButton(category, callback_data=f"offer_category_{idx}")]
        for idx, category in enumerate(categories)
    ]
    buttons.append([InlineKeyboardButton("Показать все", callback_data="offers_all")])
    buttons.append([menu_button()])
    await _reply(update, "🎁 Выберите категорию спецпредложений:", reply_markup=InlineKeyboardMarkup(buttons))


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "offers_menu":
        await handle_offers(update, context)
    elif data == "offers_all":
        await _show_offers(update, context)
    elif data.startswith("offer_category_"):
        idx = data.split("_")[-1]
        category = context.user_data.get("offer_category_mapping", {}).get(idx)
        if not category:
            await query.message.edit_text("❌ Категория не найдена.")
            return
        await _show_offers(update, context, category=category)
    elif data.startswith("admin_offer_delete_"):
        if not is_admin_command_query(query, ADMIN_POSTS_CHAT_ID):
            await reject_admin_action(query)
            return
        offer_id = int(data.split("_")[-1])
        ok = delete_offer(offer_id)
        await query.message.edit_text("✅ Оффер удалён." if ok else "❌ Оффер не найден.")


async def cmd_add_offer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, ADMIN_POSTS_CHAT_ID):
        return

    raw = update.message.text.partition(" ")[2].strip()
    parts = [part.strip() for part in raw.split("|")]
    if len(parts) < 6:
        await update.message.reply_text(
            "Формат:\n"
            "/addoffer банк | карта | категория | процент | до YYYY-MM-DD | описание | ссылка"
        )
        return

    bank, card_name, category_raw, percent_raw, valid_until, description = parts[:6]
    link = parts[6] if len(parts) > 6 else ""
    try:
        percent = float(percent_raw.replace(",", "."))
        datetime.strptime(valid_until, "%Y-%m-%d")
    except ValueError:
        await update.message.reply_text("Процент должен быть числом, дата — в формате YYYY-MM-DD.")
        return

    category = find_main_category(category_raw)
    offer_id = add_offer(bank, card_name, category, percent, valid_until, description, link)
    await update.message.reply_text(f"✅ Спецпредложение #{offer_id} добавлено.")


async def cmd_list_offers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, ADMIN_POSTS_CHAT_ID):
        return

    offers = get_offers(only_active=False, limit=20)
    if not offers:
        await update.message.reply_text("Спецпредложений пока нет.")
        return

    lines = ["Последние спецпредложения:"]
    buttons = []
    for offer in offers:
        offer_id, bank, card_name, category, percent, valid_until, description, link = offer
        lines.append(f"#{offer_id}: {bank} / {card_name} / {category} / {percent}% до {valid_until}")
        buttons.append([InlineKeyboardButton(f"Удалить #{offer_id}", callback_data=f"admin_offer_delete_{offer_id}")])

    await update.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))


async def cmd_delete_offer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, ADMIN_POSTS_CHAT_ID):
        return

    if not context.args:
        await update.message.reply_text("Использование: /deloffer <id>")
        return

    try:
        offer_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ID должен быть числом.")
        return

    ok = delete_offer(offer_id)
    await update.message.reply_text("✅ Оффер удалён." if ok else "❌ Оффер не найден.")


async def _show_offers(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str = None):
    offers = get_offers(category=category, limit=10)
    if not offers:
        text = f"По категории «{category}» активных предложений нет." if category else "Активных предложений нет."
    else:
        title = f"🎁 *Спецпредложения: {category}*" if category else "🎁 *Спецпредложения:*"
        text = title + "\n\n" + "\n\n".join(format_offer(offer) for offer in offers)

    buttons = [[InlineKeyboardButton("Выбрать категорию", callback_data="offers_menu")], [menu_button()]]
    await _reply(update, text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))


async def _reply(update: Update, text: str, **kwargs):
    if update.message:
        await update.message.reply_text(text, **kwargs)
    else:
        await update.callback_query.message.edit_text(text, **kwargs)
