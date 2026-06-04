import logging
import warnings
from telegram import Update
from telegram.ext import (
    Application, CommandHandler,
    MessageHandler, filters, CallbackQueryHandler, ContextTypes
)

warnings.filterwarnings("ignore", message="If 'per_message=False'.*")

from handlers.best_cards import handle_debit_post, handle_credit_post, cmd_delete_card
from config import TOKEN, LOGGING_LEVEL, LOG_FILE, ADMIN_POSTS_CHAT_ID, SUPPORT_CHAT_ID, ADMIN_CHAT_ID
from handlers import (
    start, subscription, card_create, card_edit, active_cards,
    choose_card, notifications, update_cashback,
    about, admin_posts, upcoming, offers, account, admin, dashboard,
    history, promos, reminders, templates, category_planner
)
from services.db import create_tables
from handlers.admin_posts import handle_admin_post
from handlers.admin_posts import cmd_delete_post, cmd_list_posts
from handlers import best_cards
from config import DEBIT_CARDS_CHAT_ID, CREDIT_CARDS_CHAT_ID



# 1) Подключаем наш планировщик
from services.scheduler import start_scheduler

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=LOGGING_LEVEL,
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8")
    ]
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    exc_info = (
        (type(context.error), context.error, context.error.__traceback__)
        if context.error
        else None
    )
    logger.error("Ошибка при обработке update", exc_info=exc_info)
    if update and update.effective_message:
        await update.effective_message.reply_text("Произошла ошибка. Попробуйте позже.")

def main():
    # 2) Создаём таблицы в БД
    create_tables()

    # 3) Запускаем планировщик APScheduler
    start_scheduler()

    # 4) Создаём приложение
    application = Application.builder().token(TOKEN).build()

    # 5) Команды
    application.add_handler(card_edit.edit_card_handler)
    application.add_handler(CommandHandler("start", start.handle_start))
    application.add_handler(CommandHandler("menu", start.handle_start))
    application.add_handler(CommandHandler("help", start.handle_help))
    application.add_handler(CommandHandler("cancel", start.handle_cancel))
    application.add_handler(CommandHandler("subscribe", subscription.handle_subscription))
    application.add_handler(CommandHandler("active_cards", active_cards.handle_active_cards))
    application.add_handler(CommandHandler("choose_card", choose_card.handle_choose_card_command))
    application.add_handler(CommandHandler("find", choose_card.handle_find_command))
    application.add_handler(CommandHandler("upcoming", upcoming.handle_upcoming))
    application.add_handler(CommandHandler("offers", offers.handle_offers))
    application.add_handler(CommandHandler("notifications", notifications.handle_notifications))
    application.add_handler(CommandHandler("dashboard", dashboard.handle_dashboard))
    application.add_handler(CommandHandler("history", history.handle_history))
    application.add_handler(CommandHandler("templates", templates.handle_templates))
    application.add_handler(CommandHandler("promo", promos.handle_promo))
    application.add_handler(CommandHandler("ref", promos.handle_referral))
    application.add_handler(CommandHandler("about", about.handle_about))
    application.add_handler(CommandHandler("reply", about.cmd_support_reply))
    application.add_handler(CommandHandler("support", about.cmd_list_support))
    application.add_handler(CommandHandler("closesupport", about.cmd_close_support))
    application.add_handler(CommandHandler("admin", admin.cmd_admin_panel))
    application.add_handler(CommandHandler("chatid", admin.cmd_chat_id))
    application.add_handler(CommandHandler("adminhelp", admin.cmd_admin_help))
    application.add_handler(CommandHandler("status", admin.cmd_status))
    application.add_handler(CommandHandler("health", admin.cmd_health))
    application.add_handler(CommandHandler("searchstats", admin.cmd_search_stats))
    application.add_handler(CommandHandler("delete_me", account.cmd_delete_me))
    application.add_handler(CommandHandler("payments", subscription.cmd_list_payments))
    application.add_handler(CommandHandler("addpromo", promos.cmd_add_promo))
    application.add_handler(CommandHandler("promos", promos.cmd_promos))
    application.add_handler(CommandHandler("addtemplate", templates.cmd_add_template))
    application.add_handler(CommandHandler("addoffer", offers.cmd_add_offer))
    application.add_handler(CommandHandler("offerlist", offers.cmd_list_offers))
    application.add_handler(CommandHandler("deloffer", offers.cmd_delete_offer))
    application.add_handler(CommandHandler("delpost", cmd_delete_post))
    application.add_handler(CommandHandler("posts", cmd_list_posts))

    application.add_handler(
        MessageHandler(
            (filters.Chat(SUPPORT_CHAT_ID) | filters.Chat(ADMIN_CHAT_ID)) & filters.TEXT & filters.Regex(r"^/reply(?:@\w+)?\s+"),
            about.handle_admin_support_command_text
        ),
        group=-1
    )

    application.add_handler(
        MessageHandler(
            filters.Chat(SUPPORT_CHAT_ID) & filters.REPLY & filters.TEXT & ~filters.COMMAND,
            about.handle_admin_support_reply
        ),
        group=-1
    )

    application.add_handler(
        MessageHandler(filters.PHOTO, about.handle_support_attachment),
        group=-1
    )

    application.add_handler(
        MessageHandler(
            filters.Chat(ADMIN_POSTS_CHAT_ID) & ~filters.COMMAND,
            handle_admin_post
        ),
        group=0
    )

    application.add_handler(
        MessageHandler(
            filters.Chat(DEBIT_CARDS_CHAT_ID) & ~filters.COMMAND,
            handle_debit_post
        ),
        group=0
    )

    # Обработка сообщений в чате для кредитных карт
    application.add_handler(
        MessageHandler(
            filters.Chat(CREDIT_CARDS_CHAT_ID) & ~filters.COMMAND,
            handle_credit_post
        ),
        group=0
    )

    # Команда удаления поста (общая)
    application.add_handler(CommandHandler("delcard", cmd_delete_card))
    application.add_handler(CommandHandler("cards", best_cards.cmd_list_cards))
    # 6) CallbackQueryHandler (инлайн-кнопки)
    application.add_handler(
        CallbackQueryHandler(start.handle_callback, pattern="^go_menu$")
    )
    application.add_handler(
        CallbackQueryHandler(
            admin.handle_callback,
            pattern=r"^admin_panel(_(status|payments|support|posts|offers|cards|search|promos|templates|health|help))?$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            dashboard.handle_callback,
            pattern=r"^dashboard(_(search|cards|upcoming|notifications|subscription|history|templates|audit))?$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            subscription.handle_callback,
            pattern="^(subscribe_pay|subscribe_duration_.*|confirm_payment|approve_payment_\\d+|reject_payment_\\d+|reject_reason_\\d+_.+|subscription|cancel_payment|sub_menu)$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            active_cards.handle_callback,
            pattern=r"^(view_card_\d+|confirm_delete_\d+|delete_card_\d+|active_cards|go_menu)$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            choose_card.handle_callback,
            pattern="^(choose_card|search_again|search_hints|search_suggest_.*|choose_category_.*|confirm_card_.*|no_such_category|open_best_cards|go_menu)$"

        )
    )
    application.add_handler(
        CallbackQueryHandler(
            upcoming.handle_callback,
            pattern="^upcoming$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            offers.handle_callback,
            pattern=r"^(offers_menu|offers_all|offer_category_\d+|admin_offer_delete_\d+)$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            notifications.handle_callback,
            pattern="^(notifications|view_notifications|set_notif_\\d+|confirm_notif_\\d+_\\d+|confirm_delete_notif_\\d+|delete_notif_\\d+)$"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            about.handle_callback,
            pattern="^(about|about_search|about_cards|about_features|about_add_card|about_notifications|about_special_offers|about_subscription|support_start|support_cancel|support_close_\\d+)$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            account.handle_callback,
            pattern="^(delete_me_confirm|delete_me_cancel)$"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            best_cards.handle_callback,
            pattern="^(best_debit|best_credit|show_more_cards|back_to_best_types)$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            admin_posts.handle_callback,
            pattern=r"^(admin_post_send_\d+(?:_[a-z_]+)?|admin_post_draft_cancel_\d+|admin_post_confirm_delete_\d+|admin_post_delete_\d+|admin_post_cancel)$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            reminders.handle_callback,
            pattern=r"^reminder_(done|later)_\d+$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            templates.handle_callback,
            pattern=r"^template_add_\d+$"
        )
    )
    application.add_handler(
        CallbackQueryHandler(
            best_cards.handle_admin_callback,
            pattern=r"^(admin_card_confirm_delete_(debit|credit)_\d+|admin_card_delete_(debit|credit)_\d+|admin_card_cancel)$"
        )
    )

    # (A) ConversationHandler для «Новая карта» (group=0)
    application.add_handler(card_create.add_card_handler, group=0)

    # (B) ConversationHandler для «🧠 Подобрать категории месяца» (group=1)
    application.add_handler(category_planner.category_planner_handler, group=1)

    # (C) ConversationHandler для «♻️ Обновить карту» (group=1)
    application.add_handler(update_cashback.update_cashback_handler, group=1)

    # (D) Общий обработчик меню (ReplyKeyboard) — group=2
    application.add_handler(
        MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, start.handle_menu_buttons),
        group=2
    )

    # 7) Обработчик фото (чек оплаты)
    from handlers.subscription import handle_payment_photo
    application.add_handler(MessageHandler(filters.PHOTO, handle_payment_photo))

    # 8) Обработчик ошибок
    application.add_error_handler(error_handler)

    logger.info("Бот запущен и ожидает сообщений...")
    application.run_polling()



if __name__ == "__main__":
    main()
