"""Actual F10 upgrade/rollback/reapply in disposable v2.4-F12 source and state."""
import argparse, hashlib, json, sys, tempfile, zipfile
from pathlib import Path
from check_f12_upgrade import run, unpack
def main():
    parser=argparse.ArgumentParser()
    for arg in ('base','updater','bundle','full'):parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    base,updater,bundle,full=[getattr(args,arg).resolve() for arg in ('base','updater','bundle','full')]
    with zipfile.ZipFile(bundle) as z:
        manifest=json.loads(z.read('manifest.json'));update=manifest['update_id'];assert manifest['feature_id']=='F09'
    with zipfile.ZipFile(base) as old,zipfile.ZipFile(full) as new:
        content=[p for p in old.namelist() if p.startswith('analogue-academy/content/')]
        assert len(content)==13 and all(old.read(p)==new.read(p) for p in content)
        assert old.read('analogue-academy/academy/store.py')==new.read('analogue-academy/academy/store.py')
        assert not any(n.startswith('analogue-academy/data/') for n in new.namelist())
    with tempfile.TemporaryDirectory(prefix='f09-upgrade-') as tmp:
        parent=Path(tmp);unpack(base,parent);unpack(updater,parent)
        app=parent/'analogue-academy';script=parent/'updater/project_update.py'
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from academy.store import Store
r=Registry(Path.cwd())
def change(fid,action,**kw):
    r.change(dict(feature=fid,action=action,confirm=True,revision=r.state["revision"],**kw))
change("F01","settings",settings={"course_port":18761,"open_on_start":False,"backup_on_restart":True})
change("F01","activate",enabled=False)
change("F08","theme",theme="purple")
ids=["F09","F02","F04"];p=r.queue_preview({"features":ids,"revision":r.state["revision"]})
r.queue_change({"action":"approve","features":ids,"revision":r.state["revision"],"digest":p["digest"],"confirm":True})
head=r.state["queue"]["items"][0]
r.queue_change({"action":"prepare","feature":"F09","approval_id":head["approval"]["id"],"revision":r.state["revision"],"confirm":True})
change("F09","start_build")
s=Store(Path("data/progress.sqlite3"));s.note("series","Preserve F09 migration and notes")
s.setting("resume","parallel")
'''],app)
        data=app/'data';state=data/'manager.json';db=data/'progress.sqlite3'
        prior=state.read_bytes();db_sha=hashlib.sha256(db.read_bytes()).hexdigest();prior_doc=json.loads(prior)
        approval=prior_doc['sync']['features']['F09']['approval'];queue=prior_doc['queue']
        assert approval['scope_hash']=='8333d739e4c0a53c4f22e8ff2b1930e3562a01b4fd762b790b9e04488f6cb1d1'
        def cli(*args,stdin=None):return run([sys.executable,str(script),*map(str,args),'--project',str(app)],parent,stdin=stdin)
        cli('plan',bundle);assert state.read_bytes()==prior
        cli('apply',bundle,stdin=f'APPLY {update}\n');assert state.read_bytes()==prior
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from academy.notation import enabled
r=Registry(Path.cwd())
assert r.roadmap["revision"]==4 and set(r.installed)=={"F01","F08","F09","F11","F12"}
assert r.feature("F09")["status"]=="COMPLETE" and r.feature("F09")["enabled"] and enabled(Path.cwd(),r.data_dir)
assert r.selected_theme()=="purple"
assert not r.feature("F01")["enabled"] and r.feature("F01")["settings"]["course_port"]==18761
assert [x["feature"] for x in r.state["queue"]["items"]]==["F02","F04"]
assert r.snapshot()["queue"]["active"] is None
'''],app)
        migrated=json.loads(state.read_bytes())
        assert migrated['features']==prior_doc['features']
        assert migrated['queue']==queue
        assert migrated['sync']['features']['F09']['approval']==approval
        for fid,entry in prior_doc['sync']['features'].items():
            if fid!='F09':assert migrated['sync']['features'][fid]==entry
        assert migrated['log'][:len(prior_doc['log'])]==prior_doc['log']
        assert any(p.read_bytes()==prior for p in data.glob('backups/registry-*/manager.json'))
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
r=Registry(Path.cwd())
r.change({"feature":"F09","action":"activate","enabled":False,"revision":r.state["revision"],"confirm":True})
assert not Registry(Path.cwd()).feature("F09")["enabled"]
'''],app)
        print('F09 update: promoted approval, remaining queue, Purple, existing manager settings, notes and registry backup verified.')
        cli('rollback',stdin=f'ROLLBACK {update}\n')
        assert manifest['base_fingerprint'] in cli('status')
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
r=Registry(Path.cwd())
assert "F09" not in r.installed and not r.feature("F09")["enabled"]
assert r.feature("F09")["settings"]=={"typesetting":False}
assert r.selected_theme()=="purple"
'''],app)
        assert json.loads(state.read_bytes())['queue']==queue
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        dest=parent/'full';dest.mkdir();unpack(full,dest)
        reapply=parent/'reapply.zip';rid=update+'-REAPPLY-TEST'
        run([sys.executable,str(script),'make-bundle','--base',str(app),'--target',str(dest/'analogue-academy'),'--out',str(reapply),'--update-id',rid,'--feature-id','F09','--base-release','2.4-F12','--target-release','2.5-F09','--description','Disposable reviewed F09 reapply verification'],parent)
        cli('apply',reapply,stdin=f'APPLY {rid}\n')
        assert manifest['target_fingerprint'] in cli('status')
        run([sys.executable,'-c','''
from pathlib import Path
from manager.registry import Registry
from academy.notation import enabled
r=Registry(Path.cwd())
assert r.feature("F09")["status"]=="COMPLETE" and not r.feature("F09")["enabled"]
assert not enabled(Path.cwd(),r.data_dir) and r.selected_theme()=="purple"
assert r.snapshot()["queue"]["active"] is None
'''],app)
        assert json.loads(state.read_bytes())['queue']==queue
        assert hashlib.sha256(db.read_bytes()).hexdigest()==db_sha
        print('Rollback and reapply: exact source fingerprints, disabled preference, queue and database preserved.')
    print('All 13 original curriculum/manifest files and storage module byte-identical. No learner data shipped.')
if __name__=='__main__':main()
