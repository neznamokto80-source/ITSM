"""Главное окно ITSM: заявки, группы и SLA, организация, настройки."""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from itsm.services import ITSMAppServices
from itsm.ui import permissions
from itsm.ui.dialogs.login_dialog import PasswordResetDialog
from itsm.ui.dialogs.twofa_dialog import TwoFactorDialog
from itsm.ui.tabs.itsm_admin_tab import GroupsSlaTab, OrgTab
from itsm.ui.tabs.tickets_tab import TicketsTab
from itsm.version import APP_NAME, APP_VERSION
from ui.design import theme as design_theme
from utils.errors import CmdbError


class PasswordChangeDialog(QDialog):
    """Смена пароля текущего пользователя из меню «Безопасность»."""

    def __init__(self, services: ITSMAppServices, login: str, parent=None):
        super().__init__(parent)
        self.services = services
        self.login = login
        self.setWindowTitle("Смена пароля")
        self.setMinimumWidth(380)
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.current = QLineEdit()
        self.current.setEchoMode(QLineEdit.Password)
        self.new = QLineEdit()
        self.new.setEchoMode(QLineEdit.Password)
        self.repeat = QLineEdit()
        self.repeat.setEchoMode(QLineEdit.Password)
        form.addRow("Текущий пароль", self.current)
        form.addRow("Новый пароль", self.new)
        form.addRow("Повторите пароль", self.repeat)
        root.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Сменить")
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _apply(self) -> None:
        current = self.current.text()
        new = self.new.text()
        if new != self.repeat.text():
            QMessageBox.warning(self, "Смена пароля", "Пароли не совпадают.")
            return
        try:
            errors = self.services.auth.password_errors(new, self.login)
            if errors:
                QMessageBox.warning(self, "Смена пароля", "\n".join(errors))
                return
            user = self.services.auth.authenticate(self.login, current)
            if user is None:
                QMessageBox.warning(self, "Смена пароля",
                                    "Неверный текущий пароль.")
                return
            self.services.auth.set_password(
                int(user["id"]), new, actor=self.login, must_change=False,
            )
        except CmdbError as exc:
            QMessageBox.warning(self, "Смена пароля", str(exc))
            return
        QMessageBox.information(self, "Смена пароля", "Пароль изменён.")
        self.accept()


class MainWindow(QMainWindow):
    """Главное окно продукта ITSM."""

    def __init__(self, services: ITSMAppServices, config=None):
        super().__init__()
        self.services = services
        self.config = config
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1280, 800)
        self._build_menu()
        self._build_tabs()

    def _build_menu(self) -> None:
        menu = self.menuBar()
        file_menu = menu.addMenu("Файл")
        logout = file_menu.addAction("Выход")
        logout.triggered.connect(self.close)

        sec_menu = menu.addMenu("Безопасность")
        self.action_2fa = sec_menu.addAction(
            "Двухфакторная аутентификация…")
        self.action_2fa.triggered.connect(self.open_twofa)
        self.action_password = sec_menu.addAction("Сменить пароль…")
        self.action_password.triggered.connect(self.change_password)
        reset = sec_menu.addAction("Забыли пароль (сброс по слову)…")
        reset.triggered.connect(self.reset_password)

        tool_menu = menu.addMenu("Сервис")
        self.action_portal = None
        self.action_web = None
        if permissions.can_manage_portal(self.services):
            self.action_portal = tool_menu.addAction("Настройки портала…")
            self.action_portal.triggered.connect(self.open_portal_settings)
        if permissions.can_manage_web_server(self.services):
            self.action_web = tool_menu.addAction(
                "Веб-сервер и служба ITSMWeb…")
            self.action_web.triggered.connect(self.open_web_server)
        refresh = tool_menu.addAction("Обновить данные")
        refresh.triggered.connect(self.refresh_all)

        help_menu = menu.addMenu("Справка")
        about = help_menu.addAction("О программе")
        about.triggered.connect(self.show_about)

    def _build_tabs(self) -> None:
        self.tabs = QTabWidget(self)
        self.setCentralWidget(self.tabs)
        self.tickets_tab = TicketsTab(self.services, self.config)
        self.tabs.addTab(self.tickets_tab, "Заявки и изменения")
        if permissions.can_manage_groups_sla(self.services):
            self.groups_tab = GroupsSlaTab(self.services, self.config)
            self.tabs.addTab(self.groups_tab, "Группы и SLA")
        if permissions.show_org_tab(self.services):
            self.org_tab = OrgTab(self.services, self.config)
            self.tabs.addTab(self.org_tab, "Организация")
        self.settings_page = QWidget(self)
        layout = QVBoxLayout(self.settings_page)
        layout.addWidget(QLabel("Настройки продукта ITSM"))
        entries = []
        if permissions.can_manage_portal(self.services):
            entries.append(("Настройки портала заявителя…",
                            self.open_portal_settings))
        if permissions.can_manage_web_server(self.services):
            entries.append(("Веб-сервер и служба ITSMWeb…",
                            self.open_web_server))
        entries.extend((
            ("Двухфакторная аутентификация…", self.open_twofa),
            ("Сменить пароль…", self.change_password),
        ))
        for text, slot in entries:
            button = QPushButton(text)
            button.clicked.connect(slot)
            layout.addWidget(button)
        layout.addStretch(1)
        self.tabs.addTab(self.settings_page, "Настройки")
        self.tabs.currentChanged.connect(lambda _i: self.refresh_all())

    def refresh_all(self) -> None:
        for widget in (getattr(self, "tickets_tab", None),
                       getattr(self, "groups_tab", None),
                       getattr(self, "org_tab", None)):
            if widget is not None and hasattr(widget, "refresh"):
                try:
                    widget.refresh()
                except Exception:  # noqa: BLE001 - раздел мог быть неактивен
                    pass

    def open_twofa(self) -> None:
        dialog = TwoFactorDialog(self.services, self.services.user, self)
        dialog.exec_()

    def change_password(self) -> None:
        dialog = PasswordChangeDialog(self.services, self.services.user, self)
        dialog.exec_()

    def reset_password(self) -> None:
        dialog = PasswordResetDialog(self.services.auth, parent=self)
        dialog.exec_()

    def open_portal_settings(self) -> None:
        if not permissions.can_manage_portal(self.services):
            QMessageBox.warning(self, "Настройки портала",
                                "Раздел доступен только администратору.")
            return
        from itsm.ui.dialogs.portal_settings_dialog import PortalSettingsDialog
        if self.config is None:
            return
        dialog = PortalSettingsDialog(self.config, self)
        dialog.exec_()

    def open_web_server(self) -> None:
        if not permissions.can_manage_web_server(self.services):
            QMessageBox.warning(self, "Веб-сервер",
                                "Раздел доступен только администратору.")
            return
        from itsm.ui.dialogs.web_server_dialog import WebServerDialog
        dialog = WebServerDialog(self.services, self)
        dialog.exec_()

    def show_about(self) -> None:
        QMessageBox.information(
            self, "О программе",
            f"{APP_NAME} {APP_VERSION}\n"
            "Сервис управления заявками (ITSM): заявки, инциденты, изменения,\n"
            "SLA, группы, портал заявителя и веб-версия.\n"
            f"База данных: {self.services.database.path}",
        )
