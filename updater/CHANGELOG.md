# Project Updater release history

## 1.1.0 — 28 December 2026 (F10 CLI refinement)

- Purple-accented terminal dashboard with grouped navigation, explanatory
  action labels, workspace and latest transaction/recovery summary.
- Clearer previews and outcomes; grouped file changes, compact hash display
  with full hashes on request, summary history with full details on request.
- Terminal-width-aware layout, ANSI color capability detection, NO_COLOR and
  redirected plain-text fallback, safe display of file-supplied metadata.
- Original numeric choices, commands and exact confirmation requirements
  retained. Underlying validation, backup, journal, update and rollback
  engine unchanged. No new dependencies or course-side feature.
- All 30 original F10 tests and 11 new CLI tests passed in Linux, including
  real pseudo-terminal tests; native Windows display remains unverified.

## 1.0.0 — 28 December 2026 (F10)
- Initial standalone standard-library updater: incremental bundle generation,
  dry-run preview, explicit apply/rollback/recovery, base and payload SHA-256
  verification, source plus SQLite-safe backup, persistent transaction journal,
  history and changelog.
- Windows launcher, cross-platform menu/CLI, isolated regression suite.
- Course release v2.1-F01 unchanged. No F02–F09 implementation or catalogue
  migration. F10 utility history is kept separately from course-update history.

The changelog documenting the learner's *applied course updates* is created by
the updater at `<project-name>.update-history/CHANGELOG.md`.
