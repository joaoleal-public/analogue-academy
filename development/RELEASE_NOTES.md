# Analogue Academy v2.7-F14-rc1 — reviewed prerelease candidate

F14 adds privacy-safe GitHub source control, continuous integration and owner-reviewed release packaging. This is an infrastructure prerelease, not a curriculum update. F15 (integrated online update manager) remains unapproved and is not included.

## What changed

- Public source baseline and documentation were anonymised; local learner data, private backup files and approval history stay outside the repository and release packages.
- Linux and Windows validation check the approved feature scope, Python and JavaScript/HTTP regressions, managed source inventory, F10 backup/apply/rollback, and exact package checksums.
- Versioned full-install and F10 incremental packages are generated from the exact reviewed source. Release assets include validation evidence, manifests, notes and SHA-256 checksums.
- Windows-specific corrections addressed UTF-8 test fixture encoding and CRLF version detection, closed SQLite connections in regression-test fixtures, and standardised the checksum list to exact filename order and UTF-8/LF bytes. Integrity and approval checks remain enforced.
- The course content, stable lesson/exercise IDs, grading, offline learning workflow and production F10 updater remain unchanged by the final CI corrections.

## Compatibility and installation

- Full-install package: a separate clean installation of the public v2.7-F14 candidate.
- Incremental package: only for the exact clean v2.6-F13 public baseline with source fingerprint `9fe9501e2080c2482ccdf6aa5c73410324414321d8f115013b45e48333664623`. It is not suitable for an original private installation.
- Target application source fingerprint: `a7050c94d449bdb7782c681ac77ea9a8eb3af6df679135f479421462dad7777c`.
- Existing private installations must use their separately validated private F10 migration path (not the public incremental bundle). Retain backups and progress; preview the exact source match, close the course and manager, then explicitly confirm F10 apply. Do not copy a public anonymised roadmap over a private approval registry.
- Local installation and feature activation remain separate from development and release status. No automatic check, download, update or learner-data upload is introduced.

## Validation evidence and limitations

[Hosted validation run #5](https://github.com/joaoleal-public/analogue-academy/actions/runs/52459558889) completed successfully on both Ubuntu 24.04 and Windows Server 2022 on commit `b06576b900284052ca19aac248b550ad24d951ca`. Both jobs uploaded verified candidate artifacts with the same target source fingerprint shown above. The owner merged that source into main at `228fb74313be0edc81ff2c9950ca45b27d892200`; GitHub comparison reported zero file differences.

| Check | Linux | Windows |
| --- | --- | --- |
| Python course tests | 69 passed | 69 passed |
| F10 updater tests | 41 passed | 38 passed, 3 platform-specific skips |
| F14 gate tests | 7 passed | 7 passed |
| JS/HTTP suites | 5 passed | 5 passed |
| F10 apply/backup/conflict refusal/rollback | Passed | Passed |
| Candidate inventory, checksums and fingerprint | Passed | Passed |
| Rendered desktop/mobile browser smoke | Not run | Not run |

Local validation also checked mixed-case Windows/POSIX path ordering and rejection of altered checksums and archives. Actual rendered desktop/mobile checks were attempted during prerelease preparation but the local Chromium executable was unavailable; the launch attempt failed before page rendering. No claim of visual browser verification is made. Hosted browser smoke was not enabled. The hosted logs warned about older Node.js action runtimes; pinned actions executed successfully, with maintenance review deferred rather than silently changing dependencies.

Run #5 used approximately 25 seconds of Linux and 98 seconds of Windows job wall time (around 2.05 raw runner-minutes combined, not a billable-duration measurement), and around 1 MB of one-day candidate artifacts. No additional paid services are required or authorised; use only the agreed standard public runners and retention settings. Actual account billing is not inferred from job durations.

## Release boundary

This notes-only preparation does not change application or updater source, approval scope, or the target fingerprint. The historical CI evidence above is for the previously validated source; the release workflow must rerun the same-attempt Linux and Windows validation for the exact final main commit. The resulting validation reports and manifest are authoritative for that final commit.

Publication requires separate, explicit owner approval of the exact final main commit and this notes file's SHA-256, with the owner-controlled release gate enabled. A green CI run or merge alone does not authorise publishing. No learner installation takes place automatically.
