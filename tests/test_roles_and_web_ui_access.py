"""Проверка прав ролей в веб-интерфейсе и логики разделов GUI ITSM."""
from __future__ import annotations

import os
import secrets
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from itsm.services import ITSMAppServices as AppServices  # noqa: E402
from itsm.ui import permissions  # noqa: E402
from itsm.web.app import create_app  # noqa: E402
from services.auth_service import AuthService  # noqa: E402

ADMIN_PASSWORD = "Adm-" + secrets.token_hex(8) + "!aA1"
USER_PASSWORD = "Usr-" + secrets.token_hex(8) + "!aA1"


class ApiClient(TestClient):
    def _csrf(self) -> str:
        try:
            rows = self.app.state.database.query(
                "SELECT csrf_token FROM web_sessions WHERE revoked = 0"
                " ORDER BY created_at DESC LIMIT 1"
            )
        except Exception:  # noqa: BLE001
            return ""
        return str(rows[0][0]) if rows else ""

    def request(self, method, url, **kwargs):
        if str(method).upper() in ("POST", "PUT", "PATCH", "DELETE"):
            token = self._csrf()
            headers = dict(kwargs.get("headers") or {})
            headers.setdefault("x-csrf-token", token)
            kwargs["headers"] = headers
            data = kwargs.get("data")
            if isinstance(data, dict):
                data = dict(data)
                data.setdefault("csrf_token", token)
                kwargs["data"] = data
        return super().request(method, url, **kwargs)


def _client(tmp_path):
    app = create_app(str(tmp_path / "cmdb.db"))
    return ApiClient(app, base_url="https://testserver", follow_redirects=False)


def _login_admin(client):
    response = client.post(
        "/login",
        data={"login": "admin", "password": os.environ["CMDB_ADMIN_PASSWORD"]},
    )
    assert response.status_code == 303
    if "/password" in response.headers.get("location", ""):
        response = client.post(
            "/password",
            data={"new_password": ADMIN_PASSWORD,
                  "repeat_password": ADMIN_PASSWORD},
        )
        assert response.status_code == 303
    client.post("/logout")


def _login(client, login, password):
    response = client.post("/login", data={"login": login, "password": password})
    assert response.status_code == 303, response.text[:300]


def test_gui_permission_helpers():
    admin = SimpleNamespace(role="admin", can_admin=True, can_edit=True)
    editor = SimpleNamespace(role="editor", can_admin=False, can_edit=True)
    viewer = SimpleNamespace(role="viewer", can_admin=False, can_edit=False)
    requester = SimpleNamespace(role="requester", can_admin=False, can_edit=False)

    assert permissions.can_manage_web_server(admin) is True
    assert permissions.can_manage_portal(admin) is True
    assert permissions.can_manage_groups_sla(admin) is True
    assert permissions.can_edit_org(admin) is True
    for other in (editor, viewer, requester):
        assert permissions.can_manage_web_server(other) is False
        assert permissions.can_manage_portal(other) is False
        assert permissions.can_manage_groups_sla(other) is False
        assert permissions.can_edit_org(other) is False
    assert permissions.show_org_tab(editor) is True
    assert permissions.show_org_tab(viewer) is True
    assert permissions.show_org_tab(requester) is False
    assert permissions.requester_own_tickets_only(requester) is True
    assert permissions.requester_own_tickets_only(viewer) is False


def test_viewer_web_ui_has_no_write_forms_or_admin_links(tmp_path):
    client = _client(tmp_path)
    _login_admin(client)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    auth.add("guest", USER_PASSWORD, "viewer", full_name="Просмотр")
    services = AppServices(database, user="admin")
    ticket = services.itsm.create_ticket("incident", "Тикет для просмотра")

    _login(client, "guest", USER_PASSWORD)
    html = client.get("/tickets").text
    assert "Новый тикет" not in html
    assert "/itsm/groups" not in html
    assert "/itsm/user-stats" not in html
    assert "Заявки и изменения" in html

    page = client.get(f"/tickets/{ticket['ticket_number']}").text
    assert "Редактировать заявку" not in page
    assert "Добавить запись" not in page
    assert "/attach" not in page
    assert "Приложить" not in page
    assert ticket["ticket_number"] in page


def test_editor_sidebar_groups_link_only_for_group_lead(tmp_path):
    client = _client(tmp_path)
    _login_admin(client)
    database = client.app.state.database
    auth = AuthService(database, iterations=1000)
    app_user_id = auth.add("engineer", USER_PASSWORD, "editor", full_name="Инженер")
    services = AppServices(database, user="admin")
    services.itsm.create_ticket("incident", "Тикет для редактора")
    _login(client, "engineer", USER_PASSWORD)

    html = client.get("/tickets").text
    assert "/itsm/user-stats" in html
    assert "/itsm/groups" not in html

    group = services.itsm.create_group("ENG", "Инженеры")
    group_id = int(group["group_id"]) if isinstance(group, dict) else int(group)
    services.itsm.add_member(group_id, int(app_user_id), True)
    html = client.get("/tickets").text
    assert "/itsm/groups" in html
    assert client.get("/itsm/groups").status_code == 200
