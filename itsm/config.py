"""Конфигурация ITSM: config.json в профиле пользователя.

Используется загрузчик ядра (utils.config), но с умолчаниями ITSM:
база data/itsm.db, веб и портал на порту 8010, отдельная папка профиля.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

#: Умолчания ITSM, которые дописываются в свежий config.json.
ITSM_DEFAULTS: dict = {
    "database": {
        "engine": "sqlite",
        "path": "data/itsm.db",
        "network_mode": "auto",
        "timeout": 10.0,
        "busy_timeout_ms": 0,
        "journal_mode": "auto",
        "retries": 3,
        "backup_on_start": True,
        "backup_keep": 7,
        "backup_dir": "data/backup",
    },
    "web": {
        "host": "127.0.0.1",
        "port": 8010,
        "public_url": "",
        "secret": "",
        "idle_minutes": 20,
        "admin_idle_minutes": 15,
        "session_hours": 8,
        "secure_cookie": True,
        "https_only": True,
        "ssl_certfile": "",
        "ssl_keyfile": "",
        "trusted_proxies": [],
        "health_token": "",
        "backup_daily": True,
        "password_iterations": 600000,
    },
    "portal": {
        "enabled": True,
        "host": "127.0.0.1",
        "port": 8010,
        "session_minutes": 480,
        "ticket_types": ["interaction", "incident", "change"],
        "attachments_dir": "data/attachments",
        "ticket_prefix": "HD-",
        "ticket_counter": 1,
    },
}


def config_path() -> Path:
    from utils.paths import user_data_dir

    return user_data_dir() / "config.json"


def _merge(base: dict, extra: dict) -> dict:
    result = json.loads(json.dumps(base))
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def load_itsm_config(path: Path | None = None):
    """Читает config.json (создаёт при отсутствии) и дополняет умолчаниями ITSM."""
    from utils.config import load_config

    target = Path(path) if path is not None else config_path()
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(ITSM_DEFAULTS)
        payload["ui"] = {"theme": "Тёмная", "table_limit": 500}
        payload["logging"] = {"dir": "logs", "level": "INFO",
                              "max_bytes": 2097152, "backup_count": 5}
        payload["export"] = {"dir": "exports", "csv_delimiter": ";",
                             "csv_encoding": "utf-8-sig", "excel_enabled": True}
        payload["validation"] = {"lenient_codes": False}
        payload["access"] = {"role": "admin"}
        payload["user"] = {"current_user": ""}
        payload["security"] = {
            "attachments_quota_mb": 2048,
            "backup_keep_daily": 30,
            "backup_keep_update": 5,
            "backup_encrypt": True,
            "backup_encryption": "aes",
            "backup_key_file": "",
            "audit_export_hours": 24,
            "require_readonly_app_dir": False,
        }
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    cfg = load_config(target)
    # Секция portal обязательна для ITSM, даже если ядро её не содержит.
    current = cfg.section("portal") if hasattr(cfg, "section") else {}
    if not isinstance(current, dict):
        current = {}
    merged = _merge(ITSM_DEFAULTS["portal"], current)
    cfg.data["portal"] = merged
    return cfg


def portal_settings(cfg) -> dict:
    """Настройки портала с умолчаниями ITSM."""
    try:
        section = cfg.section("portal")
    except Exception:  # noqa: BLE001
        section = {}
    if not isinstance(section, dict):
        section = {}
    return _merge(ITSM_DEFAULTS["portal"], section)


def portal_enabled(cfg=None) -> bool:
    """Включён ли портал заявителя."""
    for name in ("ITSM_PORTAL_ENABLED", "CMDB_PORTAL_ENABLED"):
        env = os.environ.get(name)
        if env is not None and str(env).strip() != "":
            return str(env).strip().lower() not in (
                "0", "false", "no", "off", "disabled"
            )
    if cfg is None:
        try:
            cfg = load_itsm_config()
        except Exception:  # noqa: BLE001
            cfg = None
    if cfg is not None:
        return bool(portal_settings(cfg).get("enabled", True))
    return True


def attachments_dir(cfg) -> Path:
    """Папка вложений ITSM: путь из portal.attachments_dir или data/attachments."""
    from utils.paths import data_dir

    raw = str(portal_settings(cfg).get("attachments_dir") or "data/attachments")
    path = Path(raw)
    return path if path.is_absolute() else data_dir() / path
