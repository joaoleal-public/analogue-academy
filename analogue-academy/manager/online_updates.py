"""F15: read-only public release discovery, verified staging and manual F10 handoff.

No network until explicit configuration; no source mutation, credentials or application.
"""
from __future__ import annotations

import copy
import hashlib
import http.client
import json
import os
import re
import runpy
import ssl
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import roadmap
from .registry import write_json_atomic, now, Rejected

REPO = "joaoleal-public/analogue-academy"
REPO_ID = "1515959252"
WEB = "https://github.com/" + REPO + "/releases"
FEED = "https://api.github.com/repos/" + REPO + "/releases?per_page=20"
ASSET_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
F10_HASH = "801122bf71d4f8099a23e6a5895f18036b276304203602e5174e0c91eaefcba5"
DECLARED_RELEASE = "v2.8-F15-rc1"
HASH = re.compile(r"[0-9a-f]{64}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
TAG = re.compile(r"v(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?-F(\d{2,3})(?:-rc(\d{1,4}))?\Z")
META_LIMIT = 256 * 1024
FEED_LIMIT = 1024 * 1024
ZIP_LIMIT = 32 * 1024 * 1024
TTL = 15 * 60
MAX_CANDIDATES = 6
REQUIRED_CHECKS = {"course-python", "updater-python", "circuit-js", "math-js", "theme-js",
                   "dark-canvas-js", "manager-js", "roadmap-and-scope", "f14-gate-python", "f10-roundtrip"}
DEFAULT = {"repository": "", "enabled": False, "on_launch": False, "prerelease": False}
MANUAL = "Open the trusted GitHub release page in your browser and use the standalone F10 updater. For a different baseline, back up first; obtain the reviewed sequential bundle or a separate full installation, never overwrite custom source."


class UpdateProblem(ValueError):
    """Fixed, safe user-facing messages; never expose raw HTTP URLs/errors."""


def need(ok, message):
    if not ok:
        raise UpdateProblem(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def json_data(raw):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=roadmap.pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError):
        raise UpdateProblem("Malformed or unsupported release JSON.") from None


def version_key(tag):
    m = TAG.fullmatch(tag) if isinstance(tag, str) else None
    need(m, "Unsupported release version format.")
    a,b,c,f,rc = m.groups()
    return int(a),int(b),int(c or 0),int(f),rc is None,int(rc or 0)


def valid_hash(value):
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def linked(path):
    try:
        st = path.lstat()
        return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)
    except FileNotFoundError:
        return False


def safe_local(path, *, folder=False):
    need(not linked(path), "Linked or redirected local update storage is refused.")
    if path.exists():
        need(path.is_dir() if folder else path.is_file(), "Unexpected local update storage type.")


def exact_url(url, host):
    try:
        u = urlsplit(url)
        need(u.scheme == "https" and u.netloc == host and not u.fragment,
             "Refused untrusted or insecure release URL.")
        return u
    except (TypeError, ValueError):
        raise UpdateProblem("Refused malformed release URL.") from None


def asset_redirect(url):
    try:
        u = urlsplit(url)
        exact_url(url, u.hostname)
        need(u.hostname in ASSET_HOSTS and
             re.fullmatch(r"/github-production-release-asset(?:-[a-z0-9]+)?/" + REPO_ID + r"/[A-Za-z0-9._-]+", u.path),
             "Refused unexpected GitHub asset redirect.")
        return url
    except (TypeError, ValueError):
        raise UpdateProblem("Refused untrusted release asset redirect.") from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PublicHTTP:
    """One exact API endpoint and exact asset URL; no auth, proxy credentials or cookies."""
    def __init__(self):
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect(),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def get(self, url, limit, *, asset=False, expected_size=None, types=(), sink=None):
        if asset:
            exact_url(url, "github.com")
            need(url.startswith(WEB + "/download/"), "Untrusted release asset path.")
        else:
            need(url == FEED, "Untrusted release feed.")
        end = time.monotonic() + 15
        h = hashlib.sha256()
        size = 0
        data = bytearray() if sink is None else None
        try:
            for i in range(2):
                req = urllib.request.Request(url, headers={
                    "User-Agent": "Analogue-Academy-F15/1.0",
                    "Accept": "application/octet-stream" if asset else "application/vnd.github+json",
                    "Accept-Encoding": "identity"}, method="GET")
                try:
                    response = self.opener.open(req, timeout=5)
                except urllib.error.HTTPError as e:
                    code = e.code
                    location = e.headers.get("Location")
                    rate = e.headers.get("X-RateLimit-Remaining") == "0" or bool(e.headers.get("Retry-After"))
                    e.close()
                    if asset and i == 0 and code in (301,302,303,307,308) and location:
                        url = asset_redirect(location)
                        continue
                    if code == 429 or code == 403 and rate:
                        raise UpdateProblem("GitHub rate limit reached. Try later or use manual download.")
                    if code in (401,403,404):
                        raise UpdateProblem("Public release access denied or unavailable. No login attempted.")
                    if 300 <= code < 400:
                        raise UpdateProblem("Untrusted or repeated redirect refused.")
                    raise UpdateProblem("GitHub service returned an error. Use manual download or retry later.")
                with response:
                    need(response.status == 200 and response.geturl() == url, "Unexpected release response or redirect.")
                    need(response.headers.get("Content-Encoding","identity").lower() == "identity", "Encoded release response refused.")
                    kind = response.headers.get_content_type()
                    need(kind in types, "Unexpected release asset content type.")
                    length = response.headers.get("Content-Length")
                    if length is not None:
                        need(length.isdigit() and int(length) <= limit and
                             (expected_size is None or int(length) == expected_size), "Oversized or inconsistent response length.")
                    while True:
                        need(time.monotonic() < end, "Release request timed out.")
                        piece = response.read(min(65536,limit-size+1))
                        if not piece: break
                        size += len(piece)
                        need(size <= limit, "Release response exceeds its bounded size.")
                        h.update(piece)
                        if sink is None: data.extend(piece)
                        else: sink.write(piece)
                    need(expected_size is None or expected_size == size, "Incomplete or inconsistent asset download.")
                    need(length is None or int(length)==size, "Interrupted release response.")
                    return (bytes(data) if data is not None else None, h.hexdigest(), size)
        except UpdateProblem:
            raise
        except (OSError, ValueError, urllib.error.URLError, TimeoutError, EOFError, http.client.HTTPException):
            raise UpdateProblem("Offline, TLS or interrupted network request. No source was changed.") from None
        raise UpdateProblem("Untrusted redirect refused.")


def checked_asset(release, name, limit):
    rows = [a for a in release["assets"] if isinstance(a,dict) and a.get("name")==name]
    need(len(rows)==1, "Missing or duplicate required release asset: " + name)
    a=rows[0]; digest=a.get("digest")
    need(isinstance(digest,str) and digest.startswith("sha256:") and valid_hash(digest[7:]),
         "Missing GitHub SHA-256 asset digest: " + name)
    need(type(a.get("size")) is int and 0<a["size"]<=limit and a.get("state")=="uploaded",
         "Invalid or oversized released asset: "+name)
    url=WEB+"/download/"+release["tag_name"]+"/"+name
    need(a.get("browser_download_url")==url, "Unexpected release asset URL.")
    return {"name":name,"size":a["size"],"sha256":digest[7:],"url":url}


def feed_rows(raw, prerelease):
    rows=json_data(raw)
    need(isinstance(rows,list) and len(rows)<=20, "Malformed or oversized release listing.")
    eligible=[]; seen=set()
    for r in rows:
        need(isinstance(r,dict) and type(r.get("draft")) is bool and type(r.get("prerelease")) is bool,
             "Malformed release entry.")
        if r["draft"] or (r["prerelease"] and not prerelease): continue
        tag=r.get("tag_name")
        if not isinstance(tag,str) or not TAG.fullmatch(tag): continue
        need(r["prerelease"] == bool(TAG.fullmatch(tag)[5]), "Release channel conflicts with version.")
        need(tag not in seen and r.get("html_url")==WEB+"/tag/"+tag, "Duplicate or untrusted release identity.")
        seen.add(tag)
        stamp=r.get("published_at")
        try:
            published=datetime.fromisoformat(stamp.replace("Z","+00:00"))
            need(published.tzinfo is not None and published<=datetime.now(timezone.utc), "Invalid release publication date.")
        except (ValueError,TypeError,AttributeError):
            raise UpdateProblem("Invalid release publication date.") from None
        need(isinstance(r.get("assets"),list) and len(r["assets"])<=40, "Invalid release assets.")
        eligible.append(r)
    return sorted(eligible,key=lambda r:version_key(r["tag_name"]),reverse=True)


def validate_manifest(m, tag):
    need(isinstance(m,dict) and type(m.get("schema")) is int and m["schema"]==1, "Unsupported published release manifest.")
    needed={"schema","feature_id","release","commit","base_commit","base_release","base_fingerprint",
            "target_fingerprint","approved_revision","scope_sha256","roadmap_revision","candidate","files",
            "ci_run_id","ci_run_attempt","review_confirmation","notes_sha256"}
    need(set(m)==needed and m["candidate"] is True and m["release"]==tag, "Missing owner-reviewed publication evidence.")
    feature=m["feature_id"]
    need(isinstance(feature,str) and re.fullmatch(r"F\d{2,3}",feature) and TAG.fullmatch(tag) is not None and feature=="F"+TAG.fullmatch(tag)[4], "Release feature identity conflict.")
    for key in ("base_fingerprint","target_fingerprint","scope_sha256","notes_sha256"):
        need(valid_hash(m[key]), "Invalid published checksum.")
    need(m["base_fingerprint"]!=m["target_fingerprint"] and version_key(m["base_release"])<version_key(tag), "Stale or invalid release baseline.")
    need(all(isinstance(m[k],str) and COMMIT.fullmatch(m[k]) for k in ("commit","base_commit")), "Invalid commit evidence.")
    need(all(type(m[k]) is int and 1<=m[k]<=2**31-1 for k in ("approved_revision","roadmap_revision")) and
         m["approved_revision"]<=m["roadmap_revision"], "Invalid approved roadmap revision.")
    need(all(isinstance(m[k],str) and re.fullmatch(r"[0-9]{1,24}",m[k]) for k in ("ci_run_id","ci_run_attempt")) and
         m["review_confirmation"]=="PUBLISH "+tag+" "+m["commit"], "Invalid review or CI evidence.")
    names={tag+"-full.zip",tag+"-update.zip","RELEASE_NOTES.md"} | {p+"-"+n for p in ("linux","windows") for n in ("validation.json","release-manifest.json","SHA256SUMS.txt")}
    files=m["files"]
    need(isinstance(files,dict) and set(files) in (names,names|{"features.json"}) and all(valid_hash(v) for v in files.values())
         and files["RELEASE_NOTES.md"]==m["notes_sha256"], "Unexpected published asset inventory.")
    return m


def validate_report(doc,m,system):
    need(isinstance(doc,dict) and doc.get("schema")==1 and doc.get("ci") is True
         and doc.get("platform")==system and doc.get("commit")==m["commit"]
         and doc.get("scope_sha256")==m["scope_sha256"] and doc.get("roadmap_revision")==m["roadmap_revision"]
         and doc.get("run_id")==m["ci_run_id"] and doc.get("run_attempt")==m["ci_run_attempt"],
         "Hosted validation identity does not match release.")
    checks=doc.get("checks")
    need(isinstance(checks,dict) and len(checks)<=35 and
         all(isinstance(checks.get(k),dict) and checks[k].get("status")=="passed" for k in REQUIRED_CHECKS),
         "Release validation missing or failed.")
    rt=checks["f10-roundtrip"]
    need(rt.get("base")==m["base_fingerprint"] and rt.get("target")==m["target_fingerprint"],"F10 validation fingerprint mismatch.")
    result={}
    for key,val in checks.items():
        need(isinstance(key,str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",key) and isinstance(val,dict)
             and val.get("status") in ("passed","not-run"),"Invalid validation check.")
        result[key]={"status":val["status"],"detail":str(val.get("reason",val.get("output_tail","")))[:1000]}
    return result


class LocalF10:
    """Reuse the reviewed, pinned local F10 implementation, read-only functions only."""
    def __init__(self, root):
        self.root=Path(root)
        self.folder=self.root.parent/"updater"; self.script=self.folder/"project_update.py"
        try:
            raw=self.trusted_bytes()
            # Run only the hash-verified local file, not any downloaded code.
            # A private temporary copy binds the exact verified bytes; no imports from the release.
            with tempfile.TemporaryDirectory(prefix="aa-f10-readonly-") as tmp:
                trusted=Path(tmp)/"project_update.py";trusted.write_bytes(raw)
                self.f=SimpleNamespace(**runpy.run_path(str(trusted),run_name="aa_f10_readonly"))
        except (OSError,ValueError):
            raise UpdateProblem("Reviewed standalone F10 unavailable. Use manual updater.") from None

    def trusted_bytes(self):
        safe_local(self.folder,folder=True);safe_local(self.script)
        try:
            with self.script.open("rb") as f: raw=f.read(512*1024+1)
        except OSError:
            raise UpdateProblem("Reviewed standalone F10 unavailable. Use manual updater.") from None
        need(sha(raw)==F10_HASH,"F10 is not the reviewed v1.1.0 source. Use manual updater.")
        return raw

    def current(self):
        try:
            self.trusted_bytes()
            fp=self.f.fingerprint(self.f.source_inventory(self.root))
            history=self.f.history_root(self.root)
            self.f.require_no_pending(history)
            committed=[j for j in self.f.read_journals(history) if j["status"]=="COMMITTED"]
            if committed:
                last=self.f.summarize(committed[-1])
                return {"fingerprint":fp,"release":last["target_release"] if last["after_fingerprint"]==fp else None,
                        "identity":"F10 journal" if last["after_fingerprint"]==fp else "Source differs from recorded release"}
            return {"fingerprint":fp,"release":DECLARED_RELEASE,"identity":"Declared full installation; exact fingerprint required"}
        except (OSError,ValueError,self.f.UpdateError):
            raise UpdateProblem("F10 source/history is invalid or recovery is pending. Inspect standalone updater.") from None

    def preview(self,path,m):
        try:
            self.trusted_bytes()
            self.f.require_no_pending(self.f.history_root(self.root))
            with self.f.Bundle(path) as b:
                v=b.manifest
                need(all(v[k]==m[k] for k in ("feature_id","base_release","base_fingerprint","target_fingerprint"))
                     and v["update_id"]==v["target_release"]==m["release"],"Bundle/release identity conflict.")
                self.f.plan(self.root,v)
                return {"changes":[{k:c[k] for k in ("path","op","before","after","size")} for c in v["changes"]],
                        "description":v["description"],"update_id":v["update_id"]}
        except (OSError,ValueError,self.f.UpdateError,RuntimeError,zipfile.BadZipFile,EOFError) as e:
            if isinstance(e,UpdateProblem): raise
            raise UpdateProblem("F10 preview refused the archive or local source. No source was changed.") from None


class OnlineUpdates:
    """Independent, bounded local settings and a single staged bundle; no registry mutation."""
    def __init__(self, registry, *, http=None, f10=None):
        self.registry=registry; self.root=registry.root; self.data=registry.data_dir
        self.http=http; self.f10=f10; self.lock=threading.Lock()
        self.path=self.data/"software-updates.json"
        self.stage=self.root.parent/(self.root.name+".online-updates")
        self.config=dict(DEFAULT); self.last_success=None; self.last_result="Online checking is disabled."
        self.candidate=None; self.verified=None; self.checked_at=0; self.busy=False
        self.current={"release":DECLARED_RELEASE,"fingerprint":None,"identity":"Not checked"}
        self.config_error=False
        if not self.available: return
        try:
            safe_local(self.path)
            if self.path.exists():
                with self.path.open("rb") as f: doc=json_data(f.read(16385))
                need(isinstance(doc,dict) and set(doc)=={"schema","config","last_success","last_result"} and doc["schema"]==1, "Invalid update settings.")
                self.config=self.validate_config(doc["config"])
                need(doc["last_success"] is None or isinstance(doc["last_success"],str) and len(doc["last_success"])<=40,"Invalid update timestamp.")
                need(isinstance(doc["last_result"],str) and len(doc["last_result"])<=400,"Invalid update result.")
                self.last_success=doc["last_success"];self.last_result=doc["last_result"]
        except (OSError,ValueError,TypeError,KeyError):
            self.config=dict(DEFAULT);self.config_error=True;self.last_result="Invalid update settings; offline fallback. Explicitly save new settings."
        try: self.current=self.local().current()
        except UpdateProblem as e: self.last_result=str(e)

    @property
    def available(self):
        return ("F15" in self.registry.installed and self.registry.feature("F15")["status"]=="COMPLETE"
                and self.registry.dependency_met("F14"))

    @staticmethod
    def validate_config(c):
        need(isinstance(c,dict) and set(c)==set(DEFAULT) and c["repository"] in ("",REPO) and
             all(type(c[k]) is bool for k in ("enabled","on_launch","prerelease")), "Invalid update configuration.")
        need(not c["enabled"] or c["repository"]==REPO,"Configure the authorised public repository first.")
        need(not c["on_launch"] or c["enabled"],"Launch checking requires online checking.")
        return dict(c)

    def save(self):
        safe_local(self.path)
        write_json_atomic(self.path,{"schema":1,"config":self.config,"last_success":self.last_success,
                                     "last_result":self.last_result[:400]})

    def view(self):
        return copy.deepcopy({"available":self.available,"settings":self.config,"current":self.current,
                              "last_success":self.last_success,"message":self.last_result,"candidate":self.candidate,
                              "verified":self.verified,"busy":self.busy,"repository":REPO,"release_page":WEB})

    def local(self):
        if self.f10 is None: self.f10=LocalF10(self.root)
        return self.f10

    def network(self):
        need(self.available and self.config["enabled"] and self.config["repository"]==REPO,"Online updates are disabled.")
        if self.http is None: self.http=PublicHTTP()
        return self.http

    def get_asset(self,r,name,expected=None,limit=META_LIMIT,sink=None):
        a=checked_asset(r,name,limit)
        need(expected is None or a["sha256"]==expected,"Release manifest and GitHub asset digest differ.")
        types=("application/octet-stream","application/zip","application/x-zip-compressed") if name.endswith(".zip") else ("application/octet-stream","application/json","text/plain","text/markdown")
        raw,digest,size=self.network().get(a["url"],limit,asset=True,expected_size=a["size"],types=types,sink=sink)
        need(digest==a["sha256"] and size==a["size"],"Release asset SHA-256 or size mismatch.")
        return raw,a

    def listing(self):
        raw,_,_=self.network().get(FEED,FEED_LIMIT,types=("application/json","application/vnd.github+json"))
        return feed_rows(raw,self.config["prerelease"])

    def manifest(self,r):
        raw,a=self.get_asset(r,"release-manifest.json")
        m=validate_manifest(json_data(raw),r["tag_name"])
        return m,a

    def scope_guard(self,m):
        fid=m["feature_id"]
        entry=self.registry.state["features"].get(fid,{})
        approval=entry.get("approval") if entry.get("status") in ("APPROVED","IN PROGRESS","COMPLETE") else None
        for row in self.registry.state["queue"]["items"]:
            if row["feature"]==fid: approval=row["approval"]
        need(not approval or approval.get("scope_hash")==m["scope_sha256"],"Release conflicts with a locked local feature scope. Review separately.")

    def check(self):
        self.candidate=None;self.verified=None; self.checked_at=0
        self.network()
        self.current=self.local().current()
        rows=self.listing()
        mismatched=[];errors=[]
        for r in rows[:MAX_CANDIDATES]:
            tag=r["tag_name"]
            current=self.current["release"]
            if current and version_key(tag)<=version_key(current): continue
            try:
                m,a=self.manifest(r)
                if (m["base_fingerprint"]!=self.current["fingerprint"] or
                        m["base_release"]!=current):
                    mismatched.append(tag);continue
                self.scope_guard(m)
                _,bundle= self.get_asset_spec(r,m,tag+"-update.zip")
                notes,_=self.get_asset(r,"RELEASE_NOTES.md",m["notes_sha256"])
                reports={}
                for osname in ("Linux","Windows"):
                    name=osname.lower()+"-validation.json"
                    raw,_=self.get_asset(r,name,m["files"][name])
                    reports[osname]=validate_report(json_data(raw),m,osname)
                self.candidate={"manifest":m,"manifest_sha256":a["sha256"],"bundle":bundle,
                                "prerelease":r["prerelease"],"published_at":r["published_at"],
                                "notes":notes.decode("utf-8"),"validation":reports,
                                "release_page":WEB+"/tag/"+tag}
                self.checked_at=time.monotonic()
                self.last_success=now();self.last_result="Compatible reviewed release found. Review before downloading."
                return
            except (UpdateProblem, UnicodeError) as e:
                errors.append(str(e) if isinstance(e,UpdateProblem) else "Invalid release notes encoding.")
        if errors: raise UpdateProblem(errors[0])
        self.last_success=now()
        self.last_result=("No compatible next update for this exact source. Available newer releases require another baseline. "+MANUAL
                          if mismatched else "No newer eligible reviewed release in the selected channel.")

    def get_asset_spec(self,r,m,name):
        a=checked_asset(r,name,ZIP_LIMIT)
        need(a["sha256"]==m["files"][name],"Bundle digest differs from release manifest.")
        return None,a

    def selected(self,body):
        c=self.candidate
        need(c and time.monotonic()-self.checked_at<=TTL and body.get("release")==c["manifest"]["release"] and
             body.get("manifest_sha256")==c["manifest_sha256"],"Review a fresh exact release before this action.")
        need(self.config["enabled"] and (not c["prerelease"] or self.config["prerelease"]),"Release channel disabled.")
        return c

    def fresh(self,c):
        rows=self.listing()
        r=next((x for x in rows if x["tag_name"]==c["manifest"]["release"]),None)
        need(r is not None and r["prerelease"]==c["prerelease"],"Release removed or channel changed. Check again.")
        m,a=self.manifest(r)
        need(m==c["manifest"] and a["sha256"]==c["manifest_sha256"],"Release changed since review. Check again.")
        installed=self.local().current()
        need(installed["fingerprint"]==m["base_fingerprint"] and installed["release"]==m["base_release"],"Local source changed. Check again.")
        self.scope_guard(m)
        return r,m

    def staged_path(self):
        safe_local(self.stage,folder=True)
        self.stage.mkdir(mode=0o700,parents=False,exist_ok=True)
        p=self.stage/"verified-update.zip";safe_local(p)
        return p

    def download(self,body):
        c=self.selected(body);r,m=self.fresh(c)
        self.verified=None
        dest=self.staged_path()
        name=self.stage/".download.part"
        safe_local(name)
        if name.exists(): name.unlink()  # fixed, exclusively owned interrupted staging file
        try:
            with name.open("xb") as stream:
                _,a=self.get_asset(r,c["bundle"]["name"],c["bundle"]["sha256"],ZIP_LIMIT,sink=stream)
                stream.flush();os.fsync(stream.fileno())
            need(a==c["bundle"],"Release asset changed since review.")
            preview=self.local().preview(Path(name),m)
            safe_local(dest);os.replace(name,dest)
            self.verified={"release":m["release"],"sha256":a["sha256"],"path":str(dest),"preview":preview}
            self.last_result="Download checked and F10 preview passed. Nothing installed."
        finally:
            if os.path.exists(name): os.unlink(name)

    def handoff(self,body):
        c=self.selected(body);v=self.verified
        need(v and v["release"]==c["manifest"]["release"] and body.get("sha256")==v["sha256"],"Review a verified download first.")
        path=self.staged_path()
        with path.open("rb") as f: raw=f.read(ZIP_LIMIT+1)
        need(len(raw)==c["bundle"]["size"] and sha(raw)==v["sha256"],"Staged file changed. Download again.")
        self.scope_guard(c["manifest"])
        preview=self.local().preview(path,c["manifest"])
        need(preview==v["preview"],"F10 preview changed. Download again.")
        self.last_result="Handoff prepared. Close course and manager; run standalone F10 Preview and Apply, confirm APPLY "+preview["update_id"]+"."
        return ("Save lesson work and stop the managed course if running. Close course and Feature Manager, including its terminal.\n"
                "Open standalone updater: "+str(self.root.parent/"updater")+"\n"
                "Select Preview update bundle and choose: "+str(path)+"\n"
                "Review, select Apply update bundle, and type APPLY "+preview["update_id"]+".\n"
                "Reopen Feature Manager after committed installation. Nothing has been applied by F15.")

    def preview_roadmap(self,body):
        c=self.selected(body);r,m=self.fresh(c)
        need("features.json" in m["files"],"No standalone roadmap asset in this release. Use private F11 import.")
        raw,a=self.get_asset(r,"features.json",m["files"]["features.json"])
        doc=roadmap.decode(raw)
        # A private authoritative registry must not be replaced by a public projection.
        shipped=roadmap.read(self.root/"manager/features.json")
        need(roadmap.digest(self.registry.roadmap)==roadmap.digest(shipped),
             "Private or customised roadmap retained. Use separate private F11 import.")
        result=self.registry.preview_import(doc,self.registry.state["revision"])
        need(not result["identical"] and doc["revision"]>self.registry.roadmap["revision"],"Stale roadmap asset.")
        return {"source":c["release_page"],"asset_sha256":a["sha256"],"preview":result,
                "message":"Preview only. Download this public roadmap manually and use F11 confirmation; no approval or installation."}

    def operate(self,body):
        need(self.available,"F15 is not installed with F14.")
        need(body.get("confirm") is True,"Explicit confirmation required.")
        if not self.lock.acquire(blocking=False): raise UpdateProblem("An update operation is already running.")
        self.busy=True
        try:
            action=body.get("action")
            if action=="configure":
                self.config=self.validate_config(body.get("settings"))
                self.candidate=None;self.verified=None;self.checked_at=0
                self.last_result="Settings saved; no network request made."
            elif action=="check": self.check()
            elif action=="download": self.download(body)
            elif action=="handoff": return {"handoff":self.handoff(body)}
            elif action=="roadmap": return {"roadmap":self.preview_roadmap(body)}
            else: raise UpdateProblem("Unknown online update operation.")
            return {}
        except (UpdateProblem,OSError,ValueError,TypeError,KeyError,RecursionError) as e:
            self.last_result=str(e)[:400] if isinstance(e,UpdateProblem) else "Update operation refused. Use manual F10 workflow."
            if body.get("action") in ("check","download"): self.verified=None
            raise UpdateProblem(self.last_result) from None
        finally:
            self.busy=False
            try: self.save()
            finally: self.lock.release()

    def launch_check(self):
        if self.available and self.config["enabled"] and self.config["on_launch"]:
            def once():
                try: self.operate({"action":"check","confirm":True})
                except (ValueError,OSError): pass
            threading.Thread(target=once,name="F15 launch check",daemon=True).start()
