import base64
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

from config import (
    AI_MAX_SCREENSHOTS,
    AI_PROVIDER,
    AI_TIMEOUT,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    MIMO_API_KEY,
    MIMO_BASE_URL,
    MIMO_MAX_COMPLETION_TOKENS,
    MIMO_MODEL,
)
from services.category_import import normalize_category_name
from services.formatting import md
from services.ui import percent_text


class AiUnavailable(RuntimeError):
    pass


class AiPlannerError(RuntimeError):
    pass


@dataclass(frozen=True)
class ImageInput:
    data: bytes
    mime_type: str = "image/jpeg"


@dataclass(frozen=True)
class CardProfile:
    card_id: int
    bank: str
    card_name: str
    day_of_month: int
    active_categories: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True)
class RecognizedCategory:
    category: str
    percent: float


@dataclass(frozen=True)
class RecognizedCardOffer:
    screenshot_index: int
    bank: str
    card_name: str
    selection_limit: Optional[int]
    categories: tuple[RecognizedCategory, ...]
    confidence: float = 0.0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class CategoryRecommendation:
    card_id: int
    bank: str
    card_name: str
    source_bank: str
    source_card_name: str
    selection_limit: int
    categories: tuple[RecognizedCategory, ...]
    confidence: float
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class CategoryPlan:
    recommendations: tuple[CategoryRecommendation, ...] = ()
    unmatched: tuple[RecognizedCardOffer, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScreenshotRecommendation:
    screenshot_index: int
    detected_bank: str
    detected_card_name: str
    selection_limit: int
    categories: tuple[RecognizedCategory, ...]
    confidence: float
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScreenshotPlan:
    recommendations: tuple[ScreenshotRecommendation, ...] = ()
    warnings: tuple[str, ...] = ()


DEFAULT_SELECTION_LIMIT = 3
MAX_SELECTION_LIMIT = 6

_JSON_BLOCK_RE = re.compile(r"(\{.*\}|\[.*\])", re.DOTALL)
_NON_WORD_RE = re.compile(r"[^0-9a-zа-яё]+", re.IGNORECASE)

_CATEGORY_PRIORITIES = {
    "Супермаркеты": 40,
    "АЗС": 38,
    "Аптеки": 34,
    "Транспорт": 30,
    "Кафе": 28,
    "Рестораны": 28,
    "Маркетплейсы": 26,
    "Одежда": 18,
    "Обувь": 18,
    "Дом": 16,
    "Ремонт": 16,
    "Красота": 14,
    "Развлечения": 12,
    "Такси": 22,
    "Связь": 10,
    "ЖКХ": 10,
}


def analyze_category_plan(images: list[ImageInput], cards: list[CardProfile]) -> CategoryPlan:
    recognized = recognize_categories_with_ai(images, cards)
    return build_category_plan(recognized, cards)


def analyze_screenshot_plan(
    images: list[ImageInput],
    cards: Optional[list[CardProfile]] = None,
) -> ScreenshotPlan:
    recognized = recognize_categories_with_ai(images)
    return build_screenshot_plan(recognized, cards or [], expected_count=len(images))


def recognize_categories_with_ai(
    images: list[ImageInput],
    cards: Optional[list[CardProfile]] = None,
) -> list[RecognizedCardOffer]:
    if not images:
        raise AiPlannerError("Нет скриншотов для анализа.")
    if len(images) > AI_MAX_SCREENSHOTS:
        raise AiPlannerError(f"Можно отправить не больше {AI_MAX_SCREENSHOTS} скриншотов за раз.")
    provider = (AI_PROVIDER or "mimo").lower()
    if provider in {"mimo", "xiaomi", "mimo-v2", "qwen", "routerai"}:
        return _recognize_categories_with_mimo(images)
    if provider == "gemini":
        return _recognize_categories_with_gemini(images)

    raise AiUnavailable("Для подбора категорий поддержаны AI_PROVIDER=mimo или AI_PROVIDER=gemini.")


def _recognize_categories_with_mimo(images: list[ImageInput]) -> list[RecognizedCardOffer]:
    if not MIMO_API_KEY:
        raise AiUnavailable("MIMO_API_KEY не задан. Добавьте ключ MiMo API в .env.")

    payload = _build_mimo_payload(images)
    request = urllib.request.Request(
        _mimo_chat_url(),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {MIMO_API_KEY}",
            "api-key": MIMO_API_KEY,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=AI_TIMEOUT) as response:
            raw_text = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise AiPlannerError(f"MiMo API не ответил корректно: HTTP {exc.code}: {_truncate(body)}") from exc
    except Exception as exc:
        raise AiPlannerError(f"MiMo API не ответил: {exc}") from exc

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise AiPlannerError("MiMo API вернул ответ не в JSON-формате.") from exc

    text = _extract_mimo_message_text(data)
    if not text:
        raise AiPlannerError("MiMo вернул пустой ответ.")
    return parse_ai_response(text)


def _recognize_categories_with_gemini(images: list[ImageInput]) -> list[RecognizedCardOffer]:
    if not GEMINI_API_KEY:
        raise AiUnavailable("GEMINI_API_KEY не задан. Добавьте ключ Gemini API в .env.")

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise AiUnavailable("Не установлена зависимость google-genai. Обновите requirements.txt.") from exc

    client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=AI_TIMEOUT * 1000))
    contents = [_build_ai_prompt()]
    for image in images:
        contents.append(types.Part.from_bytes(data=image.data, mime_type=image.mime_type or "image/jpeg"))

    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
                max_output_tokens=4096,
            ),
        )
    except Exception as exc:
        raise AiPlannerError(f"Gemini API не ответил: {exc}") from exc

    text = getattr(response, "text", "") or ""
    if not text:
        raise AiPlannerError("Gemini вернул пустой ответ.")
    return parse_ai_response(text)


def parse_ai_response(text: str) -> list[RecognizedCardOffer]:
    payload = _json_from_model_text(text)
    if isinstance(payload, dict):
        raw_items = (
            payload.get("items")
            or payload.get("screenshots")
            or payload.get("cards")
            or payload.get("offers")
            or []
        )
    elif isinstance(payload, list):
        raw_items = payload
    else:
        raw_items = []

    offers: list[RecognizedCardOffer] = []
    for index, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            continue

        categories = _parse_categories(raw.get("categories") or raw.get("cashback") or raw.get("items") or [])
        if not categories:
            continue

        screenshot_index = _int_or_default(raw.get("screenshot_index") or raw.get("image_index"), index)
        selection_limit = _optional_int(
            raw.get("selection_limit")
            or raw.get("limit")
            or raw.get("max_categories")
            or raw.get("choose_count")
        )
        confidence = _float_or_default(raw.get("confidence"), 0.0)
        warnings = tuple(str(item).strip() for item in (raw.get("warnings") or []) if str(item).strip())
        offers.append(
            RecognizedCardOffer(
                screenshot_index=screenshot_index,
                bank=str(raw.get("bank") or raw.get("bank_name") or "").strip(),
                card_name=str(raw.get("card") or raw.get("card_name") or raw.get("product") or "").strip(),
                selection_limit=selection_limit,
                categories=tuple(categories),
                confidence=max(0.0, min(1.0, confidence)),
                warnings=warnings,
            )
        )

    return offers


def build_category_plan(recognized: list[RecognizedCardOffer], cards: list[CardProfile]) -> CategoryPlan:
    warnings: list[str] = []
    unmatched: list[RecognizedCardOffer] = []
    buckets: dict[int, dict] = {}

    for offer in recognized:
        profile, match_confidence, match_warning = match_offer_to_card(offer, cards)
        if not profile:
            unmatched.append(offer)
            continue

        bucket = buckets.setdefault(
            profile.card_id,
            {
                "profile": profile,
                "source_bank": offer.bank,
                "source_card_name": offer.card_name,
                "selection_limit": _normalize_selection_limit(offer.selection_limit, warnings),
                "confidence": min(offer.confidence or 1.0, match_confidence),
                "warnings": [],
                "categories": {},
            },
        )
        bucket["confidence"] = min(bucket["confidence"], offer.confidence or match_confidence, match_confidence)
        if match_warning:
            bucket["warnings"].append(match_warning)
        bucket["warnings"].extend(offer.warnings)

        if offer.selection_limit:
            bucket["selection_limit"] = max(bucket["selection_limit"], _normalize_selection_limit(offer.selection_limit, warnings))

        for category in offer.categories:
            normalized = normalize_category_name(category.category)
            if not normalized:
                continue
            existing = bucket["categories"].get(normalized)
            if existing is None or category.percent > existing.percent:
                bucket["categories"][normalized] = RecognizedCategory(normalized, category.percent)

    recommendations = []
    for bucket in buckets.values():
        profile = bucket["profile"]
        categories = sorted(
            bucket["categories"].values(),
            key=lambda item: (score_category(item.category, item.percent), item.percent, item.category),
            reverse=True,
        )
        picked = tuple(categories[: bucket["selection_limit"]])
        if not picked:
            continue
        recommendations.append(
            CategoryRecommendation(
                card_id=profile.card_id,
                bank=profile.bank,
                card_name=profile.card_name,
                source_bank=bucket["source_bank"],
                source_card_name=bucket["source_card_name"],
                selection_limit=bucket["selection_limit"],
                categories=picked,
                confidence=max(0.0, min(1.0, bucket["confidence"])),
                warnings=tuple(_unique(bucket["warnings"])),
            )
        )

    recommendations.sort(key=lambda item: (item.bank.lower(), item.card_name.lower()))
    if unmatched:
        warnings.append("Часть скриншотов не удалось надежно сопоставить с вашими картами.")

    return CategoryPlan(
        recommendations=tuple(recommendations),
        unmatched=tuple(unmatched),
        warnings=tuple(_unique(warnings)),
    )


def build_screenshot_plan(
    recognized: list[RecognizedCardOffer],
    cards: Optional[list[CardProfile]] = None,
    expected_count: Optional[int] = None,
) -> ScreenshotPlan:
    warnings: list[str] = []
    recommendations: list[ScreenshotRecommendation] = []
    cards = cards or []
    selected_by_screenshot, skipped_by_screenshot = _pick_global_screenshot_categories(recognized, cards)

    seen_indexes = set()
    for offer in sorted(recognized, key=lambda item: item.screenshot_index):
        seen_indexes.add(offer.screenshot_index)
        local_warnings = list(offer.warnings) + skipped_by_screenshot.get(offer.screenshot_index, [])
        selection_limit = _normalize_selection_limit(offer.selection_limit, warnings)
        picked = tuple(selected_by_screenshot.get(offer.screenshot_index, ())[:selection_limit])
        if not picked:
            if offer.categories:
                local_warnings.append("После исключения дублей не осталось более выгодных уникальных категорий.")
            else:
                local_warnings.append("На скриншоте не удалось уверенно найти категории с процентами.")

        recommendations.append(
            ScreenshotRecommendation(
                screenshot_index=offer.screenshot_index,
                detected_bank=offer.bank,
                detected_card_name=offer.card_name,
                selection_limit=selection_limit,
                categories=picked,
                confidence=offer.confidence,
                warnings=tuple(_unique(local_warnings)),
            )
        )

    if expected_count:
        for screenshot_index in range(1, expected_count + 1):
            if screenshot_index in seen_indexes:
                continue
            recommendations.append(
                ScreenshotRecommendation(
                    screenshot_index=screenshot_index,
                    detected_bank="",
                    detected_card_name="",
                    selection_limit=DEFAULT_SELECTION_LIMIT,
                    categories=(),
                    confidence=0.0,
                    warnings=("AI не вернул данные по этому скриншоту. Попробуйте отправить его крупнее и четче.",),
                )
            )

    recommendations.sort(key=lambda item: item.screenshot_index)
    return ScreenshotPlan(recommendations=tuple(recommendations), warnings=tuple(_unique(warnings)))


def match_offer_to_card(
    offer: RecognizedCardOffer,
    cards: list[CardProfile],
) -> tuple[Optional[CardProfile], float, str]:
    if not cards:
        return None, 0.0, ""

    scored = []
    for card in cards:
        bank_score = _similarity(offer.bank, card.bank)
        card_score = _similarity(offer.card_name, card.card_name)
        if offer.bank and offer.card_name:
            score = bank_score * 0.65 + card_score * 0.35
        elif offer.bank:
            score = bank_score * 0.82
        elif offer.card_name:
            score = card_score * 0.72
        else:
            score = 0.0
        scored.append((score, card))

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_card = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0

    if best_score < 0.55:
        return None, best_score, ""
    if second_score > 0 and best_score - second_score < 0.08 and best_score < 0.9:
        return None, best_score, ""

    warning = ""
    if best_score < 0.7:
        warning = "Совпадение карты определено не идеально, проверьте перед подтверждением."
    return best_card, best_score, warning


def _pick_global_screenshot_categories(
    recognized: list[RecognizedCardOffer],
    cards: list[CardProfile],
) -> tuple[dict[int, list[RecognizedCategory]], dict[int, list[str]]]:
    selected: dict[int, list[RecognizedCategory]] = {offer.screenshot_index: [] for offer in recognized}
    skipped: dict[int, list[str]] = {offer.screenshot_index: [] for offer in recognized}
    limits = {
        offer.screenshot_index: _normalize_selection_limit(offer.selection_limit, [])
        for offer in recognized
    }

    existing_best: dict[str, RecognizedCategory] = {}
    for card in cards:
        for category_name, percent in card.active_categories:
            normalized = normalize_category_name(category_name)
            if not normalized:
                continue
            candidate = RecognizedCategory(normalized, float(percent))
            current = existing_best.get(normalized.lower())
            if current is None or candidate.percent > current.percent:
                existing_best[normalized.lower()] = candidate

    candidates = []
    for offer in recognized:
        categories_by_name: dict[str, RecognizedCategory] = {}
        for category in offer.categories:
            normalized = normalize_category_name(category.category)
            if not normalized:
                continue
            item = RecognizedCategory(normalized, category.percent)
            current = categories_by_name.get(normalized.lower())
            if current is None or item.percent > current.percent:
                categories_by_name[normalized.lower()] = item

        for item in categories_by_name.values():
            existing = existing_best.get(item.category.lower())
            if existing and existing.percent >= item.percent:
                _add_limited_warning(
                    skipped[offer.screenshot_index],
                    f"{item.category} {percent_text(item.percent)}% не беру: уже есть {percent_text(existing.percent)}% на действующей карте.",
                )
                continue
            candidates.append((score_category(item.category, item.percent), item.percent, item.category, offer.screenshot_index, item))

    candidates.sort(reverse=True)
    used_categories = set()
    for _, _, _, screenshot_index, category in candidates:
        if len(selected[screenshot_index]) >= limits[screenshot_index]:
            continue
        key = category.category.lower()
        if key in used_categories:
            _add_limited_warning(
                skipped[screenshot_index],
                f"{category.category} {percent_text(category.percent)}% не беру: выгоднее выбрать эту категорию на другом скриншоте.",
            )
            continue
        selected[screenshot_index].append(category)
        used_categories.add(key)

    for screenshot_index, categories in selected.items():
        categories.sort(
            key=lambda item: (score_category(item.category, item.percent), item.percent, item.category),
            reverse=True,
        )

    return selected, skipped


def _add_limited_warning(warnings: list[str], text: str, limit: int = 3):
    if len(warnings) >= limit or text in warnings:
        return
    warnings.append(text)


def score_category(category: str, percent: float) -> float:
    normalized = normalize_category_name(category)
    priority = 0
    lowered = normalized.lower()
    for name, value in _CATEGORY_PRIORITIES.items():
        if name.lower() in lowered or lowered in name.lower():
            priority = max(priority, value)
    return float(percent) * 100 + priority


def plan_to_updates(plan: CategoryPlan) -> dict[int, list[tuple[str, float]]]:
    return {
        recommendation.card_id: [
            (category.category, category.percent)
            for category in recommendation.categories
        ]
        for recommendation in plan.recommendations
    }


def format_category_plan_preview(plan: CategoryPlan) -> str:
    if not plan.recommendations:
        return (
            "❌ Не удалось собрать рекомендации по вашим картам.\n\n"
            "Проверьте, что на скриншотах видны банк, название карты, категории и проценты."
        )

    lines = ["🧠 *Рекомендации по категориям месяца*", ""]
    for recommendation in plan.recommendations:
        lines.append(f"🏦 *{md(recommendation.bank)} — {md(recommendation.card_name)}*")
        lines.append(f"Выбрать {recommendation.selection_limit} кат.:")
        for category in recommendation.categories:
            lines.append(f"• *{md(category.category)}* — {percent_text(category.percent)}%")
        if recommendation.warnings:
            lines.extend(f"⚠️ {md(warning)}" for warning in recommendation.warnings)
        lines.append("")

    if plan.unmatched:
        lines.append("Не буду обновлять без уверенного совпадения:")
        for item in plan.unmatched:
            label = " / ".join(part for part in (item.bank, item.card_name) if part) or f"скриншот #{item.screenshot_index}"
            lines.append(f"• {md(label)}")
        lines.append("")

    if plan.warnings:
        lines.extend(f"⚠️ {md(warning)}" for warning in plan.warnings)
        lines.append("")

    lines.append("Если всё выглядит правильно, нажмите «✅ Обновить категории».")
    return "\n".join(lines).strip()


def format_screenshot_plan_preview(
    plan: ScreenshotPlan,
    card_labels: Optional[dict[int, str]] = None,
    assignments: Optional[dict[int, int]] = None,
) -> str:
    if not plan.recommendations:
        return (
            "❌ Не удалось распознать категории на скриншотах.\n\n"
            "Попробуйте более чёткие скриншоты, где видны названия категорий и проценты."
        )

    card_labels = card_labels or {}
    assignments = assignments or {}
    lines = ["🧠 *Выгодные категории по скриншотам*", ""]

    for item in plan.recommendations:
        lines.append(f"📸 *Скриншот #{item.screenshot_index}*")
        detected = " / ".join(part for part in (item.detected_bank, item.detected_card_name) if part)
        if detected:
            lines.append(f"Распознано на экране: {md(detected)}")
        else:
            lines.append("Банк и карта не определены. Это нормально: выберите карту кнопкой ниже.")

        assigned_card_id = assignments.get(item.screenshot_index)
        if assigned_card_id:
            lines.append(f"Карта для обновления: *{md(card_labels.get(assigned_card_id, 'выбрана'))}*")
        else:
            lines.append("Карта для обновления: *не выбрана*")

        lines.append(f"Рекомендуется выбрать {item.selection_limit} кат.:")
        if item.categories:
            for category in item.categories:
                lines.append(f"• *{md(category.category)}* — {percent_text(category.percent)}%")
        else:
            lines.append("• категории не распознаны")

        if item.warnings:
            lines.extend(f"⚠️ {md(warning)}" for warning in item.warnings)
        lines.append("")

    if plan.warnings:
        lines.extend(f"⚠️ {md(warning)}" for warning in plan.warnings)
        lines.append("")

    lines.append("Выберите карту для каждого скриншота. Обновятся только те карты, которые вы привяжете вручную.")
    return "\n".join(lines).strip()


def _mimo_chat_url() -> str:
    base = MIMO_BASE_URL.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _build_mimo_payload(images: list[ImageInput], cards: Optional[list[CardProfile]] = None) -> dict:
    content = [{"type": "text", "text": _build_ai_prompt()}]
    for index, image in enumerate(images, start=1):
        mime_type = image.mime_type or "image/jpeg"
        encoded = base64.b64encode(image.data).decode("ascii")
        content.append({"type": "text", "text": f"Скриншот #{index}"})
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{encoded}"}})

    return {
        "model": MIMO_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a strict OCR/vision parser for Russian banking cashback screenshots. "
                    "Return only valid JSON. Do not guess text from icons or UI colors."
                ),
            },
            {"role": "user", "content": content},
        ],
        "temperature": 0.1,
        "max_tokens": MIMO_MAX_COMPLETION_TOKENS,
        "stream": False,
    }


def _extract_mimo_message_text(data: dict) -> str:
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        return ""

    message = (choices[0] or {}).get("message") or {}
    content = message.get("content") or ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict)
        ).strip()
    return str(content).strip()


def _truncate(value: str, limit: int = 600) -> str:
    clean = (value or "").strip()
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip() + "..."


def _build_ai_prompt() -> str:
    return (
        "Analyze Russian banking app screenshots with monthly cashback categories.\n"
        "Process each screenshot separately and return one JSON object per screenshot_index.\n\n"
        "CRITICAL OCR RULES:\n"
        "- Extract only visible cashback category rows where a percentage and a category label belong to the same row/block.\n"
        "- Copy the category label from the screenshot exactly enough to preserve meaning: "
        "'Все покупки', 'Топливо в Городе', 'Такси', 'Автоуслуги' must stay those labels.\n"
        "- Copy the visible percent exactly: 1% stays 1, 6% stays 6, 20% stays 20.\n"
        "- Do not read small help icons, question marks, info bubbles, status bar text, clocks, dates, "
        "selection counters like '0 из 3', footnotes, links, terms text, loyalty program text, or tiny explanatory text as categories.\n"
        "- Ignore tiny numbers in explanations or footnotes, for example '0,1%' in terms text. "
        "A percentage is valid only when it is part of a category row.\n"
        "- Do not infer a category from an icon. If the text is unclear, skip that row and add a warning.\n"
        "- Do not invent bank, card, category names, or percents. If bank/card is not clearly visible, leave it empty.\n"
        "- If the screenshot says 'Автоуслуги', return 'Автоуслуги', not 'Автотовары'.\n"
        "- If the screenshot says 'Такси', return 'Такси', not a visually similar OCR error like 'Ими'.\n\n"
        f"If the visible selection limit is not clear, use selection_limit={DEFAULT_SELECTION_LIMIT}.\n"
        "Return strictly JSON without Markdown in this format:\n"
        '{"items":[{"screenshot_index":1,"bank":"","card":"","selection_limit":3,'
        '"categories":[{"category":"Все покупки","percent":1},{"category":"Топливо в Городе","percent":6},'
        '{"category":"Такси","percent":5},{"category":"Автоуслуги","percent":5}],'
        '"confidence":0.9,"warnings":[]}]}'
    )


def _parse_categories(raw_items) -> list[RecognizedCategory]:
    categories = []
    seen = set()
    if not isinstance(raw_items, list):
        return categories

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("category") or item.get("name") or item.get("title") or "").strip()
        percent = _parse_percent(item.get("percent") or item.get("cashback_percent") or item.get("cashback"))
        normalized = normalize_category_name(name)
        if not normalized or percent is None or not 0 <= percent <= 100:
            continue
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        categories.append(RecognizedCategory(normalized, percent))
    return categories


def _json_from_model_text(text: str):
    clean = (text or "").strip()
    if clean.startswith("```"):
        clean = re.sub(r"^```(?:json)?\s*", "", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\s*```$", "", clean)

    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        match = _JSON_BLOCK_RE.search(clean)
        if not match:
            raise AiPlannerError("Не удалось разобрать JSON от AI.")
        return json.loads(match.group(1))


def _normalize_selection_limit(value: Optional[int], warnings: list[str]) -> int:
    if not value or value <= 0:
        warnings.append(f"Лимит выбора не найден, по умолчанию беру {DEFAULT_SELECTION_LIMIT} категории.")
        return DEFAULT_SELECTION_LIMIT
    if value > MAX_SELECTION_LIMIT:
        warnings.append(f"Лимит выбора {value} выглядит слишком большим, ограничиваю до {MAX_SELECTION_LIMIT}.")
        return MAX_SELECTION_LIMIT
    return value


def _similarity(left: str, right: str) -> float:
    left_norm = _normalize_match_text(left)
    right_norm = _normalize_match_text(right)
    if not left_norm or not right_norm:
        return 0.0
    if left_norm == right_norm:
        return 1.0
    if left_norm in right_norm or right_norm in left_norm:
        return 0.92
    return SequenceMatcher(None, left_norm, right_norm).ratio()


def _normalize_match_text(value: str) -> str:
    value = (value or "").lower().replace("ё", "е")
    return _NON_WORD_RE.sub("", value)


def _parse_percent(value) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", ".").replace("%", "").strip())
    except ValueError:
        return None


def _optional_int(value) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(float(str(value).strip()))
    except ValueError:
        return None


def _int_or_default(value, default: int) -> int:
    parsed = _optional_int(value)
    return parsed if parsed is not None else default


def _float_or_default(value, default: float) -> float:
    try:
        return float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return default


def _unique(items: list[str]) -> list[str]:
    result = []
    seen = set()
    for item in items:
        clean = str(item).strip()
        key = clean.lower()
        if not clean or key in seen:
            continue
        seen.add(key)
        result.append(clean)
    return result
