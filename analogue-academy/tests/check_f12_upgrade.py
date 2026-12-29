"""Actual F10 F12 upgrade/rollback/reapply with authentic v2.3-F08 state.
Usage: python tests/check_f12_upgrade.py V2.3_ZIP UPDATER_ZIP F12_BUNDLE V2.4_ZIP
Only disposable copies. No subsequent feature code is installed.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def run(cmd,cwd,stdin=None):
    env=dict(os.environ);env.pop("PYTHONPATH",None);env["PYTHONDONTWRITEBYTECODE"]="1"
    result=subprocess.run(cmd,cwd=cwd,input=stdin,text=True,capture_output=True,timeout=60,env=env)
    if result.returncode:
        raise RuntimeError(f"Command failed: {cmd}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def unpack(path,parent):
    with zipfile.ZipFile(path) as z: z.extractall(parent)


def main():
    parser=argparse.ArgumentParser()
    for arg in ("base","updater","bundle","full"):parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    base,updater,bundle,full=[getattr(args,arg).resolve() for arg in ("base","updater","bundle","full")]
    with zipfile.ZipFile(bundle) as z:
        manifest=json.loads(z.read("manifest.json"));update=manifest["update_id"]
        assert manifest["feature_id"]=="F12"
    with zipfile.ZipFile(base) as old,zipfile.ZipFile(full) as new:
        content=[p for p in old.namelist() if p.startswith("analogue-academy/content/") or p.startswith("analogue-academy/academy/") or p.startswith("analogue-academy/static/")]
        assert content and all(old.read(p)==new.read(p) for p in content)
        assert not any(n.startswith("analogue-academy/data/") for n in new.namelist())
    with tempfile.TemporaryDirectory(prefix="f12-upgrade-") as tmp:
        parent=Path(tmp);unpack(base,parent);unpack(updater,parent)
        app=parent/"analogue-academy";script=parent/"updater/project_update.py"
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry
from academy.store import Store
r=Registry(Path.cwd())
def change(fid,action,**kw):
    r.change(dict(feature=fid,action=action,confirm=True,revision=r.state["revision"],**kw))
change("F01","settings",settings={"course_port":18761,"open_on_start":False,"backup_on_restart":True})
change("F01","activate",enabled=False)
change("F08","theme",theme="purple")
change("F12","approve",scope_hash=r.catalog["F12"]["scope_hash"])
change("F12","start_build")
s=Store(Path("data/progress.sqlite3"));s.note("series","Preserve queue migration and notes")
s.setting("resume","parallel")
'''],app)
        data=app/"data";state=data/"manager.json";db=data/"progress.sqlite3"
        prior=state.read_bytes(); db_sha=hashlib.sha256(db.read_bytes()).hexdigest()
        prior_doc=json.loads(prior); prior_approval=prior_doc["sync"]["features"]["F12"]["approval"]
        assert prior_approval["scope_hash"]=="0327e2a83f16ba530da204774a81b9e751f4024f44b81ad38f40ce6770102afb"
        run([sys.executable,str(script),"plan",str(bundle),"--project",str(app)],parent)
        assert state.read_bytes()==prior
        run([sys.executable,str(script),"apply",str(bundle),"--project",str(app)],parent,stdin=f"APPLY {update}\n")
        assert state.read_bytes()==prior
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry
r=Registry(Path.cwd())
assert r.roadmap["revision"]==3 and r.feature("F12")["status"]=="COMPLETE" and r.queue_available()
assert r.feature("F12")["enabled"] and r.selected_theme()=="purple"
assert not r.feature("F01")["enabled"] and r.feature("F01")["settings"]["course_port"]==18761
assert set(r.installed)=={"F01","F08","F11","F12"}
assert r.state["queue"]["items"]==[]
p=r.queue_preview({"features":["F02","F03","F09"],"revision":r.state["revision"]})
r.queue_change({"action":"approve","features":["F02","F03","F09"],"revision":r.state["revision"],"digest":p["digest"],"confirm":True})
assert r.snapshot()["queue"]["active"] is None
'''],app)
        migrated=json.loads(state.read_bytes())
        assert migrated["features"]==prior_doc["features"]
        assert migrated["sync"]["features"]["F12"]["approval"]==prior_approval
        assert migrated["log"][:len(prior_doc["log"])]==prior_doc["log"]
        assert any(p.read_bytes()==prior for p in data.glob("backups/registry-*/manager.json"))
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        saved_queue=migrated["queue"]
        print("F10 F12 apply; authentic F08 data, approval history, Purple, settings and SQLite preserved; queue persisted.")
        run([sys.executable,str(script),"rollback","--project",str(app)],parent,stdin=f"ROLLBACK {update}\n")
        assert json.loads(state.read_bytes())["queue"]==saved_queue
        assert manifest["base_fingerprint"] in run([sys.executable,str(script),"status","--project",str(app)],parent)
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry
r=Registry(Path.cwd())
assert "F12" not in r.installed and not r.feature("F12")["enabled"]
assert r.selected_theme()=="purple"
assert [x["feature"] for x in r.state["queue"]["items"]]==["F02","F03","F09"]
# Old release does not understand QUEUED; simulate an explicit old-manager
# planning edit. On reapply the new manager must hold the stale approval.
r.change({"feature":"F02","action":"planning","note":"Edited during rollback; review required","confirm":True,"revision":r.state["revision"]})
'''],app)
        assert json.loads(state.read_bytes())["queue"]==saved_queue
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        print("F10 rollback restored exact v2.3 source; F12 queue retained but unavailable; old manager remains usable.")
        # F10 deliberately refuses a previously committed ID even after rollback.
        # Create a separately reviewed disposable bundle with the same exact
        # source fingerprints and a new ID, as required by the existing updater.
        full_dir=parent/"verified-full";full_dir.mkdir();unpack(full,full_dir)
        reapply=parent/"reapply.zip";new_id=update+"-REAPPLY-TEST"
        run([sys.executable,str(script),"make-bundle","--base",str(app),"--target",
             str(full_dir/"analogue-academy"),"--out",str(reapply),"--update-id",new_id,
             "--feature-id","F12","--base-release","2.3-F08","--target-release","2.4-F12",
             "--description","Disposable reviewed F12 reapply verification"],parent)
        with zipfile.ZipFile(reapply) as z:
            remanifest=json.loads(z.read("manifest.json"))
            assert remanifest["base_fingerprint"]==manifest["base_fingerprint"]
            assert remanifest["target_fingerprint"]==manifest["target_fingerprint"]
        run([sys.executable,str(script),"plan",str(reapply),"--project",str(app)],parent)
        run([sys.executable,str(script),"apply",str(reapply),"--project",str(app)],parent,stdin=f"APPLY {new_id}\n")
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry,Rejected
r=Registry(Path.cwd())
assert r.queue_available() and r.feature("F12")["enabled"]
q=r.snapshot()["queue"]; assert len(q["items"])==3
assert "Planning note changed" in q["items"][0]["hold"] and not q["items"][0]["can_prepare"]
try:
    r.queue_change({"action":"prepare","feature":"F02","approval_id":q["items"][0]["approval"]["id"],"revision":r.state["revision"],"confirm":True})
except ValueError: pass
else: raise AssertionError("Stale approval was accepted after rollback")
assert r.feature("F02")["status"]=="PLANNED"
assert r.snapshot()["queue"]["active"] is None
'''],app)
        assert json.loads(state.read_bytes())["queue"]==saved_queue
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        assert manifest["target_fingerprint"] in run([sys.executable,str(script),"status","--project",str(app)],parent)
        print("F10 reapply restores queue exactly; stale clarification safely held for explicit withdrawal/reapproval; no source/progress loss.")
    print("Full package checked: course code, static content and curriculum bytes unchanged; no learner data shipped.")


if __name__=="__main__":main()
