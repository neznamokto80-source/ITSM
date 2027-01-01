"""Версия и имя продукта ITSM."""
APP_NAME = "ITSM"
APP_VERSION = "1.0.0"
APP_VERSION_LABEL = f"v{APP_VERSION}"


def app_title(module: str = "") -> str:
    return f"{module} {APP_NAME}".strip()
