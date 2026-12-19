from __future__ import annotations

import os
import re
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
        "ADMIN_USERNAME": "ADMIN_USERNAME",
        "ADMIN_INITIAL_PASSWORD": "ADMIN_INITIAL_PASSWORD",
    }
    admin_username = env.get("ADMIN_USERNAME") or env.get("ADMIN_LOGIN_NUMBER")
    missing = [
        env_name
        for key, env_name in names.items()
        if key != "ADMIN_USERNAME" and not env.get(env_name)
    ]
    if not admin_username:
        missing.append("ADMIN_USERNAME")
    if missing:
        raise ConfigError(
            "Set the required environment variables: " + ", ".join(missing)
        )
    if len(env["FLASK_SECRET_KEY"]) < 32:
        raise ConfigError("FLASK_SECRET_KEY must contain at least 32 characters.")
    if not re.fullmatch(r"[A-Za-z0-9]{4,32}", admin_username):
        raise ConfigError(
            "ADMIN_USERNAME must be 4 to 32 alphanumeric characters."
        )
    if len(env["ADMIN_INITIAL_PASSWORD"]) < 4:
        raise ConfigError("ADMIN_INITIAL_PASSWORD must be at least 4 characters.")

    app_env = env.get("APP_ENV", "development").lower()
    secure_cookie = _bool(env.get("SESSION_COOKIE_SECURE", "true" if app_env == "production" else "false"))
    config: dict[str, object] = {}
    for key, value in names.items():
        if key == "ADMIN_USERNAME":
            config[key] = admin_username
        elif key.endswith("_PATH"):
            config[key] = str(Path(env[value]).expanduser().resolve())
        else:
            config[key] = env[value]
    config.update(
        APP_ENV=app_env,
        DEBUG=_bool(env.get("FLASK_DEBUG", "false")),
        SONGCLASSIFICATION_DB_PATH=(
            str(
                Path(env["SONGCLASSIFICATION_DB_PATH"])
                .expanduser()
                .resolve()
            )
            if env.get("SONGCLASSIFICATION_DB_PATH")
            else None
        ),
        SIGNUP_SECRET_CODE=env.get("SIGNUP_SECRET_CODE", ""),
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
