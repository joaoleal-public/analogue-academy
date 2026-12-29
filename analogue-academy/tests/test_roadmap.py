import copy
import hashlib
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from manager import roadmap, updater_bridge
from manager.registry import Registry, read_json, write_json_atomic
from manager.server import make_server

ROOT = Path(__file__).resolve().parents[1]


def proposal(fid="F99", status="AWAITING APPROVAL", dep="F01"):
    return {"id": fid, "title": "Test-only proposal", "status": status,
            "activation": "not installed", "body": "Estimate: 1–2k tokens; 5–10 min.\n"
            "Scope:\n- Test-only metadata.\nAcceptance: explicit approval.\nDependencies: " + dep + "."}


class RoadmapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        self.r = Registry(ROOT, self.data)

    def tearDown(self):
        self.temp.cleanup()

    def draft(self, *features):
        doc = copy.deepcopy(self.r.roadmap)
        doc["revision"] += 1
        doc["features"].extend(features)
        return doc

    def change(self, feature, action, **kw):
        return self.r.change({"feature": feature, "action": action, "revision": self.r.state["revision"],
                              "confirm": True, **kw})

    def preview(self, doc):
        return self.r.preview_import(doc, self.r.state["revision"])

    def import_doc(self, doc, **kw):
        v = self.preview(doc)
        payload = {"document": doc, "revision": v["local_revision"], "digest": v["digest"], "confirm": True}
        payload.update(kw)
        return self.r.import_roadmap(payload)

    def test_seed_status_separation(self):
        s = {f["id"]: f for f in self.r.snapshot()["features"]}
        self.assertEqual(len(s), 15)
        self.assertEqual(s["F08"]["development_status"], "COMPLETE")
        self.assertEqual(s["F09"]["status"], "COMPLETE")
        self.assertEqual(s["F10"]["development_status"], "COMPLETE")
        self.assertFalse(s["F10"]["installed"])
        self.assertFalse(s["F10"]["enabled"])
        self.assertTrue(s["F11"]["installed"])
        self.assertTrue(s["F11"]["enabled"])
        self.assertFalse(s["F11"]["managed_activation"])
        for f in ["F02","F03","F04","F05","F06","F07"]:
            self.assertFalse(s[f]["installed"])
            self.assertFalse(s[f]["enabled"])
            self.assertIsNone(s[f]["approval"])

    def test_render_roundtrip_and_shipped_scope(self):
        doc = self.r.roadmap
        self.assertEqual(roadmap.from_text(roadmap.render(doc), doc["revision"]), doc)
        self.assertEqual(roadmap.decode(roadmap.encoded(doc)), doc)
        self.assertEqual(roadmap.digest(roadmap.decode(roadmap.encoded(doc))), roadmap.digest(doc))
        self.assertEqual(self.r.install_records["F11"]["scope_hash"], self.r.catalog["F11"]["scope_hash"])

    def test_import_only_metadata_and_preserves_local_approval(self):
        self.change("F02", "planning", note="Keep my notes.")
        self.change("F02", "approve", scope_hash=self.r.catalog["F02"]["scope_hash"])
        prior = copy.deepcopy(self.r.feature("F02"))
        doc = self.draft(proposal(status="COMPLETE"))
        previous = self.r.path.read_bytes()
        v = self.preview(doc)
        self.assertEqual(v["added"], ["F99"])
        self.assertEqual(self.r.path.read_bytes(), previous)
        self.import_doc(doc)
        self.assertEqual(self.r.feature("F02"), prior)
        self.assertEqual(self.r.feature("F99")["status"], "PLANNED")
        self.assertIsNone(self.r.feature("F99")["approval"])
        self.assertFalse(self.r.feature("F99")["enabled"])
        self.assertNotIn("F99", self.r.installed)
        backups = list((self.data/"backups").glob("registry-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0]/"manager.json").read_bytes(), previous)
        self.assertEqual(read_json(backups[0]/"backup.json")["files"]["manager.json"], hashlib.sha256(previous).hexdigest())
        self.r = Registry(ROOT, self.data)
        self.assertEqual(self.r.roadmap, doc)
        self.assertEqual(self.r.feature("F02"), prior)
        self.assertIn("scope SHA-256:", self.r.handover("F02"))

    def test_new_id_approval_requires_confirmation_and_dependency(self):
        doc = self.draft(proposal(dep="F02"))
        self.import_doc(doc)
        with self.assertRaises(ValueError):
            self.change("F99", "approve", scope_hash=self.r.catalog["F99"]["scope_hash"])
        self.assertIsNone(self.r.feature("F99")["approval"])
        with self.assertRaises(ValueError):
            self.change("F99", "activate", enabled=True)

    def test_unapproved_new_id_can_be_approved_and_exported(self):
        self.import_doc(self.draft(proposal()))
        self.change("F99", "approve", scope_hash=self.r.catalog["F99"]["scope_hash"])
        self.assertIn("I approve F99", self.r.handover("F99"))
        self.assertIn(f"Roadmap revision: {self.r.roadmap['revision']}", self.r.handover("F99"))
        with self.assertRaises(ValueError):
            self.change("F09", "approve", scope_hash=self.r.catalog["F09"]["scope_hash"])

    def test_scope_and_completed_locks(self):
        self.change("F02", "approve", scope_hash=self.r.catalog["F02"]["scope_hash"])
        for fid in ("F02", "F01", "F11"):
            doc = self.draft()
            next(f for f in doc["features"] if f["id"] == fid)["body"] += "\nChanged scope."
            before = self.r.path.read_bytes()
            with self.assertRaises(ValueError):
                self.preview(doc)
            self.assertEqual(self.r.path.read_bytes(), before)

    def test_revision_and_digest_binding(self):
        doc = self.draft(proposal())
        before = self.r.path.read_bytes()
        with self.assertRaises(ValueError):
            self.import_doc(doc, digest="different")
        with self.assertRaises(ValueError):
            self.import_doc(doc, confirm=False)
        self.assertEqual(self.r.path.read_bytes(), before)
        v = self.preview(doc)
        self.change("F01", "activate", enabled=False)
        with self.assertRaises(ValueError):
            self.r.import_roadmap({"document": doc, "revision": v["local_revision"],
                                   "digest": v["digest"], "confirm": True})
        self.import_doc(doc)
        before = self.r.path.read_bytes()
        self.assertIn("nothing written", self.import_doc(doc))
        self.assertEqual(self.r.path.read_bytes(), before)
        stale = copy.deepcopy(doc); stale["revision"] -= 1
        with self.assertRaises(ValueError): self.preview(stale)
        conflict = copy.deepcopy(doc); conflict["appendix"] += "\nDifferent"
        with self.assertRaises(ValueError): self.preview(conflict)

    def test_invalid_duplicate_unknown_cycle_removal(self):
        cases = [self.draft(proposal("F02")), self.draft(proposal(dep="F99")),
                 self.draft(proposal("F99", dep="F98"), proposal("F98", dep="F99"))]
        removed = self.draft(); removed["features"] = [f for f in removed["features"] if f["id"] != "F08"]
        cases.append(removed)
        bad = self.draft(proposal()); bad["features"][-1]["enabled"] = True; cases.append(bad)
        before = self.r.path.read_bytes()
        for candidate in cases:
            with self.subTest(candidate=candidate["features"][-1]["id"]):
                with self.assertRaises(ValueError): self.preview(candidate)
        self.assertEqual(self.r.path.read_bytes(), before)
        with self.assertRaises(ValueError): roadmap.decode('{"schema":1,"schema":1}')
        with self.assertRaises(ValueError): roadmap.decode(" " * (roadmap.LIMIT + 1))

    def test_backup_failure_and_atomic_commit_failure(self):
        doc = self.draft(proposal())
        v = self.preview(doc); before = self.r.path.read_bytes()
        payload = {"document": doc, "digest": v["digest"], "revision": v["local_revision"], "confirm": True}
        with patch.object(self.r, "registry_backup", side_effect=OSError("backup failed")):
            with self.assertRaises(OSError): self.r.import_roadmap(payload)
        self.assertEqual(self.r.path.read_bytes(), before)
        original = write_json_atomic
        def fail_only_state(path, value):
            if path == self.r.path: raise OSError("write failed")
            return original(path, value)
        with patch("manager.registry.write_json_atomic", side_effect=fail_only_state):
            with self.assertRaises(OSError): self.r.import_roadmap(payload)
        self.assertEqual(self.r.path.read_bytes(), before)
        self.assertNotIn("F99", self.r.catalog)
        self.assertEqual(self.r.roadmap["revision"], roadmap.read(ROOT/"manager/features.json")["revision"])

    def test_legacy_disk_layout_and_migration_backup(self):
        # Simulate the legacy data shape exactly (seven entries, no sync key).
        old = read_json(self.r.path)
        old.pop("sync")
        old["features"]["F01"]["enabled"] = False
        old["features"]["F01"]["settings"]["course_port"] = 18877
        old["features"]["F02"]["planning_note"] = "Existing user note"
        write_json_atomic(self.r.path, old)
        original = self.r.path.read_bytes()
        self.r = Registry(ROOT, self.data)
        self.assertFalse(self.r.feature("F01")["enabled"])
        self.assertEqual(self.r.feature("F01")["settings"]["course_port"], 18877)
        self.assertEqual(self.r.feature("F02")["planning_note"], "Existing user note")
        disk = read_json(self.r.path)
        self.assertEqual(set(disk["features"]), roadmap.LEGACY_IDS)
        self.assertEqual(set(disk["sync"]["features"]), {"F08","F09","F10","F11","F12","F13","F14","F15"})
        backup = next((self.data/"backups").glob("registry-*"))
        self.assertEqual((backup/"manager.json").read_bytes(), original)
        prior = self.r.path.read_bytes()
        self.r = Registry(ROOT, self.data)
        self.assertEqual(self.r.path.read_bytes(), prior)

    def test_future_release_reconciliation_and_removed_manifest(self):
        # No feature code is implemented; disposable metadata simulates a later release.
        local = self.data/"test-project"
        (local/"manager").mkdir(parents=True)
        for name in ("features.json","installed.json"):
            (local/"manager"/name).write_bytes((ROOT/"manager"/name).read_bytes())
        work = self.data/"local-data"
        r = Registry(local, work)
        doc = copy.deepcopy(r.roadmap); doc["revision"] += 1
        doc["features"].append(proposal())
        v = r.preview_import(doc, r.state["revision"])
        r.import_roadmap({"document":doc,"confirm":True,"digest":v["digest"],"revision":v["local_revision"]})
        r.change({"feature":"F99","action":"approve","confirm":True,"revision":r.state["revision"],
                  "scope_hash":r.catalog["F99"]["scope_hash"]})
        prior_approval = copy.deepcopy(r.feature("F99")["approval"])
        doc["revision"] += 1; doc["features"][-1]["status"] = "COMPLETE"
        doc["features"][-1]["activation"] = "delivered test release"
        (local/"manager"/"features.json").write_text(roadmap.encoded(doc), encoding="utf-8", newline="\n")
        manifest = read_json(local/"manager"/"installed.json")
        manifest["features"]["F99"] = {"version":"1.0.0","installed":True,
            "scope_hash":r.catalog["F99"]["scope_hash"],"approval_source":"Test fixture only","report":"Testing metadata reconciliation"}
        write_json_atomic(local/"manager"/"installed.json",manifest)
        r = Registry(local, work)
        self.assertEqual(r.feature("F99")["approval"],prior_approval)
        self.assertEqual(r.feature("F99")["status"],"COMPLETE")
        self.assertEqual(r.installed["F99"],"1.0.0")
        self.assertFalse(r.feature("F99")["enabled"])
        r.change({"feature":"F99","action":"activate","enabled":True,"confirm":True,"revision":r.state["revision"]})
        del manifest["features"]["F99"]
        write_json_atomic(local/"manager"/"installed.json",manifest)
        r = Registry(local, work)
        self.assertNotIn("F99",r.installed)
        self.assertFalse(r.feature("F99")["enabled"])
        self.assertEqual(r.feature("F99")["status"],"COMPLETE")

    def test_updater_read_only_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/"analogue-academy"; root.mkdir()
            u = root.parent/"updater"; u.mkdir()
            script = u/"project_update.py"
            script.write_bytes(b'VERSION = "1.1.0"\nraise Exception("never execute")\n')
            h = root.parent/"analogue-academy.update-history"; h.mkdir()
            record = {"transaction_id":"test", "update_id":"test", "feature_id":"F11",
                      "status":"COMMITTED", "direction":"apply","date":"test UTC"}
            summary = h/"history.json"
            summary.write_text(json.dumps({"schema":1,"transactions":[record]}))
            before = summary.read_bytes()
            observed = updater_bridge.overview(root)
            self.assertEqual(observed["version"], "1.1.0")
            # Windows CRLF is a valid line ending; still require an exact
            # version declaration, and do not execute the script.
            script.write_bytes(b'VERSION = "1.1.0"\r\nraise Exception("never execute")\r\n')
            self.assertEqual(updater_bridge.overview(root)["version"], "1.1.0")
            script.write_bytes(b'VERSION = "1.1.0" invalid\r\n')
            self.assertIsNone(updater_bridge.overview(root)["version"])
            self.assertEqual(observed["transactions"], [record])
            self.assertIn("close the Feature Manager", observed["handoff"])
            self.assertEqual(summary.read_bytes(), before)
            summary.write_text("invalid")
            self.assertEqual(updater_bridge.overview(root)["transactions"], [])


class SyncHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.s = make_server(0, ROOT, self.temp.name)
        self.thread = threading.Thread(target=self.s.serve_forever, daemon=True);self.thread.start()
        self.base = f"http://127.0.0.1:{self.s.server_port}"
        self.token = self.s.manager.token
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.s.shutdown();self.s.server_close();self.thread.join(3);self.temp.cleanup()

    def req(self, path, body=None, token=None, raw=False):
        req=urllib.request.Request(self.base+path, data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type":"application/json","X-Manager-Token":self.token if token is None else token})
        try:
            with self.opener.open(req, timeout=5) as response:
                return response.status, response.read() if raw else json.load(response)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_export_preview_import_through_http(self):
        code, doc = self.req("/api/roadmap.json"); self.assertEqual(code,200)
        code, reg = self.req("/api/Features.txt", raw=True); self.assertEqual(code,200)
        self.assertEqual(reg.decode(), roadmap.render(doc))
        doc["revision"]+=1;doc["features"].append(proposal())
        state=self.req("/api/state")[1]
        body={"document":roadmap.encoded(doc),"revision":state["revision"]}
        self.assertEqual(self.req("/api/roadmap/preview",body,token="bad")[0],403)
        code,v=self.req("/api/roadmap/preview",body);self.assertEqual(code,200)
        self.assertEqual(v["added"],["F99"])
        self.assertEqual(self.req("/api/roadmap/import",{**body,"digest":v["digest"],"confirm":False})[0],400)
        code,result=self.req("/api/roadmap/import",{**body,"digest":v["digest"],"confirm":True})
        self.assertEqual(code,200,result)
        feature=next(f for f in result["state"]["features"] if f["id"]=="F99")
        self.assertIsNone(feature["approval"]);self.assertFalse(feature["installed"])
        self.assertEqual(self.req("/api/roadmap.json")[1],doc)

    def test_raw_duplicate_and_large_document_refused(self):
        rev=self.req("/api/state")[1]["revision"]
        for document in ['{"schema":1,"schema":1}', " "* (roadmap.LIMIT+1)]:
            self.assertEqual(self.req("/api/roadmap/preview",{"document":document,"revision":rev})[0],400)
        self.assertEqual(self.req("/api/state")[1]["revision"],rev)


if __name__ == "__main__":
    unittest.main()
