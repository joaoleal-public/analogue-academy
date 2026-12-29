"""Optional acceptance check: real F10 deployment/rollback on a disposable v2.1 copy.
Usage: python tests/check_f11_upgrade.py BASELINE_ZIP UPDATER_ZIP F11_BUNDLE
Never points at a real learner project.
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


def run(cmd, cwd, stdin=None):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(cmd, cwd=cwd, input=stdin, text=True, capture_output=True,
                            timeout=60, env=env)
    if result.returncode:
        raise RuntimeError(f"Command failed: {cmd}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def main():
    parser = argparse.ArgumentParser()
    for name in ("baseline", "updater", "bundle"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    baseline, updater, bundle = [getattr(args, name).resolve() for name in ("baseline","updater","bundle")]
    with zipfile.ZipFile(bundle) as z:
        manifest = json.loads(z.read("manifest.json"))
        update = manifest["update_id"]
        assert manifest["feature_id"] == "F11"
    with tempfile.TemporaryDirectory(prefix="f11-acceptance-") as tmp:
        parent = Path(tmp)
        # Inputs are the trusted, locally supplied release archives.
        for path in (baseline, updater):
            with zipfile.ZipFile(path) as z:
                z.extractall(parent)
        app = parent/"analogue-academy"
        script = parent/"updater"/"project_update.py"
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry
from academy.store import Store
r=Registry(Path.cwd())
def change(fid,action,**kw):
    r.change(dict(feature=fid,action=action,confirm=True,revision=r.state["revision"],**kw))
change("F01","settings",settings={"course_port":18761,"open_on_start":False,"backup_on_restart":True})
change("F01","activate",enabled=False)
change("F02","planning",note="Preserve test approval")
change("F02","approve",scope_hash=r.catalog["F02"]["scope_hash"])
s=Store(Path("data/progress.sqlite3"));s.note("series","Preserve test progress")
s.setting("resume","parallel")
'''], app)
        registry = app/"data"/"manager.json"; data = app/"data"/"progress.sqlite3"
        old = registry.read_bytes(); db_before = hashlib.sha256(data.read_bytes()).hexdigest()
        print("Original v2.1 learner data, local approval, activation and port seeded.")
        print(run([sys.executable,str(script),"plan",str(bundle),"--project",str(app)], parent).splitlines()[-1])
        assert registry.read_bytes() == old
        run([sys.executable,str(script),"apply",str(bundle),"--project",str(app)],parent,stdin=f"APPLY {update}\n")
        assert registry.read_bytes() == old
        assert hashlib.sha256(data.read_bytes()).hexdigest() == db_before
        print("F10 applied approved F11 update without touching existing user files.")
        run([sys.executable,"-c",'''
import copy
from pathlib import Path
from manager.registry import Registry, read_json
from manager.updater_bridge import overview
from academy.store import Store
r=Registry(Path.cwd())
assert len(r.catalog)==11
assert r.feature("F01")["enabled"] is False
assert r.feature("F01")["settings"]["course_port"]==18761
assert r.feature("F02")["status"]=="APPROVED"
assert "Preserve test approval" in r.handover("F02")
assert r.feature("F11")["status"]=="COMPLETE" and r.installed["F11"]=="1.0.0"
assert overview(Path.cwd())["transactions"][0]["feature_id"]=="F11"
doc=copy.deepcopy(r.roadmap); doc["revision"]+=1
doc["features"].append({"id":"F12","title":"Test only","status":"AWAITING APPROVAL","activation":"not installed",
    "body":"Estimate: 1k tokens.\\nScope: disposable metadata.\\nDependencies: F01."})
v=r.preview_import(doc,r.state["revision"])
r.import_roadmap({"document":doc,"confirm":True,"digest":v["digest"],"revision":v["local_revision"]})
assert r.feature("F12")["approval"] is None
r.change({"feature":"F01","action":"settings","revision":r.state["revision"],"confirm":True,
    "settings":{"course_port":18762,"open_on_start":False,"backup_on_restart":True}})
'''],app)
        changed = registry.read_bytes()
        assert old != changed
        assert hashlib.sha256(data.read_bytes()).hexdigest() == db_before
        run([sys.executable,str(script),"rollback","--project",str(app)],parent,stdin=f"ROLLBACK {update}\n")
        assert registry.read_bytes() == changed
        assert hashlib.sha256(data.read_bytes()).hexdigest() == db_before
        run([sys.executable,"-c",'''
from pathlib import Path
from manager.registry import Registry, read_json
r=Registry(Path.cwd())
assert len(r.catalog)==7
assert r.feature("F01")["settings"]["course_port"]==18762
assert not r.feature("F01")["enabled"]
assert r.feature("F02")["status"]=="APPROVED"
assert "Preserve test approval" in r.handover("F02")
assert "F12" in read_json(r.path)["sync"]["features"]
r.change({"feature":"F01","action":"settings","confirm":True,"revision":r.state["revision"],
          "settings":{"course_port":18763,"open_on_start":False,"backup_on_restart":True}})
assert "F12" in read_json(r.path)["sync"]["features"]
'''],app)
        # F10 status fingerprint identical to baseline (no learner files counted).
        status=run([sys.executable,str(script),"status","--project",str(app)],parent)
        assert manifest["base_fingerprint"] in status
        assert hashlib.sha256(data.read_bytes()).hexdigest() == db_before
        history=json.loads((parent/"analogue-academy.update-history"/"history.json").read_text())
        assert [(x["direction"],x["status"]) for x in history["transactions"]]==[("apply","COMMITTED"),("rollback","COMMITTED")]
        print("F11 migration, F12 test-only import, live settings changes, F10 rollback, v2.1 restart and retained extra metadata verified.")
        print("Original source fingerprint restored, learner SQLite bytes unchanged, F10 history records both committed operations.")


if __name__ == "__main__":
    main()
