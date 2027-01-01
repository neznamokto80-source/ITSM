"""База данных ITSM (itsm.db): создание схемы, проверка, копия перед сменой."""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from db.connection import Database, connect, file_state
from itsm.bootstrap import resource_path
from itsm.version import APP_VERSION
from utils.errors import DatabaseError

logger = logging.getLogger(__name__)

#: Версия схемы ITSM.
SCHEMA_VERSION = 1

REQUIRED_TABLES = (
    "app_users", "user_recovery_codes", "password_history", "login_attempts",
    "auth_events", "app_sessions", "web_sessions", "audit_log", "attachments",
    "departments", "locations", "assignment_groups", "assignment_group_members",
    "sla_rules", "ticket_counters", "tickets_data", "ticket_devices_data",
    "ticket_activities", "service_catalog_items", "people", "devices",
    "workplaces", "itsm_user_stats", "itsm_device_stats", "itsm_group_stats",
    "itsm_period_stats", "schema_version",
)

REQUIRED_VIEWS = ("tickets", "ticket_devices", "users", "users_data", "devices_data")


def schema_sql() -> str:
    path = resource_path("itsm", "schema.sql")
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DatabaseError(f"Не найден файл схемы ITSM {path}: {exc}") from exc


def _table_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return bool(row)


def _ensure_columns(conn) -> None:
    """Дописывает колонки, которые появились после первых версий схемы."""
    extra = {
        "tickets_data": {
            "requester_fio": "TEXT",
            "requester_login": "TEXT",
        },
        "ticket_devices_data": {
            "device_title": "TEXT",
        },
    }
    for table, columns in extra.items():
        if not _table_exists(conn, table):
            continue
        existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, decl in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def verify_schema(conn) -> list[str]:
    objects = {
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
        ).fetchall()
    }
    missing = [name for name in REQUIRED_TABLES if name not in objects]
    missing += [name for name in REQUIRED_VIEWS if name not in objects]
    return missing


def backup_file(path: Path) -> Path | None:
    """Копия файла БД в backup/ рядом (через sqlite backup API)."""
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        return None
    folder = path.parent / "backup"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = folder / f"{path.stem}_{stamp}.db"
    suffix = 1
    while dest.exists():
        dest = folder / f"{path.stem}_{stamp}_{suffix}.db"
        suffix += 1
    source = sqlite3.connect(str(path))
    target = sqlite3.connect(str(dest))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    logger.info("Копия базы ITSM: %s", dest)
    return dest


def ensure_database(path: Path) -> bool:
    """Создаёт схему ITSM в новом файле. Возвращает True, если файл создан."""
    path = Path(path)
    state = file_state(path)
    if state == "corrupt":
        raise DatabaseError(f"Файл {path} не является базой SQLite.")
    if state == "unreadable":
        raise DatabaseError(f"Нет доступа к файлу БД {path}.")
    created = state in ("missing", "empty")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DatabaseError(f"Не удалось создать каталог для БД: {exc}") from exc
    if created:
        conn = sqlite3.connect(str(path))
        try:
            conn.executescript(schema_sql())
            conn.execute(
                "INSERT INTO schema_version(version, app_version) VALUES (?,?)",
                (SCHEMA_VERSION, APP_VERSION),
            )
            conn.commit()
        except sqlite3.Error as exc:
            conn.close()
            try:
                path.unlink()
            except OSError:
                pass
            raise DatabaseError(f"Ошибка при создании схемы ITSM: {exc}") from exc
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        logger.info("База ITSM создана: %s", path)
        return True

    conn = sqlite3.connect(str(path))
    try:
        _ensure_columns(conn)
        missing = verify_schema(conn)
        if missing:
            raise DatabaseError(
                "В базе ITSM отсутствуют объекты: " + ", ".join(missing)
            )
        conn.commit()
        row = conn.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()
        if not row or row[0] is None:
            conn.execute(
                "INSERT INTO schema_version(version, app_version) VALUES (?,?)",
                (SCHEMA_VERSION, APP_VERSION),
            )
            conn.commit()
    finally:
        conn.close()
    return False


def open_database(path: Path, timeout: float = 10.0, retries: int = 3,
                  journal_mode: str = "WAL", busy_timeout_ms: int = 10_000,
                  serialize_writes: bool = False) -> Database:
    """Открывает базу ITSM через обёртку ядра (повторы, транзакции)."""
    return Database(
        path, timeout=timeout, journal_mode=journal_mode,
        busy_timeout_ms=busy_timeout_ms, retries=retries,
        serialize_writes=serialize_writes,
    )
