"""F12 tests. All feature IDs/approvals here are disposable QA fixtures."""
import copy
import hashlib
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from academy.store import Store
from manager import build_queue, roadmap
from manager.registry import Registry, read_json, write_json_atomic
from manager.server import make_server

ROOT = Path(__file__).resolve().parents[1]


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "project"
        (self.root / "manager").mkdir(parents=True)
        for file in ("features.json", "installed.json"):
            shutil.copyfile(ROOT / "manager" / file, self.root / "manager" / file)
        self.r = Registry(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def change(self, feature, action, **kw):
        return self.r.change({"feature": feature, "action": action,
                              "revision": self.r.state["revision"], "confirm": True, **kw})

    def preview(self, *features):
        return self.r.queue_preview({"features": list(features), "revision": self.r.state["revision"]})

    def qchange(self, action, **kw):
        return self.r.queue_change({"action": action, "revision": self.r.state["revision"],
                                    "confirm": True, **kw})

    def approve(self, *features):
        p = self.preview(*features)
        self.qchange("approve", features=list(features), digest=p["digest"])
        return p

    def qitem(self, fid):
        return build_queue.item(self.r.state, fid)

    def order(self):
        return build_queue.ids(self.r.state)

    def prepare(self, fid):
        return self.qchange("prepare", feature=fid, approval_id=self.qitem(fid)["approval"]["id"])

    def withdraw(self, fid):
        return self.qchange("withdraw", feature=fid, approval_id=self.qitem(fid)["approval"]["id"])

    def reopen(self):
        self.r = Registry(self.root)

    def import_doc(self, d):
        p = self.r.preview_import(d, self.r.state["revision"])
        self.r.import_roadmap({"document": d, "revision": p["local_revision"], "confirm": True, "digest": p["digest"]})

    def install_fixture(self, fid):
        # Trusted manifest metadata ONLY; no subsequent implementation.
        d = copy.deepcopy(self.r.roadmap); d["revision"] += 1
        next(f for f in d["features"] if f["id"] == fid)["status"] = "COMPLETE"
        (self.root/"manager/features.json").write_text(roadmap.encoded(d), encoding="utf-8")
        p = self.root/"manager/installed.json"; m = read_json(p)
        m["features"][fid] = {"version": "0.0.1-test", "installed": True,
                             "scope_hash": self.r.catalog[fid]["scope_hash"],
                             "approval_source": "Disposable test manifest only", "report": "QA fixture only."}
        write_json_atomic(p, m)
        self.reopen()

    def test_preview_approval_atomic_and_independent_snapshots(self):
        self.change("F02", "planning", note="Scope clarification")
        before = self.r.path.read_bytes()
        p = self.preview("F02", "F03", "F05")
        self.assertEqual(self.r.path.read_bytes(), before)
        self.assertEqual(p["totals"], {"tokens_k": "21–42k tokens", "minutes": "45–95 min", "runtime_eur": "€0 runtime API cost"})
        self.assertEqual(p["items"][1]["waiting_for"], ["F02"])
        self.assertEqual(p["items"][0]["planning_note"], "Scope clarification")
        self.assertIn("Dependencies: F01", p["items"][2]["spec"])
        for kw in [{"confirm": False}, {"digest": "wrong"}, {"features": ["F05", "F02", "F03"]}, {"revision": -1}]:
            with self.assertRaises(ValueError):
                self.qchange("approve", **{"features": ["F02", "F03", "F05"], "digest": p["digest"], **kw})
            self.assertEqual(self.r.path.read_bytes(), before)
        self.qchange("approve", features=["F02","F03","F05"], digest=p["digest"])
        a = [self.qitem(f)["approval"] for f in self.order()]
        self.assertEqual(len({x["id"] for x in a}), 3)
        self.assertEqual(len({x["batch_id"] for x in a}), 1)
        self.assertEqual([x["scope_hash"] for x in a], [r["scope_hash"] for r in p["items"]])
        self.assertTrue(all(self.r.feature(f)["approval"] is None for f in self.order()))
        self.assertIsNone(build_queue.active(self.r.state))
        self.assertFalse(any(self.r.feature(f)["enabled"] or f in self.r.installed for f in self.order()))
        self.assertTrue(any(x.read_bytes() == before for x in self.r.data_dir.glob("backups/registry-*/manager.json")))
        saved = copy.deepcopy(self.r.state); self.reopen()
        self.assertEqual(self.r.state, saved)

    def test_invalid_duplicate_dependency_and_completed_proposals(self):
        original = self.r.path.read_bytes()
        for ids in [(), ("F02","F02"), ("F03","F02"), ("F03",), ("F07",), ("F01",), ("F12",), ("F10",), ("F999",)]:
            with self.subTest(ids=ids), self.assertRaises(ValueError): self.preview(*ids)
        self.assertEqual(self.r.path.read_bytes(), original)
        self.approve("F02","F03")
        for fid in ["F02","F03"]:
            with self.assertRaises(ValueError): self.preview(fid)
        self.assertEqual(self.order(), ["F02","F03"])

    def test_queue_lock_single_build_and_separate_handover(self):
        self.approve("F04","F05")
        for action in ("planning","propose","approve","defer","start_build","activate"):
            with self.assertRaises(ValueError): self.change("F04",action,scope_hash=self.r.catalog["F04"]["scope_hash"], enabled=True)
        with self.assertRaises(ValueError): self.r.handover("F04")
        with self.assertRaises(ValueError): self.change("F02","approve",scope_hash=self.r.catalog["F02"]["scope_hash"])
        with self.assertRaises(ValueError): self.prepare("F05")
        approval = copy.deepcopy(self.qitem("F04")["approval"])
        self.prepare("F04")
        self.assertEqual(self.r.feature("F04")["approval"], approval)
        self.assertEqual(self.r.feature("F04")["status"], "APPROVED")
        self.assertEqual(self.order(), ["F05"])
        self.assertEqual(self.r.state["queue"]["history"][-1]["outcome"], "PROMOTED")
        text = self.r.handover("F04")
        self.assertIn("I approve F04",text); self.assertNotIn("I approve F05",text)
        self.assertIn(approval["batch_id"],text)
        self.change("F04","start_build")
        with self.assertRaises(ValueError): self.prepare("F05")
        self.change("F04","report",status="PARTIAL",note="Disposable test outcome")
        self.assertIsNone(build_queue.active(self.r.state))
        self.assertEqual(self.order(),["F05"])
        self.prepare("F05")
        self.assertEqual(build_queue.active(self.r.state),"F05")

    def test_existing_active_approval_retained_and_queue_dependency_checks(self):
        self.change("F02","approve",scope_hash=self.r.catalog["F02"]["scope_hash"])
        prior=copy.deepcopy(self.r.feature("F02"))
        self.approve("F03","F04")
        self.assertEqual(self.r.feature("F02"),prior)
        with self.assertRaises(ValueError): self.prepare("F03")
        self.change("F02","withdraw")
        with self.assertRaises(ValueError): self.prepare("F03")
        self.qchange("reorder",features=["F04","F03"])
        self.prepare("F04")
        self.change("F04","withdraw")
        self.assertIn("Requires installed: F02",self.r.snapshot()["queue"]["items"][0]["hold"])

    def test_reorder_withdraw_and_resources(self):
        self.approve("F02","F03","F05")
        original=copy.deepcopy(self.qitem("F03"))
        for order in [["F03","F02","F05"],["F05","F02"],["F02","F02","F03"]]:
            with self.assertRaises(ValueError): self.qchange("reorder",features=order)
        self.qchange("reorder",features=["F05","F02","F03"])
        self.assertEqual(self.order(),["F05","F02","F03"]); self.assertEqual(self.qitem("F03"),original)
        self.withdraw("F02")
        self.assertEqual(self.order(),["F05","F03"]); self.assertEqual(self.qitem("F03"),original)
        self.assertEqual(self.r.state["queue"]["history"][-1]["outcome"],"WITHDRAWN")
        # A new explicit approval can restore the missing prerequisite, then reorder.
        self.approve("F02")
        self.qchange("reorder",features=["F02","F03","F05"])
        self.assertEqual(self.order(),["F02","F03","F05"])
        self.assertIn("Do NOT implement the entire batch",self.r.queue_summary({"revision":self.r.state["revision"]}))
        self.assertIn(original["approval"]["scope_hash"],self.r.queue_summary({"revision":self.r.state["revision"]}))
        self.assertIn("missing: F99",build_queue.resources([("F02","5–10k tokens; 10–25 min; €0 runtime API cost"),("F99","Unknown")])["tokens_k"])

    def test_stale_preview_and_failed_commit(self):
        p=self.preview("F02","F05")
        self.change("F02","planning",note="New scope clarification")
        with self.assertRaises(ValueError): self.qchange("approve",features=["F02","F05"],digest=p["digest"])
        p=self.preview("F02","F05")
        b=self.r.path.read_bytes()
        with patch("manager.registry.os.replace",side_effect=OSError("test I/O failure")):
            with self.assertRaises(OSError): self.qchange("approve",features=["F02","F05"],digest=p["digest"])
        self.assertEqual(self.r.path.read_bytes(),b); self.assertEqual(self.order(),[])

    def test_import_metadata_only_and_queue_scope_lock(self):
        self.approve("F02","F05"); q=copy.deepcopy(self.r.state["queue"])
        d=copy.deepcopy(self.r.roadmap); d["revision"]+=1
        f=next(x for x in d["features"] if x["id"]=="F02"); f["body"]+="\nChanged scope."
        with self.assertRaises(ValueError): self.import_doc(d)
        f["body"]=next(x for x in self.r.roadmap["features"] if x["id"]=="F02")["body"]
        f["status"]="COMPLETE"; self.import_doc(d)
        self.assertEqual(self.r.state["queue"],q)
        self.assertNotIn("F02",self.r.installed)
        with self.assertRaises(ValueError): self.prepare("F02")
        self.withdraw("F02")

    def test_after_install_dependency_only_then_next_prepares(self):
        self.approve("F02","F03","F05")
        old=copy.deepcopy(self.qitem("F02")["approval"])
        self.prepare("F02");self.change("F02","start_build")
        with self.assertRaises(ValueError): self.prepare("F03")
        self.install_fixture("F02")
        self.assertEqual(self.r.feature("F02")["approval"],old)
        self.assertEqual(self.r.feature("F02")["status"],"COMPLETE")
        self.assertEqual(self.order(),["F03","F05"])
        self.prepare("F03"); self.change("F03","start_build")
        self.assertEqual(build_queue.active(self.r.state),"F03")

    def test_direct_install_matches_queued_snapshot(self):
        self.approve("F02","F05"); old=copy.deepcopy(self.qitem("F02")["approval"])
        self.install_fixture("F02")
        self.assertEqual(self.r.feature("F02")["approval"],old)
        self.assertEqual(self.order(),["F05"])
        self.assertEqual(self.r.state["queue"]["history"][-1]["outcome"],"INSTALLED")

    def test_legacy_conflict_refused_without_losing_queue(self):
        self.approve("F02","F05"); q=copy.deepcopy(self.r.state["queue"])
        # Older manager can edit an otherwise planned feature while F12 absent.
        d=read_json(self.r.path); d["features"]["F02"]["planning_note"]="Changed in older manager"
        write_json_atomic(self.r.path,d); self.reopen()
        self.assertEqual(self.r.state["queue"],q)
        self.assertIn("Planning note changed",self.r.snapshot()["queue"]["items"][0]["hold"])
        with self.assertRaises(ValueError): self.prepare("F02")
        self.withdraw("F02"); self.approve("F02")
        self.assertEqual(self.qitem("F02")["approval"]["planning_note"],"Changed in older manager")

    def test_backup_restore_and_tamper_detection(self):
        self.approve("F02","F05")
        saved=self.r.path.read_bytes()
        store=Store(self.r.data_dir/"progress.sqlite3"); store.note("series","Keep learner data")
        b=self.r.backup(self.r.data_dir/"progress.sqlite3")
        p=Path(b["path"]); self.assertEqual((p/"manager.json").read_bytes(),saved)
        self.assertEqual(b["files"]["manager.json"],hashlib.sha256(saved).hexdigest())
        self.withdraw("F02")
        shutil.copyfile(p/"manager.json",self.r.path);self.reopen()
        self.assertEqual(self.r.path.read_bytes(),saved)
        self.assertEqual(self.order(),["F02","F05"])
        d=read_json(self.r.path); d["queue"]["items"][0]["approval"]["spec"]+="tampered"
        write_json_atomic(self.r.path,d); corrupt=self.r.path.read_bytes()
        with self.assertRaises(ValueError): self.reopen()
        self.assertEqual(self.r.path.read_bytes(),corrupt)

    def test_recheck_dependencies_before_handover_or_start(self):
        self.approve("F02","F03");self.prepare("F02")
        with patch.object(self.r,"dependency_met",return_value=False):
            with self.assertRaises(ValueError): self.r.handover("F02")
            with self.assertRaises(ValueError): self.change("F02","start_build")
        self.assertEqual(self.r.feature("F02")["status"],"APPROVED")


class QueueHTTPTests(unittest.TestCase):
    def test_http_confirmation_revision_and_token(self):
        with tempfile.TemporaryDirectory() as temp:
            server=make_server(0,ROOT,temp); thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base=f"http://127.0.0.1:{server.server_port}"
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def req(path,body=None,token=None,origin=None):
                headers={"Content-Type":"application/json"}
                if token: headers["X-Manager-Token"]=token
                if origin: headers["Origin"]=origin
                r=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
                try:
                    with opener.open(r,timeout=5) as response: return response.status,json.load(response)
                except urllib.error.HTTPError as e: return e.code,json.load(e)
            try:
                _,s=req("/api/state");token=s["token"]; rev=s["revision"]
                body={"features":["F02","F03"],"revision":rev}
                self.assertEqual(req("/api/queue/preview",body)[0],403)
                self.assertEqual(req("/api/queue/preview",body,token,"https://external.invalid")[0],403)
                status,p=req("/api/queue/preview",body,token);self.assertEqual(status,200)
                payload={**body,"action":"approve","digest":p["digest"]}
                self.assertEqual(req("/api/queue/change",payload,token)[0],400)
                status,result=req("/api/queue/change",{**payload,"confirm":True},token);self.assertEqual(status,200)
                self.assertEqual(len(result["state"]["queue"]["items"]),2)
                self.assertEqual(req("/api/queue/change",{**payload,"confirm":True},token)[0],400)
                self.assertEqual(req("/api/handover",{"feature":"F02"},token)[0],400)
                self.assertEqual(req("/api/queue/summary",{"revision":rev},token)[0],400)
                self.assertEqual(req("/api/queue/summary",{"revision":result["state"]["revision"]},token)[0],200)
            finally:
                server.shutdown();server.server_close();thread.join(timeout=3)


if __name__=="__main__": unittest.main()
