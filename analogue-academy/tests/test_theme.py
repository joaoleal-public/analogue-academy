"""F08 palette, local persistence, API and approval safety (no browser dependency)."""
import copy
import hashlib
import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from academy import theme
from academy.server import make_server as course_server
from manager.registry import Registry, read_json, write_json_atomic
from manager.server import make_server as manager_server

ROOT = Path(__file__).resolve().parents[1]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def tokens(path, purple):
    """Resolve actual CSS semantic variables in the two root selectors."""
    values = {}
    paths = [ROOT / "static/theme.css", ROOT / path]
    for file in paths:
        for selector, block in re.findall(r'(:root(?:\[data-theme="purple"\])?)\s*\{([^{}]*)\}', file.read_text()):
            if "[" in selector and not purple:
                continue
            values.update((key, val.strip()) for key, val in re.findall(r"(--[a-z-]+)\s*:\s*([^;]+)", block))
    def resolve(name, visited=()):
        if not name.startswith("--"): return name
        if name in visited: raise ValueError("CSS variable cycle")
        value=values[name]
        ref=re.fullmatch(r"var\((--[a-z-]+)\)", value)
        return resolve(ref[1], (*visited,name)) if ref else value
    return resolve


def luminance(color):
    h=color.lstrip("#")
    if len(h)==3: h="".join(x*2 for x in h)
    channels=[int(h[i:i+2],16)/255 for i in (0,2,4)]
    linear=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in channels]
    return sum(a*b for a,b in zip(linear,(.2126,.7152,.0722)))


def contrast(fg,bg):
    a,b=sorted((luminance(fg),luminance(bg)))
    return (b+.05)/(a+.05)


# Text and essential control pairs selected from the actual rules, not a raw
# palette-to-palette matrix. Decorative edges and inactive/disabled controls
# are deliberately not asserted to be essential contrast boundaries.
COURSE_TEXT=[
 ("ink","bg"),("ink","white"),("muted","bg"),("muted","white"),("muted","metric-surface"),
 ("white","nav"),("nav-text","nav"),("nav-muted","nav"),("nav-module","nav"),
 ("nav-number","nav"),("nav-number","nav-selected"),("nav-success","nav"),("nav-success","nav-selected"),
 ("white","nav-selected"),("brand-ink","brand-surface"),("accent","white"),("accent","bg"),
 ("accent","accent-light"),("white","accent"),("white","danger"),("neutral-text","neutral-surface"),
 ("amber","warning-surface"),("hero-text","hero-surface"),("ink","hero-surface"),("accent","hero-surface"),
 ("week-text","week-surface"),("workflow-text","workflow-surface"),("ink","workflow-surface"),
 ("body-text","white"),("formula-text","formula-surface"),("label-text","white"),
 ("grade-text","white"),("incorrect-text","white"),("success-text","success-surface"),
 ("success-tag-text","success-tag-surface"),("partial-text","partial-surface"),("failure-text","failure-surface"),
 ("check-text","check-surface"),("lab-tab-text","white"),("lab-selected-text","lab-selected-surface"),
 ("control-text","white"),("code-text","code-surface"),("ink","metric-surface"),
 ("#28584b","hero-surface"),("#28584b","schematic-surface"),
]
COURSE_UI=[
 ("control-border","white"),("secondary-border","white"),("focus","white"),("focus","bg"),
 ("input-focus","white"),("nav-focus","nav"),("nav-focus","nav-selected"),
 ("correct-border","white"),("incorrect-border","white"),("lab-selected-border","lab-selected-surface"),
 ("nav-progress","nav-track"),("#356657","hero-surface"),("#356657","schematic-surface"),
]
MANAGER_TEXT=[
 ("ink","bg"),("ink","card"),("ink","list-selected"),("sub","bg"),("sub","card"),
 ("sub","list-selected"),("sub","inset-surface"),("navy","card"),("navy","secondary-hover"),
 ("white","accent"),("white","primary-hover"),("accent","card"),("accent","soft"),
 ("accent","list-selected"),("white","navy"),("brand-sub","navy"),("nav-sub","navy"),
 ("mark-text","mark-surface"),("pill-text","pill-surface"),("green","greenbg"),
 ("amber","amberbg"),("red","redbg"),("red","card"),("alert-text","amberbg"),
 ("notice-text","notice-surface"),("ink","inset-surface"),
]
MANAGER_UI=[("control-border","card"),("control-border","bg"),("focus","card"),("focus","bg")]


class ColourTests(unittest.TestCase):
    def assert_pairs(self,path,purple,pairs,minimum):
        resolve=tokens(path,purple)
        for foreground,background in pairs:
            fg=resolve(foreground if foreground.startswith("#") else "--"+foreground)
            bg=resolve(background if background.startswith("#") else "--"+background)
            with self.subTest(theme="purple" if purple else "original",fg=foreground,bg=background):
                self.assertGreaterEqual(contrast(fg,bg),minimum,
                    f"{foreground} {fg} on {background} {bg}: {contrast(fg,bg):.3f} < {minimum}")
    def test_course_normal_text_contrast(self):
        for purple in (False,True): self.assert_pairs("static/style.css",purple,COURSE_TEXT,4.5)
    def test_manager_normal_text_contrast(self):
        for purple in (False,True): self.assert_pairs("manager/assets/manager.css",purple,MANAGER_TEXT,4.5)
    def test_essential_controls_and_keyboard_focus(self):
        for purple in (False,True):
            self.assert_pairs("static/style.css",purple,COURSE_UI,3)
            self.assert_pairs("manager/assets/manager.css",purple,MANAGER_UI,3)
        self.assert_pairs("static/style.css",True,[("active-indicator","nav-selected"),("active-indicator","nav"),("hero-line","hero-surface")],3)
        self.assert_pairs("manager/assets/manager.css",True,[("active-indicator","card"),("selection-line","list-selected")],3)
    def test_five_palette_roles_and_shared_base(self):
        for path in ("static/style.css","manager/assets/manager.css"):
            r=tokens(path,True)
            expected={"aa-page":"#F4EFFA","aa-ink":"#2F184B","aa-action":"#532B88",
                      "aa-highlight":"#9B72CF","aa-lavender":"#C8B1E4"}
            for role,value in expected.items(): self.assertEqual(r("--"+role).upper(),value)
            self.assertEqual(r("--bg").upper(),expected["aa-page"])
            self.assertEqual(r("--ink").upper(),expected["aa-ink"])
            self.assertEqual(r("--accent").upper(),expected["aa-action"])


class ThemeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.data=Path(self.temp.name)
        self.r=Registry(ROOT,self.data)
    def tearDown(self):
        self.temp.cleanup()
    def change(self, choice, **kw):
        body={"feature":"F08","action":"theme","theme":choice,
              "revision":self.r.state["revision"],"confirm":True,**kw}
        return self.r.change(body)
    def test_default_and_reversal_persist(self):
        self.assertEqual(self.r.selected_theme(),"original")
        self.assertEqual(self.r.feature("F08")["settings"],{"theme":"original"})
        self.assertFalse(self.r.feature("F08")["enabled"])
        self.assertEqual(theme.effective_theme(ROOT,self.data),"original")
        self.change("purple")
        self.assertEqual(theme.effective_theme(ROOT,self.data),"purple")
        self.assertTrue(self.r.feature("F08")["enabled"])
        self.r=Registry(ROOT,self.data)
        self.assertEqual(self.r.selected_theme(),"purple")
        self.change("original")
        self.r=Registry(ROOT,self.data)
        self.assertEqual(self.r.selected_theme(),"original")
        self.assertFalse(self.r.feature("F08")["enabled"])
    def test_invalid_confirmation_and_activation_guard(self):
        before=self.r.path.read_bytes()
        for choice,kw in [("dark",{}),([],{}),("purple",{"confirm":False}),("purple",{"revision":-1})]:
            with self.assertRaises(ValueError): self.change(choice,**kw)
        with self.assertRaises(ValueError):
            self.r.change({"feature":"F08","action":"activate","enabled":True,"confirm":True,"revision":self.r.state["revision"]})
        self.assertEqual(self.r.path.read_bytes(),before)
        self.assertEqual(theme.effective_theme(ROOT,self.data),"original")
    def test_fail_closed_for_uninstalled_missing_and_corrupt_state(self):
        self.change("purple")
        p=self.data/"fake-project";(p/"manager").mkdir(parents=True)
        manifest=read_json(ROOT/"manager/installed.json");manifest["features"].pop("F08")
        write_json_atomic(p/"manager/installed.json",manifest)
        self.assertEqual(theme.effective_theme(p,self.data),"original")
        self.assertEqual(theme.effective_theme(ROOT,self.data/"missing"),"original")
        self.r.path.write_text("invalid json")
        self.assertEqual(theme.effective_theme(ROOT,self.data),"original")
    def test_write_failure_does_not_change_live_preference(self):
        before=self.r.path.read_bytes()
        with patch("manager.registry.write_json_atomic",side_effect=OSError("test I/O failure")):
            with self.assertRaises(OSError): self.change("purple")
        self.assertEqual(self.r.path.read_bytes(),before)
        self.assertEqual(self.r.selected_theme(),"original")
    def test_approval_and_F12_installed_scope(self):
        self.assertEqual(self.r.catalog["F08"]["scope_hash"],
            "b0f19d8a1c4934e78d8c8b76428477be4622df162fa043d335693a713ef7c98d")
        self.assertEqual(self.r.feature("F12")["status"],"COMPLETE")
        self.assertIsNotNone(self.r.feature("F12")["approval"])
        self.assertIn("F12",self.r.installed)
        self.r.change({"feature":"F02","action":"approve","scope_hash":self.r.catalog["F02"]["scope_hash"],"revision":self.r.state["revision"],"confirm":True})
        prior=copy.deepcopy(self.r.feature("F02"))
        self.change("purple")
        self.assertEqual(self.r.feature("F02"),prior)
        with self.assertRaises(ValueError):
            self.r.change({"feature":"F09","action":"approve","scope_hash":self.r.catalog["F09"]["scope_hash"],"revision":self.r.state["revision"],"confirm":True})


class ThemeHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.data=Path(self.temp.name)
        self.manager=manager_server(0,ROOT,self.data)
        self.course=course_server(0,self.data/"progress.sqlite3")
        self.threads=[threading.Thread(target=x.serve_forever,daemon=True) for x in (self.manager,self.course)]
        for t in self.threads:t.start()
        self.murl=f"http://127.0.0.1:{self.manager.server_port}"
        self.curl=f"http://127.0.0.1:{self.course.server_port}"
        self.token=self.manager.manager.token
    def tearDown(self):
        for s in (self.course,self.manager):s.shutdown();s.server_close()
        for t in self.threads:t.join(3)
        self.temp.cleanup()
    def req(self,base,path,body=None,token=None,raw=False):
        headers={"Content-Type":"application/json","X-Manager-Token":self.token if token is None else token}
        r=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
        try:
            with OPENER.open(r,timeout=5) as response:
                return response.status,response.read() if raw else json.load(response)
        except urllib.error.HTTPError as error:
            return error.code,json.load(error)
    def test_shared_http_theme_no_progress_mutation(self):
        old=self.req(self.curl,"/api/state")[1]
        db=self.data/"progress.sqlite3"
        prior=db.read_bytes()
        for base in (self.murl,self.curl):
            for url in ("/theme.css","/theme.js","/"):
                code,body=self.req(base,url,raw=True);self.assertEqual(code,200)
                if url=="/":self.assertIn(b'data-theme="original"',body)
        before=self.req(self.murl,"/api/state")[1]
        payload={"feature":"F08","action":"theme","theme":"purple","confirm":True,"revision":before["revision"]}
        self.assertEqual(self.req(self.murl,"/api/change",payload,token="bad")[0],403)
        self.assertEqual(self.req(self.murl,"/api/change",payload)[0],200)
        self.assertEqual(self.req(self.curl,"/api/theme")[1],{"theme":"purple"})
        self.assertEqual(self.req(self.murl,"/api/state")[1]["theme"],"purple")
        for base in (self.murl,self.curl):
            self.assertIn(b'data-theme="purple"',self.req(base,"/",raw=True)[1])
        self.assertEqual(self.req(self.curl,"/api/state")[1],old)
        self.assertEqual(db.read_bytes(),prior)
        self.assertEqual(self.req(self.curl,"/api/theme",{"theme":"original"})[0],404)
        self.assertEqual(self.req(self.curl,"/api/health")[1]["status"],"ok")
        # Evaluation/reveal works while Purple is selected, identical to baseline.
        self.assertEqual(self.req(self.curl,"/api/reveal",{"exercise":"series-example","attempt_id":999})[0],403)
        answer={"req":"6000 Ω","i":"0.002 A","v1":"2","v2":"4 V","v3":"6 V"}
        code,result=self.req(self.curl,"/api/evaluate",{"exercise":"series-example","answers":answer})
        self.assertEqual(code,200);self.assertEqual(result["result"]["status"],"correct")
        self.assertEqual(self.req(self.curl,"/api/reveal",{"exercise":"series-example","attempt_id":result["attempt_id"]})[0],200)
        after=self.req(self.curl,"/api/state")[1]
        revision=self.req(self.murl,"/api/state")[1]["revision"]
        self.assertEqual(self.req(self.murl,"/api/change",{**payload,"revision":revision,"theme":"original"})[0],200)
        self.assertEqual(self.req(self.curl,"/api/theme")[1],{"theme":"original"})
        self.assertEqual(self.req(self.curl,"/api/state")[1],after)


if __name__=="__main__":unittest.main()
