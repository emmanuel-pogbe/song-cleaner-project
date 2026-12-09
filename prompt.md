# Implementation Prompt: Multi-user EasyWorship Song Editor

## Mission

Implement a secure, small Flask web application that lets multiple authenticated users clean and edit existing EasyWorship songs, save drafts, and submit them for administrator review. Only an administrator's approval may apply a draft to the EasyWorship `Songs.db` and `SongWords.db` files. Provide an administrator-only ZIP download containing a consistent pair of the resulting databases.

Work from the repository root. Read `PLAN.md`, `RTF_PARSER.md`, `README.md`, `coallition.py`, and the schemas in `backup\Songs.db` and `backup\SongWords.db` before implementation. `main.py` is currently empty; `coallition.py` is a one-off SQLite prototype, not a Flask application. Do not treat backup databases as production data or modify them while developing.

Build the application end-to-end, update the README with setup and deployment instructions, and run the focused tests described below. Keep the solution understandable and maintainable; do not introduce a frontend framework or an external translation service unless required later.

## Confirmed product decisions

- Editing is for existing songs; song creation/import is out of scope.
- Users can claim batches of 10, 20, or 30 songs, and may claim another batch after completing or otherwise resolving their current work.
- Pending assignments, drafts, users, review decisions, and audit history belong in `Users.db`, not in the EasyWorship schemas.
- User changes are staged until administrator approval. Approval applies them to `Songs.db` and `SongWords.db`.
- Translation is manual: provide editing capability for translated text without calling a translation API.
- An administrator can download a ZIP containing synchronized `Songs.db` and `SongWords.db` snapshots.
- Seed the initial administrator from environment configuration. Administrators create numbered user accounts with a password; there is no public registration.
- The editing workspace uses the requested 15% / 15% / 70% three-pane layout. Use the supplied EasyWorship screenshot as a visual reference for a clear dark editing interface, not as a requirement to duplicate EasyWorship.

## Repository and database facts

### Existing files

- `PLAN.md` describes the assignment/review workflow, EasyWorship metadata quirks, and the `presentation_id` reset requirement.
- `RTF_PARSER.md` contains representative RTF samples, including a translated line that remains on the same slide and hidden verse/chorus labels.
- `coallition.py` demonstrates registering a `UTF8_U_CI` SQLite collation and updating `song.presentation_id`; do not import its hard-coded paths, sample data, or connection lifecycle into the web application.
- `backup\Songs.db` and `backup\SongWords.db` are sample input databases only.

### Source schemas and invariants

`Songs.db` contains a `song` table with `rowid` as its primary key and columns including `song_item_uid`, `song_rev_uid`, `song_uid`, `title`, `author`, `presentation_id`, `layout_revision`, and `revision`. Its text columns use the custom `UTF8_U_CI` collation. Register that collation on every connection that opens this database. Match the existing comparison behavior with a Unicode case-insensitive comparator; never edit the database schema to remove the collation.

`SongWords.db` contains a `word` table with its own `rowid`, `song_id`, `words`, `slide_uids`, `slide_layout_revisions`, and `slide_revisions`. `word.song_id` refers to `song.rowid`; **the two tables' rowids are not the same key**. For example, sample song IDs 1592 and 3164 correspond to different `word.rowid` values.

The EasyWorship database files are not workflow stores. Do not add assignment, status, draft, or review columns to them. Keep their existing schema and preserve existing song identity fields when editing. For an approved existing-song edit:

1. Update the existing `word.words` RTF and its slide metadata fields coherently with the resulting slide structure.
2. Update edited song metadata supported by the UI (at minimum title and author) in the corresponding `song` row.
3. Set `song.presentation_id = 0` so EasyWorship refreshes the presentation.
4. Advance `song.layout_revision` and `song.revision` to valid 64-bit revision values.
5. Do not regenerate `song_item_uid`, `song_rev_uid`, or `song_uid` for an existing song.
6. Apply all approved changes with explicit transaction and rollback behavior. A database write failure must leave the item awaiting review and report an error; never display success for a partial or failed write.

Read-only inspection of both databases must be possible without changing source files. Validate their paths, schemas, and write permissions when both source files are present. The app may start while either source database is absent so operators can populate a mounted volume; keep `/healthz` available, report `/readyz` as unavailable, and validate/seed workflow data automatically when both files arrive. Invalid files, schemas, or permissions must still block readiness with actionable logs. Use parameterized SQL everywhere.

## Functional requirements

### Authentication and roles

- Provide username/password login and logout. Usernames must be 4-32 alphanumeric characters; passwords must be at least 4 characters and may be alphanumeric.
- Store password hashes, never plaintext passwords. Use a current password-hashing implementation from a maintained library (Werkzeug's supported password hashing helpers are acceptable).
- Support `admin` and `editor` roles. Protect every administrative endpoint and page with server-side authorization; hiding UI controls is not authorization.
- Seed the initial admin idempotently on first initialization. Do not overwrite an existing admin password on every application restart.
- Admins can create, activate/deactivate, and inspect accounts, and promote editor accounts to admin. Account creation accepts a username and initial password; hash the password before storage. Audit promotions and apply a promoted role to existing sessions on their next request. Do not expose a self-promotion or admin-demotion action.
- Migrate existing `Users.db` account identifiers from `login_number` to `username` without changing account IDs, password hashes, roles, or activity state. Keep the legacy `ADMIN_LOGIN_NUMBER` environment variable as a compatibility fallback while documenting `ADMIN_USERNAME` as canonical.
- Apply CSRF protection to state-changing browser actions. Use secure, HTTP-only, same-site session cookies and enforce HTTPS in production.
- Do not add self-service registration or expose credentials, hashes, session identifiers, or sensitive configuration in responses or logs.

### Song assignment and editor workflow

- After login, an editor chooses exactly one allowed batch size (10, 20, or 30) and claims the next available songs.
- Claims must be atomic so two concurrent requests cannot assign the same song. Use a transaction in `Users.db` and deterministic ordering by source song `rowid` (or a documented stable equivalent).
- An assigned song is unavailable to other editors until it is approved or an administrator explicitly releases/reassigns it. Do not silently time out and reassign active work.
- Editors see their assigned queue, progress/status, and clear current-song selection. Save drafts without submitting; resume saved work after logout/restart.
- Editors can submit a completed draft for review. Submission freezes the submitted version for review and makes it visible on the admin dashboard. Editors cannot directly approve or write source database rows.
- Admin review supports approve and return-for-changes with feedback. Rejected/returned songs go back to their assigned editor and remain locked to that editor. Approval is terminal for that draft and updates the source databases.
- Track actor, timestamps, state transitions, and review feedback in the workflow database.
- Define and validate state transitions centrally. At minimum support `todo`, `assigned`, `in_progress`, `in_review`, `changes_requested`, and `approved`; do not allow invalid transitions through direct API calls.

### Three-pane editing workspace

Create a responsive HTML interface with these desktop proportions:

1. **15% left pane:** the signed-in editor's assigned song queue, searchable/filterable by status and showing title plus progress.
2. **15% middle pane:** details for the selected song, including title, author, workflow status, and relevant identifiers.
3. **70% right pane:** song editor, with title/author controls at the top, structured lyrics editor, and prominent **Save draft** and **Submit for review** actions.

Use the reference image's legible dark theme and visual hierarchy. The editor must be intuitive without requiring users to write RTF. Provide clear loading, empty, validation, saved, submitted, conflict, and error states. On narrow screens, stack or tab the panes without losing access to any action.

Represent content as structured paragraphs grouped into slides, not as user-authored raw RTF. Support:

- Editing a paragraph's text and a section label (e.g. Verse 1 or Chorus 1).
- Adding, removing, and reordering paragraphs and slides.
- A clear distinction between a new line/paragraph on the current slide and a new slide.
- Insert a new line or section label directly after the currently focused paragraph; insert a new slide immediately after the slide containing the focused paragraph. Append only when no paragraph is selected.
- Provide an Undo button beside the editing toolbar actions and support Ctrl+Z (Cmd+Z on macOS) for editor changes, including typing, metadata edits, and structural changes. Group consecutive typing into a single undo step.
- Do not show redundant paragraph up/down controls; use focused insertion and Undo to keep editing predictable. Disabled controls must use a non-loading disabled cursor.
- Multiple paragraphs on one slide, including a translated line on the next paragraph without an intervening slide marker.
- A preview/list of slide contents similar in spirit to EasyWorship's left-hand slide list.
- Editing title and author, and entering translation text manually.

Do not silently discard unsupported content or formatting during parse/edit/save. If an RTF construct cannot be preserved safely, keep the original unchanged and show a useful error rather than saving a lossy rewrite.

### RTF parser and writer

Implement reusable Python functions in a dedicated module for parsing EasyWorship RTF into the structured editor model and serializing that model back into compatible RTF. Follow the examples and rules in `RTF_PARSER.md`.

Important behavior:

- Recognize the EasyWorship header (`{\rtf1\ansi\deff0\sdeasyworship2 ...}`), font/color tables, paragraph groups, and `\sdslidemarker`.
- A `\sdslidemarker` marks a slide boundary. Ordinary paragraphs without that marker remain on the same slide. The Tobechukwu example's title and translation paragraphs therefore stay together on the same slide.
- Preserve section labels as hidden label paragraphs using the EasyWorship label controls demonstrated in `RTF_PARSER.md`; labels are not automatically slides.
- Preserve paragraph style/template information (including the existing style/size controls) instead of applying one hard-coded font size or style to every song.
- Correctly escape RTF braces, backslashes, and special characters; decode/encode RTF Unicode controls such as `\uN?`; preserve meaningful whitespace and paragraph order.
- Do not parse or generate RTF with broad regular expressions. Use a bounded tokenizer/parser or a tested library with explicit handling for EasyWorship controls and unknown destinations.
- Keep original RTF available alongside the parsed draft for safe comparison and recovery. Do not overwrite it when parsing fails.
- When serializing, generate a valid header and paragraph structure matching the source's style. Emit slide markers only between actual slides.
- Keep `slide_uids` count aligned with the serialized slide count. Each UID must follow `1-` plus an uppercase UUIDv4. In the supplied database samples, `slide_layout_revisions` contains one little-endian 64-bit value per slide (8 bytes per slide), while `slide_revisions` is a single 8-byte value, not one value per slide. Preserve this distinction: update the layout-revision blob to match the resulting slide count and update `slide_revisions` as one valid 8-byte revision value. Preserve existing per-slide UIDs where slide identity is preserved; generate valid IDs for new slides. Verify the encoding and revision behavior against the supplied samples and `PLAN.md`; do not apply the plan's N-values-for-both-fields suggestion blindly. Validate all three fields before writing.
- Generate 64-bit song revision values using a consistent monotonically increasing strategy (a Windows FILETIME-style timestamp is acceptable); validate integer ranges before database writes.

### Administrator dashboard

- Show counts and queues for available, assigned/in-progress, in-review, changes-requested, and approved work.
- List review items with song title, editor, submitted timestamp, and status.
- Let admins inspect the submitted structured draft, compare it with the original, edit metadata if needed, approve, or return it with required feedback.
- Prevent stale or duplicate approvals. Use a version/revision check and make approval idempotent or return a conflict if another admin has already resolved it.
- Include account management for editor creation and activation.
- Provide admin-only ZIP download of consistent database snapshots named clearly as `Songs.db` and `SongWords.db`. Build the ZIP from snapshots, not by exposing live filesystem paths. Avoid including `Users.db`, secrets, temporary files, or unrelated data.

## Workflow storage in `Users.db`

Create and maintain a separate SQLite schema for application workflow data. Use idempotent schema initialization/migrations and foreign keys where applicable. Keep this data separate from both EasyWorship database files. A reasonable normalized design should include:

- `users`: alphanumeric username, password hash, role, active flag, and created/updated timestamps.
- `batches`: claimant, requested size, state, and timestamps.
- `song_workflow`: EasyWorship `song.rowid`, current status, assigned editor/batch, assignment/submission/update timestamps, and optimistic version.
- `drafts`: song ID, editor, serialized structured content, original/source version reference, edited metadata, saved timestamp, and draft version.
- `reviews` or equivalent audit history: reviewer, decision, feedback, and timestamp.
- `audit_log`: security-relevant account, assignment, submission, review, and approval events.

This is a design baseline, not a reason to create excessive abstraction. Keep a single authoritative workflow state per song and enforce uniqueness so a song cannot be actively assigned to multiple editors. Initialize workflow rows for existing source songs idempotently without rewriting either source database.

Store enough source revision information with each draft to detect that the source changed after editing began. If an approval encounters a source revision conflict, do not overwrite newer source data; return a conflict to the admin and preserve the draft for resolution.

## HTTP routes / API contract

Implement browser-facing Flask routes and JSON endpoints using consistent validation, response shapes, authentication, and error handling. These routes are the expected minimum; adapt names only if the README documents the final contract.

| Method | Path | Access | Behavior |
|---|---|---|---|
| `GET` | `/login` | Public | Render login form. |
| `POST` | `/login` | Public | Authenticate username and password; use a generic failure message. |
| `POST` | `/logout` | Authenticated | Invalidate session. |
| `GET` | `/` | Editor/admin | Render role-appropriate dashboard. |
| `GET` | `/api/me` | Authenticated | Return current user's safe profile and role. |
| `GET` | `/api/songs/available` | Editor | Return claimable count/preview without reserving songs. |
| `POST` | `/api/batches` | Editor | Claim a batch; accept only size 10, 20, or 30; return assigned songs. |
| `GET` | `/api/my/songs` | Editor | List the caller's assignments and statuses. |
| `GET` | `/api/songs/<song_id>` | Assigned editor/admin | Return metadata and structured content; enforce ownership for editors. |
| `PUT` | `/api/songs/<song_id>/draft` | Assigned editor | Validate and save draft with optimistic concurrency. |
| `POST` | `/api/songs/<song_id>/submit` | Assigned editor | Submit the current saved draft for admin review. |
| `GET` | `/admin` | Admin | Render dashboard and review queues. |
| `GET` | `/api/admin/reviews` | Admin | Filter/list submitted reviews. |
| `GET` | `/api/admin/reviews/<song_id>` | Admin | Return original and submitted versions for review. |
| `POST` | `/api/admin/reviews/<song_id>/approve` | Admin | Apply the submitted draft to both EasyWorship databases and record approval. |
| `POST` | `/api/admin/reviews/<song_id>/changes` | Admin | Return work to its assigned editor with required feedback. |
| `POST` | `/api/admin/users` | Admin | Create an editor account with a username and hash its password. |
| `GET` | `/api/admin/users` | Admin | List safe account details only. |
| `PATCH` | `/api/admin/users/<user_id>` | Admin | Activate/deactivate an editor account. |
| `POST` | `/api/admin/users/<user_id>/promote` | Admin | Promote an editor account to admin; reject non-editor accounts. |
| `GET` | `/api/admin/export/databases.zip` | Admin | Download consistent snapshots of the two EasyWorship DB files. |
| `GET` | `/healthz` | Public or internal | Liveness only; expose no secret/configuration details. |
| `GET` | `/readyz` | Internal/admin | Readiness check for required DB files and schema. |

Use appropriate HTTP status codes: `400` malformed input, `401` unauthenticated, `403` unauthorized, `404` inaccessible/missing resource, `409` stale version or invalid current state, `422` field validation, and `500` unexpected server failure. Return safe error messages; log details server-side without passwords, cookies, or submitted credentials. Never use broad exception handling that converts failure into success.

## Environment and deployment requirements

Read configuration from environment variables, validate it at startup, and document every setting in `.env.example` and `README.md`. Never commit live credentials.

Required:

- `FLASK_SECRET_KEY` — cryptographically random secret, unique per deployment.
- `USERS_DB_PATH` — writable mounted path for user/workflow data; production example `/var/lib/song-cleaner/Users.db`.
- `SONGS_DB_PATH` — mounted EasyWorship database path; production example `/var/lib/song-cleaner/Songs.db`.
- `SONGWORDS_DB_PATH` — mounted EasyWorship words database path; production example `/var/lib/song-cleaner/SongWords.db`.
- `ADMIN_USERNAME` — initial admin's 4-32-character alphanumeric username. `ADMIN_LOGIN_NUMBER` may be accepted as a deprecated compatibility fallback.
- `ADMIN_INITIAL_PASSWORD` — initial admin password (minimum 4 characters), used only for idempotent bootstrap.

Document and provide safe defaults for operational settings such as `FLASK_DEBUG` (false in production), `HOST` (`0.0.0.0` in a container), `PORT`, `SESSION_COOKIE_SECURE` (true behind HTTPS), `TRUSTED_HOSTS`, and optional backup/snapshot directory. Do not silently substitute sample database paths in production. Fail fast with an actionable message for missing secrets, invalid schemas, or unusable mounted directories. Missing EasyWorship files should not stop startup: expose liveness, keep readiness unavailable, and initialize workflow data when both files are later mounted.

Document a Linux volume layout, for example:

```text
/var/lib/song-cleaner/
  Users.db
  Songs.db
  SongWords.db
  backups/
```

The mounted directory must persist across container restarts. Explain file ownership/permissions and that all application instances must coordinate access to the same SQLite files on a local persistent volume; do not recommend SQLite on a network filesystem. Use SQLite busy timeouts and short write transactions. Run with a production WSGI server (not Flask's development server), HTTPS via a reverse proxy, debug disabled, and restricted network access to admin routes. Include deployment startup and health-check commands. Do not include an unnecessary container/orchestrator setup unless the repository already has one or it materially helps deployment.

## Implementation sequence

Complete these phases in order, preserving a runnable application at each stage:

### Phase 1 — Inspect and establish foundations

1. Inspect the repository, current database schemas, and all RTF examples. Confirm there are no existing Flask routes or established test conventions.
2. Add a minimal dependency manifest for Flask, password hashing/CSRF support if needed, and test dependencies. Pin or bound versions consistently with repository conventions.
3. Add configuration loading/validation, database connection helpers, the required `UTF8_U_CI` collation, application factory, and safe startup checks.
4. Add idempotent `Users.db` schema initialization and one-time admin bootstrap.
5. Add `.env.example`, ignore local secrets/runtime database files as appropriate, and update README setup instructions.

### Phase 2 — Parse and serialize RTF safely

1. Define typed structured content models for slides, paragraphs, labels, and song metadata.
2. Implement parser/tokenizer, escaping/unescaping, Unicode handling, and serialization in a dedicated module.
3. Preserve style/template details and unknown constructs safely; fail closed if a round trip would be lossy.
4. Add focused tests using the real examples from `RTF_PARSER.md`, including the Tobechukwu same-slide translation and hidden Verse/Chorus labels.
5. Verify parser/writer round trips preserve slide boundaries, paragraph order, labels, and the distinct encodings of all three slide metadata fields.

### Phase 3 — Workflow, assignment, and draft services

1. Build repository/service functions for source song lookup using the correct `song.rowid` ↔ `word.song_id` relationship.
2. Initialize workflow rows without altering source databases.
3. Implement atomic claiming for each allowed batch size with concurrent-claim tests.
4. Implement access-checked song loading, draft save/resume, optimistic version checks, submission, return-for-changes, and state-transition validation.
5. Add audit events for assignment, save, submission, review, approval, and account changes.

### Phase 4 — Authentication and editor UI

1. Add login/logout, session security, CSRF, password hashing, and role-protected route decorators/helpers.
2. Add editor dashboard with claim controls for 10/20/30 and assigned-song queue.
3. Implement the 15/15/70 workspace, structured lyrics/slide editing controls, metadata editing, autosave only if explicitly surfaced as saved, manual translation entry, and Save draft / Submit for review.
4. Add responsive behavior, accessibility labels/keyboard navigation, and clear loading, empty, validation, conflict, and error states.
5. Verify an editor cannot view or edit another editor's assignment by changing a URL or request body.

### Phase 5 — Admin review and source database approval

1. Build admin dashboard, review queue, original-versus-draft comparison, and account-management screens.
2. Implement approval as a guarded operation: verify ownership/state/version, serialize RTF, validate UID/revision metadata, and apply all source updates with a transaction that rolls back on any failure.
3. Reset `presentation_id` to `0`; bump song revisions; preserve existing song identity fields.
4. Implement return-for-changes with required feedback and prevent duplicate/stale approval.
5. Add tests proving unapproved drafts never change the EasyWorship files and successful approval updates both files consistently.

### Phase 6 — Export, operational hardening, and release validation

1. Implement admin-only consistent database snapshots and ZIP response with only `Songs.db` and `SongWords.db`.
2. Harden validation, status codes, safe logging, startup/readiness checks, SQLite timeouts, file permissions, and configuration documentation.
3. Run focused unit and integration tests against temporary copies of the sample databases; never run mutating tests against repository backups.
4. Test login, role boundaries, batch contention, draft recovery, review/rejection/approval, rollback on failure, export contents, and health checks.
5. Update README with local setup, first-admin bootstrap, environment variables, Linux volume mounting, production serving, backup/restore, and known SQLite deployment constraints.

## Required tests and acceptance criteria

The implementation is complete only when all of the following are demonstrated:

1. The application starts with valid environment configuration and fails clearly when required configuration or database schemas are invalid.
2. Login uses stored hashes, public registration is absent, inactive users cannot log in, and admin routes reject editor sessions.
3. Two concurrent users cannot claim the same song; only batch sizes 10, 20, and 30 are accepted.
4. An editor can save a draft, leave, log in again, continue, and submit; source databases remain byte-for-byte unchanged before approval.
5. The editor can add a paragraph/label after the selected paragraph and a new slide after the selected slide. Ctrl+Z and the Undo button restore recent text, metadata, and structural edits.
6. RTF tests cover: two paragraphs on one slide; slide markers; hidden labels; quotes, braces, backslashes, Unicode/non-ASCII text; empty content; and the representative examples in `RTF_PARSER.md`.
7. `slide_uids` count equals the resulting slide count; `slide_layout_revisions` is exactly `8 * slide_count` bytes; `slide_revisions` remains exactly one 8-byte value, matching the supplied database samples. Verify values and encodings against fixtures.
8. A successful admin approval updates the correct `word` row by `song_id`, updates supported metadata on the matching `song.rowid`, sets `presentation_id` to zero, advances revisions, and leaves song identity UIDs unchanged.
9. Failure at any point in approval rolls back both source-database changes, leaves review state recoverable, and surfaces an error.
10. A stale draft or duplicate approval cannot overwrite newer source data or produce a second successful approval.
11. Return-for-changes records feedback and restores editing access only to the assigned editor.
12. The export is administrator-only, contains exactly a consistent `Songs.db`/`SongWords.db` pair, and does not expose `Users.db`.
13. Automated tests operate on temporary database copies and leave `backup\Songs.db` and `backup\SongWords.db` untouched.
14. README and `.env.example` accurately document all required configuration and production deployment assumptions.

## Engineering constraints

- Keep changes limited to this application's requirements; do not modify EasyWorship schemas or sample records.
- Keep filesystem/database paths configurable; do not hard-code the repository's `backup` paths in production code.
- Use parameterized SQL, short transactions, explicit commits/rollbacks, and SQLite busy timeouts.
- Use clear module boundaries for configuration, database access, RTF conversion, workflow/business logic, routes, and templates.
- Keep UI state and authorization decisions server-validated.
- Do not log passwords, password hashes, session cookies, or full secret-bearing environment configuration.
- Do not add cloud translation, public signup, arbitrary database uploads, or song creation.
- Report the exact validation commands run and any remaining limitations when implementation is finished.
