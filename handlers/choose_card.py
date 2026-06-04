import logging
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from telegram.ext import ContextTypes, CallbackContext
from services.db import (
    check_subscription,
    get_user_cards,
    get_card_categories,
    get_user_categories_with_ids,
    log_search_event,
)
from services.synonyms import find_main_category, suggest_categories
from services.formatting import md
from services.ui import format_best_card_result, hide_main_menu

logger = logging.getLogger(__name__)

SEARCH_PROMPT = (
    "Напишите категорию, магазин или часть названия: например, `аптека`, `АЗС`, `магнит`.\n"
    "Можно писать с опечатками. Если не помните точное название, нажмите «📋 Мои категории»."
)

# Функция для команды /choose_card
async def handle_choose_card_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await prompt_category_search(update, context)


def _message_target(update: Update):
    return update.callback_query.message if update.callback_query else update.message


def _unique_user_categories(user_id: int):
    categories = sorted({cat_name for _, cat_name in get_user_categories_with_ids(user_id)})
    return categories


async def _send_or_edit(update: Update, text: str, reply_markup=None, parse_mode: str = "Markdown"):
    if update.callback_query:
        await update.callback_query.message.edit_text(text, parse_mode=parse_mode, reply_markup=reply_markup)
    else:
        await update.message.reply_text(text, parse_mode=parse_mode, reply_markup=reply_markup)


async def _ensure_search_ready(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user_id = update.effective_user.id
    sub_status = check_subscription(user_id)
    if sub_status not in ("active", "trial"):
        await _send_or_edit(update, "❌ Подписка неактивна. Оформите подписку в «💳 Моя подписка».")
        return False

    cards = get_user_cards(user_id)
    if not cards:
        await _send_or_edit(
            update,
            "🔔 У вас пока нет добавленных карт.\nНажмите «🆕 Добавить новую карту» в меню."
        )
        return False

    categories = get_user_categories_with_ids(user_id)
    if not categories:
        await _send_or_edit(update, "❌ На ваших картах нет категорий кэшбэка.")
        return False

    return True


async def prompt_category_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _ensure_search_ready(update, context):
        return

    if update.message:
        await hide_main_menu(update, context)

    context.user_data["search_mode"] = True
    user_id = update.effective_user.id
    examples = _unique_user_categories(user_id)[:5]
    text = SEARCH_PROMPT
    if examples:
        text += "\n\nВаши категории: " + ", ".join(f"*{md(category)}*" for category in examples)

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📋 Мои категории", callback_data="search_hints")],
        [InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]
    ])

    await _send_or_edit(update, text, parse_mode="Markdown", reply_markup=keyboard)


async def handle_find_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = " ".join(context.args).strip()
    if not query:
        await prompt_category_search(update, context)
        return
    await handle_category_text_search(update, context, query, search_mode=True)


async def handle_category_text_search(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    query_text: str = None,
    search_mode: bool = True,
):
    user_id = update.effective_user.id
    if not await _ensure_search_ready(update, context):
        return

    query_text = (query_text or update.message.text or "").strip()
    if not query_text:
        await prompt_category_search(update, context)
        return

    if search_mode:
        context.user_data["search_mode"] = True

    category = find_main_category(query_text)
    user_categories = _unique_user_categories(user_id)
    suggestions = suggest_categories(query_text, user_categories)
    context.user_data["search_suggestions"] = {str(i): category for i, category in enumerate(suggestions)}
    best_pct, _ = find_best_cards(user_id, category)
    log_search_event(user_id, query_text, category, best_pct > 0)
    text, buttons = build_category_result(user_id, category, search_mode=search_mode, suggestions=suggestions)
    if update.message:
        await hide_main_menu(update, context)
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))

# Функция «Назад к категориям»
async def back_to_categories(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE):
    user_id = query.from_user.id
    sub_status = check_subscription(user_id)
    if sub_status not in ("active", "trial"):
        await query.message.edit_text(
            "❌ Подписка не активна. Оформите подписку в «💳 Моя подписка»."
        )
        return

    cards = get_user_cards(user_id)
    if not cards:
        await query.message.edit_text(
            "❌ У вас пока нет добавленных карт.\n"
            "Добавьте карту в разделе «🆕 Новая карта»."
        )
        return

    categories = get_user_categories_with_ids(user_id)
    if not categories:
        await query.message.edit_text("❌ На ваших картах нет категорий кэшбэка.")
        return

    # Получаем уникальные названия категорий
    unique_category_names = list(set(cat_name for _, cat_name in categories))
    unique_category_names.sort()

    # Обновляем сопоставление
    category_mapping = {str(i): cat_name for i, cat_name in enumerate(unique_category_names)}
    context.user_data['category_mapping'] = category_mapping

    # Формируем кнопки
    buttons = []
    for idx, cat_name in enumerate(unique_category_names):
        cb_data = f"choose_category_{idx}"
        buttons.append([InlineKeyboardButton(cat_name, callback_data=cb_data)])

    # Добавим 2 строки:
    #   1) «Здесь нет нужной категории»
    #   2) «Меню»
    buttons.append([InlineKeyboardButton("🚫 Здесь нет нужной категории", callback_data="no_such_category")])
    buttons.append([InlineKeyboardButton("🔙 Меню", callback_data="go_menu")])

    markup = InlineKeyboardMarkup(buttons)
    await query.message.edit_text("🔍 Выберите категорию:", reply_markup=markup)

# Обработчик колбэков
async def handle_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    data = query.data
    logger.info(f"Received callback data: {data}")
    await query.answer()

    if data == "choose_card":
        await prompt_category_search(update, context)
    elif data == "search_again":
        await prompt_category_search(update, context)
    elif data == "search_hints":
        await show_search_hints(query, context)
    elif data.startswith("search_suggest_"):
        await handle_search_suggestion(query, context)
    elif data.startswith("choose_category_"):
        await handle_category_selection(query, context)
    elif data == "no_such_category":
        await handle_no_such_category(query, context)

    # Новый блок:
    elif data == "open_best_cards":
        # Вызываем меню выбора «Дебетовые / Кредитные» из модуля best_cards
        from handlers.best_cards import handle_best_cards_menu
        # Чтобы передать управление именно через update.callback_query,
        # используем тот же update, а внутри handle_best_cards_menu
        # оно отредактирует / отправит нужное сообщение
        await handle_best_cards_menu(update, context)


# Обработка выбора категории
async def handle_category_selection(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE):
    # Извлекаем индекс из callback_data
    idx = query.data.split("choose_category_")[1]  # Например, "0"
    category_mapping = context.user_data.get('category_mapping', {})
    cat_chosen = category_mapping.get(idx)
    if not cat_chosen:
        await query.message.edit_text("❌ Ошибка: категория не найдена.")
        return

    text, buttons = build_category_result(query.from_user.id, cat_chosen)
    await query.message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))


async def show_search_hints(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE):
    user_id = query.from_user.id
    categories = _unique_user_categories(user_id)
    if not categories:
        await query.message.edit_text(
            "Категорий пока нет. Добавьте карту или обновите категории кэшбэка.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]])
        )
        return

    visible_categories = categories[:20]
    context.user_data["search_suggestions"] = {
        str(i): category for i, category in enumerate(visible_categories)
    }

    buttons = [
        [InlineKeyboardButton(category, callback_data=f"search_suggest_{idx}")]
        for idx, category in enumerate(visible_categories)
    ]
    buttons.append([InlineKeyboardButton("🔎 Новый поиск", callback_data="search_again")])
    buttons.append([InlineKeyboardButton("🔙 В меню", callback_data="go_menu")])

    text = "📋 Категории, которые уже есть на ваших картах:"
    if len(categories) > len(visible_categories):
        text += f"\nПоказаны первые {len(visible_categories)} из {len(categories)}."

    await query.message.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons))


async def handle_search_suggestion(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE):
    idx = query.data.split("search_suggest_")[1]
    category = context.user_data.get("search_suggestions", {}).get(idx)
    if not category:
        await query.message.edit_text(
            "Подсказка устарела. Запустите поиск еще раз.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔎 Новый поиск", callback_data="search_again")]])
        )
        return

    text, buttons = build_category_result(query.from_user.id, category, search_mode=True)
    await query.message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))


def find_best_cards(user_id: int, category: str):
    best_pct = 0.0
    best_cards = []
    for (cid, bank, card_name, day) in get_user_cards(user_id):
        for (cat_name, pct) in get_card_categories(cid):
            main_cat = find_main_category(cat_name)
            if main_cat.lower() == category.lower():
                if pct > best_pct:
                    best_pct = pct
                    best_cards = [(bank, card_name, pct)]
                elif abs(pct - best_pct) < 1e-9:
                    best_cards.append((bank, card_name, pct))
    return best_pct, best_cards


def build_category_result(user_id: int, category: str, search_mode: bool = False, suggestions=None):
    cards = get_user_cards(user_id)
    if not cards:
        return "❌ У вас пока нет добавленных карт.", [[InlineKeyboardButton("🔙 В меню", callback_data="go_menu")]]

    best_pct, best_cards = find_best_cards(user_id, category)
    if best_pct == 0:
        text = (
            f"❌ По категории *{md(category)}* у вас нет кэшбэка.\n"
            "Можно добавить подходящую карту или посмотреть предложения банков."
        )
        if search_mode and suggestions:
            text += "\n\nВозможно, вы имели в виду одну из ваших категорий:"

        buttons = _search_result_buttons(include_offers=True, suggestions=suggestions) if search_mode else [
            [InlineKeyboardButton("🎁 Спецпредложения", callback_data="offers_menu")],
            [InlineKeyboardButton("🔙 Назад", callback_data="choose_card")]
        ]
        return text, buttons

    buttons = _search_result_buttons() if search_mode else [
        [InlineKeyboardButton("🔙 Назад", callback_data="choose_card")]
    ]
    return format_best_card_result(category, best_cards), buttons


def _search_result_buttons(include_offers: bool = False, suggestions=None):
    buttons = []
    for idx, category in enumerate(suggestions or []):
        buttons.append([InlineKeyboardButton(f"👉 {category}", callback_data=f"search_suggest_{idx}")])
    buttons.append([InlineKeyboardButton("🔎 Новый поиск", callback_data="search_again")])
    buttons.append([InlineKeyboardButton("📋 Мои категории", callback_data="search_hints")])
    if include_offers:
        buttons.append([InlineKeyboardButton("🎁 Спецпредложения", callback_data="offers_menu")])
    buttons.append([InlineKeyboardButton("🔙 В меню", callback_data="go_menu")])
    return buttons

# Обработка случая «Нет нужной категории»
async def handle_no_such_category(query: CallbackQuery, context: ContextTypes.DEFAULT_TYPE):
    await query.message.edit_text(
        "Значит, на ваших картах сейчас нет нужной категории.\n"
        "Вы можете:\n"
        "• Добавить новую карту (с нужной категорией)\n"
        "• Или оформить выгодную карту в разделе «🔥 Оформить выгодную карту»",
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🔙 Назад к категориям", callback_data="choose_card"),
                InlineKeyboardButton("🔥 Оформить выгодную карту", callback_data="open_best_cards")
            ]
        ])
    )

