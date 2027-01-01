"""Перенос данных ITSM из CMDB / старого itsm.db в новую базу ITSM.

Источники только читаются. Исходные файлы не изменяются: вызывающий код
передаёт пути к снимкам (копии файлов вместе с -wal и -shm).
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from itsm import db as itsm_db
from itsm.version import APP_VERSION

logger = logging.getLogger(__name__)

#: Таблицы заявок: переносятся как есть.
TICKET_TABLES = (
    "tickets_data",
    "ticket_devices_data",
    "ticket_activities",
    "service_catalog_items",
    "assignment_groups",
    "assignment_group_members",
    "sla_rules",
    "ticket_counters",
)

#: Справочные таблицы ядра, которые ITSM копирует к себе.
DIRECTORY_TABLES = (
    "departments", "locations",
    "user_equipment_data", "workplaces_data", "attr_workplace_code",
    "workplace_equipment_data", "workplace_users",
)

#: Таблицы пользователей: полные хеши и 2FA берём из CMDB.
USER_TABLES = ("app_users", "user_recovery_codes", "password_history")


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return bool(row)


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def _copy_table(src: sqlite3.Connection, dst: sqlite3.Connection, table: str,
                where: str = "", *, replace: bool = False) -> int:
    """Копирует общие колонки таблицы. Возвращает число строк в источнике."""
    if not _table_exists(src, table) or not _table_exists(dst, table):
        return 0
    src_cols = _columns(src, table)
    dst_cols = set(_columns(dst, table))
    common = [c for c in src_cols if c in dst_cols]
    if not common:
        return 0
    col_sql = ", ".join(common)
    marks = ", ".join("?" for _ in common)
    sql = f"SELECT {col_sql} FROM {table}"
    if where:
        sql += " WHERE " + where
    rows = src.execute(sql).fetchall()
    verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
    inserted = 0
    for row in rows:
        try:
            dst.execute(
                f"{verb} INTO {table} ({col_sql}) VALUES ({marks})",
                tuple(row[c] for c in common),
            )
            inserted += 1
        except sqlite3.Error as exc:
            logger.warning("Перенос %s не выполнен: %s", table, exc)
    return len(rows)


def _copy_people_from_cmdb(cmdb: sqlite3.Connection, dst: sqlite3.Connection) -> None:
    """Справочник людей из CMDB (представление users)."""
    if not _table_exists(cmdb, "users") and not _view_exists(cmdb, "users"):
        return
    cols = {r[1] for r in cmdb.execute("PRAGMA table_info(users)").fetchall()}
    if not {"user_id", "login"}.issubset(cols):
        return
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.000Z")
    dst.execute("DELETE FROM people")
    rows = cmdb.execute(
        "SELECT user_id, login, fio, department, position FROM users WHERE valid_to IS NULL"
    ).fetchall()
    for r in rows:
        dst.execute(
            "INSERT OR REPLACE INTO people(user_id, login, fio, department, position, updated_at)"
            " VALUES (?,?,?,?,?,?)",
            (r["user_id"], r["login"] if "login" in r.keys() else None,
             r["fio"] if "fio" in r.keys() else None,
             r["department"] if "department" in r.keys() else None,
             r["position"] if "position" in r.keys() else None, now),
        )
    logger.info("Справочник people из CMDB: %s", len(rows))


def _view_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='view' AND name=?", (name,)
    ).fetchone()
    return bool(row)


def _copy_devices_from_cmdb(cmdb: sqlite3.Connection, dst: sqlite3.Connection) -> None:
    """Техника из CMDB (представление devices): имя, инв. №, тип, владелец."""
    if not (_table_exists(cmdb, "devices") or _view_exists(cmdb, "devices")):
        return
    cols = {r[1] for r in cmdb.execute("PRAGMA table_info(devices)").fetchall()}
    if "device_id" not in cols:
        return
    select = ["device_id"]
    for name in ("device_type", "name", "model", "serial_no", "inventory_no", "owner"):
        select.append(name if name in cols else f"NULL AS {name}")
    # Рабочее место: из представления, если есть колонка
    for name in ("workplace", "workplace_code"):
        if name in cols:
            select.append(f"{name} AS workplace")
            break
    else:
        select.append("NULL AS workplace")
    where = " WHERE valid_to IS NULL" if "valid_to" in cols else ""
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.000Z")
    dst.execute("DELETE FROM devices")
    rows = cmdb.execute(
        "SELECT " + ", ".join(select) + " FROM devices" + where
    ).fetchall()
    for r in rows:
        dst.execute(
            "INSERT OR REPLACE INTO devices(device_id, device_type, name, model,"
            " serial_no, inventory_no, owner, workplace, valid_to, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,NULL,?)",
            (r["device_id"], r["device_type"], r["name"], r["model"],
             r["serial_no"], r["inventory_no"], r["owner"],
             r["workplace"], now),
        )
    logger.info("Справочник devices из CMDB: %s", len(rows))


def _copy_workplaces_from_cmdb(cmdb: sqlite3.Connection, dst: sqlite3.Connection) -> None:
    if not (_table_exists(cmdb, "workplaces") or _view_exists(cmdb, "workplaces")):
        return
    cols = {r[1] for r in cmdb.execute("PRAGMA table_info(workplaces)").fetchall()}
    if "workplace_id" not in cols:
        return
    select = ["workplace_id",
              "name" if "name" in cols else "NULL AS name",
              "department" if "department" in cols else "NULL AS department",
              "location" if "location" in cols else "NULL AS location"]
    where = " WHERE valid_to IS NULL" if "valid_to" in cols else ""
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.000Z")
    dst.execute("DELETE FROM workplaces")
    rows = cmdb.execute(
        "SELECT " + ", ".join(select) + " FROM workplaces" + where
    ).fetchall()
    for r in rows:
        dst.execute(
            "INSERT OR REPLACE INTO workplaces(id, name, department, location, updated_at)"
            " VALUES (?,?,?,?,?)",
            (r["workplace_id"], r["name"], r["department"], r["location"], now),
        )
    logger.info("Справочник workplaces из CMDB: %s", len(rows))


def _copy_directory_from_old_itsm(itsm_src: sqlite3.Connection,
                                  dst: sqlite3.Connection) -> None:
    """Справочники из старого itsm.db, если в CMDB их нет."""
    for table in ("people", "workplaces"):
        if _table_exists(itsm_src, table) and dst.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0] == 0:
            _copy_table(itsm_src, dst, table,
                        replace=(table == "workplaces"))
    if _table_exists(itsm_src, "devices") and dst.execute(
        "SELECT COUNT(*) FROM devices"
    ).fetchone()[0] == 0:
        cols = _columns(itsm_src, "devices")
        rows = itsm_src.execute("SELECT * FROM devices").fetchall()
        for r in rows:
            dst.execute(
                "INSERT OR REPLACE INTO devices(device_id, device_type, name, model,"
                " serial_no, inventory_no, owner, workplace, valid_to, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,NULL,?)",
                (r["device_id"], r["device_type"] if "device_type" in cols else None,
                 r["name"] if "name" in cols else None,
                 r["model"] if "model" in cols else None,
                 r["serial_no"] if "serial_no" in cols else None,
                 r["inventory_no"] if "inventory_no" in cols else None,
                 r["owner"] if "owner" in cols else None,
                 r["workplace"] if "workplace" in cols else None,
                 r["updated_at"] if "updated_at" in cols else None),
            )


def _recompute_stats(dst: sqlite3.Connection) -> None:
    """Пересчёт статистики заявок (та же логика, что в ядре CMDB)."""
    try:
        from db.itsm_migration import _recompute_all_stats
    except Exception as exc:  # noqa: BLE001
        logger.warning("Пересчёт статистики не выполнен: %s", exc)
        return
    dst.commit()
    _recompute_all_stats(dst)


def _copy_attachment_files(sources: list[Path], target_dir: Path) -> int:
    target_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for folder in sources:
        if not folder or not Path(folder).is_dir():
            continue
        for item in Path(folder).iterdir():
            if not item.is_file():
                continue
            dest = target_dir / item.name
            if not dest.exists():
                shutil.copy2(item, dest)
                copied += 1
    return copied


def migrate_legacy(
    target_path: Path,
    cmdb_path: Path | None = None,
    itsm_path: Path | None = None,
    attachments_sources: list[Path] | None = None,
    *,
    force: bool = False,
) -> dict:
    """Собирает новую базу ITSM из CMDB и/или старого itsm.db.

    Возвращает отчёт: счётчики по таблицам, проверка целостности.
    """
    target_path = Path(target_path)
    if target_path.exists():
        if not force:
            raise FileExistsError(f"База уже существует: {target_path}")
        itsm_db.backup_file(target_path)
        target_path.unlink()

    itsm_db.ensure_database(target_path)
    dst = _connect(target_path)
    report: dict = {}
    try:
        dst.execute("PRAGMA foreign_keys=OFF")
        cmdb = _connect(Path(cmdb_path)) if cmdb_path and Path(cmdb_path).exists() else None
        itsm_src = _connect(Path(itsm_path)) if itsm_path and Path(itsm_path).exists() else None
        try:
            # Пользователи: сначала CMDB (полные хеши и 2FA), затем старое itsm.db.
            for table in USER_TABLES:
                copied_cmdb = _copy_table(cmdb, dst, table) if cmdb else 0
                copied_itsm = 0
                if itsm_src and table == "app_users":
                    # В старом itsm.db нет хешей: берём только если CMDB пуст.
                    if dst.execute("SELECT COUNT(*) FROM app_users").fetchone()[0] == 0:
                        copied_itsm = _copy_table(itsm_src, dst, table)
                report[f"users:{table}"] = max(copied_cmdb, copied_itsm)

            # Таблицы заявок: свежие данные из old itsm.db, иначе из CMDB.
            ticket_source = itsm_src if (itsm_src and _table_exists(itsm_src, "tickets_data")) else cmdb
            for table in TICKET_TABLES:
                replace = table in ("sla_rules", "service_catalog_items")
                copied = _copy_table(ticket_source, dst, table, replace=replace) if ticket_source else 0
                if copied == 0 and cmdb is not None and cmdb is not ticket_source:
                    copied = _copy_table(cmdb, dst, table, replace=replace)
                report[f"tickets:{table}"] = dst.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]

            # Журнал: строки ITSM из itsm.db и связанные строки из CMDB.
            if itsm_src and _table_exists(itsm_src, "audit_log"):
                _copy_table(itsm_src, dst, "audit_log")
            if cmdb and _table_exists(cmdb, "audit_log"):
                _copy_table(
                    cmdb, dst, "audit_log",
                    "table_name IN ('tickets','ticket_activities','assignment_groups',"
                    "'sla_rules','attachments','app_users')",
                )
            report["tickets:audit_log"] = dst.execute(
                "SELECT COUNT(*) FROM audit_log"
            ).fetchone()[0]

            # Вложения заявок.
            for conn in (itsm_src, cmdb):
                if conn and _table_exists(conn, "attachments"):
                    _copy_table(conn, dst, "attachments", "entity = 'tickets'")
            report["tickets:attachments"] = dst.execute(
                "SELECT COUNT(*) FROM attachments"
            ).fetchone()[0]

            # Справочники подразделений, локаций и связей из CMDB.
            if cmdb:
                for table in DIRECTORY_TABLES:
                    _copy_table(cmdb, dst, table)
                _copy_people_from_cmdb(cmdb, dst)
                _copy_devices_from_cmdb(cmdb, dst)
                _copy_workplaces_from_cmdb(cmdb, dst)
            if itsm_src:
                _copy_directory_from_old_itsm(itsm_src, dst)
            for table in ("people", "devices", "workplaces", "departments", "locations"):
                report[f"dir:{table}"] = dst.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]

            dst.commit()
            _recompute_stats(dst)
            dst.execute(
                "UPDATE schema_version SET app_version=? WHERE version="
                "(SELECT MAX(version) FROM schema_version)",
                (APP_VERSION,),
            )
            dst.commit()
        finally:
            if cmdb is not None:
                cmdb.close()
            if itsm_src is not None:
                itsm_src.close()

        report["integrity_check"] = dst.execute("PRAGMA integrity_check").fetchone()[0]
        report["counts"] = {
            "tickets_data": dst.execute("SELECT COUNT(*) FROM tickets_data").fetchone()[0],
            "tickets_active": dst.execute(
                "SELECT COUNT(*) FROM tickets_data WHERE valid_to IS NULL"
            ).fetchone()[0],
            "ticket_activities": dst.execute(
                "SELECT COUNT(*) FROM ticket_activities"
            ).fetchone()[0],
            "assignment_groups": dst.execute(
                "SELECT COUNT(*) FROM assignment_groups"
            ).fetchone()[0],
            "assignment_group_members": dst.execute(
                "SELECT COUNT(*) FROM assignment_group_members"
            ).fetchone()[0],
            "sla_rules": dst.execute("SELECT COUNT(*) FROM sla_rules").fetchone()[0],
            "app_users": dst.execute("SELECT COUNT(*) FROM app_users").fetchone()[0],
            "attachments": dst.execute("SELECT COUNT(*) FROM attachments").fetchone()[0],
            "people": dst.execute("SELECT COUNT(*) FROM people").fetchone()[0],
            "devices": dst.execute("SELECT COUNT(*) FROM devices").fetchone()[0],
            "workplaces": dst.execute("SELECT COUNT(*) FROM workplaces").fetchone()[0],
            "departments": dst.execute("SELECT COUNT(*) FROM departments").fetchone()[0],
            "locations": dst.execute("SELECT COUNT(*) FROM locations").fetchone()[0],
        }
    finally:
        dst.close()

    if attachments_sources:
        report["files_copied"] = _copy_attachment_files(
            [Path(p) for p in attachments_sources], target_path.parent / "attachments"
        )
    return report


def refresh_directory_copies(itsm_path: Path, cmdb_path: Path | None = None) -> None:
    """Обновляет справочники people/devices/workplaces из CMDB (если задан путь)."""
    source = cmdb_path or os.environ.get("ITSM_CMDB_SOURCE")
    itsm_path = Path(itsm_path)
    if not source:
        return
    source = Path(source)
    if not source.exists() or source.resolve() == itsm_path.resolve():
        return
    cmdb = _connect(source)
    dst = _connect(itsm_path)
    try:
        _copy_people_from_cmdb(cmdb, dst)
        _copy_devices_from_cmdb(cmdb, dst)
        _copy_workplaces_from_cmdb(cmdb, dst)
        dst.commit()
    finally:
        cmdb.close()
        dst.close()
