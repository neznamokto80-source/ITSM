"""Точка входа приложения ITSM (GUI, веб-сервер, служба Windows)."""
from __future__ import annotations

import argparse
import logging
import sys
import traceback

from itsm.bootstrap import core_dir, default_data_dir, setup
setup()

from itsm.version import APP_NAME, APP_VERSION

logger = logging.getLogger(__name__)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="ITSM: заявки, инциденты, изменения, SLA и портал заявителя",
    )
    parser.add_argument("--db", metavar="ПУТЬ", help="путь к файлу БД itsm.db")
    parser.add_argument("--version", action="store_true",
                        help="показать версию и выйти")
    parser.add_argument("--serve-web", action="store_true",
                        help="запустить веб-сервер без окна (внутренний режим)")
    parser.add_argument("--host", metavar="HOST", help="адрес веб-сервера")
    parser.add_argument("--port", type=int, metavar="PORT",
                        help="порт веб-сервера")
    parser.add_argument("--ssl-certfile", default="", help="сертификат TLS")
    parser.add_argument("--ssl-keyfile", default="", help="ключ TLS")
    parser.add_argument("--migrate-from", metavar="ПАПКА",
                        help="перенести данные из папки профиля CMDB в itsm.db")
    args = parser.parse_args(argv)
    if args.serve_web:
        if not args.host:
            parser.error("--serve-web требует --host")
        if args.port is None:
            parser.error("--serve-web требует --port")
        if not 1 <= args.port <= 65535:
            parser.error("--port должен быть числом от 1 до 65535")
        if bool(args.ssl_certfile) != bool(args.ssl_keyfile):
            parser.error("--ssl-certfile и --ssl-keyfile задаются вместе")
    return args


def run_migration(source: str, db_path: str | None) -> int:
    """Перенос данных CMDB (папка с cmdb_test.db и could be itsm.db)."""
    from pathlib import Path
    from itsm.config import load_itsm_config
    from itsm.migration import migrate_legacy

    config = load_itsm_config()
    target = Path(db_path) if db_path else config.db_path
    source_path = Path(source)
    attachments = source_path / "attachments"
    report = migrate_legacy(
        target,
        source_path / "cmdb_test.db",
        source_path / "itsm.db",
        [attachments] if attachments.is_dir() else [],
    )
    for key, value in report.items():
        print(f"{key}: {value}")
    return 0


def serve_web(args: argparse.Namespace, config) -> int:
    """Запуск веб-сервера ITSM из EXE или исходников."""
    try:
        import uvicorn
    except ModuleNotFoundError:
        print("Не установлен uvicorn. Установите зависимости из requirements.txt",
              file=sys.stderr)
        return 2
    import os
    from itsm.web.app import _Server

    message = f"Веб-сервер {APP_NAME}: {args.host}:{args.port}"
    if sys.stdout is None:
        logger.info("%s", message)
    else:
        print(message)
    if args.ssl_certfile:
        uvicorn.run(_Server(), host=args.host, port=int(args.port),
                    ssl_certfile=args.ssl_certfile,
                    ssl_keyfile=args.ssl_keyfile,
                    log_level="warning", log_config=None)
    else:
        uvicorn.run(_Server(), host=args.host, port=int(args.port),
                    log_level="warning", log_config=None)
    return 0


def install_excepthook(log_path: str = "") -> None:
    def hook(exc_type, exc, tb) -> None:
        logger.critical("Необработанная ошибка: %s", exc,
                        exc_info=(exc_type, exc, tb))
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            from PyQt5.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance()
            if app is not None:
                box = QMessageBox()
                box.setIcon(QMessageBox.Critical)
                box.setWindowTitle("Внутренняя ошибка")
                box.setText(str(exc) or exc_type.__name__)
                if log_path:
                    box.setInformativeText(f"Подробности в журнале:\n{log_path}")
                box.setDetailedText(text)
                box.exec_()
        except Exception:  # noqa: BLE001
            pass
    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    raw = list(argv if argv is not None else sys.argv[1:])
    if raw[:1] == ["--service-run"]:
        from itsm.web.windows_service import run_service_host
        return run_service_host()
    if raw[:1] == ["--service-command"]:
        from itsm.web.windows_service import cli as service_cli
        return service_cli(raw[1:])
    args = parse_args(raw)
    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0
    if args.migrate_from:
        return run_migration(args.migrate_from, args.db)

    from itsm.config import load_itsm_config
    config = load_itsm_config()
    if args.db:
        from pathlib import Path
        config.data["database"]["path"] = str(Path(args.db))
    import os as _os
    if _os.environ.get("ITSM_WEB_DB"):
        config.data.setdefault("database", {})["path"] = _os.environ["ITSM_WEB_DB"]
    if args.serve_web:
        return serve_web(args, config)

    from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox
    from itsm.db import ensure_database, open_database
    from itsm.services import ITSMAppServices
    from itsm.ui.dialogs.login_dialog import LoginDialog, force_password_change
    from itsm.ui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    try:
        from ui.design.dialogs import install_dialog_filter
        from ui.design import theme as design_theme
        install_dialog_filter(app)
        design_theme.apply_theme(app)
    except Exception:  # noqa: BLE001 - оформление не должно мешать запуску
        logger.exception("Оформление не применено")
    install_excepthook()

    try:
        db_path = config.db_path
        ensure_database(db_path)
        database = open_database(db_path)
        services = ITSMAppServices(database, user="system", config=config)
        try:
            services.auth.ensure_bootstrap()
        except Exception:  # noqa: BLE001
            logger.exception("Первая учётная запись не создана")
        login = LoginDialog(services.auth, config=config)
        if login.exec_() != QDialog.Accepted or not login.user:
            database.close()
            return 0
        user = login.user
        current_user = str(user["login"])
        role = str(user["role"])
        database_changed = bool(getattr(login, "database_changed", False))
        if not force_password_change(services.auth, user):
            database.close()
            return 0
        if database_changed:
            config = load_itsm_config()
            ensure_database(config.db_path)
            database = open_database(config.db_path)
        services = ITSMAppServices(
            database, user=current_user, config=config, role=role,
        )
        window = MainWindow(services, config)
        window.show()
        exit_code = app.exec_()
        database.close()
        return exit_code
    except Exception as exc:  # noqa: BLE001
        logger.exception("Ошибка запуска ITSM: %s", exc)
        box = QMessageBox()
        box.setIcon(QMessageBox.Critical)
        box.setWindowTitle("Не удалось запустить приложение")
        box.setText(str(exc) or exc.__class__.__name__)
        box.exec_()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
