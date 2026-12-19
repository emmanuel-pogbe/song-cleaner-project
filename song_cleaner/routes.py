from __future__ import annotations

import io
import secrets
import zipfile
from functools import wraps
from typing import Any, Callable

from flask import (
    Flask,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from .db import (
    DatabaseError,
    connect_users,
    create_database_backup,
    snapshot_databases,
)
from .rtf import RTFError
from .workflow import (
    WorkflowError,
    approve_review,
    authenticate,
    claim_batch,
    create_editor,
    dashboard_stats,
    list_admin_assignments,
    get_review,
    get_song,
    list_admin_songs,
    list_available,
    list_reviews,
    list_user_songs,
    list_users,
    request_changes,
    release_song,
    promote_editor,
    save_draft,
    set_user_active,
    submit_for_review,
    update_review_metadata,
)


def _settings() -> tuple[str, str, str, str]:
    config = current_app.config
    return (
        config["USERS_DB_PATH"],
        config["SONGS_DB_PATH"],
        config["SONGWORDS_DB_PATH"],
        config["BACKUP_DIR"],
    )


def _json_body() -> dict[str, Any]:
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise WorkflowError("Request body must be a JSON object.", 400)
    return value


def _api_user() -> dict[str, Any] | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    users_path = current_app.config["USERS_DB_PATH"]
    with connect_users(users_path) as conn:
        user = conn.execute(
            """SELECT id, username, role, active FROM users WHERE id = ?""",
            (int(user_id),),
        ).fetchone()
    if user is None or not user["active"]:
        session.clear()
        return None
    session["role"] = user["role"]
    session["username"] = user["username"]
    return {
        "id": int(user["id"]),
        "username": user["username"],
        "role": user["role"],
    }


def _login_required(view: Callable):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if _api_user() is None:
            if request.path.startswith("/api/"):
                return jsonify(error="Authentication required."), 401
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def _role_required(role: str):
    def decorate(view: Callable):
        @_login_required
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = _api_user()
            if user is None or user["role"] != role:
                if request.path.startswith("/api/"):
                    return jsonify(error="Insufficient permissions."), 403
                return "Forbidden", 403
            return view(*args, **kwargs)

        return wrapped

    return decorate


def _service_error(error: WorkflowError):
    return jsonify(error=str(error)), error.status_code


def register_routes(app: Flask) -> None:
    @app.get("/login")
    def login():
        if _api_user():
            return redirect(url_for("home"))
        session.setdefault("_csrf_token", secrets.token_urlsafe(32))
        return render_template("login.html")

    @app.post("/login")
    def login_post():
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        users_path, _, _, _ = _settings()
        user = authenticate(users_path, username, password)
        if user is None:
            session.setdefault("_csrf_token", secrets.token_urlsafe(32))
            return render_template(
                "login.html", error="Username or password is incorrect."
            ), 401
        session.clear()
        session.update(
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            _csrf_token=secrets.token_urlsafe(32),
        )
        return redirect(url_for("home"))

    @app.post("/signup")
    def signup_post():
        expected_code = current_app.config.get("SIGNUP_SECRET_CODE", "")
        signup_code = request.form.get("signup_code", "")
        if (
            not isinstance(expected_code, str)
            or not expected_code
            or not secrets.compare_digest(
                signup_code.encode("utf-8"), expected_code.encode("utf-8")
            )
        ):
            session.setdefault("_csrf_token", secrets.token_urlsafe(32))
            return render_template(
                "login.html",
                error="Oops... the sign-up code is incorrect. what's the best subunit in the world?",
                signup_open=True,
            ), 403

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        users_path, _, _, _ = _settings()
        try:
            user = create_editor(users_path, None, username, password)
        except WorkflowError as error:
            session.setdefault("_csrf_token", secrets.token_urlsafe(32))
            return render_template(
                "login.html", error=str(error), signup_open=True
            ), error.status_code

        session.clear()
        session.update(
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            _csrf_token=secrets.token_urlsafe(32),
        )
        return redirect(url_for("home"))

    @app.post("/logout")
    @_login_required
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    @_login_required
    def home():
        if session.get("role") == "admin":
            return redirect(url_for("admin_page"))
        return render_template("editor.html", user=_api_user())

    @app.get("/admin")
    @_role_required("admin")
    def admin_page():
        return render_template("admin.html", user=_api_user())

    @app.get("/api/me")
    @_login_required
    def me():
        return jsonify(user=_api_user())

    @app.get("/api/songs/available")
    @_role_required("editor")
    def available_songs():
        users_path, songs_path, words_path, _ = _settings()
        return jsonify(
            list_available(
                users_path,
                songs_path,
                words_path,
                classification_path=current_app.config[
                    "SONGCLASSIFICATION_DB_PATH"
                ],
            )
        )

    @app.post("/api/batches")
    @_role_required("editor")
    def claim_songs():
        body = _json_body()
        users_path, songs_path, words_path, _ = _settings()
        try:
            result = claim_batch(
                users_path,
                songs_path,
                words_path,
                int(session["user_id"]),
                body.get("size"),
                classification_path=current_app.config[
                    "SONGCLASSIFICATION_DB_PATH"
                ],
            )
        except WorkflowError as error:
            return _service_error(error)
        except RTFError as error:
            return jsonify(error=str(error)), 422
        return jsonify(result), 201

    @app.get("/api/my/songs")
    @_role_required("editor")
    def my_songs():
        users_path, songs_path, _, _ = _settings()
        return jsonify(
            songs=list_user_songs(
                users_path, songs_path, int(session["user_id"])
            )
        )

    @app.get("/api/songs/<int:song_id>")
    @_login_required
    def song_detail(song_id: int):
        users_path, songs_path, words_path, _ = _settings()
        try:
            result = get_song(
                users_path,
                songs_path,
                words_path,
                int(session["user_id"]),
                session.get("role", ""),
                song_id,
            )
        except WorkflowError as error:
            return _service_error(error)
        except (DatabaseError, RTFError) as error:
            current_app.logger.warning("Song load blocked: %s", error)
            return jsonify(error=str(error)), 422
        return jsonify(result)

    @app.put("/api/songs/<int:song_id>/draft")
    @_role_required("editor")
    def save_song_draft(song_id: int):
        body = _json_body()
        users_path, songs_path, words_path, _ = _settings()
        try:
            result = save_draft(
                users_path,
                songs_path,
                words_path,
                int(session["user_id"]),
                song_id,
                body.get("version"),
                body,
            )
        except WorkflowError as error:
            return _service_error(error)
        except (DatabaseError, RTFError) as error:
            current_app.logger.warning("Draft load failed: %s", error)
            return jsonify(error=str(error)), 422
        return jsonify(result)

    @app.post("/api/songs/<int:song_id>/submit")
    @_role_required("editor")
    def submit_song(song_id: int):
        body = _json_body()
        users_path, _, _, _ = _settings()
        try:
            result = submit_for_review(
                users_path,
                int(session["user_id"]),
                song_id,
                body.get("version"),
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(result), 201

    @app.get("/api/admin/reviews")
    @_role_required("admin")
    def admin_reviews():
        users_path, songs_path, _, _ = _settings()
        return jsonify(reviews=list_reviews(users_path, songs_path))

    @app.get("/api/admin/stats")
    @_role_required("admin")
    def admin_stats():
        users_path, _, _, _ = _settings()
        return jsonify(stats=dashboard_stats(users_path))

    @app.get("/api/admin/assignments")
    @_role_required("admin")
    def admin_assignments():
        users_path, songs_path, _, _ = _settings()
        return jsonify(assignments=list_admin_assignments(users_path, songs_path))

    @app.get("/api/admin/songs")
    @_role_required("admin")
    def admin_songs():
        users_path, songs_path, _, _ = _settings()
        status_filter = request.args.get("status", "all")
        allowed = {
            "all",
            "todo",
            "assigned",
            "in_progress",
            "in_review",
            "changes_requested",
            "approved",
            "unavailable",
        }
        if status_filter not in allowed:
            return jsonify(error="Invalid status filter."), 422
        try:
            page = int(request.args.get("page", "1"))
        except ValueError:
            return jsonify(error="Page must be a positive integer."), 422
        if page < 1:
            return jsonify(error="Page must be a positive integer."), 422
        try:
            result = list_admin_songs(
                users_path,
                songs_path,
                page=page,
                page_size=10,
                status=status_filter,
                search=request.args.get("q", ""),
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(result)

    @app.post("/api/admin/songs/<int:song_id>/release")
    @_role_required("admin")
    def release_assignment(song_id: int):
        body = _json_body()
        users_path, _, _, _ = _settings()
        try:
            result = release_song(
                users_path,
                int(session["user_id"]),
                song_id,
                body.get("discard_draft"),
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(result)

    @app.get("/api/admin/reviews/<int:review_id>")
    @_role_required("admin")
    def admin_review_detail(review_id: int):
        users_path, songs_path, words_path, _ = _settings()
        try:
            return jsonify(
                get_review(users_path, songs_path, words_path, review_id)
            )
        except WorkflowError as error:
            return _service_error(error)
        except (DatabaseError, RTFError) as error:
            current_app.logger.warning("Review load blocked: %s", error)
            return jsonify(error=str(error)), 422

    @app.patch("/api/admin/reviews/<int:review_id>")
    @_role_required("admin")
    def update_review(review_id: int):
        body = _json_body()
        users_path, _, _, _ = _settings()
        try:
            result = update_review_metadata(
                users_path,
                int(session["user_id"]),
                review_id,
                body.get("title"),
                body.get("author", ""),
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(result)

    @app.post("/api/admin/reviews/<int:review_id>/approve")
    @_role_required("admin")
    def approve_song(review_id: int):
        users_path, songs_path, words_path, _ = _settings()
        try:
            result = approve_review(
                users_path,
                songs_path,
                words_path,
                int(session["user_id"]),
                review_id,
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(result)

    @app.post("/api/admin/reviews/<int:review_id>/changes")
    @_role_required("admin")
    def request_song_changes(review_id: int):
        body = _json_body()
        users_path, _, _, _ = _settings()
        try:
            result = request_changes(
                users_path,
                int(session["user_id"]),
                review_id,
                body.get("feedback", ""),
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(result)

    @app.get("/api/admin/users")
    @_role_required("admin")
    def admin_users():
        users_path, _, _, _ = _settings()
        return jsonify(users=list_users(users_path))

    @app.post("/api/admin/users")
    @_role_required("admin")
    def create_admin_editor():
        body = _json_body()
        users_path, _, _, _ = _settings()
        try:
            result = create_editor(
                users_path,
                int(session["user_id"]),
                body.get("username"),
                body.get("password"),
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(user=result), 201

    @app.patch("/api/admin/users/<int:user_id>")
    @_role_required("admin")
    def update_editor(user_id: int):
        body = _json_body()
        users_path, _, _, _ = _settings()
        try:
            result = set_user_active(
                users_path,
                int(session["user_id"]),
                user_id,
                body.get("active"),
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(user=result)

    @app.post("/api/admin/users/<int:user_id>/promote")
    @_role_required("admin")
    def promote_admin(user_id: int):
        users_path, _, _, _ = _settings()
        try:
            result = promote_editor(
                users_path,
                int(session["user_id"]),
                user_id,
            )
        except WorkflowError as error:
            return _service_error(error)
        return jsonify(user=result)

    @app.get("/api/admin/export/databases.zip")
    @_role_required("admin")
    def export_databases():
        _, songs_path, words_path, _ = _settings()
        try:
            songs, words = snapshot_databases(songs_path, words_path)
        except (DatabaseError, OSError) as error:
            current_app.logger.exception("Database export failed")
            return jsonify(error="Could not create database export."), 500
        output = io.BytesIO()
        with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Songs.db", songs)
            archive.writestr("SongWords.db", words)
        output.seek(0)
        return send_file(
            output,
            mimetype="application/zip",
            as_attachment=True,
            download_name="easyworship-databases.zip",
            max_age=0,
        )

    @app.post("/api/admin/backups")
    @_role_required("admin")
    def backup_databases():
        _, songs_path, words_path, backup_root = _settings()
        try:
            backup_name = create_database_backup(
                songs_path, words_path, backup_root
            )
        except (DatabaseError, OSError):
            current_app.logger.exception("Database backup failed")
            return jsonify(error="Could not create database backup."), 500
        return jsonify(backup=backup_name), 201

    @app.get("/healthz")
    def health():
        return jsonify(status="ok")

    @app.get("/readyz")
    def ready():
        users_path, songs_path, words_path, _ = _settings()
        try:
            initialize_source_databases = current_app.extensions[
                "initialize_source_databases"
            ]
            if not initialize_source_databases():
                return jsonify(
                    status="not_ready",
                    reason="Both EasyWorship database files must be present.",
                ), 503
            with connect_users(users_path) as conn:
                conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            from .db import connect_songs, connect_words

            with connect_songs(songs_path, read_only=True) as conn:
                conn.execute("SELECT 1 FROM song LIMIT 1").fetchone()
            with connect_words(words_path, read_only=True) as conn:
                conn.execute("SELECT 1 FROM word LIMIT 1").fetchone()
        except Exception:
            current_app.logger.exception("Readiness check failed")
            return jsonify(status="not_ready"), 503
        return jsonify(status="ready")
