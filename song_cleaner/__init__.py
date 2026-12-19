from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, session
from werkzeug.exceptions import HTTPException

from .config import ConfigError, load_config
from .db import (
    DatabaseError,
    archive_default_songs,
    initialize_users_db,
    seed_workflow_rows,
    validate_source_databases,
)
from .routes import register_routes
from .rtf import RTFError
from .workflow import WorkflowError


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    if test_config is None:
        app.config.from_mapping(load_config())
    else:
        try:
            app.config.from_mapping(load_config())
        except ConfigError:
            pass
    if test_config:
        app.config.update(test_config)
        if "SONGCLASSIFICATION_DB_PATH" not in test_config:
            app.config.pop("SONGCLASSIFICATION_DB_PATH", None)

    required = (
        "SECRET_KEY",
        "USERS_DB_PATH",
        "SONGS_DB_PATH",
        "SONGWORDS_DB_PATH",
        "ADMIN_USERNAME",
        "ADMIN_INITIAL_PASSWORD",
    )
    missing = [key for key in required if not app.config.get(key)]
    if missing:
        raise ConfigError("Missing required configuration: " + ", ".join(missing))
    user_path = Path(app.config["USERS_DB_PATH"]).expanduser().resolve()
    source_paths = (
        Path(app.config["SONGS_DB_PATH"]).expanduser().resolve(),
        Path(app.config["SONGWORDS_DB_PATH"]).expanduser().resolve(),
    )
    default_songs_path = Path(
        app.config.get("DEFAULT_SONGS_DB_PATH")
        or source_paths[0].with_name("DefaultSongs.db")
    ).expanduser().resolve()
    default_words_path = Path(
        app.config.get("DEFAULT_SONGWORDS_DB_PATH")
        or source_paths[1].with_name("DefaultSongWords.db")
    ).expanduser().resolve()
    classification_db_path = Path(
        app.config.get("SONGCLASSIFICATION_DB_PATH")
        or source_paths[0].with_name("songclassification.db")
    ).expanduser().resolve()
    default_csv_path = Path(
        app.config.get("DEFAULT_SONGS_CSV_PATH")
        or Path(__file__).resolve().parents[1] / "default_easyworship_songs.csv"
    ).expanduser().resolve()
    if any(
        user_path == source_path
        or (
            user_path.exists()
            and source_path.exists()
            and os.path.samefile(user_path, source_path)
        )
        for source_path in source_paths
    ):
        raise ConfigError("Users.db must be a separate file from the EasyWorship databases.")
    database_paths = (
        user_path,
        *source_paths,
        default_songs_path,
        default_words_path,
        classification_db_path,
    )
    if len(set(database_paths)) != len(database_paths):
        raise ConfigError(
            "Users, source, archive, and song classification databases must all "
            "use different files."
        )

    app.config.update(
        DEFAULT_SONGS_DB_PATH=str(default_songs_path),
        DEFAULT_SONGWORDS_DB_PATH=str(default_words_path),
        DEFAULT_SONGS_CSV_PATH=str(default_csv_path),
        SONGCLASSIFICATION_DB_PATH=str(classification_db_path),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=1_048_576,
        JSON_SORT_KEYS=False,
    )
    if not app.config.get("TRUSTED_HOSTS"):
        app.config["TRUSTED_HOSTS"] = None
    app.secret_key = app.config["SECRET_KEY"]
    app.config["SESSION_COOKIE_SECURE"] = bool(app.config.get("SESSION_COOKIE_SECURE"))

    Path(app.config["USERS_DB_PATH"]).expanduser().resolve().parent.mkdir(
        parents=True, exist_ok=True
    )
    initialize_users_db(
        app.config["USERS_DB_PATH"],
        app.config["ADMIN_USERNAME"],
        app.config["ADMIN_INITIAL_PASSWORD"],
    )
    source_db_lock = threading.Lock()
    source_dbs_initialized = False

    def initialize_source_databases_if_available() -> bool:
        nonlocal source_dbs_initialized
        if source_dbs_initialized:
            return True
        if not all(path.exists() for path in source_paths):
            return False
        with source_db_lock:
            if source_dbs_initialized:
                return True
            if not validate_source_databases(
                app.config["SONGS_DB_PATH"], app.config["SONGWORDS_DB_PATH"]
            ):
                return False
            archived_count = archive_default_songs(
                app.config["USERS_DB_PATH"],
                app.config["SONGS_DB_PATH"],
                app.config["SONGWORDS_DB_PATH"],
                app.config["DEFAULT_SONGS_DB_PATH"],
                app.config["DEFAULT_SONGWORDS_DB_PATH"],
                app.config["DEFAULT_SONGS_CSV_PATH"],
            )
            if archived_count is not None:
                app.logger.info(
                    "Archived and removed %d default EasyWorship songs.", archived_count
                )
            seed_workflow_rows(
                app.config["USERS_DB_PATH"],
                app.config["SONGS_DB_PATH"],
                app.config["SONGWORDS_DB_PATH"],
            )
            source_dbs_initialized = True
            return True

    app.extensions["initialize_source_databases"] = (
        initialize_source_databases_if_available
    )
    if not initialize_source_databases_if_available():
        app.logger.warning(
            "EasyWorship databases are not both present yet; startup is continuing. "
            "The application will validate them and initialize workflow data when "
            "both files become available."
        )

    @app.before_request
    def initialize_late_mounted_databases():
        if request.endpoint not in {"health", "ready", "static"}:
            initialize_source_databases_if_available()

    @app.before_request
    def protect_state_changes() -> None:
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return
        token = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
        expected = session.get("_csrf_token")
        if not token or not expected or not __import__("hmac").compare_digest(
            token, expected
        ):
            if request.path.startswith("/api/"):
                return jsonify(error="Invalid CSRF token."), 400
            return "Invalid CSRF token.", 400

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
        )
        return response

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify(error=error.description), error.code
        return error

    @app.errorhandler(WorkflowError)
    def handle_workflow_error(error: WorkflowError):
        if request.path.startswith("/api/"):
            return jsonify(error=str(error)), error.status_code
        return str(error), error.status_code

    @app.errorhandler(RTFError)
    def handle_rtf_error(error: RTFError):
        if request.path.startswith("/api/"):
            return jsonify(error=str(error)), 422
        return str(error), 422

    @app.errorhandler(DatabaseError)
    def handle_database_error(error: DatabaseError):
        app.logger.warning("Database operation rejected: %s", error)
        if request.path.startswith("/api/"):
            return jsonify(error=str(error)), 500
        return "A database operation could not be completed.", 500

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        app.logger.exception("Unhandled application error")
        if request.path.startswith("/api/"):
            return jsonify(error="An unexpected server error occurred."), 500
        return "An unexpected server error occurred.", 500

    register_routes(app)
    return app
