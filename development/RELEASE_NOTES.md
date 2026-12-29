# v2.7-F14-rc1 — candidate only
Anonymised public repository, reviewed scope and F14 validation tooling. Public delta applies to the clean v2.6-F13 public baseline; existing private installations require the separate F10 bridge validated locally. No curriculum or assessment changes; F15 unapproved. CI execution and publication require owner review. No paid services.

Windows run 1 exposed platform-default fixture encoding and CRLF version detection. This candidate corrects UTF-8 handling and recognises the exact version declaration with LF or CRLF, with regression assertions. No release published; Windows rerun required.

Windows run 3 passed all 69 course tests after the first fix. Three isolated updater tests then failed temporary-directory cleanup because SQLite transaction contexts did not close the connections. Close those test handles explicitly and assert that they are closed; production updater and app source are unchanged by this follow-up. Hosted retry pending.
