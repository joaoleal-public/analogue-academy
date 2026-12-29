"""F10 regression and negative-condition tests; all source/data mutations are temporary."""
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import project_update as u

SCRIPT = Path(u.__file__).resolve()
BASELINE = os.environ.get("ANALOGUE_BASELINE_ZIP")
def baseline():
    if BASELINE:
        return Path(BASELINE)
    return SCRIPT.parent.parent / "Analogue_Academy_v2.1_F01.zip"

class Crash(BaseException):
    pass


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old = self.root / "analogue-academy"
        with zipfile.ZipFile(baseline()) as archive:
            # Known, locally generated baseline ZIP only (not the updater's bundle parser).
            archive.extractall(self.root)
        self.new = self.root / "candidate"
        shutil.copytree(self.old,self.new)
        self.bundle = self.root / "patch.zip"
        self.orig = u.source_inventory(self.old)
        self.history = u.history_root(self.old)
        self.readme = self.old / "README.md"
        self.before_readme = self.readme.read_bytes()
        self.change_path = "README.md"
        self.deleted_path = "tests/check_manager_browser.py"
        self.added_path = "docs/release-note.txt"
        self.new.joinpath("README.md").write_bytes(self.before_readme+b"\nF10 isolated QA note (not a feature).\n")
        self.new.joinpath(self.deleted_path).unlink()
        self.new.joinpath("docs").mkdir()
        self.new.joinpath(self.added_path).write_text("Isolated QA only.",encoding="utf-8")
        self.target = u.source_inventory(self.new)
        self.m = self.pack()
        self.data = self.old / "data";self.data.mkdir()
        self.db = self.data / "progress.sqlite3"
        # Create actual v2.1 store and registry in the isolated project.
        subprocess.run([sys.executable,"-c",
            "from academy.store import Store; from manager.registry import Registry; from pathlib import Path; "
            "r=Registry(Path.cwd()); s=Store(Path('data/progress.sqlite3')); "
            "s.note('series','Preserved real v2 learner note'); s.setting('resume','parallel'); "
            "s.attempt('series-example',{'req':'6000'},{'score':1,'total':1,'status':'correct'})"],
            cwd=self.old,check=True)
        self.db_before = self.db.read_bytes()
        self.manager_before = (self.data/"manager.json").read_bytes()
        # A non-source file must never be copied into an update bundle.
        self.new.joinpath("data").mkdir()
        self.new.joinpath("data/SECRET.txt").write_text("Do not distribute.")

    def tearDown(self):
        self.temp.cleanup()

    def pack(self, path=None, uid="qa-F10", base=None, target=None):
        return u.make_bundle(base or self.old,target or self.new,path or self.bundle,
            update_id=uid,feature_id="F10",base_release="2.1-F01",target_release="isolated-QA",
            description="Isolated test patch, no new feature.",supplied_validation="Supplied QA note.")

    def apply(self, **kw):
        return u.apply_bundle(self.old,self.bundle,confirmation="APPLY qa-F10",stopped=True,**kw)

    def rollback(self, **kw):
        return u.rollback(self.old,confirmation="ROLLBACK qa-F10",stopped=True,**kw)

    def assert_progress(self):
        self.assertEqual(self.db.read_bytes(),self.db_before)
        self.assertEqual((self.data/"manager.json").read_bytes(),self.manager_before)

    def rewrite_zip(self, mutant=None, extra=None, filename="bad.zip", payload_mutation=None):
        out=self.root/filename
        with zipfile.ZipFile(self.bundle) as source, zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as dest:
            for info in source.infolist():
                raw=source.read(info.filename)
                if info.filename=="manifest.json" and mutant:
                    val=json.loads(raw);mutant(val);raw=json.dumps(val).encode()
                if payload_mutation and info.filename==payload_mutation:
                    raw=b"x"*len(raw)
                dest.writestr(info,raw)
            if extra:
                for name,raw in extra:dest.writestr(name,raw)
        return out

    def test_small_bundle_and_dry_run(self):
        with u.Bundle(self.bundle) as b:
            self.assertEqual({c["op"] for c in b.manifest["changes"]},{"add","replace","delete"})
            self.assertEqual(len(b.manifest["changes"]),3)
            self.assertEqual(len(b.entries),3)
            self.assertFalse(any("data/" in x for x in b.entries))
            self.assertEqual(u.plan(self.old,b.manifest),(self.orig,self.target))
        self.assertFalse(self.history.exists())
        self.assertEqual(u.source_inventory(self.old),self.orig)
        r=subprocess.run([sys.executable,str(SCRIPT),"plan","--project",str(self.old),str(self.bundle)],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn("Dry run",r.stdout)
        self.assertFalse(self.history.exists())

    def test_apply_backup_history_and_rollback(self):
        j=self.apply()
        self.assertEqual(j["status"],"COMMITTED")
        self.assertEqual(u.source_inventory(self.old),self.target)
        self.assert_progress()
        backup=u.backup_path(self.history,j["backup"])
        meta=u.verify_backup(backup,self.orig)
        self.assertIn("progress.sqlite3",meta["data"])
        self.assertEqual((backup/"data/manager.json").read_bytes(),self.manager_before)
        with closing(sqlite3.connect(backup/"data/progress.sqlite3")) as c, c:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertIn("Preserved real v2 learner note",str(c.execute("SELECT * FROM recorded").fetchall()))
        with self.assertRaises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")
        records=u.read_json(self.history/"history.json")["transactions"]
        self.assertEqual(records[0]["status"],"COMMITTED")
        self.assertIn("Supplied QA note.",(self.history/"CHANGELOG.md").read_text())
        r=self.rollback()
        self.assertEqual(r["status"],"COMMITTED")
        self.assertEqual(u.source_inventory(self.old),self.orig)
        self.assert_progress()
        self.assertFalse((self.old/self.added_path).exists())
        self.assertTrue((self.old/self.deleted_path).exists())
        self.assertEqual(len(u.read_journals(self.history)),2)

    def test_progress_after_apply_not_rolled_back(self):
        self.apply()
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE recorded SET notes=? WHERE section=?",("New learner data","series"))
        with self.assertRaises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")
        later=self.db.read_bytes()
        self.rollback()
        self.assertEqual(self.db.read_bytes(),later)

    def test_explicit_confirmation_and_cancel(self):
        with self.assertRaises(u.UpdateError):u.apply_bundle(self.old,self.bundle,confirmation="YES",stopped=True)
        with self.assertRaises(u.UpdateError):u.apply_bundle(self.old,self.bundle,confirmation="APPLY qa-F10",stopped=False)
        r=subprocess.run([sys.executable,str(SCRIPT),"apply","--project",str(self.old),str(self.bundle)],
                         input="cancel\n",capture_output=True,text=True)
        self.assertEqual(r.returncode,2,r.stderr)
        self.assertFalse(self.history.exists())
        self.assertEqual(u.source_inventory(self.old),self.orig)

    def test_cli_apply_history_rollback(self):
        def command(*args, input=None):
            return subprocess.run([sys.executable,str(SCRIPT),*args],input=input,capture_output=True,text=True)
        result=command("apply","--project",str(self.old),str(self.bundle),input="APPLY qa-F10\n")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("COMMITTED",result.stdout)
        self.assertIn("qa-F10",command("history","--project",str(self.old)).stdout)
        result=command("rollback","--project",str(self.old),input="ROLLBACK qa-F10\n")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(u.source_inventory(self.old),self.orig)
        self.assert_progress()

    def test_duplicate_update_rejected_even_after_rollback(self):
        self.apply()
        with self.assertRaises(u.UpdateError):self.apply()
        self.rollback()
        with self.assertRaises(u.UpdateError):self.apply()
        self.assertEqual(u.source_inventory(self.old),self.orig)

    def test_modified_base_touched_and_untouched(self):
        self.readme.write_bytes(b"Local edit")
        with self.assertRaises(u.UpdateError):self.apply()
        self.readme.write_bytes(self.before_readme)
        other=self.old/"static/style.css";other.write_bytes(other.read_bytes()+b"\n/* local edit */")
        with self.assertRaisesRegex(u.UpdateError,"fingerprint"):self.apply()
        self.assertFalse(self.history.exists())
        self.assert_progress()

    def test_preview_binding(self):
        with self.assertRaisesRegex(u.UpdateError,"changed after preview"):
            self.apply(expected_manifest_hash="0"*64)
        self.assertFalse(self.history.exists())

    def test_no_overwrite_rollback_local_edits(self):
        self.apply()
        self.readme.write_bytes(b"New personal edit")
        with self.assertRaisesRegex(u.UpdateError,"changed since"):
            self.rollback()
        self.assertEqual(self.readme.read_bytes(),b"New personal edit")
        self.assert_progress()

    def test_corrupted_payload_and_manifest_target(self):
        bad=self.rewrite_zip(payload_mutation="payload/README.md")
        with self.assertRaises(u.UpdateError):u.Bundle(bad)
        bad=self.rewrite_zip(lambda m:m.update(target_fingerprint="0"*64),filename="bad-fingerprint.zip")
        with u.Bundle(bad) as b:
            with self.assertRaisesRegex(u.UpdateError,"Projected target"):
                u.plan(self.old,b.manifest)
        self.assertFalse(self.history.exists())

    def test_unsafe_targets_and_archive_paths(self):
        for i,badpath in enumerate(["../oops","/tmp/oops","C:/oops","data/progress.sqlite3",
                                     "manager/../../oops","static/CON.txt","static/file. ","static\\x",
                                     "updater/project_update.py","static/.env","tests/a.db"]):
            with self.subTest(path=badpath):
                bad=self.rewrite_zip(lambda m:m["changes"][0].update(path=badpath),filename=f"bad-{i}.zip")
                with self.assertRaises(u.UpdateError):u.Bundle(bad)
        bad=self.rewrite_zip(extra=[("../outside",b"bad")],filename="traversal.zip")
        with self.assertRaises(u.UpdateError):u.Bundle(bad)
        self.assertFalse(self.history.exists())

    def test_undeclared_duplicate_and_special_zip_entries(self):
        bad=self.rewrite_zip(extra=[("extra.txt",b"hidden")],filename="extra.zip")
        with self.assertRaises(u.UpdateError):u.Bundle(bad)
        bad=self.rewrite_zip(extra=[("PAYLOAD/readme.md",b"duplicate")],filename="duplicate.zip")
        with self.assertRaises(u.UpdateError):u.Bundle(bad)
        special=zipfile.ZipInfo("evil");special.create_system=3;special.external_attr=(stat.S_IFLNK|0o777)<<16
        bad=self.rewrite_zip(extra=[(special,b"/tmp")],filename="special.zip")
        with self.assertRaises(u.UpdateError):u.Bundle(bad)
        bad=self.rewrite_zip(lambda m:m["changes"].append(m["changes"][0].copy()),filename="duplicate-manifest.zip")
        with self.assertRaises(u.UpdateError):u.Bundle(bad)

    def test_source_links_and_case_collisions(self):
        if not hasattr(os,"symlink"):self.skipTest("symlink unavailable")
        link=self.old/"static/link"
        try:link.symlink_to(self.root/"missing")
        except OSError:self.skipTest("symlink creation unavailable")
        with self.assertRaises(u.UpdateError):u.source_inventory(self.old)
        link.unlink()
        root=self.old/"static"
        (root/"Case.txt").write_text("one")
        if (root/"case.txt").exists():self.skipTest("case-insensitive FS")
        (root/"case.txt").write_text("two")
        with self.assertRaises(u.UpdateError):u.source_inventory(self.old)

    def test_project_path_symlink_and_hardlink_rejected(self):
        try:os.link(self.readme,self.old/"static/linked.txt")
        except OSError:self.skipTest("hardlink unavailable")
        with self.assertRaises(u.UpdateError):u.source_inventory(self.old)

    def test_backup_failure_no_source_changes(self):
        with patch.object(u,"backup_create",side_effect=OSError("simulated disk full")):
            with self.assertRaises(u.UpdateError):self.apply()
        self.assertEqual(u.source_inventory(self.old),self.orig)
        self.assert_progress()
        self.assertEqual(u.read_journals(self.history)[0]["status"],"ABORTED")

    def test_failed_apply_recovers_touched_files(self):
        def fail(phase,c,j):
            if phase=="after_mutation" and len(j["attempted"])==2:raise OSError("simulated write failure")
        with self.assertRaises(u.UpdateError):self.apply(fault=fail)
        self.assertEqual(u.source_inventory(self.old),self.orig)
        self.assert_progress()
        self.assertEqual(u.read_journals(self.history)[0]["status"],"RECOVERED")
        self.assertIn("RECOVERED",(self.history/"CHANGELOG.md").read_text())

    def test_interrupted_apply_explicit_recovery(self):
        def fail(phase,c,j):
            if phase=="after_mutation" and len(j["attempted"])==1:raise Crash()
        with self.assertRaises(Crash):self.apply(fault=fail)
        pending=u.pending_journal(self.history)
        self.assertEqual(pending["status"],"APPLYING")
        self.assertNotEqual(u.source_inventory(self.old),self.orig)
        with self.assertRaises(u.UpdateError):self.apply()
        with self.assertRaises(u.UpdateError):u.recover(self.old,confirmation="wrong",stopped=True)
        recovered=u.recover(self.old,confirmation="RECOVER "+pending["id"],stopped=True)
        self.assertEqual(recovered["status"],"RECOVERED")
        self.assertEqual(u.source_inventory(self.old),self.orig)
        self.assert_progress()

    def test_recovery_conflict_does_not_overwrite_unexpected_bytes(self):
        unexpected=b"Concurrent local edit"
        def fail(phase,c,j):
            if phase=="after_mutation" and c["path"]=="README.md":
                self.readme.write_bytes(unexpected);raise OSError("simulated source conflict")
        with self.assertRaises(u.UpdateError):self.apply(fault=fail)
        pending=u.pending_journal(self.history)
        self.assertEqual(pending["status"],"RECOVERY_REQUIRED")
        self.assertEqual(self.readme.read_bytes(),unexpected)
        self.assertTrue(pending["recovery_issues"])
        self.readme.write_bytes((self.new/"README.md").read_bytes())
        u.recover(self.old,confirmation="RECOVER "+pending["id"],stopped=True)
        self.assertEqual(u.source_inventory(self.old),self.orig)

    def test_corrupted_backup_refuses_rollback(self):
        j=self.apply()
        backup=u.backup_path(self.history,j["backup"])
        (backup/"source/README.md").write_text("tampered")
        with self.assertRaises(u.UpdateError):self.rollback()
        self.assertEqual(u.source_inventory(self.old),self.target)

    def test_active_manager_lock_and_updater_lock(self):
        with u.FileLock(self.data/"manager.lock","test manager"):
            with self.assertRaisesRegex(u.UpdateError,"Feature Manager"):
                self.apply()
        self.history.mkdir(exist_ok=True)
        with u.FileLock(self.history/"update.lock","test updater"):
            with self.assertRaisesRegex(u.UpdateError,"Another updater"):
                self.apply()
        self.assertEqual(u.source_inventory(self.old),self.orig)

    def test_known_port_listener_not_touched(self):
        # Use the actual manager.json configured port, isolated from other services.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));sock.listen()
            port=sock.getsockname()[1]
            data=json.loads(self.manager_before)
            data["features"]["F01"]["settings"]["course_port"]=port
            (self.data/"manager.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(u.UpdateError,f"port {port} is in use"):
                self.apply()
            with socket.create_connection(("127.0.0.1",port),timeout=1):
                pass
        self.assertEqual(u.source_inventory(self.old),self.orig)

    def test_rollback_failure_recovers_target(self):
        self.apply()
        def fail(phase,c,j):
            if phase=="after_mutation":raise OSError("simulated reverse failure")
        with self.assertRaises(u.UpdateError):self.rollback(fault=fail)
        self.assertEqual(u.source_inventory(self.old),self.target)
        self.assertEqual(u.read_journals(self.history)[-1]["status"],"RECOVERED")
        self.rollback()
        self.assertEqual(u.source_inventory(self.old),self.orig)

    def test_no_user_data_in_bundle_even_if_changed(self):
        with u.Bundle(self.bundle) as b:self.assertEqual(len(b.manifest["changes"]),3)
        second=self.root/"data-excluded.zip"
        m=self.pack(path=second,uid="qa-data-excluded")
        self.assertEqual(len(m["changes"]),3)
        with zipfile.ZipFile(second) as z:self.assertFalse(any("data/" in n for n in z.namelist()))

    def test_multiple_sequential_updates_and_reverse(self):
        self.apply()
        third=self.root/"third"
        shutil.copytree(self.new,third)
        (third/"README.md").write_bytes((third/"README.md").read_bytes()+b"\nSecond isolated change.\n")
        second=self.root/"second.zip"
        self.pack(path=second,uid="qa-second",base=self.new,target=third)
        u.apply_bundle(self.old,second,confirmation="APPLY qa-second",stopped=True)
        self.assertEqual(u.source_inventory(self.old),u.source_inventory(third))
        u.rollback(self.old,confirmation="ROLLBACK qa-second",stopped=True)
        self.assertEqual(u.source_inventory(self.old),self.target)
        self.rollback()
        self.assertEqual(u.source_inventory(self.old),self.orig)
        self.assert_progress()

    def test_no_database_automatically_created(self):
        shutil.rmtree(self.data)
        j=self.apply()
        meta=u.verify_backup(u.backup_path(self.history,j["backup"]))
        self.assertEqual(meta["data"],{})
        self.assertFalse(self.data.exists())

    def test_abrupt_subprocess_exit_recovery(self):
        # Terminate a separate updater immediately after its first atomic write:
        # OS locks are released and the persisted journal must enable recovery.
        script = ("import os,sys; from pathlib import Path; import project_update as u; "
                  "u.apply_bundle(Path(sys.argv[1]),Path(sys.argv[2]),confirmation='APPLY qa-F10',stopped=True,"
                  "fault=lambda phase,c,j: os._exit(77) if phase=='after_mutation' else None)")
        r = subprocess.run([sys.executable, "-c", script, str(self.old), str(self.bundle)],
                           cwd=SCRIPT.parent)
        self.assertEqual(r.returncode, 77)
        pending = u.pending_journal(self.history)
        self.assertEqual(pending["status"], "APPLYING")
        self.assertNotEqual(u.source_inventory(self.old), self.orig)
        u.recover(self.old, confirmation="RECOVER "+pending["id"], stopped=True)
        self.assertEqual(u.source_inventory(self.old), self.orig)
        self.assert_progress()

    def test_wal_snapshot_contains_committed_progress(self):
        conn = sqlite3.connect(self.db)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("UPDATE recorded SET notes=? WHERE section=?", ("Committed WAL note", "series"))
            conn.commit()
            j = self.apply()
            snapshot = u.backup_path(self.history, j["backup"])/"data/progress.sqlite3"
            with closing(sqlite3.connect(snapshot)) as copy, copy:
                self.assertEqual(copy.execute("SELECT notes FROM recorded WHERE section='series'").fetchone()[0], "Committed WAL note")
            with self.assertRaises(sqlite3.ProgrammingError):
                copy.execute("SELECT 1")
            self.assertEqual(conn.execute("SELECT notes FROM recorded WHERE section='series'").fetchone()[0], "Committed WAL note")
        finally:
            conn.close()

    def test_corrupt_journal_stops_mutation(self):
        self.history.mkdir()
        j=u.make_journal(self.history,self.m,"apply",self.m["changes"])
        u.journal_path(self.history,j["id"]).write_text('{"schema": 1}')
        with self.assertRaises(u.UpdateError):self.apply()
        self.assertEqual(u.source_inventory(self.old),self.orig)

    def test_menu_preview_and_exit(self):
        r=subprocess.run([sys.executable,str(SCRIPT),"menu","--project",str(self.old)],
            input="1\n"+str(self.bundle)+"\n0\n",capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn("Dry run",r.stdout)
        self.assertFalse(self.history.exists())

    def test_recover_preparing_no_changes(self):
        history=self.history
        history.mkdir()
        j=u.make_journal(history,self.m,"apply",self.m["changes"])
        u.recover(self.old,confirmation="RECOVER "+j["id"],stopped=True)
        self.assertEqual(u.read_journals(history)[0]["status"],"ABORTED")
        self.assertEqual(u.source_inventory(self.old),self.orig)


if __name__=="__main__":unittest.main()
