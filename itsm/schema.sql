-- Схема базы ITSM (itsm.db). Собрана из ядра CMDB v3.26.5 (схема v39) плюс справочники и статистика ITSM.
CREATE TABLE audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name   TEXT NOT NULL,
    business_key TEXT NOT NULL,
    action       TEXT NOT NULL,   
    changed_at   TEXT NOT NULL,
    changed_by   TEXT NOT NULL,
    details      TEXT,            
    device_id    INTEGER          
);

CREATE TABLE app_sessions (
    session_id  TEXT PRIMARY KEY,
    user_login  TEXT NOT NULL,
    host_name   TEXT NOT NULL DEFAULT '',
    started_at  TEXT NOT NULL,
    heartbeat   TEXT NOT NULL
);

CREATE TABLE schema_version (version INTEGER NOT NULL, app_version TEXT);

CREATE TABLE web_sessions (
    session_id  TEXT PRIMARY KEY,
    login       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    address     TEXT,
    user_agent  TEXT,
    csrf_token  TEXT NOT NULL DEFAULT '',
    revoked     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE login_attempts (
    attempt_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    login        TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    address      TEXT,
    result       TEXT NOT NULL,
    reason       TEXT
);

CREATE TABLE auth_events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    actor       TEXT,
    target      TEXT,
    address     TEXT,
    details     TEXT
);

CREATE TABLE password_history (
    history_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    login         TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    algorithm     TEXT NOT NULL DEFAULT 'pbkdf2_sha256',
    iterations    INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

CREATE TABLE departments (
    department_id INTEGER PRIMARY KEY,
    parent_id     INTEGER,
    code          TEXT NOT NULL,
    name          TEXT NOT NULL,
    deleted       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE locations (
    location_id   INTEGER PRIMARY KEY,
    parent_id     INTEGER,
    location_type TEXT NOT NULL DEFAULT 'room',
    name          TEXT NOT NULL,
    deleted       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE assignment_groups (
    group_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL,
    description         TEXT,
    support_line        TEXT NOT NULL DEFAULT '',
    default_sla_rule_id INTEGER,
    deleted             INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE assignment_group_members (
    group_id    INTEGER NOT NULL,
    app_user_id INTEGER NOT NULL,
    is_lead     INTEGER NOT NULL DEFAULT 0,
    UNIQUE (group_id, app_user_id)
);

CREATE TABLE sla_rules (
    rule_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_type        TEXT NOT NULL,
    priority           TEXT NOT NULL,
    response_minutes   INTEGER NOT NULL,
    resolution_minutes INTEGER NOT NULL,
    active             INTEGER NOT NULL DEFAULT 1,
    description        TEXT NOT NULL DEFAULT '',
    UNIQUE (ticket_type, priority)
);

CREATE TABLE ticket_counters (
    ticket_type TEXT PRIMARY KEY,
    last_number INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE tickets_data (
    row_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id           INTEGER NOT NULL,
    ticket_number       TEXT NOT NULL,
    ticket_type         TEXT NOT NULL
                        CHECK (ticket_type IN ('interaction','incident','change')),
    title               TEXT NOT NULL,
    description         TEXT,
    status              TEXT NOT NULL DEFAULT 'new',
    priority            TEXT NOT NULL DEFAULT 'medium',
    requester_user_id   INTEGER,
    assignment_group_id INTEGER,
    cartridge_id        INTEGER,
    assignee_app_user_id INTEGER,
    parent_ticket_id    INTEGER,
    sla_due_at          TEXT,
    sla_paused_at       TEXT,
    resolution_summary  TEXT,
    change_risk         TEXT,
    rollback_plan       TEXT,
    requester_fio       TEXT,
    requester_login     TEXT,
    created_by          TEXT NOT NULL,
    valid_from          TEXT NOT NULL,
    valid_to            TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE TABLE ticket_devices_data (
    row_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  INTEGER NOT NULL,
    device_id  INTEGER NOT NULL,
    valid_from TEXT NOT NULL,
    valid_to   TEXT,
    device_title TEXT,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE TABLE ticket_activities (
    activity_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id     INTEGER NOT NULL,
    activity_type TEXT NOT NULL,
    author_login  TEXT NOT NULL,
    message       TEXT,
    created_at    TEXT NOT NULL,
    is_public     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE service_catalog_items (
    item_id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    code                      TEXT NOT NULL UNIQUE,
    name                      TEXT NOT NULL,
    category                  TEXT,
    description               TEXT,
    assignment_group_id       INTEGER,
    priority                  TEXT NOT NULL DEFAULT 'medium',
    auto_escalate_to_incident INTEGER NOT NULL DEFAULT 0,
    active                    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE attachments (
    attachment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity        TEXT NOT NULL,
    entity_key    TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    stored_name   TEXT NOT NULL UNIQUE,
    caption       TEXT,
    size          INTEGER,
    created_at    TEXT NOT NULL,
    created_by    TEXT
, av_status TEXT NOT NULL DEFAULT 'pending', av_checked_at TEXT, av_details TEXT);

CREATE TABLE "app_users" ( id INTEGER PRIMARY KEY AUTOINCREMENT, login TEXT NOT NULL UNIQUE, full_name TEXT, department TEXT, role TEXT NOT NULL DEFAULT 'viewer' CHECK (role IN ('admin','editor','viewer','requester')), password_hash TEXT NOT NULL, password_salt TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, last_login TEXT, must_change_password INTEGER NOT NULL DEFAULT 0, password_changed_at TEXT, failed_count INTEGER NOT NULL DEFAULT 0, locked_until TEXT, password_algo TEXT NOT NULL DEFAULT 'pbkdf2_sha256', password_iterations INTEGER NOT NULL DEFAULT 0, reset_keyword_hash TEXT, reset_keyword_salt TEXT, allow_admin_reset INTEGER NOT NULL DEFAULT 1, user_id INTEGER, totp_enabled INTEGER NOT NULL DEFAULT 0, totp_secret TEXT, totp_confirmed_at TEXT, totp_failed_count INTEGER NOT NULL DEFAULT 0, totp_locked_until TEXT);

CREATE TABLE user_recovery_codes (
            code_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            login      TEXT NOT NULL,
            code_hash  TEXT NOT NULL,
            used       INTEGER NOT NULL DEFAULT 0,
            used_at    TEXT,
            created_at TEXT NOT NULL DEFAULT ''
        );

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'critical', 240, 240, 1, 'Критический инцидент: полная недоступность сервиса или массовый сбой; реакция и решение 4 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'high', 240, 480, 1, 'Высокий инцидент: важный сервис сильно нарушен; реакция 4 ч, решение 8 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'medium', 480, 1440, 1, 'Средний инцидент: сбой у одного пользователя или некритичной функции; реакция 8 ч, решение 24 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('incident', 'low', 1440, 2880, 1, 'Низкий инцидент: неудобство без потери работы; реакция 24 ч, решение 48 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'critical', 120, 480, 1, 'Критическое обращение: срочная заявка с остановкой работы; реакция 2 ч, решение 8 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'high', 120, 480, 1, 'Высокое обращение: срочная заявка; реакция 2 ч, решение 8 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'medium', 120, 480, 1, 'Обычное обращение: плановая заявка или вопрос; реакция 2 ч, решение 8 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('interaction', 'low', 240, 480, 1, 'Низкое обращение: несрочный запрос; реакция 4 ч, решение 8 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'critical', 240, 4320, 1, 'Критическое изменение: аварийные работы с максимальным риском; согласование 4 ч, решение 72 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'high', 240, 4320, 1, 'Высокое изменение: работы с высоким риском; согласование 4 ч, решение 72 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'medium', 240, 4320, 1, 'Среднее изменение: плановые работы; согласование 4 ч, решение 72 ч.');

INSERT OR IGNORE INTO sla_rules(ticket_type, priority, response_minutes, resolution_minutes, active, description) VALUES ('change', 'low', 480, 4320, 1, 'Низкое изменение: безопасные работы; согласование 8 ч, решение 72 ч.');

INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('request', 'Заявка на обслуживание', 'Общие', 'Вопрос или заявка на работу с техникой', NULL, 'medium', 0, 1);

INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('incident', 'Не работает техника', 'Инциденты', 'Оборудование или программа не работают', NULL, 'high', 1, 1);

INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('password-reset', 'Сброс пароля', 'Доступ', 'Сброс или восстановление пароля учётной записи', NULL, 'medium', 0, 1);

INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('hardware-failure', 'Неработоспособность техники', 'Инциденты', 'Техника или программа не работает', NULL, 'high', 1, 1);

INSERT OR IGNORE INTO service_catalog_items(code, name, category, description, assignment_group_id, priority, auto_escalate_to_incident, active) VALUES ('cartridge-replacement', 'Замена картриджа', 'Расходные материалы', 'Замена картриджа в принтере', NULL, 'medium', 0, 1);

CREATE INDEX ix_audit_key
    ON audit_log(table_name, business_key, changed_at DESC);

CREATE INDEX ix_audit_time
    ON audit_log(changed_at DESC);

CREATE INDEX ix_app_sessions_heartbeat
    ON app_sessions(heartbeat DESC);

CREATE INDEX ix_web_sessions_login
    ON web_sessions(login);

CREATE INDEX ix_web_sessions_expires
    ON web_sessions(expires_at);

CREATE INDEX ix_login_attempts_login
    ON login_attempts(login, attempted_at DESC);

CREATE INDEX ix_auth_events_time
    ON auth_events(occurred_at DESC);

CREATE INDEX ix_auth_events_target
    ON auth_events(target, occurred_at DESC);

CREATE INDEX ix_password_history_login
    ON password_history(login, created_at DESC);

CREATE INDEX ix_departments_parent ON departments(parent_id);

CREATE INDEX ix_locations_parent ON locations(parent_id);

CREATE UNIQUE INDEX ux_tickets_number_active
    ON tickets_data(ticket_number) WHERE valid_to IS NULL;

CREATE INDEX ix_tickets_type
    ON tickets_data(ticket_type, valid_to);

CREATE INDEX ix_tickets_parent
    ON tickets_data(parent_ticket_id, valid_to);

CREATE UNIQUE INDEX ux_ticket_devices_active
    ON ticket_devices_data(ticket_id, device_id) WHERE valid_to IS NULL;

CREATE INDEX ix_ticket_devices_device
    ON ticket_devices_data(device_id, valid_to);

CREATE INDEX ix_ticket_activities_ticket
    ON ticket_activities(ticket_id, created_at);

CREATE INDEX ix_attachments_entity
    ON attachments(entity, entity_key);

CREATE INDEX ix_audit_device ON audit_log(device_id, changed_at DESC);

CREATE INDEX ix_user_recovery_codes_login
            ON user_recovery_codes(login, used);

CREATE TABLE IF NOT EXISTS people (
    user_id INTEGER PRIMARY KEY,
    login TEXT,
    fio TEXT,
    department TEXT,
    position TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS devices (
    device_id INTEGER PRIMARY KEY,
    device_type TEXT,
    name TEXT,
    model TEXT,
    serial_no TEXT,
    inventory_no TEXT,
    owner TEXT,
    workplace TEXT,
    valid_to TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS workplaces (
    id INTEGER PRIMARY KEY,
    name TEXT,
    department TEXT,
    location TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS itsm_user_stats (
    user_id INTEGER PRIMARY KEY,
    total_tickets INTEGER NOT NULL DEFAULT 0,
    active_tickets INTEGER NOT NULL DEFAULT 0,
    past_tickets INTEGER NOT NULL DEFAULT 0,
    last_ticket_number TEXT,
    last_ticket_at TEXT
);

CREATE TABLE IF NOT EXISTS itsm_device_stats (
    device_id INTEGER PRIMARY KEY,
    total_tickets INTEGER NOT NULL DEFAULT 0,
    active_tickets INTEGER NOT NULL DEFAULT 0,
    last_ticket_number TEXT,
    last_ticket_at TEXT
);

CREATE TABLE IF NOT EXISTS itsm_group_stats (
    group_id INTEGER PRIMARY KEY,
    group_name TEXT,
    department TEXT,
    active_tickets INTEGER NOT NULL DEFAULT 0,
    closed_tickets INTEGER NOT NULL DEFAULT 0,
    overdue_tickets INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS itsm_period_stats (
    period TEXT PRIMARY KEY,
    created_count INTEGER NOT NULL DEFAULT 0,
    closed_count INTEGER NOT NULL DEFAULT 0,
    active_count INTEGER NOT NULL DEFAULT 0
);

-- Совместимые объекты: справочники и связи ядра в копии ITSM.
CREATE TABLE IF NOT EXISTS user_equipment_data (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    device_id INTEGER NOT NULL,
    valid_from TEXT,
    valid_to TEXT
);

CREATE TABLE IF NOT EXISTS workplaces_data (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_id INTEGER,
    user_id INTEGER,
    code_attr_id INTEGER,
    valid_from TEXT,
    valid_to TEXT
);

CREATE TABLE IF NOT EXISTS attr_workplace_code (
    id INTEGER PRIMARY KEY,
    value_text TEXT
);

CREATE TABLE IF NOT EXISTS workplace_equipment_data (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    workplace_id INTEGER NOT NULL,
    device_id INTEGER NOT NULL,
    valid_from TEXT,
    valid_to TEXT
);

CREATE TABLE IF NOT EXISTS workplace_users (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    workplace_code TEXT
);

CREATE VIEW IF NOT EXISTS users AS
    SELECT user_id, login, fio, department, position, updated_at, NULL AS valid_to
    FROM people;

CREATE VIEW IF NOT EXISTS users_data AS
    SELECT user_id, user_id AS login_attr_id, NULL AS valid_to FROM people;

CREATE VIEW IF NOT EXISTS attr_login AS
    SELECT user_id AS id, login AS value_text FROM people;

CREATE VIEW IF NOT EXISTS devices_data AS
    SELECT device_id, valid_to FROM devices;

CREATE VIEW IF NOT EXISTS tickets AS
    SELECT t.row_id, t.ticket_id, t.ticket_number, t.ticket_type, t.title,
           t.description, t.status, t.priority, t.requester_user_id,
           t.requester_login AS requester_login, t.requester_fio AS requester_fio,
           t.assignment_group_id, g.code AS assignment_group_code,
           g.name AS assignment_group_name,
           t.cartridge_id,
           t.assignee_app_user_id, au.login AS assignee_login,
           t.parent_ticket_id, pt.ticket_number AS parent_ticket_number,
           t.sla_due_at, t.sla_paused_at, t.resolution_summary,
           t.change_risk, t.rollback_plan, t.created_by,
           t.valid_from, t.valid_to
    FROM tickets_data t
    LEFT JOIN assignment_groups g ON g.group_id = t.assignment_group_id
    LEFT JOIN app_users au ON au.id = t.assignee_app_user_id
    LEFT JOIN tickets_data pt ON pt.ticket_id = t.parent_ticket_id
         AND pt.valid_to IS NULL;

CREATE VIEW IF NOT EXISTS ticket_devices AS
    SELECT td.row_id, td.ticket_id, t.ticket_number, td.device_id,
           dc.device_type, dc.inventory_no, td.device_title AS name,
           td.valid_from, td.valid_to
    FROM ticket_devices_data td
    LEFT JOIN tickets_data t ON t.ticket_id = td.ticket_id
         AND t.valid_to IS NULL
    LEFT JOIN devices dc ON dc.device_id = td.device_id;
