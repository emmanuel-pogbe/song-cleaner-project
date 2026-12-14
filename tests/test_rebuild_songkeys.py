import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from rebuild_songkeys import rebuild, rtf_to_plain, tokenize


class SongKeysRebuildTests(unittest.TestCase):
    def test_rtf_decoder_reads_text_and_ignores_rtf_destinations(self):
        source = (
            r"{\rtf1\ansi\ansicpg1252"
            r"{\fonttbl{\f0 Arial;}}{\colortbl;}"
            r"{\pard\plain\f0 Jesus\'92s power \u8217?children "
            r"{\b bold} {\*\private ignored text} \tab more\line second\par}}"
        )

        plain = rtf_to_plain(source)

        self.assertIn("Jesus\u2019s power \u2019children", plain)
        self.assertIn("bold", plain)
        self.assertNotIn("ignored", plain)
        self.assertEqual(
            tokenize(plain),
            {"jesuss", "power", "children", "bold", "more", "second"},
        )

    def test_multiple_apostrophes_remain_in_one_search_term(self):
        self.assertEqual(tokenize("Calv'ry's mountain"), {"calvrys", "mountain"})

    def test_rebuild_ors_field_flags_and_produces_valid_database(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            songs_db = root / "Songs.db"
            words_db = root / "SongWords.db"
            output_db = root / "SongKeys.db"

            with closing(sqlite3.connect(songs_db)) as songs:
                with songs:
                    songs.execute(
                        """CREATE TABLE song (
                            rowid INTEGER PRIMARY KEY,
                            title TEXT NOT NULL,
                            author TEXT,
                            copyright TEXT,
                            administrator TEXT,
                            description TEXT,
                            tags TEXT,
                            reference_number TEXT
                        )"""
                    )
                    songs.execute(
                        """INSERT INTO song VALUES (
                            1, 'Amazing Grace', 'John Newton', 'Public Domain',
                            'Church', 'Grace story', 'Amazing', '7'
                        )"""
                    )

            with closing(sqlite3.connect(words_db)) as lyrics:
                with lyrics:
                    lyrics.execute(
                        "CREATE TABLE word (rowid INTEGER PRIMARY KEY, song_id INTEGER, words TEXT)"
                    )
                    lyrics.execute(
                        "INSERT INTO word VALUES (?, ?, ?)",
                        (
                            1,
                            1,
                            r"{\rtf1\ansi{\pard Amazing Grace by John Newton and the Church\par}}",
                        ),
                    )

            rebuild(songs_db, words_db, output_db)

            with closing(sqlite3.connect(output_db)) as result:
                rows = result.execute(
                    """SELECT word_list.word, word_key.field_flag
                       FROM word_key
                       JOIN word_list ON word_list.rowid = word_key.word_list_id
                       WHERE word_key.link_id = 1"""
                ).fetchall()
                flags = dict(rows)
                self.assertEqual(flags["amazing"], 3)
                self.assertEqual(flags["grace"], 3)
                self.assertEqual(flags["john"], 5)
                self.assertEqual(flags["church"], 9)
                self.assertEqual(flags["public"], 8)
                self.assertEqual(
                    result.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )

    def test_failed_rebuild_does_not_replace_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            songs_db = root / "Songs.db"
            words_db = root / "SongWords.db"
            output_db = root / "SongKeys.db"
            output_db.write_bytes(b"existing index")

            with closing(sqlite3.connect(songs_db)) as songs:
                with songs:
                    songs.execute("CREATE TABLE unrelated (id INTEGER)")
            with closing(sqlite3.connect(words_db)) as lyrics:
                with lyrics:
                    lyrics.execute("CREATE TABLE word (song_id INTEGER, words TEXT)")

            with self.assertRaises(ValueError):
                rebuild(songs_db, words_db, output_db)

            self.assertEqual(output_db.read_bytes(), b"existing index")


if __name__ == "__main__":
    unittest.main()
