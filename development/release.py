#!/usr/bin/env python3
"""F14, developer-only: checked Git source, local QA and immutable candidate packaging.
No networking, no git push, no credentials. Publication is a separate owner gate.
"""
from __future__ import annotations
import argparse, hashlib, json, os, platform, re, shutil, subprocess, sys
import tempfile, time, zipfile
from pathlib import Path, PurePosixPath
ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "analogue-academy"
sys.path[:0] = [str(ROOT / "updater"), str(APP)]
import project_update as f10
from manager import roadmap
SHA = re.compile(r"[0-9a-f]{40}\Z")
HASH = re.compile(r"[0-9a-f]{64}\Z")
PLAN_PATH = "development/release-plan.json"
RC1_COMMIT = "0e14992cdacb857059a711b3c6145e21d04925ee"
RC1_TREE = "566ebb591fb21eecb46fc22d0b49705ba81b7f06"
RC1_SOURCE = "a7050c94d449bdb7782c681ac77ea9a8eb3af6df679135f479421462dad7777c"
F10_FIXTURE = "development/fixtures/Analogue_Academy_v2.1_F01.zip"
F10_FIXTURE_HASH = "7eff89588ea8f0c50068fa1ea5d26cf14cb86aab9929ce5da90eba6cebc8d347"
EVIDENCE = ("course-python", "updater-python", "circuit-js", "math-js", "theme-js",
            "dark-canvas-js", "manager-js", "roadmap-and-scope", "f14-gate-python", "f10-roundtrip")
PROTECTED = {"data", "backups", "updates", "node_modules", "__pycache__", ".git", ".env",
             "manager.json", ".venv", "venv", "dist", "reports"}
ROOT_FILES = {".gitignore", ".gitattributes", "README.md", "features.json", "Features.txt",
              "Analogue_Academy_Master_Prompt.txt"}
def require(ok, message):
    if not ok: raise ValueError(message)
def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=f10.no_duplicates)
def sha(raw): return hashlib.sha256(raw).hexdigest()
def digest(path): return sha(Path(path).read_bytes())
def checksum_list(paths):
    # Sort exact filename strings, not Path objects: Windows Path ordering is
    # case-insensitive, while POSIX and the manifest use case-sensitive order.
    # Emit canonical UTF-8/LF bytes for independent cross-platform verification.
    return "".join(f"{digest(p)}  {p.name}\n" for p in sorted(paths, key=lambda p: p.name)).encode("utf-8")
def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)+"\n", encoding="utf-8")
def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])
def head(): return git("rev-parse","HEAD").decode().strip()
def source_name(path):
    if path == F10_FIXTURE: return  # one exact, audited source-only historical QA archive
    parts = PurePosixPath(path).parts
    require(parts and not path.startswith("/") and "\\" not in path and all(p not in ("..",".") for p in parts), "Invalid tracked path")
    require(not any(p.casefold() in PROTECTED or p.casefold().startswith(".env.") or "update-history" in p.casefold()
                    or p.casefold().endswith((".sqlite",".sqlite3",".db",".pem",".key",".p12",".zip",".bundle"))
                    for p in parts), "Private/runtime/archive path: "+path)
    if parts[0]=="analogue-academy":
        f10.source_parts("/".join(parts[1:]))
    elif parts[0]=="updater":
        require(path in {"updater/project_update.py","updater/README.md","updater/CHANGELOG.md","updater/VERIFICATION.txt",
                         "updater/Update-Windows.bat","updater/update.sh","updater/tests/test_project_update.py",
                         "updater/tests/test_terminal_ui.py"}, "Unknown updater file: "+path)
    elif len(parts)==1:
        require(path in ROOT_FILES, "Unexpected root file: "+path)
    else:
        require(parts[0]=="development" or parts[:2]==(".github","workflows") or path==".github/pull_request_template.md", "Unexpected development path: "+path)
def tree(commit):
    require(bool(SHA.fullmatch(commit)), "Commit must be a full SHA")
    result={}
    for entry in git("ls-tree","-r","-z",commit).split(b"\0"):
        if not entry: continue
        meta, raw=entry.split(b"\t",1); mode, typ, obj=meta.decode().split()
        name=raw.decode("utf-8")
        source_name(name)
        require(typ=="blob" and mode in ("100644","100755"), "Not a regular Git file: "+name)
        require(name.casefold() not in {p.casefold() for p in result}, "Case collision")
        result[name]=(mode,obj)
    return result
def export(commit, location):
    location.mkdir(parents=True,exist_ok=False)
    for name,(mode,obj) in tree(commit).items():
        p=location / name; p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(git("cat-file","blob",obj))
        if mode=="100755": p.chmod(0o755)
def resolve_base(plan, commit):
    # In CI require the actual published RC1 commit, not a same-tree PR
    # parent or an arbitrary ancestor. A local mirror may have different
    # commit metadata but must contain the exact mirrored tree.
    require(plan["base_tree"]==RC1_TREE and plan["base_fingerprint"]==RC1_SOURCE
            and plan["base_release"]=="v2.7-F14-rc1", "Incorrect published RC1 baseline")
    rows = git("log","--format=%H %T",commit).decode().splitlines()
    if RC1_COMMIT + " " + RC1_TREE in rows:
        require(commit!=RC1_COMMIT,"Candidate must follow RC1")
        return RC1_COMMIT
    require(os.environ.get("GITHUB_ACTIONS")!="true","Published RC1 commit/tree missing from hosted ancestry")
    matches=[row.split()[0] for row in rows if row.split()[1]==RC1_TREE]
    require(len(matches)==1 and matches[0]!=commit,"Exact local RC1 mirror not uniquely ancestral")
    return matches[0]
def reviewed(commit):
    require(commit==head(), "Must review the checked-out exact commit")
    require(not git("status","--porcelain","--untracked-files=all").strip(), "Dirty or untracked working tree")
    plan=read_json(ROOT/PLAN_PATH)
    require(set(plan)=={"feature_id","approved_revision","scope_sha256","approval_reference","base_tree",
                        "base_release","base_fingerprint","target_release","update_id","allowed_changes",
                        "baseline_archive_sha256","updater_archive_sha256","repository","release_notes_sha256"},
            "Invalid release plan fields")
    require(plan["feature_id"]=="F14" and plan["approved_revision"]==10, "Only current F14 approval is authorised")
    require(plan["repository"]=="joaoleal-public/analogue-academy","Unapproved repository")
    require(plan["target_release"]=="v2.7-F14-rc2" and plan["update_id"]=="v2.7-F14-rc2","Unapproved release ID")
    require(bool(plan["approval_reference"]) and all(HASH.fullmatch(plan[k]) for k in ("scope_sha256","base_fingerprint","baseline_archive_sha256","updater_archive_sha256","release_notes_sha256")),"Missing approval/hash")
    require(sha((ROOT/"development/approved-scope.txt").read_bytes())==plan["scope_sha256"],"Approval snapshot hash mismatch")
    doc=roadmap.read(ROOT/"features.json")
    cat=roadmap.catalog(doc)
    require(doc["revision"]>=plan["approved_revision"] and cat["F14"]["scope_hash"]==plan["scope_sha256"],"Approved scope changed")
    require(cat["F15"]["development_status"]=="AWAITING APPROVAL","F15 not authorised")
    require((ROOT/"Features.txt").read_bytes()==roadmap.render(doc).encode(),"Generated roadmap differs")
    require(digest(ROOT/"development/RELEASE_NOTES.md")==plan["release_notes_sha256"],"Release notes changed")
    require(digest(ROOT/F10_FIXTURE)==F10_FIXTURE_HASH,"Historical F10 test fixture hash mismatch")
    with zipfile.ZipFile(ROOT/F10_FIXTURE) as z:
        require(len(z.namelist())==45 and len(set(z.namelist()))==45,"Historical source archive inventory mismatch")
        for item in z.infolist():
            require(item.filename.startswith("analogue-academy/") and not item.is_dir() and (item.external_attr>>16)&0o170000 in (0,0o100000),"Unsafe historical fixture")
            f10.source_parts(item.filename.removeprefix("analogue-academy/"))
    base=resolve_base(plan,commit)
    old,new=tree(base),tree(commit)
    changed=sorted(k for k in set(old)|set(new) if old.get(k)!=new.get(k))
    require(changed==sorted(set(plan["allowed_changes"])) and len(plan["allowed_changes"])==len(changed),"Diff differs from approved explicit path list")
    app_allow = {"analogue-academy/Features.txt", "analogue-academy/docs/F14.md",
                 "analogue-academy/manager/features.json", "analogue-academy/manager/installed.json",
                 "analogue-academy/manager/registry.py", "analogue-academy/manager/assets/manager.js",
                 "analogue-academy/tests/test_manager.py", "analogue-academy/tests/test_roadmap.py",
                 "analogue-academy/tests/test_f14_registration.py", "analogue-academy/tests/check_manager_browser.py",
                 "analogue-academy/tests/test_manager_ui.js"}
    require(all(old.get(k)==new.get(k) for k in set(old)|set(new)
                if k.startswith("updater/") or
                (k.startswith("analogue-academy/") and k not in app_allow)),
            "F14 RC2 cannot modify unrelated runtime, curriculum or updater")
    require((APP/"manager/features.json").read_bytes()==(ROOT/"features.json").read_bytes()
            and (APP/"Features.txt").read_bytes()==(ROOT/"Features.txt").read_bytes(),
            "Bundled catalogue differs from public projection")
    installed=read_json(APP/"manager/installed.json")["features"]
    require(installed["F14"]["installed"] is True and installed["F14"]["scope_hash"]==plan["scope_sha256"]
            and "F15" not in installed, "Invalid local F14 registration")
    return plan,doc
def run(argv,cwd,timeout=240,extra_env=None):
    env=dict(os.environ,PYTHONPATH=str(cwd),PYTHONDONTWRITEBYTECODE="1",
             PYTHONUTF8="1",PYTHONIOENCODING="utf-8")
    env.update(extra_env or {})
    t=time.monotonic()
    p=subprocess.run(argv,cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
    raw=p.stdout.decode("utf-8","replace")
    print(raw[-16000:] if p.returncode else raw[-1600:],flush=True)
    require(p.returncode==0,"Test failed: "+str(argv))
    return {"status":"passed","seconds":round(time.monotonic()-t,2),"output_sha256":sha(p.stdout),"output_tail":raw[-1200:]}
def bundle_roundtrip(base,target,out,plan):
    old=f10.source_inventory(base); new=f10.source_inventory(target)
    require(f10.fingerprint(old)==plan["base_fingerprint"],"Exact F10 baseline mismatch")
    full=out/(plan["target_release"]+"-full.zip")
    delta=out/(plan["target_release"]+"-update.zip")
    with zipfile.ZipFile(full,"x",zipfile.ZIP_DEFLATED) as z:
        for path in sorted(new): z.write(target/path,"analogue-academy/"+path)
    with zipfile.ZipFile(full) as z:
        require(sorted(z.namelist())==["analogue-academy/"+x for x in sorted(new)],"Full archive inventory mismatch")
        require(all(sha(z.read("analogue-academy/"+p))==h for p,h in new.items()),"Full archive hash mismatch")
    manifest=f10.make_bundle(base,target,delta,update_id=plan["update_id"],feature_id=plan["feature_id"],
        base_release=plan["base_release"],target_release=plan["target_release"],
        description="F14 RC2 installation registration; no F15",
        supplied_validation="Candidate; see validation report shipped alongside archive.")
    require(manifest["base_fingerprint"]==plan["base_fingerprint"] and manifest["target_fingerprint"]==f10.fingerprint(new),"Fingerprint mismatch")
    require(f10.projected(old,manifest["changes"])==new,"Delta projection mismatch")
    with tempfile.TemporaryDirectory(prefix="f14-roundtrip-") as temp:
        clone=Path(temp)/"analogue-academy"; shutil.copytree(base,clone)
        fixture = r'''
from pathlib import Path
from manager.registry import Registry
from academy.store import Store
r=Registry(Path.cwd())
p=r.queue_preview({"features":["F02","F04"],"revision":r.state["revision"]})
r.queue_change({"action":"approve","features":["F02","F04"],"revision":r.state["revision"],"digest":p["digest"],"confirm":True})
r.change({"feature":"F08","action":"theme","theme":"purple","confirm":True,"revision":r.state["revision"]})
s=Store(Path("data/progress.sqlite3"));s.note("series","synthetic QA only")
s.setting("resume","parallel")
'''
        run([sys.executable,"-c",fixture],clone)
        db=clone/"data/progress.sqlite3"; registry=clone/"data/manager.json"
        state={p:digest(p) for p in (db,registry)}
        f10.plan(clone,manifest)
        require(all(digest(p)==h for p,h in state.items()),"Preview mutated data")
        for confirmation in ("WRONG",):
            try: f10.apply_bundle(clone,delta,confirmation=confirmation,stopped=True)
            except f10.UpdateError: pass
            else: raise ValueError("Bad confirmation applied")
        journal=f10.apply_bundle(clone,delta,confirmation="APPLY "+plan["update_id"],stopped=True)
        require(journal["status"]=="COMMITTED" and f10.source_inventory(clone)==new,"Actual apply failed")
        require(all(digest(p)==h for p,h in state.items()),"Apply mutated learner data")
        # Reconciliation intentionally records only the installed F14 entry.
        # The F10 apply itself is still byte-preserving for every learner file.
        before=read_json(registry)
        run([sys.executable,"-c",'''from pathlib import Path
from manager.registry import Registry
r=Registry(Path.cwd())
assert [i["feature"] for i in r.state["queue"]["items"]]==["F02","F04"]
assert r.selected_theme()=="purple"
assert r.dependency_met("F14")
assert r.feature("F14")["status"]=="COMPLETE" and not r.feature("F14")["enabled"]
assert r.feature("F15")["status"]=="AWAITING APPROVAL" and r.feature("F15")["approval"] is None
assert "F15" not in r.installed
'''],clone)
        after=read_json(registry)
        require(digest(db)==state[db] and before["features"]==after["features"]
                and before["queue"]==after["queue"],"Reconciliation changed progress or prior approvals")
        require(all(after["sync"]["features"][k]==v for k,v in before["sync"]["features"].items() if k!="F14")
                and after["log"][:len(before["log"])]==before["log"],"Reconciliation altered prior settings or history")
        require(any(digest(p)==state[registry] for p in (clone/"data/backups").rglob("manager.json")),
                "Original registry not backed up")
        post_reconcile=digest(registry)
        history=f10.history_root(clone)
        require((history/"CHANGELOG.md").is_file() and any(history.rglob("backup.json")),"Backup/changelog missing")
        # A conflicting edit must prevent rollback, not overwrite it.
        p=clone/"docs/F14.md"; original=p.read_bytes(); p.write_bytes(original+b"\nconflict")
        try: f10.rollback(clone,confirmation="ROLLBACK "+plan["update_id"],stopped=True)
        except f10.UpdateError: pass
        else: raise ValueError("Conflicting rollback accepted")
        p.write_bytes(original)
        rolled=f10.rollback(clone,confirmation="ROLLBACK "+plan["update_id"],stopped=True)
        require(rolled["status"]=="COMMITTED" and f10.source_inventory(clone)==old,"Actual rollback failed")
        require(digest(db)==state[db] and digest(registry)==post_reconcile,"Rollback mutated learner data")
        # Actual app HTTP API and manager reopen, with preserved queue.
        run([sys.executable,"-c",'''from pathlib import Path
from manager.registry import Registry
from academy.server import make_server
import threading,urllib.request
r=Registry(Path.cwd())
assert [i["feature"] for i in r.state["queue"]["items"]]==["F02","F04"]
assert r.selected_theme()=="purple"
assert not r.dependency_met("F14") and r.feature("F14")["status"]=="COMPLETE"
assert r.feature("F15")["approval"] is None
s=make_server(0,Path("data/progress.sqlite3"));t=threading.Thread(target=s.serve_forever);t.start()
try:
    with urllib.request.urlopen(f"http://127.0.0.1:{s.server_port}/") as response: assert response.status==200
finally:s.shutdown();s.server_close();t.join()
'''],clone)
    return manifest
def validate(commit,out,browser):
    plan,doc=reviewed(commit); out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="f14-ci-") as temp:
        area=Path(temp); export(resolve_base(plan,commit),area/"base"); export(commit,area/"target")
        base=area/"base/analogue-academy"; target=area/"target/analogue-academy"; updater=area/"target/updater"
        checks={"roadmap-and-scope":{"status":"passed"}}
        cmds={"f14-gate-python":([sys.executable,"-m","unittest","discover","-s",".","-p","test_*.py"],area/"target/development"),
              "course-python":([sys.executable,"-m","unittest","discover","-s","tests","-p","test_*.py"],target),
              "updater-python":([sys.executable,"-m","unittest","discover","-s","tests","-p","test_*.py"],updater),
              "circuit-js":(["node","tests/test_circuits.js"],target),"math-js":(["node","tests/test_math_client.js"],target),
              "theme-js":(["node","tests/test_theme_client.js"],target),"dark-canvas-js":(["node","tests/test_dark_canvas.js"],target),
              "manager-js":([sys.executable,"tests/check_manager_ui.py"],target)}
        for name,(argv,cwd) in cmds.items():
            extra={"ANALOGUE_BASELINE_ZIP":str(area/"target"/F10_FIXTURE)} if name=="updater-python" else {}
            checks[name]=run(argv,cwd,extra_env=extra)
        if browser:
            for name in ("check_f09_browser.py","check_f13_browser.py"):
                checks[name]=run([sys.executable,"tests/"+name],target,timeout=360)
        else: checks["rendered-browser"]={"status":"not-run","reason":"Browser unavailable or optional smoke not enabled; no rendered claim."}
        m=bundle_roundtrip(base,target,out,plan); checks["f10-roundtrip"]={"status":"passed","base":m["base_fingerprint"],"target":m["target_fingerprint"]}
    report={"schema":1,"commit":commit,"platform":platform.system(),"scope_sha256":plan["scope_sha256"],
            "roadmap_revision":doc["revision"],"checks":checks,"ci":os.environ.get("GITHUB_ACTIONS")=="true",
            "run_id":os.environ.get("GITHUB_RUN_ID",""),"run_attempt":os.environ.get("GITHUB_RUN_ATTEMPT","")}
    write_json(out/"validation.json",report)
    shutil.copyfile(ROOT/"development/RELEASE_NOTES.md",out/"RELEASE_NOTES.md")
    release_manifest={"schema":1,"feature_id":"F14","release":plan["target_release"],"commit":commit,
                      "base_commit":resolve_base(plan,commit),"base_release":plan["base_release"],"base_fingerprint":m["base_fingerprint"],
                      "target_fingerprint":m["target_fingerprint"],"approved_revision":plan["approved_revision"],
                      "scope_sha256":plan["scope_sha256"],"roadmap_revision":doc["revision"],"candidate":True,
                      "files":{p.name:digest(p) for p in sorted(out.iterdir())}}
    write_json(out/"release-manifest.json",release_manifest)
    (out/"SHA256SUMS.txt").write_bytes(checksum_list(out.iterdir()))
    verify_candidate(out,plan,commit,platform.system())
    print("Validated candidate",release_manifest["target_fingerprint"],flush=True)
def verify_candidate(folder,plan,commit,system,run_id=None,attempt=None):
    manifest=read_json(folder/"release-manifest.json")
    report=read_json(folder/"validation.json")
    require(manifest["candidate"] is True and manifest["commit"]==commit and manifest["release"]==plan["target_release"] and manifest["feature_id"]=="F14","Candidate identity mismatch")
    require(manifest["base_fingerprint"]==plan["base_fingerprint"] and manifest["scope_sha256"]==plan["scope_sha256"],"Candidate scope/baseline mismatch")
    require(report["commit"]==commit and report["platform"]==system and report["scope_sha256"]==plan["scope_sha256"],"Report identity mismatch")
    require(all(report["checks"].get(k,{}).get("status")=="passed" for k in EVIDENCE),"Missing or failed required test")
    if run_id is not None:
        require(report["ci"] is True and report["run_id"]==run_id and report["run_attempt"]==attempt,"Report is not from this validated CI attempt")
    files={plan["target_release"]+"-full.zip",plan["target_release"]+"-update.zip","validation.json","RELEASE_NOTES.md"}
    require(set(manifest["files"])==files and {p.name for p in folder.iterdir()}==files|{"release-manifest.json","SHA256SUMS.txt"},"Unexpected candidate inventory")
    require(all(digest(folder/n)==d for n,d in manifest["files"].items()),"Candidate file checksum mismatch")
    require(digest(folder/"RELEASE_NOTES.md")==plan["release_notes_sha256"],"Notes mismatch")
    expected=checksum_list(folder/n for n in files|{"release-manifest.json"})
    require((folder/"SHA256SUMS.txt").read_bytes()==expected,"Checksum list mismatch")
    actual=f10.source_inventory(APP)
    require(f10.fingerprint(actual)==manifest["target_fingerprint"],"Candidate target does not match checked-out source")
    with zipfile.ZipFile(folder/(plan["target_release"]+"-full.zip")) as z:
        require(sorted(z.namelist())==["analogue-academy/"+x for x in sorted(actual)],"Full archive inventory changed")
        require(all(sha(z.read("analogue-academy/"+p))==h for p,h in actual.items()),"Full archive source hash changed")
    with f10.Bundle(folder/(plan["target_release"]+"-update.zip")) as bundle:
        require(bundle.manifest["base_fingerprint"]==manifest["base_fingerprint"] and bundle.manifest["target_fingerprint"]==manifest["target_fingerprint"] and bundle.manifest["feature_id"]==plan["feature_id"] and bundle.manifest["update_id"]==plan["update_id"],"Bundle identity mismatch")
    return manifest
def publish_gate(context,linux,windows,out=None):
    plan,_=reviewed(context["commit"])
    require(context["event"]=="workflow_dispatch" and context["ref"]=="refs/heads/main","Not manual main-branch dispatch")
    require(context["repository"]==plan["repository"] and context["owner"]==context["actor"]==context["triggering_actor"]==plan["repository"].split("/")[0],"Not owner-controlled")
    require(context["ci_enabled"]=="true" and context["release_enabled"]=="true","Billing/release gates disabled")
    require(context["confirmation"]=="PUBLISH "+plan["target_release"]+" "+context["commit"] and context["notes_sha256"]==plan["release_notes_sha256"],"Exact commit/notes confirmation required")
    require(bool(re.fullmatch(r"[0-9]+",context["run_id"])) and bool(re.fullmatch(r"[0-9]+",context["attempt"])),"Missing CI run identity")
    a=verify_candidate(linux,plan,context["commit"],"Linux",context["run_id"],context["attempt"])
    b=verify_candidate(windows,plan,context["commit"],"Windows",context["run_id"],context["attempt"])
    require(a["target_fingerprint"]==b["target_fingerprint"],"OS package fingerprints differ")
    if out is not None:
        out.mkdir(parents=True,exist_ok=False)
        for name in (plan["target_release"]+"-full.zip",plan["target_release"]+"-update.zip","RELEASE_NOTES.md"):
            shutil.copyfile(linux/name,out/name)
        for system,folder in (("linux",linux),("windows",windows)):
            for name in ("validation.json","release-manifest.json","SHA256SUMS.txt"):
                shutil.copyfile(folder/name,out/(system+"-"+name))
        publication=dict(a,ci_run_id=context["run_id"],ci_run_attempt=context["attempt"],
                         review_confirmation=context["confirmation"],notes_sha256=context["notes_sha256"],
                         files={p.name:digest(p) for p in sorted(out.iterdir())})
        write_json(out/"release-manifest.json",publication)
        (out/"SHA256SUMS.txt").write_bytes(checksum_list(out.iterdir()))
    print("Owner-reviewed local gate passed (publication is separate).")
def main():
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("verify")
    p=sub.add_parser("validate"); p.add_argument("--out",type=Path,required=True); p.add_argument("--browser",action="store_true")
    p=sub.add_parser("publish-gate"); p.add_argument("--linux",type=Path,required=True); p.add_argument("--windows",type=Path,required=True); p.add_argument("--out",type=Path)
    args=parser.parse_args()
    if args.action=="verify":
        plan,doc=reviewed(head()); print("Verified F14",plan["scope_sha256"],"roadmap",doc["revision"])
    elif args.action=="validate": validate(head(),args.out.resolve(),args.browser)
    else:
        names={"commit":"GITHUB_SHA","event":"GITHUB_EVENT_NAME","ref":"GITHUB_REF","repository":"GITHUB_REPOSITORY",
               "owner":"GITHUB_REPOSITORY_OWNER","actor":"GITHUB_ACTOR","triggering_actor":"GITHUB_TRIGGERING_ACTOR",
               "ci_enabled":"F14_CI_ENABLED","release_enabled":"F14_RELEASE_ENABLED","confirmation":"F14_CONFIRMATION",
               "notes_sha256":"F14_NOTES_SHA256","run_id":"GITHUB_RUN_ID","attempt":"GITHUB_RUN_ATTEMPT"}
        publish_gate({k:os.environ.get(v,"") for k,v in names.items()},args.linux,args.windows,args.out)
if __name__=="__main__":
    try: main()
    except (ValueError,f10.UpdateError,subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError) as exc:
        print("REFUSED:",exc,file=sys.stderr); sys.exit(1)
