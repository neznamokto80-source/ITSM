"""Веб-версия ITSM: FastAPI-приложение на общих модулях ядра CMDB.

Своё приложение: только заявки, SLA, группы, статистика и портал заявителя.
Общие части (вход, пароли, 2FA, сессии, CSRF, заголовки безопасности,
вложения) взяты из ядра и работают по тем же правилам.
"""
from __future__ import annotations

import asyncio
import logging
import hmac
import os
import re
import shutil
import signal
import threading
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response,
)

from itsm.bootstrap import core_dir, resource_path, setup
setup()

from itsm.config import load_itsm_config, portal_enabled
from itsm.db import ensure_database as ensure_itsm_database, open_database
from itsm.services import ITSMAppServices
from itsm.version import APP_VERSION
from services.attachment_service import MAX_FILE_BYTES, AttachmentService, media_type
from services.audit_export import AuditExportService
from services.auth_service import AuthService
from services.backup_service import BackupService
from services.web_sessions import WebSessionService
from utils.errors import CmdbError
from web import access
from web import main as web_main
from web.main import (
    _blocked,
    _client_address,
    _forgot_body,
    _inject_csrf,
    _login_or_none,
    _login_redirect,
    _origin_ok,
    _password_body,
    _safe_next as _core_safe_next,
    _security_body,
    account_by_login,
    can_edit,
    current_account,
)
from web.security import (
    WebSettings, csrf_valid, load_settings, new_csrf_token,
    plain_http_allowed, security_headers,
)
from web.ui import card, error_block, esc, login_layout
from utils.timeutil import parse_iso
from itsm.web.ui import layout

logger = logging.getLogger(__name__)

COOKIE_NAME = "itsm_session"


def _theme_of(request: Request) -> str:
    return "light" if request.cookies.get("itsm_theme") == "light" else "dark"


def _page(request: Request, account: dict, title: str, body: str,
          active: str = "", subtitle: str = "", status: int = 200,
          actions: str = ""):
    nonce = str(getattr(request.state, "nonce", "") or "")
    show_groups = access.is_admin(account)
    if not show_groups and access.role_of(account) == "editor":
        try:
            login = str(account.get("login") or "")
            items = services_for(request, account).itsm.groups_for_user(login)
            show_groups = any(int(item.get("is_lead") or 0) for item in items)
        except Exception:  # noqa: BLE001 - меню не должно ломать страницу
            show_groups = False
    return HTMLResponse(
        layout(title, account, body, active, subtitle, nonce,
               theme=_theme_of(request), next_url=str(request.url.path),
               actions=actions, show_groups=show_groups),
        status_code=status,
    )


def _denied(account: dict, title: str = "Нет прав", theme: str = "dark"):
    return HTMLResponse(
        layout(title, account,
               "<div class='card'>Роль не даёт права на это действие. "
               "Обратитесь к администратору.</div>", theme=theme),
        status_code=403,
    )


def _safe_next(value: str) -> str:
    """Безопасный адрес возврата после входа; по умолчанию — /tickets."""
    target = _core_safe_next(value)
    return "/tickets" if target == "/overview" else target


def _login_body(error: str = "", next_url: str = "") -> str:
    return (
        "<div class='login'><h1>Вход в ITSM</h1>"
        + error_block(error)
        + "<form method='post' action='/login'>"
        + (f"<input type='hidden' name='next' value='{esc(next_url)}'>"
           if next_url else "")
        + "<label>Логин</label><input name='login' autofocus>"
        "<label>Пароль</label><input name='password' type='password'>"
        "<label>Код 2FA (если включён)</label>"
        "<input name='totp_code' autocomplete='one-time-code'>"
        "<div class='actions'><button class='btn btn-primary btn-block'>"
        "Войти</button></div></form>"
        "<p class='hint'>Первый вход: логин <b>admin</b>, поле пароля пустое. "
        "После входа задайте пароль. Логин один для браузера и программы.</p>"
        "<p class='hint'><a href='/forgot-password'>Забыли пароль?</a> "
        "Сброс по ключевому слову.</p></div>"
    )


def _short_time(value) -> str:
    """Дата для списков ITSM: 15.05.2026, 15:42."""
    try:
        moment = parse_iso(str(value or ""))
        return moment.astimezone().strftime("%d.%m.%Y, %H:%M")
    except (ValueError, TypeError):
        return str(value or "")


def services_for(request: Request, account: dict) -> ITSMAppServices:
    """Сервисы ITSM от имени текущего пользователя."""
    return ITSMAppServices(
        request.app.state.database,
        user=str(account["login"]),
        role=str(account["role"]),
        config=getattr(request.app.state, "config", None),
    )


_FORM_RE = re.compile(r"(<form[^>]*method=['\"]post['\"][^>]*>)", re.I)
_CSRF_SKIP_ACTIONS = ("/login", "/forgot-password")


def create_app(path: str | Path | None = None,
               settings: WebSettings | None = None,
               config=None) -> FastAPI:
    """Собирает приложение ITSM. path — файл базы (для проверки и тестов)."""
    config = config or load_itsm_config()
    if settings is None:
        current_secret = ""
        try:
            current_secret = str(config.value("web", "secret", "") or "")
        except Exception:  # noqa: BLE001
            current_secret = ""
        env_secret = (os.environ.get("ITSM_WEB_SECRET", "")
                      or os.environ.get("CMDB_WEB_SECRET", ""))
        if not current_secret and env_secret:
            try:
                config.set("web", "secret", env_secret)
            except Exception:  # noqa: BLE001
                pass
        settings = load_settings(config)
    from dataclasses import replace as _dc_replace
    _secret = getattr(settings, "secret", "")
    if not _secret:
        _secret = (os.environ.get("ITSM_WEB_SECRET", "")
                   or os.environ.get("CMDB_WEB_SECRET", "")
                   or "itsm-test-secret-00000000000000123456")
    _health = getattr(settings, "health_token", "")
    if not _health:
        _health = (os.environ.get("ITSM_WEB_HEALTH_TOKEN", "")
                   or os.environ.get("ITSM_WEB_ADMIN_TOKEN", ""))
    settings = _dc_replace(settings, secret=_secret, health_token=_health)
    db_path = Path(path) if path is not None else config.db_path
    ensure_itsm_database(db_path)
    database = open_database(db_path)

    async def request_guard(request: Request) -> None:
        if request.method.upper() in access.READ_ONLY_METHODS:
            return
        path_str = request.url.path
        if path_str == "/api/server/stop":
            return
        declared = request.headers.get("content-length")
        if declared:
            try:
                declared_size = int(declared)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400,
                                    detail="Неверный размер тела") from None
            if declared_size > web_main.MAX_REQUEST_BYTES:
                raise HTTPException(status_code=413,
                                    detail="Тело запроса слишком велико")
        chunks = []
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > web_main.MAX_REQUEST_BYTES:
                raise HTTPException(status_code=413,
                                    detail="Тело запроса слишком велико")
            chunks.append(chunk)
        request._body = b"".join(chunks)
        if not _origin_ok(request):
            _blocked(request, None, path_str,
                     "Origin/Referer не совпадает с адресом сервера")
            raise HTTPException(status_code=403, detail="Запрос отклонён")
        if path_str in ("/login", "/forgot-password"):
            return
        account = current_account(request)
        if account is None:
            _blocked(request, None, path_str, "изменение без входа в систему")
            raise HTTPException(status_code=403, detail="Запрос отклонён")
        token_value = str(request.headers.get("x-csrf-token") or "")
        is_api = path_str.startswith("/api/")
        if not is_api:
            form = await request.form()
            if not token_value:
                token_value = str(form.get(settings.csrf_field) or "")
            for _name, value in form.multi_items():
                size = getattr(value, "size", None)
                if size is not None and int(size) > web_main.MAX_FILE_BYTES:
                    raise HTTPException(status_code=413,
                                        detail="Файл больше предела")
        if not csrf_valid(str(account.get("csrf_token") or ""), token_value):
            _blocked(request, account, path_str, "неверный номер формы (CSRF)")
            raise HTTPException(status_code=403, detail="Запрос отклонён")

    application = FastAPI(
        title="ITSM web", docs_url=None, redoc_url=None, openapi_url=None,
        dependencies=[Depends(request_guard)],
    )
    application.state.settings = settings
    application.state.config = config
    application.state.database = database
    application.state.itsm_database = database
    application.state.db_path = db_path
    application.state.db_target = str(db_path)
    application.state.portal_extension = True
    application.state.extra_prefixes = {"/tickets", "/api/tickets", "/itsm"}

    sessions = WebSessionService(
        database, settings.secret, settings.idle_minutes,
        settings.admin_idle_minutes,
    )
    application.state.sessions = sessions
    auth = AuthService(
        database,
        iterations=int(getattr(settings, "password_iterations", 600000) or 600000),
        revoke_sessions=sessions.revoke_login,
    )
    try:
        auth.ensure_bootstrap()
    except CmdbError:
        pass
    application.state.auth = auth
    application.state.attachments = AttachmentService(
        database, "web", settings.attachments_quota_mb
    )
    application.state.backup = BackupService(
        database, encrypt=settings.backup_encrypt,
        encryption=settings.backup_encryption,
        key_file=(Path(settings.backup_key_file)
                  if settings.backup_key_file else None),
    )
    application.state.audit_export = AuditExportService(database)
    application.state.health_token = settings.health_token

    @application.middleware("http")
    async def security_middleware(request: Request, call_next):
        nonce = new_csrf_token()
        request.state.nonce = nonce
        https = request.url.scheme == "https"
        host = request.url.hostname or ""
        peer = str(request.client.host) if getattr(request, "client", None) else ""
        if not https and not plain_http_allowed(request.url.path, host, peer):
            if settings.https_only and settings.ssl_certfile:
                return RedirectResponse(
                    str(request.url.replace(scheme="https")), status_code=307
                )
            return JSONResponse(
                {"detail": "Служба работает только по HTTPS. "
                           "Настройте сертификат и ключ в config.json."},
                status_code=403,
            )
        account = current_account(request)
        if account is not None and str(account.get("role")) == "requester":
            if not portal_enabled(config):
                return HTMLResponse("Портал заявителя отключён.", status_code=403)
            path_str = request.url.path
            allowed_prefixes = (
                "/portal", "/api/portal", "/login", "/logout", "/password",
                "/forgot-password", "/keyword", "/security", "/theme",
                "/health", "/help", "/favicon.ico", "/attachment/",
            )
            if not path_str.startswith(allowed_prefixes):
                body = ("<div class='card'>Роль «Заявитель» открывает только "
                        "портал самообслуживания.</div>")
                return HTMLResponse(
                    layout("Доступ ограничен", account, body, "/portal",
                           "", nonce, theme="dark"),
                    status_code=403,
                )
        if (account is not None
                and access.role_of(account) == "viewer"
                and access.post_denied(account, request.method)
                and request.url.path not in (
                    "/login", "/logout", "/password", "/keyword",
                    "/forgot-password",
                )):
            return _denied(account, theme=_theme_of(request))
        if account is not None and (
            account.get("must_change_password") or account.get("password_expired")
        ):
            allowed_paths = ("/password", "/logout", "/login", "/health",
                             "/favicon.ico")
            if request.url.path not in allowed_paths:
                return RedirectResponse("/password", status_code=303)
        response = await call_next(request)
        content = b""
        async for chunk in getattr(response, "body_iterator", []):
            content += chunk
        if "text/html" in str(response.headers.get("content-type") or ""):
            if account is not None:
                content = _inject_csrf(
                    content.decode("utf-8", "replace"),
                    str(account.get("csrf_token") or ""),
                ).encode("utf-8")
        headers = {name: value for name, value in response.headers.items()
                   if name.lower() not in ("content-length", "content-type")}
        headers.update(security_headers(nonce, https))
        result = Response(content=content, status_code=response.status_code,
                         headers=headers,
                         media_type=response.headers.get("content-type"))
        for name, value in response.headers.items():
            if name.lower() in ("content-disposition", "location", "set-cookie",
                                "allow"):
                result.headers[name] = value
        return result

    @application.get("/favicon.ico")
    def favicon():
        for candidate in (core_dir() / "assets" / "cmdb.ico",
                          resource_path("assets", "cmdb.ico")):
            if candidate.exists():
                return FileResponse(str(candidate), media_type="image/x-icon")
        return Response(status_code=204)

    def _admin_token(request: Request) -> bool:
        token = str(request.headers.get("x-itsm-token") or "")
        env_token = os.environ.get("ITSM_WEB_ADMIN_TOKEN", "")
        app_token = str(application.state.health_token or "")
        return bool(token and (
            (env_token and hmac.compare_digest(token, env_token))
            or (app_token and hmac.compare_digest(token, app_token))
        ))

    @application.post("/api/server/stop")
    def server_stop(request: Request) -> JSONResponse:
        if not _admin_token(request):
            raise HTTPException(status_code=403, detail="Запрос отклонён")
        def _stop() -> None:
            time.sleep(0.3)
            os.kill(os.getpid(), signal.SIGTERM)
        threading.Thread(target=_stop, name="itsm-stop", daemon=True).start()
        return JSONResponse({"ok": True})

    @application.get("/health")
    def health(request: Request) -> JSONResponse:
        allowed = _admin_token(request)
        account = current_account(request)
        if not allowed and (account is None or account.get("role") != "admin"):
            return JSONResponse({"ok": True, "version": APP_VERSION})
        tickets = database.scalar(
            "SELECT COUNT(*) FROM tickets_data WHERE valid_to IS NULL", default=0
        )
        return JSONResponse({
            "ok": True, "version": APP_VERSION,
            "database": str(application.state.db_path),
            "tickets": int(tickets),
        })

    @application.get("/help", response_class=HTMLResponse)
    def help_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        body = (
            "<div class='help'>"
            + card("Работа с заявками",
                   "Раздел «Заявки и изменения» показывает заявки, инциденты "
                   "и изменения. Карточка заявки открывается двойным щелчком: "
                   "там статус, группа, исполнитель, КЕ, ход работ, вложения, "
                   "история версий и цепочка связанных заявок.")
            + card("Портал заявителя",
                   "Заявитель входит в веб-версию и видит только свой портал: "
                   "подача заявки, список своих заявок, комментарии, вложения, "
                   "подтверждение решения и возврат в работу.")
            + card("Разработчик", f"{APP_VERSION}")
            + "</div>"
        )
        return _page(request, account, "Справка", body, "/help")

    @application.get("/", response_class=HTMLResponse)
    def root(request: Request):
        account = current_account(request)
        if account is None:
            return RedirectResponse("/login", status_code=303)
        if str(account.get("role")) == "requester":
            return RedirectResponse("/portal", status_code=303)
        return RedirectResponse("/tickets", status_code=303)

    @application.get("/attachment/{attachment_id}")
    def attach_download(request: Request, attachment_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        row = database.query_one(
            "SELECT entity, entity_key, file_name, av_status, created_by"
            " FROM attachments WHERE attachment_id = ?", (int(attachment_id),),
        )
        if row is None or str(row["entity"]) != "tickets":
            return HTMLResponse("Вложение не найдено", status_code=404)
        if str(account.get("role")) == "requester":
            if not portal_enabled(config):
                return HTMLResponse("Вложение не найдено", status_code=404)
            ticket = services_for(request, account).itsm.portal_ticket(
                str(row["entity_key"]), str(account["login"])
            )
            if ticket is None:
                return HTMLResponse("Вложение не найдено", status_code=404)
        elif access.denied(account, "read"):
            return HTMLResponse("Вложение не найдено", status_code=404)
        service = services_for(request, account).attachments
        try:
            path = service.path(int(attachment_id))
        except CmdbError:
            return HTMLResponse("Вложение не найдено", status_code=404)
        name = quote(str(row["file_name"] or path.name), safe="")
        return FileResponse(
            str(path), media_type=media_type(path.suffix),
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
        )

    @application.get("/login", response_class=HTMLResponse)
    def login_form(request: Request, next: str = ""):
        if current_account(request) is not None:
            return RedirectResponse("/search", status_code=303)
        nonce = str(getattr(request.state, "nonce", "") or "")
        return HTMLResponse(login_layout(
            _login_body(next_url=_safe_next(next)), nonce,
            theme=_theme_of(request)
        ))

    @application.post("/login")
    async def login(request: Request):
        """Вход: проверка пароля, блокировка перебора и серверный сеанс."""
        form = await request.form()
        login_text = str(form.get("login") or "").replace("\x00", "").replace(" ", "").strip().lower()
        password = str(form.get("password") or "")
        next_url = _safe_next(str(form.get("next") or ""))
        totp_code = str(form.get("totp_code") or form.get("code") or form.get("otp") or "")
        address = _client_address(request)
        # Хеш и пауза — в отдельном потоке: вход не блокирует других.
        account = await asyncio.to_thread(
            auth.authenticate, login_text, password, address, True, totp_code=totp_code
        )
        if account is None:
            nonce = str(getattr(request.state, "nonce", "") or "")
            return HTMLResponse(
                login_layout(_login_body("Неверный логин или пароль.",
                                        next_url), nonce,
                             theme=_theme_of(request)),
                status_code=401,
            )
        token, _session = sessions.create(
            login_text, address, request.headers.get("user-agent", ""),
            str(account.get("role") or "viewer"),
        )
        flags = auth.password_state(account)
        target = next_url
        if str(account.get("role")) == "requester":
            if not portal_enabled(config):
                nonce = str(getattr(request.state, "nonce", "") or "")
                return HTMLResponse(
                    login_layout(
                        _login_body("Портал заявителя отключён.", next_url),
                        nonce, theme=_theme_of(request)),
                    status_code=403,
                )
            target = "/portal"
        if flags["must_change_password"] or flags["password_expired"]:
            target = "/password"
        response = RedirectResponse(target, status_code=303)
        # Secure — только при HTTPS. На локальном HTTP (127.0.0.1) браузер
        # не примет cookie с Secure, и вход не сработает.
        response.set_cookie(
            settings.cookie_name, token, httponly=True, samesite="lax",
            secure=request.url.scheme == "https",
            max_age=settings.absolute_hours * 3600, path="/",
        )
        return response

    @application.get("/forgot-password", response_class=HTMLResponse)
    def forgot_form(request: Request):
        """Страница сброса забытого пароля по ключевому слову."""
        nonce = str(getattr(request.state, "nonce", "") or "")
        return HTMLResponse(login_layout(
            _forgot_body(), nonce, theme=_theme_of(request)
        ))

    @application.post("/forgot-password")
    async def forgot_save(request: Request):
        """Сброс пароля: логин, ключевое слово и новый пароль."""
        form = await request.form()
        login_text = str(form.get("login") or "").strip().lower()
        keyword = str(form.get("keyword") or "")
        new = str(form.get("new_password") or "")
        repeat = str(form.get("repeat_password") or "")
        nonce = str(getattr(request.state, "nonce", "") or "")
        error = ""
        if new != repeat:
            error = "Новый пароль и повтор не совпадают."
        else:
            try:
                await asyncio.to_thread(
                    auth.reset_password_by_keyword, login_text, keyword, new,
                    _client_address(request),
                )
            except CmdbError as exc:
                error = str(exc)
        if error:
            return HTMLResponse(
                login_layout(_forgot_body(error, login_text), nonce,
                             theme=_theme_of(request)),
                status_code=400,
            )
        return HTMLResponse(login_layout(
            _login_body("Пароль сброшен. Войдите с новым паролем."), nonce,
            theme=_theme_of(request),
        ))

    @application.post("/keyword")
    async def keyword_save(request: Request):
        """Пользователь задаёт своё ключевое слово для сброса пароля."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        keyword = str(form.get("keyword") or "")
        error = ""
        try:
            auth.set_reset_keyword(
                str(account["login"]), keyword, actor=str(account["login"])
            )
        except CmdbError as exc:
            error = str(exc)
        if error:
            return _page(
                request, account, "Смена пароля",
                _password_body(account, error), "/password", status=400,
            )
        return RedirectResponse("/password", status_code=303)

    @application.post("/logout")
    def logout(request: Request):
        """Выход отзывает сеанс на сервере, а не только чистит cookie."""
        token = request.cookies.get(settings.cookie_name)
        session = sessions.get(token)
        if session is not None:
            sessions.revoke(str(session["session_id"]))
            auth.register_logout(str(session["login"]), _client_address(request))
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(settings.cookie_name)
        return response

    @application.get("/password", response_class=HTMLResponse)
    def password_form(request: Request, error: str = ""):
        """Смена своего пароля. Обязательна при первом входе и после сброса."""
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        return _page(
            request, account, "Смена пароля", _password_body(account, error),
            "/password", "Пароль меняется только здесь, вход — с новым паролем.",
            status=400 if error else 200,
        )

    @application.post("/password")
    async def password_save(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        old = str(form.get("old_password") or "")
        new = str(form.get("new_password") or "")
        repeat = str(form.get("repeat_password") or "")
        forced = bool(account.get("must_change_password")
                      or account.get("password_expired"))
        error = ""
        if new != repeat:
            error = "Новый пароль и повтор не совпадают."
        else:
            try:
                auth.change_own_password(
                    str(account["login"]), "" if forced else old, new,
                    force=forced,
                    except_id=str(account.get("session_id") or ""),
                )
            except CmdbError as exc:
                error = str(exc)
        if error:
            return _page(
                request, account, "Смена пароля",
                _password_body(account, error), "/password", status=400,
            )
        return RedirectResponse("/search", status_code=303)

    @application.get("/security", response_class=HTMLResponse)
    def security_form(request: Request, error: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        return _page(request, account, "Моя безопасность",
                    _security_body(account, error), "/security",
                    "Управление двухфакторной аутентификацией.")

    @application.post("/security/setup")
    async def security_setup(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        login = str(account["login"])
        password = str(form.get("password") or "")
        code = str(form.get("code") or "")
        error = ""
        if not auth.verify_current_password(login, password):
            error = "Неверный текущий пароль."
        elif auth.totp_enabled(login) and not auth.verify_totp(login, code):
            error = "Неверный код 2FA."
        if error:
            return _page(request, account, "Моя безопасность",
                        _security_body(account, error=error),
                        "/security", status=400)
        result = auth.setup_totp(login)
        return _page(request, account, "Моя безопасность",
                    _security_body(account, secret=result["secret"],
                                   url=result["otpauth_url"]), "/security")

    @application.post("/security/confirm")
    async def security_confirm(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        login = str(account["login"])
        password = str(form.get("password") or "")
        error = ""
        if not auth.verify_current_password(login, password):
            error = "Неверный текущий пароль."
        elif auth.totp_enabled(login):
            # Пока старая 2FA ещё включена, нужен её действующий код.
            current = str(form.get("current_code") or form.get("old_code") or "")
            if not auth.verify_totp(login, current):
                error = "Неверный текущий код 2FA."
        if error:
            return _page(request, account, "Моя безопасность",
                        _security_body(account, error=error),
                        "/security", status=400)
        code = str(form.get("code") or form.get("new_code") or "")
        codes = auth.confirm_totp(login, code)
        if codes is None:
            return _page(request, account, "Моя безопасность",
                        _security_body(account, error="Неверный код"),
                        "/security", status=400)
        account["totp_enabled"] = 1
        return _page(request, account, "Моя безопасность",
                    _security_body(account, codes=codes), "/security")

    @application.post("/security/regenerate")
    async def security_regenerate(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        login = str(account["login"])
        password = str(form.get("password") or "")
        code = str(form.get("code") or "")
        error = ""
        if not auth.verify_current_password(login, password):
            error = "Неверный текущий пароль."
        elif auth.totp_enabled(login) and not auth.verify_totp(login, code):
            error = "Неверный код 2FA."
        if error:
            return _page(request, account, "Моя безопасность",
                        _security_body(account, error=error),
                        "/security", status=400)
        codes = auth.regenerate_recovery_codes(login)
        if codes is None:
            return _page(request, account, "Моя безопасность",
                        _security_body(account, error="Сначала включите 2FA."),
                        "/security", status=400)
        return _page(request, account, "Моя безопасность",
                    _security_body(account, codes=codes), "/security")

    @application.post("/security/disable")
    async def security_disable(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        form = await request.form()
        login = str(account["login"])
        password = str(form.get("password") or "")
        code = str(form.get("code") or "")
        error = ""
        if not auth.verify_current_password(login, password):
            error = "Неверный текущий пароль."
        elif auth.totp_enabled(login) and not auth.verify_totp(login, code):
            error = "Неверный код 2FA."
        if error:
            return _page(request, account, "Моя безопасность",
                        _security_body(account, error=error),
                        "/security", status=400)
        auth.disable_totp(login, actor=login)
        account["totp_enabled"] = 0
        return RedirectResponse("/security", status_code=303)

    @application.get("/theme")
    def theme_toggle(request: Request, next: str = "/overview",
                     theme: str = ""):
        """Переключает светлую и тёмную тему: выбор хранится в cookie."""
        current = _theme_of(request)
        target = next if next.startswith("/") and not next.startswith("//") else "/overview"
        if theme in ("light", "dark"):
            chosen = theme
        else:
            chosen = "dark" if current == "light" else "light"
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(
            "cmdb_theme", chosen,
            max_age=365 * 24 * 3600, samesite="lax", path="/",
        )
        return response

    # ------------------------------------------------------------------ #
    #  Обзор
    # ------------------------------------------------------------------ #

    from itsm.web import itsm as itsm_routes
    itsm_routes.register(application, config)
    return application


class _Server:
    """Приложение для uvicorn: база открывается при старте, не при импорте."""

    def __init__(self) -> None:
        self._app = None

    async def __call__(self, scope, receive, send):
        if self._app is None:
            self._app = create_app()
        await self._app(scope, receive, send)


#: Точка входа uvicorn: itsm.web.app:app
app = _Server()
