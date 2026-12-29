"""F14 registration and F15 dependency guards, no actual subsequent build."""
from pathlib import Path
import copy
import tempfile
import unittest
from unittest.mock import patch
from manager import roadmap
from manager.registry import Registry, Rejected, read_json, write_json_atomic

ROOT = Path(__file__).resolve().parents[1]

class F14RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manager = self.root / "manager"
        self.manager.mkdir()
        self.shipped = roadmap.read(ROOT/"manager/features.json")
        self.installed = read_json(ROOT/"manager/installed.json")
        self.installed["features"].pop("F15",None)  # historical RC2 registration fixture
        next(f for f in self.shipped["features"] if f["id"]=="F15")["status"]="AWAITING APPROVAL"
        self.reset_files(self.installed)

    def reset_files(self, installed):
        write_json_atomic(self.manager/"features.json",self.shipped)
        write_json_atomic(self.manager/"installed.json",installed)

    def approve(self,r,confirm=True,scope=None):
        return r.change({"feature":"F15","action":"approve","confirm":confirm,
                         "revision":r.state["revision"],"scope_hash":scope or r.catalog["F15"]["scope_hash"]})

    def test_import_metadata_does_not_install_and_registration_reconciles(self):
        old = copy.deepcopy(self.installed)
        old["features"].pop("F14")
        self.reset_files(old)
        r = Registry(self.root)
        doc = copy.deepcopy(self.shipped)
        doc["revision"] += 1
        doc["appendix"] += "\nSynthetic local roadmap."
        preview = r.preview_import(doc,r.state["revision"])
        r.import_roadmap({"document":doc,"confirm":True,"digest":preview["digest"],"revision":preview["local_revision"]})
        r.change({"feature":"F13","action":"theme","theme":"dark-smoky-lavender","confirm":True,"revision":r.state["revision"]})
        before = copy.deepcopy(r.state)
        prior = r.path.read_bytes()
        with patch("manager.registry.updater_bridge.overview",return_value={"available":True}):
            self.assertFalse(r.dependency_met("F14"))
            with self.assertRaises(Rejected): self.approve(r)
        self.reset_files(self.installed)
        r = Registry(self.root)
        self.assertEqual(r.roadmap,doc)
        self.assertEqual(r.state["queue"],before["queue"])
        self.assertTrue(all(r.feature(k)==v for k,v in before["features"].items() if k!="F14"))
        self.assertTrue(r.dependency_met("F14"))
        self.assertEqual(r.feature("F14")["status"],"COMPLETE")
        self.assertFalse(r.feature("F14")["enabled"])
        self.assertTrue(any((p/"manager.json").read_bytes()==prior for p in (r.data_dir/"backups").iterdir()))
        self.assertEqual(r.feature("F15")["status"],"AWAITING APPROVAL")
        self.assertIsNone(r.feature("F15")["approval"])
        self.assertNotIn("F15",r.installed)
        with patch("manager.registry.updater_bridge.overview",return_value={"available":False}):
            self.assertEqual(next(f for f in r.snapshot()["features"] if f["id"]=="F15")["unmet"],["F10"])
            with self.assertRaises(Rejected): self.approve(r)
        with patch("manager.registry.updater_bridge.overview",return_value={"available":True}):
            f14,f15=[next(f for f in r.snapshot()["features"] if f["id"]==fid) for fid in ("F14","F15")]
            self.assertFalse(f14["managed_activation"])
            self.assertEqual(f15["unmet"],[])
            with self.assertRaises(Rejected): self.approve(r,False)
            with self.assertRaises(Rejected): self.approve(r,scope="bad")
        with self.assertRaises(Rejected): r.change({"feature":"F14","action":"activate","enabled":True,"confirm":True,"revision":r.state["revision"]})
        after = r.path.read_bytes()
        self.assertEqual(Registry(self.root).path.read_bytes(),after)
        self.reset_files(old)
        r = Registry(self.root)
        self.assertFalse(r.dependency_met("F14"))
        self.assertEqual(r.feature("F14")["status"],"COMPLETE") # historical record retained
        self.assertNotIn("F14",r.installed)
        with patch("manager.registry.updater_bridge.overview",return_value={"available":True}):
            with self.assertRaises(Rejected): self.approve(r)

    def test_fresh_install_requires_explicit_approval(self):
        r = Registry(self.root)
        self.assertTrue(r.dependency_met("F14"))
        self.assertIsNone(r.feature("F15")["approval"])
        with patch("manager.registry.updater_bridge.overview",return_value={"available":True}):
            self.approve(r) # synthetic fixture, not user approval
            self.assertEqual(r.feature("F15")["status"],"APPROVED")
            self.assertNotIn("F15",r.installed)
            self.assertIn("I approve F15",r.handover("F15"))

    def test_invalid_f14_scope_refused(self):
        manifest=copy.deepcopy(self.installed)
        manifest["features"]["F14"]["scope_hash"]="0"*64
        self.reset_files(manifest)
        with self.assertRaises(ValueError): Registry(self.root)
        self.assertFalse((self.root/"data/manager.json").exists())
