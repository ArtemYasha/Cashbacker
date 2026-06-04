import asyncio
import logging
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from config import ADMIN_POSTS_CHAT_ID
from services.admin import is_admin_command_query, is_admin_command_update, is_admin_update, reject_admin_action
from services.db import (
    add_post_send,
    broadcast_segment_label,
    get_admin_posts,
    get_broadcast_segments,
    get_users_for_broadcast,
    save_admin_post,
)

logger = logging.getLogger(__name__)

DRAFTS_KEY = "pending_admin_posts"


async def handle_admin_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_update(update, [ADMIN_POSTS_CHAT_ID]):
        return

    message = update.message
    if not message or not update.effective_user:
        return

    text, photo_id = _extract_post_payload(message)
    if not text and not photo_id:
        await message.reply_text("Поддерживаются текстовые рассылки и фото с подписью.")
        return

    creator_id = update.effective_user.id
    drafts = context.bot_data.setdefault(DRAFTS_KEY, {})
    drafts[_draft_key(creator_id)] = {
        "text": text,
        "photo_id": photo_id,
    }

    total_count = len(get_users_for_broadcast("all"))
    keyboard = _draft_keyboard(creator_id)
    await message.reply_text(
        _format_draft_preview(text, photo_id, total_count),
        reply_markup=keyboard
    )


async def cmd_delete_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, ADMIN_POSTS_CHAT_ID):
        return

    args = context.args
    if not args:
        await update.message.reply_text("Используйте /delpost <post_id>")
        return

    try:
        post_id = int(args[0])
    except ValueError:
        await update.message.reply_text("Некорректный post_id")
        return

    deleted_count, found = await _delete_post_everywhere(context, post_id)
    if not found:
        await update.message.reply_text(
            "Нет записей об отправке этого поста. Возможно, указан неверный ID."
        )
        return

    await update.message.reply_text(f"✅ Пост #{post_id} удалён у {deleted_count} пользователей.")


async def cmd_list_posts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin_command_update(update, ADMIN_POSTS_CHAT_ID):
        return

    posts = get_admin_posts(limit=10)
    if not posts:
        await update.message.reply_text("Пока нет сохранённых рассылок.")
        return

    text_lines = ["Последние рассылки:"]
    buttons = []
    for post_id, text, photo_id, created_at in posts:
        preview = (text or "Фото без подписи").replace("\n", " ")[:60]
        media_mark = " + фото" if photo_id else ""
        text_lines.append(f"#{post_id}{media_mark}: {preview}")
        buttons.append([
            InlineKeyboardButton(
                f"Удалить #{post_id}",
                callback_data=f"admin_post_confirm_delete_{post_id}"
            )
        ])

    await update.message.reply_text("\n".join(text_lines), reply_markup=InlineKeyboardMarkup(buttons))


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    if not is_admin_command_query(query, ADMIN_POSTS_CHAT_ID):
        await reject_admin_action(query)
        return

    await query.answer()
    data = query.data

    if data.startswith("admin_post_send_"):
        creator_id, segment = _parse_send_callback(data)
        draft = _pop_draft(context, creator_id)
        if not draft:
            await query.message.edit_text("Черновик уже отправлен, отменён или устарел.")
            return

        post_id, sent_count = await _send_post_everywhere(
            context,
            text=draft["text"],
            photo_id=draft["photo_id"],
            segment=segment,
        )
        await query.message.edit_text(
            f"✅ Рассылка #{post_id} отправлена: {broadcast_segment_label(segment)}.\n"
            f"Получателей: {sent_count}."
        )
    elif data.startswith("admin_post_draft_cancel_"):
        creator_id = int(data.split("_")[-1])
        _pop_draft(context, creator_id)
        await query.message.edit_text("Черновик рассылки отменён. Пользователям ничего не отправлено.")
    elif data.startswith("admin_post_confirm_delete_"):
        post_id = int(data.split("_")[-1])
        await query.message.edit_text(
            f"Удалить рассылку #{post_id} у пользователей?",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Да, удалить", callback_data=f"admin_post_delete_{post_id}")],
                [InlineKeyboardButton("❌ Отмена", callback_data="admin_post_cancel")]
            ])
        )
    elif data.startswith("admin_post_delete_"):
        post_id = int(data.split("_")[-1])
        deleted_count, found = await _delete_post_everywhere(context, post_id)
        if found:
            await query.message.edit_text(f"✅ Пост #{post_id} удалён у {deleted_count} пользователей.")
        else:
            await query.message.edit_text(
                "Нет записей об отправке этого поста. Возможно, указан неверный ID."
            )
    elif data == "admin_post_cancel":
        await query.message.edit_text("Удаление отменено.")


async def _send_post_everywhere(
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    photo_id: Optional[str],
    segment: str = "all",
):
    post_id = save_admin_post(text=text, photo_id=photo_id)
    user_ids = get_users_for_broadcast(segment)
    sent_count = 0

    for user_id in user_ids:
        try:
            if photo_id:
                sent_msg = await context.bot.send_photo(
                    chat_id=user_id,
                    photo=photo_id,
                    caption=text or None,
                )
            else:
                sent_msg = await context.bot.send_message(
                    chat_id=user_id,
                    text=text,
                )

            add_post_send(post_id, user_id, sent_msg.message_id)
            sent_count += 1
            await asyncio.sleep(0.05)
        except Exception as exc:
            logger.warning("Не отправлено user_id=%s: %s", user_id, exc)

    logger.info("[ADMIN_POST] Разослано %s пользователям. post_id=%s segment=%s", sent_count, post_id, segment)
    return post_id, sent_count


async def _delete_post_everywhere(context: ContextTypes.DEFAULT_TYPE, post_id: int):
    from services.db import delete_admin_post, delete_post_send_record, get_post_sends

    sends = get_post_sends(post_id)
    if not sends:
        return 0, False

    deleted_count = 0
    for user_id, msg_id in sends:
        try:
            await context.bot.delete_message(chat_id=user_id, message_id=msg_id)
            deleted_count += 1
            await asyncio.sleep(0.05)
        except Exception as exc:
            logger.warning("Не удалось удалить у %s msg=%s: %s", user_id, msg_id, exc)

    delete_post_send_record(post_id)
    delete_admin_post(post_id)
    return deleted_count, True


def _extract_post_payload(message):
    if message.photo:
        return (message.caption or "").strip(), message.photo[-1].file_id
    return (message.text or "").strip(), None


def _format_draft_preview(text: str, photo_id: Optional[str], user_count: int) -> str:
    kind = "фото" if photo_id else "текст"
    preview = (text or "без подписи").replace("\n", " ")[:700]
    return (
        "Черновик рассылки готов.\n\n"
        f"Тип: {kind}\n"
        f"Всего пользователей: {user_count}\n\n"
        f"Предпросмотр:\n{preview}\n\n"
        "Пользователям пока ничего не отправлено."
    )


def _draft_keyboard(creator_id: int) -> InlineKeyboardMarkup:
    buttons = []
    for segment, label in get_broadcast_segments():
        count = len(get_users_for_broadcast(segment))
        buttons.append([
            InlineKeyboardButton(f"✅ {label} ({count})", callback_data=f"admin_post_send_{creator_id}_{segment}")
        ])
    buttons.append([InlineKeyboardButton("❌ Отмена", callback_data=f"admin_post_draft_cancel_{creator_id}")])
    return InlineKeyboardMarkup(buttons)


def _parse_send_callback(data: str):
    parts = data.split("_")
    creator_id = int(parts[3])
    segment = "_".join(parts[4:]) if len(parts) > 4 else "all"
    return creator_id, segment


def _draft_key(user_id: int) -> str:
    return str(user_id)


def _pop_draft(context: ContextTypes.DEFAULT_TYPE, user_id: int):
    drafts = context.bot_data.setdefault(DRAFTS_KEY, {})
    return drafts.pop(_draft_key(user_id), None)
