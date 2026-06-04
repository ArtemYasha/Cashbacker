import asyncio
import logging
from io import BytesIO
from typing import Optional

from telegram import ReplyKeyboardMarkup, Update
from telegram.ext import ContextTypes

from services.category_import import (
    OcrError,
    OcrUnavailable,
    extract_cashback_categories_from_image,
    format_import_result,
    merge_categories,
    parse_cashback_text,
)


logger = logging.getLogger(__name__)


def confirm_import_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [["➕ Добавить ещё категорию", "✅ Завершить"]],
        resize_keyboard=True,
    )


def import_categories_from_text(text: str, context: ContextTypes.DEFAULT_TYPE) -> Optional[tuple[list, list]]:
    if "%" not in text:
        return None

    detected = parse_cashback_text(text)
    if not detected:
        return None

    context.user_data.setdefault("categories", [])
    merged, added, skipped = merge_categories(context.user_data["categories"], detected)
    context.user_data["categories"] = merged
    return added, skipped


async def import_categories_from_photo(update: Update, context: ContextTypes.DEFAULT_TYPE, retry_state: int, confirm_state: int):
    message = update.message
    if not message or not (message.photo or message.document):
        return retry_state

    status_message = await message.reply_text("🔎 Распознаю категории на скриншоте...")
    try:
        image_file, mime_type = _get_image_file(message)
        if not image_file:
            await status_message.edit_text("Отправьте скриншот как фото или изображение-файл.")
            return retry_state

        image_bytes = await _download_file_bytes(image_file)
        detected = await asyncio.to_thread(
            extract_cashback_categories_from_image,
            image_bytes,
            mime_type,
        )
    except OcrUnavailable as exc:
        await status_message.edit_text(
            f"⚙️ {exc}\n\nПока можно ввести категории вручную или вставить их текстом, например: `АЗС 5%`.",
            parse_mode="Markdown",
        )
        return retry_state
    except OcrError as exc:
        logger.warning("Cashback OCR failed: %s", exc)
        await status_message.edit_text(
            "❌ Не удалось распознать категории на скриншоте. "
            "Попробуйте более чёткий скриншот или введите категории вручную."
        )
        return retry_state

    if not detected:
        await status_message.edit_text(
            "❌ На скриншоте не нашёл пары «категория + процент». "
            "Попробуйте другой скриншот или введите категории вручную."
        )
        return retry_state

    context.user_data.setdefault("categories", [])
    merged, added, skipped = merge_categories(context.user_data["categories"], detected)
    context.user_data["categories"] = merged

    if not added:
        await status_message.edit_text(
            "Все распознанные категории уже есть в списке. Можно отправить другой скриншот или завершить."
        )
        await message.reply_text("Что дальше?", reply_markup=confirm_import_keyboard())
        return confirm_state

    await status_message.edit_text(
        format_import_result(added, skipped),
        parse_mode="Markdown",
    )
    await message.reply_text("Что дальше?", reply_markup=confirm_import_keyboard())
    return confirm_state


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
