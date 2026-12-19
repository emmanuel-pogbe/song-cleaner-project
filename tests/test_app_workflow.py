import hashlib
import io
import json
import re
import shutil
import sqlite3
import struct
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

from song_cleaner import create_app
from song_cleaner.db import (
    DatabaseError,
    approve_source_update,
    connect_users,
    connect_songs,
    initialize_users_db,
    load_source_song,
)
from song_cleaner.workflow import (
    WorkflowError,
    claim_batch,
    create_editor,
    list_user_songs,
)


ROOT = Path(__file__).resolve().parents[1]

TEST_RTF = (
    r"{\rtf1\ansi\deff0\sdeasyworship2"
    r"{\fonttbl{\f0 Tahoma;}}{\colortbl ;}"
    r"{\pard\sdlistlevel0\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto TOBECHUKWU\par}"
    r"{\pard\sdlistlevel0\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto (PRAISE GOD)\par}"
    r"{\pard\sdslidemarker\sdlistlevel0\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto\par}"
    r"{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto HE HAS DONE IT FOR ME\par}"
    r"{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto\par}"
    r"{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto SEE THE WAY YOU LIFTED ME\par}"
    r"{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto\par}"
    r"{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs82"
    r"{\*\sdfsreal 41.2}{\*\sdfsdef 41.2}\sdfsauto see the way you answered me\par}}"
)


class AppWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.songs = root / "Songs.db"
        self.words = root / "SongWords.db"
        self.users = root / "Users.db"
        self._create_source_databases()
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production-long-enough",
                "USERS_DB_PATH": str(self.users),
                "SONGS_DB_PATH": str(self.songs),
                "SONGWORDS_DB_PATH": str(self.words),
                "ADMIN_USERNAME": "Admin900",
                "ADMIN_INITIAL_PASSWORD": "initial-test-password",
                "SIGNUP_SECRET_CODE": "test-signup-code",
                "APP_ENV": "test",
                "HOST": "127.0.0.1",
                "PORT": 8000,
                "SESSION_COOKIE_SECURE": False,
                "BACKUP_DIR": str(root / "backups"),
            }
        )
        self.admin = self.app.test_client()

    def _create_source_databases(self):
        self.songs.touch()
        songs = connect_songs(str(self.songs))
        songs.executescript(
            """CREATE TABLE song (
                rowid INTEGER PRIMARY KEY NOT NULL UNIQUE,
                song_item_uid TEXT UNIQUE,
                song_rev_uid TEXT,
                song_uid TEXT,
                title TEXT NOT NULL COLLATE UTF8_U_CI,
                author TEXT COLLATE UTF8_U_CI,
                copyright TEXT COLLATE UTF8_U_CI,
                administrator TEXT COLLATE UTF8_U_CI,
                description TEXT,
                tags TEXT COLLATE UTF8_U_CI,
                reference_number TEXT COLLATE UTF8_U_CI,
                provider_id INTEGER DEFAULT -1,
                vendor_id INTEGER,
                presentation_id INTEGER,
                layout_revision INTEGER DEFAULT 1,
                revision INTEGER DEFAULT 1
            );"""
        )
        song_ids = [3164] + [index for index in range(1, 26)]
        for index, song_id in enumerate(song_ids):
            songs.execute(
                """INSERT INTO song
                   (rowid, song_item_uid, song_rev_uid, song_uid, title, author,
                    presentation_id, layout_revision, revision)
                   VALUES (?, ?, ?, ?, ?, '', 4, ?, ?)""",
                (
                    song_id,
                    f"PCI-{song_id:040d}",
                    f"revision-{song_id}",
                    f"song-{song_id}",
                    "TOBECHUKWU" if song_id == 3164 else f"Test Song {song_id}",
                    4_182_583_361_691_571_210 + index,
                    4_189_850_699_816_182_797 + index,
                ),
            )
        songs.commit()
        songs.close()

        words = sqlite3.connect(self.words)
        words.execute(
            """CREATE TABLE word (
                rowid INTEGER PRIMARY KEY NOT NULL UNIQUE,
                song_id INTEGER,
                words rtf,
                slide_uids TEXT,
                slide_layout_revisions int64a,
                slide_revisions int64a
            )"""
        )
        for index, song_id in enumerate(song_ids):
            slide_uids = ",".join(
                f"1-{__import__('uuid').uuid4()}".upper() for _ in range(4)
            )
            words.execute(
                """INSERT INTO word
                   (rowid, song_id, words, slide_uids, slide_layout_revisions, slide_revisions)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    song_id + 2088,
                    song_id,
                    TEST_RTF,
                    slide_uids,
                    sqlite3.Binary(struct.pack("<4Q", 4, 5, 6, 7)),
                    sqlite3.Binary(struct.pack("<Q", 8)),
                ),
            )
        words.commit()
        words.close()

    def tearDown(self):
        self.temporary.cleanup()

    @staticmethod
    def csrf(client, path):
        response = client.get(path)
        match = re.search(
            rb'<meta name="csrf-token" content="([^"]*)"', response.data
        )
        if not match:
            match = re.search(
                rb'name="csrf_token" value="([^"]*)"', response.data
            )
        if not match:
            raise AssertionError(f"No CSRF token in response for {path}")
        return match.group(1).decode()

    def login(self, client, username, password):
        token = self.csrf(client, "/login")
        response = client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": username,
                "password": password,
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)

    def test_editor_song_response_includes_feedback_only_when_changes_requested(self):
        with connect_users(str(self.users)) as conn:
            admin_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Admin900'"
            ).fetchone()["id"]
        editor = create_editor(
            str(self.users), admin_id, "Editor456", "editor-password"
        )
        feedback = "Please correct the second verse."
        with connect_users(str(self.users)) as conn:
            conn.execute(
                """UPDATE song_workflow
                   SET status = 'changes_requested', assigned_user_id = ?
                   WHERE song_id = 3164""",
                (editor["id"],),
            )
            conn.execute(
                """INSERT INTO reviews
                   (song_id, editor_id, reviewer_id, draft_version, content_json,
                    decision, feedback, submitted_at, resolved_at)
                   VALUES (3164, ?, ?, 1, '{}', 'changes_requested', ?,
                           '2026-01-01T00:00:00+00:00', '2026-01-01T00:01:00+00:00')""",
                (editor["id"], admin_id, feedback),
            )
            conn.commit()
        client = self.app.test_client()
        self.login(client, "Editor456", "editor-password")

        response = client.get("/api/songs/3164")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["feedback"], feedback)

        with connect_users(str(self.users)) as conn:
            conn.execute(
                "UPDATE song_workflow SET status = 'in_progress' WHERE song_id = 3164"
            )
            conn.commit()
        response = client.get("/api/songs/3164")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertIsNone(response.get_json()["feedback"])

    def test_draft_review_approval_updates_correct_rows_and_metadata(self):
        layout_revisions = bytes.fromhex(
            "0AE835667B73163A0AE836667B73163A0AE81A667B73163A"
        )
        slide_revisions = bytes.fromhex(
            "0AE8F86B7B73163A0AE833767B73163A0AE81B667B73163A"
        )
        words_conn = sqlite3.connect(self.words)
        words_conn.execute(
            """UPDATE word
               SET slide_layout_revisions = ?, slide_revisions = ?
               WHERE song_id = 3164""",
            (sqlite3.Binary(layout_revisions), sqlite3.Binary(slide_revisions)),
        )
        words_conn.commit()
        words_conn.close()
        previous_revision_max = max(
            struct.unpack("<3Q", layout_revisions)
            + struct.unpack("<3Q", slide_revisions)
        )
        before_songs = hashlib.sha256(self.songs.read_bytes()).hexdigest()
        before_words = hashlib.sha256(self.words.read_bytes()).hexdigest()
        admin_token = self.csrf(self.admin, "/login")
        self.login(self.admin, "Admin900", "initial-test-password")
        admin_token = self.csrf(self.admin, "/admin")
        response = self.admin.post(
            "/api/admin/users",
            json={"username": "Editor123", "password": "pass4"},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        editor = self.app.test_client()
        self.login(editor, "Editor123", "pass4")
        editor_token = self.csrf(editor, "/")

        conn = connect_users(str(self.users))
        try:
            editor_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Editor123'"
            ).fetchone()["id"]
            conn.execute(
                """UPDATE song_workflow SET status = 'assigned', assigned_user_id = ?,
                       assigned_at = '2026-01-01T00:00:00+00:00'
                   WHERE song_id = 3164""",
                (editor_id,),
            )
            conn.commit()
        finally:
            conn.close()

        source_conn = sqlite3.connect(self.songs)
        source_conn.row_factory = sqlite3.Row
        source_song = source_conn.execute(
            "SELECT song_item_uid, song_rev_uid, song_uid FROM song WHERE rowid = 3164"
        ).fetchone()
        original_uids = tuple(source_song)
        source_conn.close()

        response = editor.get("/api/songs/3164")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        song = response.get_json()
        self.assertEqual(len(song["content"]["slides"]), 4)
        song["content"]["title"] = "TOBECHUKWU updated"
        song["content"]["slides"][0]["paragraphs"][0]["text"] = "TOBECHUKWU UPDATED"
        response = editor.put(
            "/api/songs/3164/draft",
            json={**song["content"], "version": song["version"]},
            headers={"X-CSRF-Token": editor_token},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        saved = response.get_json()
        self.assertEqual(
            hashlib.sha256(self.songs.read_bytes()).hexdigest(), before_songs
        )
        self.assertEqual(
            hashlib.sha256(self.words.read_bytes()).hexdigest(), before_words
        )

        response = editor.post(
            "/api/songs/3164/submit",
            json={"version": saved["version"]},
            headers={"X-CSRF-Token": editor_token},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        review_id = response.get_json()["review_id"]
        response = editor.get("/api/admin/reviews")
        self.assertEqual(response.status_code, 403)

        admin_token = self.csrf(self.admin, "/admin")
        response = self.admin.get(f"/api/admin/reviews/{review_id}")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        response = self.admin.patch(
            f"/api/admin/reviews/{review_id}",
            json={"title": "Reviewed title", "author": "Reviewed author"},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["title"], "Reviewed title")
        response = self.admin.get(f"/api/admin/reviews/{review_id}")
        self.assertEqual(
            response.get_json()["submitted"]["title"], "Reviewed title"
        )
        response = self.admin.post(
            f"/api/admin/reviews/{review_id}/approve",
            json={},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))

        source_conn = sqlite3.connect(self.songs)
        source_conn.row_factory = sqlite3.Row
        updated_song = source_conn.execute(
            """SELECT title, author, presentation_id, layout_revision, revision,
                      song_item_uid, song_rev_uid, song_uid
               FROM song WHERE rowid = 3164"""
        ).fetchone()
        self.assertEqual(updated_song["title"], "Reviewed title")
        self.assertEqual(updated_song["author"], "Reviewed author")
        self.assertEqual(updated_song["presentation_id"], 0)
        self.assertGreater(updated_song["layout_revision"], 0)
        self.assertGreater(updated_song["layout_revision"], previous_revision_max)
        self.assertGreater(updated_song["revision"], 0)
        self.assertEqual(
            tuple(updated_song[name] for name in ("song_item_uid", "song_rev_uid", "song_uid")),
            original_uids,
        )
        source_conn.close()

        words_conn = sqlite3.connect(self.words)
        words_conn.row_factory = sqlite3.Row
        updated_word = words_conn.execute(
            """SELECT rowid, words, slide_uids, slide_layout_revisions, slide_revisions
               FROM word WHERE song_id = 3164"""
        ).fetchone()
        self.assertEqual(updated_word["rowid"], 5252)
        self.assertEqual(updated_word["words"].count(r"\sdslidemarker"), 3)
        self.assertEqual(len(updated_word["slide_uids"].split(",")), 4)
        self.assertEqual(len(updated_word["slide_layout_revisions"]), 32)
        self.assertEqual(len(updated_word["slide_revisions"]), 8)
        words_conn.close()

        with connect_users(str(self.users)) as workflow_conn:
            state = workflow_conn.execute(
                "SELECT status FROM song_workflow WHERE song_id = 3164"
            ).fetchone()["status"]
        self.assertEqual(state, "approved")

    def test_concurrent_claims_never_overlap(self):
        with connect_users(str(self.users)) as conn:
            admin_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Admin900'"
            ).fetchone()["id"]
        first = create_editor(
            str(self.users), admin_id, "Editor111", "first-editor-password"
        )
        second = create_editor(
            str(self.users), admin_id, "Editor222", "second-editor-password"
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(
                    claim_batch,
                    str(self.users),
                    str(self.songs),
                    str(self.words),
                    first["id"],
                    10,
                ),
                pool.submit(
                    claim_batch,
                    str(self.users),
                    str(self.songs),
                    str(self.words),
                    second["id"],
                    10,
                ),
            ]
            batches = [future.result(timeout=30) for future in futures]
        ids = [{song["song_id"] for song in batch["songs"]} for batch in batches]
        self.assertEqual(len(ids[0]), 10)
        self.assertEqual(len(ids[1]), 10)
        self.assertTrue(ids[0].isdisjoint(ids[1]))

    def test_user_songs_order_recent_in_progress_assignments_first(self):
        with connect_users(str(self.users)) as conn:
            admin_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Admin900'"
            ).fetchone()["id"]
        editor = create_editor(
            str(self.users), admin_id, "EditorRecent", "recent-password"
        )
        with connect_users(str(self.users)) as conn:
            conn.executemany(
                """UPDATE song_workflow
                   SET status = ?, assigned_user_id = ?, assigned_at = ?
                   WHERE song_id = ?""",
                [
                    ("in_progress", editor["id"], "2026-01-01T00:00:00+00:00", 1),
                    ("in_progress", editor["id"], "2026-02-01T00:00:00+00:00", 2),
                    ("assigned", editor["id"], "2026-03-01T00:00:00+00:00", 3),
                ],
            )

        songs = list_user_songs(
            str(self.users), str(self.songs), editor["id"]
        )
        self.assertEqual([song["song_id"] for song in songs[:3]], [2, 1, 3])
        self.assertEqual(
            [song["status"] for song in songs[:3]],
            ["in_progress", "in_progress", "assigned"],
        )

    def test_available_songs_order_non_english_first_when_classification_exists(self):
        with connect_users(str(self.users)) as conn:
            admin_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Admin900'"
            ).fetchone()["id"]
        create_editor(
            str(self.users), admin_id, "EditorLanguage", "language-password"
        )
        client = self.app.test_client()
        self.login(client, "EditorLanguage", "language-password")

        response = client.get("/api/songs/available")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [song["song_id"] for song in response.get_json()["songs"][:3]],
            [1, 2, 3],
        )

        classification_path = Path(
            self.app.config["SONGCLASSIFICATION_DB_PATH"]
        )
        connection = sqlite3.connect(classification_path)
        try:
            connection.execute(
                """CREATE TABLE songclassification (
                       song_id INTEGER PRIMARY KEY,
                       is_english INTEGER NOT NULL
                           CHECK (is_english IN (0, 1))
                   )"""
            )
            connection.executemany(
                "INSERT INTO songclassification (song_id, is_english) "
                "VALUES (?, ?)",
                [(1, 1), (2, 0), (3, 0), (3164, 0)],
            )
            connection.commit()
        finally:
            connection.close()

        response = client.get("/api/songs/available")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [song["song_id"] for song in response.get_json()["songs"][:3]],
            [2, 3, 3164],
        )
        response = client.post(
            "/api/batches",
            json={"size": 10},
            headers={"X-CSRF-Token": self.csrf(client, "/")},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            [song["song_id"] for song in response.get_json()["songs"][:3]],
            [2, 3, 3164],
        )

    def test_claim_batch_caps_active_todo_work_at_fifty(self):
        with connect_users(str(self.users)) as conn:
            admin_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Admin900'"
            ).fetchone()["id"]
        editor = create_editor(
            str(self.users), admin_id, "EditorLimit", "editor-password"
        )
        now = "2026-01-01T00:00:00+00:00"
        with connect_users(str(self.users)) as conn:
            conn.executemany(
                """INSERT INTO song_workflow
                   (song_id, status, assigned_user_id, updated_at)
                   VALUES (?, 'assigned', ?, ?)""",
                [(10_000 + index, editor["id"], now) for index in range(48)],
            )
            conn.execute(
                """UPDATE song_workflow
                   SET status = 'changes_requested', assigned_user_id = ?
                   WHERE song_id = 3164""",
                (editor["id"],),
            )
            conn.execute(
                """UPDATE song_workflow
                   SET status = 'in_review', assigned_user_id = ?
                   WHERE song_id = 1""",
                (editor["id"],),
            )
            conn.execute(
                """UPDATE song_workflow
                   SET status = 'approved', assigned_user_id = ?
                   WHERE song_id = 2""",
                (editor["id"],),
            )
            conn.commit()

        result = claim_batch(
            str(self.users), str(self.songs), str(self.words), editor["id"], 10
        )
        self.assertEqual(result["claimed_count"], 1)
        with connect_users(str(self.users)) as conn:
            active_count = conn.execute(
                """SELECT COUNT(*) FROM song_workflow
                   WHERE assigned_user_id = ?
                     AND status IN ('assigned', 'in_progress', 'changes_requested')""",
                (editor["id"],),
            ).fetchone()[0]
            self.assertEqual(active_count, 50)
            self.assertEqual(
                conn.execute(
                    """SELECT COUNT(*) FROM song_workflow
                       WHERE assigned_user_id = ? AND status = 'in_review'""",
                    (editor["id"],),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute(
                    """SELECT COUNT(*) FROM song_workflow
                       WHERE assigned_user_id = ? AND status = 'approved'""",
                    (editor["id"],),
                ).fetchone()[0],
                1,
            )
        with self.assertRaises(WorkflowError) as raised:
            claim_batch(
                str(self.users), str(self.songs), str(self.words), editor["id"], 10
            )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("already have 50 songs", str(raised.exception))

        client = self.app.test_client()
        self.login(client, "EditorLimit", "editor-password")
        response = client.post(
            "/api/batches",
            json={"size": 10},
            headers={"X-CSRF-Token": self.csrf(client, "/")},
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("already have 50 songs", response.get_json()["error"])

    def test_login_requires_csrf_and_admin_endpoints_require_role(self):
        response = self.admin.post(
            "/login",
            data={"username": "Admin900", "password": "initial-test-password"},
        )
        self.assertEqual(response.status_code, 400)
        self.login(self.admin, "Admin900", "initial-test-password")
        response = self.admin.get("/api/admin/stats")
        self.assertEqual(response.status_code, 200)
        response = self.admin.get("/api/admin/export/databases.zip")
        self.assertEqual(response.status_code, 200)
        with ZipFile(io.BytesIO(response.data)) as archive:
            self.assertEqual(
                set(archive.namelist()), {"Songs.db", "SongWords.db"}
            )

    def test_self_signup_requires_secret_code_and_creates_editor_account(self):
        client = self.app.test_client()
        token = self.csrf(client, "/login")

        missing_csrf = client.post(
            "/signup",
            data={
                "username": "NewEditor",
                "password": "new-editor-password",
                "signup_code": "test-signup-code",
            },
        )
        self.assertEqual(missing_csrf.status_code, 400)

        rejected = client.post(
            "/signup",
            data={
                "csrf_token": token,
                "username": "NewEditor",
                "password": "new-editor-password",
                "signup_code": "wrong-code",
            },
        )
        self.assertEqual(rejected.status_code, 403)
        with connect_users(str(self.users)) as conn:
            self.assertIsNone(
                conn.execute(
                    "SELECT id FROM users WHERE username = 'NewEditor'"
                ).fetchone()
            )

        self.app.config["SIGNUP_SECRET_CODE"] = ""
        unavailable = client.post(
            "/signup",
            data={
                "csrf_token": token,
                "username": "NewEditor",
                "password": "new-editor-password",
                "signup_code": "test-signup-code",
            },
        )
        self.assertEqual(unavailable.status_code, 403)
        self.app.config["SIGNUP_SECRET_CODE"] = "test-signup-code"

        created = client.post(
            "/signup",
            data={
                "csrf_token": token,
                "username": "NewEditor",
                "password": "new-editor-password",
                "signup_code": "test-signup-code",
            },
            follow_redirects=True,
        )
        self.assertEqual(created.status_code, 200)
        self.assertEqual(client.get("/api/me").get_json()["user"]["role"], "editor")
        with connect_users(str(self.users)) as conn:
            user = conn.execute(
                "SELECT id, role, active FROM users WHERE username = 'NewEditor'"
            ).fetchone()
            audit = conn.execute(
                """SELECT actor_id, action FROM audit_log
                   WHERE action = 'editor_self_registered'"""
            ).fetchone()
        self.assertEqual(user["role"], "editor")
        self.assertEqual(user["active"], 1)
        self.assertIsNone(audit["actor_id"])

    def test_admin_can_create_unique_timestamped_database_backups(self):
        backup_root = Path(self.app.config["BACKUP_DIR"])
        self.assertFalse(backup_root.exists())
        self.login(self.admin, "Admin900", "initial-test-password")
        csrf_token = self.csrf(self.admin, "/admin")

        response = self.admin.post("/api/admin/backups")
        self.assertEqual(response.status_code, 400)

        backup_names = []
        for _ in range(2):
            response = self.admin.post(
                "/api/admin/backups",
                headers={"X-CSRF-Token": csrf_token},
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            backup_name = response.get_json()["backup"]
            backup_names.append(backup_name)
            backup_path = backup_root / backup_name
            self.assertTrue(
                re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{6}_UTC_[a-f0-9]{32}",
                    backup_name,
                )
            )
            self.assertEqual(
                {path.name for path in backup_path.iterdir()},
                {"Songs.db", "SongWords.db"},
            )
            for database_name in ("Songs.db", "SongWords.db"):
                conn = sqlite3.connect(backup_path / database_name)
                try:
                    self.assertEqual(
                        conn.execute("PRAGMA integrity_check").fetchone()[0],
                        "ok",
                    )
                finally:
                    conn.close()

        self.assertEqual(len(set(backup_names)), 2)

    def test_source_and_workflow_changes_roll_back_together_on_word_write_failure(self):
        source = load_source_song(str(self.songs), str(self.words), 3164)
        with connect_users(str(self.users)) as conn:
            admin_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Admin900'"
            ).fetchone()["id"]
            conn.execute(
                """UPDATE song_workflow SET status = 'in_review',
                       assigned_user_id = ? WHERE song_id = 3164""",
                (admin_id,),
            )
            conn.execute(
                """INSERT INTO reviews
                   (song_id, editor_id, draft_version, content_json, decision, submitted_at)
                   VALUES (3164, ?, 1, ?, 'submitted', '2026-01-01T00:00:00+00:00')""",
                (admin_id, json.dumps(source["content"])),
            )
            conn.commit()
        words_conn = sqlite3.connect(self.words)
        words_conn.execute(
            """CREATE TRIGGER fail_word_update BEFORE UPDATE ON word
               BEGIN SELECT RAISE(ABORT, 'injected update failure'); END"""
        )
        words_conn.commit()
        words_conn.close()

        with self.assertRaises(DatabaseError):
            approve_source_update(
                str(self.songs),
                str(self.words),
                3164,
                source["source_token"],
                source["content"],
                users_path=str(self.users),
                reviewer_id=admin_id,
                review_id=1,
            )

        song_conn = sqlite3.connect(self.songs)
        title = song_conn.execute(
            "SELECT title FROM song WHERE rowid = 3164"
        ).fetchone()[0]
        song_conn.close()
        with connect_users(str(self.users)) as conn:
            workflow = conn.execute(
                "SELECT status FROM song_workflow WHERE song_id = 3164"
            ).fetchone()["status"]
            decision = conn.execute(
                "SELECT decision FROM reviews WHERE id = 1"
            ).fetchone()["decision"]
        self.assertEqual(title, "TOBECHUKWU")
        self.assertEqual(workflow, "in_review")
        self.assertEqual(decision, "submitted")

    def test_admin_inventory_release_and_editor_deactivation(self):
        self.login(self.admin, "Admin900", "initial-test-password")
        admin_token = self.csrf(self.admin, "/admin")
        for username in ("abc", "Editor-123"):
            response = self.admin.post(
                "/api/admin/users",
                json={"username": username, "password": "pass4"},
                headers={"X-CSRF-Token": admin_token},
            )
            self.assertEqual(response.status_code, 422)
        response = self.admin.post(
            "/api/admin/users",
            json={"username": "Editor123", "password": "abc"},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 422)
        response = self.admin.post(
            "/api/admin/users",
            json={"username": "Editor123", "password": "pass4"},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        editor = self.app.test_client()
        self.login(editor, "Editor123", "pass4")

        with connect_users(str(self.users)) as conn:
            editor_id = conn.execute(
                "SELECT id FROM users WHERE username = 'Editor123'"
            ).fetchone()["id"]
            conn.execute(
                """UPDATE song_workflow SET status = 'in_progress',
                       assigned_user_id = ?, assigned_at = '2026-01-01T00:00:00+00:00'
                   WHERE song_id = 3164""",
                (editor_id,),
            )
            conn.execute(
                """INSERT INTO drafts
                   (song_id, editor_id, content_json, source_token, updated_at)
                   VALUES (3164, ?, '{}', 'test-token', '2026-01-01T00:00:00+00:00')""",
                (editor_id,),
            )
            conn.commit()

        response = self.admin.get("/api/admin/songs?status=in_progress")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            any(song["song_id"] == 3164 for song in response.get_json()["songs"])
        )
        response = self.admin.post(
            "/api/admin/songs/3164/release",
            json={"discard_draft": False},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 409)
        response = self.admin.post(
            "/api/admin/songs/3164/release",
            json={"discard_draft": True},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        with connect_users(str(self.users)) as conn:
            state = conn.execute(
                "SELECT status, assigned_user_id FROM song_workflow WHERE song_id = 3164"
            ).fetchone()
            draft = conn.execute(
                "SELECT 1 FROM drafts WHERE song_id = 3164"
            ).fetchone()
        self.assertEqual(state["status"], "todo")
        self.assertIsNone(state["assigned_user_id"])
        self.assertIsNone(draft)

        response = self.admin.patch(
            f"/api/admin/users/{editor_id}",
            json={"active": False},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(editor.get("/api/me").status_code, 401)

    def test_admin_can_promote_editor_and_existing_session_gets_admin_role(self):
        self.login(self.admin, "Admin900", "initial-test-password")
        admin_token = self.csrf(self.admin, "/admin")
        response = self.admin.post(
            "/api/admin/users",
            json={"username": "Promote4", "password": "pass4"},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        promoted_user_id = response.get_json()["user"]["id"]

        editor = self.app.test_client()
        self.login(editor, "Promote4", "pass4")
        editor_token = self.csrf(editor, "/")
        response = editor.post(
            f"/api/admin/users/{promoted_user_id}/promote",
            json={},
            headers={"X-CSRF-Token": editor_token},
        )
        self.assertEqual(response.status_code, 403)

        response = self.admin.post(
            f"/api/admin/users/{promoted_user_id}/promote",
            json={},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["user"]["role"], "admin")
        self.assertEqual(editor.get("/api/admin/stats").status_code, 200)
        response = editor.get("/", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Admin Promote4", response.data)

        response = self.admin.post(
            f"/api/admin/users/{promoted_user_id}/promote",
            json={},
            headers={"X-CSRF-Token": admin_token},
        )
        self.assertEqual(response.status_code, 409)
        with connect_users(str(self.users)) as conn:
            audit = conn.execute(
                """SELECT action FROM audit_log
                   WHERE action = 'editor_promoted_to_admin'"""
            ).fetchone()
        self.assertIsNotNone(audit)

    def test_admin_song_inventory_uses_ten_item_offset_pages_and_filters(self):
        self.login(self.admin, "Admin900", "initial-test-password")
        pages = []
        for page in (1, 2, 3):
            response = self.admin.get(f"/api/admin/songs?page={page}")
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            result = response.get_json()
            self.assertEqual(result["page"], page)
            self.assertEqual(result["page_size"], 10)
            self.assertEqual(result["total_count"], 26)
            self.assertEqual(result["total_pages"], 3)
            pages.extend(song["song_id"] for song in result["songs"])
            self.assertEqual(len(result["songs"]), 10 if page < 3 else 6)
        self.assertEqual(len(set(pages)), 26)

        response = self.admin.get("/api/admin/songs?q=TOBECHUKWU")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["total_count"], 1)
        self.assertEqual(result["songs"][0]["song_id"], 3164)

        response = self.admin.get("/api/admin/songs?page=0")
        self.assertEqual(response.status_code, 422)

    def test_existing_users_db_login_number_column_is_migrated(self):
        legacy_path = Path(self.temporary.name) / "LegacyUsers.db"
        legacy = sqlite3.connect(legacy_path)
        legacy.execute(
            """CREATE TABLE users (
                   id INTEGER PRIMARY KEY,
                   login_number TEXT NOT NULL UNIQUE,
                   password_hash TEXT NOT NULL,
                   role TEXT NOT NULL,
                   active INTEGER NOT NULL,
                   created_at TEXT NOT NULL,
                   updated_at TEXT NOT NULL
               )"""
        )
        legacy.execute(
            """INSERT INTO users
               (login_number, password_hash, role, active, created_at, updated_at)
               VALUES ('LegacyEditor1', 'legacy-hash', 'editor', 1, 'now', 'now')"""
        )
        legacy.commit()
        legacy.close()

        initialize_users_db(str(legacy_path), "NewAdmin1", "AdminPass4")

        with connect_users(str(legacy_path)) as conn:
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(users)")
            }
            legacy_editor = conn.execute(
                """SELECT username, password_hash FROM users
                   WHERE username = 'LegacyEditor1'"""
            ).fetchone()
        self.assertIn("username", columns)
        self.assertNotIn("login_number", columns)
        self.assertEqual(legacy_editor["password_hash"], "legacy-hash")

    def test_app_starts_without_source_databases_and_initializes_when_added(self):
        late_root = Path(self.temporary.name) / "late-mounted"
        late_root.mkdir()
        late_songs = late_root / "Songs.db"
        late_words = late_root / "SongWords.db"
        late_users = late_root / "Users.db"
        late_users.touch()
        app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production-long-enough",
                "USERS_DB_PATH": str(late_users),
                "SONGS_DB_PATH": str(late_songs),
                "SONGWORDS_DB_PATH": str(late_words),
                "ADMIN_USERNAME": "LateAdmin",
                "ADMIN_INITIAL_PASSWORD": "initial-test-password",
                "APP_ENV": "test",
                "SESSION_COOKIE_SECURE": False,
                "BACKUP_DIR": str(late_root / "backups"),
            }
        )
        client = app.test_client()
        response = client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        response = client.get("/readyz")
        self.assertEqual(response.status_code, 503)

        shutil.copy2(self.songs, late_songs)
        response = client.get("/readyz")
        self.assertEqual(response.status_code, 503)
        shutil.copy2(self.words, late_words)

        response = client.get("/readyz")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        with connect_users(str(late_users)) as conn:
            workflow_count = conn.execute(
                "SELECT COUNT(*) FROM song_workflow"
            ).fetchone()[0]
        self.assertEqual(workflow_count, 26)

    def test_default_songs_are_archived_removed_and_not_removed_again(self):
        root = Path(self.temporary.name) / "default-song-cleanup"
        root.mkdir()
        songs_path = root / "Songs.db"
        words_path = root / "SongWords.db"
        users_path = root / "Users.db"
        shutil.copy2(self.songs, songs_path)
        shutil.copy2(self.words, words_path)
        indexed_source = sqlite3.connect(songs_path)

        def reverse_collation(left, right):
            left_folded = left.casefold()
            right_folded = right.casefold()
            return (left_folded < right_folded) - (left_folded > right_folded)

        indexed_source.create_collation("UTF8_U_CI", reverse_collation)
        indexed_source.execute(
            "CREATE INDEX test_song_title_idx ON song(title)"
        )
        indexed_source.close()
        csv_path = root / "default-songs.csv"
        csv_path.write_text(
            "Song,Author\nTest Song 1,\nTest Song 2,Another Author\n",
            encoding="utf-8",
        )
        initialize_users_db(str(users_path), "CleanupAdmin", "admin-password")
        with connect_users(str(users_path)) as conn:
            admin_id = conn.execute(
                "SELECT id FROM users WHERE username = 'CleanupAdmin'"
            ).fetchone()["id"]
        editor = create_editor(
            str(users_path), admin_id, "CleanupEditor", "editor-password"
        )
        with connect_users(str(users_path)) as conn:
            cursor = conn.execute(
                """INSERT INTO batches
                   (user_id, requested_size, status, created_at)
                   VALUES (?, 10, 'active', '2026-01-01T00:00:00+00:00')""",
                (editor["id"],),
            )
            batch_id = cursor.lastrowid
            unrelated_batch_id = conn.execute(
                """INSERT INTO batches
                   (user_id, requested_size, status, created_at)
                   VALUES (?, 10, 'active', '2026-01-01T00:00:00+00:00')""",
                (editor["id"],),
            ).lastrowid
            conn.execute(
                """INSERT INTO song_workflow
                   (song_id, status, assigned_user_id, batch_id, updated_at)
                   VALUES (1, 'in_review', ?, ?, '2026-01-01T00:00:00+00:00')""",
                (editor["id"], batch_id),
            )
            conn.execute(
                """INSERT INTO drafts
                   (song_id, editor_id, content_json, source_token, updated_at)
                   VALUES (1, ?, '{}', 'source-token', '2026-01-01T00:00:00+00:00')""",
                (editor["id"],),
            )
            conn.execute(
                """INSERT INTO reviews
                   (song_id, editor_id, draft_version, content_json, decision, submitted_at)
                   VALUES (1, ?, 1, '{}', 'submitted', '2026-01-01T00:00:00+00:00')""",
                (editor["id"],),
            )
            conn.execute(
                """INSERT INTO audit_log
                   (actor_id, action, song_id, created_at)
                   VALUES (?, 'draft_saved', 1, '2026-01-01T00:00:00+00:00')""",
                (editor["id"],),
            )
            conn.commit()

        config = dict(self.app.config)
        config.update(
            USERS_DB_PATH=str(users_path),
            SONGS_DB_PATH=str(songs_path),
            SONGWORDS_DB_PATH=str(words_path),
            DEFAULT_SONGS_DB_PATH=str(root / "DefaultSongs.db"),
            DEFAULT_SONGWORDS_DB_PATH=str(root / "DefaultSongWords.db"),
            DEFAULT_SONGS_CSV_PATH=str(csv_path),
        )
        app = create_app(config)
        with connect_songs(str(songs_path), read_only=True) as conn:
            self.assertIsNone(
                conn.execute("SELECT 1 FROM song WHERE rowid = 1").fetchone()
            )
            self.assertIsNotNone(
                conn.execute("SELECT 1 FROM song WHERE rowid = 2").fetchone()
            )
            self.assertEqual(
                conn.execute("PRAGMA integrity_check").fetchone()[0], "ok"
            )
        words = sqlite3.connect(words_path)
        self.assertIsNone(
            words.execute("SELECT 1 FROM word WHERE song_id = 1").fetchone()
        )
        self.assertIsNotNone(
            words.execute("SELECT 1 FROM word WHERE song_id = 2").fetchone()
        )
        words.close()

        archived_songs = sqlite3.connect(root / "DefaultSongs.db")
        self.assertEqual(
            archived_songs.execute("SELECT rowid FROM song").fetchall(), [(1,)]
        )
        self.assertEqual(
            archived_songs.execute(
                "SELECT title, author FROM song WHERE rowid = 1"
            ).fetchone(),
            ("Test Song 1", ""),
        )
        archived_songs.close()
        archived_words = sqlite3.connect(root / "DefaultSongWords.db")
        self.assertEqual(
            archived_words.execute("SELECT song_id FROM word").fetchall(), [(1,)]
        )
        self.assertEqual(
            archived_words.execute(
                "SELECT words FROM word WHERE song_id = 1"
            ).fetchone(),
            (TEST_RTF,),
        )
        archived_words.close()

        with connect_users(str(users_path)) as conn:
            for table in ("song_workflow", "drafts", "reviews", "audit_log"):
                self.assertIsNone(
                    conn.execute(
                        f"SELECT 1 FROM {table} WHERE song_id = 1 LIMIT 1"
                    ).fetchone()
                )
            self.assertEqual(
                conn.execute(
                    "SELECT status FROM batches WHERE id = ?", (batch_id,)
                ).fetchone()["status"],
                "completed",
            )
            self.assertEqual(
                conn.execute(
                    "SELECT status FROM batches WHERE id = ?", (unrelated_batch_id,)
                ).fetchone()["status"],
                "active",
            )

        client = app.test_client()
        self.login(client, "CleanupEditor", "editor-password")
        response = client.get("/api/songs/1")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.get_json()["error"],
            "This song is no longer available. Reload the page to update your list.",
        )
        csrf_token = self.csrf(client, "/")
        response = client.post(
            "/api/songs/1/submit",
            json={"version": 1},
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.get_json()["error"],
            "This song is no longer available. Reload the page to update your list.",
        )

        archived_songs = sqlite3.connect(root / "DefaultSongs.db")
        song_columns = [
            row[1] for row in archived_songs.execute("PRAGMA table_info(song)")
        ]
        archived_song = archived_songs.execute(
            "SELECT * FROM song WHERE rowid = 1"
        ).fetchone()
        archived_songs.close()
        source_songs = connect_songs(str(songs_path))
        source_songs.execute(
            f"INSERT INTO song ({', '.join(song_columns)}) VALUES "
            f"({', '.join('?' for _ in song_columns)})",
            archived_song,
        )
        source_songs.commit()
        source_songs.close()

        archived_words = sqlite3.connect(root / "DefaultSongWords.db")
        word_columns = [
            row[1] for row in archived_words.execute("PRAGMA table_info(word)")
        ]
        archived_word = archived_words.execute(
            "SELECT * FROM word WHERE song_id = 1"
        ).fetchone()
        archived_words.close()
        source_words = sqlite3.connect(words_path)
        source_words.execute(
            f"INSERT INTO word ({', '.join(word_columns)}) VALUES "
            f"({', '.join('?' for _ in word_columns)})",
            archived_word,
        )
        source_words.commit()
        source_words.close()

        create_app(config)
        source_songs = sqlite3.connect(songs_path)
        self.assertIsNotNone(
            source_songs.execute("SELECT 1 FROM song WHERE rowid = 1").fetchone()
        )
        source_songs.close()


if __name__ == "__main__":
    unittest.main()
