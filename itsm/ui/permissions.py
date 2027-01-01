"""Права ролей для разделов GUI ITSM (без зависимости от PyQt)."""
from __future__ import annotations


def _role(services) -> str:
    return str(getattr(services, "role", "") or "").strip().lower()


def can_manage_web_server(services) -> bool:
    """Раздел «Веб-сервер и служба ITSMWeb» доступен только администратору."""
    return bool(getattr(services, "can_admin", False))


def can_manage_portal(services) -> bool:
    """Настройки портала заявителя доступны только администратору."""
    return bool(getattr(services, "can_admin", False))


def can_manage_groups_sla(services) -> bool:
    """Вкладка «Группы и SLA» в GUI доступна только администратору."""
    return bool(getattr(services, "can_admin", False))


def show_org_tab(services) -> bool:
    """Справочник организации скрыт от заявителя."""
    return _role(services) != "requester"


def can_edit_org(services) -> bool:
    """Правка подразделений и локаций — только администратор."""
    return bool(getattr(services, "can_admin", False))


def requester_own_tickets_only(services) -> bool:
    """Заявитель в GUI видит только свои заявки."""
    return _role(services) == "requester"


__all__ = [
    "can_edit_org", "can_manage_groups_sla", "can_manage_portal",
    "can_manage_web_server", "requester_own_tickets_only", "show_org_tab",
]
