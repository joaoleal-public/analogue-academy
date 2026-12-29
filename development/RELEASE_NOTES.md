# Analogue Academy v2.7-F14-rc2 — F14 registration correction

RC1 was published with a missing F14 installation record and no bundled F14/F15 catalogue entries. RC2 corrects this omission without implementing F15. F14 is non-toggleable infrastructure; its installation is reconciled from the approved-scope manifest, not from planning status. The existing F14 and F10 dependency requirements, explicit feature approval and one-active-build queue guards remain intact. F15 stays uninstalled and unapproved.

## Installation

This incremental update is only for the exact published RC1 application source fingerprint `a7050c94d449bdb7782c681ac77ea9a8eb3af6df679135f479421462dad7777c`, reviewed main commit `0e14992cdacb857059a711b3c6145e21d04925ee`. No rollback or original private bridge is needed for an already migrated RC1 installation. Close the course and manager, preview the trusted update in F10, and explicitly confirm apply. Restart the manager; it backs up the old registry and reconciles F14. Do not copy the public projection over a private roadmap or force conflicts. If using an older imported private roadmap without the matching approved F14 scope, first import the current approved private roadmap on RC1. A separate clean full application archive is also supplied.

The course files, IDs, grading, progress database, prior approvals, settings, queue and F10 updater implementation are unchanged. Registry reconciliation deliberately appends a local installed F14 record and log (it is not a byte-identical manager.json migration). Source rollback removes current F14 installation evidence and blocks F15 again without deleting historical approvals. No network checking, download, automatic approval or application is added.

## Validation and release

Local Linux regression and exact-baseline F10 roundtrip validation are prerequisites. Hosted Linux and Windows validation and an owner-reviewed exact-commit/notes publication gate are required before release. See the accompanying candidate validation reports for actual test results and limitations. Rendered browser checks are conditional on environment availability. Standard public-hosted GitHub runners only; no paid services or additional API cost. No implication of a stable production release.
