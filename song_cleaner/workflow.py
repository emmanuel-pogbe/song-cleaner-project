from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from werkzeug.security import generate_password_hash

from .db import (
    DatabaseError,
    approve_source_update,
    connect_songs,
    connect_users,
    list_catalog,
    load_source_song,
    utc_now,
)
from .rtf import RTFError, normalize_content, public_content


MAX_ACTIVE_EDITOR_SONGS = 50


class WorkflowError(RuntimeError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


SONG_UNAVAILABLE_MESSAGE = (
    "This song is no longer available. Reload the page to update your list."
)


def _audit(
    conn: sqlite3.Connection,
    actor_id: int | None,
    action: str,
    song_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """INSERT INTO audit_log(actor_id, action, song_id, details_json, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (
            actor_id,
            action,
            song_id,
            json.dumps(details or {}, ensure_ascii=False),
            utc_now(),
        ),
    )


def authenticate(
    users_path: str, username: str, password: str
) -> dict[str, Any] | None:
    from werkzeug.security import check_password_hash

    conn = connect_users(users_path)
    try:
        user = conn.execute(
            """SELECT id, username, password_hash, role, active
               FROM users WHERE username = ?""",
            (username,),
        ).fetchone()
        if (
            user is None
            or not user["active"]
            or not check_password_hash(user["password_hash"], password)
        ):
            return None
        return {
            "id": int(user["id"]),
            "username": user["username"],
            "role": user["role"],
        }
    finally:
        conn.close()


def list_available(
    users_path: str,
    songs_path: str,
    words_path: str,
    limit: int = 20,
    classification_path: str | None = None,
) -> dict[str, Any]:
    catalog = list_catalog(songs_path, words_path, classification_path)
    conn = connect_users(users_path)
    try:
        ready = {
            row["song_id"]
            for row in conn.execute(
                "SELECT song_id FROM song_workflow WHERE status = 'todo'"
            )
        }
    finally:
        conn.close()
    available = [row for row in catalog if row["song_id"] in ready]
    return {"count": len(available), "songs": available[:limit]}


def claim_batch(
    users_path: str,
    songs_path: str,
    words_path: str,
    user_id: int,
    size: int,
    classification_path: str | None = None,
) -> dict[str, Any]:
    if isinstance(size, bool) or size not in {10, 20, 30}:
        raise WorkflowError("Batch size must be 10, 20, or 30.", 422)
    catalog = list_catalog(songs_path, words_path, classification_path)
    source_ids = [row["song_id"] for row in catalog]
    source_by_id = {row["song_id"]: row for row in catalog}
    conn = connect_users(users_path)
    now = utc_now()
    claimed: list[int] = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        active_count = int(
            conn.execute(
                """SELECT COUNT(*) FROM song_workflow
                   WHERE assigned_user_id = ?
                     AND status IN ('assigned', 'in_progress', 'changes_requested')""",
                (user_id,),
            ).fetchone()[0]
        )
        remaining_capacity = MAX_ACTIVE_EDITOR_SONGS - active_count
        if remaining_capacity <= 0:
            raise WorkflowError(
                "You already have 50 songs to do. Finish or submit some before claiming more.",
                409,
            )
        claim_limit = min(size, remaining_capacity)
        cursor = conn.execute(
            """INSERT INTO batches(user_id, requested_size, status, created_at)
               VALUES (?, ?, 'active', ?)""",
            (user_id, size, now),
        )
        batch_id = int(cursor.lastrowid)
        for song_id in source_ids:
            if len(claimed) >= claim_limit:
                break
            updated = conn.execute(
                """UPDATE song_workflow
                   SET status = 'assigned', assigned_user_id = ?, batch_id = ?,
                       assigned_at = ?, submitted_at = NULL, updated_at = ?,
                       version = version + 1
                   WHERE song_id = ? AND status = 'todo'""",
                (user_id, batch_id, now, now, song_id),
            )
            if updated.rowcount == 1:
                claimed.append(song_id)
        if not claimed:
            conn.rollback()
            raise WorkflowError("There are no available songs to claim.", 409)
        _audit(
            conn,
            user_id,
            "batch_claimed",
            details={"batch_id": batch_id, "requested": size, "claimed": len(claimed)},
        )
        conn.commit()
        return {
            "batch_id": batch_id,
            "requested_size": size,
            "claimed_count": len(claimed),
            "songs": [source_by_id[song_id] for song_id in claimed],
        }
    except WorkflowError:
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_user_songs(users_path: str, songs_path: str, user_id: int) -> list[dict[str, Any]]:
    conn = connect_users(users_path)
    try:
        rows = conn.execute(
            """SELECT song_id, status, batch_id, assigned_at, submitted_at, version
               FROM song_workflow
               WHERE assigned_user_id = ?
               ORDER BY CASE status
                   WHEN 'in_progress' THEN 0
                   WHEN 'changes_requested' THEN 1
                   WHEN 'assigned' THEN 2
                   WHEN 'in_review' THEN 3
                   WHEN 'approved' THEN 4 ELSE 5 END,
                   assigned_at DESC, song_id""",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()
    with connect_songs(songs_path, read_only=True) as songs:
        metadata = {
            int(row["rowid"]): {
                "title": row["title"] or "",
                "author": row["author"] or "",
            }
            for row in songs.execute("SELECT rowid, title, author FROM song")
        }
    return [
        {
            "song_id": int(row["song_id"]),
            **metadata.get(int(row["song_id"]), {"title": "", "author": ""}),
            "status": row["status"],
            "batch_id": row["batch_id"],
            "assigned_at": row["assigned_at"],
            "submitted_at": row["submitted_at"],
            "version": row["version"],
        }
        for row in rows
    ]


def get_song(
    users_path: str,
    songs_path: str,
    words_path: str,
    user_id: int,
    role: str,
    song_id: int,
) -> dict[str, Any]:
    conn = connect_users(users_path)
    try:
        workflow = conn.execute(
            """SELECT workflow.status, workflow.assigned_user_id, workflow.version,
                      CASE WHEN workflow.status = 'changes_requested' THEN (
                          SELECT reviews.feedback FROM reviews
                          WHERE reviews.song_id = workflow.song_id
                            AND reviews.decision = 'changes_requested'
                          ORDER BY reviews.id DESC LIMIT 1
                      ) END AS feedback
               FROM song_workflow AS workflow WHERE workflow.song_id = ?""",
            (song_id,),
        ).fetchone()
        if workflow is None:
            raise WorkflowError(SONG_UNAVAILABLE_MESSAGE, 404)
        if role != "admin" and workflow["assigned_user_id"] != user_id:
            raise WorkflowError(SONG_UNAVAILABLE_MESSAGE, 404)
        draft = conn.execute(
            "SELECT content_json, source_token, version FROM drafts WHERE song_id = ?",
            (song_id,),
        ).fetchone()
    finally:
        conn.close()
    source = load_source_song(songs_path, words_path, song_id)
    if source is None:
        raise WorkflowError(SONG_UNAVAILABLE_MESSAGE, 404)
    content = (
        json.loads(draft["content_json"])
        if draft and workflow["status"] != "approved"
        else source["content"]
    )
    if (
        draft
        and workflow["status"] != "approved"
        and draft["source_token"] != source["source_token"]
    ):
        raise WorkflowError(
            "The EasyWorship source changed since this draft was started.", 409
        )
    return {
        "song_id": song_id,
        "status": workflow["status"],
        "feedback": workflow["feedback"],
        "version": int(draft["version"]) if draft else 0,
        "source_token": source["source_token"],
        "content": public_content(content),
    }


def save_draft(
    users_path: str,
    songs_path: str,
    words_path: str,
    user_id: int,
    song_id: int,
    expected_version: Any,
    incoming: Any,
) -> dict[str, Any]:
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise WorkflowError("Draft version must be an integer.", 422)
    conn = connect_users(users_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        workflow = conn.execute(
            """SELECT status, assigned_user_id FROM song_workflow WHERE song_id = ?""",
            (song_id,),
        ).fetchone()
        if workflow is None or workflow["assigned_user_id"] != user_id:
            raise WorkflowError(SONG_UNAVAILABLE_MESSAGE, 404)
        if workflow["status"] not in {"assigned", "in_progress", "changes_requested"}:
            raise WorkflowError("This song is not open for editing.", 409)
        current = conn.execute(
            """SELECT content_json, source_token, version, editor_id
               FROM drafts WHERE song_id = ?""",
            (song_id,),
        ).fetchone()
        actual_version = int(current["version"]) if current else 0
        if expected_version != actual_version:
            raise WorkflowError("Draft changed in another session; reload it.", 409)
        source = load_source_song(songs_path, words_path, song_id)
        if source is None:
            raise WorkflowError(SONG_UNAVAILABLE_MESSAGE, 404)
        if current and current["source_token"] != source["source_token"]:
            raise WorkflowError(
                "The EasyWorship source changed since this draft was started.", 409
            )
        base_content = json.loads(current["content_json"]) if current else source["content"]
        try:
            content = normalize_content(incoming, base_content)
        except RTFError as exc:
            raise WorkflowError(str(exc), 422) from exc
        version = actual_version + 1
        now = utc_now()
        if current:
            conn.execute(
                """UPDATE drafts SET content_json = ?, source_token = ?,
                       version = ?, updated_at = ?, editor_id = ?
                   WHERE song_id = ? AND version = ?""",
                (
                    json.dumps(content, ensure_ascii=False),
                    source["source_token"],
                    version,
                    now,
                    user_id,
                    song_id,
                    actual_version,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO drafts
                   (song_id, editor_id, content_json, source_token, version, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    song_id,
                    user_id,
                    json.dumps(content, ensure_ascii=False),
                    source["source_token"],
                    version,
                    now,
                ),
            )
        conn.execute(
            """UPDATE song_workflow
               SET status = 'in_progress', updated_at = ?, version = version + 1
               WHERE song_id = ?""",
            (now, song_id),
        )
        _audit(conn, user_id, "draft_saved", song_id, {"draft_version": version})
        conn.commit()
        return {
            "song_id": song_id,
            "version": version,
            "saved_at": now,
            "content": public_content(content),
        }
    except WorkflowError:
        conn.rollback()
        raise
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise WorkflowError("Could not save this draft.", 409) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def submit_for_review(
    users_path: str,
    user_id: int,
    song_id: int,
    expected_version: Any,
) -> dict[str, Any]:
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise WorkflowError("Draft version must be an integer.", 422)
    conn = connect_users(users_path)
    now = utc_now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        workflow = conn.execute(
            """SELECT status, assigned_user_id FROM song_workflow WHERE song_id = ?""",
            (song_id,),
        ).fetchone()
        if workflow is None or workflow["assigned_user_id"] != user_id:
            raise WorkflowError(SONG_UNAVAILABLE_MESSAGE, 404)
        if workflow["status"] not in {"in_progress", "changes_requested"}:
            raise WorkflowError("This song cannot be submitted in its current state.", 409)
        draft = conn.execute(
            """SELECT content_json, source_token, version FROM drafts
               WHERE song_id = ? AND editor_id = ?""",
            (song_id, user_id),
        ).fetchone()
        if draft is None:
            raise WorkflowError("Save a draft before submitting it.", 409)
        if draft["version"] != expected_version:
            raise WorkflowError("Draft changed in another session; reload it.", 409)
        cursor = conn.execute(
            """INSERT INTO reviews
               (song_id, editor_id, draft_version, content_json, decision, submitted_at)
               VALUES (?, ?, ?, ?, 'submitted', ?)""",
            (
                song_id,
                user_id,
                draft["version"],
                draft["content_json"],
                now,
            ),
        )
        review_id = int(cursor.lastrowid)
        conn.execute(
            """UPDATE song_workflow
               SET status = 'in_review', submitted_at = ?, updated_at = ?,
                   version = version + 1
               WHERE song_id = ?""",
            (now, now, song_id),
        )
        _audit(conn, user_id, "song_submitted", song_id, {"review_id": review_id})
        conn.commit()
        return {"song_id": song_id, "review_id": review_id, "status": "in_review"}
    except WorkflowError:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_reviews(users_path: str, songs_path: str) -> list[dict[str, Any]]:
    conn = connect_users(users_path)
    try:
        rows = conn.execute(
            """SELECT r.id, r.song_id, r.editor_id, r.submitted_at, r.draft_version,
                      u.username AS editor_username
               FROM reviews r JOIN users u ON u.id = r.editor_id
               WHERE r.decision = 'submitted'
               ORDER BY r.submitted_at, r.id"""
        ).fetchall()
    finally:
        conn.close()
    with connect_songs(songs_path, read_only=True) as songs:
        metadata = {
            int(row["rowid"]): {
                "title": row["title"] or "",
                "author": row["author"] or "",
            }
            for row in songs.execute("SELECT rowid, title, author FROM song")
        }
    return [
        {
            "review_id": int(row["id"]),
            "song_id": int(row["song_id"]),
            **metadata.get(int(row["song_id"]), {"title": "", "author": ""}),
            "editor_username": row["editor_username"],
            "submitted_at": row["submitted_at"],
            "draft_version": row["draft_version"],
        }
        for row in rows
    ]


def get_review(
    users_path: str,
    songs_path: str,
    words_path: str,
    review_id: int,
) -> dict[str, Any]:
    conn = connect_users(users_path)
    try:
        row = conn.execute(
            """SELECT r.*, u.username AS editor_username
               FROM reviews r JOIN users u ON u.id = r.editor_id
               WHERE r.id = ? AND r.decision = 'submitted'""",
            (review_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise WorkflowError("Review not found.", 404)
    source = load_source_song(songs_path, words_path, int(row["song_id"]))
    if source is None:
        raise WorkflowError("Source song not found.", 404)
    submitted = json.loads(row["content_json"])
    return {
        "review_id": int(row["id"]),
        "song_id": int(row["song_id"]),
        "editor_username": row["editor_username"],
        "submitted_at": row["submitted_at"],
        "draft_version": int(row["draft_version"]),
        "source_token": source["source_token"],
        "original": public_content(source["content"]),
        "submitted": public_content(submitted),
    }


def update_review_metadata(
    users_path: str,
    actor_id: int,
    review_id: int,
    title: Any,
    author: Any,
) -> dict[str, Any]:
    if not isinstance(title, str) or not title.strip() or len(title) > 500:
        raise WorkflowError("Song title is required and must be at most 500 characters.", 422)
    if not isinstance(author, str) or len(author) > 500:
        raise WorkflowError("Author must be at most 500 characters.", 422)
    conn = connect_users(users_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        review = conn.execute(
            """SELECT song_id, content_json FROM reviews
               WHERE id = ? AND decision = 'submitted'""",
            (review_id,),
        ).fetchone()
        if review is None:
            raise WorkflowError("Review has already been resolved or does not exist.", 409)
        workflow = conn.execute(
            "SELECT status FROM song_workflow WHERE song_id = ?",
            (review["song_id"],),
        ).fetchone()
        if workflow is None or workflow["status"] != "in_review":
            raise WorkflowError("The song is no longer waiting for review.", 409)
        content = json.loads(review["content_json"])
        content["title"] = title.strip()
        content["author"] = author.strip()
        updated = conn.execute(
            """UPDATE reviews SET content_json = ?
               WHERE id = ? AND decision = 'submitted'""",
            (json.dumps(content, ensure_ascii=False), review_id),
        )
        if updated.rowcount != 1:
            raise WorkflowError("The review changed while editing metadata.", 409)
        _audit(
            conn,
            actor_id,
            "review_metadata_edited",
            int(review["song_id"]),
            {"review_id": review_id},
        )
        conn.commit()
        return {
            "review_id": review_id,
            "title": content["title"],
            "author": content["author"],
        }
    except WorkflowError:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def approve_review(
    users_path: str,
    songs_path: str,
    words_path: str,
    reviewer_id: int,
    review_id: int,
) -> dict[str, Any]:
    conn = connect_users(users_path)
    try:
        review = conn.execute(
            """SELECT song_id, content_json FROM reviews
               WHERE id = ? AND decision = 'submitted'""",
            (review_id,),
        ).fetchone()
    finally:
        conn.close()
    if review is None:
        raise WorkflowError("Review has already been resolved or does not exist.", 409)
    song_id = int(review["song_id"])
    content = json.loads(review["content_json"])
    draft = get_review_source_token(
        users_path, songs_path, words_path, review_id, song_id
    )
    try:
        approve_source_update(
            songs_path,
            words_path,
            song_id,
            draft,
            content,
            users_path=users_path,
            reviewer_id=reviewer_id,
            review_id=review_id,
        )
    except DatabaseError as exc:
        message = str(exc)
        raise WorkflowError(message, 409 if "changed" in message.lower() else 500) from exc
    return {"review_id": review_id, "song_id": song_id, "status": "approved"}


def get_review_source_token(
    users_path: str,
    songs_path: str,
    words_path: str,
    review_id: int,
    song_id: int,
) -> str:
    conn = connect_users(users_path)
    try:
        draft = conn.execute(
            "SELECT source_token FROM drafts WHERE song_id = ?", (song_id,)
        ).fetchone()
    finally:
        conn.close()
    if draft is None:
        raise WorkflowError("The submitted draft is missing its source version.", 409)
    source = load_source_song(songs_path, words_path, song_id)
    if source is None:
        raise WorkflowError("Source song not found.", 404)
    return draft["source_token"]


def request_changes(
    users_path: str,
    reviewer_id: int,
    review_id: int,
    feedback: str,
) -> dict[str, Any]:
    if not isinstance(feedback, str):
        raise WorkflowError("Feedback is required.", 422)
    feedback = feedback.strip()
    if not feedback or len(feedback) > 4000:
        raise WorkflowError("Feedback is required and must be at most 4000 characters.", 422)
    conn = connect_users(users_path)
    now = utc_now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        review = conn.execute(
            """SELECT song_id, editor_id FROM reviews
               WHERE id = ? AND decision = 'submitted'""",
            (review_id,),
        ).fetchone()
        if review is None:
            raise WorkflowError("Review has already been resolved or does not exist.", 409)
        song_id = int(review["song_id"])
        updated = conn.execute(
            """UPDATE reviews SET decision = 'changes_requested', reviewer_id = ?,
                   feedback = ?, resolved_at = ? WHERE id = ? AND decision = 'submitted'""",
            (reviewer_id, feedback, now, review_id),
        )
        if updated.rowcount != 1:
            raise WorkflowError("The review changed while resolving it.", 409)
        cursor = conn.execute(
            """UPDATE song_workflow
               SET status = 'changes_requested', submitted_at = NULL,
                   updated_at = ?, version = version + 1
               WHERE song_id = ? AND status = 'in_review'""",
            (now, song_id),
        )
        if cursor.rowcount != 1:
            raise WorkflowError("The workflow changed while resolving this review.", 409)
        _audit(
            conn,
            reviewer_id,
            "changes_requested",
            song_id,
            {"review_id": review_id, "feedback": feedback},
        )
        conn.commit()
        return {"review_id": review_id, "song_id": song_id, "status": "changes_requested"}
    except WorkflowError:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_editor(
    users_path: str, actor_id: int | None, username: str, password: str
) -> dict[str, Any]:
    if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9]{4,32}", username):
        raise WorkflowError("Username must be 4 to 32 alphanumeric characters.", 422)
    if not isinstance(password, str) or len(password) < 4:
        raise WorkflowError("Password must be at least 4 characters.", 422)
    conn = connect_users(users_path)
    now = utc_now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """INSERT INTO users
               (username, password_hash, role, active, created_at, updated_at)
               VALUES (?, ?, 'editor', 1, ?, ?)""",
            (username, generate_password_hash(password), now, now),
        )
        user_id = int(cursor.lastrowid)
        _audit(
            conn,
            actor_id,
            "editor_self_registered" if actor_id is None else "editor_created",
            details={"user_id": user_id},
        )
        conn.commit()
        return {"id": user_id, "username": username, "role": "editor", "active": True}
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise WorkflowError("That username is already in use.", 409) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_users(users_path: str) -> list[dict[str, Any]]:
    conn = connect_users(users_path)
    try:
        return [
            {
                "id": int(row["id"]),
                "username": row["username"],
                "role": row["role"],
                "active": bool(row["active"]),
                "created_at": row["created_at"],
            }
            for row in conn.execute(
                """SELECT id, username, role, active, created_at
                   FROM users ORDER BY role, username"""
            )
        ]
    finally:
        conn.close()


def set_user_active(
    users_path: str, actor_id: int, user_id: int, active: Any
) -> dict[str, Any]:
    if not isinstance(active, bool):
        raise WorkflowError("active must be a boolean.", 422)
    conn = connect_users(users_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        user = conn.execute(
            "SELECT id, role FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:
            raise WorkflowError("User not found.", 404)
        if user["role"] == "admin":
            raise WorkflowError("Admin accounts cannot be changed here.", 409)
        conn.execute(
            "UPDATE users SET active = ?, updated_at = ? WHERE id = ?",
            (1 if active else 0, utc_now(), user_id),
        )
        _audit(
            conn,
            actor_id,
            "editor_activated" if active else "editor_deactivated",
            details={"user_id": user_id},
        )
        conn.commit()
        return {"id": user_id, "active": active}
    except WorkflowError:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def promote_editor(
    users_path: str, actor_id: int, user_id: int
) -> dict[str, Any]:
    conn = connect_users(users_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        user = conn.execute(
            "SELECT id, username, role, active FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if user is None:
            raise WorkflowError("User not found.", 404)
        if user["role"] != "editor":
            raise WorkflowError("Only editor accounts can be promoted.", 409)
        updated = conn.execute(
            """UPDATE users SET role = 'admin', updated_at = ?
               WHERE id = ? AND role = 'editor'""",
            (utc_now(), user_id),
        )
        if updated.rowcount != 1:
            raise WorkflowError("The account changed before promotion.", 409)
        _audit(
            conn,
            actor_id,
            "editor_promoted_to_admin",
            details={"user_id": user_id},
        )
        conn.commit()
        return {
            "id": int(user["id"]),
            "username": user["username"],
            "role": "admin",
            "active": bool(user["active"]),
        }
    except WorkflowError:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def dashboard_stats(users_path: str) -> dict[str, int]:
    conn = connect_users(users_path)
    try:
        return {
            row["status"]: int(row["count"])
            for row in conn.execute(
                "SELECT status, COUNT(*) AS count FROM song_workflow GROUP BY status"
            )
        }
    finally:
        conn.close()


def list_admin_assignments(users_path: str, songs_path: str) -> list[dict[str, Any]]:
    conn = connect_users(users_path)
    try:
        rows = conn.execute(
            """SELECT w.song_id, w.status, w.assigned_at, w.assigned_user_id,
                      w.batch_id, u.username
               FROM song_workflow w
               LEFT JOIN users u ON u.id = w.assigned_user_id
               WHERE w.status IN ('assigned', 'in_progress', 'changes_requested')
               ORDER BY w.assigned_at, w.song_id"""
        ).fetchall()
    finally:
        conn.close()
    with connect_songs(songs_path, read_only=True) as songs:
        metadata = {
            int(row["rowid"]): {
                "title": row["title"] or "",
                "author": row["author"] or "",
            }
            for row in songs.execute("SELECT rowid, title, author FROM song")
        }
    return [
        {
            "song_id": int(row["song_id"]),
            **metadata.get(int(row["song_id"]), {"title": "", "author": ""}),
            "status": row["status"],
            "assigned_at": row["assigned_at"],
            "editor_username": row["username"],
            "batch_id": row["batch_id"],
        }
        for row in rows
    ]


def list_admin_songs(
    users_path: str,
    songs_path: str,
    *,
    page: int = 1,
    page_size: int = 10,
    status: str = "all",
    search: str = "",
) -> dict[str, Any]:
    if page < 1:
        raise WorkflowError("Page must be a positive integer.", 422)
    if page_size < 1:
        raise WorkflowError("Page size must be a positive integer.", 422)
    if len(search) > 200:
        raise WorkflowError("Search text must be at most 200 characters.", 422)

    where: list[str] = []
    parameters: list[Any] = []
    if status == "unavailable":
        where.append("w.song_id IS NULL")
    elif status != "all":
        where.append("w.status = ?")
        parameters.append(status)
    if search:
        search_pattern = (
            "%"
            + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            + "%"
        )
        where.append(
            """(CAST(s.rowid AS TEXT) LIKE ? ESCAPE '\\'
                 OR COALESCE(s.title, '') LIKE ? ESCAPE '\\' COLLATE NOCASE
                 OR COALESCE(s.author, '') LIKE ? ESCAPE '\\' COLLATE NOCASE)"""
        )
        parameters.extend((search_pattern,) * 3)
    where_sql = " WHERE " + " AND ".join(where) if where else ""
    users_uri = Path(users_path).resolve().as_uri() + "?mode=ro"
    with connect_songs(songs_path, read_only=True) as songs:
        songs.execute("ATTACH DATABASE ? AS appdata", (users_uri,))
        join_sql = """FROM song s
                      LEFT JOIN appdata.song_workflow w ON w.song_id = s.rowid
                      LEFT JOIN appdata.users u ON u.id = w.assigned_user_id"""
        total_count = int(
            songs.execute(
                f"SELECT COUNT(*) {join_sql}{where_sql}", parameters
            ).fetchone()[0]
        )
        total_pages = (total_count + page_size - 1) // page_size
        current_page = min(page, max(total_pages, 1))
        rows = songs.execute(
            f"""SELECT s.rowid AS song_id, s.title, s.author,
                       COALESCE(w.status, 'unavailable') AS status,
                       u.username AS editor_username, w.assigned_at, w.submitted_at
                {join_sql}{where_sql}
                ORDER BY s.rowid
                LIMIT ? OFFSET ?""",
            [*parameters, page_size, (current_page - 1) * page_size],
        ).fetchall()
    return {
        "songs": [
            {
                "song_id": int(row["song_id"]),
                "title": row["title"] or "",
                "author": row["author"] or "",
                "status": row["status"],
                "editor_username": row["editor_username"],
                "assigned_at": row["assigned_at"],
                "submitted_at": row["submitted_at"],
            }
            for row in rows
        ],
        "page": current_page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
    }


def release_song(
    users_path: str,
    actor_id: int,
    song_id: int,
    discard_draft: Any,
) -> dict[str, Any]:
    if not isinstance(discard_draft, bool):
        raise WorkflowError("Confirm whether the current draft should be discarded.", 422)
    conn = connect_users(users_path)
    now = utc_now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        workflow = conn.execute(
            """SELECT status, assigned_user_id, batch_id FROM song_workflow
               WHERE song_id = ?""",
            (song_id,),
        ).fetchone()
        if workflow is None:
            raise WorkflowError("Song assignment not found.", 404)
        if workflow["status"] not in {"assigned", "in_progress", "changes_requested"}:
            raise WorkflowError("This assignment cannot be released in its current state.", 409)
        draft = conn.execute(
            "SELECT 1 FROM drafts WHERE song_id = ?", (song_id,)
        ).fetchone()
        if draft and not discard_draft:
            raise WorkflowError(
                "This song has a saved draft; confirm discard_draft to release it.",
                409,
            )
        if draft:
            conn.execute("DELETE FROM drafts WHERE song_id = ?", (song_id,))
        conn.execute(
            """UPDATE song_workflow
               SET status = 'todo', assigned_user_id = NULL, batch_id = NULL,
                   assigned_at = NULL, submitted_at = NULL, updated_at = ?,
                   version = version + 1
               WHERE song_id = ?""",
            (now, song_id),
        )
        batch_id = workflow["batch_id"]
        if batch_id is not None:
            remaining = conn.execute(
                """SELECT COUNT(*) FROM song_workflow
                   WHERE batch_id = ?
                     AND status IN ('assigned', 'in_progress', 'in_review', 'changes_requested')""",
                (batch_id,),
            ).fetchone()[0]
            if remaining == 0:
                conn.execute(
                    """UPDATE batches SET status = 'completed', completed_at = ?
                       WHERE id = ?""",
                    (now, batch_id),
                )
        _audit(
            conn,
            actor_id,
            "song_released",
            song_id,
            {
                "previous_editor_id": workflow["assigned_user_id"],
                "batch_id": batch_id,
                "draft_discarded": bool(draft),
            },
        )
        conn.commit()
        return {"song_id": song_id, "status": "todo"}
    except WorkflowError:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
