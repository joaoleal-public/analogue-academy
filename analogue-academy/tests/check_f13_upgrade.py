"""Actual F10 upgrade/rollback/reapply in disposable v2.5-F09 source and state.
Usage: python tests/check_f13_upgrade.py BASE_ZIP UPDATER_ZIP F13_UPDATE FULL_ZIP ROADMAP_REV5
All local approvals are disposable QA fixtures; no queued later build is started.
"""
import argparse, hashlib, json, sys, tempfile, zipfile
from pathlib import Path
from check_f12_upgrade import run, unpack

def main():
    parser=argparse.ArgumentParser()
    for arg in ('base','updater','bundle','full','roadmap'):parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    base,updater,bundle,full,roadmap=[getattr(args,arg).resolve() for arg in ('base','updater','bundle','full','roadmap')]
    with zipfile.ZipFile(bundle) as z:
        manifest=json.loads(z.read('manifest.json'));update=manifest['update_id'];assert manifest['feature_id']=='F13'
    with zipfile.ZipFile(base) as old,zipfile.ZipFile(full) as new:
        content=[p for p in old.namelist() if p.startswith('analogue-academy/content/')]
        assert len(content)==15 and all(old.read(p)==new.read(p) for p in content)
        for name in ('academy/course.py','academy/store.py','academy/notation.py','static/math.js','static/math.css','static/app.js','static/fonts/DejaVuMathTeXGyre.ttf'):
            assert old.read('analogue-academy/'+name)==new.read('analogue-academy/'+name),name
        assert not any(n.startswith('analogue-academy/data/') for n in new.namelist())
    with tempfile.TemporaryDirectory(prefix='f13-upgrade-') as tmp:
        parent=Path(tmp);unpack(base,parent);unpack(updater,parent)
        app=parent/'analogue-academy';script=parent/'updater/project_update.py'
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from manager.roadmap import read
from academy.store import Store
import sys
r=Registry(Path.cwd())
def change(fid,action,**kw):
    r.change(dict(feature=fid,action=action,confirm=True,revision=r.state["revision"],**kw))
change("F01","settings",settings={"course_port":18761,"open_on_start":False,"backup_on_restart":True})
change("F01","activate",enabled=False)
change("F08","theme",theme="purple")
change("F09","activate",enabled=False)
doc=read(Path(sys.argv[1]));assert doc["revision"]==5
p=r.preview_import(doc,r.state["revision"])
r.import_roadmap({"document":doc,"revision":r.state["revision"],"digest":p["digest"],"confirm":True})
assert "F13" not in r.installed
ids=["F13","F02","F04"];p=r.queue_preview({"features":ids,"revision":r.state["revision"]})
r.queue_change({"action":"approve","features":ids,"revision":r.state["revision"],"digest":p["digest"],"confirm":True})
head=r.state["queue"]["items"][0]
r.queue_change({"action":"prepare","feature":"F13","approval_id":head["approval"]["id"],"revision":r.state["revision"],"confirm":True})
change("F13","start_build")
s=Store(Path("data/progress.sqlite3"));s.note("series","Preserve F13 migration and notes")
s.setting("resume","parallel")
''',str(roadmap)],app)
        data=app/'data';state=data/'manager.json';db=data/'progress.sqlite3'
        prior=state.read_bytes();db_sha=hashlib.sha256(db.read_bytes()).hexdigest();prior_doc=json.loads(prior)
        approval=prior_doc['sync']['features']['F13']['approval'];queue=prior_doc['queue']
        assert approval['scope_hash']=='930d72ba5eda960b0824e4d4fba9366f9c9b6951f5e35cd57bdac4c699a511d9'
        def cli(*args,stdin=None):return run([sys.executable,str(script),*map(str,args),'--project',str(app)],parent,stdin=stdin)
        cli('plan',bundle);assert state.read_bytes()==prior
        cli('apply',bundle,stdin=f'APPLY {update}\n');assert state.read_bytes()==prior
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from academy.theme import effective_theme,DARK_THEMES
from academy.notation import enabled
r=Registry(Path.cwd())
assert r.roadmap["revision"]==6 and set(r.installed)=={"F01","F08","F09","F11","F12","F13"}
assert r.feature("F13")["status"]=="COMPLETE" and not r.feature("F13")["enabled"]
assert r.selected_theme()=="purple" and effective_theme(Path.cwd(),r.data_dir)=="purple"
assert not enabled(Path.cwd(),r.data_dir)
assert not r.feature("F01")["enabled"] and r.feature("F01")["settings"]["course_port"]==18761
assert [x["feature"] for x in r.state["queue"]["items"]]==["F02","F04"]
assert r.snapshot()["queue"]["active"] is None
'''],app)
        migrated=json.loads(state.read_bytes())
        assert migrated['features']==prior_doc['features']
        assert migrated['queue']==queue
        assert migrated['sync']['features']['F13']['approval']==approval
        for fid,entry in prior_doc['sync']['features'].items():
            if fid!='F13':assert migrated['sync']['features'][fid]==entry
        assert migrated['log'][:len(prior_doc['log'])]==prior_doc['log']
        assert any(p.read_bytes()==prior for p in data.glob('backups/registry-*/manager.json'))
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from academy.theme import effective_theme
r=Registry(Path.cwd())
r.change({"feature":"F13","action":"theme","theme":"dark-electric-violet","revision":r.state["revision"],"confirm":True})
assert Registry(Path.cwd()).selected_theme()=="dark-electric-violet"
assert effective_theme(Path.cwd(),r.data_dir)=="dark-electric-violet"
assert r.feature("F08")["settings"]=={"theme":"purple"}
'''],app)
        print('F13 update: promoted approval, remaining queue, Purple fallback, disabled F09, existing settings/notes and registry backup verified.')
        cli('rollback',stdin=f'ROLLBACK {update}\n')
        assert manifest['base_fingerprint'] in cli('status')
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from academy.theme import effective_theme
r=Registry(Path.cwd())
assert "F13" not in r.installed and not r.feature("F13")["enabled"]
assert r.feature("F13")["settings"]=={"theme":"dark-electric-violet"}
assert r.selected_theme()=="purple" and effective_theme(Path.cwd(),r.data_dir)=="purple"
'''],app)
        assert json.loads(state.read_bytes())['queue']==queue
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        dest=parent/'full';dest.mkdir();unpack(full,dest)
        reapply=parent/'reapply.zip';rid=update+'-REAPPLY-TEST'
        run([sys.executable,str(script),'make-bundle','--base',str(app),'--target',str(dest/'analogue-academy'),'--out',str(reapply),'--update-id',rid,'--feature-id','F13','--base-release','2.5-F09','--target-release','2.6-F13','--description','Disposable reviewed F13 reapply verification'],parent)
        cli('apply',reapply,stdin=f'APPLY {rid}\n')
        assert manifest['target_fingerprint'] in cli('status')
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from academy.theme import effective_theme
from academy.notation import enabled
# Direct course prior to opening the manager can resolve the preserved preference.
assert effective_theme(Path.cwd(),Path("data"))=="dark-electric-violet"
r=Registry(Path.cwd())
assert r.feature("F13")["status"]=="COMPLETE" and r.feature("F13")["enabled"]
assert r.selected_theme()=="dark-electric-violet" and not enabled(Path.cwd(),r.data_dir)
assert r.snapshot()["queue"]["active"] is None
'''],app)
        assert json.loads(state.read_bytes())['queue']==queue
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        print('Rollback and reapply: exact source fingerprints, compatible fallback, saved dark choice, queue and database preserved.')
    print('All 15 original content/notation files, original grading/storage/rendering modules and font byte-identical. No learner data shipped.')
if __name__=='__main__':main()
