"""Оформление веб-версии ITSM на дизайн-системе ядра CMDB."""
from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

from itsm.config import portal_enabled
from itsm.version import APP_NAME
from web.ui import (  # noqa: F401 - общие элементы дизайна ядра
    CSS, Table, card, chip, error_block, esc, filter_script, icon,
    login_layout, render_table,
)


def _menu_link(href: str, label: str, active: str) -> str:
    marker = " class='active'" if active == href else ""
    name = {
        "/tickets": "clipboard-check",
        "/itsm/groups": "users",
        "/itsm/user-stats": "users",
        "/portal": "layout-dashboard",
        "/portal/new": "file-text",
        "/portal/tickets": "clipboard-check",
        "/security": "shield-check",
        "/help": "book",
    }.get(href, "dictionary")
    return (
        f"<a href='{esc(href)}'{marker}>{icon(name)}<span>{esc(label)}</span></a>"
    )


def _topbar(account: dict, active: str, theme: str, next_url: str = "") -> str:
    role = str(account.get("role") or "")
    role_label = {
        "admin": "Администратор", "editor": "Редактор",
        "viewer": "Просмотр", "requester": "Заявитель",
    }.get(role, role)
    scope = f" · {account.get('department')}" if account.get("department") else ""
    target = next_url or active or "/tickets"
    if theme == "light":
        toggle = (
            f"<a class='icon-btn' href='/theme?next={quote(target, safe='/')}'"
            f" title='Тёмная тема'>{icon('moon', 18)}</a>"
        )
    else:
        toggle = (
            f"<a class='icon-btn' href='/theme?next={quote(target, safe='/')}'"
            f" title='Светлая тема'>{icon('sun', 18)}</a>"
        )
    return (
        "<div class='topbar'><span class='spacer'></span>"
        f"<a class='icon-btn' href='{esc(target)}' title='Обновить'>"
        f"{icon('sync', 18)}</a>"
        f"{toggle}"
        f"<div class='who'><b>{esc(account.get('login'))}</b>"
        f"<span>{esc(role_label)}{esc(scope)}</span></div>"
        "<form method='post' action='/logout'>"
        "<button class='btn btn-ghost'>Выйти</button></form></div>"
    )


def layout(title: str, account: dict | None, body: str, active: str = "",
           subtitle: str = "", nonce: str = "", theme: str = "dark",
           next_url: str = "", actions: str = "",
           show_groups: bool | None = None) -> str:
    """Страница ITSM с боковым меню и верхней панелью."""
    sidebar = ""
    topbar = ""
    if account is not None and str(account.get("role")) == "requester":
        links = [
            _menu_link("/portal", "Портал заявителя", active),
            _menu_link("/portal/new", "Подать заявку", active),
            _menu_link("/portal/tickets", "Мои заявки", active),
            _menu_link("/security", "Моя безопасность", active),
            _menu_link("/help", "Справка", active),
        ]
        sidebar = (
            "<div class='sidebar'>"
            f"<div class='side-brand'>{icon('boxes', 20)}<span>{APP_NAME}</span></div>"
            f"{''.join(links)}</div>"
        )
        topbar = _topbar(account, active, theme, next_url)
    elif account is not None:
        role = str(account.get("role") or "")
        if show_groups is None:
            show_groups = role == "admin"
        links = [_menu_link("/tickets", "Заявки и изменения", active)]
        if show_groups:
            links.append(_menu_link("/itsm/groups", "Рабочие группы и SLA", active))
        if role in ("admin", "editor"):
            links.append(_menu_link("/itsm/user-stats", "Статистика заявителей", active))
        links.extend([
            _menu_link("/security", "Моя безопасность", active),
            _menu_link("/help", "Справка", active),
        ])
        sync_time = datetime.now().strftime("%H:%M")
        sidebar = (
            "<div class='sidebar'>"
            f"<div class='side-brand'>{icon('boxes', 20)}<span>{APP_NAME}</span></div>"
            f"{''.join(links)}"
            "<div class='conn-card'>"
            "<div class='conn-row'><span class='conn-dot'></span>"
            "<div><span class='conn-cap'>База данных</span>"
            "<b class='conn-val'>Подключено</b></div></div>"
            f"<div class='conn-row'><span class='conn-sync'>{icon('sync', 16)}</span>"
            "<div><span class='conn-cap'>Синхронизация</span>"
            f"<b class='conn-val'>Сегодня, {sync_time}</b></div></div>"
            "</div></div>"
        )
        topbar = _topbar(account, active, theme, next_url)
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    theme_attr = "light" if theme == "light" else "dark"
    return (
        f"<!doctype html><html lang='ru' data-theme='{theme_attr}'><head>"
        "<meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{esc(title)} — {APP_NAME}</title>"
        "<link rel='icon' href='/favicon.ico'>"
        f"<style{marker}>{CSS}</style>"
        "</head><body>"
        f"<div class='shell'>{sidebar}<div class='content'>"
        f"{topbar}<div class='page-head'><div><h1>{esc(title)}</h1>"
        + (f"<p class='subtitle'>{subtitle}</p>" if subtitle else "")
        + "</div>"
        + (f"<div class='page-actions'>{actions}</div>" if actions else "")
        + f"</div>{body}</div></div>{filter_script(nonce)}</body></html>"
    )


__all__ = [
    "CSS", "Table", "card", "chip", "error_block", "esc", "filter_script",
    "icon", "layout", "login_layout", "render_table",
]
