import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from config import BACKUP_DIR, BACKUP_KEEP_DAYS, DB_PATH

logger = logging.getLogger(__name__)


def backup_database():
    source = Path(DB_PATH)
    if not source.exists():
        logger.warning("Бэкап БД пропущен: файл %s не найден", source)
        return None

    backup_dir = Path(BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = backup_dir / f"{source.stem}_{timestamp}{source.suffix}"
    shutil.copy2(source, target)
    cleanup_old_backups(backup_dir)
    logger.info("Создан бэкап БД: %s", target)
    return target


def cleanup_old_backups(backup_dir=None):
    backup_dir = Path(backup_dir or BACKUP_DIR)
    if not backup_dir.exists():
        return 0

    cutoff = datetime.now() - timedelta(days=BACKUP_KEEP_DAYS)
    deleted = 0
    for path in backup_dir.glob("*.sqlite3"):
        if datetime.fromtimestamp(path.stat().st_mtime) < cutoff:
            path.unlink()
            deleted += 1

    if deleted:
        logger.info("Удалено старых бэкапов: %s", deleted)
    return deleted
