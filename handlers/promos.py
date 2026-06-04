from datetime import datetime

from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from services.admin import ADMIN_CHAT_IDS, is_admin_update
from services.db import (
    add_user,
    create_promo_code,
    get_promo_codes,
    get_referral_stats,
    redeem_promo_code,
)
from services.formatting import md
from services.ui import hide_main_menu, menu_button


async def handle_promo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id, user.username or "")
    code = " ".join(context.args).strip()

    if update.message:
        await hide_main_menu(update, context)

    if not code:
        await update.message.reply_text(
            "Введите промокод так: `/promo CODE`",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[menu_button()]])
        )
        return

    ok, message, _ = redeem_promo_code(user.id, code)
    prefix = "✅" if ok else "❌"
    await update.message.reply_text(
        f"{prefix} {md(message)}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[menu_button()]])
    )


async def handle_referral(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id, user.username or "")
    if update.message:
        await hide_main_menu(update, context)

    bot_info = await context.bot.get_me()
    link = f"https://t.me/{bot_info.username}?start=ref_{user.id}"
    stats = get_referral_stats(user.id)

    text = (
        "🤝 *Приглашения*\n\n"
        "Дайте ссылку другу. Когда новый пользователь зайдёт по ней, вы получите бонус к подписке.\n\n"
        f"`{link}`\n\n"
        f"Приглашено: *{stats['count']}*"
    )
    await update.message.reply_text(
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[menu_button()]])
    )


async def cmd_add_promo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    if len(context.args) < 2:
        await update.message.reply_text("Используйте: /addpromo CODE DAYS [LIMIT]\nLIMIT можно не указывать.")
        return

    code = context.args[0]
    try:
        days = int(context.args[1])
        limit = int(context.args[2]) if len(context.args) > 2 else None
    except ValueError:
        await update.message.reply_text("DAYS и LIMIT должны быть числами.")
        return

    if create_promo_code(code, days, limit):
        limit_text = f", лимит {limit}" if limit else ""
        await update.message.reply_text(f"✅ Промокод {code.upper()} создан: +{days} дней{limit_text}.")
    else:
        await update.message.reply_text("❌ Не удалось создать промокод. Возможно, код уже существует.")


async def cmd_promos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, ADMIN_CHAT_IDS):
        return

    await update.message.reply_text(format_promos(get_promo_codes(limit=20)))


def format_promos(rows) -> str:
    lines = ["Промокоды", ""]
    if not rows:
        lines.append("Промокодов пока нет. Создать: /addpromo CODE DAYS [LIMIT]")
        return "\n".join(lines)

    for code, days, max_uses, used_count, is_active, created_at in rows:
        limit = "без лимита" if max_uses is None else f"{used_count}/{max_uses}"
        status = "активен" if is_active else "выключен"
        lines.append(f"• {code}: +{days} дн., {limit}, {status}, {_short_dt(created_at)}")

    return "\n".join(lines)


def _short_dt(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%d.%m %H:%M")
    except (TypeError, ValueError):
        return value or ""
