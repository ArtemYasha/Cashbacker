import logging
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from telegram.ext import ContextTypes
from services.db import (
    card_belongs_to_user,
    check_subscription,
    get_user_cards,
    notification_belongs_to_user,
    set_notification,
    get_notifications,
    remove_notification,
)
from config import NOTIFICATION_TIMES
from services.ui import hide_main_menu

logger = logging.getLogger(__name__)

# ------------------------------
# 1) Главный хендлер уведомлений
# ------------------------------
async def handle_notifications(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Позволяет пользователю настроить напоминания.
    Может вызываться командой (/notifications) или callback_data="notifications".
    """
    user_id = update.effective_user.id
    sub_status = check_subscription(user_id)
    if sub_status not in ("active", "trial"):
        if update.message:
            # Вызывается командой (/notifications)
            await update.message.reply_text("❌ Подписка неактивна. Для доступа к уведомлениям, оформите подписку в «💳 Моя подписка»."
)
        else:
            # Или нажали кнопку (callback_data="notifications")
            await update.callback_query.message.edit_text("❌ Подписка неактивна. Для доступа к уведомлениям, оформите подписку в «💳 Моя подписка»."
)
        return

    # Получаем список карт
    cards = get_user_cards(user_id)
    if not cards:
        msg_text = (
            "⚠️ У вас пока нет добавленных карт.\nНажмите «🆕 Добавить новую карту»."
        )
        if update.message:
            await update.message.reply_text(msg_text)
        else:
            await update.callback_query.message.edit_text(msg_text)
        return

    # Формируем список карт
    buttons = []
    for (card_id, bank, card_name, day_of_month) in cards:
        btn_txt = f"{bank} - {card_name} (до {day_of_month}-го числа)"
        buttons.append([InlineKeyboardButton(btn_txt, callback_data=f"set_notif_{card_id}")])

    # Доп. кнопки
    buttons.append([InlineKeyboardButton("📅 Посмотреть активные напоминания", callback_data="view_notifications")])
    buttons.append([InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")])

    markup = InlineKeyboardMarkup(buttons)

    if update.message:
        await hide_main_menu(update, context)
        await update.message.reply_text(
            "📅 Выберите карту, для которой хотите настроить напоминание:",
            reply_markup=markup
        )
    else:
        await update.callback_query.message.edit_text(
            "📅 Выберите карту, для которой хотите настроить напоминание:",
            reply_markup=markup
        )

# -------------------------------------------------------------
# 2) Просмотр всех напоминаний
# -------------------------------------------------------------
async def handle_view_notifications(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Показывает пользователю список активных напоминаний.
    """
    query = update.callback_query
    if not query:
        return

    await query.answer()
    user_id = query.from_user.id

    notifs = get_notifications(user_id)
    if not notifs:
        await query.message.edit_text("❌ У вас нет активных напоминаний.")
        return

    text = "🔔 Ваши активные напоминания:\n"
    buttons = []
    for (notif_id, card_name, days, bank) in notifs:
        text += f"📅 {bank}, {card_name}: за {days} дн.\n"
        # Кнопка удалить конкретное уведомление
        btn_txt = f"❌ Удалить ({bank}, {card_name} - {days} дн.)"
        buttons.append([InlineKeyboardButton(btn_txt, callback_data=f"confirm_delete_notif_{notif_id}")])

    # Добавляем кнопку "Вернуться к выбору карты" и "Вернуться в меню"
    buttons.append([
        InlineKeyboardButton("🔙 Вернуться к списку", callback_data="notifications"),
        InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")
    ])

    await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons))

# -------------------------------------------------------------
# 3) Выбор карты (set_notif_)
# -------------------------------------------------------------
async def handle_set_notification(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Запрашивает, за сколько дней до сброса напоминать.
    """
    query = update.callback_query
    if not query:
        return

    await query.answer()
    parts = query.data.split("_")  # ["set", "notif", "<card_id>"]
    card_id = int(parts[2])
    if not card_belongs_to_user(query.from_user.id, card_id):
        await query.message.edit_text("❌ Карта не найдена или недоступна.")
        return

    # Формируем кнопки с вариантами NOTIFICATION_TIMES
    btns = []
    for days in NOTIFICATION_TIMES:
        # confirm_notif_<card_id>_<days>
        cb_data = f"confirm_notif_{card_id}_{days}"
        btns.append([InlineKeyboardButton(f"📅 за {days}", callback_data=cb_data)])

    # Кнопка "Назад" -> вернёт к списку всех карт (то есть callback_data="notifications")
    btns.append([InlineKeyboardButton("🔙 Назад", callback_data="notifications")])

    await query.message.edit_text(
        "📅 За сколько дней до сброса напоминать?\n\n"
        "✔️ Вы можете поставить несколько напоминаний на одну карту.\n"
        "❗️ Выберите (за 0), если хотите получить напоминание в день сброса.",
        reply_markup=InlineKeyboardMarkup(btns)
    )

# -------------------------------------------------------------
# 4) Подтверждение выбора (confirm_notif_)
# -------------------------------------------------------------
async def handle_confirm_notification(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return

    await query.answer()
    data = query.data  # Например: "confirm_notif_123_0"
    parts = data.split("_")  # ["confirm", "notif", "<card_id>", "<days>"]
    card_id = int(parts[2])
    days_before = int(parts[3])

    user_id = query.from_user.id
    created = set_notification(user_id, card_id, days_before)
    logger.info(f"✅ Напоминание обработано: user_id={user_id}, card_id={card_id}, за {days_before} дней")

    if created:
        text = (
            f"✅ Напоминание установлено за {days_before} дней до сброса кэшбэка.\n"
            "Вы можете добавить ещё одно или вернуться в меню."
        )
    else:
        text = "ℹ️ Такое напоминание уже существует или карта недоступна."

    await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Добавить ещё", callback_data="notifications")],
        [InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")]
    ]))

# -------------------------------------------------------------
# 5) Подтверждение удаления (confirm_delete_notif_)
# -------------------------------------------------------------
async def handle_confirm_delete_notification(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return

    await query.answer()
    parts = query.data.split("_")  # ["confirm", "delete", "notif", "<notif_id>"]
    notif_id = int(parts[3])
    if not notification_belongs_to_user(query.from_user.id, notif_id):
        await query.message.edit_text("❌ Напоминание не найдено или недоступно.")
        return

    btns = [
        [InlineKeyboardButton("✅ Да, удалить", callback_data=f"delete_notif_{notif_id}")],
        [InlineKeyboardButton("❌ Отмена", callback_data="view_notifications")]
    ]
    text = "⚠️ Вы уверены, что хотите удалить это напоминание?"
    await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(btns))

# -------------------------------------------------------------
# 6) Удаляем уведомление (delete_notif_)
# -------------------------------------------------------------
async def handle_delete_notification(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return

    await query.answer()
    parts = query.data.split("_")  # ["delete", "notif", "<notif_id>"]
    notif_id = int(parts[2])

    deleted = remove_notification(notif_id, query.from_user.id)
    logger.info(f"❌ Удаление напоминания: user_id {query.from_user.id}, notif_id {notif_id}, deleted={deleted}")

    if not deleted:
        await query.message.edit_text("❌ Напоминание не найдено или уже удалено.")
        return

    await query.message.edit_text(
        "✅ Напоминание удалено.",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")]
        ])
    )

# -------------------------------------------------------------
# 7) Обработчик колбэков (inline-кнопок)
# -------------------------------------------------------------
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Обрабатывает все callback_data, относящиеся к уведомлениям:
    - "notifications"
    - "view_notifications"
    - "set_notif_<card_id>"
    - "confirm_notif_<card_id>_<days>"
    - "confirm_delete_notif_<notif_id>"
    - "delete_notif_<notif_id>"
    - "go_menu"
    """
    query = update.callback_query
    if not query:
        return

    await query.answer()
    data = query.data

    if data == "notifications":
        await handle_notifications(update, context)

    elif data == "view_notifications":
        await handle_view_notifications(update, context)

    elif data.startswith("set_notif_"):
        await handle_set_notification(update, context)

    elif data.startswith("confirm_notif_"):
        await handle_confirm_notification(update, context)

    elif data.startswith("confirm_delete_notif_"):
        await handle_confirm_delete_notification(update, context)

    elif data.startswith("delete_notif_"):
        await handle_delete_notification(update, context)

    elif data == "go_menu":
        from handlers.start import handle_start
        await handle_start(update, context)
