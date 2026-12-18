#!/usr/bin/env python3
"""Rebuild EasyWorship's SongKeys.db search index.

Usage:
    python rebuild_songkeys.py Songs.db SongWords.db SongKeys.db

The output is built beside the destination and atomically replaces it only
after the new database passes its integrity checks.
"""

from __future__ import annotations

import argparse
import codecs
import os
import re
import sqlite3
import sys
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any
import time
from dotenv import load_dotenv

load_dotenv()

TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)*", re.IGNORECASE)
APOSTROPHE_TRANSLATION = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u02bc": "'", "\uff07": "'"}
)

FLAG_LYRICS = 1
FLAG_TITLE = 2
FLAG_AUTHOR = 4
FLAG_COPYRIGHT = 8

RTF_DESTINATIONS = {
    "annotation",
    "atnauthor",
    "background",
    "bkmkend",
    "bkmkstart",
    "colortbl",
    "datastore",
    "do",
    "fieldinst",
    "filetbl",
    "fonttbl",
    "footer",
    "footerf",
    "footerl",
    "footerr",
    "header",
    "headerf",
    "headerl",
    "headerr",
    "info",
    "listtable",
    "listoverridetable",
    "objdata",
    "object",
    "pict",
    "private",
    "revtbl",
    "rsidtbl",
    "stylesheet",
    "themedata",
    "xmlnstbl",
}

RTF_SPECIAL_CHARACTERS = {
    "emdash": "\u2014",
    "endash": "\u2013",
    "bullet": "\u2022",
    "lquote": "\u2018",
    "rquote": "\u2019",
    "ldblquote": "\u201c",
    "rdblquote": "\u201d",
}


def _decode_bytes(value: bytes) -> str:
    try:
        return value.decode("utf-8-sig")
    except UnicodeDecodeError:
        return value.decode("cp1252", errors="replace")


def tokenize(text: Any) -> set[str]:
    """Return unique lowercase search terms, normalizing common apostrophes."""
    if text is None:
        return set()
    if isinstance(text, bytes):
        text = _decode_bytes(text)
    elif not isinstance(text, str):
        text = str(text)
    text = text.translate(APOSTROPHE_TRANSLATION)
    return {
        match.group(0).lower().replace("'", "")
        for match in TOKEN_RE.finditer(text)
    }


def _rtf_codepage(number: str | None) -> str:
    if not number:
        return "cp1252"
    try:
        codec = "cp" + number
        codecs.lookup(codec)
        return codec
    except LookupError:
        return "cp1252"


def rtf_to_plain(rtf: str | bytes | None) -> str:
    """Extract visible text from RTF, tolerating EasyWorship formatting."""
    if not rtf:
        return ""
    if isinstance(rtf, bytes):
        rtf = _decode_bytes(rtf)
    elif not isinstance(rtf, str):
        rtf = str(rtf)

    states: list[dict[str, Any]] = [
        {
            "skip": False,
            "first": True,
            "ignorable": False,
            "hidden": False,
            "uc": 1,
            "codepage": "cp1252",
        }
    ]
    output: list[str] = []
    fallback_remaining = 0
    hex_bytes = bytearray()
    hex_codepage = "cp1252"
    index = 0

    def emit(character: str) -> None:
        nonlocal fallback_remaining
        for value in character:
            if fallback_remaining:
                fallback_remaining -= 1
            elif not states[-1]["skip"] and not states[-1]["hidden"]:
                output.append(value)

    def flush_hex() -> None:
        if not hex_bytes:
            return
        try:
            decoded = bytes(hex_bytes).decode(hex_codepage, errors="replace")
        except LookupError:
            decoded = bytes(hex_bytes).decode("cp1252", errors="replace")
        emit(decoded)
        hex_bytes.clear()

    while index < len(rtf):
        character = rtf[index]
        state = states[-1]
        if character != "\\":
            flush_hex()

        if character == "{":
            states.append(
                {
                    **state,
                    "first": True,
                    "ignorable": False,
                }
            )
            index += 1
            continue

        if character == "}":
            if len(states) > 1:
                states.pop()
            index += 1
            continue

        if character in "\r\n":
            index += 1
            continue

        if character != "\\":
            if state["first"] and character.isspace():
                index += 1
                continue
            state["first"] = False
            emit(character)
            index += 1
            continue

        if index + 1 >= len(rtf):
            break
        next_character = rtf[index + 1]

        if next_character != "'":
            flush_hex()

        if next_character in "\\{}":
            state["first"] = False
            emit(next_character)
            index += 2
            continue

        if next_character == "'":
            if index + 3 >= len(rtf):
                index = len(rtf)
                continue
            try:
                byte_value = int(rtf[index + 2 : index + 4], 16)
            except ValueError:
                index += 4
                continue
            if not hex_bytes:
                hex_codepage = state["codepage"]
            hex_bytes.append(byte_value)
            state["first"] = False
            index += 4
            continue

        if next_character == "*":
            if state["first"]:
                state["ignorable"] = True
            else:
                emit("*")
            index += 2
            continue

        if not next_character.isalpha():
            state["first"] = False
            symbols = {
                "~": "\u00a0",
                "-": "",
                "_": "\u2011",
            }
            emit(symbols.get(next_character, next_character))
            index += 2
            continue

        word_end = index + 1
        while word_end < len(rtf) and rtf[word_end].isalpha():
            word_end += 1
        name = rtf[index + 1 : word_end].lower()
        parameter_end = word_end
        if parameter_end < len(rtf) and rtf[parameter_end] == "-":
            parameter_end += 1
        while parameter_end < len(rtf) and rtf[parameter_end].isdigit():
            parameter_end += 1
        parameter = rtf[word_end:parameter_end]
        index = parameter_end
        if index < len(rtf) and rtf[index] == " ":
            index += 1

        if state["first"]:
            if state["ignorable"] or name in RTF_DESTINATIONS:
                state["skip"] = True
            state["first"] = False
        if state["skip"]:
            continue

        numeric_parameter = int(parameter) if parameter and parameter != "-" else None
        if name == "uc" and numeric_parameter is not None:
            state["uc"] = max(numeric_parameter, 0)
        elif name == "ansicpg" and numeric_parameter is not None:
            state["codepage"] = _rtf_codepage(parameter)
        elif name == "v":
            state["hidden"] = numeric_parameter != 0
        elif name == "u" and numeric_parameter is not None:
            signed_unit = numeric_parameter & 0xFFFF
            emit(chr(signed_unit))
            fallback_remaining = state["uc"]
        elif name in {"par", "line"}:
            emit("\n")
        elif name == "tab":
            emit("\t")
        elif name in RTF_SPECIAL_CHARACTERS:
            emit(RTF_SPECIAL_CHARACTERS[name])
        elif name == "bin" and numeric_parameter is not None:
            index += max(numeric_parameter, 0)

    flush_hex()
    # Unmatched braces occur in some legacy EasyWorship rows; decoded text is
    # still useful for search, so retain the text collected before the damage.
    return "".join(output).encode("utf-16-le", errors="surrogatepass").decode(
        "utf-16-le", errors="replace"
    )


def _validate_database(conn: sqlite3.Connection, required: dict[str, set[str]]) -> None:
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    for table, columns in required.items():
        if table not in tables:
            raise ValueError(f"Database is missing required table {table!r}.")
        actual_columns = {
            row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')
        }
        missing_columns = columns - actual_columns
        if missing_columns:
            names = ", ".join(sorted(missing_columns))
            raise ValueError(f"Table {table!r} is missing required columns: {names}.")


def _resolved(path: Path) -> Path:
    return path.expanduser().resolve()


def rebuild(songs_db: Path, songwords_db: Path, output_db: Path) -> None:
    """Rebuild the index without replacing the existing output on failure."""
    songs_db = _resolved(songs_db)
    songwords_db = _resolved(songwords_db)
    output_db = _resolved(output_db)
    if output_db in {songs_db, songwords_db}:
        raise ValueError("The output database must not overwrite an input database.")

    output_db.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with closing(sqlite3.connect(str(songs_db))) as songs_conn, closing(
            sqlite3.connect(str(songwords_db))
        ) as words_conn:
            _validate_database(
                songs_conn,
                {
                    "song": {
                        "rowid",
                        "title",
                        "author",
                        "copyright",
                        "administrator",
                        "description",
                        "tags",
                        "reference_number",
                    }
                },
            )
            _validate_database(
                words_conn, {"word": {"song_id", "words"}}
            )

            songs_conn.row_factory = sqlite3.Row
            songs = list(
                songs_conn.execute(
                    "SELECT rowid, title, author, copyright, administrator, "
                    "description, tags, reference_number FROM song ORDER BY rowid"
                )
            )
            words = list(
                words_conn.execute(
                    "SELECT song_id, words FROM word ORDER BY rowid"
                )
            )

        song_ids = {song["rowid"] for song in songs}
        lyrics_map: dict[int, Any] = {}
        for song_id, lyrics in words:
            if song_id is None:
                print("Warning: ignoring a lyrics row without a song_id.", file=sys.stderr)
                continue
            if song_id in lyrics_map:
                raise ValueError(f"Multiple lyrics rows found for song {song_id}.")
            if song_id not in song_ids:
                print(
                    f"Warning: ignoring lyrics for unknown song {song_id}.",
                    file=sys.stderr,
                )
                continue
            lyrics_map[song_id] = lyrics

        index: dict[str, dict[int, int]] = defaultdict(dict)

        def add_field(link_id: int, value: Any, flag: int) -> None:
            for token in tokenize(value):
                song_flags = index[token]
                song_flags[link_id] = song_flags.get(link_id, 0) | flag

        for song in songs:
            link_id = song["rowid"]
            add_field(link_id, song["title"], FLAG_TITLE)
            add_field(link_id, song["author"], FLAG_AUTHOR)
            add_field(link_id, song["copyright"], FLAG_COPYRIGHT)
            add_field(link_id, song["administrator"], FLAG_COPYRIGHT)

            # Keep the existing extra-field search behavior, using the
            # corresponding EasyWorship field bit instead of inventing flags.
            add_field(link_id, song["description"], FLAG_LYRICS)
            add_field(link_id, song["tags"], FLAG_TITLE)
            add_field(link_id, song["reference_number"], FLAG_TITLE)

            for token in tokenize(rtf_to_plain(lyrics_map.get(link_id))):
                song_flags = index[token]
                song_flags[link_id] = song_flags.get(link_id, 0) | FLAG_LYRICS

        output_db.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix=output_db.name + ".", suffix=".tmp", dir=output_db.parent, delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)

        with closing(sqlite3.connect(str(temp_path))) as out:
            out.execute("PRAGMA foreign_keys = ON")
            out.executescript(
                """
                CREATE TABLE word_list (
                    rowid INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    word TEXT UNIQUE NOT NULL
                );
                CREATE TABLE word_key (
                    rowid INTEGER PRIMARY KEY NOT NULL,
                    link_id INTEGER,
                    word_list_id INTEGER,
                    field_flag INTEGER,
                    FOREIGN KEY (word_list_id)
                        REFERENCES word_list(rowid)
                        ON DELETE CASCADE ON UPDATE CASCADE
                );
                CREATE UNIQUE INDEX idx_word_list_word
                    ON word_list(word);
                CREATE UNIQUE INDEX idx_word_keys_link_id_word_id
                    ON word_key(link_id, word_list_id);
                CREATE INDEX idx_word_keys_word_id_field_flag
                    ON word_key(word_list_id, field_flag);
                """
            )
            sorted_words = sorted(index)
            out.executemany(
                "INSERT INTO word_list (word) VALUES (?)",
                [(word,) for word in sorted_words],
            )
            word_to_id = {
                word: word_id
                for word, word_id in out.execute(
                    "SELECT word, rowid FROM word_list"
                )
            }
            links = sorted(
                (link_id, word_to_id[word], flag)
                for word, song_flags in index.items()
                for link_id, flag in song_flags.items()
            )
            out.executemany(
                "INSERT INTO word_key (link_id, word_list_id, field_flag) "
                "VALUES (?, ?, ?)",
                links,
            )
            out.commit()
            integrity = out.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = out.execute("PRAGMA foreign_key_check").fetchall()
            if integrity != "ok" or foreign_key_errors:
                raise sqlite3.DatabaseError(
                    f"Generated index failed validation: {integrity}; "
                    f"foreign key errors: {len(foreign_key_errors)}."
                )
            word_count = out.execute("SELECT COUNT(*) FROM word_list").fetchone()[0]
            key_count = out.execute("SELECT COUNT(*) FROM word_key").fetchone()[0]

        os.replace(temp_path, output_db)
        temp_path = None
        print(f"Indexed {len(songs)} songs and {len(lyrics_map)} lyric entries.")
        print(f"Wrote {word_count} words and {key_count} links to {output_db}")
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild EasyWorship SongKeys.db from Songs.db and SongWords.db"
    )
    parser.add_argument("songs_db", type=Path, help="Path to Songs.db")
    parser.add_argument("songwords_db", type=Path, help="Path to SongWords.db")
    parser.add_argument("output_db", type=Path, help="Path for the new SongKeys.db")
    args = parser.parse_args()

    for path in (args.songs_db, args.songwords_db):
        if not path.is_file():
            parser.error(f"input database does not exist: {path}")

    try:
        rebuild(args.songs_db, args.songwords_db, args.output_db)
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"Error rebuilding SongKeys.db: {exc}", file=sys.stderr)
        return 1
    return 0
def main_with_args(songs_db, songwords_db, output_db):
    """Rebuild EasyWorship SongKeys.db from Songs.db and SongWords.db"""
    for path in (songs_db, songwords_db):
        if not Path(path).is_file():
            raise ValueError(f"input database does not exist: {path}")

    try:
        rebuild(Path(songs_db), Path(songwords_db), Path(output_db))
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"Error rebuilding SongKeys.db: {exc}", file=sys.stderr)
        return 1
    return 0

BASE_PATH = os.getenv("BASE_PATH_FOR_REBUILD")
SONG_PATH = os.path.join(BASE_PATH, "Songs.db")
SONGWORDS_PATH = os.path.join(BASE_PATH, "SongWords.db")
SONGKEYS_PATH = os.path.join(BASE_PATH, "SongKeys.db")
if __name__ == "__main__":
    # raise SystemExit(main())
    start_time = time.perf_counter()
    main_with_args(SONG_PATH, SONGWORDS_PATH, SONGKEYS_PATH)
    end_time = time.perf_counter()
    elapsed_time = end_time - start_time
    print(f"Elapsed time: {elapsed_time:.2f} seconds")
    
