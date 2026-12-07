import unittest
import sqlite3
from pathlib import Path

from song_cleaner.rtf import RTFError, parse_rtf, serialize_document


RTF_SAMPLE = r"""{\rtf1\ansi\deff0\sdeasyworship2
{\fonttbl{\f0 Tahoma;}}
{\colortbl ;}
{\pard\sdparawysiwghidden\sdlistlevel-1\qc\qdef\sdewparatemplatestyle102\plain\sdewtemplatestyle102\fs160{\*\sdfsreal 80}{\*\sdfsdef 80}\sdfsauto Verse 1\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs160{\*\sdfsreal 80}{\*\sdfsdef 80}\sdfsauto First line\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs160{\*\sdfsreal 80}{\*\sdfsdef 80}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs160{\*\sdfsreal 80}{\*\sdfsdef 80}\sdfsauto Second slide\par}
}"""


class RTFParserTests(unittest.TestCase):
    def test_labels_and_slide_markers_are_distinct(self):
        parsed = parse_rtf(RTF_SAMPLE)
        self.assertEqual(len(parsed["slides"]), 2)
        first = parsed["slides"][0]["paragraphs"]
        self.assertEqual([item["kind"] for item in first], ["label", "text"])
        self.assertEqual(first[0]["text"], "Verse 1")
        self.assertEqual(first[1]["text"], "First line")
        self.assertEqual(parsed["slides"][1]["paragraphs"][0]["text"], "Second slide")

    def test_unicode_escapes_and_literal_special_characters_round_trip(self):
        source = (
            r"{\rtf1\ansi\deff0\sdeasyworship2{\fonttbl{\f0 Tahoma;}}"
            r"{\colortbl ;}{\pard\qc\sdfsauto A\'e9 \u8217?end \~ \{x\}\par}}"
        )
        parsed = parse_rtf(source)
        paragraph = parsed["slides"][0]["paragraphs"][0]
        self.assertEqual(paragraph["text"], "Aé ’end \u00a0 {x}")
        output = serialize_document(parsed)
        round_trip = parse_rtf(output)
        self.assertEqual(
            round_trip["slides"][0]["paragraphs"][0]["text"], paragraph["text"]
        )

    def test_unknown_inline_formatting_fails_closed(self):
        source = (
            r"{\rtf1\ansi\deff0\sdeasyworship2{\fonttbl{\f0 Tahoma;}}"
            r"{\colortbl ;}{\pard\qc\sdfsauto Before {\b bold}\par}}"
        )
        with self.assertRaises(RTFError):
            parse_rtf(source)

    def test_serialized_slides_match_marker_count(self):
        parsed = parse_rtf(RTF_SAMPLE)
        output = serialize_document(parsed)
        reparsed = parse_rtf(output)
        self.assertEqual(len(reparsed["slides"]), 2)
        self.assertEqual(output.count(r"\sdslidemarker"), 1)

    def test_real_easyworship_examples_preserve_labels_and_translation_paragraphs(self):
        root = Path(__file__).resolve().parents[1]
        words_path = root / "backup" / "SongWords.db"
        if not words_path.exists():
            self.skipTest("Local EasyWorship sample database is not present.")
        conn = sqlite3.connect(words_path)
        try:
            row = conn.execute(
                "SELECT words, slide_uids FROM word WHERE song_id = 1592"
            ).fetchone()
        finally:
            conn.close()
        parsed = parse_rtf(row[0], row[1])
        self.assertEqual(len(parsed["slides"]), 32)
        self.assertIn(
            "Verse 1",
            [
                paragraph["text"]
                for slide in parsed["slides"]
                for paragraph in slide["paragraphs"]
                if paragraph["kind"] == "label"
            ],
        )
        serialized = serialize_document(parsed)
        round_trip = parse_rtf(serialized, row[1])
        self.assertEqual(len(round_trip["slides"]), 32)

        tobechukwu = conn = sqlite3.connect(words_path)
        try:
            row = conn.execute(
                "SELECT words, slide_uids FROM word WHERE song_id = 3164"
            ).fetchone()
        finally:
            conn.close()
        parsed_translation = parse_rtf(row[0], row[1])
        first_slide = parsed_translation["slides"][0]["paragraphs"]
        self.assertEqual(first_slide[0]["text"], "TOBECHUKWU")
        self.assertEqual(first_slide[1]["text"], "(PRAISE GOD)")


if __name__ == "__main__":
    unittest.main()
