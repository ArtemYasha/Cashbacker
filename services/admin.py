from config import (
    ADMIN_CHAT_ID,
    ADMIN_PAYMENTS_CHAT_ID,
    ADMIN_POSTS_CHAT_ID,
    ADMIN_USER_IDS,
    CREDIT_CARDS_CHAT_ID,
    DEBIT_CARDS_CHAT_ID,
    SUPPORT_CHAT_ID,
)


ADMIN_CHAT_IDS = {
    ADMIN_CHAT_ID,
    ADMIN_PAYMENTS_CHAT_ID,
    ADMIN_POSTS_CHAT_ID,
    DEBIT_CARDS_CHAT_ID,
    CREDIT_CARDS_CHAT_ID,
    SUPPORT_CHAT_ID,
}


def admin_command_chat_ids(*chat_ids: int) -> set[int]:
    return {ADMIN_CHAT_ID, *chat_ids}


def is_admin_user(user_id: int) -> bool:
    if not ADMIN_USER_IDS:
        return True
    return user_id in ADMIN_USER_IDS


def is_admin_chat(chat_id: int, allowed_chat_ids=None) -> bool:
    allowed = set(allowed_chat_ids or ADMIN_CHAT_IDS)
    return chat_id in allowed


def is_admin_update(update, allowed_chat_ids=None) -> bool:
    if not update or not update.effective_chat or not update.effective_user:
        return False
    return (
        is_admin_chat(update.effective_chat.id, allowed_chat_ids)
        and is_admin_user(update.effective_user.id)
    )


def is_admin_query(query, allowed_chat_ids=None) -> bool:
    if not query or not query.message or not query.from_user:
        return False
    return (
        is_admin_chat(query.message.chat_id, allowed_chat_ids)
        and is_admin_user(query.from_user.id)
    )


def is_admin_command_update(update, *chat_ids: int) -> bool:
    return is_admin_update(update, admin_command_chat_ids(*chat_ids))


def is_admin_command_query(query, *chat_ids: int) -> bool:
    return is_admin_query(query, admin_command_chat_ids(*chat_ids))


async def reject_admin_action(update_or_query, text: str = "Нет прав для этого действия."):
    if hasattr(update_or_query, "answer"):
        await update_or_query.answer(text, show_alert=True)
    elif update_or_query and update_or_query.message:
        await update_or_query.message.reply_text(text)
