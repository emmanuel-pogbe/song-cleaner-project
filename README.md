# Song Cleaner

Song Cleaner is a Flask application for editing existing EasyWorship songs with an editor workflow and administrator review. Editors claim batches of 10, 20, or 30 songs, save drafts, and submit them for review. Only an administrator approval writes changes to `Songs.db` and `SongWords.db`.

## Requirements

- Python 3.11 or later
- The matching EasyWorship `Songs.db` and `SongWords.db` files
- A persistent writable directory for `Users.db`

## Song language classification

Set `JEV_API_KEY` in the environment, then run from the repository root:

```powershell
$env:JEV_API_KEY = "your-key"
python .\song_cleaner\classify-songs.py
```

By default, the script reads `Songs.db` and `SongWords.db` from the repository root and creates or resumes `songclassification.db` there. Use `--songs-db`, `--songwords-db`, or `--output-db` to select other paths. The source databases are opened read-only; each successful result is saved immediately, so rerunning skips songs already classified. The script prints per-song API timing and total run time.

The app looks for `songclassification.db` beside the configured `Songs.db` by default. When present, available songs and batch claims put non-English songs first; songs without a classification follow the existing English songs. If the file is absent, the existing catalog order is unchanged. Set `SONGCLASSIFICATION_DB_PATH` if the classification database is stored elsewhere.

## Local setup (PowerShell)

From the project directory:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:FLASK_SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
$env:USERS_DB_PATH = (Join-Path $PWD "var\Users.db")
$env:SONGS_DB_PATH = (Join-Path $PWD "backup\Songs.db")
$env:SONGWORDS_DB_PATH = (Join-Path $PWD "backup\SongWords.db")
$env:ADMIN_USERNAME = "Admin900"
$env:ADMIN_INITIAL_PASSWORD = "Replace-this-with-a-long-password"
$env:SIGNUP_SECRET_CODE = "Replace-this-with-a-private-sign-up-code"
$env:APP_ENV = "development"
$env:SESSION_COOKIE_SECURE = "false"
python main.py
```

Open `http://127.0.0.1:8000`. The development server is not suitable for production. The sample EasyWorship databases are ignored by Git and should be treated as test inputs; run approval tests against copies only.

The initial admin is created in `Users.db` on the first startup. Later starts do not replace that account's password. Usernames must be 4-32 alphanumeric characters; passwords must be at least 4 characters. New editors can register from the sign-in page with the configured sign-up code; they are signed in as editors immediately and appear in the admin dashboard. Admins can continue creating editor accounts and promote editors to administrators from the dashboard. Registration and promotion are audited; promotion takes effect immediately, including for a promoted user's existing session. Admin accounts cannot be deactivated from the dashboard. Passwords and the sign-up code should be shared securely.

On startup, existing `Users.db` files are migrated from the legacy `login_number` column to `username` without changing account IDs, password hashes, roles, or active status. Back up `Users.db` before upgrading.

On the first startup with both EasyWorship databases available, the app reads `default_easyworship_songs.csv` and matches songs by trimmed, case-insensitive title **and author**. Matching song and lyric rows are copied to `DefaultSongs.db` and `DefaultSongWords.db`, then removed from the source databases and from assignments, drafts, reviews, and song-related audit entries in `Users.db`. The source song indexes are rebuilt with the app's `UTF8_U_CI` collation and checked for integrity as part of that transaction. These archive files are created beside their corresponding source databases and must remain on the persistent volume. Once both archives are complete, later starts skip this cleanup; songs restored to the source databases afterward will not be removed again. A partial or conflicting archive causes startup to fail with an explicit error rather than overwriting archive data.

The app can start before `Songs.db` and `SongWords.db` have been copied to the configured volume. In that case, liveness remains available, but `/readyz` returns `503` and song functionality is not ready. Once both files are present, the next application request or readiness probe validates them and initializes workflow rows automatically; no restart is required. Invalid files or schemas still prevent readiness and are reported in the application log.

## Configuration

Copy `.env.example` into a protected deployment environment and set unique values. The application loads `.env` when present; environment variables already set by the process take precedence.

| Variable | Required | Purpose |
|---|---:|---|
| `FLASK_SECRET_KEY` | Yes | Random, private session-signing key. |
| `USERS_DB_PATH` | Yes | Persistent app database for users, assignments, drafts, reviews, and audit history. |
| `SONGS_DB_PATH` | Yes | Path to the EasyWorship song database. |
| `SONGWORDS_DB_PATH` | Yes | Path to the matching EasyWorship lyrics database. |
| `SONGCLASSIFICATION_DB_PATH` | No | Optional classification database path; defaults to `songclassification.db` beside `SONGS_DB_PATH`. |
| `ADMIN_USERNAME` | Yes | Initial admin username; 4-32 alphanumeric characters. The deprecated `ADMIN_LOGIN_NUMBER` name remains accepted as a compatibility fallback. |
| `ADMIN_INITIAL_PASSWORD` | Yes | Initial password used only if that admin does not already exist; minimum 4 characters. |
| `SIGNUP_SECRET_CODE` | No | Private code required for self-service editor sign-up. If unset, public sign-up is disabled. |
| `APP_ENV` | No | `production` enables secure session cookies by default. |
| `FLASK_DEBUG` | No | Defaults to `false`; do not enable in production. |
| `HOST` | No | Bind address; defaults to `127.0.0.1`. |
| `PORT` | No | Listening port; defaults to `8000`. |
| `SESSION_COOKIE_SECURE` | No | Set `true` behind HTTPS; defaults to true in production and false in development. |
| `TRUSTED_HOSTS` | No | Comma-separated allowed hostnames. Configure host validation at the reverse proxy as well. |
| `BACKUP_DIR` | No | Destination for timestamped administrator-created `Songs.db` and `SongWords.db` backups; defaults to `./var/backups`. The folder is created on the first backup. |

Never put live passwords or secret keys in source control. Use a secret manager or protected environment configuration for production. The first admin's environment password is not rotated or reapplied on subsequent startups.

## Production deployment on Linux

Mount a persistent **local** volume at `/var/lib/song-cleaner` and place the matching EasyWorship databases there:

```text
/var/lib/song-cleaner/
  Users.db
  Songs.db
  SongWords.db
  DefaultSongs.db
  DefaultSongWords.db
  backups/
```

The service account needs read/write access to the three database files, write access to their containing directory (SQLite may create journal files), and permission to create and write under `BACKUP_DIR`. The backup directory is created automatically when an administrator requests the first backup. Restrict these paths to the service account. Do not use a network filesystem for the SQLite databases. Run one application deployment against a shared local volume; SQLite serializes writers, and approval/export/backup operations require short exclusive coordination.

Create a dedicated virtual environment and install dependencies:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Set all required environment values through the service manager or secret manager, then run with a production WSGI server behind an HTTPS reverse proxy:

```sh
gunicorn --workers 2 --threads 4 --bind 0.0.0.0:8000 main:app
```

Keep Flask debug disabled, enforce HTTPS at the proxy, set `SESSION_COOKIE_SECURE=true`, restrict admin access at the network layer where practical, and expose `/healthz` for liveness and `/readyz` for database readiness. The app may start while the EasyWorship database files are still being copied to the volume; it will remain unready until both files are present, validated, and workflow rows are initialized. Never run the Flask development server in production.

First-run cleanup uses one SQLite transaction across `Songs.db`, `SongWords.db`, `Users.db`, `DefaultSongs.db`, and `DefaultSongWords.db`. All five must use a rollback-journal mode (DELETE, TRUNCATE, or PERSIST); startup refuses to clean up if any uses WAL mode. Approval likewise uses one transaction across its three databases (`Songs.db`, `SongWords.db`, and `Users.db`) and refuses to write in WAL mode. Do not change journal modes while the application is running. Use **Backup Databases** in the admin dashboard to create a timestamped pair of source-database snapshots under `BACKUP_DIR`; test restore procedures before rollout.

## Workflow and safety

- Editor drafts and review state live only in `Users.db`; EasyWorship schemas are not extended.
- Editors can have at most 50 songs assigned, in progress, or returned for changes at a time. A batch that would exceed the limit is reduced to the remaining capacity; songs in review or already approved do not count toward the limit. The editor queue shows counts for to-do, in-review, and approved songs.
- A `word.song_id` joins to `song.rowid`; the two tables have independent rowids.
- RTF paragraphs and slide boundaries are parsed separately. `\\sdslidemarker` starts a new slide; in legacy documents where several `\\par` paragraphs share one `{\pard...}` group, an empty paragraph separates slides. Other paragraphs remain on the current slide.
- Approval resets `song.presentation_id` to zero, advances revision values, preserves the existing song identity UIDs, and refreshes the slide UIDs/revision metadata.
- Administrators can download an authenticated ZIP with snapshots named `Songs.db` and `SongWords.db`; it excludes `Users.db`.

## Tests

Run the standard-library unit and integration test suite:

```powershell
python -m unittest discover -s tests -v
```

Tests create temporary copies of the sample databases and must never mutate `backup\Songs.db` or `backup\SongWords.db`.

Before deploying an EasyWorship database, scan every lyrics row and verify
parse/serialize round trips:

```powershell
python check_rtf_database.py --database .\SongWords.db --log-file .\rtf-check.log
```

The checker continues past invalid rows, logs their song IDs, and exits with a
nonzero status if any row fails. Treat failures as a deployment blocker and
review the log; it does not modify the source database.

After cleaning or adding songs, rebuild EasyWorship's search index from the
matching song and lyrics databases:

```powershell
python rebuild_songkeys.py .\Songs.db .\SongWords.db .\SongKeys.db
```

The script extracts searchable lyrics directly from RTF without an additional
parser dependency, combines field flags when a word appears in multiple
fields, validates the generated database, and replaces the output only after
the rebuild succeeds.