from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackContext, ContextTypes

from services.db import delete_user_data
from services.ui import hide_main_menu, main_menu_keyboard


async def cmd_delete_me(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await hide_main_menu(update, context)
    await update.message.reply_text(
        "Удалить все ваши данные из бота: карты, категории, уведомления, заявки и обращения?",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Да, удалить", callback_data="delete_me_confirm")],
            [InlineKeyboardButton("❌ Отмена", callback_data="delete_me_cancel")],
        ])
    )


async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    await query.answer()

    if query.data == "delete_me_cancel":
        await query.message.edit_text("Удаление отменено.")
        return

    if query.data == "delete_me_confirm":
        delete_user_data(query.from_user.id)
        context.user_data.clear()
        await query.message.edit_text("✅ Ваши данные удалены.")
        await context.bot.send_message(
            chat_id=query.from_user.id,
            text="Главное меню доступно ниже. Если захотите вернуться, нажмите /start.",
            reply_markup=main_menu_keyboard()
        )
