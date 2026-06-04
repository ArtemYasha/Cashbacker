import logging
import calendar
from datetime import date, datetime, timedelta
from typing import Optional
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.schedulers import SchedulerAlreadyRunningError
from config import TOKEN, BACKUP_TIME, NOTIFICATION_TIME, SUBSCRIPTION_REMINDER_DAYS
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from services.backups import backup_database
from services.db import add_user_event, connect, expire_due_card_categories, get_expiring_subscriptions
from services.formatting import md

logger = logging.getLogger(__name__)

# Инициализируем телеграм-бот
bot = Bot(token=TOKEN)

# Инициализируем планировщик
scheduler = AsyncIOScheduler()


def _reset_date(day_of_month: int, year: int, month: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day_of_month, last_day))


def _next_month(year: int, month: int) -> tuple[int, int]:
    if month == 12:
        return year + 1, 1
    return year, month + 1


def get_reminder_reset_date(day_of_month: int, days_before: int, today: Optional[date] = None) -> Optional[date]:
    today = today or date.today()
    current_reset = _reset_date(day_of_month, today.year, today.month)
    next_year, next_month = _next_month(today.year, today.month)
    next_reset = _reset_date(day_of_month, next_year, next_month)

    for reset_at in (current_reset, next_reset):
        if reset_at - timedelta(days=days_before) == today:
            return reset_at

    return None


def _notification_hour_minute() -> tuple[int, int]:
    return _parse_time(NOTIFICATION_TIME, "NOTIFICATION_TIME")


def _backup_hour_minute() -> tuple[int, int]:
    return _parse_time(BACKUP_TIME, "BACKUP_TIME")


def _parse_time(value: str, name: str) -> tuple[int, int]:
    try:
        hour, minute = [int(part) for part in value.split(":", 1)]
    except ValueError as exc:
        raise RuntimeError(f"{name} должен быть в формате HH:MM") from exc

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise RuntimeError(f"{name} должен быть в диапазоне 00:00-23:59")

    return hour, minute


async def send_cashback_reminders():
    """
    Ежедневная задача: проверяем таблицу notifications + cards,
    у кого сегодня день напоминания, отправляем сообщение.
    """
    logger.info("Проверяем, кому отправить напоминания о сбросе кэшбэка...")

    today = date.today()
    expired_count = expire_due_card_categories(today)
    if expired_count:
        logger.info("Сброшены истекшие категории для карт: %s", expired_count)

    conn = connect()
    cursor = conn.cursor()

    # Делаем JOIN, чтобы получить day_of_month (из cards) и days_before (из notifications).
    # Дополнительно берём название банка/карты для текста уведомления.
    rows = cursor.execute("""
        SELECT n.notif_id,
               n.user_id,
               n.card_id,
               n.days_before,
               c.day_of_month,
               c.bank_name,
               c.card_name
        FROM notifications n
        JOIN cards c ON n.card_id = c.card_id
    """).fetchall()

    for row in rows:
        notif_id = row[0]
        user_id = row[1]
        card_id = row[2]
        days_before = row[3]
        day_of_month = row[4]
        bank_name = row[5]
        card_name = row[6]

        reset_at = get_reminder_reset_date(day_of_month, days_before, today)

        if reset_at:
            text = (
                f"🔔 *Напоминание*!\n"
                f"Сегодня {today.strftime('%d.%m')}.\n"
                f"Кэшбэк для вашей карты *{md(bank_name)} - {md(card_name)}* "
                f"сбрасывается {reset_at.strftime('%d.%m')}.\n"
                "Нужно обновить категории кэшбэка.\n\n"
                "Можно сделать это вручную или загрузить скриншоты всех банков, чтобы бот выбрал выгодные категории через AI."
            )
            try:
                keyboard = InlineKeyboardMarkup([
                    [InlineKeyboardButton("♻️ Обновить сейчас", callback_data=f"reminder_update_{card_id}")],
                    [InlineKeyboardButton("🧠 Выбрать по скриншотам", callback_data="category_plan_start")],
                    [
                        InlineKeyboardButton("✅ Уже обновил", callback_data=f"reminder_done_{card_id}"),
                        InlineKeyboardButton("⏰ Позже", callback_data=f"reminder_later_{card_id}"),
                    ],
                ])
                await bot.send_message(
                    chat_id=user_id,
                    text=text,
                    parse_mode="Markdown",
                    reply_markup=keyboard
                )
                add_user_event(user_id, "cashback_reminder", f"{bank_name} / {card_name}")
                logger.info(f"Отправлено уведомление (notif_id={notif_id}) пользователю {user_id}")
            except Exception as e:
                logger.error(f"Не удалось отправить уведомление (notif_id={notif_id}) пользователю {user_id}: {e}")

    conn.close()


async def send_subscription_reminders():
    for days_before in SUBSCRIPTION_REMINDER_DAYS:
        rows = get_expiring_subscriptions(days_before)
        for user_id, paid_until in rows:
            expires_at = datetime.fromisoformat(paid_until).strftime("%d.%m.%Y")
            if days_before == 0:
                text = (
                    f"⏰ Ваша подписка заканчивается сегодня, *{expires_at}*.\n\n"
                    "Чтобы подбор карты и уведомления продолжили работать без паузы, продлите подписку в «💳 Моя подписка»."
                )
            elif days_before == 1:
                text = (
                    f"⏰ Подписка закончится завтра, *{expires_at}*.\n\n"
                    "Продлить можно в разделе «💳 Моя подписка»."
                )
            else:
                text = (
                    f"⏰ Подписка закончится через {days_before} дн., *{expires_at}*.\n\n"
                    "Продлить можно заранее в разделе «💳 Моя подписка»."
                )
            try:
                await bot.send_message(chat_id=user_id, text=text, parse_mode="Markdown")
            except Exception as e:
                logger.warning(f"Не удалось отправить напоминание о подписке user_id={user_id}: {e}")


def start_scheduler():
    """
    Запускает планировщик и добавляет задачу send_cashback_reminders()
    ежедневно в 10:00 утра.
    """
    try:
        if not scheduler.running:
            hour, minute = _notification_hour_minute()
            scheduler.add_job(send_cashback_reminders, "cron", hour=hour, minute=minute)
            sub_hour = (hour + ((minute + 1) // 60)) % 24
            sub_minute = (minute + 1) % 60
            scheduler.add_job(send_subscription_reminders, "cron", hour=sub_hour, minute=sub_minute)
            backup_hour, backup_minute = _backup_hour_minute()
            scheduler.add_job(backup_database, "cron", hour=backup_hour, minute=backup_minute)
            scheduler.start()
            logger.info("Планировщик запущен и задача send_cashback_reminders добавлена.")
    except SchedulerAlreadyRunningError:
        logger.warning("Планировщик уже был запущен!")

def shutdown_scheduler():
    """
    Останавливает планировщик (при необходимости).
    """
    if scheduler.running:
        scheduler.shutdown()
        logger.info("Планировщик остановлен.")

