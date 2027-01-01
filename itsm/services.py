"""Сервисный слой ITSM: единая точка доступа для GUI и веба."""
from __future__ import annotations

from pathlib import Path

from db.connection import Database
from itsm.config import portal_settings
from itsm.service import ITSMService
from repositories.audit import AuditRepository


class _EmptyMaintenance:
    """Заглушка справочников картриджей: в ITSM их нет."""

    def cartridges(self):
        return []

    def cartridge_models(self, equipment_type: str = "", **_kwargs):
        return []


class _UsersDirectory:
    """Справочник людей ITSM (таблица people) для тестов и форм."""

    def __init__(self, database):
        self.db = database

    def create(self, values: dict) -> int:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT COALESCE(MAX(user_id), 0) + 1 FROM people").fetchone()
            user_id = int(row[0])
            conn.execute(
                "INSERT INTO people(user_id, login, fio, department, position, updated_at)"
                " VALUES (?,?,?,?,?,datetime('now'))",
                (user_id, values.get("login"), values.get("fio"),
                 values.get("department"), values.get("position")),
            )
        return user_id


class _DevicesDirectory:
    """Копия техники ITSM (таблица devices): создание для тестов и форм."""

    def __init__(self, database, device_type: str):
        self.db = database
        self.device_type = device_type

    def create(self, values: dict) -> int:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT COALESCE(MAX(device_id), 0) + 1 FROM devices").fetchone()
            device_id = int(row[0])
            number = str(values.get("inventory_no") or "").upper()
            name = values.get("model") or number
            conn.execute(
                "INSERT INTO devices(device_id, device_type, name, model, serial_no,"
                " inventory_no, owner, workplace, valid_to, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,NULL,datetime('now'))",
                (device_id, self.device_type, name, values.get("model"),
                 values.get("serial_no"), number, values.get("owner"),
                 values.get("workplace")),
            )
        return device_id

    def update(self, key: str, values: dict) -> None:
        model = values.get("model")
        with self.db.transaction() as conn:
            if model:
                conn.execute(
                    "UPDATE devices SET model = ?, name = ?"
                    " WHERE UPPER(inventory_no) = ? AND valid_to IS NULL",
                    (model, model, str(key).upper()),
                )


class ITSMAppServices:
    """Сервисы продукта ITSM поверх базы itsm.db."""

    def __init__(
        self,
        database: Database,
        user: str = "",
        config=None,
        role: str | None = None,
        lenient_codes: bool = False,
        table_limit: int = 500,
        itsm_database=None,
    ):
        from services.attachment_service import AttachmentService
        from services.audit_export import AuditExportService
        from services.auth_service import AuthService
        from services.backup_service import BackupService
        from services.organization_service import OrganizationService

        self.database = database
        self.itsm_database = database
        self.user = user or "system"
        self.config = config
        self._role = role
        self.table_limit = int(table_limit or 500)

        iterations = 600000
        if config is not None:
            try:
                iterations = int(config.value("web", "password_iterations", 600000) or 600000)
            except (TypeError, ValueError):
                iterations = 600000
        self.auth = AuthService(database, iterations=iterations)

        quota_mb = 0
        if config is not None:
            try:
                quota_mb = int(config.value("security", "attachments_quota_mb", 0) or 0)
            except (TypeError, ValueError):
                quota_mb = 0
        self.attachments = AttachmentService(database, self.user, quota_mb)
        self.users = _UsersDirectory(database)
        self.computers = _DevicesDirectory(database, "pc")
        self.laptops = _DevicesDirectory(database, "laptop")
        self.printers = _DevicesDirectory(database, "printer")
        self.monitors = _DevicesDirectory(database, "monitor")
        self.phones = _DevicesDirectory(database, "phone")
        self.organization = OrganizationService(database, self.user)
        self.itsm = ITSMService(
            database, self.user, core_database=database,
            role=str(role) if role else str(self.role),
        )
        self.audit = AuditRepository(database)
        self.maintenance = _EmptyMaintenance()

        key_setting = str(
            config.value("security", "backup_key_file", "") or ""
        ) if config else ""
        self.backup = BackupService(
            database,
            folder=(config.backup_dir / "archives") if config else None,
            keep_daily=int(config.value("security", "backup_keep_daily", 30) or 30)
            if config else 30,
            keep_update=int(config.value("security", "backup_keep_update", 5) or 5)
            if config else 5,
            encrypt=bool(config.value("security", "backup_encrypt", True))
            if config else True,
            encryption=str(config.value("security", "backup_encryption", "aes") or "aes")
            if config else "aes",
            key_file=Path(key_setting) if key_setting else None,
        )
        self.audit_export = AuditExportService(
            database,
            folder=(config.export_dir / "audit") if config else None,
            hours=int(config.value("security", "audit_export_hours", 24) or 24)
            if config else 24,
        )

    @property
    def role(self) -> str:
        from utils.access import normalize_role

        if self._role:
            return normalize_role(self._role)
        if self.config is None:
            return "admin"
        return normalize_role(getattr(self.config, "role", "admin"))

    @property
    def can_edit(self) -> bool:
        from utils.access import can_edit

        return can_edit(self.role)

    @property
    def can_admin(self) -> bool:
        from utils.access import can_admin

        return can_admin(self.role)

    @property
    def portal(self) -> dict:
        return portal_settings(self.config) if self.config is not None else {}

    def close(self) -> None:
        try:
            self.database.close()
        except Exception:  # noqa: BLE001
            pass


__all__ = ["ITSMAppServices"]
