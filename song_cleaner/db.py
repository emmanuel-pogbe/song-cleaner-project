from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from werkzeug.security import generate_password_hash

try:
    from .rtf import RTFError, parse_rtf, serialize_document
except:
    from rtf import RTFError, parse_rtf, serialize_document
BUSY_TIMEOUT_MS = 30_000


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


USERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'editor')),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    requested_size INTEGER NOT NULL CHECK (requested_size IN (10, 20, 30)),
    status TEXT NOT NULL CHECK (status IN ('active', 'completed')),
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE TABLE IF NOT EXISTS song_workflow (
    song_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'todo'
        CHECK (status IN ('todo', 'assigned', 'in_progress', 'in_review', 'changes_requested', 'approved')),
    assigned_user_id INTEGER REFERENCES users(id),
    batch_id INTEGER REFERENCES batches(id),
    assigned_at TEXT,
    submitted_at TEXT,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_song_workflow_queue
    ON song_workflow(status, song_id);
CREATE INDEX IF NOT EXISTS idx_song_workflow_user
    ON song_workflow(assigned_user_id, status);
CREATE TABLE IF NOT EXISTS drafts (
    song_id INTEGER PRIMARY KEY REFERENCES song_workflow(song_id),
    editor_id INTEGER NOT NULL REFERENCES users(id),
    content_json TEXT NOT NULL,
    source_token TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    song_id INTEGER NOT NULL REFERENCES song_workflow(song_id),
    editor_id INTEGER NOT NULL REFERENCES users(id),
    reviewer_id INTEGER REFERENCES users(id),
    draft_version INTEGER NOT NULL,
    content_json TEXT NOT NULL,
    decision TEXT NOT NULL
        CHECK (decision IN ('submitted', 'approved', 'changes_requested')),
    feedback TEXT,
    submitted_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_reviews_queue
    ON reviews(decision, submitted_at);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    actor_id INTEGER REFERENCES users(id),
    action TEXT NOT NULL,
    song_id INTEGER,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
"""

SONG_COLUMNS = {
    "rowid",
    "song_item_uid",
    "song_rev_uid",
    "song_uid",
    "title",
    "author",
    "presentation_id",
    "layout_revision",
    "revision",
}
WORD_COLUMNS = {
    "rowid",
    "song_id",
    "words",
    "slide_uids",
    "slide_layout_revisions",
    "slide_revisions",
}


class DatabaseError(RuntimeError):
    pass


def utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect_users(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(
        path, timeout=BUSY_TIMEOUT_MS / 1000, factory=ClosingConnection
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _compare_utf8_ci(left: str, right: str) -> int:
    left_folded = left.casefold()
    right_folded = right.casefold()
    return (left_folded > right_folded) - (left_folded < right_folded)


def _register_collation(conn: sqlite3.Connection) -> None:
    conn.create_collation("UTF8_U_CI", _compare_utf8_ci)


def connect_songs(path: str, *, read_only: bool = False) -> sqlite3.Connection:
    if not os.path.isfile(path):
        raise DatabaseError(f"Songs database does not exist: {path}")
    if read_only:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(
            uri,
            uri=True,
            timeout=BUSY_TIMEOUT_MS / 1000,
            factory=ClosingConnection,
        )
    else:
        conn = sqlite3.connect(
            path, timeout=BUSY_TIMEOUT_MS / 1000, factory=ClosingConnection
        )
    _register_collation(conn)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


def connect_words(path: str, *, read_only: bool = False) -> sqlite3.Connection:
    if not os.path.isfile(path):
        raise DatabaseError(f"SongWords database does not exist: {path}")
    if read_only:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(
            uri,
            uri=True,
            timeout=BUSY_TIMEOUT_MS / 1000,
            factory=ClosingConnection,
        )
    else:
        conn = sqlite3.connect(
            path, timeout=BUSY_TIMEOUT_MS / 1000, factory=ClosingConnection
        )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {
        str(row["name"])
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }


def validate_source_databases(songs_path: str, words_path: str) -> bool:
    missing = [path for path in (songs_path, words_path) if not os.path.exists(path)]
    if missing:
        return False
    for path in (songs_path, words_path):
        if not os.path.isfile(path):
            raise DatabaseError(
                f"EasyWorship database path is not a regular file: {path}"
            )
        if not os.access(path, os.R_OK):
            raise DatabaseError(f"EasyWorship database is not readable: {path}")
        if not os.access(path, os.W_OK) or not os.access(Path(path).parent, os.W_OK):
            raise DatabaseError(
                f"EasyWorship database and its directory must be writable: {path}"
            )
    if os.path.samefile(songs_path, words_path):
        raise DatabaseError("Songs.db and SongWords.db must be different files.")
    try:
        with connect_songs(songs_path, read_only=True) as songs:
            missing = SONG_COLUMNS - _table_columns(songs, "song")
            if missing:
                raise DatabaseError(
                    "Songs.db is missing required song columns: "
                    + ", ".join(sorted(missing))
                )
            result = songs.execute("PRAGMA quick_check").fetchone()[0]
            if result != "ok":
                raise DatabaseError(f"Songs.db failed SQLite integrity check: {result}")
        with connect_words(words_path, read_only=True) as words:
            missing = WORD_COLUMNS - _table_columns(words, "word")
            if missing:
                raise DatabaseError(
                    "SongWords.db is missing required word columns: "
                    + ", ".join(sorted(missing))
                )
            result = words.execute("PRAGMA quick_check").fetchone()[0]
            if result != "ok":
                raise DatabaseError(
                    f"SongWords.db failed SQLite integrity check: {result}"
                )
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not validate EasyWorship databases: {exc}") from exc
    return True


def initialize_users_db(path: str, admin_username: str, admin_password: str) -> None:
    parent = Path(path).expanduser().resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    is_new = not os.path.exists(path)
    conn = connect_users(path)
    try:
        existing_users = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()
        if existing_users:
            user_columns = _table_columns(conn, "users")
            if "login_number" in user_columns and "username" not in user_columns:
                conn.execute("ALTER TABLE users RENAME COLUMN login_number TO username")
            elif "login_number" in user_columns and "username" in user_columns:
                raise DatabaseError(
                    "Users.db contains both login_number and username columns; "
                    "resolve the account schema before starting the application."
                )
            elif "username" not in user_columns:
                raise DatabaseError(
                    "Users.db users table has neither username nor legacy login_number."
                )
        conn.executescript(USERS_SCHEMA)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT id, role FROM users WHERE username = ?",
            (admin_username,),
        ).fetchone()
        if row is None:
            conn.execute(
                """INSERT INTO users
                   (username, password_hash, role, active, created_at, updated_at)
                   VALUES (?, ?, 'admin', 1, ?, ?)""",
                (
                    admin_username,
                    generate_password_hash(admin_password),
                    utc_now(),
                    utc_now(),
                ),
            )
        elif row["role"] != "admin":
            raise DatabaseError(
                "ADMIN_USERNAME is already assigned to a non-admin user."
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if is_new and os.name != "nt":
        os.chmod(path, 0o600)


def seed_workflow_rows(
    users_path: str, songs_path: str, words_path: str
) -> None:
    song_ids = [
        row["song_id"] for row in list_catalog(songs_path, words_path)
    ]
    now = utc_now()
    conn = connect_users(users_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany(
            """INSERT OR IGNORE INTO song_workflow(song_id, status, updated_at)
               VALUES (?, 'todo', ?)""",
            [(song_id, now) for song_id in song_ids],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _read_default_song_list(csv_path: str) -> list[tuple[str, str]]:
    try:
        with open(csv_path, encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not reader.fieldnames or not {"Song", "Author"}.issubset(
                reader.fieldnames
            ):
                raise DatabaseError(
                    "The default EasyWorship song list must contain Song and Author columns."
                )
            songs = [
                (row["Song"].strip(), (row.get("Author") or "").strip())
                for row in reader
                if row.get("Song") and row["Song"].strip()
            ]
    except (OSError, UnicodeError, csv.Error) as exc:
        raise DatabaseError(
            f"Could not read the default EasyWorship song list at {csv_path}: {exc}"
        ) from exc
    if not songs:
        raise DatabaseError(
            f"The default EasyWorship song list is empty or invalid: {csv_path}"
        )
    return songs


def _default_archive_state(path: str, table: str) -> str:
    archive_path = Path(path)
    if not archive_path.exists():
        return "missing"
    if not archive_path.is_file():
        raise DatabaseError(
            f"Default song archive path is not a regular file: {archive_path}"
        )
    archive: sqlite3.Connection | None = None
    try:
        uri = archive_path.resolve().as_uri() + "?mode=ro"
        archive = sqlite3.connect(uri, uri=True)
        tables = {
            row[0]
            for row in archive.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        marker = "_song_cleaner_archive"
        if table in tables and marker in tables:
            complete = archive.execute(
                f"SELECT complete FROM {marker} LIMIT 1"
            ).fetchone()
            if complete and complete[0] == 1:
                return "complete"
        if tables - {"sqlite_sequence"}:
            return "occupied"
    except sqlite3.Error as exc:
        raise DatabaseError(
            f"Could not inspect default song archive {archive_path}: {exc}"
        ) from exc
    finally:
        if archive is not None:
            archive.close()
    return "empty"


def _attached_archive_state(
    conn: sqlite3.Connection, schema: str, table: str
) -> str:
    tables = {
        row[0]
        for row in conn.execute(
            f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table'"
        )
    }
    if table in tables and "_song_cleaner_archive" in tables:
        complete = conn.execute(
            f"SELECT complete FROM {schema}._song_cleaner_archive LIMIT 1"
        ).fetchone()
        if complete and complete[0] == 1:
            return "complete"
    if tables - {"sqlite_sequence"}:
        return "occupied"
    return "empty"


def archive_default_songs(
    users_path: str,
    songs_path: str,
    words_path: str,
    default_songs_path: str,
    default_words_path: str,
    csv_path: str,
) -> int | None:
    songs_state = _default_archive_state(default_songs_path, "song")
    words_state = _default_archive_state(default_words_path, "word")
    if songs_state == words_state == "complete":
        return None
    if "complete" in {songs_state, words_state}:
        raise DatabaseError(
            "Only one default song archive is complete. Restore both DefaultSongs "
            "and DefaultSongWords databases from the same startup before continuing."
        )
    if "occupied" in {songs_state, words_state}:
        raise DatabaseError(
            "A default song archive already contains data but is not marked complete. "
            "Preserve or remove it manually before retrying startup."
        )

    default_songs = Path(default_songs_path).expanduser().resolve()
    default_words = Path(default_words_path).expanduser().resolve()
    paths = [
        Path(users_path).expanduser().resolve(),
        Path(songs_path).expanduser().resolve(),
        Path(words_path).expanduser().resolve(),
        default_songs,
        default_words,
    ]
    if len(set(paths)) != len(paths):
        raise DatabaseError(
            "Users, source, and default song archive databases must all use different files."
        )
    try:
        default_songs.parent.mkdir(parents=True, exist_ok=True)
        default_words.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DatabaseError(f"Could not create default song archive directory: {exc}") from exc
    default_list = _read_default_song_list(csv_path)

    conn: sqlite3.Connection | None = None
    try:
        conn = connect_songs(songs_path)
        conn.execute("ATTACH DATABASE ? AS songwords", (words_path,))
        conn.execute("ATTACH DATABASE ? AS appdata", (users_path,))
        conn.execute("ATTACH DATABASE ? AS defaultsongs", (str(default_songs),))
        conn.execute("ATTACH DATABASE ? AS defaultwords", (str(default_words),))
        modes = {
            str(conn.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0]).lower()
            for schema in (
                "main",
                "songwords",
                "appdata",
                "defaultsongs",
                "defaultwords",
            )
        }
        if not modes.issubset({"delete", "truncate", "persist"}):
            raise DatabaseError(
                "Default song cleanup requires all five databases to use a "
                "rollback-journal mode (DELETE, TRUNCATE, or PERSIST) for an atomic update."
            )
        conn.execute("BEGIN IMMEDIATE")

        songs_state = _attached_archive_state(conn, "defaultsongs", "song")
        words_state = _attached_archive_state(conn, "defaultwords", "word")
        if songs_state == words_state == "complete":
            conn.rollback()
            return None
        if "complete" in {songs_state, words_state}:
            raise DatabaseError(
                "Only one default song archive is complete. Restore both DefaultSongs "
                "and DefaultSongWords databases from the same startup before continuing."
            )
        if "occupied" in {songs_state, words_state}:
            raise DatabaseError(
                "A default song archive already contains data but is not marked complete. "
                "Preserve or remove it manually before retrying startup."
            )

        conn.execute(
            """CREATE TEMP TABLE default_song_titles (
                   title TEXT COLLATE UTF8_U_CI NOT NULL,
                   author TEXT COLLATE UTF8_U_CI NOT NULL
               )"""
        )
        conn.executemany(
            "INSERT INTO temp.default_song_titles(title, author) VALUES (?, ?)",
            default_list,
        )
        conn.execute(
            """CREATE TEMP TABLE default_song_ids (
                   song_id INTEGER PRIMARY KEY
               )"""
        )
        conn.execute(
            """INSERT OR IGNORE INTO temp.default_song_ids(song_id)
               SELECT song.rowid
               FROM main.song AS song NOT INDEXED
               JOIN temp.default_song_titles AS defaults
                 ON TRIM(song.title) COLLATE UTF8_U_CI = defaults.title
                AND TRIM(COALESCE(song.author, '')) COLLATE UTF8_U_CI = defaults.author"""
        )
        song_count = int(
            conn.execute("SELECT COUNT(*) FROM temp.default_song_ids").fetchone()[0]
        )
        conn.execute(
            """CREATE TEMP TABLE default_batch_ids (
                   batch_id INTEGER PRIMARY KEY
               )"""
        )
        conn.execute(
            """INSERT OR IGNORE INTO temp.default_batch_ids(batch_id)
               SELECT batch_id FROM appdata.song_workflow
               WHERE song_id IN (SELECT song_id FROM temp.default_song_ids)
                 AND batch_id IS NOT NULL"""
        )

        conn.execute(
            "CREATE TABLE defaultsongs.song AS SELECT * FROM main.song WHERE 0"
        )
        conn.execute(
            """INSERT INTO defaultsongs.song
               SELECT * FROM main.song
               WHERE rowid IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        conn.execute(
            "CREATE TABLE defaultwords.word AS SELECT * FROM songwords.word WHERE 0"
        )
        conn.execute(
            """INSERT INTO defaultwords.word
               SELECT * FROM songwords.word
               WHERE song_id IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        for schema in ("defaultsongs", "defaultwords"):
            conn.execute(
                f"""CREATE TABLE {schema}._song_cleaner_archive (
                       complete INTEGER NOT NULL,
                       song_count INTEGER NOT NULL
                   )"""
            )
            conn.execute(
                f"INSERT INTO {schema}._song_cleaner_archive VALUES (1, ?)",
                (song_count,),
            )

        conn.execute("REINDEX main.song")
        conn.execute(
            """DELETE FROM appdata.reviews
               WHERE song_id IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        conn.execute(
            """DELETE FROM appdata.drafts
               WHERE song_id IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        conn.execute(
            """DELETE FROM appdata.audit_log
               WHERE song_id IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        conn.execute(
            """DELETE FROM appdata.song_workflow
               WHERE song_id IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        conn.execute(
            """UPDATE appdata.batches
               SET status = 'completed', completed_at = ?
               WHERE status = 'active'
                 AND id IN (SELECT batch_id FROM temp.default_batch_ids)
                 AND NOT EXISTS (
                     SELECT 1 FROM appdata.song_workflow
                     WHERE song_workflow.batch_id = batches.id
                       AND song_workflow.status != 'approved'
                 )""",
            (utc_now(),),
        )
        conn.execute(
            """DELETE FROM songwords.word
               WHERE song_id IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        conn.execute(
            """DELETE FROM main.song
               WHERE rowid IN (SELECT song_id FROM temp.default_song_ids)"""
        )
        integrity = conn.execute("PRAGMA main.integrity_check").fetchall()
        if len(integrity) != 1 or integrity[0][0] != "ok":
            detail = "; ".join(str(row[0]) for row in integrity[:5])
            raise DatabaseError(
                f"Songs.db failed its integrity check after default song cleanup: {detail}"
            )
        conn.commit()
        return song_count
    except DatabaseError:
        if conn is not None:
            conn.rollback()
        raise
    except sqlite3.Error as exc:
        if conn is not None:
            conn.rollback()
        raise DatabaseError(
            f"Could not archive and remove default EasyWorship songs: {exc}"
        ) from exc
    except Exception:
        if conn is not None:
            conn.rollback()
        raise
    finally:
        if conn is not None:
            conn.close()


def list_catalog(
    songs_path: str,
    words_path: str,
    classification_path: str | None = None,
) -> list[dict[str, Any]]:
    with connect_words(words_path, read_only=True) as words:
        word_song_ids = {
            row[0]
            for row in words.execute(
                """SELECT DISTINCT song_id FROM word
                   WHERE song_id IS NOT NULL AND words IS NOT NULL AND length(words) > 0"""
            )
        }
    classification_db = (
        Path(classification_path).expanduser().resolve()
        if classification_path is not None
        else None
    )
    classification_exists = (
        classification_db is not None and classification_db.exists()
    )
    if classification_exists and not classification_db.is_file():
        raise DatabaseError(
            f"Song classification database is not a file: {classification_db}"
        )

    with connect_songs(songs_path, read_only=True) as songs:
        if classification_exists:
            songs.execute(
                "ATTACH DATABASE ? AS songclassificationdb",
                (classification_db.as_uri() + "?mode=ro",),
            )
            table = songs.execute(
                """SELECT 1 FROM songclassificationdb.sqlite_master
                   WHERE type = 'table' AND name = 'songclassification'"""
            ).fetchone()
            if table is None:
                raise DatabaseError(
                    "Song classification database is missing the "
                    "songclassification table."
                )
            columns = {
                row["name"]: row
                for row in songs.execute(
                    "PRAGMA songclassificationdb.table_info(songclassification)"
                )
            }
            if (
                "song_id" not in columns
                or "is_english" not in columns
                or columns["song_id"]["pk"] != 1
                or not columns["is_english"]["notnull"]
            ):
                raise DatabaseError(
                    "songclassification must have a song_id primary key "
                    "and a non-null is_english column."
                )
            invalid_classification = songs.execute(
                """SELECT song_id, is_english
                   FROM songclassificationdb.songclassification
                   WHERE is_english IS NULL OR is_english NOT IN (0, 1)
                   LIMIT 1"""
            ).fetchone()
            if invalid_classification:
                raise DatabaseError(
                    "Song classification database contains an invalid "
                    f"is_english value for song {invalid_classification['song_id']}."
                )
            rows = songs.execute(
                """SELECT song.rowid, song.title, song.author
                   FROM song
                   LEFT JOIN songclassificationdb.songclassification AS classification
                     ON classification.song_id = song.rowid
                   ORDER BY COALESCE(classification.is_english, 1) ASC,
                            song.song_item_uid, song.rowid"""
            ).fetchall()
        else:
            rows = songs.execute(
                "SELECT rowid, title, author FROM song ORDER BY song_item_uid, rowid"
            ).fetchall()
    return [
        {
            "song_id": int(row["rowid"]),
            "title": row["title"] or "",
            "author": row["author"] or "",
        }
        for row in rows
        if row["rowid"] in word_song_ids
    ]


def _blob_or_text(value: Any) -> str | bytes | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        return value
    return str(value)


def source_token(song: sqlite3.Row, word: sqlite3.Row) -> str:
    def encode(value: Any) -> Any:
        if isinstance(value, bytes):
            return {"blob": value.hex()}
        return value

    values = {
        "song": [encode(song[name]) for name in sorted(SONG_COLUMNS)],
        "word": [encode(word[name]) for name in sorted(WORD_COLUMNS)],
    }
    return hashlib.sha256(
        json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode(
            "utf-8"
        )
    ).hexdigest()


def load_source_song(
    songs_path: str, words_path: str, song_id: int
) -> dict[str, Any] | None:
    with connect_songs(songs_path, read_only=True) as songs:
        song = songs.execute(
            """SELECT rowid, song_item_uid, song_rev_uid, song_uid, title, author,
                      presentation_id, layout_revision, revision
               FROM song WHERE rowid = ?""",
            (song_id,),
        ).fetchone()
    if song is None:
        return None
    with connect_words(words_path, read_only=True) as words:
        matches = words.execute(
            """SELECT rowid, song_id, words, slide_uids,
                      slide_layout_revisions, slide_revisions
               FROM word WHERE song_id = ? ORDER BY rowid""",
            (song_id,),
        ).fetchall()
    if len(matches) > 1:
        raise DatabaseError(
            f"Song {song_id} has multiple SongWords rows; editing is blocked."
        )
    if not matches:
        return None
    word = matches[0]
    rtf_value = _blob_or_text(word["words"])
    if isinstance(rtf_value, bytes):
        try:
            rtf_text = rtf_value.decode("utf-8")
        except UnicodeDecodeError:
            rtf_text = rtf_value.decode("cp1252")
    else:
        rtf_text = rtf_value or ""
    parsed = parse_rtf(rtf_text, word["slide_uids"])
    return {
        "song_id": int(song["rowid"]),
        "word_rowid": int(word["rowid"]),
        "title": song["title"] or "",
        "author": song["author"] or "",
        "song_item_uid": song["song_item_uid"],
        "song_rev_uid": song["song_rev_uid"],
        "song_uid": song["song_uid"],
        "presentation_id": song["presentation_id"],
        "layout_revision": song["layout_revision"],
        "revision": song["revision"],
        "words": rtf_text,
        "slide_uids": word["slide_uids"] or "",
        "slide_layout_revisions": bytes(word["slide_layout_revisions"])
        if word["slide_layout_revisions"] is not None
        else None,
        "slide_revisions": bytes(word["slide_revisions"])
        if word["slide_revisions"] is not None
        else None,
        "source_token": source_token(song, word),
        "content": {
            "title": song["title"] or "",
            "author": song["author"] or "",
            **parsed,
        },
    }


def _filetime_revision() -> int:
    return int(time.time() * 10_000_000) + 116_444_736_000_000_000


def _new_slide_metadata(
    content: dict[str, Any], revision_base: int
) -> tuple[str, bytes, bytes]:
    slides = content["slides"]
    slide_uid_map = content.get("_slide_uids", {})
    ids: list[str] = []
    seen: set[str] = set()
    for slide in slides:
        slide_id = slide["id"]
        if slide_id in seen:
            raise DatabaseError("Duplicate slide identifier in submitted draft.")
        seen.add(slide_id)
        uid = slide_uid_map.get(slide_id)
        if uid is None:
            uid = "1-" + str(uuid.uuid4()).upper()
        if not (
            isinstance(uid, str)
            and len(uid) == 38
            and uid.startswith("1-")
            and uid[2:] == uid[2:].upper()
        ):
            raise DatabaseError("Invalid EasyWorship slide UID.")
        try:
            parsed_uid = uuid.UUID(uid[2:])
        except ValueError as exc:
            raise DatabaseError("Invalid EasyWorship slide UID.") from exc
        if parsed_uid.version != 4 or str(parsed_uid).upper() != uid[2:]:
            raise DatabaseError("Slide UID must be an uppercase UUIDv4.")
        ids.append(uid)
    layout_revisions = struct.pack(
        f"<{len(slides)}Q",
        *[revision_base + index for index in range(len(slides))],
    )
    revisions = struct.pack("<Q", revision_base + len(slides))
    return ",".join(ids), layout_revisions, revisions


def approve_source_update(
    songs_path: str,
    words_path: str,
    song_id: int,
    expected_source_token: str,
    content: dict[str, Any],
    *,
    users_path: str,
    reviewer_id: int,
    review_id: int,
) -> None:
    try:
        conn = connect_songs(songs_path)
        conn.execute("ATTACH DATABASE ? AS songwords", (words_path,))
        conn.execute("ATTACH DATABASE ? AS appdata", (users_path,))
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA songwords.busy_timeout = {BUSY_TIMEOUT_MS}")
        conn.execute(f"PRAGMA appdata.busy_timeout = {BUSY_TIMEOUT_MS}")
        modes = {
            str(conn.execute("PRAGMA main.journal_mode").fetchone()[0]).lower(),
            str(conn.execute("PRAGMA songwords.journal_mode").fetchone()[0]).lower(),
            str(conn.execute("PRAGMA appdata.journal_mode").fetchone()[0]).lower(),
        }
        if not modes.issubset({"delete", "truncate", "persist"}):
            raise DatabaseError(
                "Approval requires all three databases to use a rollback-journal "
                "mode (DELETE, TRUNCATE, or PERSIST) for atomic multi-database writes."
            )
        conn.execute("BEGIN IMMEDIATE")
        review = conn.execute(
            """SELECT song_id, editor_id, decision FROM appdata.reviews
               WHERE id = ?""",
            (review_id,),
        ).fetchone()
        workflow = conn.execute(
            """SELECT status, assigned_user_id, batch_id FROM appdata.song_workflow
               WHERE song_id = ?""",
            (song_id,),
        ).fetchone()
        if (
            review is None
            or review["song_id"] != song_id
            or review["decision"] != "submitted"
            or workflow is None
            or workflow["status"] != "in_review"
            or workflow["assigned_user_id"] != review["editor_id"]
        ):
            raise DatabaseError("Review has already been resolved or is no longer active.")
        song = conn.execute(
            """SELECT rowid, song_item_uid, song_rev_uid, song_uid, title, author,
                      presentation_id, layout_revision, revision
               FROM main.song WHERE rowid = ?""",
            (song_id,),
        ).fetchone()
        word = conn.execute(
            """SELECT rowid, song_id, words, slide_uids,
                      slide_layout_revisions, slide_revisions
               FROM songwords.word WHERE song_id = ? ORDER BY rowid""",
            (song_id,),
        ).fetchall()
        if song is None or len(word) != 1:
            raise DatabaseError("The source song record changed or is ambiguous.")
        if source_token(song, word[0]) != expected_source_token:
            raise DatabaseError(
                "The EasyWorship source song changed while this draft was being edited."
            )
        rtf_text = serialize_document(content)
        prior_revisions = [
            int(song["layout_revision"] or 0),
            int(song["revision"] or 0),
        ]
        layout_blob = word[0]["slide_layout_revisions"]
        if layout_blob:
            if len(layout_blob) % 8:
                raise DatabaseError("Existing slide layout revision metadata is malformed.")
            prior_revisions.extend(
                struct.unpack(f"<{len(layout_blob) // 8}Q", bytes(layout_blob))
            )
        slide_blob = word[0]["slide_revisions"]
        if slide_blob:
            if len(slide_blob) % 8:
                raise DatabaseError("Existing slide revision metadata is malformed.")
            prior_revisions.extend(
                struct.unpack(f"<{len(slide_blob) // 8}Q", bytes(slide_blob))
            )
        revision_base = max([_filetime_revision(), *prior_revisions]) + 1
        slide_uids, layout_revisions, slide_revisions = _new_slide_metadata(
            content, revision_base
        )
        new_revision = revision_base + len(content["slides"]) + 1
        if not 0 <= new_revision <= 0x7FFFFFFFFFFFFFFF:
            raise DatabaseError("Generated song revision is outside the SQLite range.")
        cursor = conn.execute(
            """UPDATE main.song
               SET title = ?, author = ?, presentation_id = 0,
                   layout_revision = ?, revision = ?
               WHERE rowid = ?""",
            (
                content["title"],
                content["author"],
                new_revision,
                new_revision,
                song_id,
            ),
        )
        if cursor.rowcount != 1:
            raise DatabaseError("The source song could not be updated.")
        cursor = conn.execute(
            """UPDATE songwords.word
               SET words = ?, slide_uids = ?, slide_layout_revisions = ?,
                   slide_revisions = ?
               WHERE rowid = ? AND song_id = ?""",
            (
                rtf_text,
                slide_uids,
                sqlite3.Binary(layout_revisions),
                sqlite3.Binary(slide_revisions),
                word[0]["rowid"],
                song_id,
            ),
        )
        if cursor.rowcount != 1:
            raise DatabaseError("The SongWords record could not be updated.")
        now = utc_now()
        cursor = conn.execute(
            """UPDATE appdata.reviews
               SET decision = 'approved', reviewer_id = ?, resolved_at = ?
               WHERE id = ? AND decision = 'submitted'""",
            (reviewer_id, now, review_id),
        )
        if cursor.rowcount != 1:
            raise DatabaseError("The review was resolved by another administrator.")
        cursor = conn.execute(
            """UPDATE appdata.song_workflow
               SET status = 'approved', updated_at = ?, version = version + 1
               WHERE song_id = ? AND status = 'in_review'""",
            (now, song_id),
        )
        if cursor.rowcount != 1:
            raise DatabaseError("The workflow state changed during approval.")
        batch_id = workflow["batch_id"]
        if batch_id is not None:
            remaining = conn.execute(
                """SELECT COUNT(*) FROM appdata.song_workflow
                   WHERE batch_id = ? AND status != 'approved'""",
                (batch_id,),
            ).fetchone()[0]
            if remaining == 0:
                conn.execute(
                    """UPDATE appdata.batches SET status = 'completed', completed_at = ?
                       WHERE id = ?""",
                    (now, batch_id),
                )
        conn.execute(
            """INSERT INTO appdata.audit_log
               (actor_id, action, song_id, details_json, created_at)
               VALUES (?, 'song_approved', ?, ?, ?)""",
            (
                reviewer_id,
                song_id,
                json.dumps({"review_id": review_id}, separators=(",", ":")),
                now,
            ),
        )
        conn.commit()
    except sqlite3.Error as exc:
        if "conn" in locals():
            conn.rollback()
        raise DatabaseError(f"Could not approve source database update: {exc}") from exc
    except Exception:
        if "conn" in locals():
            conn.rollback()
        raise
    finally:
        if "conn" in locals():
            conn.close()


def snapshot_databases(songs_path: str, words_path: str) -> tuple[bytes, bytes]:
    temporary_directory = tempfile.mkdtemp(prefix="song-cleaner-export-")
    lock_conn: sqlite3.Connection | None = None
    try:
        lock_conn = connect_songs(songs_path)
        lock_conn.execute("ATTACH DATABASE ? AS songwords", (words_path,))
        lock_conn.execute("BEGIN IMMEDIATE")
        lock_conn.execute("SELECT COUNT(*) FROM main.song").fetchone()
        lock_conn.execute("SELECT COUNT(*) FROM songwords.word").fetchone()
        songs_copy = os.path.join(temporary_directory, "Songs.db")
        words_copy = os.path.join(temporary_directory, "SongWords.db")
        for source, target in ((songs_path, songs_copy), (words_path, words_copy)):
            source_conn = sqlite3.connect(source, timeout=BUSY_TIMEOUT_MS / 1000)
            target_conn = sqlite3.connect(target, timeout=BUSY_TIMEOUT_MS / 1000)
            try:
                source_conn.backup(target_conn)
            finally:
                target_conn.close()
                source_conn.close()
        return Path(songs_copy).read_bytes(), Path(words_copy).read_bytes()
    finally:
        if lock_conn is not None:
            lock_conn.rollback()
            lock_conn.close()
        shutil.rmtree(temporary_directory, ignore_errors=True)


def create_database_backup(
    songs_path: str, words_path: str, backup_root: str
) -> str:
    try:
        songs, words = snapshot_databases(songs_path, words_path)
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not snapshot source databases: {exc}") from exc

    root = Path(backup_root).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S-%f_UTC")
    backup_name = f"{timestamp}_{uuid.uuid4().hex}"
    backup_path = root / backup_name
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=root) as staging:
        staging_path = Path(staging)
        (staging_path / "Songs.db").write_bytes(songs)
        (staging_path / "SongWords.db").write_bytes(words)
        staging_path.rename(backup_path)
    return backup_name