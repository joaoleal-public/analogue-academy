import hashlib
import os
import tempfile
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import patch
import release
class ReleaseGateTests(unittest.TestCase):
    def setUp(self):
        self.plan={"repository":"joaoleal-public/analogue-academy","target_release":"v2.7-F14-rc2","release_notes_sha256":"a"*64}
        self.ctx=dict(commit="b"*40,event="workflow_dispatch",ref="refs/heads/main",repository=self.plan["repository"],
                      owner="joaoleal-public",actor="joaoleal-public",triggering_actor="joaoleal-public",
                      ci_enabled="true",release_enabled="true",confirmation="PUBLISH v2.7-F14-rc2 "+"b"*40,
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
    def test_rc2_only_exact_published_ancestor_in_ci(self):
        plan={"base_tree":release.RC1_TREE,"base_fingerprint":release.RC1_SOURCE,"base_release":"v2.7-F14-rc1"}
        candidate="a"*40; mirror="c"*40
        rows=f"{candidate} {'d'*40}\n{mirror} {release.RC1_TREE}\n"
        with patch.object(release,"git",return_value=rows.encode()),patch.dict(os.environ,{"GITHUB_ACTIONS":"true"}):
            with self.assertRaises(ValueError): release.resolve_base(plan,candidate)
        with patch.object(release,"git",return_value=(rows+f"{release.RC1_COMMIT} {release.RC1_TREE}\n").encode()),patch.dict(os.environ,{"GITHUB_ACTIONS":"true"}):
            self.assertEqual(release.resolve_base(plan,candidate),release.RC1_COMMIT)
        with patch.object(release,"git",return_value=rows.encode()),patch.dict(os.environ,{"GITHUB_ACTIONS":"false"}):
            self.assertEqual(release.resolve_base(plan,candidate),mirror)
            with self.assertRaises(ValueError): release.resolve_base(dict(plan,base_fingerprint="0"*64),candidate)
    def test_unsafe_inventory(self):
        for path in ["analogue-academy/data/manager.json","analogue-academy/content/private.sqlite3","development/secret.key",
                     "analogue-academy/docs/.env","../secret","unreviewed/file.py","updater/private.py","analogue-academy/backup.zip"]:
            with self.subTest(path=path),self.assertRaises((ValueError,release.f10.UpdateError)): release.source_name(path)
    def test_checksum_list_cross_platform_order_and_bytes(self):
        names = ["RELEASE_NOTES.md", "release-manifest.json", "v2.7-F14-rc2-full.zip",
                 "v2.7-F14-rc2-update.zip", "validation.json"]
        hashes = {name: str(i+1)*64 for i, name in enumerate(names)}
        expected = "".join(f"{hashes[name]}  {name}\n" for name in names).encode("utf-8")
        # Reproduce the actual Windows mismatch even on a Linux test runner.
        self.assertNotEqual([p.name for p in sorted(map(PureWindowsPath, names))], names)
        for flavour in (PureWindowsPath, PurePosixPath):
            with self.subTest(flavour=flavour), patch.object(release, "digest", side_effect=lambda p: hashes[p.name]):
                self.assertEqual(release.checksum_list(map(flavour, reversed(names))), expected)
                self.assertNotIn(b"\r", release.checksum_list(map(flavour, names)))
    def test_checksum_list_real_file_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder/"release-manifest.json").write_bytes(b"manifest")
            (folder/"RELEASE_NOTES.md").write_bytes(b"notes")
            expected = (f"{hashlib.sha256(b'notes').hexdigest()}  RELEASE_NOTES.md\n"
                        f"{hashlib.sha256(b'manifest').hexdigest()}  release-manifest.json\n").encode("utf-8")
            self.assertEqual(release.checksum_list(folder.iterdir()), expected)
            (folder/"RELEASE_NOTES.md").write_bytes(b"tampered")
            self.assertNotEqual(release.checksum_list(folder.iterdir()), expected)
    def test_known_paths(self):
        for path in ["analogue-academy/content/manifest.json","analogue-academy/docs/F14.md","updater/project_update.py",
                     ".github/workflows/ci.yml","development/release.py","features.json"]: release.source_name(path)
if __name__=="__main__": unittest.main()
