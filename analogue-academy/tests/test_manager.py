import json
import socket
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from academy.store import Store
from manager.registry import Registry, Rejected, read_json
from manager.server import make_server

ROOT = Path(__file__).resolve().parents[1]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        self.r = Registry(ROOT, self.data)

    def tearDown(self):
        self.temp.cleanup()

    def change(self, fid, action, **args):
        return self.r.change({"feature": fid, "action": action, "revision": self.r.state["revision"],
                              "confirm": True, **args})

    def approve(self, fid="F02"):
        return self.change(fid, "approve", scope_hash=self.r.catalog[fid]["scope_hash"])

    def test_seed_and_dependencies(self):
        s = self.r.snapshot()
        self.assertEqual(len(s["features"]), 15)
        self.assertEqual(s["features"][0]["status"], "COMPLETE")
        self.assertTrue(s["features"][0]["enabled"])
        self.assertEqual([f["status"] for f in s["features"][1:7]], ["PLANNED"] * 6)
        self.assertFalse(any(f["installed"] or f["enabled"] for f in s["features"] if f["id"] not in ("F01","F08","F09","F11","F12","F13","F14","F15")))
        self.assertTrue(s["features"][7]["installed"])
        self.assertFalse(s["features"][7]["enabled"])
        self.assertEqual(s["features"][2]["unmet"], ["F02"])
        self.assertEqual(s["features"][6]["dependencies"], ["F01", "F04"])

    def test_explicit_approval_and_scope(self):
        with self.assertRaises(Rejected):
            self.change("F02", "approve", confirm=False, scope_hash=self.r.catalog["F02"]["scope_hash"])
        with self.assertRaises(Rejected):
            self.change("F02", "start_build")
        with self.assertRaises(Rejected):
            self.change("F02", "approve", scope_hash="different")
        with self.assertRaises(Rejected):
            self.r.handover("F02")
        self.assertEqual(self.r.feature("F02")["status"], "PLANNED")
        self.change("F02", "propose")
        self.assertEqual(self.r.feature("F02")["status"], "AWAITING APPROVAL")
        self.approve()
        self.assertEqual(self.r.feature("F02")["status"], "APPROVED")

    def test_approval_scope_persistence_handover_and_single_feature(self):
        self.change("F02", "planning", note="Start with open references.")
        self.approve()
        with self.assertRaises(Rejected):
            self.approve("F04")
        with self.assertRaises(Rejected):
            self.change("F02", "planning", note="Silent scope change")
        with self.assertRaises(Rejected):
            self.change("F02", "activate", enabled=True)
        self.r = Registry(ROOT, self.data)
        self.assertIn("I approve F02", self.r.handover("F02"))
        self.assertIn("Start with open references.", self.r.handover("F02"))
        self.assertIn("Do not implement any subsequent feature", self.r.handover("F02"))
        self.assertEqual(self.r.feature("F04")["status"], "PLANNED")
        self.assertFalse(self.r.feature("F02")["enabled"])

    def test_dependency_blocks_approval(self):
        with self.assertRaises(Rejected):
            self.approve("F03")
        with self.assertRaises(Rejected):
            self.approve("F07")
        self.assertEqual(self.r.feature("F03")["status"], "PLANNED")

    def test_build_outcome_and_reapproval(self):
        self.approve()
        self.change("F02", "start_build")
        with self.assertRaises(Rejected):
            self.change("F02", "report", status="COMPLETE", note="Not installed")
        with self.assertRaises(Rejected):
            self.change("F02", "report", status="PARTIAL", note="")
        self.change("F02", "report", status="PARTIAL", note="Only inspected baseline.")
        self.assertEqual(self.r.feature("F02")["status"], "PARTIAL")
        with self.assertRaises(Rejected):
            self.change("F02", "start_build")
        self.approve()
        self.change("F02", "withdraw")
        self.assertIsNone(self.r.feature("F02")["approval"])
        self.assertEqual(self.r.feature("F02")["status"], "AWAITING APPROVAL")
        self.change("F02", "defer")
        self.assertEqual(self.r.feature("F02")["status"], "DEFERRED")

    def test_toggles_settings_and_stale_revision(self):
        rev = self.r.state["revision"]
        self.change("F01", "activate", enabled=False)
        with self.assertRaises(Rejected):
            self.change("F01", "activate", enabled=True, revision=rev)
        with self.assertRaises(Rejected):
            self.change("F01", "settings", settings={"course_port": 80, "open_on_start": True, "backup_on_restart": True})
        self.change("F01", "settings", settings={"course_port": 8767, "open_on_start": False, "backup_on_restart": True})
        self.r = Registry(ROOT, self.data)
        self.assertFalse(self.r.feature("F01")["enabled"])
        self.assertEqual(self.r.feature("F01")["settings"]["course_port"], 8767)
        self.change("F01", "activate", enabled=True)
        self.assertTrue(self.r.feature("F01")["enabled"])

    def test_atomic_save_failure_retains_state(self):
        before = self.r.path.read_bytes()
        with patch("manager.registry.os.replace", side_effect=OSError("test I/O failure")):
            with self.assertRaises(OSError):
                self.change("F02", "propose")
        self.assertEqual(self.r.path.read_bytes(), before)
        self.assertEqual(self.r.feature("F02")["status"], "PLANNED")

    def test_corrupt_state_not_overwritten(self):
        self.r.path.write_text("invalid json")
        with self.assertRaises(ValueError):
            Registry(ROOT, self.data)
        self.assertEqual(self.r.path.read_text(), "invalid json")

    def test_sqlite_backup_and_no_progress(self):
        p = self.data / "progress.sqlite3"
        b = self.r.backup(p)
        self.assertFalse(b["progress_present"])
        self.assertFalse(p.exists())
        s = Store(p)
        s.note("series", "Preserve my notes.")
        s.setting("resume", "series")
        b = self.r.backup(p)
        backup = Path(b["path"]) / "progress.sqlite3"
        self.assertTrue(backup.is_file())
        self.assertEqual(Store(backup).snapshot(), s.snapshot())
        self.assertEqual(read_json(Path(b["path"]) / "manager.json"), self.r.disk_state(self.r.state))
        self.assertEqual(len(read_json(Path(b["path"]) / "backup.json")["files"]), 4)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name)
        self.server = make_server(0, ROOT, self.data)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.token = self.req("/api/state")[1]["token"]
        self.port = free_port()
        while self.port == self.server.server_port:
            self.port = free_port()
        self.settings = {"course_port":self.port,"open_on_start":False,"backup_on_restart":True}
        self.assertEqual(self.change("F01","settings",settings=self.settings)[0],200)

    def tearDown(self):
        self.server.shutdown(); self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def req(self, path, body=None, headers=None, raw=False):
        h = {"Content-Type":"application/json","X-Manager-Token":getattr(self,"token","")}
        h.update(headers or {})
        request = urllib.request.Request(self.base+path, data=None if body is None else json.dumps(body).encode(),headers=h)
        try:
            with OPENER.open(request,timeout=18) as res:
                return res.status,res.read() if raw else json.load(res)
        except urllib.error.HTTPError as error:
            return error.code,json.load(error)

    def state(self):
        return self.req("/api/state")[1]

    def change(self, fid, action, **kwargs):
        return self.req("/api/change",{"feature":fid,"action":action,"revision":self.state()["revision"],"confirm":True,**kwargs})

    def operate(self, action, **kwargs):
        return self.req("/api/operate",{"action":action,"confirm":True,**kwargs})

    def test_security_and_assets(self):
        for p in ("/","/manager.css","/manager.js"):
            self.assertEqual(self.req(p,raw=True)[0],200)
        self.assertEqual(self.req("/api/state",headers={"Host":"evil.example"})[0],403)
        self.assertEqual(self.req("/api/operate",{"action":"start","confirm":True},
                                  headers={"X-Manager-Token":"wrong"})[0],403)
        self.assertEqual(self.req("/api/operate",{"action":"start","confirm":True},
                                  headers={"Origin":"http://evil.example"})[0],403)
        self.assertEqual(self.operate("start",confirm=False)[0],400)
        self.assertEqual(self.state()["course"]["owned"],False)

    def test_owned_lifecycle_and_progress_compatibility(self):
        db = Store(self.data/"progress.sqlite3")
        db.note("series","Existing note")
        db.setting("resume","parallel")
        db.attempt("series-example",{"req":"6000"},{ "score":1,"total":1,"status":"correct"})
        before = db.snapshot()
        code, result=self.operate("start")
        self.assertEqual(code,200,result)
        course=result["state"]["course"]
        self.assertTrue(course["healthy"])
        pid=course["pid"]
        with OPENER.open(course["url"]+"api/state",timeout=3) as r:
            self.assertEqual(json.load(r),before)
        self.assertEqual(self.operate("start")[0],400)
        self.assertEqual(self.change("F01","settings",settings={**self.settings,"course_port":free_port()})[0],400)
        code,result=self.operate("restart")
        self.assertEqual(code,200,result)
        self.assertTrue(result["state"]["course"]["healthy"])
        self.assertNotEqual(result["state"]["course"]["pid"],pid)
        b=result["state"]["last_backup"]
        self.assertTrue(b["progress_present"])
        self.assertEqual(Store(Path(b["path"])/"progress.sqlite3").snapshot(),before)
        self.assertEqual(db.snapshot(),before)
        self.assertEqual(self.operate("stop")[0],200)
        self.assertFalse(self.state()["course"]["owned"])

    def test_foreign_listener_is_not_adopted_or_stopped(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.port));sock.listen()
            self.assertEqual(self.state()["course"]["state"],"port_busy")
            self.assertEqual(self.operate("start")[0],400)
            self.assertEqual(self.operate("restart")[0],400)
            self.assertEqual(self.operate("stop")[0],200)
            self.assertEqual(self.state()["course"]["state"],"port_busy")
            with socket.create_connection(("127.0.0.1",self.port),timeout=1):
                pass

    def test_activation_live_and_stop_remains_available(self):
        self.assertEqual(self.change("F01","activate",enabled=False)[0],200)
        self.assertEqual(self.operate("start")[0],400)
        self.assertEqual(self.change("F01","activate",enabled=True)[0],200)
        self.assertEqual(self.operate("start")[0],200)
        self.assertEqual(self.change("F01","activate",enabled=False)[0],200)
        self.assertTrue(self.state()["course"]["healthy"])
        self.assertEqual(self.operate("restart")[0],400)
        self.assertEqual(self.operate("stop")[0],200)

    def test_single_manager_lock_and_backup(self):
        with self.assertRaises(RuntimeError):
            make_server(0,ROOT,self.data)
        code,res=self.operate("backup")
        self.assertEqual(code,200)
        self.assertFalse(res["state"]["last_backup"]["progress_present"])
        self.assertTrue((Path(res["state"]["last_backup"]["path"])/"manager.json").exists())

    def test_handover_api_and_unknown_feature(self):
        self.assertEqual(self.req("/api/handover",{"feature":"F02"})[0],400)
        self.assertEqual(self.change("F99","approve")[0],400)
        f=self.state()["features"][1]
        self.assertEqual(self.change("F02","approve",scope_hash=f["scope_hash"])[0],200)
        code, res=self.req("/api/handover",{"feature":"F02"})
        self.assertEqual(code,200)
        self.assertIn("F02",res["text"])
        self.assertEqual(self.state()["features"][2]["status"],"PLANNED")

    def test_manager_close_stops_child_and_keeps_registry(self):
        self.assertEqual(self.operate("start")[0],200)
        child=self.server.manager.course.process
        self.server.manager.close()
        self.server.manager=None
        self.assertIsNotNone(child.poll())
        reopened=Registry(ROOT,self.data)
        self.assertEqual(reopened.feature("F01")["settings"],self.settings)


if __name__ == "__main__":
    unittest.main()
