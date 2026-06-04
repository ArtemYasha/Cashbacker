import base64
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from io import BytesIO
from typing import Iterable, Optional

from config import (
    OCR_PROVIDER,
    OPENAI_API_KEY,
    OPENAI_OCR_MODEL,
    OPENAI_OCR_TIMEOUT,
    TESSERACT_CMD,
    TESSERACT_CONFIG,
    TESSERACT_LANGS,
)
from services.formatting import md
from services.synonyms import find_main_category
from services.ui import percent_text


class OcrUnavailable(RuntimeError):
    pass


class OcrError(RuntimeError):
    pass


@dataclass(frozen=True)
class CashbackCategory:
    category: str
    percent: float


_PERCENT_RE = re.compile(r"(?P<percent>\d{1,3}(?:[,.]\d{1,2})?)\s*%")
_TRIM_RE = re.compile(r"^[\s\-–—:;,.•·*✅☑️✔️]+|[\s\-–—:;,.•·*]+$")


def parse_cashback_text(text: str) -> list[CashbackCategory]:
    categories: list[CashbackCategory] = []
    seen = set()
    lines = [
        re.sub(r"\s+", " ", raw_line.replace("\xa0", " ")).strip()
        for raw_line in re.split(r"[\n\r]+", text or "")
    ]
    lines = [line for line in lines if line]

    for index, line in enumerate(lines):
        match = _PERCENT_RE.search(line)
        if not match:
            continue

        try:
            percent = float(match.group("percent").replace(",", "."))
        except ValueError:
            continue
        if not 0 <= percent <= 100:
            continue

        category = _category_from_percent_line(line, match)
        if not category:
            category = _nearby_category_line(lines, index)
        if not category:
            continue

        normalized = normalize_category_name(category)
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        categories.append(CashbackCategory(normalized, percent))

    return categories


def normalize_category_name(value: str) -> str:
    value = _TRIM_RE.sub("", value or "")
    value = re.sub(r"\b(?:кэшбэк|cashback|cash back|до|на|за|категория)\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\s+", " ", value).strip(" -–—:;,.")
    if not value:
        return ""
    return find_main_category(value)


def merge_categories(existing: Iterable[tuple[str, float]], new_items: Iterable[CashbackCategory]):
    merged = list(existing or [])
    existing_keys = {str(category).lower() for category, _ in merged}
    added = []
    skipped = []

    for item in new_items:
        if not item.category:
            continue
        key = item.category.lower()
        if key in existing_keys:
            skipped.append(item)
            continue
        existing_keys.add(key)
        merged.append((item.category, item.percent))
        added.append(item)

    return merged, added, skipped


def format_import_result(added: list[CashbackCategory], skipped: Optional[list[CashbackCategory]] = None) -> str:
    skipped = skipped or []
    lines = ["✅ Распознал категории кэшбэка:"]
    for item in added:
        lines.append(f"• *{md(item.category)}*: {percent_text(item.percent)}%")

    if skipped:
        lines.append("")
        lines.append("Уже были в списке и не добавлены повторно:")
        for item in skipped:
            lines.append(f"• {md(item.category)}")

    lines.append("")
    lines.append("Проверьте список. Можно добавить ещё категории или завершить.")
    return "\n".join(lines)


def extract_cashback_categories_from_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> list[CashbackCategory]:
    if not image_bytes:
        raise OcrError("Пустой файл изображения.")

    provider = (OCR_PROVIDER or "ai").lower()
    if provider in ("ai", "mimo", "qwen", "routerai", "xiaomi", "xiaomi-mimo"):
        return _extract_cashback_categories_with_ai(image_bytes, mime_type)

    if provider in ("local", "tesseract"):
        text = extract_text_with_tesseract(image_bytes)
        return parse_cashback_text(text)

    if provider == "auto":
        try:
            categories = _extract_cashback_categories_with_ai(image_bytes, mime_type)
            if categories:
                return categories
        except OcrUnavailable:
            pass
        except OcrError:
            if not OPENAI_API_KEY:
                raise

        try:
            text = extract_text_with_tesseract(image_bytes)
            categories = parse_cashback_text(text)
            if categories or not OPENAI_API_KEY:
                return categories
        except OcrUnavailable:
            if not OPENAI_API_KEY:
                raise

        return _extract_cashback_categories_with_openai(image_bytes, mime_type)

    if provider == "openai":
        return _extract_cashback_categories_with_openai(image_bytes, mime_type)

    raise OcrUnavailable(f"Неизвестный OCR_PROVIDER={OCR_PROVIDER}. Используйте ai, auto, local или openai.")


def _extract_cashback_categories_with_ai(image_bytes: bytes, mime_type: str = "image/jpeg") -> list[CashbackCategory]:
    try:
        from services.category_planner import AiPlannerError, AiUnavailable, ImageInput, recognize_categories_with_ai
    except ImportError as exc:
        raise OcrUnavailable("AI-распознавание не настроено: не удалось загрузить модуль подбора категорий.") from exc

    try:
        offers = recognize_categories_with_ai([ImageInput(image_bytes, mime_type or "image/jpeg")])
    except AiUnavailable as exc:
        raise OcrUnavailable(str(exc)) from exc
    except AiPlannerError as exc:
        raise OcrError(f"AI не смог распознать категории на скриншоте: {exc}") from exc
    except Exception as exc:
        raise OcrError(f"AI не смог распознать категории на скриншоте: {exc}") from exc

    categories: list[CashbackCategory] = []
    seen = set()
    for offer in offers:
        for item in offer.categories:
            category = normalize_category_name(item.category)
            if not category:
                continue
            try:
                percent = float(item.percent)
            except (TypeError, ValueError):
                continue
            if not 0 <= percent <= 100:
                continue
            key = category.lower()
            if key in seen:
                continue
            seen.add(key)
            categories.append(CashbackCategory(category, percent))

    return categories


def extract_text_with_tesseract(image_bytes: bytes) -> str:
    try:
        from PIL import Image, ImageFilter, ImageOps
        import pytesseract
        from pytesseract import TesseractError, TesseractNotFoundError
    except ImportError as exc:
        raise OcrUnavailable(
            "Локальное распознавание не настроено: установите зависимости pillow и pytesseract."
        ) from exc

    if TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

    try:
        image = Image.open(BytesIO(image_bytes))
        image = ImageOps.exif_transpose(image)
        image = image.convert("L")
        image = ImageOps.autocontrast(image)
        width, height = image.size
        if width < 1400:
            scale = 2
            image = image.resize((width * scale, height * scale))
        image = image.filter(ImageFilter.SHARPEN)
        return pytesseract.image_to_string(
            image,
            lang=TESSERACT_LANGS,
            config=TESSERACT_CONFIG,
        )
    except TesseractNotFoundError as exc:
        raise OcrUnavailable(
            "Tesseract OCR не найден. Укажите путь в TESSERACT_CMD или установите Tesseract."
        ) from exc
    except TesseractError as exc:
        raise OcrError(f"Tesseract OCR вернул ошибку: {exc}") from exc
    except OSError as exc:
        raise OcrError("Не удалось открыть изображение для распознавания.") from exc


def _extract_cashback_categories_with_openai(image_bytes: bytes, mime_type: str = "image/jpeg") -> list[CashbackCategory]:
    if not OPENAI_API_KEY:
        raise OcrUnavailable(
            "OpenAI OCR не настроен: добавьте OPENAI_API_KEY или используйте OCR_PROVIDER=local."
        )

    payload = _build_openai_payload(image_bytes, mime_type)
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {OPENAI_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=OPENAI_OCR_TIMEOUT) as response:
            response_body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise OcrError(f"OpenAI OCR вернул ошибку {exc.code}: {details[:300]}") from exc
    except urllib.error.URLError as exc:
        raise OcrError(f"Не удалось подключиться к OpenAI OCR: {exc.reason}") from exc
    except TimeoutError as exc:
        raise OcrError("Распознавание заняло слишком много времени.") from exc

    data = json.loads(response_body)
    output_text = _extract_output_text(data)
    payload_data = _json_from_model_text(output_text)
    return _categories_from_payload(payload_data)


def _build_openai_payload(image_bytes: bytes, mime_type: str):
    encoded = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime_type or 'image/jpeg'};base64,{encoded}"
    prompt = (
        "Распознай на скриншоте банковские категории кэшбэка и проценты. "
        "Верни строго JSON без пояснений в формате "
        '{"categories":[{"category":"АЗС","percent":5}]}. '
        "category — короткое название категории или магазина, percent — число от 0 до 100. "
        "Не придумывай категории, которых не видно. Игнорируй даты, лимиты, заголовки и рекламный текст."
    )
    return {
        "model": OPENAI_OCR_MODEL,
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt},
                    {"type": "input_image", "image_url": data_url, "detail": "high"},
                ],
            }
        ],
        "max_output_tokens": 700,
    }


def _extract_output_text(data) -> str:
    if isinstance(data.get("output_text"), str):
        return data["output_text"]

    chunks = []
    for output in data.get("output", []):
        for content in output.get("content", []):
            text = content.get("text")
            if isinstance(text, str):
                chunks.append(text)
    return "\n".join(chunks).strip()


def _json_from_model_text(text: str):
    clean = (text or "").strip()
    if clean.startswith("```"):
        clean = re.sub(r"^```(?:json)?\s*", "", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\s*```$", "", clean)

    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\}|\[.*\])", clean, flags=re.DOTALL)
        if not match:
            raise OcrError("Не удалось разобрать ответ распознавания.")
        return json.loads(match.group(1))


def _categories_from_payload(payload) -> list[CashbackCategory]:
    if isinstance(payload, dict):
        raw_items = payload.get("categories") or payload.get("items") or payload.get("cashback") or []
    elif isinstance(payload, list):
        raw_items = payload
    else:
        raw_items = []

    categories = []
    seen = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue

        category = item.get("category") or item.get("name") or item.get("title")
        percent = _first_present(item, ("percent", "cashback_percent", "cashback"))
        category = normalize_category_name(str(category or ""))
        try:
            percent_value = float(str(percent).replace(",", ".").replace("%", "").strip())
        except (TypeError, ValueError):
            continue
        if not category or not 0 <= percent_value <= 100:
            continue

        key = category.lower()
        if key in seen:
            continue
        seen.add(key)
        categories.append(CashbackCategory(category, percent_value))

    return categories


def _category_from_percent_line(line: str, match: re.Match) -> str:
    before = line[: match.start()].strip()
    after = line[match.end() :].strip()

    before = _TRIM_RE.sub("", before)
    after = _TRIM_RE.sub("", after)

    if before and not _looks_like_noise(before) and normalize_category_name(before):
        return before
    if after and not _looks_like_noise(after) and normalize_category_name(after):
        return after
    return before or after


def _nearby_category_line(lines: list[str], index: int) -> str:
    for offset in (-1, 1, -2, 2):
        nearby_index = index + offset
        if nearby_index < 0 or nearby_index >= len(lines):
            continue

        candidate = lines[nearby_index]
        if _PERCENT_RE.search(candidate) or _looks_like_noise(candidate):
            continue
        normalized = normalize_category_name(candidate)
        if normalized:
            return candidate
    return ""


def _first_present(item: dict, keys: tuple[str, ...]):
    for key in keys:
        if key in item and item[key] is not None:
            return item[key]
    return None


def _looks_like_noise(value: str) -> bool:
    clean = re.sub(r"[^0-9A-Za-zА-Яа-яЁё]+", "", value)
    if not clean:
        return True
    if clean.isdigit():
        return True
    return len(clean) <= 1
