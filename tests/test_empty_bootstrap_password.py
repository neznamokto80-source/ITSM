"""Пустой начальный пароль для новой ITSM-базы."""
from __future__ import annotations

from services.auth_service import AuthService


def test_new_database_bootstrap_password_is_empty_and_must_be_changed(
    database, monkeypatch
):
    monkeypatch.delenv("CMDB_ADMIN_PASSWORD", raising=False)
    auth = AuthService(database, iterations=1000)

    assert auth.ensure_bootstrap() is True
    row = auth.row_of("admin")
    assert row is not None
    assert row["password_hash"] == ""
    assert row["must_change_password"] == 1
    assert auth.authenticate("admin", "") is not None
    assert auth.authenticate("admin", "not-the-empty-password") is None

    auth.change_own_password("admin", "", "NewAdmin-47!safe", force=True)

    assert auth.authenticate("admin", "") is None
    user = auth.authenticate("admin", "NewAdmin-47!safe")
    assert user is not None
    assert auth.password_state(user)["must_change_password"] is False


def test_normal_user_still_cannot_be_created_without_a_password(database):
    auth = AuthService(database, iterations=1000)
    auth.ensure_bootstrap()

    try:
        auth.add("editor", "", "editor")
    except Exception as exc:
        assert "парол" in str(exc).lower()
    else:
        raise AssertionError("Пустой пароль разрешён обычной учётной записи")
