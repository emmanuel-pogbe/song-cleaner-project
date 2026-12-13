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

LEGACY_PARAGRAPH_RTF = r"""{\rtf1\ansi\deff0\deftab254{\fonttbl{\f0\fnil Arial;}}{\colortbl;}
{\pard\li0\fi0\ri0\plain\f0\fntnamaut First line\par
\li0\fi0\ri0\plain\f0\fntnamaut Second line\par
\li0\fi0\ri0\plain\f0\fntnamaut \par
\li0\fi0\ri0\plain\f0\fntnamaut Third line}}"""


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

    def test_inline_easyworship_font_resets_do_not_interrupt_song_text(self):
        source = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f1 Arial;}}"
            r"{\pard\plain\f1\fntnamaut\sdewtemplatestyle101\fs160 Before "
            r"\plain\f1\fntnamaut{\*\sdfsreal 80}\b\cf2\sdshadalpha12"
            r"\sdshadradiusf2\sdshadoffsf"
            r"\super after\nosupersub\par}}"
        )
        parsed = parse_rtf(source)
        paragraph = parsed["slides"][0]["paragraphs"][0]
        self.assertEqual(paragraph["text"], "Before after")

    def test_missing_legacy_slides_are_represented_by_blank_slides(self):
        parsed = parse_rtf(LEGACY_PARAGRAPH_RTF, "slide-1,slide-2,slide-3")
        self.assertEqual(len(parsed["slides"]), 3)
        self.assertEqual(parsed["slides"][-1]["paragraphs"][0]["text"], "")
        self.assertEqual(len(parsed["_slide_uids"]), 3)

        reparsed = parse_rtf(
            serialize_document(parsed), "slide-1,slide-2,slide-3"
        )
        self.assertEqual(len(reparsed["slides"]), 3)
        self.assertEqual(reparsed["slides"][-1]["paragraphs"][0]["text"], "")

    def test_uid_count_can_identify_line_only_legacy_slide_boundaries(self):
        source = (
            r"{\rtf1\ansi{\pard\plain\f0 First line\par"
            r"\plain\f0\line\par"
            r"\plain\f0 Second line}}"
        )
        parsed = parse_rtf(source, "slide-1,slide-2")
        self.assertEqual(
            [
                [paragraph["text"] for paragraph in slide["paragraphs"]]
                for slide in parsed["slides"]
            ],
            [["First line"], ["Second line"]],
        )

    def test_serialized_slides_match_marker_count(self):
        parsed = parse_rtf(RTF_SAMPLE)
        output = serialize_document(parsed)
        reparsed = parse_rtf(output)
        self.assertEqual(len(reparsed["slides"]), 2)
        self.assertEqual(output.count(r"\sdslidemarker"), 1)

    def test_legacy_paragraphs_in_one_group_use_blank_paragraphs_as_slide_breaks(self):
        parsed = parse_rtf(LEGACY_PARAGRAPH_RTF, "slide-1,slide-2")
        self.assertEqual(len(parsed["slides"]), 2)
        self.assertEqual(
            [
                [paragraph["text"] for paragraph in slide["paragraphs"]]
                for slide in parsed["slides"]
            ],
            [["First line", "Second line"], ["Third line"]],
        )
        self.assertEqual(len(parsed["_slide_uids"]), 2)
        round_trip = parse_rtf(serialize_document(parsed), "slide-1,slide-2")
        self.assertEqual(len(round_trip["slides"]), 2)

    def test_local_reported_songs_and_neighbors_parse_with_matching_uids(self):
        root = Path(__file__).resolve().parents[1]
        words_path = root / "SongWords.db"
        if not words_path.exists():
            self.skipTest("Local SongWords.db is not present.")
        song_ids = (20, 21, 22, 23, 25, 26, 27, 34, 35, 36, 37)
        conn = sqlite3.connect(words_path)
        try:
            placeholders = ",".join("?" for _ in song_ids)
            rows = conn.execute(
                f"""SELECT song_id, words, slide_uids FROM word
                    WHERE song_id IN ({placeholders}) ORDER BY song_id""",
                song_ids,
            ).fetchall()
        finally:
            conn.close()
        found_song_ids = {row[0] for row in rows}
        self.assertTrue({22, 23, 26, 35, 36, 37}.issubset(found_song_ids))
        for song_id, words, slide_uids in rows:
            with self.subTest(song_id=song_id):
                parsed = parse_rtf(words, slide_uids)
                self.assertEqual(
                    len(parsed["slides"]),
                    len([uid for uid in slide_uids.split(",") if uid]),
                )
                if song_id == 37:
                    texts = [
                        paragraph["text"]
                        for slide in parsed["slides"]
                        for paragraph in slide["paragraphs"]
                    ]
                    self.assertTrue(
                        any(
                            "why You created me" in text
                            for text in texts
                        )
                    )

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
