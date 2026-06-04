import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

_TEMP_DIR = tempfile.TemporaryDirectory()
_DB_PATH = str(Path(_TEMP_DIR.name) / "test.sqlite3")

os.environ["BOT_TOKEN"] = "123456789:AAaaBBbbCCccDDddEEeeFFffGGggHHhhII"
os.environ["DEBIT_CARDS_CHAT_ID"] = "-1001"
os.environ["CREDIT_CARDS_CHAT_ID"] = "-1002"
os.environ["ADMIN_POSTS_CHAT_ID"] = "-1003"
os.environ["ADMIN_CHAT_ID"] = "-1004"
os.environ["DB_PATH"] = _DB_PATH
os.environ["PAYMENT_DETAILS"] = "Test Bank=0000"
os.environ["SYNONYMS_FILE"] = str(Path(_TEMP_DIR.name) / "synonyms.json")

from services import db
from services import category_import as category_import_service
from services.dates import next_reset_date
from services.formatting import md
from services.scheduler import get_reminder_reset_date
from services.synonyms import find_main_category, suggest_categories
from services.category_import import CashbackCategory, extract_cashback_categories_from_image, merge_categories, parse_cashback_text
from services.category_planner import (
    CardProfile,
    ImageInput,
    RecognizedCardOffer,
    RecognizedCategory,
    build_screenshot_plan,
    _build_mimo_payload,
    build_category_plan,
    parse_ai_response,
    plan_to_updates,
    score_category,
)


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        path = Path(_DB_PATH)
        if path.exists():
            path.unlink()
        db.create_tables()

    def tearDown(self):
        path = Path(_DB_PATH)
        if path.exists():
            path.unlink()


class SubscriptionTests(DatabaseTestCase):
    def test_new_user_gets_trial_status(self):
        db.add_user(1, "alice")

        self.assertEqual(db.check_subscription(1), "trial")

    def test_expired_trial_is_inactive(self):
        db.add_user(1, "alice")
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE users SET trial_end_date=?, paid_until=NULL WHERE user_id=?",
                ((datetime.now() - timedelta(days=1)).isoformat(), 1),
            )
            conn.commit()
        finally:
            conn.close()

        self.assertEqual(db.check_subscription(1), "inactive")

    def test_paid_subscription_wins_over_expired_trial(self):
        db.add_user(1, "alice")
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE users SET trial_end_date=?, paid_until=?, subscription_status='active' WHERE user_id=?",
                (
                    (datetime.now() - timedelta(days=1)).isoformat(),
                    (datetime.now() + timedelta(days=10)).isoformat(),
                    1,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        self.assertEqual(db.check_subscription(1), "active")

    def test_checking_payment_status_is_preserved(self):
        db.add_user(1, "alice")
        conn = db.connect()
        try:
            conn.execute("UPDATE users SET subscription_status='checking_payment' WHERE user_id=?", (1,))
            conn.commit()
        finally:
            conn.close()

        self.assertEqual(db.check_subscription(1), "checking_payment")

    def test_update_subscription_extends_existing_paid_until(self):
        db.add_user(1, "alice")
        old_paid_until = datetime.now() + timedelta(days=5)
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE users SET paid_until=?, subscription_status='active' WHERE user_id=?",
                (old_paid_until.isoformat(), 1),
            )
            conn.commit()
        finally:
            conn.close()

        db.update_subscription(1, days=30)

        paid_until, _, _ = _get_user_dates(1)
        self.assertGreater(paid_until, old_paid_until + timedelta(days=29))
        self.assertEqual(db.check_subscription(1), "active")


class NotificationDateTests(unittest.TestCase):
    def test_month_end_reset_uses_last_existing_day(self):
        result = get_reminder_reset_date(31, 3, date(2026, 2, 25))

        self.assertEqual(result, date(2026, 2, 28))

    def test_previous_month_reminder_for_first_day_reset(self):
        result = get_reminder_reset_date(1, 1, date(2026, 1, 31))

        self.assertEqual(result, date(2026, 2, 1))

    def test_same_day_reminder(self):
        result = get_reminder_reset_date(15, 0, date(2026, 5, 15))

        self.assertEqual(result, date(2026, 5, 15))

    def test_non_reminder_day_returns_none(self):
        result = get_reminder_reset_date(15, 3, date(2026, 5, 11))

        self.assertIsNone(result)

    def test_next_reset_date_moves_to_next_month_after_reset_day(self):
        self.assertEqual(next_reset_date(15, date(2026, 5, 16)), date(2026, 6, 15))


class FormattingTests(unittest.TestCase):
    def test_markdown_escape_handles_user_text(self):
        self.assertEqual(md("Bank_[Gold]*`"), "Bank\\_\\[Gold]\\*\\`")


class MenuTests(unittest.TestCase):
    def test_main_menu_has_single_search_entry(self):
        from services.ui import MAIN_MENU

        labels = [label for row in MAIN_MENU for label in row]

        self.assertIn("🏠 Личный кабинет", labels)
        self.assertIn("📌 Выбрать карту для оплаты", labels)
        self.assertIn("🧠 Выбрать выгодные категории", labels)
        self.assertNotIn("🔎 Найти категорию", labels)
        self.assertIn("ℹ️ Помощь и поддержка", labels)

    def test_sections_can_remove_reply_keyboard(self):
        from telegram import ReplyKeyboardRemove
        from services.ui import remove_menu_keyboard

        self.assertIsInstance(remove_menu_keyboard(), ReplyKeyboardRemove)

    def test_flow_control_buttons_are_not_menu_search(self):
        from handlers.start import FLOW_CONTROL_LABELS, MAIN_MENU_LABELS

        self.assertIn("✅ Завершить", FLOW_CONTROL_LABELS)
        self.assertIn("➕ Добавить ещё категорию", FLOW_CONTROL_LABELS)
        self.assertNotIn("✅ Завершить", MAIN_MENU_LABELS)


class AdminPermissionTests(unittest.TestCase):
    def test_admin_commands_include_common_admin_chat(self):
        from config import ADMIN_CHAT_ID, ADMIN_POSTS_CHAT_ID, SUPPORT_CHAT_ID
        from services.admin import admin_command_chat_ids

        allowed = admin_command_chat_ids(SUPPORT_CHAT_ID)

        self.assertIn(ADMIN_CHAT_ID, allowed)
        self.assertIn(SUPPORT_CHAT_ID, allowed)
        self.assertNotIn(ADMIN_POSTS_CHAT_ID, allowed)

    def test_admin_panel_has_core_sections(self):
        from handlers.admin import _admin_panel_keyboard

        keyboard = _admin_panel_keyboard().inline_keyboard
        labels = [button.text for row in keyboard for button in row]
        callbacks = [button.callback_data for row in keyboard for button in row]

        self.assertIn("Статус", labels)
        self.assertIn("Оплаты", labels)
        self.assertIn("Поддержка", labels)
        self.assertIn("Карты", labels)
        self.assertIn("admin_panel_payments", callbacks)

    def test_admin_post_draft_preview_marks_safe_state(self):
        from handlers.admin_posts import _format_draft_preview

        preview = _format_draft_preview("Новость для пользователей", photo_id=None, user_count=8)

        self.assertIn("Черновик рассылки готов", preview)
        self.assertIn("Всего пользователей: 8", preview)
        self.assertIn("Пользователям пока ничего не отправлено", preview)


class SynonymTests(unittest.TestCase):
    def setUp(self):
        path = Path(os.environ["SYNONYMS_FILE"])
        if path.exists():
            path.unlink()

    def test_fuzzy_category_search_handles_typos(self):
        self.assertEqual(find_main_category("азсс"), "АЗС")
        self.assertEqual(find_main_category("аптекаа"), "Аптеки")
        self.assertEqual(find_main_category("магнти"), "Супермаркеты")

    def test_mojibake_synonym_file_is_restored(self):
        path = Path(os.environ["SYNONYMS_FILE"])
        path.write_text(json.dumps({"РђР—РЎ": ["РђР—РЎ"]}, ensure_ascii=False), encoding="utf-8")

        self.assertEqual(find_main_category("азс"), "АЗС")

    def test_search_suggestions_use_existing_user_categories(self):
        candidates = ["Супермаркеты", "Аптеки", "АЗС"]

        self.assertEqual(suggest_categories("магнти", candidates)[0], "Супермаркеты")
        self.assertEqual(suggest_categories("аптекаа", candidates)[0], "Аптеки")


class CategoryImportTests(unittest.TestCase):
    def test_parse_cashback_text_extracts_categories_and_percentages(self):
        items = parse_cashback_text("АЗС 5%\nАптеки — 3,5%\nЛимит 1000 ₽")

        self.assertEqual(
            [(item.category, item.percent) for item in items],
            [("АЗС", 5.0), ("Аптеки", 3.5)],
        )

    def test_parse_cashback_text_handles_percent_before_category(self):
        items = parse_cashback_text("до 5% АЗС")

        self.assertEqual([(item.category, item.percent) for item in items], [("АЗС", 5.0)])

    def test_parse_cashback_text_handles_percent_on_next_line(self):
        items = parse_cashback_text("АЗС\n5%\nАптеки\n3%")

        self.assertEqual(
            [(item.category, item.percent) for item in items],
            [("АЗС", 5.0), ("Аптеки", 3.0)],
        )

    def test_extract_cashback_image_uses_ai_provider(self):
        with patch.object(category_import_service, "OCR_PROVIDER", "ai"), patch(
            "services.category_planner.recognize_categories_with_ai"
        ) as recognize:
            recognize.return_value = [
                RecognizedCardOffer(
                    screenshot_index=1,
                    bank="",
                    card_name="",
                    selection_limit=3,
                    categories=(
                        RecognizedCategory("Все покупки", 1),
                        RecognizedCategory("Автоуслуги", 5),
                    ),
                    confidence=0.9,
                )
            ]

            items = extract_cashback_categories_from_image(b"image-bytes", "image/jpeg")

        self.assertEqual(
            [(item.category, item.percent) for item in items],
            [("Все покупки", 1.0), ("Автоуслуги", 5.0)],
        )
        recognize.assert_called_once()

    def test_auto_services_are_not_normalized_to_auto_goods(self):
        self.assertEqual(find_main_category("Автоуслуги"), "Автоуслуги")
        self.assertEqual(find_main_category("автосервис"), "Автоуслуги")
        self.assertEqual(find_main_category("Автозапчасти"), "Автотовары")

    def test_merge_categories_skips_duplicates(self):
        merged, added, skipped = merge_categories(
            [("АЗС", 5.0)],
            [CashbackCategory("АЗС", 7.0), CashbackCategory("Аптеки", 3.0)],
        )

        self.assertEqual(merged, [("АЗС", 5.0), ("Аптеки", 3.0)])
        self.assertEqual(added, [CashbackCategory("Аптеки", 3.0)])
        self.assertEqual(skipped, [CashbackCategory("АЗС", 7.0)])


class CategoryPlannerTests(unittest.TestCase):
    def test_mimo_payload_uses_xiaomi_model_and_image_content(self):
        payload = _build_mimo_payload(
            [ImageInput(b"fake-image", "image/png")],
            [CardProfile(10, "Т-Банк", "Black", 1)],
        )

        self.assertEqual(payload["model"], "qwen/qwen3.5-plus-20260420")
        self.assertEqual(payload["max_tokens"], 4096)
        content = payload["messages"][1]["content"]
        self.assertEqual(content[0]["type"], "text")
        self.assertEqual(content[2]["type"], "image_url")
        self.assertTrue(content[2]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertNotIn("id=10", content[0]["text"])

    def test_parse_ai_response_extracts_structured_categories(self):
        items = parse_ai_response(
            """
            ```json
            {"items":[{"screenshot_index":1,"bank":"Т-Банк","card":"Black","selection_limit":3,
            "categories":[{"category":"азс","percent":"5%"},{"category":"аптека","percent":"3,5"}],
            "confidence":0.9,"warnings":["низкое качество"]}]}
            ```
            """
        )

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].bank, "Т-Банк")
        self.assertEqual(items[0].card_name, "Black")
        self.assertEqual(items[0].selection_limit, 3)
        self.assertEqual(
            [(item.category, item.percent) for item in items[0].categories],
            [("АЗС", 5.0), ("Аптеки", 3.5)],
        )

    def test_universal_score_prefers_core_category_when_percent_is_equal(self):
        self.assertGreater(score_category("АЗС", 5), score_category("Цветы", 5))

    def test_build_category_plan_matches_card_and_picks_best_categories(self):
        cards = [CardProfile(10, "Т-Банк", "Black", 1)]
        recognized = [
            RecognizedCardOffer(
                screenshot_index=1,
                bank="Т-Банк",
                card_name="Black",
                selection_limit=2,
                categories=(
                    RecognizedCategory("Цветы", 5),
                    RecognizedCategory("АЗС", 5),
                    RecognizedCategory("Аптеки", 3),
                ),
                confidence=0.95,
            )
        ]

        plan = build_category_plan(recognized, cards)

        self.assertEqual(len(plan.recommendations), 1)
        recommendation = plan.recommendations[0]
        self.assertEqual(recommendation.card_id, 10)
        self.assertEqual(
            [(item.category, item.percent) for item in recommendation.categories],
            [("АЗС", 5), ("Цветы", 5)],
        )
        self.assertEqual(plan_to_updates(plan), {10: [("АЗС", 5), ("Цветы", 5)]})

    def test_build_category_plan_keeps_unknown_screenshot_unmatched(self):
        cards = [CardProfile(10, "Т-Банк", "Black", 1)]
        recognized = [
            RecognizedCardOffer(
                screenshot_index=1,
                bank="Неизвестный банк",
                card_name="Премиум",
                selection_limit=3,
                categories=(RecognizedCategory("АЗС", 5),),
                confidence=0.9,
            )
        ]

        plan = build_category_plan(recognized, cards)

        self.assertEqual(plan.recommendations, ())
        self.assertEqual(len(plan.unmatched), 1)

    def test_build_screenshot_plan_keeps_recommendations_per_screenshot(self):
        recognized = [
            RecognizedCardOffer(
                screenshot_index=1,
                bank="",
                card_name="",
                selection_limit=2,
                categories=(
                    RecognizedCategory("Цветы", 5),
                    RecognizedCategory("АЗС", 5),
                    RecognizedCategory("Аптеки", 3),
                ),
                confidence=0.8,
            ),
            RecognizedCardOffer(
                screenshot_index=2,
                bank="",
                card_name="",
                selection_limit=1,
                categories=(RecognizedCategory("Такси", 7),),
                confidence=0.7,
            ),
        ]

        plan = build_screenshot_plan(recognized)

        self.assertEqual(len(plan.recommendations), 2)
        self.assertEqual(plan.recommendations[0].screenshot_index, 1)
        self.assertEqual(
            [(item.category, item.percent) for item in plan.recommendations[0].categories],
            [("АЗС", 5), ("Цветы", 5)],
        )
        self.assertEqual(plan.recommendations[1].categories[0].category, "Такси")

    def test_build_screenshot_plan_avoids_duplicate_categories_globally(self):
        recognized = [
            RecognizedCardOffer(
                screenshot_index=1,
                bank="",
                card_name="",
                selection_limit=2,
                categories=(RecognizedCategory("Такси", 5), RecognizedCategory("Продукты", 4)),
                confidence=0.9,
            ),
            RecognizedCardOffer(
                screenshot_index=2,
                bank="",
                card_name="",
                selection_limit=2,
                categories=(RecognizedCategory("Такси", 3), RecognizedCategory("Аптеки", 4)),
                confidence=0.9,
            ),
        ]

        plan = build_screenshot_plan(recognized)

        first = [item.category for item in plan.recommendations[0].categories]
        second = [item.category for item in plan.recommendations[1].categories]
        self.assertIn("Такси", first)
        self.assertNotIn("Такси", second)
        self.assertIn("Аптеки", second)

    def test_build_screenshot_plan_skips_existing_active_category_when_not_better(self):
        recognized = [
            RecognizedCardOffer(
                screenshot_index=1,
                bank="",
                card_name="",
                selection_limit=2,
                categories=(RecognizedCategory("Такси", 3), RecognizedCategory("Аптеки", 4)),
                confidence=0.9,
            ),
        ]
        cards = [CardProfile(10, "Bank", "Card", 1, active_categories=(("Такси", 5),))]

        plan = build_screenshot_plan(recognized, cards)

        picked = [item.category for item in plan.recommendations[0].categories]
        self.assertNotIn("Такси", picked)
        self.assertIn("Аптеки", picked)


class DatabaseIntegrityTests(DatabaseTestCase):
    def test_foreign_keys_are_enabled(self):
        conn = db.connect()
        try:
            enabled = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        finally:
            conn.close()

        self.assertEqual(enabled, 1)

    def test_deleting_card_removes_categories_and_notifications(self):
        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Card", 31)
        card_id = db.get_last_card_id(1)
        db.add_category(card_id, "Супермаркеты", 5)
        db.set_notification(1, card_id, 3)

        db.delete_card(card_id)

        self.assertEqual(db.get_card_categories(card_id), [])
        self.assertEqual(db.get_notifications(1), [])

    def test_notification_requires_card_owner_and_ignores_duplicates(self):
        db.add_user(1, "alice")
        db.add_user(2, "bob")
        db.add_card(1, "Bank", "Card", 15)
        card_id = db.get_last_card_id(1)

        self.assertTrue(db.set_notification(1, card_id, 3))
        self.assertFalse(db.set_notification(1, card_id, 3))
        self.assertFalse(db.set_notification(2, card_id, 3))
        self.assertEqual(len(db.get_notifications(1)), 1)
        self.assertEqual(db.get_notifications(2), [])

    def test_notification_delete_can_be_limited_to_owner(self):
        db.add_user(1, "alice")
        db.add_user(2, "bob")
        db.add_card(1, "Bank", "Card", 15)
        card_id = db.get_last_card_id(1)
        db.set_notification(1, card_id, 3)
        notif_id = db.get_notifications(1)[0][0]

        self.assertFalse(db.remove_notification(notif_id, user_id=2))
        self.assertTrue(db.notification_belongs_to_user(1, notif_id))
        self.assertTrue(db.remove_notification(notif_id, user_id=1))
        self.assertFalse(db.notification_belongs_to_user(1, notif_id))

    def test_user_data_can_be_deleted(self):
        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Card", 15)
        card_id = db.get_last_card_id(1)
        db.add_category(card_id, "АЗС", 5)
        db.set_notification(1, card_id, 1)

        self.assertTrue(db.delete_user_data(1))
        self.assertEqual(db.get_user_cards(1), [])
        self.assertEqual(db.get_notifications(1), [])

    def test_replace_card_categories_many_is_transactional_and_owner_limited(self):
        db.add_user(1, "alice")
        db.add_user(2, "bob")
        db.add_card(1, "Bank", "Card", 15)
        own_card_id = db.get_last_card_id(1)
        db.add_card(2, "Other", "Card", 15)
        other_card_id = db.get_last_card_id(2)
        db.add_category(own_card_id, "Старое", 1)

        updated = db.replace_card_categories_many(1, {own_card_id: [("АЗС", 5), ("Аптеки", 3)]})

        self.assertEqual(updated, 1)
        self.assertEqual(db.get_card_categories(own_card_id), [("АЗС", 5.0), ("Аптеки", 3.0)])
        with self.assertRaises(ValueError):
            db.replace_card_categories_many(
                1,
                {
                    own_card_id: [("Супермаркеты", 4)],
                    other_card_id: [("АЗС", 10)],
                },
            )
        self.assertEqual(db.get_card_categories(own_card_id), [("АЗС", 5.0), ("Аптеки", 3.0)])

    def test_expire_due_card_categories_clears_only_old_period_categories(self):
        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Old", 2)
        old_card_id = db.get_last_card_id(1)
        db.add_category(old_card_id, "Такси", 5)
        db.add_card(1, "Bank", "Fresh", 2)
        fresh_card_id = db.get_last_card_id(1)
        db.add_category(fresh_card_id, "Аптеки", 4)

        conn = db.connect()
        try:
            conn.execute(
                "UPDATE cards SET categories_updated_at=? WHERE card_id=?",
                ("2026-06-01T12:00:00", old_card_id),
            )
            conn.execute(
                "UPDATE cards SET categories_updated_at=? WHERE card_id=?",
                ("2026-06-02T08:00:00", fresh_card_id),
            )
            conn.commit()
        finally:
            conn.close()

        expired = db.expire_due_card_categories(date(2026, 6, 2))

        self.assertEqual(expired, 1)
        self.assertEqual(db.get_card_categories(old_card_id), [])
        self.assertEqual(db.get_card_categories(fresh_card_id), [("Аптеки", 4.0)])


class SearchFlowTests(DatabaseTestCase):
    def test_search_result_buttons_can_return_to_search(self):
        from handlers.choose_card import build_category_result

        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Card", 15)
        card_id = db.get_last_card_id(1)
        db.add_category(card_id, "АЗС", 5)

        _, search_buttons = build_category_result(1, "АЗС", search_mode=True)
        _, category_buttons = build_category_result(1, "АЗС", search_mode=False)

        self.assertEqual(search_buttons[0][0].callback_data, "search_again")
        self.assertEqual(category_buttons[0][0].callback_data, "choose_card")

    def test_search_result_can_show_category_suggestions(self):
        from handlers.choose_card import build_category_result

        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Card", 15)
        card_id = db.get_last_card_id(1)
        db.add_category(card_id, "Аптеки", 5)

        text, buttons = build_category_result(1, "Аптекаа", search_mode=True, suggestions=["Аптеки"])

        self.assertIn("Возможно", text)
        self.assertEqual(buttons[0][0].callback_data, "search_suggest_0")


class DashboardTests(DatabaseTestCase):
    def test_dashboard_summarizes_user_state(self):
        from handlers.dashboard import build_dashboard

        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Gold", 15)
        card_id = db.get_last_card_id(1)
        db.add_category(card_id, "АЗС", 5)
        db.set_notification(1, card_id, 3)

        text, keyboard = build_dashboard(1)
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

        self.assertIn("Личный кабинет", text)
        self.assertIn("Карт: 1", text)
        self.assertIn("АЗС: 5%", text)
        self.assertIn("dashboard_search", callbacks)
        self.assertIn("dashboard_notifications", callbacks)
        self.assertIn("dashboard_audit", callbacks)
        self.assertIn("dashboard_history", callbacks)
        self.assertIn("dashboard_templates", callbacks)
        self.assertIn("dashboard_add_card", callbacks)
        self.assertIn("dashboard_update_cashback", callbacks)
        self.assertIn("go_menu", callbacks)

    def test_settings_audit_reports_missing_notifications(self):
        from handlers.dashboard import build_settings_audit

        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Gold", 15)
        card_id = db.get_last_card_id(1)
        db.add_category(card_id, "АЗС", 5)

        text = build_settings_audit(1)

        self.assertIn("Аудит настроек", text)
        self.assertIn("Включены напоминания", text)
        self.assertIn("Настройте напоминания", text)


class PaymentRequestTests(DatabaseTestCase):
    def test_payment_request_survives_outside_bot_data(self):
        db.add_user(1, "alice")

        request_id = db.create_payment_request(1, months=12, price=1430)
        payment_request = db.get_open_payment_request(1)

        self.assertEqual(payment_request[0], request_id)
        self.assertEqual(payment_request[2], 12)
        self.assertEqual(payment_request[3], 1430)
        self.assertEqual(payment_request[4], "pending")

    def test_new_payment_request_cancels_previous_open_request(self):
        db.add_user(1, "alice")

        first_id = db.create_payment_request(1, months=1, price=149)
        second_id = db.create_payment_request(1, months=6, price=759)

        self.assertEqual(db.get_payment_request(first_id)[4], "cancelled")
        self.assertEqual(db.get_open_payment_request(1)[0], second_id)

    def test_payment_request_can_move_to_checking_and_approved(self):
        db.add_user(1, "alice")
        request_id = db.create_payment_request(1, months=3, price=399)

        self.assertTrue(db.mark_payment_request_checking(request_id, "photo-file-id"))
        self.assertEqual(db.get_payment_request(request_id)[4], "checking")
        self.assertTrue(db.set_payment_request_status(request_id, "approved"))
        self.assertEqual(db.get_payment_request(request_id)[4], "approved")

    def test_payment_requests_can_be_listed_by_status(self):
        db.add_user(1, "alice")
        db.add_user(2, "bob")
        first_id = db.create_payment_request(1, months=1, price=149)
        second_id = db.create_payment_request(2, months=3, price=399)
        db.set_payment_request_status(first_id, "approved")

        checking_ids = [row[0] for row in db.get_payment_requests(status="pending")]

        self.assertEqual(checking_ids, [second_id])


class ProductFeatureTests(DatabaseTestCase):
    def test_user_history_stores_recent_events(self):
        db.add_user(1, "alice")

        db.add_user_event(1, "card_added", "Bank / Card")

        self.assertEqual(db.get_user_events(1)[0][0], "card_added")
        self.assertEqual(db.get_user_events(1)[0][1], "Bank / Card")

    def test_search_analytics_counts_queries_and_misses(self):
        db.add_user(1, "alice")

        db.log_search_event(1, "азс", "АЗС", True)
        db.log_search_event(1, "азс", "АЗС", False)

        stats = db.get_search_analytics()

        self.assertEqual(stats["top_queries"][0][0], "азс")
        self.assertEqual(stats["top_queries"][0][1], 2)
        self.assertEqual(stats["top_queries"][0][2], 1)

    def test_promo_code_extends_subscription_once(self):
        db.add_user(1, "alice")
        self.assertTrue(db.create_promo_code("START", days=7, max_uses=1))

        ok, _, days = db.redeem_promo_code(1, "start")
        second_ok, second_message, _ = db.redeem_promo_code(1, "start")

        self.assertTrue(ok)
        self.assertEqual(days, 7)
        self.assertEqual(db.check_subscription(1), "active")
        self.assertFalse(second_ok)
        self.assertIn("уже активировали", second_message)

    def test_referral_records_bonus_for_inviter(self):
        db.add_user(1, "alice")
        db.add_user(2, "bob")

        self.assertTrue(db.record_referral(1, 2, bonus_days=3))
        self.assertFalse(db.record_referral(1, 2, bonus_days=3))

        stats = db.get_referral_stats(1)
        self.assertEqual(stats["count"], 1)
        self.assertEqual(db.check_subscription(1), "active")

    def test_broadcast_segments_filter_users(self):
        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Card", date.today().day)
        db.add_user(2, "bob")
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE users SET trial_end_date=?, paid_until=NULL WHERE user_id=?",
                ((datetime.now() - timedelta(days=1)).isoformat(), 2),
            )
            conn.commit()
        finally:
            conn.close()

        self.assertIn(1, db.get_users_for_broadcast("active"))
        self.assertEqual(db.get_users_for_broadcast("inactive"), [2])
        self.assertEqual(db.get_users_for_broadcast("no_cards"), [2])
        self.assertIn(1, db.get_users_for_broadcast("soon_reset"))

    def test_card_templates_are_seeded(self):
        templates = db.get_card_templates()
        names = {(bank, card) for _, bank, card, _, _, _ in templates}

        self.assertIn(("Т-Банк", "Black"), names)
        self.assertGreaterEqual(len(templates), 4)
        self.assertIsNotNone(db.get_card_template(templates[0][0]))


class SupportRequestTests(DatabaseTestCase):
    def test_support_request_lifecycle(self):
        db.add_user(1, "alice")

        request_id = db.create_support_request(
            1,
            username="alice",
            full_name="Alice",
            message_text="Нужна помощь",
            photo_file_id=None,
        )

        self.assertEqual(db.get_support_request(request_id)[6], "open")
        self.assertTrue(db.set_support_admin_message_id(request_id, 123))
        self.assertEqual(db.get_support_request_by_admin_message(123)[0], request_id)
        self.assertTrue(db.set_support_request_status(request_id, "answered"))
        self.assertEqual(db.get_support_requests(status="answered")[0][0], request_id)
        self.assertTrue(db.set_support_request_status(request_id, "closed"))
        self.assertEqual(db.get_support_request(request_id)[6], "closed")

    def test_admin_stats_include_support_and_payments(self):
        db.add_user(1, "alice")
        db.add_card(1, "Bank", "Card", 15)
        db.create_payment_request(1, months=1, price=149)
        db.create_support_request(1, "alice", "Alice", "help")

        stats = db.get_admin_stats()

        self.assertEqual(stats["users"], 1)
        self.assertEqual(stats["cards"], 1)
        self.assertEqual(stats["open_payments"], 1)
        self.assertEqual(stats["open_support"], 1)


class OfferTests(DatabaseTestCase):
    def test_add_list_and_delete_offer(self):
        offer_id = db.add_offer(
            "Bank",
            "Card",
            "АЗС",
            10,
            "2026-12-31",
            "Повышенный кэшбэк",
            "https://example.com",
        )

        offers = db.get_offers(category="АЗС")

        self.assertEqual(offers[0][0], offer_id)
        self.assertEqual(db.get_offer_categories(), ["АЗС"])
        self.assertTrue(db.delete_offer(offer_id))
        self.assertEqual(db.get_offers(category="АЗС"), [])


def _get_user_dates(user_id):
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT paid_until, trial_end_date, subscription_status FROM users WHERE user_id=?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()

    paid_until, trial_end, status = row
    return (
        datetime.fromisoformat(paid_until) if paid_until else None,
        datetime.fromisoformat(trial_end) if trial_end else None,
        status,
    )


def tearDownModule():
    _TEMP_DIR.cleanup()
