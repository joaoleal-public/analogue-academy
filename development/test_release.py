import os
import unittest
from pathlib import Path
from unittest.mock import patch
import release
class ReleaseGateTests(unittest.TestCase):
    def setUp(self):
        self.plan={"repository":"joaoleal-public/analogue-academy","target_release":"v2.7-F14-rc1","release_notes_sha256":"a"*64}
        self.ctx=dict(commit="b"*40,event="workflow_dispatch",ref="refs/heads/main",repository=self.plan["repository"],
                      owner="joaoleal-public",actor="joaoleal-public",triggering_actor="joaoleal-public",
                      ci_enabled="true",release_enabled="true",confirmation="PUBLISH v2.7-F14-rc1 "+"b"*40,
                      notes_sha256="a"*64,run_id="12",attempt="1")
    def gate(self,changes=None,missing=False,os_mismatch=False):
        c=dict(self.ctx,**(changes or {}))
        with patch.object(release,"reviewed",return_value=(self.plan,{})), patch.object(release,"verify_candidate",
             side_effect=[{"target_fingerprint":"x"},{"target_fingerprint":"y" if os_mismatch else "x"}] if not missing else ValueError("failed test")) as verify:
            release.publish_gate(c,Path("linux"),Path("windows"))
            self.assertEqual(verify.call_count,2)
    def test_owner_confirmed_both_validated(self): self.gate()
    def test_denies_non_dispatch_and_unreviewed(self):
        for k,v in (("event","pull_request"),("event","push"),("ref","refs/heads/feature/F15"),("actor","other"),("triggering_actor","other"),
                    ("confirmation","yes"),("notes_sha256","wrong"),("ci_enabled",""),("release_enabled",""),("run_id",""),
                    ("repository","other/public")):
            with self.subTest(k=k),self.assertRaises(ValueError): self.gate({k:v})
    def test_denies_failed_or_mismatched_evidence(self):
        with self.assertRaises(ValueError): self.gate(missing=True)
        with self.assertRaises(ValueError): self.gate(os_mismatch=True)
    def test_unsafe_inventory(self):
        for path in ["analogue-academy/data/manager.json","analogue-academy/content/private.sqlite3","development/secret.key",
                     "analogue-academy/docs/.env","../secret","unreviewed/file.py","updater/private.py","analogue-academy/backup.zip"]:
            with self.subTest(path=path),self.assertRaises((ValueError,release.f10.UpdateError)): release.source_name(path)
    def test_known_paths(self):
        for path in ["analogue-academy/content/manifest.json","analogue-academy/docs/F14.md","updater/project_update.py",
                     ".github/workflows/ci.yml","development/release.py","features.json"]: release.source_name(path)
if __name__=="__main__": unittest.main()
