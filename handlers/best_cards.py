import logging
from datetime import datetime
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes, CallbackContext

from config import ADMIN_CHAT_ID, DEBIT_CARDS_CHAT_ID, CREDIT_CARDS_CHAT_ID
from services.admin import is_admin_command_query, is_admin_command_update, is_admin_update, reject_admin_action
from services.db import (
    save_best_card_post,
    delete_best_card_post,
    get_all_best_cards,
    get_best_cards_admin
)
from services.ui import hide_main_menu

logger = logging.getLogger(__name__)

# 1) Обработка сообщений в админском чате «дебетовые карты»
async def handle_debit_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, [DEBIT_CARDS_CHAT_ID]):
        return

    message = update.message
    if not message:
        return

    photo_id = None
    caption = None
    text = None

    if message.photo:
        photo_id = message.photo[-1].file_id
        caption = message.caption or ""
    else:
        text = message.text or ""

    # Сохраняем запись в БД
    post_id = save_best_card_post("debit", caption if photo_id else text, photo_id)

    await message.reply_text(f"✅ Дебетовая карта (post_id={post_id}) сохранена!")


# 2) Обработка сообщений в админском чате «кредитные карты»
async def handle_credit_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, [CREDIT_CARDS_CHAT_ID]):
        return

    message = update.message
    if not message:
        return

    photo_id = None
    caption = None
    text = None

    if message.photo:
        photo_id = message.photo[-1].file_id
        caption = message.caption or ""
    else:
        text = message.text or ""

    # Сохраняем запись в БД
    post_id = save_best_card_post("credit", caption if photo_id else text, photo_id)

    await message.reply_text(f"✅ Кредитная карта (post_id={post_id}) сохранена!")


# 3) Команда /delcard <post_id> для удаления (в чате дебет/кредит)
async def cmd_delete_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, DEBIT_CARDS_CHAT_ID, CREDIT_CARDS_CHAT_ID):
        return

    chat_id = update.effective_chat.id
    args = context.args
    if not args:
        await update.message.reply_text(_delcard_usage(chat_id))
        return

    type_aliases = {
        "debit": "debit",
        "дебет": "debit",
        "дебетовая": "debit",
        "credit": "credit",
        "кредит": "credit",
        "кредитная": "credit",
    }
    try:
        card_type = None
        post_id_arg = args[0]
        if chat_id == ADMIN_CHAT_ID:
            if len(args) < 2 or args[0].lower() not in type_aliases:
                await update.message.reply_text(_delcard_usage(chat_id))
                return
            card_type = type_aliases[args[0].lower()]
            post_id_arg = args[1]

        post_id = int(post_id_arg)
    except ValueError:
        await update.message.reply_text("Некорректный post_id.")
        return

    if chat_id == DEBIT_CARDS_CHAT_ID:
        card_type = "debit"
    elif chat_id == CREDIT_CARDS_CHAT_ID:
        card_type = "credit"
    elif chat_id != ADMIN_CHAT_ID:
        await update.message.reply_text("❌ У вас нет прав удалять карты из этого чата.")
        return

    ok = delete_best_card_post(post_id, card_type)
    if ok:
        await update.message.reply_text(f"✅ Удалено post_id={post_id} ({card_type}).")
    else:
        await update.message.reply_text(f"❌ Не найден пост с ID={post_id} для {card_type}.")


async def cmd_list_cards(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, DEBIT_CARDS_CHAT_ID, CREDIT_CARDS_CHAT_ID):
        return

    chat_id = update.effective_chat.id
    if chat_id == DEBIT_CARDS_CHAT_ID:
        await _send_card_posts(update, [("debit", "дебетовые")])
        return
    elif chat_id == CREDIT_CARDS_CHAT_ID:
        await _send_card_posts(update, [("credit", "кредитные")])
        return
    elif chat_id == ADMIN_CHAT_ID:
        await _send_card_posts(update, [("debit", "дебетовые"), ("credit", "кредитные")])
        return
    else:
        return


def _delcard_usage(chat_id: int) -> str:
    if chat_id == ADMIN_CHAT_ID:
        return "Использование в общем админ-чате: /delcard debit <post_id> или /delcard credit <post_id>"
    return "Использование: /delcard <post_id>"


async def _send_card_posts(update: Update, card_sections):
    text_lines = ["Последние предложения карт:"]
    buttons = []

    for card_type, title in card_sections:
        posts = get_best_cards_admin(card_type, limit=20)
        if not posts:
            text_lines.append(f"\n{title.capitalize()}: пока нет сохранённых предложений.")
            continue

        text_lines.append(f"\n{title.capitalize()}:")
        for local_id, text, photo_id, created_at in posts:
            preview = (text or "Фото без подписи").replace("\n", " ")[:60]
            media_mark = " + фото" if photo_id else ""
            text_lines.append(f"#{local_id}{media_mark}: {preview}")
            buttons.append([
                InlineKeyboardButton(
                    f"Удалить #{local_id} ({card_type})",
                    callback_data=f"admin_card_confirm_delete_{card_type}_{local_id}"
                )
            ])

    await update.message.reply_text(
        "\n".join(text_lines),
        reply_markup=InlineKeyboardMarkup(buttons) if buttons else None
    )


async def handle_admin_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    if not query:
        return

    if not is_admin_command_query(query, DEBIT_CARDS_CHAT_ID, CREDIT_CARDS_CHAT_ID):
        await reject_admin_action(query)
        return

    await query.answer()
    data = query.data

    if data.startswith("admin_card_confirm_delete_"):
        _, _, _, _, card_type, local_id = data.split("_")
        await query.message.edit_text(
            f"Удалить предложение #{local_id} ({card_type})?",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Да, удалить", callback_data=f"admin_card_delete_{card_type}_{local_id}")],
                [InlineKeyboardButton("❌ Отмена", callback_data="admin_card_cancel")]
            ])
        )
    elif data.startswith("admin_card_delete_"):
        _, _, _, card_type, local_id = data.split("_")
        ok = delete_best_card_post(int(local_id), card_type)
        if ok:
            await query.message.edit_text(f"✅ Удалено предложение #{local_id} ({card_type}).")
        else:
            await query.message.edit_text(f"❌ Не найдено предложение #{local_id} ({card_type}).")
    elif data == "admin_card_cancel":
        await query.message.edit_text("Удаление отменено.")


# 4) Меню: спрашиваем «Дебетовые» или «Кредитные»
async def handle_best_cards_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await hide_main_menu(update, context)

    keyboard = [
        [InlineKeyboardButton("Дебетовые", callback_data="best_debit")],
        [InlineKeyboardButton("Кредитные", callback_data="best_credit")],
        [InlineKeyboardButton("🔙 Меню", callback_data="go_menu")]
    ]
    text = "Выберите тип лучших карт:"
    if update.message:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await update.callback_query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(keyboard))


# 5) «Главный» обработчик callback из этого модуля
async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    data = query.data
    await query.answer()

    if data == "best_debit":
        # Загружаем список дебетовых
        posts = get_all_best_cards("debit")
        await start_showing_cards(query, context, posts, "debit")

    elif data == "best_credit":
        # Загружаем список кредитных
        posts = get_all_best_cards("credit")
        await start_showing_cards(query, context, posts, "credit")

    elif data == "show_more_cards":
        # Показать следующую «порцию» (3 штуки)
        await show_next_cards(query, context)

    elif data == "back_to_best_types":
        # Вернуться к выбору «Дебетовые» / «Кредитные»
        await handle_best_cards_menu(update, context)


# ===== Логика «постраничного» вывода =====

async def start_showing_cards(query, context, posts, card_type: str):
    """
    Сохраняем в user_data список posts и начальное смещение offset=0.
    Затем вызываем show_next_cards(...) для выдачи первых 3 карт.
    """
    if not posts:
        await query.message.edit_text(f"Нет {card_type} карт на данный момент.")
        return

    # Сохраняем в user_data
    context.user_data["best_cards"] = posts
    context.user_data["best_cards_offset"] = 0
    context.user_data["best_cards_type"] = card_type

    # Удаляем старое сообщение (если хотим)
    try:
        await query.message.delete()
    except Exception:
        pass

    # Показываем 1-ю «порцию»:
    await show_next_cards(query, context)


async def show_next_cards(query, context):
    user_data = context.user_data
    posts = user_data.get("best_cards", [])
    offset = user_data.get("best_cards_offset", 0)

    # Если список постов пустой или offset уже вышел за границу — ничего больше не показываем
    if offset >= len(posts):
        await query.message.reply_text(
            "Все предложения по этому типу карт уже показаны.\n"
            "Можете выбрать другой тип карт или вернуться в меню.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("Назад к выбору типа", callback_data="back_to_best_types")],
                [InlineKeyboardButton("🔙 Меню", callback_data="go_menu")]
            ])
        )
        return

    # Показываем следующую «порцию» из 3 постов
    chunk = posts[offset : offset + 3]
    for (post_id, card_text, photo_id) in chunk:
        txt = card_text.strip() if card_text else "Описание отсутствует"
        if not txt and not photo_id:
            txt = "Описание отсутствует"
        if photo_id:
            await context.bot.send_photo(
                chat_id=query.from_user.id,
                photo=photo_id,
                caption=txt
            )
        else:
            await context.bot.send_message(
                chat_id=query.from_user.id,
                text=txt
            )

    # Обновляем offset
    user_data["best_cards_offset"] = offset + len(chunk)

    # Готовим итоговый текст и кнопки
    buttons = []
    # Если ещё остались непросмотренные, покажем кнопку «Показать ещё»
    if user_data["best_cards_offset"] < len(posts):
        text_message = "Хотите посмотреть ещё предложения?"
        buttons.append([InlineKeyboardButton("Показать ещё", callback_data="show_more_cards")])
    else:
        # Если кнопка «Показать ещё» уже не нужна, уведомим пользователя:
        text_message = (
            "Все предложения по этому типу карт уже показаны.\n"
            "Можете выбрать другой тип карт или вернуться в меню."
        )

    # Кнопка «Назад к выбору типа»
    buttons.append([InlineKeyboardButton("Назад к выбору типа", callback_data="back_to_best_types")])
    # Кнопка «Меню»
    buttons.append([InlineKeyboardButton("🔙 Меню", callback_data="go_menu")])

    # Отправляем итоговое сообщение
    await query.message.reply_text(
        text_message,
        reply_markup=InlineKeyboardMarkup(buttons)
    )
