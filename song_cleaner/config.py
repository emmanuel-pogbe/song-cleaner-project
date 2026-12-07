from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping
from dotenv import load_dotenv

load_dotenv()


class ConfigError(ValueError):
    pass


def load_config(environ: Mapping[str, str] | None = None) -> dict[str, object]:
    env = os.environ if environ is None else environ
    names = {
        "SECRET_KEY": "FLASK_SECRET_KEY",
        "USERS_DB_PATH": "USERS_DB_PATH",
        "SONGS_DB_PATH": "SONGS_DB_PATH",
        "SONGWORDS_DB_PATH": "SONGWORDS_DB_PATH",
        "ADMIN_LOGIN_NUMBER": "ADMIN_LOGIN_NUMBER",
        "ADMIN_INITIAL_PASSWORD": "ADMIN_INITIAL_PASSWORD",
    }
    missing = [env_name for env_name in names.values() if not env.get(env_name)]
    if missing:
        raise ConfigError(
            "Set the required environment variables: " + ", ".join(missing)
        )
    if len(env["FLASK_SECRET_KEY"]) < 3:
        raise ConfigError("FLASK_SECRET_KEY must contain at least 32 characters.")
    login_number = env["ADMIN_LOGIN_NUMBER"]
    if not login_number.isdigit():
        raise ConfigError("ADMIN_LOGIN_NUMBER must contain only digits.")
    if len(env["ADMIN_INITIAL_PASSWORD"]) < 3:
        raise ConfigError("ADMIN_INITIAL_PASSWORD must be at least 12 characters.")

    app_env = env.get("APP_ENV", "development").lower()
    secure_cookie = _bool(env.get("SESSION_COOKIE_SECURE", "true" if app_env == "production" else "false"))
    config: dict[str, object] = {
        key: str(Path(env[value]).expanduser().resolve())
        if key.endswith("_PATH")
        else env[value]
        for key, value in names.items()
    }
    config.update(
        APP_ENV=app_env,
        DEBUG=_bool(env.get("FLASK_DEBUG", "false")),
        HOST=env.get("HOST", "127.0.0.1"),
        PORT=_positive_int(env.get("PORT", "8000"), "PORT"),
        SESSION_COOKIE_SECURE=secure_cookie,
        TRUSTED_HOSTS=[
            host.strip()
            for host in env.get("TRUSTED_HOSTS", "").split(",")
            if host.strip()
        ],
        BACKUP_DIR=str(
            Path(env.get("BACKUP_DIR", "./var/backups")).expanduser().resolve()
        ),
    )
    return config


def _bool(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"Expected a boolean setting, got {value!r}.")


def _positive_int(value: str, name: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a positive integer.") from exc
    if number < 1:
        raise ConfigError(f"{name} must be a positive integer.")
    return number
