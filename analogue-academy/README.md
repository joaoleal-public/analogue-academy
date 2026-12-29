# Analogue Academy 2.0

A dependency-free, local-first analogue electronics course. Designed for a returning engineering student, approximately five hours per week over twelve weeks.

## Quick start (Windows)

1. Install **Python 3.10 or later** from https://www.python.org/downloads/ if not already installed. During installation, enable the option to add Python to PATH if available.
2. Extract the entire ZIP into its own folder (do not run from inside the ZIP).
3. Double-click `Start-Windows.bat`. Your browser should open automatically at **http://127.0.0.1:8765**. Keep the command window open.
4. To stop the application, press Ctrl+C in the command window or close it.

Alternatively, open PowerShell in the extracted folder:

```powershell
py -3 run.py
# Or: python run.py
```

If port 8765 is already in use, run `py -3 run.py --port 8770` and use the new URL. macOS/Linux: `python3 run.py` or `./start.sh`. With `--no-browser` the server does not automatically open a browser.

There is nothing to install with pip. No cloud API or internet connection is required after Python is installed. No telemetry, online accounts or CDNs. The HTTP server only listens on 127.0.0.1.

## Using the course

- The dashboard starts at **2.1 Series circuits** (your last course position), but the diagnostic and all other sections are freely accessible.
- The curriculum includes 17 core lesson sections and 21 exercise sets, across 12 weeks. Week 1 is the most detailed; the later modules provide a working core that can be deepened.
- Every exercise has two separate actions: **Evaluate my answer**, followed by **Show step-by-step solution**. Wrong or partial answers do not automatically disclose the solution. Editing an answer disables reveal until the revised attempt is evaluated.
- Enter all requested values (including zero). Bare numeric values are interpreted in the displayed unit. Compatible explicit units are converted, for example `0.002 A` for `2 mA`, or `6000 Ω` for `6 kΩ`. Either decimal comma or decimal point works. Numerical tolerances are configured by the curriculum. Conceptual questions use selectable answers.
- Feedback and partial credit are per sub-question, including dimension/unit errors. Automatic evaluation does **not** check handwritten/free-form derivations. Use the notes to document your working and compare it with the worked solution.
- Every section can be opened at any time. To mark a section complete, obtain a correct result on all its exercise sets. This does not claim that a laboratory was independently verified.
- Six live analytical model types: Ohm’s law, series, parallel, loaded voltage divider, RC low-pass and ideal inverting amplifier. These calculate ideal equations; they are not a SPICE engine.
- Download the lesson's LTspice `.cir` netlist and open it in a separate LTspice installation if desired. Expected observations are available behind a disclosure. Netlists are authored examples; LTspice itself is not bundled.
- Save notes using the button at the end of each lesson. Progress, evaluated answers, completion, notes and the resume location persist across restarts.

## Data and backups

The application creates `data/progress.sqlite3` on first run. Stop the application and copy the data folder to back up all your information. To restore, stop the app and restore this folder to the same location. Keep a backup before updating the program. Export progress produces readable JSON for inspection and portability, not a directly importable backup.

Unsubmitted draft answers are not persisted; evaluated attempts are. An existing v0.1 Rust database cannot be imported automatically. This is a new application and new data schema.

## Project structure

```
run.py                 Windows / cross-platform entry point
Start-Windows.bat      Double-click launcher
academy/course.py      Content loader, public/private data projection, grading
academy/store.py       SQLite persistence, attempts, mastery, notes
academy/server.py      Loopback HTTP routing and API
content/manifest.json  Course identity, duration and module labels
content/week-01.json   Modular course content (one file for each week)
content/week-02.json … week-12.json
static/index.html      Application shell
static/style.css       Responsive design
static/app.js          Navigation, course, evaluation and progress interface
static/circuits.js     Analytical circuit models and canvas drawing
tests/                 Automated regression tests
```

## Expanding the curriculum

Edit or add section objects within the relevant `content/week-XX.json`. Restart the server to reload changes. Keep IDs stable for existing sections and exercises so their saved progress remains associated. For a substantially changed exercise, use a new ID so old mastery remains distinct.

A section contains `id, week, title, minutes, objectives, theory, exercises`, plus optional `experiment` and `lab`. Each theory block contains `title, body, formula, definitions, derivation`. Each exercise contains stable `id, title, prompt, fields, steps, check`. A number field has `id, label, kind: "number", unit, expected, tolerance, hint`; a choice field has `kind: "choice", options, expected, hint`. The loader checks unique IDs and basic content completeness. The public curriculum endpoint strips answer keys and worked solutions; the server issues attempt IDs to gate solution requests.

For more experiment types, implement their controls, equations and drawing in `static/circuits.js`, then attach the experiment name to lessons. For larger multi-course deployments, move the manifest loader and storage interfaces to a course registry, introduce schema migrations and authenticated user-specific attempt tables. The current solution gate is for one trusted local learner, not secure proctoring. Source files contain the answer keys for offline use.

## Automated checks

From the project directory:

```shell
python -m unittest discover -s tests -v
```

All server tests use temporary SQLite databases. The app was exercised via real HTTP requests for grading, answer-key redaction, solution gating, per-part unit conversion, progress, notes and completion. JavaScript syntax checked with Node. The browser runtime and LTspice were not available during this build, so live visual and LTspice execution still need verification on your computer. The project is source code, not a compiled Windows executable.

## Pedagogical scope

This is a course host with a substantive initial 12-week curriculum, not an exhaustive 60-hour university textbook or an AI tutoring service. Suggested study time includes solving independently, checking simulations, writing reports and additional practice. To expand toward the full master syllabus, add more lessons for transient RLC, diode applications, transistor topology-specific design, non-ideal op-amps, higher-order filters and stability analysis.

---

## Feature Manager (release v2.6-F13 / F01 + F11 + F08 + F12 + F09 + F13)

This release adds F13 six dark appearance palettes to the existing F01, F11, F08, F12 and F09 integrations. The
teaching application layout, learning workflow, lesson/exercise IDs, JSON content
and progress DB schema remain unchanged. F02–F07 are planning entries
only; F10 remains a separate standalone utility. F11 and F12 are core manager infrastructure.

### Upgrade safely (Windows)

Recommended for an exact v2.5-F09 installation: use the **F13 update bundle** with the
existing standalone F10 updater. An older installation must apply the missing
compatible releases first or use a backed-up fresh v2.6 full installation.
Close both course and manager; launch
`Update-Windows.bat` from the sibling updater folder, select Preview, then Apply
and type the exact confirmation displayed. The updater verifies the original v2.5-F09
source, backs up source/data and applies only approved F13 code and roadmap metadata.
For a fresh install (or explicitly backed-up manual migration), use the full ZIP
as follows. Do not overwrite an existing folder with the full ZIP.

1. Close the standalone course and any old manager. **Copy your existing
   application folder, including its `data` folder, to a safe backup location.**
2. Extract this ZIP into a new folder. If you have existing progress, copy the
   old `data/progress.sqlite3` (or the entire stopped application's `data` folder)
   to the new application's `data` folder. Do not copy data while the course is
   writing to it. This package deliberately contains no learner database.
3. Double-click `Start-Manager-Windows.bat`. Python 3.10+ is the only runtime
   requirement. The manager opens at **http://127.0.0.1:8766/**. Keep its command
   window open; select **Start course**, then **Open course** to use the course.
   The default course address remains http://127.0.0.1:8765/.
4. The original `Start-Windows.bat` is unchanged and still starts the course
   directly. If it is already running on the chosen port, the manager will report
   the port as busy rather than adopt, restart or kill that process.

Alternatives:
```powershell
py -3 manage.py
# Or: python manage.py
# Use a different manager port if necessary:
py -3 manage.py --port 8776
```
Linux/macOS: `python3 manage.py` or `./start-manager.sh`.
Use `--no-browser` to suppress opening the manager page on launch.

### Management workflow

- Roadmap shows the canonical scope, estimates, dependencies, installation version,
  independent status and activation. F01 starts active; disabling it blocks
  future managed starts/restarts but leaves the manager and safe Stop available.
  Nothing is automatically started when opening the manager.
- Save the planning note, prepare a proposal, and explicitly confirm approval for
  exactly one eligible feature when the queue is empty, or use the F12 queue below.
  For direct approval, required dependencies must already be completed
  and installed. Approved scope is locked; withdraw an unstarted approval before
  revising it. Use **Copy approved build request** and paste the request into
  ChatGPT yourself. The manager does not send anything to ChatGPT or install code.
- Record an external build start and outcome in the local log, with real tests,
  resource estimates and limitations. A completed outcome requires a declared
  installed release and an in-progress build. An uninstalled feature cannot be
  activated. Partial/blocked builds require fresh approval before continuing.
  Status changes are manual local records, not proof of an external build.
  Future approved releases must declare installation/version in
  `manager/installed.json` and add any feature-specific settings/integration code.
- F11: `manager/features.json` is the shipped canonical development-roadmap
  snapshot; `Features.txt` is generated from it, including original scopes,
  estimates and the build log. A separately delivered newer **features.json**
  can be imported, reviewed and exported via the manager without modifying
  any source file. Development status is distinct from local workflow status,
  actual installed versions and activation.
- Select the JSON file, choose **Preview import**, review added/changed IDs,
  then **Confirm import**. Stale versions, same-version different content,
  missing IDs, dependency cycles and scope changes to locally approved, queued or
  completed features are refused. A verified pre-import manager.json backup
  is created before persisting a change. Imported status is descriptive,
  not a local approval or installed-version assertion.
- **Export JSON** returns the full current roadmap snapshot; **Export Features.txt**
  renders the same current data. Send these to ChatGPT when coordinating
  planning. Do not send learner databases or private settings/backup directories.
  Local approvals stay local until you copy and submit the scoped handover.
- Future approved releases must declare each new installed version, scope SHA-256,
  approval source and report in the shipped `manager/installed.json`.
  Once F10 successfully deploys a release, restart the manager. It reconciles
  from that source manifest; an imported roadmap alone never confers installation.
  Version declarations are not sender signatures; use trusted approved bundles.
- **Project Updater** shows the sibling script's declared version and most recent
  recorded F10 transaction summary (which may lag the authoritative journals).
  **Copy updater handoff** supplies exact folder locations and steps. Close both
  apps and execute the independent F10 updater for any code mutation or rollback.
  There is no in-browser code execution, auto-install or live ChatGPT connection.
- F01 settings: course port (change while stopped), optionally open the course
  browser after start, and default-on backup before managed restart. Saved
  settings affect the next relevant operation; no unnecessary restart.

### F08 — Application appearance (Original and Purple)

After applying the update, open the Feature Manager, select **F08 — APPLICATION
THEME & COLOUR PALETTE**, choose **Original** or **Purple** under Application
appearance, then **Apply theme** and confirm. Original is the upgrade default.
The manager changes its colours immediately and open course pages read the same
saved preference through a small local read-only request every two seconds (and
on focus/visibility change). Background tab throttling can delay the request.
No course process restart, route reset or learner database write is needed.
A direct launch with Start-Windows.bat reads the same preference from
data/manager.json, without requiring the manager to be running. A custom --db
path reads the manager.json beside that database instead.

Only the confirmed manager action may write the choice. The installed F08
manifest and completed workflow are checked; a missing/uninstalled/corrupt
preference fails closed to Original, and invalid choices are rejected.
F08 activation reflects Purple selected; Original means the installed feature
is inactive. F01 activation, settings, approvals and learning progress are
independent. F11 registry snapshots retain the theme selection in sync.features,
with verified pre-migration backup of existing manager.json when needed.
Rollback to v2.2 restores the original styling; F11 disables the unavailable
F08 integration, with the old registry record retained. Reapplying a later
compatible release defaults to Original unless a valid active choice survives.

Purple uses the five supplied colours in shared semantic tokens in
static/theme.css: pale lavender background, deep aubergine text/navigation,
royal purple actions, mid-purple non-text accents, light lavender selected
surfaces. Existing neutral surfaces, electrical drawing colours and semantic
grading/status colours are preserved. Original retains its teal palette and
layout with small contrast-only corrections to focus/control outlines and
low-contrast labels. Purple is a light theme, not a dark-mode or colour editor.
The colour checks use actual CSS root tokens and semantic text/control pairs;
they are not a rendered accessibility audit.

### F12 — Batch feature approval and development queue

Use **Development queue** above the roadmap:

1. Save any individual planning notes before selecting proposals. Check only
   the desired features; the initial selection order is click order. Move
   selected proposals earlier/later to review a dependency-compatible order.
2. Select **Review selected proposals**. Read the full exact scope, exclusions,
   acceptance, SHA-256, saved note, dependencies, estimated resources and order
   of each item. Combined estimates are initial ranges, not ChatGPT plan usage;
   unknown estimates are marked rather than invented.
3. Select **Approve N selected features**, then explicitly confirm the listed
   IDs. The whole batch writes atomically with a verified pre-change registry
   backup; each feature gets its own approval ID/snapshot and batch reference.
   A queued approval is not installation, activation or an active build.
4. Use **Move ... up/down** to reorder the persistent queue (dependencies must
   stay before dependents), or **Withdraw ...** to remove only that approval.
   Other snapshots remain unchanged; a missing prerequisite blocks the
   dependent until installed. Change a locked scope or clarification only
   after withdrawing and reviewing/approving it again.
5. When no other feature is approved/in progress and the head's dependencies
   are actually installed, choose **Prepare next build** and confirm. Only
   this item becomes the sole active APPROVED record. Open its roadmap entry,
   copy its individual **Copy approved build request** and submit manually
   to ChatGPT. Record build start and verified outcome yourself. No queued
   successor begins automatically. A partial/blocked result requires a
   fresh explicit approval before more work on that feature.
6. **Copy batch summary** is a planning-only record of the queue IDs, exact
   hashes, approval references, order and resource estimates. It explicitly
   does not request implementation of the whole batch. Only the individually
   promoted request may authorise the specific next build. Use F10 to
   preview and deploy every approved release separately.

F12 stores an ordered queue and archived approval snapshots under the
backward-compatible top-level `queue` key of `data/manager.json`.
Queue history shows the latest ten archived records; all are retained in the
local registry and backups. Queue mutations back up the registry first. F11
metadata import cannot grant approvals or install code. It rejects changes to
queued scopes until withdrawal. A trusted installed manifest matching the
locked approval reconciles actual installation; metadata alone cannot do so.
If F12 is rolled back, v2.3 retains the queue bytes but cannot display or
enforce the queue. Do not edit/approve queued features in that older version.
If you do, F12 holds conflicting scope/notes/status on reinstall until you
review and explicitly withdraw/reapprove; it never silently promotes them.
Use a new, reviewed update ID to reapply after rollback (F10 refuses previously
committed IDs). Learner progress remains separate.

### Safety and persistence

The manager binds only to loopback; a session token and same-origin/Host checks
protect local browser mutations. It is for a trusted local user, not an
internet-facing admin service. Never expose or port-forward it.

It owns the one child it launches, checks a per-launch health marker, and uses
a private stdin pipe for graceful shutdown. Ctrl+C on the manager stops its own
course. If a normal stop times out, only that child handle is terminated as a
fallback; it never searches for or signals foreign PIDs. An OS-held data-folder
lock prevents concurrent manager instances from writing the same configuration.
The process log is at `data/manager-course.log`.

`data/manager.json` holds status, settings, approval snapshots and history,
persisted atomically. It is separate from the learner's existing progress DB.
An invalid state file fails startup rather than being silently overwritten.
Do not hand-edit statuses or the installed manifest to bypass approvals.

The backup action uses SQLite's online backup API (safe even while the course
is running) and checks database integrity. A timestamped `data/backups/` folder
contains `progress.sqlite3` if it exists, `manager.json`, `Features.txt`,
`features.json`, and
`backup.json` with SHA-256 checksums. No empty learner DB is created just because
you request a backup. Backups are retained locally and are not uploaded or
deleted automatically. To restore, stop both the course and manager, save a
separate copy of current data, and copy the wanted database/state files into
`data/`; only restore manager state for a compatible installed feature manifest.
The archived Features.txt and features.json are for historical reference, not an
instruction to downgrade newer source. Imported registry metadata is persisted
inside manager.json, with backups in `data/backups/registry-*/`. Restore an exact
pre-import snapshot only while both apps are closed, after preserving the current
state and checking compatibility; do not overwrite progress.

F11 deliberately keeps the original schema-1 top-level F01–F07 state fields.
Extra feature records and roadmap metadata live under the reserved `sync` key.
The v2.1 manager ignores/preserves that key when rolled back through F10; its
seven-ID view is expected until a compatible F11 release is installed again.
If active approvals conflict after using the older manager, resolve them in
that version or explicitly recover the appropriate verified backup; no silent
scope overwrite or automatic rollback of learner data occurs. F10 will not
reuse a previously committed update ID; request a fresh compatible release if
reinstalling after rollback. Unsaved answers are not part of SQLite progress.

The manager never changes tracked source files when importing a roadmap;
thus adding a future proposal does not break F10's source fingerprint. For
future maintenance, increment the roadmap revision for each changed snapshot,
then render the text file using `python -m manager.roadmap manager/features.json
--render /path/to/new/Features.txt`. The output path must not already exist.
The next approved code release should carry this newer snapshot and the
corresponding generated text, retaining stable IDs and exact approved scopes.

### Verification

Run the standard-library Python suite from the extracted project directory:
```shell
python -m unittest discover -s tests -v
```
If Node.js is available:
```shell
node tests/test_circuits.js
node --check manager/assets/manager.js
```
Optional UI-controller integration check (Node 18+; not a browser renderer):
```shell
# Linux/macOS:
PYTHONPATH=. python tests/check_manager_ui.py
# Windows PowerShell:
$env:PYTHONPATH = "."
python tests/check_manager_ui.py
```
For a full Chromium visual/interaction smoke test, if Playwright and a working
Chromium executable are already available:
```shell
python tests/check_manager_browser.py --chromium "/path/to/chromium"
```
Set PYTHONPATH as above. These optional QA tools are not runtime dependencies.

The release is checked with real loopback HTTP calls, child process lifecycle,
SQLite snapshots, upgrade/rollback and JS UI controllers in a DOM contract
harness, plus semantic colour-contrast calculation and live theme observer.
The optional Chromium test includes file-picker import/export, live theme
change and responsive layout, but the available launcher lacks its Chromium
binary. Native Windows and real browser rendering remain unverified.
Test-only approvals and metadata use isolated project copies.

Optional full upgrade/rollback test with the original v2.1 and F10 archives
and the delivered F11 update bundle:
```shell
python tests/check_f11_upgrade.py /path/to/v2.1.zip /path/to/updater.zip /path/to/F11-update.zip
```


F08 full deployment and authentic legacy migration acceptance check:
```shell
python tests/check_f08_upgrade.py /path/to/v2.1.zip /path/to/v2.2.zip /path/to/updater.zip /path/to/F08-update.zip /path/to/v2.3.zip
node tests/test_theme_client.js
```

F12 authentic v2.3 migration, F10 rollback and reapplication verification:
```shell
python tests/check_f12_upgrade.py /path/to/v2.3.zip /path/to/updater.zip /path/to/F12-update.zip /path/to/v2.4.zip
```
The disposable reapplication test creates a fresh reviewed F10 bundle ID,
verifies identical source fingerprints and exercises a stale clarification
edited in the older release. It does not install any subsequent feature.

### F09 — Mathematical equation typesetting

The course renders explicit TeX notation as native MathML in a modern browser.
All notation and math fonts are local. Feature Manager → F09 → Use plain-text
equations / Enable equation typesetting switches the preference live (within
about two seconds) without resetting the current exercise or restarting the
course. Direct launches read the same preference. If the browser lacks native
MathML or the bundled font cannot load, original text remains visible. Wide
expressions scroll within their container; an overflowing region can receive
keyboard focus. Both existing themes inherit their own text and focus colours.

Only visible curriculum notation is sent with the public course; a worked
solution's notation is sent with that solution after its existing reveal gate.
The original lesson files, netlists, IDs, answers and evaluation logic are
untouched. No learner-provided TeX is interpreted. For development provenance,
offline authoring, licences and tests see `docs/F09.md`.


### F13 — Purple dark themes & appearance selector

Open Feature Manager → **Application appearance** near the top of the page.
Choose Original, Purple Light, Midnight Amethyst, Royal Aubergine, Indigo
Dusk, Plum Noir, Smoky Lavender or Electric Violet. Review the compact
preview and five named swatches, then select **Apply theme** and confirm.
The preview does not change either interface until you apply. Open course
pages follow within about two seconds; no restart, no change to answers,
notes or virtual lab controls. No extra approvals are needed to change
between installed themes; approval controls concern feature development only.

Original/Purple Light continue to use F08's existing preference. The dark
choice is separate, and the last F08 choice is the compatible fallback
on older source. F13 does not change existing appearance on upgrade.
Rollback using F10 preserves the saved dark choice while the older release
uses the previous F08 appearance; a separately reviewed reapply restores
that saved dark choice. If you change F08 while rolled back, that is the
new fallback; explicitly select a light theme in F13 to stop using dark.
No learner data is included in the release. Read docs/F13.md for tests,
contrast checks and visual-test limitations.
