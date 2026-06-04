import asyncio
import logging
import re
from io import BytesIO
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.error import BadRequest
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from config import AI_MAX_SCREENSHOTS
from services.backups import backup_database
from services.category_planner import (
    AiPlannerError,
    AiUnavailable,
    CardProfile,
    ImageInput,
    ScreenshotPlan,
    ScreenshotRecommendation,
    analyze_screenshot_plan,
    format_screenshot_plan_preview,
)
from services.db import (
    add_user_event,
    check_subscription,
    get_user_cards,
    get_user_cards_with_categories,
    replace_card_categories_many,
)
from services.formatting import md
from services.ui import hide_main_menu, main_menu_keyboard


logger = logging.getLogger(__name__)

COLLECT, REVIEW = range(2)

MENU_LABEL = "🧠 Выбрать выгодные категории"
ANALYZE_LABEL = "🔍 Анализировать"
CANCEL_LABEL = "❌ Отмена"


def collect_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup([[ANALYZE_LABEL, CANCEL_LABEL]], resize_keyboard=True)


def review_keyboard(
    plan: ScreenshotPlan,
    cards: list[CardProfile],
    assignments: dict[int, int],
) -> InlineKeyboardMarkup:
    card_labels = _card_label_map(cards)
    rows = []
    for item in plan.recommendations:
        assigned_card_id = assignments.get(item.screenshot_index)
        if assigned_card_id:
            label = f"✅ #{item.screenshot_index}: {_short_label(card_labels.get(assigned_card_id, 'карта выбрана'))}"
        else:
            label = f"📸 #{item.screenshot_index}: выбрать карту"
        rows.append([InlineKeyboardButton(label, callback_data=f"category_plan_assign:{item.screenshot_index}")])

    if any(assignments.values()):
        rows.append([InlineKeyboardButton("✅ Обновить выбранные карты", callback_data="category_plan_apply")])

    rows.extend([
        [InlineKeyboardButton("🔁 Отправить заново", callback_data="category_plan_restart")],
        [InlineKeyboardButton("❌ Отмена", callback_data="category_plan_cancel")],
    ])
    return InlineKeyboardMarkup(rows)


def card_choice_keyboard(
    screenshot_index: int,
    cards: list[CardProfile],
) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(_short_label(_card_label(card)), callback_data=f"category_plan_card:{screenshot_index}:{card.card_id}")]
        for card in cards
    ]
    rows.extend([
        [InlineKeyboardButton("🚫 Не обновлять этот скриншот", callback_data=f"category_plan_skip:{screenshot_index}")],
        [InlineKeyboardButton("🔙 Назад к рекомендациям", callback_data="category_plan_back")],
    ])
    return InlineKeyboardMarkup(rows)


async def handle_category_plan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    sub_status = check_subscription(user_id)
    if sub_status not in ("active", "trial"):
        await _reply_entry(update, "❌ Подписка неактивна. Оформите подписку в «💳 Моя подписка».")
        return ConversationHandler.END

    cards = get_user_cards(user_id)
    if not cards:
        await _reply_entry(update, "❌ У вас пока нет добавленных карт. Сначала добавьте карту.")
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["in_conversation"] = True
    context.user_data["category_plan_images"] = []
    context.user_data["category_plan_assignments"] = {}

    if update.message:
        await hide_main_menu(update, context)

    await _reply_entry(
        update,
        "🧠 Отправьте скриншоты с категориями из банковских приложений.\n\n"
        "Я сначала покажу выгодные категории по каждому скриншоту отдельно. "
        "Карту для обновления вы выберете вручную кнопками.\n\n"
        f"Можно отправить до {AI_MAX_SCREENSHOTS} скриншотов. Когда всё загрузите, нажмите «{ANALYZE_LABEL}».",
        reply_markup=collect_keyboard(),
    )
    return COLLECT


async def collect_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    images = context.user_data.setdefault("category_plan_images", [])
    if len(images) >= AI_MAX_SCREENSHOTS:
        await update.message.reply_text(
            f"Уже есть {AI_MAX_SCREENSHOTS} скриншотов. Нажмите «{ANALYZE_LABEL}» или отмените сценарий через /cancel.",
            reply_markup=collect_keyboard(),
        )
        return COLLECT

    image_file, mime_type = _get_image_file(update.message)
    if not image_file:
        await update.message.reply_text("Отправьте скриншот как фото или изображение-файл.", reply_markup=collect_keyboard())
        return COLLECT

    image_bytes = await _download_file_bytes(image_file)
    images.append(ImageInput(image_bytes, mime_type))
    await update.message.reply_text(
        f"✅ Скриншот получен: {len(images)}/{AI_MAX_SCREENSHOTS}.\n"
        f"Отправьте следующий или нажмите «{ANALYZE_LABEL}».",
        reply_markup=collect_keyboard(),
    )
    return COLLECT


async def collect_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    if text == CANCEL_LABEL:
        return await cancel(update, context)
    if text != ANALYZE_LABEL:
        await update.message.reply_text(
            f"Отправьте скриншот или нажмите «{ANALYZE_LABEL}», когда всё готово.",
            reply_markup=collect_keyboard(),
        )
        return COLLECT

    images = context.user_data.get("category_plan_images") or []
    if not images:
        await update.message.reply_text("Сначала отправьте хотя бы один скриншот.", reply_markup=collect_keyboard())
        return COLLECT

    status_message = await update.message.reply_text(
        "🔎 Анализирую скриншоты и выбираю выгодные категории...",
        reply_markup=ReplyKeyboardRemove(),
    )
    try:
        cards = _card_profiles(update.effective_user.id)
        plan = await asyncio.to_thread(analyze_screenshot_plan, images, cards)
    except AiUnavailable as exc:
        await _safe_edit(
            status_message,
            f"⚙️ {exc}\n\n"
            "Проверьте настройки AI API и попробуйте снова. Сценарий пока оставляю открытым."
        )
        return COLLECT
    except AiPlannerError as exc:
        logger.warning("Category planner AI failed: %s", exc)
        await _safe_edit(
            status_message,
            "❌ Не удалось проанализировать скриншоты.\n"
            f"{exc}\n\n"
            "Попробуйте более чёткие скриншоты или отправьте их заново."
        )
        return COLLECT

    context.user_data["category_plan_result"] = plan
    context.user_data["category_plan_assignments"] = {}
    preview = _format_review_text(plan, cards, {})

    await _safe_edit(
        status_message,
        preview,
        parse_mode="Markdown",
        reply_markup=review_keyboard(plan, cards, {}),
    )
    return REVIEW


async def handle_review_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data or ""

    if data == "category_plan_cancel":
        context.user_data.clear()
        await query.message.edit_text("❌ Выбор выгодных категорий отменён.")
        await context.bot.send_message(query.from_user.id, "Возвращаемся в меню.", reply_markup=main_menu_keyboard())
        return ConversationHandler.END

    if data == "category_plan_restart":
        context.user_data.clear()
        context.user_data["in_conversation"] = True
        context.user_data["category_plan_images"] = []
        context.user_data["category_plan_assignments"] = {}
        await context.bot.send_message(
            query.from_user.id,
            f"Отправьте новые скриншоты и нажмите «{ANALYZE_LABEL}».",
            reply_markup=collect_keyboard(),
        )
        return COLLECT

    plan = context.user_data.get("category_plan_result")
    if not plan:
        await query.message.edit_text("Рекомендации устарели. Запустите выбор категорий заново.")
        context.user_data.clear()
        return ConversationHandler.END

    assignments = _assignments(context)
    cards = _card_profiles(query.from_user.id)

    if data == "category_plan_back":
        await _edit_review(query, plan, cards, assignments)
        return REVIEW

    if data.startswith("category_plan_assign:"):
        screenshot_index = _parse_callback_int(data, 1)
        recommendation = _find_recommendation(plan, screenshot_index)
        if not recommendation:
            await query.message.edit_text("Скриншот не найден. Запустите анализ заново.")
            context.user_data.clear()
            return ConversationHandler.END
        await _safe_edit(
            query.message,
            _format_card_choice_text(recommendation),
            parse_mode="Markdown",
            reply_markup=card_choice_keyboard(screenshot_index, cards),
        )
        return REVIEW

    if data.startswith("category_plan_skip:"):
        screenshot_index = _parse_callback_int(data, 1)
        assignments.pop(screenshot_index, None)
        await _edit_review(query, plan, cards, assignments)
        return REVIEW

    if data.startswith("category_plan_card:"):
        parts = data.split(":")
        screenshot_index = _int_or_none(parts[1] if len(parts) > 1 else None)
        card_id = _int_or_none(parts[2] if len(parts) > 2 else None)
        if not screenshot_index or not card_id or not _find_recommendation(plan, screenshot_index):
            await query.message.edit_text("Не удалось выбрать карту. Запустите анализ заново.")
            context.user_data.clear()
            return ConversationHandler.END

        allowed_card_ids = {card.card_id for card in cards}
        if card_id not in allowed_card_ids:
            await query.message.edit_text("Эта карта не найдена в вашем списке. Запустите анализ заново.")
            context.user_data.clear()
            return ConversationHandler.END

        for assigned_screenshot, assigned_card_id in list(assignments.items()):
            if assigned_screenshot != screenshot_index and assigned_card_id == card_id:
                assignments.pop(assigned_screenshot, None)
        assignments[screenshot_index] = card_id
        await _edit_review(query, plan, cards, assignments)
        return REVIEW

    if data != "category_plan_apply":
        return REVIEW

    updates = _updates_from_assignments(plan, assignments)
    if not updates:
        await query.answer("Сначала выберите хотя бы одну карту для обновления.", show_alert=True)
        return REVIEW

    await query.message.edit_text("💾 Делаю бэкап базы и обновляю выбранные карты...")
    try:
        await asyncio.to_thread(backup_database)
        updated_count = await asyncio.to_thread(replace_card_categories_many, query.from_user.id, updates)
    except Exception as exc:
        logger.exception("Failed to apply screenshot category plan: %s", exc)
        await query.message.edit_text("❌ Не удалось обновить категории. База не должна была измениться частично.")
        context.user_data.clear()
        return ConversationHandler.END

    add_user_event(query.from_user.id, "category_plan_applied", f"Обновлено карт: {updated_count}")
    context.user_data.clear()
    await query.message.edit_text(f"✅ Категории обновлены для карт: {updated_count}.")
    await context.bot.send_message(query.from_user.id, "Что дальше?", reply_markup=main_menu_keyboard())
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.edit_text("❌ Выбор выгодных категорий отменён.")
        await context.bot.send_message(update.effective_user.id, "Возвращаемся в меню.", reply_markup=main_menu_keyboard())
    else:
        await update.message.reply_text("Выбор выгодных категорий отменён.", reply_markup=main_menu_keyboard())
    return ConversationHandler.END


def _card_profiles(user_id: int) -> list[CardProfile]:
    profiles = []
    for card in get_user_cards_with_categories(user_id):
        active_categories = tuple(card["categories"]) if card["categories_current"] else ()
        profiles.append(
            CardProfile(
                card_id=card["card_id"],
                bank=card["bank"],
                card_name=card["card_name"],
                day_of_month=card["day_of_month"],
                active_categories=active_categories,
            )
        )
    return profiles


def _assignments(context: ContextTypes.DEFAULT_TYPE) -> dict[int, int]:
    return context.user_data.setdefault("category_plan_assignments", {})


def _format_review_text(
    plan: ScreenshotPlan,
    cards: list[CardProfile],
    assignments: dict[int, int],
) -> str:
    return format_screenshot_plan_preview(plan, _card_label_map(cards), assignments)


def _format_card_choice_text(recommendation: ScreenshotRecommendation) -> str:
    lines = [f"📸 *Скриншот #{recommendation.screenshot_index}*", ""]
    detected = " / ".join(part for part in (recommendation.detected_bank, recommendation.detected_card_name) if part)
    if detected:
        lines.append(f"Распознано на экране: {md(detected)}")
    lines.append("Выберите, какую вашу карту обновить этими категориями:")
    lines.append("")
    for category in recommendation.categories:
        lines.append(f"• *{md(category.category)}* — {category.percent:g}%")
    return "\n".join(lines)


def _updates_from_assignments(plan: ScreenshotPlan, assignments: dict[int, int]) -> dict[int, list[tuple[str, float]]]:
    updates = {}
    by_index = {item.screenshot_index: item for item in plan.recommendations}
    for screenshot_index, card_id in assignments.items():
        recommendation = by_index.get(screenshot_index)
        if not recommendation or not recommendation.categories:
            continue
        updates[card_id] = [
            (category.category, category.percent)
            for category in recommendation.categories
        ]
    return updates


async def _edit_review(query, plan: ScreenshotPlan, cards: list[CardProfile], assignments: dict[int, int]):
    await _safe_edit(
        query.message,
        _format_review_text(plan, cards, assignments),
        parse_mode="Markdown",
        reply_markup=review_keyboard(plan, cards, assignments),
    )


async def _safe_edit(message, text: str, **kwargs):
    try:
        await message.edit_text(text, **kwargs)
    except BadRequest as exc:
        error_text = str(exc)
        if "Message is not modified" in error_text:
            return
        if "Message can't be edited" in error_text or "message can't be edited" in error_text.lower():
            await message.reply_text(text, **kwargs)
            return
        raise


async def _reply_entry(update: Update, text: str, **kwargs):
    if update.callback_query:
        await update.callback_query.message.reply_text(text, **kwargs)
    else:
        await update.message.reply_text(text, **kwargs)


def _get_image_file(message):
    if message.photo:
        return message.photo[-1], "image/jpeg"
    if message.document and (message.document.mime_type or "").startswith("image/"):
        return message.document, message.document.mime_type
    return None, "image/jpeg"


async def _download_file_bytes(image_file) -> bytes:
    file = await image_file.get_file()
    buffer = BytesIO()
    await file.download_to_memory(out=buffer)
    return buffer.getvalue()


def _find_recommendation(plan: ScreenshotPlan, screenshot_index: int) -> Optional[ScreenshotRecommendation]:
    for recommendation in plan.recommendations:
        if recommendation.screenshot_index == screenshot_index:
            return recommendation
    return None


def _card_label_map(cards: list[CardProfile]) -> dict[int, str]:
    return {card.card_id: _card_label(card) for card in cards}


def _card_label(card: CardProfile) -> str:
    return f"{card.bank} / {card.card_name}"


def _short_label(value: str, limit: int = 44) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _parse_callback_int(data: str, index: int) -> int:
    parts = data.split(":")
    return _int_or_none(parts[index] if len(parts) > index else None) or 0


def _int_or_none(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


category_planner_handler = ConversationHandler(
    entry_points=[
        MessageHandler(filters.Regex(f"^{re.escape(MENU_LABEL)}$"), handle_category_plan),
        CommandHandler("category_plan", handle_category_plan),
        CallbackQueryHandler(handle_category_plan, pattern=r"^category_plan_start$"),
    ],
    states={
        COLLECT: [
            MessageHandler(filters.PHOTO | filters.Document.IMAGE, collect_image),
            MessageHandler(filters.TEXT & ~filters.COMMAND, collect_text),
        ],
        REVIEW: [
            CallbackQueryHandler(handle_review_callback, pattern=r"^category_plan_"),
        ],
    },
    fallbacks=[
        CommandHandler("cancel", cancel),
        CallbackQueryHandler(cancel, pattern=r"^category_plan_cancel$"),
    ],
    allow_reentry=True,
    per_message=False,
)
