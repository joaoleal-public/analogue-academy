# Analogue Academy Project Updater (F10 v1.1.0)

Standalone local release utility for the Analogue Academy course. It makes
future **approved** changes easier to distribute: a small ZIP of changed
source files is previewed, backed up, applied, verified, logged and, if needed,
rolled back. It does not generate code, decide which features may be built,
or install new features without a separate approved release bundle.

## Installation (Windows)

Requires Python **3.10+** (standard library only). No pip, Git, internet,
API keys or paid service is required.

1. Keep your existing Analogue Academy course folder (the folder that contains
   `run.py`, `academy`, `content`, `static`, and `manager`). Do not extract
   the updater *into* this folder.
2. Extract this ZIP next to the course folder. The recommended arrangement:

```text
Analogue Academy/
├── analogue-academy/        # existing v2.1 or later course
│   ├── run.py
│   ├── Start-Manager-Windows.bat
│   └── data/                # keep existing learner progress
├── updater/                 # extract the supplied updater here
│   ├── project_update.py
│   ├── Update-Windows.bat
│   └── README.md
└── analogue-academy.update-history/  # created only for confirmed operations
    ├── backups/
    ├── transactions/
    ├── update.lock
    ├── history.json
    └── CHANGELOG.md
```

3. Double-click `Update-Windows.bat`. The text menu offers preview, apply,
   history, rollback, recover, status, verify backup and select project.
   If your course is elsewhere or has a different folder name, choose
   **Select project folder** and enter its actual path. The default assumes
   the sibling folder is named `analogue-academy`.
4. When a future approved **update bundle** arrives, select **Preview update
   bundle** or **Apply update bundle** and enter/drag its ZIP path into the
   terminal. You can also drag a trusted update ZIP onto the .bat file to
   preview and apply it against the default sibling project. Full course
   release ZIPs are not update bundles and will be refused.

The utility is ready to use, but this release includes **no actual F08, F09,
or other feature update bundle**. There is nothing to apply to the existing
v2.1 application yet. Installing the utility does not touch the course or
its data.

Linux/macOS: use `./update.sh` (menu; or pass a bundle path) or
`python3 project_update.py menu`. The native Windows launcher is provided but
was not run on Windows in this build. The Python CLI/menu ran in the Linux
test environment.

## Upgrade from v1.0.0

Close the updater, then replace the old `updater/` folder with the new one
from this ZIP. Keep your original course folder and its sibling
`analogue-academy.update-history/` folder in place. The history format and
update bundle format have not changed. No course patch or migration is needed.

## Terminal interface (v1.1.0)

The purple-accented dashboard groups the existing options into Updates,
Recovery and Project, with a read-only workspace and recent transaction
overview. The existing numbered shortcuts, commands and exact typed
confirmations are unchanged. After a menu action, press Enter to return to
the dashboard. The interface wraps text for smaller terminals.

On a supported interactive terminal, color is automatic (truecolor in
Windows Terminal or when COLORTERM indicates truecolor; otherwise standard
ANSI color). Set `NO_COLOR=1` for plain, monochrome output, for example
`$env:NO_COLOR = "1"` in PowerShell, or `NO_COLOR=1 ./update.sh` on POSIX.
Output redirected to a file or pipe has no ANSI escape sequences. Terminal
colors may vary with your terminal configuration.

Interactive update previews group additions, replacements and deletions
and abbreviate the individual file hashes for readability. Full source
fingerprints are still shown. Add `--full-hashes` to plan, apply or rollback
when you need complete per-file hashes. Interactive history is summarized;
`history --details` shows the full changelog. Redirected output includes
full hashes and full history by default. These are display-only choices;
the same SHA-256 integrity checks, journals and backup files are used.

## Daily update workflow

- **Close both the course and Feature Manager**, including independently
  launched copies. Do not edit the project while applying or recovering an
  update. The updater checks the F01 lock, its own exclusive lock, and known
  default/configured loopback ports. An unrelated listener on one of those
  ports is conservatively refused. A custom-port standalone instance or
  concurrent manual edit may not be detectable; your explicit confirmation
  of closure is required. The updater never kills processes.
- Preview: see feature ID, release labels, source fingerprints, changelog,
  additions/replacements/deletions and backup location. A dry run performs
  all bundle and source fingerprint checks without creating history or backup
  files and changes no project file.
- Apply: after the identical validated manifest is displayed, type exactly
  `APPLY <update-id>` (using the shown ID). This both confirms closure and
  approves the particular operation. No silent or --force mode.
- The utility validates all payloads, stages them, creates and verifies a
  timestamped source/data backup, records a journal, then changes only the
  listed source paths. It verifies the full resulting source fingerprint,
  commits the journal and refreshes the changelog.
- After success, start Analogue Academy normally and check the new release.
  The updater does not start the app or execute tests supplied in an archive.
  Application test results in a release manifest are labelled as supplied;
  the updater's own integrity/backup operations are recorded as observed.
- When reporting a problem to ChatGPT, provide the new release label, update
  ID and the relevant changelog/status (review for private local information).
  If your tracked source differs, a fresh source-only copy may be needed
  before a compatible patch can be prepared. Do not send your data folder.

## Command-line examples

Run from the `updater` directory. Replace example paths with your own;
quotes are important when a path has spaces.

```powershell
py -3 project_update.py status
py -3 project_update.py plan "C:\Downloads\approved-update.zip"
py -3 project_update.py apply "C:\Downloads\approved-update.zip"
py -3 project_update.py history
py -3 project_update.py rollback
py -3 project_update.py recover
py -3 project_update.py verify-backup TRANSACTION_ID
py -3 project_update.py history --refresh
py -3 project_update.py history --details
py -3 project_update.py plan "C:\Downloads\approved-update.zip" --full-hashes
```

All operational commands accept `--project "C:\path\to\analogue-academy"`.
`apply`, `rollback` and `recover` prompt for an exact confirmation string.
`history --refresh` rebuilds the summary files from transaction journals;
ordinary history/plan/status/verify-backup are read-only.

## Update-bundle generation (development side)

From two distinct, known **source** trees, before and after a specifically
approved feature, run:

```powershell
py -3 project_update.py make-bundle --base "C:\release-before\analogue-academy" --target "C:\release-after\analogue-academy" --out "C:\releases\approved-update.zip" --update-id "RELEASE-UNIQUE-ID" --feature-id F08 --base-release "2.1" --target-release "NEXT-RELEASE" --description "Approved scope, precise changes, limitations" --validation-note "Observed release tests, or not run"
```

The example F08 ID is illustrative — it is **not authorisation or a shipped
F08 update**. A new approved release gets a unique update ID. Both directories
must contain the actual project source and not be edited during generation.
The output must be outside both trees and must not exist. Update bundles
contain `manifest.json` and `payload/<path>` only. Unchanged files and learner
data are excluded. The manifest includes per-file old/new SHA-256, operation,
size, portable executable flag, full source-set fingerprints and release notes.
Use the same before/after source baseline that matches the learner's installed
release. On a modified copy the updater refuses to overwrite changes, rather
than attempting a three-way merge. No bound promise of reduced AI token
consumption is made; smaller deliveries avoid unnecessary full ZIP extraction.

## Backups, history, rollback and recovery

The history folder is a sibling of the course folder, not part of the project
target. Each confirmed transaction gets its own timestamped ID, journal and
pre-operation backup if backup completes. A backup contains all allowlisted
pre-update source files, relevant learner data/configuration, and
`backup.json` (file hashes, source fingerprint and exclusions). SQLite files
are snapshotted using SQLite's online backup API and integrity checked; the DB
and manager JSON are not patched. Existing data backups, logs, locks, caches
and SQLite sidecars are excluded from the new backup; committed WAL state is
captured in the SQLite snapshot. An operational manager lock file may be
created if a data folder already exists. If there is no data folder, none is
created by the updater. No backup is deleted automatically.

Backups and history may contain **private learner data**. Keep the history
directory local and secure; do not upload it as a release package. If moving
the project, keep the same folder name and its sibling history together.
Do not hand-edit a journal, backup or manifest to bypass integrity checks.

`history.json` records full structured transactions, including update/feature
ID, timestamp, release labels, changed files, before/after hashes, verified
backup location, observed checks, supplied release notes, and outcomes.
`CHANGELOG.md` is the human-readable summary. The durable per-transaction
`journal.json` is authoritative if summary regeneration fails. A rejected
read-only preview is not a transaction and creates no audit files.
A confirmed actual transaction aborted before source mutation is logged.

**Rollback:** select rollback and type `ROLLBACK <update-id>`. Only the latest
not-yet-reversed committed update whose target fingerprint still matches can
be reversed. Verify the original backup first and back up the current source
and data again before reversing file operations. Edits since that update cause
refusal rather than overwrite. Sequential updates can be reverted in reverse
order. An already committed update ID cannot be reused, even after rollback;
request a fresh, reviewed bundle. Code rollback does **not** restore an older
learner database or manager registry. If a newer app performed a data/schema
migration, verify older-version compatibility, and arrange a separately
approved recovery if necessary.

**Failure/interruption:** payload staging and backup failures occur before
source mutations. The journal records attempted paths before each atomic
replacement/deletion. For a detected failure, the updater tries to return to
the pre-operation source state. If power/terminal/process interruption leaves
a pending journal, run `recover` and confirm `RECOVER <transaction-id>`. It
restores only attempted files whose contents match the expected before/after
hashes, and reports conflicts in `RECOVERY_REQUIRED` rather than overwriting
unexpected edits. Resolve those conflicts deliberately, then retry recovery.
An operation interrupted before its first source write is recorded as aborted.
Incomplete staging/backup folders may be retained for investigation.

This is recoverable, journalled **per-file** atomic replacement, not an
operating-system-wide atomic transaction. It relies on ordinary local
filesystem semantics and sufficient space/permissions; separate mounted
filesystems may reject atomic moves safely. Power-loss durability depends on
hardware/filesystem guarantees. Added empty folders may remain after rollback;
tracked file content is verified. Windows path aliases/reparse points, unsafe
archives, source conflicts and unsupported paths fail closed.

## Source and archive limits

Only known project source paths are in scope: the declared root source files,
`academy/`, `content/`, `static/`, `manager/`, `tests/`, `docs/`,
`assets/`, `vendor/`. Unknown root files and directories are left untouched,
not included in tracked source backups/fingerprints. Private data,
`data/`, backup/log directories, caches, virtual environments, secrets such
as .env files, and the standalone updater itself cannot be patched. Do not
store private material inside allowlisted source folders. No arbitrary
commands, scripts or migrations are executed by the utility. Source code from
a trusted approved bundle runs only through your normal app launch, at your
own discretion.

Portable path rules reject symlinks/junctions/hardlinks in tracked source,
case/Unicode aliases, unsafe Windows path names, absolute or traversal paths,
duplicate ZIP entries, encrypted/special entries, excessive sizes and invalid
checksums. Source entries are capped at 4,000, each at 64 MiB, total tracked
source at 256 MiB; individual learner data backup files over 256 MiB cause
backup failure without source changes. The ZIP manifest is capped at 2 MiB.
Fingerprint includes relative paths and file content, not modification times,
empty folders or permission-only changes. Existing file permissions are
preserved as applicable; portable executable flags set owner execution for
new scripts on POSIX. Format supports additions/replacements/deletions of
files, not ambiguous file-to-directory or case-only renames.

**Security boundary:** SHA-256 validates integrity and baseline compatibility,
not the sender's authenticity. Only run bundles obtained from a trusted,
approved release process. The utility cannot independently tell whether the
feature ID or build note asserted by a bundle is truthful. It never uses the
feature ID to implement unapproved code autonomously.

## Validation

The updater test suite uses isolated copies of the original v2.1-F01 archive,
not your real project or data. Place `Analogue_Academy_v2.1_F01.zip` beside
the updater folder, then:
```powershell
cd updater
py -3 -m unittest discover -s tests -v
```
If the original archive is elsewhere, set `ANALOGUE_BASELINE_ZIP` to its
absolute path before running the suite. (Linux/macOS: set the environment
variable and use python3.) The suite exercises real v2.1 progress/manager
state, patch build, preview, confirmation, source backup, apply, actual
process interruption, failures, recovery, reverse updates and input rejection.
The terminal tests also check layout at narrower widths, ANSI and plain-text
rendering, metadata escaping, confirmation, full/abbreviated hashes, history
and real POSIX pseudo-terminal output.
Run optional original app tests from the original application directory as
described in its README. See VERIFICATION.txt for the observed results.

The canonical Features.txt remains separately maintained. **Do not copy the
expanded external F01–F10 register over the old v2.1 app's bundled Features.txt**:
the old manager recognises seven IDs. F10 is intentionally standalone and
does not modify that registry. Future approved releases may migrate it safely.
