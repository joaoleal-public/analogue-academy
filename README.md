# Analogue Academy
Local-first analogue electronics course and developer tools. Public privacy-safe source, **not a released installation**.

- `analogue-academy/` — run `python run.py` or the supplied launch scripts; Feature Manager via `python manage.py`.
- `updater/` — standalone F10 updater. Manual backup, preview, confirm, apply and rollback.
- `features.json` and `Features.txt` — public planning projection only. Never import into the existing private manager in place of its canonical registry.
- `development/` — exact public baseline validation, CI and release gate, anonymised historical synthetic test fixture.
- `Analogue_Academy_Master_Prompt.txt` — public developer guidelines; private learner profile is excluded.

Existing private v2.6-F13 installations need a separately validated F10 bridge to the public source; public deltas are not interchangeable. See `analogue-academy/docs/F14.md`. All course content is retained; no F15 work.

Run locally after checking out the exact reviewed candidate: `python development/release.py verify`, then `python development/release.py validate --out dist`. Use a clean tree, Python 3 and Node.js. CI runner time and stored artifacts are gated; no paid services. Workflows run only by manual dispatch, conditional on explicit `F14_CI_ENABLED=true`. No release without distinct owner approval, `F14_RELEASE_ENABLED=true`, exact main commit and notes SHA-256, passing Linux and Windows reports. No automatic deployment or learner data upload.
