import logging
import sqlite3
import tempfile
import unittest
from pathlib import Path
from io import StringIO

from check_rtf_database import check_database


class RTFDatabaseCheckTests(unittest.TestCase):
    def test_broken_rows_are_logged_and_do_not_stop_the_scan(self):
        valid_rtf = (
            r"{\rtf1\ansi{\pard\plain\f1\fntnamaut Valid song\par}}"
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "SongWords.db"
            conn = sqlite3.connect(database)
            conn.execute(
                """CREATE TABLE word (
                    rowid INTEGER PRIMARY KEY,
                    song_id INTEGER,
                    words BLOB,
                    slide_uids TEXT
                )"""
            )
            conn.executemany(
                "INSERT INTO word(song_id, words, slide_uids) VALUES (?, ?, ?)",
                [(101, valid_rtf, ""), (102, "not RTF", "")],
            )
            conn.commit()
            conn.close()

            output = StringIO()
            logger = logging.Logger("rtf-check-test")
            logger.setLevel(logging.ERROR)
            logger.addHandler(logging.StreamHandler(output))
            scanned, failures = check_database(database, logger)

        self.assertEqual((scanned, failures), (2, 1))
        self.assertIn("Skipping song_id=102", output.getvalue())


if __name__ == "__main__":
    unittest.main()
