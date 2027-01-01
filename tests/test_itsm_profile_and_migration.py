"""Тесты продукта ITSM: профиль, схема itsm.db, миграция и отсутствие данных рядом с exe."""
from __future__ import annotations

import hashlib
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT, ROOT / "core"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from itsm.bootstrap import setup  # noqa: E402
setup()

from itsm.config import ITSM_DEFAULTS  # noqa: E402
from itsm.db import SCHEMA_VERSION, ensure_database, open_database  # noqa: E402
from itsm.migration import migrate_legacy  # noqa: E402


def test_profile_is_itsm_not_near_exe(monkeypatch, tmp_path):
    from itsm import bootstrap
    monkeypatch.delenv("ITSM_DATA_DIR", raising=False)
    monkeypatch.setattr(bootstrap.os, "environ",
                        {"LOCALAPPDATA": str(tmp_path / "Local")})
    assert bootstrap.default_data_dir() == tmp_path / "Local" / "ITSM"


def test_explicit_itsm_profile_overrides_inherited_cmdb_profile(monkeypatch, tmp_path):
    """Служба Windows передаёт профиль ITSM, хотя от LocalSystem уже есть CMDB."""
    from itsm import bootstrap
    itsm_profile = tmp_path / "ITSM"
    service_profile = tmp_path / "systemprofile" / "ITSM"
    monkeypatch.setenv("ITSM_DATA_DIR", str(itsm_profile))
    monkeypatch.setenv("CMDB_DATA_DIR", str(service_profile))
    bootstrap.setup()
    assert bootstrap.os.environ["CMDB_DATA_DIR"] == str(itsm_profile)


def test_schema_itsm_and_defaults(tmp_path):
    db_path = tmp_path / "itsm.db"
    created = ensure_database(db_path)
    assert created is True
    database = open_database(db_path)
    try:
        assert database.schema_version() == SCHEMA_VERSION
        assert database.query("SELECT COUNT(*) FROM tickets_data")[0][0] == 0
        assert database.query("SELECT COUNT(*) FROM sla_rules")[0][0] == 12
        assert database.query("SELECT COUNT(*) FROM service_catalog_items")[0][0] == 5
    finally:
        database.close()
    assert ITSM_DEFAULTS["web"]["port"] == 8010
    assert ITSM_DEFAULTS["portal"]["port"] == 8010
    assert ITSM_DEFAULTS["database"]["path"] == "data/itsm.db"


def test_migration_copies_tickets_users_and_directories(tmp_path):
    source = tmp_path / "cmdb_test.db"
    conn = sqlite3.connect(str(source))
    conn.executescript(
        """
        CREATE TABLE app_users (id INTEGER PRIMARY KEY AUTOINCREMENT,
            login TEXT UNIQUE, full_name TEXT, department TEXT,
            role TEXT NOT NULL DEFAULT 'viewer', password_hash TEXT NOT NULL,
            password_salt TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, last_login TEXT,
            must_change_password INTEGER NOT NULL DEFAULT 0,
            password_changed_at TEXT, failed_count INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT, password_algo TEXT NOT NULL DEFAULT 'pbkdf2_sha256',
            password_iterations INTEGER NOT NULL DEFAULT 0,
            reset_keyword_hash TEXT, reset_keyword_salt TEXT,
            allow_admin_reset INTEGER NOT NULL DEFAULT 1, user_id INTEGER,
            totp_enabled INTEGER NOT NULL DEFAULT 0, totp_secret TEXT,
            totp_confirmed_at TEXT, totp_failed_count INTEGER NOT NULL DEFAULT 0,
            totp_locked_until TEXT);
        CREATE TABLE password_history (id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER, password_hash TEXT, password_salt TEXT,
            password_algo TEXT, password_iterations INTEGER, changed_at TEXT,
            changed_by TEXT);
        CREATE TABLE tickets_data (row_id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL, ticket_number TEXT NOT NULL,
            ticket_type TEXT NOT NULL, title TEXT NOT NULL, description TEXT,
            status TEXT DEFAULT 'new', priority TEXT DEFAULT 'medium',
            requester_user_id INTEGER, assignment_group_id INTEGER,
            cartridge_id INTEGER, assignee_app_user_id INTEGER,
            parent_ticket_id INTEGER, sla_due_at TEXT, sla_paused_at TEXT,
            resolution_summary TEXT, change_risk TEXT, rollback_plan TEXT,
            requester_fio TEXT, requester_login TEXT,
            created_by TEXT NOT NULL, valid_from TEXT NOT NULL, valid_to TEXT);
        CREATE TABLE ticket_devices_data (row_id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL, device_type TEXT, device_key TEXT,
            device_title TEXT, created_at TEXT, valid_to TEXT);
        CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT,
            occurred_at TEXT, actor TEXT, action TEXT, entity TEXT,
            table_name TEXT, entity_key TEXT, details TEXT);
        CREATE TABLE users (user_id INTEGER PRIMARY KEY, login TEXT,
            fio TEXT, department TEXT, position TEXT, valid_to TEXT);
        CREATE TABLE devices (device_id INTEGER PRIMARY KEY, device_type TEXT,
            name TEXT, model TEXT, serial_no TEXT, inventory_no TEXT,
            owner TEXT, workplace TEXT, valid_to TEXT);
        CREATE TABLE departments (department_id INTEGER PRIMARY KEY,
            name TEXT, code TEXT, parent_id INTEGER);
        CREATE TABLE locations (location_id INTEGER PRIMARY KEY,
            name TEXT, kind TEXT, address TEXT);
        CREATE TABLE workplaces (workplace_id INTEGER PRIMARY KEY,
            code TEXT, name TEXT, department TEXT, location TEXT);
        CREATE TABLE workplaces_data (workplace_id INTEGER PRIMARY KEY,
            code TEXT, name TEXT, department TEXT, location TEXT,
            valid_to TEXT);
        CREATE TABLE attr_workplace_code (workplace_id INTEGER,
            attr_value TEXT, value TEXT);
        CREATE TABLE user_equipment_data (id INTEGER PRIMARY KEY, user_id INTEGER,
            equipment_id INTEGER, equipment_type TEXT, workplace_id INTEGER,
            valid_to TEXT);
        CREATE TABLE workplace_equipment_data (id INTEGER PRIMARY KEY,
            workplace_id INTEGER, equipment_id INTEGER, equipment_type TEXT,
            valid_to TEXT);
        CREATE TABLE workplace_users (id INTEGER PRIMARY KEY, workplace_id INTEGER,
            user_id INTEGER, valid_to TEXT);
        INSERT INTO app_users(login, role, password_hash, password_salt,
            created_at, totp_enabled, totp_secret)
            VALUES ('admin', 'admin', 'hash-keep', 'salt-keep',
                    '2026-01-01T00:00:00Z', 1, 'SECRET2FA');
        INSERT INTO tickets_data(ticket_id, ticket_number, ticket_type, title,
            status, priority, created_by, valid_from)
            VALUES (1, 'HD-1', 'interaction', 'Проверка', 'new', 'medium',
                    'admin', '2026-01-01T00:00:00Z');
        INSERT INTO ticket_devices_data(ticket_id, device_type, device_key,
            device_title, created_at)
            VALUES (1, 'pc', 'PC-1', 'ПК', '2026-01-01T00:00:00Z');
        INSERT INTO audit_log(occurred_at, actor, action, entity, table_name, entity_key,
            details) VALUES ('2026-01-01T00:00:00Z', 'admin', 'create',
            'tickets', 'tickets_data', 'HD-1', '');
        INSERT INTO users(user_id, login, fio) VALUES (1, 'ivanov', 'Иванов');
        INSERT INTO devices(device_id, device_type, name, inventory_no)
            VALUES (1, 'pc', 'PC-1', 'PC-1');
        INSERT INTO departments(department_id, name, code) VALUES (1, 'ИТ', 'IT');
        INSERT INTO locations(location_id, name, kind) VALUES (1, 'Офис', 'office');
        INSERT INTO workplaces(workplace_id, code, name) VALUES (1, 'К-1', 'Место');
        """
    )
    conn.commit()
    conn.close()

    target = tmp_path / "ITSM" / "data" / "itsm.db"
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    report = migrate_legacy(target, source, None, [])
    after = hashlib.sha256(source.read_bytes()).hexdigest()
    assert before == after
    assert report["integrity_check"] == "ok"
    assert report["counts"]["tickets_data"] == 1
    assert report["users:app_users"] == 1
    assert report["dir:people"] == 1
    assert report["dir:devices"] == 1
    conn = sqlite3.connect(str(target))
    row = conn.execute(
        "SELECT password_hash, password_salt, totp_enabled, totp_secret"
        " FROM app_users WHERE login = 'admin'"
    ).fetchone()
    assert row == ("hash-keep", "salt-keep", 1, "SECRET2FA")
    conn.close()


def test_run_migration_accepts_attachments_directory(tmp_path, monkeypatch):
    """CLI-миграция передаёт папку вложений списком, а не Path."""
    from itsm.main import run_migration

    source = tmp_path / "source"
    source.mkdir()
    attachments = source / "attachments"
    attachments.mkdir()
    (attachments / "file.txt").write_text("attachment", encoding="utf-8")
    ensure_database(source / "itsm.db")
    monkeypatch.setenv("ITSM_DATA_DIR", str(tmp_path / "profile"))
    target = tmp_path / "target" / "itsm.db"
    target.parent.mkdir()

    assert run_migration(str(source), str(target)) == 0
    assert target.is_file()
    assert (target.parent / "attachments" / "file.txt").read_text(encoding="utf-8") == "attachment"
    conn = sqlite3.connect(str(target))
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()
