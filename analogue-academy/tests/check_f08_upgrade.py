"""F08 real F10 upgrade/rollback and authentic legacy seven-feature migration QA.
Usage: python tests/check_f08_upgrade.py V2.1_ZIP V2.2_ZIP UPDATER_ZIP F08_BUNDLE V2.3_ZIP
Only disposable extracted copies are touched.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


def run(cmd,cwd,stdin=None):
    env=dict(os.environ);env.pop("PYTHONPATH",None);env["PYTHONDONTWRITEBYTECODE"]="1"
    result=subprocess.run(cmd,cwd=cwd,input=stdin,text=True,capture_output=True,timeout=60,env=env)
    if result.returncode:
        raise RuntimeError(f"Command failed: {cmd}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def unpack(path,parent):
    with zipfile.ZipFile(path) as z:z.extractall(parent)


def main():
    parser=argparse.ArgumentParser()
    for arg in ("legacy","base","updater","bundle","full"):parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    legacy,base,updater,bundle,full=[getattr(args,arg).resolve() for arg in ("legacy","base","updater","bundle","full")]
    with zipfile.ZipFile(bundle) as z:
        manifest=json.loads(z.read("manifest.json"));update=manifest["update_id"]
        assert manifest["feature_id"]=="F08"
    with tempfile.TemporaryDirectory(prefix="f08-upgrade-") as tmp:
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
change("F08","approve",scope_hash=r.catalog["F08"]["scope_hash"])
assert r.feature("F08")["approval"]["scope_hash"]=="c6c132a26beef2f676cc13405935c3412cf777dc49e3e9947c25b86cfd132698"
change("F08","start_build")
s=Store(Path("data/progress.sqlite3"));s.note("series","Preserve approval and notes")
s.setting("resume","parallel")
'''],app)
        data=app/"data";state=data/"manager.json";db=data/"progress.sqlite3"
        prior=state.read_bytes();db_sha=hashlib.sha256(db.read_bytes()).hexdigest()
        prior_approval=json.loads(prior)["sync"]["features"]["F08"]["approval"]
        run([sys.executable,str(script),"plan",str(bundle),"--project",str(app)],parent)
        assert state.read_bytes()==prior
        run([sys.executable,str(script),"apply",str(bundle),"--project",str(app)],parent,stdin=f"APPLY {update}\n")
        assert state.read_bytes()==prior
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry, read_json
from academy.theme import effective_theme
r=Registry(Path.cwd())
assert len(r.catalog)==12 and r.roadmap["revision"]==2
assert r.feature("F08")["status"]=="COMPLETE" and r.installed["F08"]=="1.0.0"
assert r.selected_theme()=="original" and not r.feature("F08")["enabled"]
assert r.feature("F12")["status"]=="AWAITING APPROVAL" and "F12" not in r.installed
assert r.feature("F12")["approval"] is None
assert r.feature("F01")["settings"]["course_port"]==18761 and not r.feature("F01")["enabled"]
r.change({"feature":"F08","action":"theme","theme":"purple","confirm":True,"revision":r.state["revision"]})
assert effective_theme(Path.cwd(),Path("data"))=="purple"
r=Registry(Path.cwd());assert r.selected_theme()=="purple"
'''],app)
        changed=state.read_bytes()
        assert json.loads(changed)["sync"]["features"]["F08"]["approval"]==prior_approval
        assert any(p.read_bytes()==prior for p in (data/"backups").glob("registry-*/manager.json"))
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        print("F10 F08 apply; authentic F11 approval reconciled, existing state preserved, Original default and Purple persisted.")
        run([sys.executable,str(script),"rollback","--project",str(app)],parent,stdin=f"ROLLBACK {update}\n")
        assert state.read_bytes()==changed
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry
r=Registry(Path.cwd())
assert "F08" not in r.installed and not r.feature("F08")["enabled"]
assert r.feature("F12")["approval"] is None
assert r.feature("F08")["approval"]["scope_hash"]=="c6c132a26beef2f676cc13405935c3412cf777dc49e3e9947c25b86cfd132698"
assert not r.feature("F01")["enabled"]
'''],app)
        assert manifest["base_fingerprint"] in run([sys.executable,str(script),"status","--project",str(app)],parent)
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        print("F10 rollback restored exact v2.2 source and untouched SQLite; old manager disables unavailable theme safely.")
    with tempfile.TemporaryDirectory(prefix="f08-legacy-") as tmp:
        parent=Path(tmp);old=parent/"old";new=parent/"new";old.mkdir();new.mkdir()
        unpack(legacy,old);unpack(full,new)
        old=old/"analogue-academy";new=new/"analogue-academy"
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry
from academy.store import Store
r=Registry(Path.cwd())
assert len(r.catalog)==7
def change(fid,action,**kw):
    r.change(dict(feature=fid,action=action,confirm=True,revision=r.state["revision"],**kw))
change("F01","settings",settings={"course_port":18762,"open_on_start":False,"backup_on_restart":True})
change("F01","activate",enabled=False)
change("F02","planning",note="Preserve original seven-feature note")
change("F02","approve",scope_hash=r.catalog["F02"]["scope_hash"])
s=Store(Path("data/progress.sqlite3"));s.note("series","Legacy note");s.setting("resume","series")
'''],old)
        import shutil
        shutil.copytree(old/"data",new/"data")
        original=(old/"data/manager.json").read_bytes()
        original_data=json.loads(original)
        before_db=hashlib.sha256((new/"data/progress.sqlite3").read_bytes()).hexdigest()
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry
from academy.theme import effective_theme
r=Registry(Path.cwd());assert len(r.catalog)==12
assert r.selected_theme()=="original" and effective_theme(Path.cwd(),Path("data"))=="original"
assert not r.feature("F01")["enabled"] and r.feature("F02")["status"]=="APPROVED"
assert r.feature("F09")["approval"] is None and "F09" not in r.installed
assert r.feature("F12")["approval"] is None and "F12" not in r.installed
'''],new)
        updated=json.loads((new/"data/manager.json").read_bytes())
        assert original_data["features"]==updated["features"]
        assert updated["log"][:len(original_data["log"])]==original_data["log"]
        assert any(p.read_bytes()==original for p in (new/"data/backups").glob("registry-*/manager.json"))
        assert hashlib.sha256((new/"data/progress.sqlite3").read_bytes()).hexdigest()==before_db
        print("Authentic v2.1 seven-feature migration: exact F01–F07 entries, approval and audit log retained, backup verified, SQLite unchanged.")


if __name__=="__main__":main()
