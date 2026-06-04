import calendar
import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional
from config import DB_PATH, TRIAL_PERIOD_DAYS

def connect():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def create_tables():
    conn = connect()
    cur = conn.cursor()
    # Таблица users
    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        subscription_status TEXT DEFAULT 'inactive',
        trial_end_date TEXT,
        paid_until TEXT,
        username TEXT
    )
    """)



    # Таблица cards
    cur.execute("""
    CREATE TABLE IF NOT EXISTS cards (
        card_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        bank_name TEXT,
        card_name TEXT,
        day_of_month INTEGER,
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )
    """)

    # Таблица categories
    cur.execute("""
    CREATE TABLE IF NOT EXISTS categories (
        category_id INTEGER PRIMARY KEY AUTOINCREMENT,
        card_id INTEGER,
        category_name TEXT,
        percent FLOAT,
        FOREIGN KEY (card_id) REFERENCES cards(card_id) ON DELETE CASCADE
    )
    """)

    # Таблица notifications
    cur.execute("""
    CREATE TABLE IF NOT EXISTS notifications (
        notif_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        card_id INTEGER,
        days_before INTEGER,
        FOREIGN KEY(user_id) REFERENCES users(user_id),
        FOREIGN KEY(card_id) REFERENCES cards(card_id) ON DELETE CASCADE
    )
    """)

    # Таблица offers
    cur.execute("""
    CREATE TABLE IF NOT EXISTS offers (
        offer_id INTEGER PRIMARY KEY AUTOINCREMENT,
        bank_name TEXT,
        card_name TEXT,
        category TEXT,
        percent FLOAT,
        valid_until TEXT,
        description TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS admin_posts (
    post_id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT,
    photo_id TEXT,
    created_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS admin_posts_sends (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER,
    user_id INTEGER,
    msg_id INTEGER
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS best_cards_posts (
        post_id INTEGER PRIMARY KEY AUTOINCREMENT,
        card_type TEXT,
        text TEXT,
        photo_id TEXT,
        created_at TEXT
    )
    """)

    cur.execute("PRAGMA table_info(best_cards_posts)")
    columns = {row[1] for row in cur.fetchall()}
    if "local_id" not in columns:
        cur.execute("ALTER TABLE best_cards_posts ADD COLUMN local_id INTEGER")

    _apply_migrations(cur)

    conn.commit()
    conn.close()


def _apply_migrations(cur):
    cur.execute("""
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at TEXT NOT NULL
    )
    """)

    migrations = [
        (1, _migration_payment_requests),
        (2, _migration_unique_notifications),
        (3, _migration_offer_details),
        (4, _migration_support_requests),
        (5, _migration_product_features),
        (6, _migration_refresh_card_templates),
        (7, _migration_card_categories_updated_at),
    ]

    for version, migration in migrations:
        cur.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,))
        if cur.fetchone():
            continue

        migration(cur)
        cur.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, datetime.now().isoformat())
        )


def _migration_payment_requests(cur):
    cur.execute("""
    CREATE TABLE IF NOT EXISTS payment_requests (
        request_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        months INTEGER NOT NULL,
        price INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        receipt_file_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )
    """)
    cur.execute("""
    CREATE INDEX IF NOT EXISTS idx_payment_requests_user_status
    ON payment_requests(user_id, status)
    """)
    cur.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS idx_payment_requests_one_open
    ON payment_requests(user_id)
    WHERE status IN ('pending', 'checking')
    """)


def _migration_unique_notifications(cur):
    cur.execute("""
    DELETE FROM notifications
    WHERE notif_id NOT IN (
        SELECT MIN(notif_id)
        FROM notifications
        GROUP BY user_id, card_id, days_before
    )
    """)
    cur.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_unique
    ON notifications(user_id, card_id, days_before)
    """)


def _migration_card_categories_updated_at(cur):
    cur.execute("PRAGMA table_info(cards)")
    columns = {row[1] for row in cur.fetchall()}
    if "categories_updated_at" not in columns:
        cur.execute("ALTER TABLE cards ADD COLUMN categories_updated_at TEXT")

    now = datetime.now().isoformat()
    cur.execute(
        """
        UPDATE cards
        SET categories_updated_at=?
        WHERE categories_updated_at IS NULL
          AND EXISTS (SELECT 1 FROM categories WHERE categories.card_id = cards.card_id)
        """,
        (now,),
    )


def _migration_offer_details(cur):
    cur.execute("PRAGMA table_info(offers)")
    columns = {row[1] for row in cur.fetchall()}
    if "link" not in columns:
        cur.execute("ALTER TABLE offers ADD COLUMN link TEXT")
    if "created_at" not in columns:
        cur.execute("ALTER TABLE offers ADD COLUMN created_at TEXT")
    cur.execute("""
    CREATE INDEX IF NOT EXISTS idx_offers_category_valid
    ON offers(category, valid_until)
    """)


def _migration_support_requests(cur):
    cur.execute("""
    CREATE TABLE IF NOT EXISTS support_requests (
        request_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT,
        full_name TEXT,
        message_text TEXT,
        photo_file_id TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        admin_message_id INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        closed_at TEXT,
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )
    """)
    cur.execute("""
    CREATE INDEX IF NOT EXISTS idx_support_requests_status
    ON support_requests(status, request_id)
    """)


def _migration_product_features(cur):
    cur.execute("""
    CREATE TABLE IF NOT EXISTS user_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        event_type TEXT NOT NULL,
        details TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )
    """)
    cur.execute("""
    CREATE INDEX IF NOT EXISTS idx_user_events_user_created
    ON user_events(user_id, created_at)
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS search_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        query_text TEXT,
        normalized_category TEXT,
        found INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )
    """)
    cur.execute("""
    CREATE INDEX IF NOT EXISTS idx_search_events_created
    ON search_events(created_at)
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS promo_codes (
        code TEXT PRIMARY KEY,
        days INTEGER NOT NULL,
        max_uses INTEGER,
        used_count INTEGER NOT NULL DEFAULT 0,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS promo_redemptions (
        redemption_id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        user_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(code, user_id),
        FOREIGN KEY(code) REFERENCES promo_codes(code) ON DELETE CASCADE,
        FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS referrals (
        referred_user_id INTEGER PRIMARY KEY,
        inviter_user_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(referred_user_id) REFERENCES users(user_id) ON DELETE CASCADE,
        FOREIGN KEY(inviter_user_id) REFERENCES users(user_id) ON DELETE CASCADE
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS card_templates (
        template_id INTEGER PRIMARY KEY AUTOINCREMENT,
        bank_name TEXT NOT NULL,
        card_name TEXT NOT NULL,
        day_of_month INTEGER,
        categories_text TEXT,
        created_at TEXT NOT NULL
    )
    """)
    _seed_card_templates(cur)


def _seed_card_templates(cur):
    now = datetime.now().isoformat()
    templates = [
        ("Т-Банк", "Black", 1, "Супермаркеты 1%\nАЗС 3%\nАптеки 3%"),
        ("Альфа-Банк", "Альфа-Карта", 1, "Супермаркеты 5%\nАЗС 5%\nАптеки 5%"),
        ("Сбер", "СберКарта", 1, "Супермаркеты 1%\nКафе 3%\nТранспорт 5%"),
        ("ВТБ", "Карта для жизни", 1, "Супермаркеты 2%\nАЗС 3%\nМаркетплейсы 5%"),
    ]
    existing = {
        (bank, card)
        for bank, card in cur.execute("SELECT bank_name, card_name FROM card_templates").fetchall()
    }
    rows = [
        (bank, card, day, categories, now)
        for bank, card, day, categories in templates
        if (bank, card) not in existing
    ]
    if rows:
        cur.executemany(
            """
            INSERT INTO card_templates (bank_name, card_name, day_of_month, categories_text, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            rows
        )


def _migration_refresh_card_templates(cur):
    broken_names = ("Рў-Р‘Р°РЅРє", "РђР»СЊС„Р°-Р‘Р°РЅРє", "РЎР±РµСЂ", "Р’РўР‘")
    cur.execute(
        f"DELETE FROM card_templates WHERE bank_name IN ({','.join('?' for _ in broken_names)})",
        broken_names
    )
    _seed_card_templates(cur)


def add_user(user_id, username=None):
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    if row is None:
        # создаём запись
        now = datetime.now()
        trial_end = now + timedelta(days=TRIAL_PERIOD_DAYS)
        cur.execute("""
            INSERT INTO users (user_id, subscription_status, trial_end_date, paid_until, username)
            VALUES (?, ?, ?, ?, ?)
        """, (user_id, "trial", trial_end.isoformat(), None, username))
        conn.commit()
    conn.close()


def user_exists(user_id: int) -> bool:
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM users WHERE user_id=?", (user_id,))
    exists = cur.fetchone() is not None
    conn.close()
    return exists


def _parse_datetime(value):
    if not value:
        return None
    return datetime.fromisoformat(value)


def check_subscription(user_id):
    """
    Возвращает один из статусов доступа:
    active, trial, inactive или checking_payment.
    """
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT subscription_status, trial_end_date, paid_until FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()

    if not row:
        return "inactive"
    status, trial_str, paid_str = row
    if status == "checking_payment":
        return status

    now = datetime.now()
    trial_dt = _parse_datetime(trial_str)
    paid_dt = _parse_datetime(paid_str)

    if paid_dt and now <= paid_dt:
        return "active"
    if trial_dt and now <= trial_dt:
        return "trial"
    return "inactive"


def get_user_subscription_info(user_id):
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT subscription_status, trial_end_date, paid_until FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None, None, None

    status, trial_str, paid_str = row
    trial_dt = _parse_datetime(trial_str)
    paid_dt = _parse_datetime(paid_str)
    return status, trial_dt, paid_dt


def update_subscription(user_id, days=30):
    """Продлеваем подписку user_id на days дней, если paid_until уже есть и ещё не истекла — прибавим к ней."""
    conn = connect()
    cur = conn.cursor()

    now = datetime.now()
    cur.execute("SELECT paid_until FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return
    paid_str = row[0]

    if paid_str:
        old_paid = datetime.fromisoformat(paid_str)
        if old_paid > now:
            new_paid = old_paid + timedelta(days=days)
        else:
            new_paid = now + timedelta(days=days)
    else:
        new_paid = now + timedelta(days=days)

    cur.execute("""
        UPDATE users
        SET paid_until=?, subscription_status='active'
        WHERE user_id=?
    """, (new_paid.isoformat(), user_id))
    conn.commit()
    conn.close()


def add_user_event(user_id: int, event_type: str, details: str = ""):
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO user_events (user_id, event_type, details, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (user_id, event_type, details, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()


def get_user_events(user_id: int, limit: int = 20):
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT event_type, details, created_at
        FROM user_events
        WHERE user_id=?
        ORDER BY event_id DESC
        LIMIT ?
        """,
        (user_id, limit)
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def log_search_event(user_id: int, query_text: str, normalized_category: str, found: bool):
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO search_events (user_id, query_text, normalized_category, found, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, query_text, normalized_category, 1 if found else 0, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()


def get_search_analytics(limit: int = 10):
    conn = connect()
    cur = conn.cursor()
    top_queries = cur.execute(
        """
        SELECT COALESCE(NULLIF(lower(trim(query_text)), ''), normalized_category) AS query_key,
               COUNT(*) AS total,
               SUM(CASE WHEN found=0 THEN 1 ELSE 0 END) AS misses
        FROM search_events
        GROUP BY query_key
        ORDER BY total DESC, misses DESC
        LIMIT ?
        """,
        (limit,)
    ).fetchall()
    top_misses = cur.execute(
        """
        SELECT COALESCE(NULLIF(lower(trim(query_text)), ''), normalized_category) AS query_key,
               COUNT(*) AS total
        FROM search_events
        WHERE found=0
        GROUP BY query_key
        ORDER BY total DESC
        LIMIT ?
        """,
        (limit,)
    ).fetchall()
    conn.close()
    return {"top_queries": top_queries, "top_misses": top_misses}


BROADCAST_SEGMENT_LABELS = {
    "all": "всем пользователям",
    "active": "пользователям с доступом",
    "inactive": "пользователям без доступа",
    "no_cards": "пользователям без карт",
    "soon_reset": "пользователям со скорым сбросом",
}


def broadcast_segment_label(segment: str) -> str:
    return BROADCAST_SEGMENT_LABELS.get(segment, BROADCAST_SEGMENT_LABELS["all"])


def get_broadcast_segments():
    return list(BROADCAST_SEGMENT_LABELS.items())


def get_users_for_broadcast(segment: str = "all"):
    segment = (segment or "all").strip().lower()
    conn = connect()
    cur = conn.cursor()
    now = datetime.now().isoformat()

    if segment == "active":
        rows = cur.execute(
            """
            SELECT user_id
            FROM users
            WHERE subscription_status!='checking_payment'
              AND (
                  (paid_until IS NOT NULL AND paid_until >= ?)
                  OR (trial_end_date IS NOT NULL AND trial_end_date >= ?)
              )
            ORDER BY user_id
            """,
            (now, now)
        ).fetchall()
    elif segment == "inactive":
        rows = cur.execute(
            """
            SELECT user_id
            FROM users
            WHERE subscription_status='checking_payment'
               OR NOT (
                (paid_until IS NOT NULL AND paid_until >= ?)
                OR (trial_end_date IS NOT NULL AND trial_end_date >= ?)
               )
            ORDER BY user_id
            """,
            (now, now)
        ).fetchall()
    elif segment == "no_cards":
        rows = cur.execute(
            """
            SELECT u.user_id
            FROM users u
            LEFT JOIN cards c ON c.user_id = u.user_id
            WHERE c.card_id IS NULL
            ORDER BY u.user_id
            """
        ).fetchall()
    elif segment == "soon_reset":
        users = set()
        today = date.today()
        rows_with_cards = cur.execute(
            "SELECT user_id, day_of_month FROM cards"
        ).fetchall()
        for user_id, day_of_month in rows_with_cards:
            reset_at = _next_reset_for_day(day_of_month, today)
            days_left = (reset_at - today).days
            if 0 <= days_left <= 3:
                users.add(user_id)
        rows = [(user_id,) for user_id in sorted(users)]
    else:
        rows = cur.execute("SELECT user_id FROM users ORDER BY user_id").fetchall()

    conn.close()
    return [row[0] for row in rows]


def _next_reset_for_day(day_of_month: int, today: date) -> date:
    current = _reset_for_month(day_of_month, today.year, today.month)
    if current >= today:
        return current
    if today.month == 12:
        return _reset_for_month(day_of_month, today.year + 1, 1)
    return _reset_for_month(day_of_month, today.year, today.month + 1)


def _reset_for_month(day_of_month: int, year: int, month: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(int(day_of_month), last_day))


def create_promo_code(code: str, days: int, max_uses: Optional[int] = None) -> bool:
    normalized = _normalize_promo_code(code)
    if not normalized or days <= 0:
        return False

    limit = None if max_uses is None or max_uses <= 0 else max_uses
    conn = connect()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO promo_codes (code, days, max_uses, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (normalized, days, limit, datetime.now().isoformat())
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()


def get_promo_codes(limit: int = 20):
    conn = connect()
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT code, days, max_uses, used_count, is_active, created_at
        FROM promo_codes
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (limit,)
    ).fetchall()
    conn.close()
    return rows


def redeem_promo_code(user_id: int, code: str):
    normalized = _normalize_promo_code(code)
    if not normalized:
        return False, "Введите промокод после команды /promo.", 0

    conn = connect()
    cur = conn.cursor()
    try:
        promo = cur.execute(
            "SELECT days, max_uses, used_count, is_active FROM promo_codes WHERE code=?",
            (normalized,)
        ).fetchone()
        if not promo:
            return False, "Такого промокода нет или он уже не действует.", 0

        days, max_uses, used_count, is_active = promo
        if not is_active:
            return False, "Этот промокод уже отключён.", 0
        already_used = cur.execute(
            "SELECT 1 FROM promo_redemptions WHERE code=? AND user_id=?",
            (normalized, user_id)
        ).fetchone()
        if already_used:
            return False, "Вы уже активировали этот промокод.", 0
        if max_uses is not None and used_count >= max_uses:
            return False, "Лимит активаций по этому промокоду уже закончился.", 0

        cur.execute(
            """
            INSERT INTO promo_redemptions (code, user_id, created_at)
            VALUES (?, ?, ?)
            """,
            (normalized, user_id, datetime.now().isoformat())
        )

        cur.execute(
            "UPDATE promo_codes SET used_count=used_count+1 WHERE code=?",
            (normalized,)
        )
        conn.commit()
    finally:
        conn.close()

    update_subscription(user_id, days)
    add_user_event(user_id, "promo", f"Промокод {normalized}: +{days} дней")
    return True, f"Промокод активирован. Подписка продлена на {days} дней.", days


def _normalize_promo_code(code: str) -> str:
    return "".join((code or "").strip().upper().split())


def record_referral(inviter_user_id: int, referred_user_id: int, bonus_days: int = 7) -> bool:
    if not inviter_user_id or inviter_user_id == referred_user_id:
        return False

    conn = connect()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO referrals (referred_user_id, inviter_user_id, created_at)
            VALUES (?, ?, ?)
            """,
            (referred_user_id, inviter_user_id, datetime.now().isoformat())
        )
        conn.commit()
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

    update_subscription(inviter_user_id, bonus_days)
    add_user_event(inviter_user_id, "referral_bonus", f"Бонус за приглашение: +{bonus_days} дней")
    add_user_event(referred_user_id, "referral_join", f"Регистрация по приглашению {inviter_user_id}")
    return True


def get_referral_stats(user_id: int):
    conn = connect()
    cur = conn.cursor()
    count = cur.execute(
        "SELECT COUNT(*) FROM referrals WHERE inviter_user_id=?",
        (user_id,)
    ).fetchone()[0]
    latest = cur.execute(
        """
        SELECT referred_user_id, created_at
        FROM referrals
        WHERE inviter_user_id=?
        ORDER BY created_at DESC
        LIMIT 5
        """,
        (user_id,)
    ).fetchall()
    conn.close()
    return {"count": count, "latest": latest}


def get_card_templates(limit: int = 20):
    conn = connect()
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT template_id, bank_name, card_name, day_of_month, categories_text, created_at
        FROM card_templates
        ORDER BY bank_name, card_name
        LIMIT ?
        """,
        (limit,)
    ).fetchall()
    conn.close()
    return rows


def get_card_template(template_id: int):
    conn = connect()
    cur = conn.cursor()
    row = cur.execute(
        """
        SELECT template_id, bank_name, card_name, day_of_month, categories_text, created_at
        FROM card_templates
        WHERE template_id=?
        """,
        (template_id,)
    ).fetchone()
    conn.close()
    return row


def add_card_template(bank_name: str, card_name: str, day_of_month: int, categories_text: str) -> int:
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO card_templates (bank_name, card_name, day_of_month, categories_text, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (bank_name.strip(), card_name.strip(), int(day_of_month), categories_text.strip(), datetime.now().isoformat())
    )
    template_id = cur.lastrowid
    conn.commit()
    conn.close()
    return template_id


def create_payment_request(user_id: int, months: int, price: int) -> int:
    conn = connect()
    cur = conn.cursor()
    now = datetime.now().isoformat()
    try:
        cur.execute(
            """
            UPDATE payment_requests
            SET status='cancelled', updated_at=?
            WHERE user_id=? AND status IN ('pending', 'checking')
            """,
            (now, user_id)
        )
        cur.execute(
            """
            INSERT INTO payment_requests (user_id, months, price, status, created_at, updated_at)
            VALUES (?, ?, ?, 'pending', ?, ?)
            """,
            (user_id, months, price, now, now)
        )
        request_id = cur.lastrowid
        conn.commit()
        return request_id
    finally:
        conn.close()


def get_payment_request(request_id: int):
    conn = connect()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT request_id, user_id, months, price, status, receipt_file_id, created_at, updated_at
            FROM payment_requests
            WHERE request_id=?
            """,
            (request_id,)
        )
        return cur.fetchone()
    finally:
        conn.close()


def get_open_payment_request(user_id: int):
    conn = connect()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT request_id, user_id, months, price, status, receipt_file_id, created_at, updated_at
            FROM payment_requests
            WHERE user_id=? AND status IN ('pending', 'checking')
            ORDER BY request_id DESC
            LIMIT 1
            """,
            (user_id,)
        )
        return cur.fetchone()
    finally:
        conn.close()


def mark_payment_request_checking(request_id: int, receipt_file_id: str):
    conn = connect()
    cur = conn.cursor()
    now = datetime.now().isoformat()
    try:
        cur.execute(
            """
            UPDATE payment_requests
            SET status='checking', receipt_file_id=?, updated_at=?
            WHERE request_id=? AND status IN ('pending', 'checking')
            """,
            (receipt_file_id, now, request_id)
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def set_payment_request_status(request_id: int, status: str):
    conn = connect()
    cur = conn.cursor()
    try:
        cur.execute(
            "UPDATE payment_requests SET status=?, updated_at=? WHERE request_id=?",
            (status, datetime.now().isoformat(), request_id)
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def get_payment_requests(status: str = None, limit: int = 20):
    conn = connect()
    cur = conn.cursor()
    try:
        if status:
            cur.execute(
                """
                SELECT request_id, user_id, months, price, status, receipt_file_id, created_at, updated_at
                FROM payment_requests
                WHERE status=?
                ORDER BY request_id DESC
                LIMIT ?
                """,
                (status, limit)
            )
        else:
            cur.execute(
                """
                SELECT request_id, user_id, months, price, status, receipt_file_id, created_at, updated_at
                FROM payment_requests
                ORDER BY request_id DESC
                LIMIT ?
                """,
                (limit,)
            )
        return cur.fetchall()
    finally:
        conn.close()


def create_support_request(user_id: int, username: str, full_name: str, message_text: str = "", photo_file_id: str = None) -> int:
    conn = connect()
    cur = conn.cursor()
    now = datetime.now().isoformat()
    cur.execute(
        """
        INSERT INTO support_requests
            (user_id, username, full_name, message_text, photo_file_id, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 'open', ?, ?)
        """,
        (user_id, username, full_name, message_text, photo_file_id, now, now)
    )
    request_id = cur.lastrowid
    conn.commit()
    conn.close()
    return request_id


def set_support_admin_message_id(request_id: int, admin_message_id: int) -> bool:
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        "UPDATE support_requests SET admin_message_id=?, updated_at=? WHERE request_id=?",
        (admin_message_id, datetime.now().isoformat(), request_id)
    )
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok


def get_support_request(request_id: int):
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT request_id, user_id, username, full_name, message_text, photo_file_id,
               status, admin_message_id, created_at, updated_at, closed_at
        FROM support_requests
        WHERE request_id=?
        """,
        (request_id,)
    )
    row = cur.fetchone()
    conn.close()
    return row


def get_support_request_by_admin_message(admin_message_id: int):
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT request_id, user_id, username, full_name, message_text, photo_file_id,
               status, admin_message_id, created_at, updated_at, closed_at
        FROM support_requests
        WHERE admin_message_id=?
        """,
        (admin_message_id,)
    )
    row = cur.fetchone()
    conn.close()
    return row


def get_support_requests(status: str = None, limit: int = 20):
    conn = connect()
    cur = conn.cursor()
    if status:
        cur.execute(
            """
            SELECT request_id, user_id, username, full_name, message_text, photo_file_id,
                   status, admin_message_id, created_at, updated_at, closed_at
            FROM support_requests
            WHERE status=?
            ORDER BY request_id DESC
            LIMIT ?
            """,
            (status, limit)
        )
    else:
        cur.execute(
            """
            SELECT request_id, user_id, username, full_name, message_text, photo_file_id,
                   status, admin_message_id, created_at, updated_at, closed_at
            FROM support_requests
            ORDER BY request_id DESC
            LIMIT ?
            """,
            (limit,)
        )
    rows = cur.fetchall()
    conn.close()
    return rows


def set_support_request_status(request_id: int, status: str) -> bool:
    conn = connect()
    cur = conn.cursor()
    closed_at = datetime.now().isoformat() if status == "closed" else None
    cur.execute(
        """
        UPDATE support_requests
        SET status=?, updated_at=?, closed_at=COALESCE(?, closed_at)
        WHERE request_id=?
        """,
        (status, datetime.now().isoformat(), closed_at, request_id)
    )
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok


def get_admin_stats():
    conn = connect()
    cur = conn.cursor()
    stats = {
        "users": cur.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "active_subscriptions": cur.execute("SELECT COUNT(*) FROM users WHERE subscription_status='active'").fetchone()[0],
        "trial_users": cur.execute("SELECT COUNT(*) FROM users WHERE subscription_status='trial'").fetchone()[0],
        "cards": cur.execute("SELECT COUNT(*) FROM cards").fetchone()[0],
        "notifications": cur.execute("SELECT COUNT(*) FROM notifications").fetchone()[0],
        "open_payments": cur.execute("SELECT COUNT(*) FROM payment_requests WHERE status IN ('pending', 'checking')").fetchone()[0],
        "open_support": cur.execute("SELECT COUNT(*) FROM support_requests WHERE status IN ('open', 'answered')").fetchone()[0],
        "offers": cur.execute("SELECT COUNT(*) FROM offers").fetchone()[0],
        "debit_posts": cur.execute("SELECT COUNT(*) FROM best_cards_posts WHERE card_type='debit'").fetchone()[0],
        "credit_posts": cur.execute("SELECT COUNT(*) FROM best_cards_posts WHERE card_type='credit'").fetchone()[0],
        "search_events": cur.execute("SELECT COUNT(*) FROM search_events").fetchone()[0],
        "promo_codes": cur.execute("SELECT COUNT(*) FROM promo_codes").fetchone()[0],
        "referrals": cur.execute("SELECT COUNT(*) FROM referrals").fetchone()[0],
        "card_templates": cur.execute("SELECT COUNT(*) FROM card_templates").fetchone()[0],
    }
    conn.close()
    return stats


def get_expiring_subscriptions(days_before: int):
    target_date = (datetime.now() + timedelta(days=days_before)).date().isoformat()
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT user_id, paid_until
        FROM users
        WHERE subscription_status='active'
          AND paid_until IS NOT NULL
          AND substr(paid_until, 1, 10)=?
        """,
        (target_date,)
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def delete_user_data(user_id: int) -> bool:
    conn = connect()
    cur = conn.cursor()
    cur.execute("DELETE FROM users WHERE user_id=?", (user_id,))
    ok = cur.rowcount > 0
    conn.commit()
    conn.close()
    return ok


# ------------------------
# Работа с cards
def add_card(user_id, bank_name, card_name, day_of_month):
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO cards (user_id, bank_name, card_name, day_of_month)
        VALUES (?, ?, ?, ?)
    """, (user_id, bank_name, card_name, day_of_month))
    conn.commit()
    conn.close()

def get_last_card_id(user_id):
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT card_id FROM cards
        WHERE user_id=?
        ORDER BY card_id DESC
        LIMIT 1
    """, (user_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        return row[0]
    return None

def get_user_cards(user_id):
    try:
        conn = connect()
        cur = conn.cursor()
        cur.execute("""
            SELECT card_id, bank_name, card_name, day_of_month 
            FROM cards 
            WHERE user_id=?
            ORDER BY card_id DESC
        """, (user_id,))
        return cur.fetchall()

    finally:
        if conn:
            conn.close()

def get_card_categories(card_id):
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT category_name, percent FROM categories WHERE card_id=?", (card_id,))
    rows = cur.fetchall()
    conn.close()
    return rows

def add_category(card_id, category_name, percent):
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO categories (card_id, category_name, percent)
        VALUES (?, ?, ?)
    """, (card_id, category_name, percent))
    cur.execute(
        "UPDATE cards SET categories_updated_at=? WHERE card_id=?",
        (datetime.now().isoformat(), card_id),
    )
    conn.commit()
    conn.close()

def delete_card(card_id):
    conn = connect()
    cur = conn.cursor()
    cur.execute("DELETE FROM cards WHERE card_id=?", (card_id,))
    conn.commit()
    conn.close()


def replace_card_categories_many(user_id: int, updates: dict[int, list[tuple[str, float]]]) -> int:
    """
    Replaces categories for several cards owned by user_id in one transaction.
    Returns the number of cards updated.
    """
    if not updates:
        return 0

    conn = connect()
    cur = conn.cursor()
    try:
        card_ids = list(updates.keys())
        placeholders = ",".join("?" for _ in card_ids)
        cur.execute(
            f"SELECT card_id FROM cards WHERE user_id=? AND card_id IN ({placeholders})",
            (user_id, *card_ids),
        )
        owned_ids = {row[0] for row in cur.fetchall()}
        missing = set(card_ids) - owned_ids
        if missing:
            raise ValueError("Нельзя обновить категории для чужой или удаленной карты.")

        for card_id, categories in updates.items():
            cur.execute("DELETE FROM categories WHERE card_id=?", (card_id,))
            rows = [
                (card_id, category_name, float(percent))
                for category_name, percent in categories
                if category_name
            ]
            if rows:
                cur.executemany(
                    """
                    INSERT INTO categories (card_id, category_name, percent)
                    VALUES (?, ?, ?)
                    """,
                    rows,
                )
            cur.execute(
                "UPDATE cards SET categories_updated_at=? WHERE card_id=?",
                (datetime.now().isoformat(), card_id),
            )

        conn.commit()
        return len(updates)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def expire_due_card_categories(today: Optional[date] = None) -> int:
    today = today or date.today()
    conn = connect()
    cur = conn.cursor()
    try:
        rows = cur.execute(
            """
            SELECT card_id, day_of_month, categories_updated_at
            FROM cards
            WHERE EXISTS (SELECT 1 FROM categories WHERE categories.card_id = cards.card_id)
            """
        ).fetchall()

        expired_card_ids = []
        for card_id, day_of_month, categories_updated_at in rows:
            reset_today = _reset_for_month(day_of_month, today.year, today.month) == today
            if reset_today and not _categories_are_current(day_of_month, categories_updated_at, today):
                expired_card_ids.append(card_id)

        for card_id in expired_card_ids:
            cur.execute("DELETE FROM categories WHERE card_id=?", (card_id,))
            cur.execute("UPDATE cards SET categories_updated_at=NULL WHERE card_id=?", (card_id,))

        conn.commit()
        return len(expired_card_ids)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def card_belongs_to_user(user_id: int, card_id: int) -> bool:
    conn = connect()
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM cards WHERE user_id=? AND card_id=?", (user_id, card_id))
        return cur.fetchone() is not None
    finally:
        conn.close()

# ------------------------
# Спецпредложения
def get_special_offers(bank=None, category=None):
    conn = connect()
    cur = conn.cursor()
    base = "SELECT bank_name, card_name, category, percent, valid_until, description FROM offers WHERE 1=1"
    params = []
    if bank:
        base += " AND bank_name=?"
        params.append(bank)
    if category:
        base += " AND category=?"
        params.append(category)

    cur.execute(base, tuple(params))
    rows = cur.fetchall()
    conn.close()
    return rows

def get_banks_with_offers():
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT bank_name FROM offers")
    rows = cur.fetchall()
    conn.close()
    return [r[0] for r in rows]

def get_categories_with_offers():
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT category FROM offers")
    rows = cur.fetchall()
    conn.close()
    return [r[0] for r in rows]


def add_offer(bank_name: str, card_name: str, category: str, percent: float, valid_until: str, description: str, link: str = "") -> int:
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO offers (bank_name, card_name, category, percent, valid_until, description, link, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (bank_name, card_name, category, percent, valid_until, description, link, datetime.now().isoformat()))
    offer_id = cur.lastrowid
    conn.commit()
    conn.close()
    return offer_id


def delete_offer(offer_id: int) -> bool:
    conn = connect()
    cur = conn.cursor()
    cur.execute("DELETE FROM offers WHERE offer_id=?", (offer_id,))
    deleted = cur.rowcount
    conn.commit()
    conn.close()
    return deleted > 0


def get_offers(category: str = None, bank: str = None, only_active: bool = True, limit: int = 20):
    conn = connect()
    cur = conn.cursor()
    query = """
        SELECT offer_id, bank_name, card_name, category, percent, valid_until, description, link
        FROM offers
        WHERE 1=1
    """
    params = []
    if category:
        query += " AND lower(category)=lower(?)"
        params.append(category)
    if bank:
        query += " AND lower(bank_name)=lower(?)"
        params.append(bank)
    if only_active:
        query += " AND (valid_until IS NULL OR valid_until='' OR valid_until >= ?)"
        params.append(datetime.now().date().isoformat())
    query += " ORDER BY valid_until ASC, offer_id DESC LIMIT ?"
    params.append(limit)
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    conn.close()
    return rows


def get_offer_categories():
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT category
        FROM offers
        WHERE category IS NOT NULL AND category != ''
          AND (valid_until IS NULL OR valid_until='' OR valid_until >= ?)
        ORDER BY category ASC
    """, (datetime.now().date().isoformat(),))
    rows = cur.fetchall()
    conn.close()
    return [row[0] for row in rows]

def clean_expired_offers():
    conn = connect()
    cur = conn.cursor()
    today = datetime.now().date()
    cur.execute("DELETE FROM offers WHERE valid_until < ?", (today.isoformat(),))
    conn.commit()
    conn.close()

def set_notification(user_id, card_id, days_before):
    conn = connect()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT 1 FROM cards WHERE user_id=? AND card_id=?", (user_id, card_id))
        if not cursor.fetchone():
            return False

        cursor.execute("""
            INSERT OR IGNORE INTO notifications (user_id, card_id, days_before)
            VALUES (?, ?, ?)
        """, (user_id, card_id, days_before))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()

def get_notifications(user_id):
    """
    Возвращает список кортежей (notif_id, card_name, days_before, bank_name).
    """
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT n.notif_id, c.card_name, n.days_before, c.bank_name
        FROM notifications n
        JOIN cards c ON n.card_id = c.card_id
        WHERE n.user_id = ?
    """, (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows


def notification_belongs_to_user(user_id: int, notif_id: int) -> bool:
    conn = connect()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT 1 FROM notifications WHERE user_id=? AND notif_id=?", (user_id, notif_id))
        return cursor.fetchone() is not None
    finally:
        conn.close()


def remove_notification(notif_id, user_id=None):
    conn = connect()
    cursor = conn.cursor()
    try:
        if user_id is None:
            cursor.execute("DELETE FROM notifications WHERE notif_id=?", (notif_id,))
        else:
            cursor.execute("DELETE FROM notifications WHERE notif_id=? AND user_id=?", (notif_id, user_id))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()

# services/db.py

def delete_category(card_id: int, category_name: str):
    """Удаляет конкретную категорию у карты"""
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        "DELETE FROM categories WHERE card_id=? AND category_name=?",
        (card_id, category_name)
    )
    conn.commit()
    conn.close()

def update_card(card_id: int, field: str, value: str):
    conn = connect()
    cur = conn.cursor()
    try:
        if field == "bank_name":
            cur.execute("UPDATE cards SET bank_name=? WHERE card_id=?", (value, card_id))
        elif field == "card_name":
            cur.execute("UPDATE cards SET card_name=? WHERE card_id=?", (value, card_id))
        elif field == "day_of_month":
            cur.execute("UPDATE cards SET day_of_month=? WHERE card_id=?", (value, card_id))
        conn.commit()
    finally:
        conn.close()

def get_card_details(card_id: int) -> dict:
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT bank_name, card_name, day_of_month, categories_updated_at
            FROM cards 
            WHERE card_id=?
        """, (card_id,))
        row = cur.fetchone()
        return {
            "bank": row[0],
            "name": row[1],
            "day": row[2],
            "categories_updated_at": row[3],
        }
    finally:
        conn.close()


def get_user_cards_with_categories(user_id: int):
    conn = connect()
    cur = conn.cursor()
    try:
        cards = cur.execute(
            """
            SELECT card_id, bank_name, card_name, day_of_month, categories_updated_at
            FROM cards
            WHERE user_id=?
            ORDER BY card_id DESC
            """,
            (user_id,),
        ).fetchall()

        result = []
        for card_id, bank_name, card_name, day_of_month, categories_updated_at in cards:
            categories = cur.execute(
                "SELECT category_name, percent FROM categories WHERE card_id=? ORDER BY category_id",
                (card_id,),
            ).fetchall()
            result.append(
                {
                    "card_id": card_id,
                    "bank": bank_name,
                    "card_name": card_name,
                    "day_of_month": day_of_month,
                    "categories_updated_at": categories_updated_at,
                    "categories_current": _categories_are_current(day_of_month, categories_updated_at),
                    "categories": categories,
                }
            )
        return result
    finally:
        conn.close()


def _categories_are_current(day_of_month: int, updated_at: Optional[str], today: Optional[date] = None) -> bool:
    if not updated_at:
        return False
    today = today or date.today()
    try:
        updated_date = datetime.fromisoformat(updated_at).date()
    except ValueError:
        return False

    current_reset = _reset_for_month(day_of_month, today.year, today.month)
    if current_reset <= today:
        last_reset = current_reset
    else:
        if today.month == 1:
            last_reset = _reset_for_month(day_of_month, today.year - 1, 12)
        else:
            last_reset = _reset_for_month(day_of_month, today.year, today.month - 1)
    return updated_date >= last_reset

def get_user_categories_with_ids(user_id):
    """
    Возвращает список категорий пользователя с их category_id.
    Результат: [(category_id, category_name)]
    """
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT c.category_id, c.category_name
        FROM categories c
        JOIN cards ca ON c.card_id = ca.card_id
        WHERE ca.user_id = ?
    """, (user_id,))
    rows = cur.fetchall()
    conn.close()
    return rows

# В services/db.py

def get_all_users():
    """
    Возвращает список всех user_id (целых).
    """
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM users")
    rows = cur.fetchall()
    conn.close()
    # rows будет списком кортежей [(11111,), (22222,)...]
    return [r[0] for r in rows]


def save_admin_post(text: str, photo_id: str = None) -> int:
    """
    Сохраняет пост и возвращает post_id.
    """
    conn = connect()
    cur = conn.cursor()

    created_at = datetime.now().isoformat()
    cur.execute("""
        INSERT INTO admin_posts (text, photo_id, created_at)
        VALUES (?, ?, ?)
    """, (text, photo_id, created_at))

    post_id = cur.lastrowid
    conn.commit()
    conn.close()
    return post_id


def add_post_send(post_id: int, user_id: int, msg_id: int):
    """
    Записывает, какому пользователю (user_id) с каким message_id
    был отправлен пост (post_id).
    """
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO admin_posts_sends (post_id, user_id, msg_id)
        VALUES (?, ?, ?)
    """, (post_id, user_id, msg_id))
    conn.commit()
    conn.close()


def get_post_sends(post_id: int):
    """
    Возвращает список [(user_id, msg_id), ...] для данного поста.
    """
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT user_id, msg_id
        FROM admin_posts_sends
        WHERE post_id=?
    """, (post_id,))
    rows = cur.fetchall()
    conn.close()
    return rows


def get_card_notifications(card_id: int):
    conn = connect()
    cur = conn.cursor()
    cur.execute(
        "SELECT days_before FROM notifications WHERE card_id=? ORDER BY days_before ASC",
        (card_id,)
    )
    rows = cur.fetchall()
    conn.close()
    return [row[0] for row in rows]


def get_admin_posts(limit: int = 10):
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT post_id, text, photo_id, created_at
        FROM admin_posts
        ORDER BY post_id DESC
        LIMIT ?
    """, (limit,))
    rows = cur.fetchall()
    conn.close()
    return rows

def delete_post_send_record(post_id: int):
    """
    Удаляет записи из admin_posts_sends по post_id
    (или можете делать 'DELETE FROM ...' в 2 этапа).
    """
    conn = connect()
    cur = conn.cursor()
    cur.execute("DELETE FROM admin_posts_sends WHERE post_id=?", (post_id,))
    conn.commit()
    conn.close()

def delete_admin_post(post_id: int):
    """
    Удаляет сам post_id из admin_posts (опционально).
    """
    conn = connect()
    cur = conn.cursor()
    cur.execute("DELETE FROM admin_posts WHERE post_id=?", (post_id,))
    conn.commit()
    conn.close()

def save_best_card_post(card_type: str, text: str, photo_id: str = None) -> int:
    conn = connect()
    cur = conn.cursor()

    # Находим текущее максимальное local_id для этого card_type
    cur.execute("""SELECT COALESCE(MAX(local_id),0) FROM best_cards_posts WHERE card_type=?""", (card_type,))
    row = cur.fetchone()
    next_local_id = row[0] + 1

    created_at = datetime.now().isoformat()
    cur.execute("""
        INSERT INTO best_cards_posts (card_type, text, photo_id, created_at, local_id)
        VALUES (?, ?, ?, ?, ?)
    """, (card_type, text, photo_id, created_at, next_local_id))

    conn.commit()
    conn.close()
    # Возвращаем именно локальный ID
    return next_local_id


def delete_best_card_post(local_id: int, card_type: str) -> bool:
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        DELETE FROM best_cards_posts
         WHERE card_type=? AND local_id=?
    """, (card_type, local_id))
    deleted = cur.rowcount
    conn.commit()
    conn.close()
    return (deleted > 0)


def get_all_best_cards(card_type: str):
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT post_id, text, photo_id
          FROM best_cards_posts
         WHERE card_type=?
         ORDER BY post_id ASC
    """, (card_type,))
    rows = cur.fetchall()
    conn.close()
    return rows


def get_best_cards_admin(card_type: str, limit: int = 20):
    conn = connect()
    cur = conn.cursor()
    cur.execute("""
        SELECT local_id, text, photo_id, created_at
        FROM best_cards_posts
        WHERE card_type=?
        ORDER BY post_id DESC
        LIMIT ?
    """, (card_type, limit))
    rows = cur.fetchall()
    conn.close()
    return rows


__all__ = [
    "connect",
    "create_tables",
    "add_user",
    "user_exists",
    "check_subscription",
    "get_user_subscription_info",
    "update_subscription",
    "add_user_event",
    "get_user_events",
    "log_search_event",
    "get_search_analytics",
    "get_users_for_broadcast",
    "broadcast_segment_label",
    "get_broadcast_segments",
    "create_promo_code",
    "get_promo_codes",
    "redeem_promo_code",
    "record_referral",
    "get_referral_stats",
    "get_card_templates",
    "get_card_template",
    "add_card_template",
    "create_payment_request",
    "get_payment_request",
    "get_open_payment_request",
    "mark_payment_request_checking",
    "set_payment_request_status",
    "get_payment_requests",
    "create_support_request",
    "set_support_admin_message_id",
    "get_support_request",
    "get_support_request_by_admin_message",
    "get_support_requests",
    "set_support_request_status",
    "get_admin_stats",
    "get_expiring_subscriptions",
    "delete_user_data",
    "add_card",
    "get_last_card_id",
    "get_user_cards",
    "get_user_cards_with_categories",
    "get_card_categories",
    "get_card_notifications",
    "add_category",
    "replace_card_categories_many",
    "expire_due_card_categories",
    "delete_card",
    "card_belongs_to_user",
    "get_special_offers",
    "get_banks_with_offers",
    "get_categories_with_offers",
    "add_offer",
    "delete_offer",
    "get_offers",
    "get_offer_categories",
    "clean_expired_offers",
    "set_notification",
    "get_notifications",
    "remove_notification",
    "notification_belongs_to_user",
    "delete_category",
    "update_card",
    "get_card_details",
    "get_user_categories_with_ids",
    "get_all_users",
    "save_admin_post",
    "add_post_send",
    "get_post_sends",
    "get_admin_posts",
    "delete_post_send_record",
    "delete_admin_post",
    "save_best_card_post",
    "delete_best_card_post",
    "get_all_best_cards",
    "get_best_cards_admin",
]
