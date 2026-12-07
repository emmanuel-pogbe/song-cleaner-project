User selects - how many songs to pick out to clean
options of maybe 10, 20, 30
Let's say the number is N

Script selects N songs from the SQLite database - these songs will now be locked and can't be picked by any other person

Some instructions are displayed to the user before getting started on best practices for cleaning songs etc.

User goes through them one by one and starts the cleaning process, getting translations for native songs, 

For each song, user can mark as done when finished cleaning and this is where it will be marked for review by an Admin.

Things to note
PCI- followed by a 40-character SHA-1 hex hash. EasyWorship generates this on import/creation (typically a SHA-1 hash of the title/lyrics or a random 20-byte hex string). Because song_item_uid has a UNIQUE constraint, generating PCI- + a random 40-char lowercase hex string (or 1- + uppercase UUID) works cleanly.

• slide_uids:
	• A comma-separated list of 8 UIDs, each formatted as 1- followed by an uppercase UUIDv4 (e.g., 1-FFFD0DA8-B701-497D-BA30-4BFA44974E90).

• slide_layout_revisions (int64a BLOB):
	• Your hex value is 01f0e96655e3df39 repeated 8 times with slight variations (64 bytes total = 8 × 8-byte little-endian int64 timestamps).
	• Each 8-byte chunk (01f0e96655e3df39 in little-endian = 0x39dfe35566e9f001 = 4170302553771798529) is the 64-bit layout timestamp for that specific slide.


2. 
	• Build your RTF using your exact header ({\rtf1\ansi\deff0\sdeasyworship2 ... }) and put the \sdslidemarker paragraph between every slide.
	• Count your slides (N).
	• Generate N comma-separated 1-<UPPERCASE-UUID4> strings for slide_uids.
	• Pack N 64-bit little-endian integers (struct.pack(f'<{N}Q', *[rev]*N)) for slide_layout_revisions and slide_revisions (or leave all three slide_* fields NULL on brand-new inserts so EasyWorship auto-generates them when opened).

1. For song inserts:
	• song_item_uid & song_uid: Generate "PCI-" + secrets.token_hex(20) (40 lowercase hex chars).
	• layout_revision & revision: Generate a 64-bit timestamp (e.g., (int(time.time() * 10_000_000) + 116444736000000000)—standard Windows FILETIME, though any monotonically increasing 64-bit integer works).


•  Register a temporary UTF8_U_CI function in your code's database connection. You can read, insert, and update rows freely without modifying the database file's schema.


HOW TO ASSIGN SONGS
Recommended Approach: Single Working Table + Assignment ColumnsKeep one main songs table and add workflow columns. This is the cleanest, most maintainable, and safest design.1. Working Schema AdditionsAdd these columns to your working songs table (or create a working_songs view/table):SQL-- Core workflow fields
status          TEXT DEFAULT 'todo',          -- todo | assigned | in_progress | review | done | skipped
assigned_to     TEXT,                         -- username or user_id
assigned_at     DATETIME,
claimed_batch   INTEGER,                      -- optional: which batch number this belongs to
notes           TEXT,                         -- editor can leave comments
last_edited_by  TEXT,
last_edited_at  DATETIME
You can also keep a separate small batches table if you want clearer tracking:SQLCREATE TABLE batches (
  id            INTEGER PRIMARY KEY,
  start_rowid   INTEGER,
  end_rowid     INTEGER,
  size          INTEGER,
  status        TEXT DEFAULT 'available',   -- available | claimed | completed
  claimed_by    TEXT,
  claimed_at    DATETIME,
  completed_at  DATETIME
);

Preferred method: “Claim Next Batch”Instead of users manually calculating offsets, give them a button: “Claim next 40 songs”.Logic (in a transaction):
Find the next available songs ordered by rowid (or a clean sort order):SQL
SELECT rowid FROM songs
WHERE status = 'todo'
ORDER BY rowid
LIMIT 40;


All of the extra columns and tables created are temporary and will be removed when we finally collate everything and merge it back into the Easy Worship software. 

When editing a song - ensure you reset presentation_id in the song table to 0 to ensure changes reflect

Yes, a full Flask application that allows users to edit songs that are given to them. Update users can select up to 10 songs to edit and can do that over and over again. They edit songs, and when they save, it updates the Songs.db and the SongWords.db, right?
The UI should be intuitive, with 3 panes:
1. The first pane, towards it, the furthest left, shows all the songs that have been given. It shows the songs that the user has to do, that is, all the to-do tasks for that user.
2. The next pane by it shows the currently selected song. If there isn't, it's empty.
3. 70% of the screen will now be covered by the editing menu, where it can show where the song should be edited. The author field will be at the top in that 70%. In that 70%, at the top side, you can add stuff like that. You can edit, and the bottom right would contain maybe Save, Update, Submit, all those options: basically Submit and Save, essentially, to track progress.
That's for the user view. The user should be able to log in, and the admins are the ones that monitor login. When a user wants to create an account, the admin has an endpoint to call, passing in a number and a password, and that creates an account for a user. This is shared with the user directly, so that user can use those credentials to log in.
There will be another SQLite database for logging in a user. This will be saved in a Linux environment. This should be saved into a certain directory so that I can mount a volume when I deploy it online. e.g var/Songs.db var/SongWords.db var/Users.db
That's for that. Create scripts for RTF formatting because it needs to show beautifully, but the SongWords.db stores it as RTF text. Look at RTF_PARSER.md for examples on how to create the Python script for parsing RTF front and back, by the way. When the user actually finishes, the parser should be able to take the user's text and convert it into RTF that will be compatible with what is currently in the SQLite database, so it doesn't corrupt anything.

Admin should be able to see all the songs, so there should be maybe a mini dashboard, "showing the songs that are in pre into review." Admin should be able to review songs that are currently in review.

When a user submits, it actually doesn't submit entirely. The admin still has to review the user's inputted text. When the admin now finally submits, then it can now be updated on the backend.

There should also be another endpoint for downloading the entire database file, or, yes, a Python function for selecting all the inputs and then downloading it to an SQLite file locally (so it can now be updated locally to see if everything is moving forward and stuff). 
