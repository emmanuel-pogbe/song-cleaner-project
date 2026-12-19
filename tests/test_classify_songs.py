import contextlib
import hashlib
import importlib.util
import io
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CLASSIFIER_PATH = PROJECT_ROOT / "song_cleaner" / "classify-songs.py"
SONG_CLEANER_PATH = str(PROJECT_ROOT / "song_cleaner")
SDK_STUB = types.ModuleType("typesafe_sdk")
SDK_STUB.Noul = lambda **kwargs: kwargs
SDK_STUB.TypeSafeClient = object

sys.path.insert(0, SONG_CLEANER_PATH)
try:
    with patch.dict(sys.modules, {"typesafe_sdk": SDK_STUB}):
        spec = importlib.util.spec_from_file_location(
            "classify_songs", CLASSIFIER_PATH
        )
        classifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(classifier)
finally:
    sys.path.remove(SONG_CLEANER_PATH)


class SongClassificationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        self.songs_db = root / "Songs.db"
        self.songwords_db = root / "SongWords.db"
        self.output_db = root / "songclassification.db"
        self.lyrics = r"{\rtf1\ansi{\pard\plain hello\par}}"
        self._create_sources(
            songs=[(1, "English song"), (2, "Mixed song")],
            words=[
                (1, 1, self.lyrics, ""),
                (2, 2, self.lyrics, ""),
            ],
        )

    def _create_sources(self, songs, words):
        with contextlib.closing(sqlite3.connect(self.songs_db)) as connection:
            with connection:
                connection.execute(
                    "CREATE TABLE song "
                    "(rowid INTEGER PRIMARY KEY, title TEXT NOT NULL)"
                )
                connection.executemany(
                    "INSERT INTO song (rowid, title) VALUES (?, ?)", songs
                )
        with contextlib.closing(sqlite3.connect(self.songwords_db)) as connection:
            with connection:
                connection.execute(
                    "CREATE TABLE word (rowid INTEGER PRIMARY KEY, "
                    "song_id INTEGER, words TEXT, slide_uids TEXT)"
                )
                connection.executemany(
                    "INSERT INTO word "
                    "(rowid, song_id, words, slide_uids) VALUES (?, ?, ?, ?)",
                    words,
                )

    def test_classifies_and_resumes_without_modifying_source_databases(self):
        source_hashes = [
            hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (self.songs_db, self.songwords_db)
        ]
        output = io.StringIO()
        with (
            patch.object(classifier, "JEV_API_KEY", "test-key"),
            patch.object(
                classifier, "_classify_state", side_effect=[True, False]
            ) as classify_state,
            contextlib.redirect_stdout(output),
        ):
            classifier.classify_all_songs_in_Songs_db(
                self.songs_db, self.songwords_db, self.output_db
            )

        self.assertEqual(classify_state.call_count, 2)
        with contextlib.closing(sqlite3.connect(self.output_db)) as connection:
            rows = connection.execute(
                "SELECT song_id, is_english FROM songclassification "
                "ORDER BY song_id"
            ).fetchall()
        self.assertEqual(rows, [(1, 1), (2, 0)])
        self.assertEqual(
            source_hashes,
            [
                hashlib.sha256(path.read_bytes()).hexdigest()
                for path in (self.songs_db, self.songwords_db)
            ],
        )
        self.assertIn("English song", output.getvalue())
        self.assertIn("state length=", output.getvalue())
        self.assertIn("elapsed=", output.getvalue())
        self.assertIn("Total classification time:", output.getvalue())

        with (
            patch.object(classifier, "JEV_API_KEY", "test-key"),
            patch.object(classifier, "_classify_state") as classify_state,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            classifier.classify_all_songs_in_Songs_db(
                self.songs_db, self.songwords_db, self.output_db
            )
        classify_state.assert_not_called()

    def test_missing_lyrics_default_to_english_and_later_songs_continue(self):
        with contextlib.closing(sqlite3.connect(self.songwords_db)) as connection:
            with connection:
                connection.execute(
                    "UPDATE word SET words = '' WHERE song_id = 2"
                )
        with contextlib.closing(sqlite3.connect(self.songs_db)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO song (rowid, title) VALUES (3, 'No lyric row')"
                )

        output = io.StringIO()
        with (
            patch.object(classifier, "JEV_API_KEY", "test-key"),
            patch.object(classifier, "_classify_state", return_value=True) as classify_state,
            contextlib.redirect_stdout(output),
        ):
            classifier.classify_all_songs_in_Songs_db(
                self.songs_db, self.songwords_db, self.output_db
            )

        self.assertEqual(classify_state.call_count, 1)
        with contextlib.closing(sqlite3.connect(self.output_db)) as connection:
            rows = connection.execute(
                "SELECT song_id, is_english FROM songclassification "
                "ORDER BY song_id"
            ).fetchall()
        self.assertEqual(rows, [(1, 1), (2, 1), (3, 1)])
        self.assertIn("song ID 2", output.getvalue())
        self.assertIn("song ID 3", output.getvalue())
        self.assertIn("defaulted to is_english=1", output.getvalue())

    def test_api_failure_defaults_that_song_and_continues(self):
        with contextlib.closing(sqlite3.connect(self.songs_db)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO song (rowid, title) VALUES (3, 'Third song')"
                )
        with contextlib.closing(sqlite3.connect(self.songwords_db)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO word "
                    "(rowid, song_id, words, slide_uids) VALUES (?, ?, ?, ?)",
                    (3, 3, self.lyrics, ""),
                )

        output = io.StringIO()
        with (
            patch.object(classifier, "JEV_API_KEY", "test-key"),
            patch.object(
                classifier,
                "_classify_state",
                side_effect=[True, RuntimeError("mock JEV failure"), False],
            ),
            contextlib.redirect_stdout(output),
        ):
            classifier.classify_all_songs_in_Songs_db(
                self.songs_db, self.songwords_db, self.output_db
            )

        with contextlib.closing(sqlite3.connect(self.output_db)) as connection:
            rows = connection.execute(
                "SELECT song_id, is_english FROM songclassification "
                "ORDER BY song_id"
            ).fetchall()
        self.assertEqual(rows, [(1, 1), (2, 1), (3, 0)])
        self.assertIn("defaulted to is_english=1", output.getvalue())
        self.assertIn("'Third song'", output.getvalue())
        self.assertIn("Total classification time:", output.getvalue())


if __name__ == "__main__":
    unittest.main()
