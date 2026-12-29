"""F13 acceptance tests: actual CSS token pairs, state migration and real HTTP."""
import copy,json,re,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from academy import theme
from academy.course import EXERCISES
from manager.registry import Registry, read_json, write_json_atomic, Rejected
from test_theme import contrast, ROOT
import test_theme

def dark_tokens(path, key):
    """Resolve the actual root selectors and CSS variables, preserving cascade order."""
    values={}
    for file in ("static/theme.css",path):
        css=re.sub(r"/\*.*?\*/","", (ROOT/file).read_text(encoding="utf-8"),flags=re.S)
        for selector,block in re.findall(r"([^{}]+)\{([^{}]*)\}",css):
            rules=[v.strip() for v in selector.split(",")]
            if not any(v in (':root',f':root[data-theme="{key}"]',':root[data-theme^="dark-"]') for v in rules):continue
            values.update((k,v.strip()) for k,v in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+)",block))
    def resolve(name,seen=()):
        if not name.startswith("--"):return name
        if name in seen:raise ValueError("CSS variable cycle")
        value=values[name];ref=re.fullmatch(r"var\((--[a-z0-9-]+)\)",value)
        return resolve(ref[1],seen+(name,)) if ref else value
    return resolve

# Explicit pairs reflect dark overrides (surface --white is NOT button text).
COURSE_TEXT=[
 ("ink","bg"),("ink","white"),("muted","bg"),("muted","white"),("muted","metric-surface"),
 ("f13-ink","nav"),("nav-text","nav"),("nav-muted","nav"),("nav-module","nav"),("nav-number","nav"),("nav-number","nav-selected"),
 ("nav-success","nav"),("nav-success","nav-selected"),("f13-ink","nav-selected"),("brand-ink","brand-surface"),
 ("accent","white"),("accent","bg"),("accent","accent-light"),("f13-button-ink","accent"),("f13-button-ink","f13-hover"),
 ("f13-button-ink","danger"),("neutral-text","neutral-surface"),("amber","warning-surface"),("hero-text","hero-surface"),
 ("ink","hero-surface"),("accent","hero-surface"),("week-text","week-surface"),("workflow-text","workflow-surface"),
 ("ink","workflow-surface"),("body-text","white"),("formula-text","formula-surface"),("label-text","white"),("ink","bg"),
 ("grade-text","white"),("incorrect-text","white"),("success-text","success-surface"),("success-tag-text","success-tag-surface"),
 ("partial-text","partial-surface"),("failure-text","failure-surface"),("check-text","check-surface"),
 ("lab-tab-text","white"),("lab-selected-text","lab-selected-surface"),("control-text","white"),("code-text","code-surface"),
 ("ink","metric-surface"),("f13-circuit-text","hero-surface"),("f13-circuit-text","schematic-surface"),
 ("f13-muted","f13-bg"),("f13-muted","f13-surface"),("accent","formula-surface"),
]
COURSE_UI=[
 ("control-border","white"),("control-border","bg"),("secondary-border","white"),("focus","white"),("focus","bg"),
 ("input-focus","bg"),("nav-focus","nav"),("nav-focus","nav-selected"),("correct-border","white"),("correct-border","bg"),
 ("incorrect-border","white"),("incorrect-border","bg"),("lab-selected-border","lab-selected-surface"),
 ("nav-progress","nav-track"),("f13-circuit-stroke","hero-surface"),("f13-circuit-stroke","schematic-surface"),
 ("active-indicator","nav"),("active-indicator","nav-selected"),("accent","track"),("success-border","success-surface"),
 ("failure-border","failure-surface"),("partial-border","partial-surface"),
]
MANAGER_TEXT=[
 ("ink","bg"),("ink","card"),("ink","list-selected"),("sub","bg"),("sub","card"),("sub","list-selected"),
 ("sub","inset-surface"),("f13-ink","card"),("f13-ink","secondary-hover"),("f13-button-ink","accent"),
 ("f13-button-ink","primary-hover"),("accent","card"),("accent","soft"),("accent","list-selected"),("f13-ink","navy"),
 ("brand-sub","navy"),("nav-sub","navy"),("mark-text","mark-surface"),("pill-text","pill-surface"),("green","greenbg"),
 ("amber","amberbg"),("red","redbg"),("red","card"),("alert-text","amberbg"),("notice-text","notice-surface"),
 ("ink","inset-surface"),("f13-muted","f13-bg"),("f13-muted","f13-surface"),("f13-ink","f13-bg"),
]
MANAGER_UI=[
 ("control-border","card"),("control-border","bg"),("focus","card"),("focus","bg"),("mark-line","mark-surface"),
 ("active-indicator","card"),("selection-line","list-selected"),("danger-line","card"),("notice-line","notice-surface"),
 ("error-line","redbg"),
]

class DarkColourTests(unittest.TestCase):
    def test_exact_palette_and_contrast(self):
        for key in theme.DARK_THEMES:
            for path,text,controls in (("static/style.css",COURSE_TEXT,COURSE_UI),("manager/assets/manager.css",MANAGER_TEXT,MANAGER_UI)):
                r=dark_tokens(path,key)
                self.assertEqual([r("--f13-"+n).upper() for n in ("bg","surface","accent","ink","muted")],list(theme.PALETTES[key][1:]))
                for pairs,minimum in ((text,4.5),(controls,3)):
                    for fg,bg in pairs:
                        with self.subTest(theme=key,app=path,fg=fg,bg=bg):
                            a,b=r("--"+fg),r("--"+bg)
                            self.assertGreaterEqual(contrast(a,b),minimum,f"{a} on {b} = {contrast(a,b):.3f}")
    def test_dark_specific_foreground_rules_and_selector(self):
        for path,match in [("static/style.css",'.btn:not(.secondary):not(.quiet) {color:var(--f13-button-ink)}'),
                           ("manager/assets/manager.css",'.primary {color:var(--f13-button-ink)}')]:
            self.assertIn(match,(ROOT/path).read_text(encoding="utf-8"))
        self.assertIn('id="appearance-panel"',(ROOT/'manager/assets/index.html').read_text())
        self.assertEqual(len(theme.theme_options(True)),8)
        self.assertEqual(len(theme.theme_options()),2)

class DarkRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.data=Path(self.temp.name);self.r=Registry(ROOT,self.data)
    def tearDown(self):self.temp.cleanup()
    def change(self, choice, fid="F13", **kw):
        return self.r.change({"feature":fid,"action":"theme","theme":choice,
                              "revision":self.r.state["revision"],"confirm":True,**kw})
    def test_all_choices_persist_and_preserve_f08(self):
        self.assertEqual(self.r.selected_theme(),"original")
        self.change("purple",fid="F08");fallback=copy.deepcopy(self.r.feature("F08"))
        for key in theme.DARK_THEMES:
            self.change(key)
            self.assertEqual(self.r.feature("F08"),fallback)
            self.assertEqual(self.r.feature("F13")["settings"],{"theme":key})
            self.assertTrue(self.r.feature("F13")["enabled"])
            self.assertEqual(theme.effective_theme(ROOT,self.data),key)
            before=self.r.path.read_bytes();self.r=Registry(ROOT,self.data)
            self.assertEqual(self.r.path.read_bytes(),before)
            self.assertEqual(self.r.selected_theme(),key)
            self.assertIn(f'data-theme="{key}"'.encode(),theme.theme_html(b'<html lang="en">',key))
        for key in theme.THEMES:
            self.change(key);self.assertEqual(self.r.selected_theme(),key)
            self.assertFalse(self.r.feature("F13")["enabled"])
            self.assertEqual(self.r.feature("F13")["settings"],{"theme":None})
        # The old F08 API remains usable and selects the requested light appearance.
        self.change(theme.DARK_THEMES[0]);self.change("original",fid="F08")
        self.assertEqual(self.r.selected_theme(),"original")
    def test_manifest_guard_and_invalid_preference_fallback(self):
        self.change("purple",fid="F08");self.change(theme.DARK_THEMES[0])
        fake=self.data/"baseline";(fake/"manager").mkdir(parents=True)
        manifest=read_json(ROOT/"manager/installed.json");manifest["features"].pop("F13")
        write_json_atomic(fake/"manager/installed.json",manifest)
        (fake/"manager/features.json").write_bytes((ROOT/"manager/features.json").read_bytes())
        self.assertEqual(theme.effective_theme(fake,self.data),"purple")
        old=Registry(fake,self.data)
        self.assertEqual(len(old.snapshot()["appearance_options"]),2)
        with self.assertRaises(ValueError):
            old.change({"feature":"F13","action":"theme","theme":theme.DARK_THEMES[1],"confirm":True,"revision":old.state["revision"]})
        # Uninstalled registry keeps the preference even though activation is disabled.
        self.assertEqual(old.feature("F13")["settings"],{"theme":theme.DARK_THEMES[0]})
        self.assertFalse(old.feature("F13")["enabled"])
        self.assertEqual(theme.effective_theme(ROOT,self.data),theme.DARK_THEMES[0])
        self.r=Registry(ROOT,self.data);self.assertTrue(self.r.feature("F13")["enabled"])
        corrupt=read_json(self.r.path);corrupt["sync"]["features"]["F13"]["settings"]={"theme":"unknown"}
        write_json_atomic(self.r.path,corrupt);prior=self.r.path.read_bytes()
        self.assertEqual(theme.effective_theme(ROOT,self.data),"purple")
        self.r=Registry(ROOT,self.data);self.assertEqual(self.r.selected_theme(),"purple")
        self.assertTrue(any(x.read_bytes()==prior for x in self.data.glob("backups/registry-*/manager.json")))
    def test_guard_and_atomic_write_failure(self):
        before=self.r.path.read_bytes()
        for choice,kw in [("made-up",{}),([],{}),(theme.DARK_THEMES[0],{"confirm":False}),(theme.DARK_THEMES[0],{"revision":-1})]:
            with self.assertRaises(ValueError):self.change(choice,**kw)
        with self.assertRaises(ValueError):self.change(theme.DARK_THEMES[0],fid="F08")
        with self.assertRaises(ValueError):
            self.r.change({"feature":"F13","action":"activate","enabled":True,"confirm":True,"revision":self.r.state["revision"]})
        with patch("manager.registry.write_json_atomic",side_effect=OSError("test I/O failure")):
            with self.assertRaises(OSError):self.change(theme.DARK_THEMES[0])
        self.assertEqual(before,self.r.path.read_bytes())
        self.assertEqual(self.r.selected_theme(),"original")

class DarkHTTPTests(test_theme.ThemeHTTPTests):
    # Reuse the real HTTP fixture, not the inherited F08 test itself.
    test_shared_http_theme_no_progress_mutation=None
    def test_every_theme_http_and_math(self):
        db=self.data/"progress.sqlite3";before=db.read_bytes()
        expected=self.req(self.curl,"/api/state")[1]
        for choice in theme.PALETTES:
            state=self.req(self.murl,"/api/state")[1];assert len(state["appearance_options"])==8
            payload={"feature":"F13","action":"theme","theme":choice,"confirm":True,"revision":state["revision"]}
            self.assertEqual(self.req(self.murl,"/api/change",payload,token="bad")[0],403)
            self.assertEqual(self.req(self.murl,"/api/change",payload)[0],200)
            self.assertEqual(self.req(self.curl,"/api/theme")[1],{"theme":choice})
            self.assertEqual(self.req(self.murl,"/api/state")[1]["theme"],choice)
            for url in (self.curl,self.murl):
                self.assertIn(f'data-theme="{choice}"'.encode(),self.req(url,"/",raw=True)[1])
            self.assertEqual(self.req(self.curl,"/api/math")[1],{"enabled":True})
        self.assertEqual(self.req(self.curl,"/api/state")[1],expected)
        self.assertEqual(db.read_bytes(),before)
        # Grade/reveal with dark theme and plain-text mode toggled.
        rev=self.req(self.murl,"/api/state")[1]["revision"]
        self.assertEqual(self.req(self.murl,"/api/change",{"feature":"F09","action":"activate","enabled":False,"confirm":True,"revision":rev})[0],200)
        self.assertEqual(self.req(self.curl,"/api/math")[1],{"enabled":False})
        self.assertEqual(self.req(self.curl,"/api/reveal",{"exercise":"series-example","attempt_id":999})[0],403)
        _,e=EXERCISES["series-example"];answers={f["id"]:str(f["expected"]) for f in e["fields"]}
        code,result=self.req(self.curl,"/api/evaluate",{"exercise":e["id"],"answers":answers})
        self.assertEqual(code,200);self.assertEqual(result["result"]["status"],"correct")
        code,sol=self.req(self.curl,"/api/reveal",{"exercise":e["id"],"attempt_id":result["attempt_id"]})
        self.assertEqual(code,200);self.assertTrue(sol["notation"])

if __name__=="__main__":unittest.main()
