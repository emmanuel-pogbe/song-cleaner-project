from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from pathlib import Path
from typing import Any

from song_cleaner.rtf import RTFError, parse_rtf, serialize_document


def _read_words(value: Any) -> str:
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("cp1252")
    if isinstance(value, str):
        return value
    raise RTFError("Song lyrics are empty or not valid RTF text.")


def _content_signature(content: dict[str, Any]) -> list[list[tuple[str, str]]]:
    return [
        [
            (paragraph["kind"], paragraph["text"])
            for paragraph in slide["paragraphs"]
        ]
        for slide in content["slides"]
    ]


def _configure_logging(log_file: Path | None) -> logging.Logger:
    logger = logging.getLogger("rtf_database_check")
    logger.setLevel(logging.INFO)
    handler: logging.Handler
    if log_file is None:
        handler = logging.StreamHandler()
    else:
        handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(handler)
    return logger


def check_database(database: Path, logger: logging.Logger) -> tuple[int, int]:
    if not database.is_file():
        raise FileNotFoundError(f"SongWords database not found: {database}")

    conn = sqlite3.connect(str(database))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only = ON")
        rows = conn.execute(
            "SELECT rowid, song_id, words, slide_uids FROM word ORDER BY rowid"
        )
        scanned = 0
        failures = 0
        for row in rows:
            scanned += 1
            song_id = row["song_id"]
            rowid = row["rowid"]
            try:
                slide_uids = row["slide_uids"] or ""
                content = parse_rtf(_read_words(row["words"]), slide_uids)
                round_trip = parse_rtf(
                    serialize_document(content), slide_uids
                )
                if _content_signature(round_trip) != _content_signature(content):
                    raise RTFError(
                        "RTF serialize/parse round trip changed song content."
                    )
            except (RTFError, UnicodeError) as error:
                failures += 1
                logger.error(
                    "Skipping song_id=%s rowid=%s: %s", song_id, rowid, error
                )
    finally:
        conn.close()
    return scanned, failures


def main(argv: list[str] | None = None) -> int:
    default_database = Path(__file__).resolve().with_name("SongWords.db")
    parser = argparse.ArgumentParser(
        description=(
            "Parse and round-trip every SongWords.db RTF row, logging broken "
            "songs and continuing through the database."
        )
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=default_database,
        help=f"SongWords.db path (default: {default_database})",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        help="Write per-song failures to this UTF-8 log file instead of stderr.",
    )
    args = parser.parse_args(argv)
    logger = _configure_logging(args.log_file)
    try:
        scanned, failures = check_database(args.database, logger)
    except (OSError, sqlite3.Error) as error:
        logger.error("%s", error)
        return 2
    passed = scanned - failures
    print(
        f"Scanned {scanned} SongWords rows: {passed} passed, "
        f"{failures} skipped with errors."
    )
    if args.log_file:
        print(f"Failure log: {args.log_file}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
