"""Тесты виджетов ITSM: вкладки карточки, список тикетов, карточка тикета."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt5")


def test_tickets_tab_and_ticket_dialog(qapp, services):
    from ui.dialogs.ticket_dialog import TicketDialog
    from ui.tabs.tickets_tab import TicketsTab

    ticket = services.itsm.create_ticket("incident", "Проверка UI",
                                          priority="medium")
    tab = TicketsTab(services, None, None)
    try:
        assert tab.table.rowCount() == 1
        dialog = TicketDialog(services, ticket["ticket_number"], None)
        try:
            titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
            for expected in ("Реквизиты", "Связанные КЕ", "Ход работ",
                             "Вложения", "История версий", "Цепочка связей"):
                assert expected in titles
        finally:
            dialog.deleteLater()
    finally:
        tab.deleteLater()


def test_main_window_role_sections(qapp, database):
    from PyQt5.QtWidgets import QPushButton
    from itsm.services import ITSMAppServices as AppServices
    from itsm.ui.main_window import MainWindow

    for role in ("admin", "editor", "viewer", "requester"):
        services = AppServices(database, user=f"{role}1", role=role)
        window = MainWindow(services, None)
        try:
            tabs = [window.tabs.tabText(i) for i in range(window.tabs.count())]
            buttons = [b.text() for b in window.findChildren(QPushButton)]
            menu_texts = []

            def collect(menu):
                for action in menu.actions():
                    if action.menu() is not None:
                        collect(action.menu())
                    else:
                        menu_texts.append(action.text())

            collect(window.menuBar())
            if role == "admin":
                assert "Группы и SLA" in tabs
                assert "Организация" in tabs
                assert "Веб-сервер и служба ITSMWeb…" in buttons
                assert "Настройки портала заявителя…" in buttons
                assert window.action_web is not None
                assert hasattr(window, "groups_tab")
                assert window.org_tab.add_dep_button.isEnabled()
            else:
                assert "Группы и SLA" not in tabs
                assert "Веб-сервер и служба ITSMWeb…" not in buttons
                assert "Настройки портала заявителя…" not in buttons
                assert window.action_web is None
                assert window.action_portal is None
                assert not hasattr(window, "groups_tab")
                if role == "requester":
                    assert "Организация" not in tabs
                    assert not hasattr(window, "org_tab")
                    assert window.tickets_tab.mine_button.isHidden()
                    assert window.tickets_tab.create_button.isHidden()
                else:
                    assert "Организация" in tabs
                    assert not window.org_tab.add_dep_button.isEnabled()
                    assert not window.org_tab.del_loc_button.isEnabled()
            if role == "admin":
                assert "Веб-сервер и служба ITSMWeb…" in menu_texts
                assert "Настройки портала…" in menu_texts
            else:
                assert "Веб-сервер и служба ITSMWeb…" not in menu_texts
                assert "Настройки портала…" not in menu_texts
            assert window.tickets_tab._read_only() == (role in ("viewer", "requester"))
        finally:
            window.deleteLater()


def test_readonly_dialogs_disable_editing(qapp, database):
    from itsm.services import ITSMAppServices as AppServices
    from itsm.ui.dialogs.attachments_dialog import AttachmentsDialog
    from itsm.ui.dialogs.ticket_dialog import TicketDialog

    admin = AppServices(database, user="admin1", role="admin")
    ticket = admin.itsm.create_ticket("incident", "Проверка прав UI")
    viewer = AppServices(database, user="viewer1", role="viewer")
    dialog = TicketDialog(viewer, ticket["ticket_number"])
    try:
        assert not dialog.attach_button.isEnabled()
        assert not dialog.comment_button.isEnabled()
        assert not dialog.take_button.isEnabled()
    finally:
        dialog.deleteLater()
    attachments = AttachmentsDialog(viewer, "tickets", ticket["ticket_number"])
    try:
        assert not attachments.add_button.isEnabled()
        assert not attachments.remove_button.isEnabled()
    finally:
        attachments.deleteLater()
