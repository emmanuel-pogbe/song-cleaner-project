import argparse
import os
import sqlite3
import time
from pathlib import Path

from rtf import parse_rtf
from dotenv import load_dotenv

from typesafe_sdk import TypeSafeClient, Noul

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SONGS_DB = PROJECT_ROOT / "Songs.db"
DEFAULT_SONGWORDS_DB = PROJECT_ROOT / "SongWords.db"
DEFAULT_CLASSIFICATION_DB = PROJECT_ROOT / "songclassification.db"

JEV_API_KEY = os.getenv("JEV_API_KEY")

SONG_DESCRIPTION_QUESTION="""
Looking through the lyrics of the song, is there any word or line in the song that is not an English word? 
"""
QUESTION_FOR_CLASSIFICATION = {
    "is_english": Noul(
        type="noul",
        instructions=SONG_DESCRIPTION_QUESTION
    )
}

def call_jev(state,questions: dict):
    if not JEV_API_KEY:
        raise RuntimeError("Set the JEV_API_KEY environment variable before classifying songs.")
    client = TypeSafeClient(api_key=JEV_API_KEY,model="jev-latest")
    response = client.system_one(
        state=state,
        questions=questions
    )
    return response 


TEST_RTF = r"""{\rtf1\ansi\deff0\sdeasyworship2
{\fonttbl{\f0 Tahoma;}}
{\colortbl ;}
{\pard\qc\qdef\sdewparatemplatestyle101{\*\sdasfactor 1}{\*\sdasbaseline 90.72}\sdastextstyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto A FO PE FO- LO- RUN\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto (NOW THANK WE ALL OUR GOD)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto LO-KAN A-TI LO-HUN WA\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto E-NI SOHUN IYANU\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto NNU ENI TARA YE NYO\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto  TA WA LOMO OWO\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto OUN NA LO N TOJU WA\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto O SI FEBUN IFE\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto SE TOJU WA SIBE.\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EMI BA NEGBERUN AHON\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto FUN YIN OLUGBALA OGO OLORUN OBA MI\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ISEGUN ORE RE\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ABI KO SEUN FUN E\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto (A O MA SEUN FUN MI )\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ABI KO DA E LARE\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto (A O MA DAMI LARE)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EJE JESU SEUN FUN MI\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto (EJE RE SEUN FUN MI)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EJE JESU SEUN FUNMI\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto (EJE RE SEUN FUNMI)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYO NINU OLUWA EYO\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYIN TOKAN RE SE DEDE\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYIN TO TI YAN OLUWA \par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto LE BA NUJE ATORO LO\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYO \par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYO \par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYO NINI OLUWA EYO\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYO \par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYO\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto EYO NINU OLUW EYO\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESE O JESU\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto AO MA YIN O\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESE O JESU\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto OLORUN AYO WA\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESE O JESU\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto AO MA YIN O\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto BABA GBO PE TA MU WA FUN O\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESEUN ESEUN (EMI BA NE GBERUN AWON)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESEUN ESEUN (FUN YIN OLUGBALA)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESEUN ESEUN (OGO OLORUN OB AMI)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESEUN ESEUN (ISEGUN ORE RE)\par}
{\pard\sdslidemarker\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto\par}
{\pard\qc\qdef\sdewparatemplatestyle101\plain\sdewtemplatestyle101\fs182{\*\sdfsreal 90.72}{\*\sdfsdef 90.72}\sdfsauto ESEUN O ESEUN O\par}
}
"""

SLIDE_UIDS="""1-BF70C563-6405-4DC0-99AB-10EC10E42CA2,1-E9F2D6BA-FF63-44F2-B3FF-B6BBB25D99F2,1-29722CE9-9702-4F17-A3CA-4D24AF894447,1-C9A470E4-074D-48A8-81F6-0CF6B47AA099,1-38795B5E-4A0A-464B-B8C3-3FFAC6A49E01,1-5BC88C90-FDD0-48E2-A941-259F37309198,1-03F0E409-3AA0-44DE-9BED-487FC501425E,1-A09D0110-1E36-4CDF-B16D-875C17B9F807,1-6A627778-723F-491C-ACC6-4704388FE1E8,1-84A05B86-91CB-4E21-803C-F5647B564206,1-24192452-3B8B-49B4-B86A-6E972CA230BA,1-B049FB3F-7322-4295-80C4-8DEB69DBF405,1-56C66FEE-97C6-4836-AFDE-AB232CC3DC91,1-3D15E8E2-4E04-451C-B1BD-3E77D015E940,1-62DD46CB-EC01-403C-932C-9E7337FE0DC4,1-63F2D25C-68AB-405B-BF97-EAED0A3A20FE,1-D922CE32-6DD6-486C-B165-79423E2DEA43,1-AC3CE59C-8B31-42E7-9268-345E3E6EBCD7,1-F88543CA-B041-49D8-9463-5D9F02855644,1-200D9CF7-DD63-4EB6-A3AC-F564F0E82342,1-7F80EEC0-67D2-4F43-A45E-E1C88465ABAC,1-993F4A3B-41FA-41A9-8E76-28B4F4501B85,1-DEC42D47-E972-45B0-979F-6A6F9AF82E31,1-9E2F77B6-8572-41B2-8FD3-FCDEAD397A10,1-8AB1AF4C-0CEA-41D1-A42B-2B88391E9999,1-F93ADF25-7654-4407-8132-FD5F34C74FC6,1-A656CFCC-27CD-4644-A1C7-ECD86046070F,1-978BF68C-0E86-4AAE-A22C-3755115DCF93,1-CC1C1DAC-A038-44E5-B86B-91192FEAA337,1-BA898694-2F5C-45A0-A575-2FF184931D9A,1-A104FCB0-13F4-40B7-B4A8-E87F9096C705,1-7CFED358-D8B8-4615-916A-C28BB87EE25C,1-771FDB67-CA21-4EB5-AD74-2AB1DCB4D24B,1-6AB93269-D97B-4B97-AEBA-8068EC4A0FB8,1-4B4A9115-0A5A-41A6-90B7-3C77F74643EE,1-53377EE7-77E1-4288-A514-91898E4FC1C3,1-CB811BE5-6F6D-4C6E-8787-8C76B2CC62F7,1-1741DFDC-033D-4EA9-924B-16C9CD7F70C5,1-2FC847D5-F47E-4688-9963-38B1649F6524,1-9FA1A800-B435-484D-8143-404BDBAD3812,1-85AED29F-E503-4307-8B58-1D362AFCC32E"""

def prettify_song(text: str, slide_uids: str | None):
    song_lyrics = []
    parsed = parse_rtf(text, slide_uids)
    slides_to_loop = parsed['slides']
    for slide in slides_to_loop:
        paragraph = slide['paragraphs']
        song_lyric_content = paragraph[0].get("text")
        kind = paragraph[0].get("kind")
        if kind == 'text':
            song_lyrics.append(song_lyric_content)
    return "\n".join(song_lyrics)

def classify_song(text: str, slide_uids: str | None) -> bool:
    """
    If the song is not fully english, return False, else return True. 
    The classification is done by calling the JEV API with the lyrics of the song and a question asking if there are any non-English words in the lyrics. 
    If the score returned by the API is greater than 0.7, it is classified as not fully English (False), 
    otherwise it is classified as fully English (True).
    """
    state = _classification_state(text, slide_uids)
    return _classify_state(state)


def _classification_state(text: str, slide_uids: str | None) -> str:
    song_lyrics = prettify_song(text, slide_uids)
    return "These are the lyrics of the song:\n" + song_lyrics


def _classify_state(state: str) -> bool:
    response = call_jev(state, QUESTION_FOR_CLASSIFICATION)
    score = response.answers["is_english"].noul
    if score > 0.7:
        return False
    return True


def _connect_read_only(database_path: Path) -> sqlite3.Connection:
    if not database_path.is_file():
        raise FileNotFoundError(f"Database does not exist: {database_path}")
    return sqlite3.connect(
        f"{database_path.resolve().as_uri()}?mode=ro",
        uri=True,
    )


def _require_columns(
    connection: sqlite3.Connection,
    table: str,
    required_columns: set[str],
) -> None:
    columns = {
        row[1] for row in connection.execute(f"PRAGMA table_info({table})")
    }
    missing_columns = required_columns - columns
    if missing_columns:
        raise ValueError(
            f"{table} table is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )


def classify_all_songs_in_Songs_db(
    songs_db_path: Path = DEFAULT_SONGS_DB,
    songwords_db_path: Path = DEFAULT_SONGWORDS_DB,
    classification_db_path: Path = DEFAULT_CLASSIFICATION_DB,
) -> None:
    process_started = time.perf_counter()
    songs_connection = None
    words_connection = None
    classification_connection = None
    classified_count = 0
    skipped_count = 0
    try:
        songs_db_path = Path(songs_db_path).resolve()
        songwords_db_path = Path(songwords_db_path).resolve()
        classification_db_path = Path(classification_db_path).resolve()
        if len({songs_db_path, songwords_db_path, classification_db_path}) != 3:
            raise ValueError(
                "Songs.db, SongWords.db, and the classification database "
                "must be separate files."
            )

        songs_connection = _connect_read_only(songs_db_path)
        words_connection = _connect_read_only(songwords_db_path)
        _require_columns(songs_connection, "song", {"rowid", "title"})
        _require_columns(
            words_connection, "word", {"song_id", "words", "slide_uids"}
        )

        song_rows = songs_connection.execute(
            "SELECT rowid, title FROM song ORDER BY rowid"
        ).fetchall()

        if classification_db_path.exists():
            classification_connection = sqlite3.connect(classification_db_path)

        existing_ids: set[int] = set()
        if classification_connection is not None:
            table_exists = classification_connection.execute(
                """
                SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = 'songclassification'
                """
            ).fetchone()
            if table_exists:
                schema = classification_connection.execute(
                    "PRAGMA table_info(songclassification)"
                ).fetchall()
                columns = [row[1] for row in schema]
                if (
                    columns != ["song_id", "is_english"]
                    or schema[0][5] != 1
                    or schema[1][3] != 1
                ):
                    raise ValueError(
                        "songclassification must have song_id as its primary "
                        "key and a non-null is_english column."
                    )
                invalid_classification = classification_connection.execute(
                    """
                    SELECT song_id, is_english
                    FROM songclassification
                    WHERE song_id IS NULL OR is_english IS NULL
                        OR is_english NOT IN (0, 1)
                    LIMIT 1
                    """
                ).fetchone()
                if invalid_classification:
                    raise ValueError(
                        "songclassification contains an invalid row: "
                        f"{invalid_classification!r}"
                    )
                existing_ids = {
                    row[0]
                    for row in classification_connection.execute(
                        "SELECT song_id FROM songclassification"
                    )
                }

        pending_count = sum(song_id not in existing_ids for song_id, _ in song_rows)
        if pending_count and not JEV_API_KEY:
            print(
                f"Warning: JEV_API_KEY is not set; {pending_count} "
                "unclassified songs will default to is_english=1 if the "
                "JEV request fails.",
                flush=True,
            )

        if classification_connection is None:
            classification_db_path.parent.mkdir(parents=True, exist_ok=True)
            classification_connection = sqlite3.connect(classification_db_path)
        classification_connection.execute(
            """
            CREATE TABLE IF NOT EXISTS songclassification (
                song_id INTEGER PRIMARY KEY,
                is_english INTEGER NOT NULL CHECK (is_english IN (0, 1))
            )
            """
        )
        classification_connection.commit()

        for song_id, title in song_rows:
            if song_id in existing_ids:
                skipped_count += 1
                continue

            state_length = 0
            elapsed = 0.0
            api_started = None
            try:
                lyric_rows = words_connection.execute(
                    "SELECT words, slide_uids FROM word WHERE song_id = ?",
                    (song_id,),
                ).fetchall()
                if len(lyric_rows) != 1:
                    raise ValueError(
                        f"Expected exactly one lyric row; found {len(lyric_rows)}."
                    )
                words, slide_uids = lyric_rows[0]
                if not isinstance(words, str) or not words:
                    raise ValueError("The song has no lyric text.")

                state = _classification_state(words, slide_uids)
                state_length = len(state)
                api_started = time.perf_counter()
                is_english = _classify_state(state)
                elapsed = time.perf_counter() - api_started
                message = (
                    f"Classified {title!r} (song ID {song_id}): "
                    f"state length={state_length}, "
                    f"elapsed={elapsed:.2f} seconds, "
                    f"is_english={int(is_english)}"
                )
            except Exception as exc:
                if api_started is not None:
                    elapsed = time.perf_counter() - api_started
                is_english = True
                message = (
                    f"Warning: {title!r} (song ID {song_id}) defaulted to "
                    f"is_english=1 after an error: {exc}. "
                    f"state length={state_length}, "
                    f"elapsed={elapsed:.2f} seconds"
                )

            classification_connection.execute(
                """
                INSERT INTO songclassification (song_id, is_english)
                VALUES (?, ?)
                """,
                (song_id, int(is_english)),
            )
            classification_connection.commit()
            existing_ids.add(song_id)
            classified_count += 1
            print(message, flush=True)

        print(
            f"Classification complete: {classified_count} classified, "
            f"{skipped_count} already classified.",
            flush=True,
        )
    finally:
        for connection in (
            songs_connection,
            words_connection,
            classification_connection,
        ):
            if connection is not None:
                connection.close()
        elapsed = time.perf_counter() - process_started
        print(f"Total classification time: {elapsed:.2f} seconds", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Classify Songs.db lyrics without modifying the source databases."
    )
    parser.add_argument("--songs-db", type=Path, default=DEFAULT_SONGS_DB)
    parser.add_argument("--songwords-db", type=Path, default=DEFAULT_SONGWORDS_DB)
    parser.add_argument(
        "--output-db",
        type=Path,
        default=DEFAULT_CLASSIFICATION_DB,
        help="Separate classification database (default: songclassification.db)",
    )
    args = parser.parse_args()
    classify_all_songs_in_Songs_db(
        args.songs_db,
        args.songwords_db,
        args.output_db,
    )


if __name__ == "__main__":
    main()