"""Запуск ITSM: пути к ядру, профиль пользователя, окружение.

Данные хранятся только в профиле пользователя (правило ИБ: рядом с EXE
данных нет). Для ядра профиль задаётся переменной CMDB_DATA_DIR; пока ядро
не получило своё имя профиля, ITSM задаёт её до импорта модулей ядра.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from itsm.version import APP_NAME


def project_root() -> Path:
    """Корень кода ITSM (в EXE — распакованный каталог PyInstaller)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def core_dir() -> Path:
    """Каталог ядра CMDB: в разработке core/ рядом, в EXE — корень сборки."""
    root = project_root()
    candidate = root / "core"
    return candidate if candidate.is_dir() else root


def default_data_dir() -> Path:
    """Профиль пользователя для данных ITSM."""
    override = str(os.environ.get("ITSM_DATA_DIR") or "").strip()
    if override:
        return Path(override)
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / APP_NAME


def setup() -> None:
    """Подключает пакеты ядра и задаёт профиль данных. Вызывать первым."""
    root = project_root()
    core = core_dir()
    for entry in (str(core), str(root)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    # Явный профиль ITSM важнее унаследованного CMDB_DATA_DIR: служба
    # Windows запускает дочерний веб-сервер под LocalSystem, и без этого
    # он читал бы config.json системного профиля вместо профиля ITSM.
    explicit = str(os.environ.get("ITSM_DATA_DIR") or "").strip()
    if explicit:
        os.environ["CMDB_DATA_DIR"] = explicit
    os.environ.setdefault("CMDB_DATA_DIR", str(default_data_dir()))


def resource_path(*parts: str) -> Path:
    """Файл ресурса ITSM (схема и т.п.)."""
    return project_root().joinpath(*parts)
