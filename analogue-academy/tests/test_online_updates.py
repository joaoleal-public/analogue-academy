"""F15 deterministic public release fixtures; no real release or feature publication."""
import copy
import hashlib
import io
import json
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from manager import online_updates as u, roadmap, build_queue
from manager.registry import Registry
from academy.store import Store

ROOT=Path(__file__).resolve().parents[1]
UPDATER=ROOT.parent/"updater"/"project_update.py"
def raw(doc): return json.dumps(doc).encode()
def digest(data): return hashlib.sha256(data).hexdigest()


class FixtureHTTP:
    def __init__(self): self.assets={}; self.rows=[]; self.calls=[]; self.fail=None; self.tamper=None
    def get(self,url,limit,*,asset=False,expected_size=None,types=(),sink=None):
        self.calls.append(url)
        if self.fail: raise u.UpdateProblem(self.fail)
        value=self.assets[url] if asset else raw(self.rows)
        if url==self.tamper: value=value[:-1]+b"!"
        if len(value)>limit: raise u.UpdateProblem("Oversized fixture response.")
        if sink is not None: sink.write(value)
        return (value if sink is None else None,digest(value),len(value))
    def add(self,r,name,value):
        url=u.WEB+"/download/"+r["tag_name"]+"/"+name
        self.assets[url]=value
        a={"name":name,"size":len(value),"state":"uploaded","digest":"sha256:"+digest(value),"browser_download_url":url}
        r["assets"].append(a)
        return a


class OnlineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.area=Path(self.temp.name);self.root=self.area/"analogue-academy"
        shutil.copytree(ROOT,self.root,ignore=shutil.ignore_patterns("data","__pycache__","*.pyc"))
        (self.area/"updater").mkdir();shutil.copyfile(UPDATER,self.area/"updater/project_update.py")
        self.registry=Registry(self.root);self.local=u.LocalF10(self.root)
        self.http=FixtureHTTP();self.updates=u.OnlineUpdates(self.registry,http=self.http,f10=self.local)
        self.base=self.local.current()
        self.target=self.area/"target";shutil.copytree(self.root,self.target,ignore=shutil.ignore_patterns("data","__pycache__"))
        (self.target/"README.md").write_bytes((self.target/"README.md").read_bytes()+b"\nDisposable fixture change only.\n")
        self.db=self.root/"data/progress.sqlite3";store=Store(self.db);store.note("series","synthetic F15");store.setting("resume","parallel")
        self.before=self.registry.path.read_bytes();self.progress=self.db.read_bytes()
    def configure(self,pre=False,launch=False):
        self.updates.operate({"action":"configure","confirm":True,"settings":{"repository":u.REPO,"enabled":True,"on_launch":launch,"prerelease":pre}})
    def fixture(self,tag="v99.1-F99",pre=False,*,wrong=False,roadmap_doc=None):
        bundle=self.area/(tag+".zip")
        f=self.local.f
        bm=f.make_bundle(self.root,self.target,bundle,update_id=tag,feature_id="F99",base_release=self.base["release"],target_release=tag,description="Synthetic fixture; not a release",supplied_validation="Tests only")
        m={"schema":1,"feature_id":"F99","release":tag,"commit":"a"*40,"base_commit":"b"*40,"base_release":bm["base_release"],"base_fingerprint":("c"*64 if wrong else bm["base_fingerprint"]),"target_fingerprint":bm["target_fingerprint"],"approved_revision":26,"roadmap_revision":27,"scope_sha256":"d"*64,"candidate":True,"ci_run_id":"123","ci_run_attempt":"1","review_confirmation":"PUBLISH "+tag+" "+"a"*40,"notes_sha256":digest(b"<script>alert(1)</script> inert fixture"),"files":{}}
        r={"tag_name":tag,"html_url":u.WEB+"/tag/"+tag,"draft":False,"prerelease":pre,"published_at":"2020-01-01T00:00:00Z","assets":[]}
        values={tag+"-update.zip":bundle.read_bytes(),tag+"-full.zip":b"fixture not downloaded","RELEASE_NOTES.md":b"<script>alert(1)</script> inert fixture"}
        for platform in ("Linux","Windows"):
            checks={k:{"status":"passed"} for k in u.REQUIRED_CHECKS}
            checks["f10-roundtrip"].update(base=m["base_fingerprint"],target=m["target_fingerprint"])
            checks["rendered-browser"]={"status":"not-run","reason":"Fixture limitation"}
            v={"schema":1,"platform":platform,"commit":m["commit"],"scope_sha256":m["scope_sha256"],"roadmap_revision":27,"ci":True,"run_id":"123","run_attempt":"1","checks":checks}
            values[platform.lower()+"-validation.json"]=raw(v)
            values[platform.lower()+"-release-manifest.json"]=b"unused fixture evidence"
            values[platform.lower()+"-SHA256SUMS.txt"]=b"unused fixture evidence"
        if roadmap_doc is not None: values["features.json"]=roadmap_doc
        for n,b in values.items():self.http.add(r,n,b);m["files"][n]=digest(b)
        self.http.add(r,"release-manifest.json",raw(m))
        self.http.rows.append(r)
        return r,m,bundle
    def check(self):return self.updates.operate({"action":"check","confirm":True})
    def select(self,action,**kw):
        c=self.updates.candidate
        return self.updates.operate({"action":action,"confirm":True,"release":c["manifest"]["release"],"manifest_sha256":c["manifest_sha256"],**kw})
    def test_offline_opt_in_and_persistence(self):
        self.assertFalse(self.updates.view()["settings"]["enabled"]);self.updates.launch_check()
        self.assertEqual(self.http.calls,[])
        with self.assertRaises(u.UpdateProblem):self.check()
        with self.assertRaises(u.UpdateProblem):self.updates.operate({"action":"configure","confirm":False,"settings":dict(u.DEFAULT)})
        with self.assertRaises(u.UpdateProblem):self.updates.operate({"action":"configure","confirm":True,"settings":dict(u.DEFAULT,enabled=True,repository="evil/repo")})
        self.configure(pre=True,launch=True)
        self.assertEqual(self.http.calls,[])
        reopened=u.OnlineUpdates(self.registry,http=self.http,f10=self.local)
        self.assertTrue(reopened.config["prerelease"]);self.assertTrue(reopened.config["on_launch"])
        with patch.object(u.threading,"Thread") as t:
            reopened.launch_check();t.return_value.start.assert_called_once()
        self.assertEqual(self.before,self.registry.path.read_bytes())
    def test_stable_default_and_prerelease(self):
        r,_,_=self.fixture("v99.1-F99-rc1",True)
        d=copy.deepcopy(r);d["draft"]=True;d["tag_name"]="v99.2-F99-rc1";self.http.rows.append(d)
        self.configure();self.check();self.assertIsNone(self.updates.candidate)
        self.assertEqual(self.http.calls,[u.FEED])
        self.configure(pre=True);self.check();self.assertTrue(self.updates.candidate["prerelease"])
        self.assertIn("Fixture limitation",str(self.updates.candidate["validation"]))
        self.configure();self.fixture();self.check();self.assertFalse(self.updates.candidate["prerelease"])
    def test_verify_handoff_and_real_f10_roundtrip(self):
        self.fixture();self.configure();self.check()
        self.assertIn("<script>",self.updates.candidate["notes"])
        with self.assertRaises(u.UpdateProblem):self.select("handoff",sha256="0"*64)
        self.select("download");v=self.updates.verified;path=Path(v["path"])
        self.assertTrue(path.is_file());self.assertNotIn(self.root,path.parents)
        self.assertEqual(self.before,self.registry.path.read_bytes());self.assertEqual(self.progress,self.db.read_bytes())
        self.assertEqual(self.base,self.local.current())
        with self.assertRaises(u.UpdateProblem):self.select("handoff",sha256="0"*64)
        h=self.select("handoff",sha256=v["sha256"])["handoff"]
        self.assertIn("APPLY v99.1-F99",h)
        f=self.local.f
        with self.assertRaises(f.UpdateError):f.apply_bundle(self.root,path,confirmation="WRONG",stopped=True)
        j=f.apply_bundle(self.root,path,confirmation="APPLY v99.1-F99",stopped=True)
        self.assertEqual(j["status"],"COMMITTED");self.assertEqual(self.local.current()["release"],"v99.1-F99")
        self.assertEqual(self.progress,self.db.read_bytes());self.assertEqual(self.before,self.registry.path.read_bytes())
        self.assertTrue((f.history_root(self.root)/"CHANGELOG.md").is_file())
        self.assertTrue(any(f.history_root(self.root).rglob("backup.json")))
        j=f.rollback(self.root,confirmation="ROLLBACK v99.1-F99",stopped=True)
        self.assertEqual(j["status"],"COMMITTED");self.assertEqual(self.local.current()["fingerprint"],self.base["fingerprint"])
        self.assertEqual(self.before,self.registry.path.read_bytes())
    def test_wrong_base_or_source_change(self):
        self.fixture(wrong=True);self.configure();self.check();self.assertIsNone(self.updates.candidate);self.assertIn("baseline",self.updates.last_result)
        self.http.rows=[];self.fixture("v99.2-F99");self.check()
        file=self.root/"README.md";file.write_bytes(file.read_bytes()+b"conflict")
        with self.assertRaises(u.UpdateProblem):self.select("download")
        self.assertIsNone(self.updates.verified)
    def test_corrupt_changed_and_stale(self):
        r,m,_=self.fixture();self.configure();self.check()
        self.http.tamper=u.WEB+"/download/"+m["release"]+"/"+m["release"]+"-update.zip"
        with self.assertRaises(u.UpdateProblem):self.select("download")
        self.assertIsNone(self.updates.verified)
        self.assertFalse((self.updates.stage/".download.part").exists())
        self.http.tamper=None;self.select("download")
        v=self.updates.verified;Path(v["path"]).write_bytes(b"corrupt")
        with self.assertRaises(u.UpdateProblem):self.select("handoff",sha256=v["sha256"])
        self.updates.checked_at-=u.TTL+1
        with self.assertRaises(u.UpdateProblem):self.select("download")
    def test_missing_asset_digest_invalid_schema_and_network(self):
        r,m,_=self.fixture();self.configure()
        a=next(a for a in r["assets"] if a["name"]=="release-manifest.json")
        old=a["digest"];a["digest"]=None
        with self.assertRaises(u.UpdateProblem):self.check()
        a["digest"]=old
        url=a["browser_download_url"];m["schema"]=2;value=raw(m);self.http.assets[url]=value;a.update(size=len(value),digest="sha256:"+digest(value))
        with self.assertRaises(u.UpdateProblem):self.check()
        for error in ("GitHub rate limit reached.","Public release access denied.","Offline or interrupted network."):
            self.http.fail=error
            with self.assertRaises(u.UpdateProblem):self.check()
        self.assertEqual(self.before,self.registry.path.read_bytes())
    def test_f11_guard(self):
        d=copy.deepcopy(self.registry.roadmap);d["revision"]+=1;d["appendix"]+="\nDisposable metadata only."
        self.fixture(roadmap_doc=roadmap.encoded(d).encode());self.configure();self.check()
        out=self.select("roadmap")["roadmap"]
        self.assertEqual(out["preview"]["roadmap_revision"],d["revision"]);self.assertEqual(self.before,self.registry.path.read_bytes())
        self.registry.roadmap=copy.deepcopy(d)
        with self.assertRaises(u.UpdateProblem):self.select("roadmap")
    def test_failed_or_wrong_review_and_untrusted_url(self):
        r,m,_=self.fixture();self.configure()
        a=next(a for a in r["assets"] if a["name"]=="RELEASE_NOTES.md")
        a["browser_download_url"]="https://example.com/notes"
        with self.assertRaises(u.UpdateProblem):self.check()
        self.assertIsNone(self.updates.candidate)
    def test_queue_and_locked_scope_guard(self):
        d=copy.deepcopy(self.registry.roadmap);d["revision"]+=1
        d["features"].append({"id":"F99","title":"Synthetic fixture proposal","body":"Estimate: 1k tokens; 1 min; €0 runtime API cost.\nScope: disposable.\nDependencies: F01.","status":"AWAITING APPROVAL","activation":"not installed"})
        p=self.registry.preview_import(d,self.registry.state["revision"])
        self.registry.import_roadmap({"document":d,"revision":p["local_revision"],"digest":p["digest"],"confirm":True})
        p=self.registry.queue_preview({"features":["F99","F04"],"revision":self.registry.state["revision"]})
        self.registry.queue_change({"action":"approve","features":["F99","F04"],"revision":p["revision"],"digest":p["digest"],"confirm":True})
        prior=copy.deepcopy(self.registry.state)
        self.fixture();self.configure()
        with self.assertRaisesRegex(u.UpdateProblem,"locked local feature scope"):self.check()
        self.assertEqual(self.registry.state,prior)
    def test_live_request_refuses_bad_redirect_and_size(self):
        for url in ("http://release-assets.githubusercontent.com/github-production-release-asset/"+u.REPO_ID+"/x",
                    "https://release-assets.githubusercontent.com.evil/github-production-release-asset/"+u.REPO_ID+"/x",
                    "https://release-assets.githubusercontent.com/github-production-release-asset/42/x",
                    "https://user@release-assets.githubusercontent.com/github-production-release-asset/"+u.REPO_ID+"/x"):
            with self.subTest(url=url),self.assertRaises(u.UpdateProblem):u.asset_redirect(url)
        self.assertTrue(u.asset_redirect("https://release-assets.githubusercontent.com/github-production-release-asset-2e65be/"+u.REPO_ID+"/abc?x=temporary"))
        h=u.PublicHTTP()
        for code,header in ((403,"X-RateLimit-Remaining"),(429,"Retry-After"),(401,""),(503,"")):
            msg=Message()
            if header:msg[header]="0" if code==403 else "1"
            with patch.object(h.opener,"open",side_effect=urllib.error.HTTPError(u.FEED,code,"fixture",msg,None)):
                with self.assertRaises(u.UpdateProblem):h.get(u.FEED,5,types=("application/json",))
        class Response(io.BytesIO):
            status=200
            def geturl(self):return u.FEED
        response=Response(b"123456");response.headers=Message();response.headers["Content-Type"]="application/json"
        with patch.object(h.opener,"open",return_value=response),self.assertRaises(u.UpdateProblem):h.get(u.FEED,5,types=("application/json",))
        with self.assertRaises(u.UpdateProblem):u.json_data(b'{"x":1,"x":2}')
if __name__=="__main__":unittest.main()
