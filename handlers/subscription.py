import logging
from datetime import datetime
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from telegram.ext import ContextTypes

from config import PAYMENT_DETAILS, SUBSCRIPTION_PRICE, ADMIN_PAYMENTS_CHAT_ID
from services.db import (
    check_subscription,
    create_payment_request,
    get_open_payment_request,
    get_payment_request,
    get_payment_requests,
    mark_payment_request_checking,
    set_payment_request_status,
    add_user_event,
    update_subscription,
    connect,
)
from services.formatting import md
from services.ui import hide_main_menu
from services.admin import is_admin_command_query, is_admin_command_update, reject_admin_action

logger = logging.getLogger(__name__)

# Карта скидок: количество_месяцев -> процент_скидки (0.1 = 10%)
DISCOUNT_MAP = {
    1: 0.00,  # нет скидки
    3: 0.10,  # 10%
    6: 0.15,  # 15%
    12: 0.20, # 20%
}

STATUS_LABELS = {
    "pending": "ожидает чека",
    "checking": "на проверке",
    "approved": "подтверждена",
    "rejected": "отклонена",
    "cancelled": "отменена",
}


#
# ================================
#   ГЛАВНЫЙ ХЕНДЛЕР / ПОДПИСКА
# ================================
#
async def handle_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Показывает текущее состояние подписки, кнопки 'Оплатить', 'Продлить' и т.д.
    """
    user_id = update.effective_user.id
    if update.message:
        await hide_main_menu(update, context)

    status = _get_full_sub_status(user_id)

    if status == "checking_payment":
        text = (
            "🕒 Ваша оплата проверяется администратором.\n"
            "Ожидайте, скоро статус подписки обновится."
        )
        buttons = [[InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")]]

    elif status in ("active", "trial"):
        paid_until, trial_end, _ = _get_user_dates(user_id)
        now = datetime.now()

        if paid_until and paid_until > now:
            # Подписка уже оплачена до paid_until
            date_str = paid_until.strftime("%d.%m.%Y")
            text = (
                f"✅ Подписка активна до *{date_str}*.\n\n"
                "Хотите продлить подписку заранее?"
            )
            buttons = [[InlineKeyboardButton("🔄 Продлить подписку", callback_data="subscribe_pay")]]
        else:
            # Проверяем, не в пробном ли периоде
            if trial_end and trial_end > now:
                t_str = trial_end.strftime("%d.%m.%Y")
                text = (
                    f"🎁 Ваш пробный период действует до *{t_str}*.\n\n"
                    f"После этого подписка — {SUBSCRIPTION_PRICE}₽/мес."
                )
                buttons = [[InlineKeyboardButton("🔄 Оплатить подписку", callback_data="subscribe_pay")]]
            else:
                # Считаем подписку неактивной
                text = "Неизвестное состояние, но считаем подписку неактивной."
                buttons = [[InlineKeyboardButton("✅ Оплатить подписку", callback_data="subscribe_pay")]]

    else:
        # inactive
        text = (
            f"❌ Подписка не активна.\n"
            f"Текущий тариф: {SUBSCRIPTION_PRICE}₽/мес.\n\n"
            "Хотите оплатить?"
        )
        buttons = [[InlineKeyboardButton("✅ Оплатить подписку", callback_data="subscribe_pay")]]

    # Общая кнопка «вернуться в меню»
    buttons.append([InlineKeyboardButton("🔙 Вернуться в меню", callback_data="go_menu")])

    # Отправляем результат
    if update.message:
        # если вызвали командой /subscribe
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))
    else:
        # если это callback_data="subscription"
        await update.callback_query.message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))


async def cmd_list_payments(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, ADMIN_PAYMENTS_CHAT_ID):
        return

    status = context.args[0] if context.args else None
    if status == "all":
        status = None

    payments = get_payment_requests(status=status, limit=20)
    if not payments:
        await update.message.reply_text("Заявок на оплату пока нет.")
        return

    lines = ["Последние заявки на оплату:"]
    buttons = []
    for request_id, user_id, months, price, payment_status, receipt_file_id, created_at, updated_at in payments:
        label = STATUS_LABELS.get(payment_status, payment_status)
        lines.append(f"#{request_id}: user {user_id}, {months} мес., {price}₽ — {label}")
        if payment_status in ("pending", "checking"):
            buttons.append([
                InlineKeyboardButton(f"✅ #{request_id}", callback_data=f"approve_payment_{request_id}"),
                InlineKeyboardButton(f"❌ #{request_id}", callback_data=f"reject_payment_{request_id}")
            ])

    await update.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons) if buttons else None)


#
# ================================
#   ОБРАБОТКА КНОПОК (callback)
# ================================
#
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Обрабатывает все callback_data, связанные с подпиской:
      - 'subscription'
      - 'subscribe_pay'
      - 'subscribe_duration_<n>'
      - 'confirm_payment'
      - 'approve_payment_<user_id>'
      - 'reject_payment_<user_id>'
      - 'reject_reason_<user_id>_<reason>'
    """
    query = update.callback_query
    data = query.data
    user_id = query.from_user.id

    await query.answer()

    if data.startswith(("approve_payment_", "reject_payment_", "reject_reason_")):
        if not is_admin_command_query(query, ADMIN_PAYMENTS_CHAT_ID):
            await reject_admin_action(query)
            return

    if data == "subscription":
        await handle_subscription(query, context)

    elif data == "subscribe_pay":
        # Показываем варианты (1,3,6,12 месяцев)
        await _ask_subscription_duration(query)

    elif data.startswith("subscribe_duration_"):
        # Пользователь выбрал конкретное количество месяцев
        months_str = data.split("_")[-1]
        months = int(months_str)
        await _show_payment_details(query, context, months)

    elif data == "confirm_payment":
        # «Я оплатил» -> просим прислать фото (чека)
        if not get_open_payment_request(user_id):
            await query.message.edit_text(
                "❌ Не нашёл активную заявку на оплату. Пожалуйста, выберите срок подписки заново."
            )
            return

        await query.message.reply_text("📸 Пришлите скриншот оплаты.")
        _set_user_status(user_id, "checking_payment")
        await query.message.edit_text("Ожидаю скриншот...")

    elif data.startswith("approve_payment_"):
        # Админ подтверждает оплату
        parts = data.split("_")  # ["approve", "payment", "<request_id>"]
        request_id = int(parts[2])
        await _approve_payment(query, context, request_id)

    elif data.startswith("reject_payment_"):
        # Админ отклоняет оплату
        parts = data.split("_")  # ["reject", "payment", "<request_id>"]
        request_id = int(parts[2])
        await _ask_reject_reason(query, context, request_id)

    elif data.startswith("reject_reason_"):
        # Выбрана причина отклонения
        parts = data.split("_")  # ["reject", "reason", "<request_id>", "<code>"]
        request_id = int(parts[2])
        code = parts[3]
        reason_text = {
            "fraud": "Фейковый чек",
            "not_received": "Платёж не поступил",
            "other": "Не указана"
        }.get(code, "Не указана")
        await _reject_payment(query, context, request_id, reason_text)


#
# ====================================
#   ПОЛУЧЕНИЕ СКРИНШОТА (чека)
# ====================================
#
async def handle_payment_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Пользователь отправляет скриншот.
    Если subscription_status='checking_payment', пересылаем админу с данными.
    """
    user_id = update.effective_user.id
    sub_status = _get_sub_status(user_id)
    if sub_status != "checking_payment":
        # Игнорируем, если не ждем оплаты
        return

    payment_request = get_open_payment_request(user_id)
    if not payment_request:
        await update.message.reply_text(
            "❌ Не нашёл активную заявку на оплату. Выберите срок подписки заново в разделе «💳 Моя подписка»."
        )
        _set_user_status(user_id, "inactive")
        return

    photo_file_id = update.message.photo[-1].file_id
    username = update.effective_user.username or f"user_{user_id}"
    request_id, _, months, price, _, _, _, _ = payment_request
    mark_payment_request_checking(request_id, photo_file_id)

    # Сообщаем пользователю, что чек получен
    await update.message.reply_text("✅ Ваш чек получен! Ожидайте подтверждения от администратора.")

    # Формируем сообщение для админа
    caption = (
        f"📩 Оплата от @{username} (ID: {user_id}).\n"
        f"Заявка: #{request_id}\n"
        f"Тариф: {months} мес.  Сумма: {price}₽\n\n"
        "Подтвердить или отклонить?"
    )
    buttons = [
        [
            InlineKeyboardButton("✅ Подтвердить", callback_data=f"approve_payment_{request_id}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"reject_payment_{request_id}")
        ]
    ]

    # Отправляем админу
    await context.bot.send_photo(
        chat_id=ADMIN_PAYMENTS_CHAT_ID,
        photo=photo_file_id,
        caption=caption,
        reply_markup=InlineKeyboardMarkup(buttons)
    )


#
# ====================================
#   ФУНКЦИИ ПРЕДЛОЖЕНИЯ СРОКА ПОДПИСКИ
# ====================================
#
async def _ask_subscription_duration(query: CallbackQuery):
    """
    Показываем кнопки на 1,3,6,12 месяцев.
    Пишем цену с учётом "украшения" и скидки:
      - 1: без скидки
      - 3: 10%
      - 6: 15%
      - 12: 20%
    """
    text = (
        "Чем больше срок — тем выгоднее!\n\n"
        "Выберите, на какой срок хотите оплатить:"
    )

    durations = [1, 3, 6, 12]
    buttons = []

    for m in durations:
        base_price = SUBSCRIPTION_PRICE * m
        beautified = _beautify_price(m, base_price)  # «украсим» (по желанию)
        discount = DISCOUNT_MAP[m]  # 0.0, 0.1, 0.15, 0.2
        if discount == 0.0:
            label = f"{m} мес: {beautified}₽ (без скидки)"
        else:
            discounted_price = int(round(beautified * (1 - discount)))
            perc_str = int(discount * 100)  # 10,15,20
            label = f"{m} мес: {beautified}₽ (-{perc_str}%) → {discounted_price}₽"

        buttons.append([
            InlineKeyboardButton(label, callback_data=f"subscribe_duration_{m}")
        ])

    buttons.append([InlineKeyboardButton("❌ Отмена", callback_data="go_menu")])

    await query.message.edit_text(
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(buttons)
    )


async def _show_payment_details(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, months: int):
    """Рассчитываем финальную цену, сохраняем заявку и показываем реквизиты."""
    user_id = query.from_user.id

    base_price = SUBSCRIPTION_PRICE * months
    beautified = _beautify_price(months, base_price)
    discount = DISCOUNT_MAP.get(months, 0.0)

    final_price = int(round(beautified * (1 - discount)))

    create_payment_request(user_id, months, final_price)

    text = (
        f"Вы выбрали *{months} мес.*\n\n"
        f"Сумма к оплате: *{final_price}₽*.\n\n"
        "💳 Реквизиты:\n"
    )
    for bank, details in PAYMENT_DETAILS.items():
        text += f"• {md(bank)}: `{md(details)}`\n"
    text += (
        "\nПосле оплаты нажмите «Я оплатил» и пришлите скриншот.\n"
        "Или «Отмена», чтобы вернуться в меню."
    )

    btns = [
        [
            InlineKeyboardButton("✅ Я оплатил", callback_data="confirm_payment"),
            InlineKeyboardButton("❌ Отмена", callback_data="go_menu")
        ]
    ]

    await query.message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(btns))


#
# ====================================
#   АДМИН ПОДТВЕРЖДАЕТ / ОТКЛОНЯЕТ
# ====================================
#
async def _approve_payment(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, request_id: int):
    """
    Админ подтверждает оплату -> продлеваем подписку.
    """
    payment_request = get_payment_request(request_id)
    if not payment_request:
        await _edit_admin_payment_message(query, "❌ Заявка не найдена.")
        return

    _, target_user_id, months, total_price, status, _, _, _ = payment_request
    if status == "approved":
        await _edit_admin_payment_message(query, "✅ Эта заявка уже была подтверждена.")
        return
    if status not in ("pending", "checking"):
        await _edit_admin_payment_message(query, f"❌ Заявку нельзя подтвердить: статус {status}.")
        return

    # Продлеваем подписку на (months*30) дней
    update_subscription(target_user_id, days=months * 30)
    add_user_event(target_user_id, "subscription_paid", f"Оплата на {months} мес.")
    set_payment_request_status(request_id, "approved")

    paid_until, _, _ = _get_user_dates(target_user_id)
    if paid_until:
        date_str = paid_until.strftime("%d.%m.%Y")
        text_user = f"✅ Оплата подтверждена! Подписка продлена до {date_str}."
    else:
        text_user = "✅ Оплата подтверждена! Подписка продлена."

    # Уведомляем пользователя
    await context.bot.send_message(chat_id=target_user_id, text=text_user)

    # Обновляем сообщение у админа
    await _edit_admin_payment_message(
        query,
        f"✅ Оплата подтверждена!\n"
        f"Заявка #{request_id}. Пользователь {target_user_id} получил {months} мес. (сумма {total_price}₽)."
    )


async def _ask_reject_reason(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, request_id: int):
    """
    Админ нажал «Отклонить» -> спрашиваем причину.
    """
    payment_request = get_payment_request(request_id)
    if not payment_request:
        await _edit_admin_payment_message(query, "❌ Заявка не найдена.")
        return

    text = "❌ Укажите причину отклонения:"
    btns = [
        [InlineKeyboardButton("Фейковый чек", callback_data=f"reject_reason_{request_id}_fraud")],
        [InlineKeyboardButton("Не поступил платёж", callback_data=f"reject_reason_{request_id}_not_received")],
        [InlineKeyboardButton("Другая", callback_data=f"reject_reason_{request_id}_other")]
    ]
    await _edit_admin_payment_message(query, text, reply_markup=InlineKeyboardMarkup(btns))


async def _reject_payment(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE, request_id: int, reason_text: str):
    """
    Окончательное отклонение.
    """
    payment_request = get_payment_request(request_id)
    if not payment_request:
        await _edit_admin_payment_message(query, "❌ Заявка не найдена.")
        return

    _, user_id, _, _, status, _, _, _ = payment_request
    if status not in ("pending", "checking"):
        await _edit_admin_payment_message(query, f"❌ Заявку нельзя отклонить: статус {status}.")
        return

    set_payment_request_status(request_id, "rejected")
    _set_user_status(user_id, "inactive")
    await _edit_admin_payment_message(query, f"❌ Оплата по заявке #{request_id} отклонена (причина: {reason_text}).")
    await context.bot.send_message(chat_id=user_id, text=f"❌ Оплата отклонена.\nПричина: {reason_text}.")


async def _edit_admin_payment_message(query: CallbackQuery, text: str, reply_markup=None):
    if query.message.caption is not None:
        await query.message.edit_caption(text, reply_markup=reply_markup)
    else:
        await query.message.edit_text(text, reply_markup=reply_markup)


#
# ================================
#   ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ================================
#
def _set_user_status(user_id, status: str):
    conn = connect()
    cur = conn.cursor()
    cur.execute("UPDATE users SET subscription_status=? WHERE user_id=?", (status, user_id))
    conn.commit()
    conn.close()


def _get_user_dates(user_id):
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT paid_until, trial_end_date, subscription_status
        FROM users
        WHERE user_id=?
    """, (user_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return (None, None, "inactive")
    paid_str, trial_str, st = row
    paid_dt = datetime.fromisoformat(paid_str) if paid_str else None
    trial_dt = datetime.fromisoformat(trial_str) if trial_str else None
    return (paid_dt, trial_dt, st)


def _get_sub_status(user_id):
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT subscription_status FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else "inactive"


def _get_full_sub_status(user_id):
    return check_subscription(user_id)


def _beautify_price(months: int, base_price: int) -> int:
    """
    Пример «украшения» цены:
    - 1 мес: без изменений
    - 3 мес: последние 1-2 цифры округлить до .9
    - 6 или 12 мес: последние 2 цифры до .99
    Здесь вы можете написать свою логику округления.
    Или просто вернуть base_price, если не нужно «украшать».
    """
    if months == 1:
        return base_price

    if months == 3:
        # Округляем до ближайшего ...9
        last_digit = base_price % 10
        if last_digit == 9:
            return base_price
        return base_price + (9 - last_digit)

    if months in (6, 12):
        remainder = base_price % 100
        if remainder == 99:
            return base_price
        return base_price + (99 - remainder)

    # fallback
    return base_price
