from collections import Counter
from datetime import date, datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackContext, ContextTypes

from handlers import active_cards, choose_card, history, notifications, subscription, templates, upcoming
from services.dates import next_reset_date
from services.db import (
    add_user,
    check_subscription,
    get_card_categories,
    get_notifications,
    get_user_cards,
    get_user_subscription_info,
)
from services.ui import hide_main_menu, percent_text


async def handle_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id, user.username or "")
    text, keyboard = build_dashboard(user.id)

    if update.message:
        await hide_main_menu(update, context)
        await update.message.reply_text(text, reply_markup=keyboard)
    else:
        await update.callback_query.message.edit_text(text, reply_markup=keyboard)


async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "dashboard":
        await handle_dashboard(update, context)
    elif data == "dashboard_search":
        await choose_card.prompt_category_search(update, context)
    elif data == "dashboard_cards":
        await active_cards.handle_active_cards(update, context)
    elif data == "dashboard_upcoming":
        await upcoming.handle_upcoming(update, context)
    elif data == "dashboard_notifications":
        await notifications.handle_notifications(update, context)
    elif data == "dashboard_subscription":
        await subscription.handle_subscription(update, context)
    elif data == "dashboard_history":
        await history.handle_history(update, context)
    elif data == "dashboard_templates":
        await templates.handle_templates(update, context)
    elif data == "dashboard_audit":
        text = build_settings_audit(query.from_user.id)
        await query.message.edit_text(text, reply_markup=_back_to_dashboard_keyboard())


def build_dashboard(user_id: int):
    status = check_subscription(user_id)
    raw_status, trial_end, paid_until = get_user_subscription_info(user_id)
    cards = get_user_cards(user_id)
    notifications_list = get_notifications(user_id)
    card_summaries = _collect_card_summaries(cards)

    lines = ["🏠 Личный кабинет", ""]
    lines.append(f"Доступ: {_format_subscription(status, raw_status, trial_end, paid_until)}")
    lines.append(f"Карт: {len(cards)}")
    lines.append(f"Категорий кэшбэка: {sum(len(item['categories']) for item in card_summaries)}")
    lines.append(f"Напоминаний: {len(notifications_list)}")
    lines.append("")

    lines.extend(_next_reset_lines(cards))
    lines.append("")
    lines.extend(_top_category_lines(card_summaries))
    lines.append("")
    lines.extend(_recommendation_lines(status, cards, notifications_list, card_summaries))

    return "\n".join(lines).strip(), _dashboard_keyboard(status, cards)


def _collect_card_summaries(cards):
    summaries = []
    for card_id, bank, card_name, day_of_month in cards:
        categories = get_card_categories(card_id)
        summaries.append({
            "card_id": card_id,
            "bank": bank,
            "card_name": card_name,
            "day_of_month": day_of_month,
            "categories": categories,
        })
    return summaries


def _format_subscription(status: str, raw_status: str, trial_end: datetime, paid_until: datetime) -> str:
    if status == "active":
        if paid_until:
            return f"активна до {paid_until.strftime('%d.%m.%Y')}"
        return "активна"
    if status == "trial":
        if trial_end:
            return f"триал до {trial_end.strftime('%d.%m.%Y')}"
        return "триал"
    if status == "checking_payment":
        return "оплата на проверке"
    if raw_status == "active" and paid_until:
        return f"истекла {paid_until.strftime('%d.%m.%Y')}"
    return "не активна"


def _next_reset_lines(cards):
    if not cards:
        return ["Ближайший сброс: добавьте карту, и я покажу дату."]

    today = date.today()
    resets = []
    for _, bank, card_name, day_of_month in cards:
        reset_at = next_reset_date(day_of_month, today)
        days_left = (reset_at - today).days
        resets.append((days_left, reset_at, bank, card_name))

    resets.sort(key=lambda item: item[0])
    lines = ["Ближайшие сбросы:"]
    for days_left, reset_at, bank, card_name in resets[:3]:
        if days_left == 0:
            when = "сегодня"
        elif days_left == 1:
            when = "завтра"
        else:
            when = f"через {days_left} дн."
        lines.append(f"• {reset_at.strftime('%d.%m')} ({when}) — {bank} / {card_name}")
    return lines


def _top_category_lines(card_summaries):
    items = []
    for card in card_summaries:
        for category, percent in card["categories"]:
            try:
                percent_value = float(percent)
            except (TypeError, ValueError):
                continue
            items.append((percent_value, category, card["bank"], card["card_name"]))

    if not items:
        return ["Лучшие категории: пока нет категорий."]

    items.sort(reverse=True, key=lambda item: item[0])
    lines = ["Лучшие категории:"]
    for percent, category, bank, card_name in items[:5]:
        lines.append(f"• {category}: {percent_text(percent)}% — {bank} / {card_name}")
    return lines


def _recommendation_lines(status, cards, notifications_list, card_summaries):
    recommendations = []
    empty_cards = [card for card in card_summaries if not card["categories"]]
    category_counter = Counter()
    for card in card_summaries:
        for category, _ in card["categories"]:
            category_counter[category] += 1

    if status not in ("active", "trial", "checking_payment"):
        recommendations.append("оформить подписку, чтобы снова пользоваться подбором")
    if not cards:
        recommendations.append("добавить первую карту")
    if empty_cards:
        recommendations.append(f"добавить категории для {len(empty_cards)} карт")
    if cards and not notifications_list:
        recommendations.append("включить напоминания о сбросах")
    if category_counter:
        popular = category_counter.most_common(1)[0][0]
        recommendations.append(f"проверить карту перед оплатой в категории «{popular}»")

    if not recommendations:
        recommendations.append("всё выглядит аккуратно, можно просто искать лучшую карту перед оплатой")

    lines = ["Что сделать дальше:"]
    for item in recommendations[:4]:
        lines.append(f"• {item}")
    return lines


def build_settings_audit(user_id: int) -> str:
    status = check_subscription(user_id)
    cards = get_user_cards(user_id)
    notifications_list = get_notifications(user_id)
    card_summaries = _collect_card_summaries(cards)
    empty_cards = [card for card in card_summaries if not card["categories"]]
    duplicate_categories = _duplicate_categories(card_summaries)

    lines = ["🧭 Аудит настроек", ""]
    lines.append(_check_line(status in ("active", "trial"), "Доступ к подбору карты активен"))
    lines.append(_check_line(bool(cards), "Добавлена хотя бы одна карта"))
    lines.append(_check_line(not empty_cards, "У всех карт есть категории кэшбэка"))
    lines.append(_check_line(bool(notifications_list), "Включены напоминания о сбросах"))
    lines.append(_check_line(not duplicate_categories, "Нет повторяющихся категорий внутри одной карты"))
    lines.append("")

    issues = []
    if status not in ("active", "trial"):
        issues.append("Оформите или продлите подписку.")
    if not cards:
        issues.append("Добавьте первую карту.")
    if empty_cards:
        names = ", ".join(f"{card['bank']} / {card['card_name']}" for card in empty_cards[:3])
        issues.append(f"Добавьте категории для карт: {names}.")
    if cards and not notifications_list:
        issues.append("Настройте напоминания, чтобы не забывать обновлять категории.")
    if duplicate_categories:
        issues.append("Проверьте повторяющиеся категории: " + "; ".join(duplicate_categories[:3]) + ".")

    if issues:
        lines.append("Что поправить:")
        lines.extend(f"• {item}" for item in issues)
    else:
        lines.append("Всё выглядит готовым: карты, категории и напоминания настроены.")

    return "\n".join(lines)


def _duplicate_categories(card_summaries):
    duplicates = []
    for card in card_summaries:
        names = [category.lower() for category, _ in card["categories"]]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            duplicates.append(f"{card['bank']} / {card['card_name']}: {', '.join(repeated)}")
    return duplicates


def _check_line(ok: bool, text: str) -> str:
    return f"{'✅' if ok else '⚠️'} {text}"


def _dashboard_keyboard(status, cards):
    rows = []
    if status in ("active", "trial") and cards:
        rows.append([InlineKeyboardButton("📌 Подобрать карту", callback_data="dashboard_search")])
    else:
        rows.append([InlineKeyboardButton("💳 Подписка", callback_data="dashboard_subscription")])

    rows.append([
        InlineKeyboardButton("💳 Мои карты", callback_data="dashboard_cards"),
        InlineKeyboardButton("⏳ Сбросы", callback_data="dashboard_upcoming"),
    ])
    rows.append([
        InlineKeyboardButton("🔔 Напоминания", callback_data="dashboard_notifications"),
        InlineKeyboardButton("📜 История", callback_data="dashboard_history"),
    ])
    rows.append([
        InlineKeyboardButton("📚 Шаблоны", callback_data="dashboard_templates"),
        InlineKeyboardButton("🧭 Проверить настройки", callback_data="dashboard_audit"),
    ])
    rows.append([
        InlineKeyboardButton("🆕 Добавить карту", callback_data="dashboard_add_card"),
        InlineKeyboardButton("♻️ Обновить кэшбэк", callback_data="dashboard_update_cashback"),
    ])
    rows.append([InlineKeyboardButton("🔄 Обновить кабинет", callback_data="dashboard")])
    rows.append([InlineKeyboardButton("🔙 В меню", callback_data="go_menu")])
    return InlineKeyboardMarkup(rows)


def _back_to_dashboard_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Личный кабинет", callback_data="dashboard")],
        [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")],
    ])
