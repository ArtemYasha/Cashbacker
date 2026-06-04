import logging
from telegram import Update
from telegram.ext import ContextTypes, CallbackContext
from services.db import add_user, add_user_event, check_subscription, record_referral, user_exists
from services.formatting import md
from services.ui import MAIN_MENU, main_menu_keyboard
from handlers import (
    choose_card, card_create, update_cashback,
    active_cards, notifications,
    about, subscription, upcoming, offers, dashboard, category_planner
)
from config import TRIAL_PERIOD_DAYS
from handlers import best_cards


logger = logging.getLogger(__name__)
MAIN_MENU_LABELS = {label for row in MAIN_MENU for label in row} | {
    "🔎 Найти категорию",
    "ℹ️ Инструкция и информация о боте",
}
FLOW_CONTROL_LABELS = {
    "➕ Добавить ещё категорию",
    "✅ Завершить",
}

async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or "пользователь"
    safe_username = md(username)
    context.user_data.pop("search_mode", None)
    context.user_data.pop("support_waiting_message", None)

    was_known = user_exists(user_id)
    add_user(user_id, username)
    if not was_known:
        add_user_event(user_id, "start", "Первый запуск бота")
        await _handle_referral_start(update, context, user_id)

    sub_status = check_subscription(user_id)

    text = (
        f"Привет, *{safe_username}*! Добро пожаловать в «Кэшбекер» 🙌\n\n"
        "Этот бот подскажет, какую карту выгоднее использовать для максимального кэшбэка, "
        "поможет выбрать выгодные категории по скриншотам, "
        "напомнит о сбросе категорий и поделится специальными предложениями от банков.\n\n"
        f"🎁 Твой пробный период длится *{TRIAL_PERIOD_DAYS} дней*.\n"
        "Затем подписка будет стоить *149₽/мес*.\n\n"
        "Если хочешь узнать подробнее о возможностях бота или написать в поддержку — нажми *ℹ️ Помощь и поддержка*\n\n"
        "Пожалуйста, выбери нужный пункт в меню внизу 👇"
    )

    kb = main_menu_keyboard()

    if update.message:
        # пользователь набрал /start
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    else:
        # пришли через callback_data="go_menu"
        query = update.callback_query
        # 1) Скрываем старое сообщение (edit_text)
        await query.message.edit_text("Возвращаемся в главное меню...")

        # 2) Отправляем новое сообщение с главной клавиатурой
        await context.bot.send_message(
            chat_id=query.from_user.id,
            text=text,
            parse_mode="Markdown",
            reply_markup=kb
        )

async def handle_menu_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()

    if text in FLOW_CONTROL_LABELS:
        return

    if context.user_data.get("support_waiting_message") and text not in MAIN_MENU_LABELS:
        await about.handle_support_message(update, context)
        return
    if context.user_data.get("support_waiting_message"):
        context.user_data.pop("support_waiting_message", None)

    if context.user_data.get('in_conversation'):
        return

    if text in ("📌 Выбрать карту для оплаты", "🔎 Найти категорию"):
        await choose_card.prompt_category_search(update, context)
        return

    if text == "♻️ Обновить категории кэшбэка":
        context.user_data.pop("search_mode", None)
        return

    if text == category_planner.MENU_LABEL:
        context.user_data.pop("search_mode", None)
        return

    menu_actions = {
        "🏠 Личный кабинет": dashboard.handle_dashboard,
        "🆕 Добавить новую карту": card_create.handle_add_card,
        "🗂 Все добавленные карты": active_cards.handle_active_cards,
        "⏳ Скоро сбросится": upcoming.handle_upcoming,
        "🔔 Настроить уведомления": notifications.handle_notifications,
        "🎁 Спецпредложения": offers.handle_offers,
        "🔥 Оформить выгодную карту": best_cards.handle_best_cards_menu,
        "ℹ️ Помощь и поддержка": about.handle_about,
        "ℹ️ Инструкция и информация о боте": about.handle_about,
        "💳 Моя подписка": subscription.handle_subscription,
    }
    action = menu_actions.get(text)
    if action:
        context.user_data.pop("search_mode", None)
        await action(update, context)
        return

    await choose_card.handle_category_text_search(update, context, search_mode=True)


async def handle_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "*Кэшбекер: быстрые команды*\n\n"
        "/dashboard — личный кабинет и сводка по картам\n"
        "/menu — открыть главное меню\n"
        "/choose_card — выбрать лучшую карту\n"
        "/category_plan — выбрать выгодные категории по скриншотам\n"
        "/find категория — найти карту по тексту\n"
        "/upcoming — ближайшие сбросы кэшбэка\n"
        "/offers — спецпредложения\n"
        "/notifications — напоминания\n"
        "/history — история действий\n"
        "/templates — шаблоны популярных карт\n"
        "/promo CODE — активировать промокод\n"
        "/ref — ваша реферальная ссылка\n"
        "/about — помощь и поддержка\n"
        "/delete_me — удалить свои данные\n"
        "/cancel — отменить текущий сценарий\n"
    )
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=main_menu_keyboard())


async def _handle_referral_start(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int):
    if not context.args:
        return

    start_arg = context.args[0]
    if not start_arg.startswith("ref_"):
        return

    try:
        inviter_id = int(start_arg.split("_", 1)[1])
    except (IndexError, ValueError):
        return

    if record_referral(inviter_id, user_id):
        try:
            await context.bot.send_message(
                chat_id=inviter_id,
                text="🎉 По вашей ссылке зарегистрировался новый пользователь. Бонус к подписке уже начислен."
            )
        except Exception as exc:
            logger.warning("Не удалось отправить реферальное уведомление %s: %s", inviter_id, exc)


async def handle_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Готово, текущее действие отменено.", reply_markup=main_menu_keyboard())


async def handle_callback(update: Update, context: CallbackContext):
    # Если callback_data="go_menu"
    query = update.callback_query
    await query.answer()
    await handle_start(update, context)
