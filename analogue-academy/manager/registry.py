"""Persistent feature registry. No code generation, installation or remote calls."""
import copy
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from . import roadmap, updater_bridge, build_queue
from academy.theme import ORIGINAL, PURPLE, THEMES, DARK_THEMES, PALETTES, selected, saved_dark, theme_options

STATUSES = ("PLANNED", "AWAITING APPROVAL", "APPROVED", "IN PROGRESS",
            "COMPLETE", "PARTIAL", "BLOCKED", "DEFERRED")
ACTIVE_BUILD = ("APPROVED", "IN PROGRESS")
DEFAULTS = {"course_port": 8765, "open_on_start": False, "backup_on_restart": True}


class Rejected(ValueError):
    """A requested change is disallowed by the registry."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".manager-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def load_catalog(root):
    return roadmap.catalog(roadmap.read(Path(root) / "manager" / "features.json"))


def installed_manifest(root):
    doc = read_json(Path(root) / "manager" / "installed.json")
    if doc.get("schema") != 1 or not isinstance(doc.get("features"), dict):
        raise ValueError("Unsupported installed manifest.")
    entries = doc["features"]
    for fid, item in entries.items():
        if not roadmap.ID.fullmatch(fid) or not isinstance(item, dict):
            raise ValueError("Invalid installed feature record.")
        if item.get("installed") is not True or not isinstance(item.get("version"), str) or not item["version"]:
            raise ValueError("Invalid installed feature version.")
    return entries


def load_installed(root):
    return {fid: item["version"] for fid, item in installed_manifest(root).items()}


def disk_entry(state, fid):
    if fid in state["features"]:
        return state["features"][fid]
    return state.get("sync", {}).get("features", {})[fid]


def new_entry(meta):
    # Development metadata is not evidence of local approval or installation.
    status = meta["development_status"]
    return {"status": status if status in ("PLANNED", "AWAITING APPROVAL", "DEFERRED") else "PLANNED",
            "enabled": False, "settings": {}, "planning_note": "", "approval": None, "report": ""}


def feature_enabled(root, fid):
    """Live read for future installed features; fails closed except built-in manager default."""
    try:
        installed = load_installed(Path(root))
        state_path = Path(root) / "data" / "manager.json"
        if not state_path.exists():
            return fid == "F01" and fid in installed
        entry = disk_entry(read_json(state_path), fid)
        return fid in installed and entry["status"] == "COMPLETE" and entry["enabled"] is True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def feature_settings(root, fid):
    """Read settings from disk on demand: no restart for live-compatible settings."""
    try:
        entry = disk_entry(read_json(Path(root) / "data" / "manager.json"), fid)
        return copy.deepcopy(entry["settings"])
    except (OSError, ValueError, KeyError, TypeError):
        return copy.deepcopy(DEFAULTS) if fid == "F01" else {}


class Registry:
    def __init__(self, root, data_dir=None):
        self.root = Path(root)
        self.data_dir = Path(data_dir) if data_dir else self.root / "data"
        self.path = self.data_dir / "manager.json"
        shipped = roadmap.read(self.root / "manager" / "features.json")
        self.install_records = installed_manifest(self.root)
        self.installed = {fid: item["version"] for fid, item in self.install_records.items()}
        original = read_json(self.path) if self.path.exists() else None
        self.versions = {}
        if original is not None:
            if (not isinstance(original, dict) or set(original.get("features", {})) != roadmap.LEGACY_IDS
                    or type(original.get("schema")) is not int or original["schema"] != 1):
                raise ValueError("Invalid original manager state; restore a backup.")
            extras = original.get("sync")
            self.state = copy.deepcopy({k: v for k, v in original.items() if k != "sync"})
            if extras is None:
                self.roadmap = shipped
                self.catalog = roadmap.catalog(shipped)
            else:
                if not isinstance(extras, dict) or set(extras) != {"roadmap", "features", "versions"}:
                    raise ValueError("Invalid synchronisation state; restore a backup.")
                self.roadmap = roadmap.validate(extras["roadmap"])
                self.catalog = roadmap.catalog(self.roadmap)
                if (not isinstance(extras["features"], dict)
                        or set(extras["features"]) != self.catalog.keys() - roadmap.LEGACY_IDS
                        or not isinstance(extras["versions"], dict)):
                    raise ValueError("Invalid synchronisation records; restore a backup.")
                self.state["features"].update(copy.deepcopy(extras["features"]))
                self.versions = copy.deepcopy(extras["versions"])
            # Preserve the old seven entries and any imported dynamic IDs.
            for fid, meta in self.catalog.items():
                self.state["features"].setdefault(fid, new_entry(meta))
            # F14 privacy migration: retain the exact historical private local
            # snapshot when this installed source is its exact redacted projection.
            # The normal F11 compare/import guard stays unchanged.
            if (roadmap.digest(self.roadmap) == "5627b83a4e4fa055477e7d68403b62e4f30e8389299be1935a9e60d4907c0980"
                    and roadmap.digest(shipped) == "0328a9fc19a97ffd1bfe0934086146d754dd5f29e9f6fe64f2583b30a0bebc57"):
                pass
            elif (roadmap.digest(shipped) == "b042a11389b82142b6c06e7edbcd9d2bb3c194b880612fab622ea6f49484ff35"
                    and roadmap.digest(self.roadmap) == "5627b83a4e4fa055477e7d68403b62e4f30e8389299be1935a9e60d4907c0980"):
                # RC2 extends exactly the known private historical revision-six
                # snapshot with the two newly shipped public planning entries.
                # Preserve all private fields and old locked scopes.
                self.roadmap = copy.deepcopy(self.roadmap)
                self.roadmap["features"].extend(copy.deepcopy(
                    [f for f in shipped["features"] if f["id"] in ("F14", "F15")]))
                self.roadmap["revision"] = shipped["revision"]
                roadmap.validate(self.roadmap)
            elif (roadmap.digest(shipped) == "b042a11389b82142b6c06e7edbcd9d2bb3c194b880612fab622ea6f49484ff35"
                    and self.roadmap["revision"] <= shipped["revision"]
                    and roadmap.catalog(shipped).keys() <= self.catalog.keys()
                    and self.catalog["F14"]["scope_hash"] == roadmap.catalog(shipped)["F14"]["scope_hash"]):
                # RC2 adds an installation record, not authority to replace
                # an already imported private roadmap or its locked approvals.
                pass
            elif (roadmap.digest(shipped) == "20b96a30af3b0ec6bb4855b0b946480e94814c913d82d151de37eae5ca5a0fa4"
                    and "F15" in self.install_records
                    and self.roadmap["revision"] >= 26
                    and roadmap.catalog(shipped).keys() <= self.catalog.keys()
                    and self.catalog["F15"]["scope_hash"] == roadmap.catalog(shipped)["F15"]["scope_hash"]
                    and self.catalog["F14"]["scope_hash"] == roadmap.catalog(shipped)["F14"]["scope_hash"]):
                # Exact F15 public release projection is not a private roadmap import.
                # Preserve the matching private scope and its historical approval.
                pass
            elif shipped["revision"] >= self.roadmap["revision"]:
                roadmap.compare(self.roadmap, shipped, self.state["features"])
                self.roadmap = shipped
            elif not roadmap.catalog(shipped).keys() <= self.catalog.keys():
                raise ValueError("Installed release has IDs missing from the newer local roadmap.")
            self.catalog = roadmap.catalog(self.roadmap)
            for fid, meta in self.catalog.items():
                self.state["features"].setdefault(fid, new_entry(meta))
        else:
            self.roadmap = shipped
            self.catalog = roadmap.catalog(shipped)
            self.state = {"schema": 1, "revision": 0, "features": {
                fid: new_entry(meta) for fid, meta in self.catalog.items()}, "log": []}
            self.state["features"]["F01"]["settings"] = copy.deepcopy(DEFAULTS)

        # Queue is a backward-compatible top-level extension. F08 retains it
        # on rollback but cannot consume it. Validate before any migration write.
        self.state.setdefault("queue", build_queue.empty())
        build_queue.validate(self.state["queue"], self.catalog)

        # A matching trusted release may arrive via F10 without an active local
        # handover. Retain the exact independently recorded queued snapshot,
        # without treating queue metadata itself as evidence of installation.
        for queued in list(self.state["queue"]["items"]):
            fid, approval = queued["feature"], queued["approval"]
            record = self.install_records.get(fid, {})
            entry = self.state["features"][fid]
            if (record.get("scope_hash") == approval["scope_hash"] == self.catalog[fid]["scope_hash"]
                    and approval["planning_note"] == entry["planning_note"]
                    and entry["status"] in build_queue.ELIGIBLE):
                entry["approval"] = copy.deepcopy(approval)
        # Reconciliation trusts only the local release manifest, never the imported
        # development status. Preserve user-controlled activation on re-open.
        self.reconcile()
        if "F12" in self.installed and not self.state["features"]["F12"]["enabled"]:
            self.state["features"]["F12"]["enabled"] = True
            self.state["log"].append({"at": now(), "feature": "F12", "action": "RECONCILED",
                "note": "F12 core queue integration available in this installed release."})
        for queued in list(self.state["queue"]["items"]):
            fid, approval = queued["feature"], queued["approval"]
            entry = self.state["features"][fid]
            if (fid in self.installed and entry["status"] == "COMPLETE"
                    and self.install_records[fid].get("scope_hash") == approval["scope_hash"]
                    and entry["approval"] == approval):
                build_queue.retire(self.state, fid, "INSTALLED", now())
                self.state["log"].append({"at": now(), "feature": fid, "action": "QUEUE RECONCILED",
                    "note": "Matching locally approved release installed; queue snapshot retained in history."})
        if "F08" in self.installed:
            entry = self.state["features"]["F08"]
            if type(entry["enabled"]) is not bool or entry["settings"] not in ({}, {"theme": ORIGINAL}, {"theme": PURPLE}):
                raise ValueError("Invalid F08 appearance settings; inspect registry backup.")
            effective = selected(entry)
            if entry["settings"] != {"theme": effective} or entry["enabled"] != (effective == PURPLE):
                entry["settings"] = {"theme": effective}
                entry["enabled"] = effective == PURPLE
                self.state["log"].append({"at": now(), "feature": "F08", "action": "APPEARANCE",
                    "note": "Initialised appearance preference; Original unless previously selected Purple."})
        if "F09" in self.installed:
            entry = self.state["features"]["F09"]
            settings = entry["settings"]
            if settings == {}:
                entry["settings"] = {"typesetting": True}
                self.state["log"].append({"at": now(), "feature": "F09", "action": "NOTATION",
                    "note": "Initialised enabled equation typesetting; plain text remains available."})
            elif set(settings) != {"typesetting"} or type(settings["typesetting"]) is not bool:
                raise ValueError("Invalid F09 notation settings; inspect registry backup.")
            entry["enabled"] = entry["settings"]["typesetting"]
        if "F13" in self.installed:
            entry = self.state["features"]["F13"]
            settings = entry["settings"]
            if settings == {}:
                entry["settings"] = {"theme": None}
                self.state["log"].append({"at": now(), "feature": "F13", "action": "APPEARANCE",
                    "note": "Initialised dark-theme selector without changing existing appearance."})
            elif (not isinstance(settings, dict) or set(settings) != {"theme"} or
                  settings["theme"] is not None and settings["theme"] not in DARK_THEMES):
                # Preserve the exact old bytes in the normal migration backup;
                # use the last valid F08 choice rather than blocking startup.
                entry["settings"] = {"theme": None}
                self.state["log"].append({"at": now(), "feature": "F13", "action": "APPEARANCE",
                    "note": "Invalid dark palette preference; restored legacy appearance. Pre-migration registry backed up."})
            entry["enabled"] = saved_dark(entry) is not None
        self.validate(self.state)
        new = self.disk_state(self.state)
        if original != new:
            if original is not None:
                self.registry_backup("migration")
                self.state["revision"] += 1
                new = self.disk_state(self.state)
            write_json_atomic(self.path, new)

    def reconcile(self):
        for fid, entry in self.state["features"].items():
            if fid not in self.installed:
                if entry["enabled"]:
                    entry["enabled"] = False
                    self.state["log"].append({"at": now(), "feature": fid, "action": "RECONCILED",
                        "note": "Installed version absent; activation disabled, local record retained."})
                continue
            record = self.install_records[fid]
            if self.versions.get(fid) == record["version"]:
                continue
            # F01 v1.0 is the legacy trusted manifest. All future shipped
            # installations need release metadata bound to the approved scope.
            if fid == "F01" and record["version"] == "1.0.0":
                if entry["status"] == "COMPLETE":
                    continue_approval = True
                else:
                    continue_approval = False
                source = "Prior explicit F01-only approval"
                report = "F01 shipped with this release. See Features.txt for implementation and verification details."
            else:
                if (record.get("scope_hash") != self.catalog[fid]["scope_hash"]
                        or not isinstance(record.get("approval_source"), str)
                        or not record["approval_source"].strip()
                        or not isinstance(record.get("report"), str) or not record["report"].strip()):
                    raise ValueError(f"Installed release metadata for {fid} is missing or conflicts with the roadmap.")
                continue_approval = entry["status"] == "COMPLETE"
                source, report = record["approval_source"], record["report"]
            if (entry["status"] in ACTIVE_BUILD and entry["approval"]
                    and entry["approval"].get("scope_hash") != self.catalog[fid]["scope_hash"]):
                raise ValueError(f"Installed release conflicts with local approval for {fid}.")
            if not continue_approval or not entry["approval"]:
                if (not entry["approval"] or
                        entry["approval"].get("scope_hash") != self.catalog[fid]["scope_hash"]):
                    entry["approval"] = {"id": fid + "-shipped-" + record["version"],
                        "at": now(), "source": source, "scope_hash": self.catalog[fid]["scope_hash"],
                        "spec": self.catalog[fid]["spec"], "planning_note": entry["planning_note"]}
                entry["status"] = "COMPLETE"
                if fid in ("F01", "F11", "F12"):
                    entry["enabled"] = True
            if fid != "F01" or not entry["report"]:
                entry["report"] = report
            self.versions[fid] = record["version"]
            self.state["log"].append({"at": now(), "feature": fid, "action": "RECONCILED",
                "note": f"Local release manifest declares {record['version']}; {source}."})
        # Missing versions are not evidence of current installation.
        self.versions = {fid: ver for fid, ver in self.versions.items() if fid in self.installed}
        if set(self.installed) - self.catalog.keys():
            raise ValueError("Installed manifest references unknown feature IDs.")

    def disk_state(self, state):
        result = copy.deepcopy(state)
        result["sync"] = {"roadmap": copy.deepcopy(self.roadmap),
                          "features": {fid: result["features"].pop(fid) for fid in list(result["features"])
                                       if fid not in roadmap.LEGACY_IDS},
                          "versions": copy.deepcopy(self.versions)}
        return result

    def registry_backup(self, reason):
        """Keep exact, verified pre-change registry bytes; no learner DB mutation."""
        if not self.path.exists():
            return None
        backup = self.data_dir / "backups" / ("registry-" + uuid.uuid4().hex)
        backup.mkdir(parents=True, exist_ok=False)
        content = self.path.read_bytes()
        dest = backup / "manager.json"
        with dest.open("xb") as f:
            f.write(content); f.flush(); os.fsync(f.fileno())
        hash_value = hashlib.sha256(content).hexdigest()
        if hashlib.sha256(dest.read_bytes()).hexdigest() != hash_value:
            raise OSError("Registry backup verification failed.")
        write_json_atomic(backup / "backup.json", {"reason": reason, "created": now(),
            "files": {"manager.json": hash_value}})
        return backup

    def preview_import(self, document, revision):
        if type(revision) is not int or revision != self.state["revision"]:
            raise Rejected("Local registry changed; refresh and preview again.")
        proposed = roadmap.decode(document) if isinstance(document, str) else roadmap.validate(document)
        summary = roadmap.compare(self.roadmap, proposed, self.state["features"])
        build_queue.locked_import(self, proposed)
        return {**summary, "digest": roadmap.digest(proposed), "local_revision": revision,
                "roadmap_revision": proposed["revision"],
                "details": [{"id": f["id"], "title": f["title"], "status": f["status"],
                             "previous_status": self.catalog.get(f["id"], {}).get("development_status"),
                             "delivery_note": f["activation"],
                             "scope_changed": (f["id"] not in self.catalog or
                                 roadmap.meta(f)["scope_hash"] != self.catalog[f["id"]]["scope_hash"])}
                            for f in proposed["features"] if f["id"] in summary["added"] + summary["changed"]]}

    def import_roadmap(self, body):
        proposed = body.get("document")
        if isinstance(proposed, str):
            proposed = roadmap.decode(proposed)
        summary = self.preview_import(proposed, body.get("revision"))
        if body.get("confirm") is not True or body.get("digest") != summary["digest"]:
            raise Rejected("Confirm the exact previewed roadmap before importing.")
        if summary["identical"]:
            return "Roadmap already current; nothing written."
        new_catalog = roadmap.catalog(proposed)
        state = copy.deepcopy(self.state)
        for fid in summary["added"]:
            state["features"][fid] = new_entry(new_catalog[fid])
        old_roadmap, old_catalog = self.roadmap, self.catalog
        self.roadmap, self.catalog = proposed, new_catalog
        try:
            self.validate(state)
            backup = self.registry_backup("roadmap import")
            self.commit(state, "F11", "ROADMAP IMPORT",
                        f"Imported revision {proposed['revision']}; added {', '.join(summary['added']) or 'none'}; "
                        f"changed {', '.join(summary['changed']) or 'none'}. Backup: {backup.name}. "
                        "No approval, installation or activation changed.")
        except BaseException:
            self.roadmap, self.catalog = old_roadmap, old_catalog
            raise
        return f"Roadmap revision {proposed['revision']} imported; local approvals and settings preserved."

    def validate(self, state):
        if (state.get("schema") != 1 or type(state.get("revision")) is not int
            or not isinstance(state.get("log"), list)
            or set(state.get("features", {})) != set(self.catalog)):
            raise ValueError("Manager state is invalid or unsupported; restore a backup, do not overwrite it.")
        for fid, item in state["features"].items():
            if (item.get("status") not in STATUSES or type(item.get("enabled")) is not bool
                or not isinstance(item.get("settings"), dict)
                or not isinstance(item.get("planning_note"), str)
                or not isinstance(item.get("report"), str)
                or (item.get("approval") is not None and not isinstance(item["approval"], dict))):
                raise ValueError(f"Invalid state for {fid}.")
            if item["status"] in ACTIVE_BUILD:
                a = item["approval"]
                if (not isinstance(a, dict) or a.get("scope_hash") != self.catalog[fid]["scope_hash"]
                        or a.get("spec") != self.catalog[fid]["spec"]):
                    raise ValueError(f"Missing or conflicting active approval for {fid}; review before synchronising.")
            if item["enabled"] and (fid not in self.installed or item["status"] != "COMPLETE"):
                raise ValueError(f"Invalid activation for {fid}; back up and review the installed manifest.")
        build_queue.validate(state["queue"], self.catalog)
        self.validate_settings(state["features"]["F01"]["settings"])
        if "F08" in self.installed:
            appearance = state["features"]["F08"]
            if (appearance["status"] != "COMPLETE" or set(appearance["settings"]) != {"theme"}
                    or appearance["settings"]["theme"] not in THEMES
                    or appearance["enabled"] != (appearance["settings"]["theme"] == PURPLE)):
                raise ValueError("Invalid F08 appearance selection.")
        if "F09" in self.installed:
            notation = state["features"]["F09"]
            if (notation["status"] != "COMPLETE" or set(notation["settings"]) != {"typesetting"}
                    or type(notation["settings"]["typesetting"]) is not bool
                    or notation["enabled"] != notation["settings"]["typesetting"]):
                raise ValueError("Invalid F09 notation selection.")
        if "F13" in self.installed:
            appearance = state["features"]["F13"]
            if (appearance["status"] != "COMPLETE" or set(appearance["settings"]) != {"theme"}
                    or (appearance["settings"]["theme"] is not None
                        and appearance["settings"]["theme"] not in DARK_THEMES)
                    or appearance["enabled"] != (saved_dark(appearance) is not None)):
                raise ValueError("Invalid F13 appearance selection.")
        if sum(item["status"] in ACTIVE_BUILD for item in state["features"].values()) > 1:
            raise ValueError("More than one feature is approved/in progress; review the registry.")

    @staticmethod
    def validate_settings(settings):
        if (set(settings) != set(DEFAULTS) or type(settings["course_port"]) is not int
            or not 1024 <= settings["course_port"] <= 65535
            or type(settings["open_on_start"]) is not bool
            or type(settings["backup_on_restart"]) is not bool):
            raise Rejected("Invalid manager settings (port 1024–65535 and boolean options required).")

    def dependency_met(self, fid):
        if fid == "F10":
            return (self.catalog[fid]["development_status"] == "COMPLETE"
                    and updater_bridge.overview(self.root)["available"])
        return self.state["features"][fid]["status"] == "COMPLETE" and fid in self.installed

    def selected_theme(self):
        if "F08" not in self.installed:
            return ORIGINAL
        if "F13" in self.installed:
            dark = saved_dark(self.state["features"].get("F13"))
            if dark:
                return dark
        return selected(self.state["features"].get("F08"))

    def snapshot(self):
        items = []
        for fid, meta in self.catalog.items():
            entry = copy.deepcopy(self.state["features"][fid])
            entry.update(meta, version=self.installed.get(fid), installed=fid in self.installed,
                         managed_activation=fid not in ("F08", "F10", "F11", "F12", "F13", "F14", "F15"),
                         queued=build_queue.item(self.state, fid) is not None)
            entry["unmet"] = [d for d in meta["dependencies"]
                              if not self.dependency_met(d)]
            items.append(entry)
        return {"revision": self.state["revision"], "features": items,
                "log": copy.deepcopy(self.state["log"]), "plan_remaining": "unknown",
                "roadmap_revision": self.roadmap["revision"], "roadmap_digest": roadmap.digest(self.roadmap),
                "theme": self.selected_theme(), "appearance_options": theme_options("F13" in self.installed and "F08" in self.installed), "queue": build_queue.view(self),
                "queue_available": self.queue_available()}

    def queue_available(self):
        return "F12" in self.installed and self.state["features"]["F12"]["status"] == "COMPLETE"

    def require_queue(self, revision):
        if not self.queue_available():
            raise Rejected("F12 must be installed before queue operations.")
        if type(revision) is not int or revision != self.state["revision"]:
            raise Rejected("Registry changed; refresh and review again.")

    def queue_preview(self, body):
        self.require_queue(body.get("revision"))
        return build_queue.preview(self, body.get("features"), body["revision"])

    def queue_change(self, body):
        self.require_queue(body.get("revision"))
        if body.get("confirm") is not True:
            raise Rejected("Explicit confirmation is required for queue changes.")
        action = body.get("action")
        state = copy.deepcopy(self.state)
        fid = "F12"
        if action == "approve":
            state, message = build_queue.approve(self, body, now())
        elif action == "reorder":
            build_queue.reorder(self, state, body.get("features"))
            message = "Queue reordered: " + ", ".join(build_queue.ids(state)) + ". No approval changed."
        elif action in ("withdraw", "prepare"):
            fid = body.get("feature")
            record = build_queue.item(state, fid)
            if record is None or body.get("approval_id") != record["approval"]["id"]:
                raise Rejected("Review the current queued approval.")
            if action == "withdraw":
                build_queue.retire(state, fid, "WITHDRAWN", now())
                message = f"Withdrawn queued approval for {fid}. Other approvals retained; dependents may now be blocked."
            else:
                if build_queue.ids(state)[0] != fid or build_queue.active(state):
                    raise Rejected("Only the queue head may become the active approval, with no other active build.")
                reason = build_queue.conflict(self, record)
                if reason:
                    raise Rejected(reason)
                if any(not self.dependency_met(d) for d in self.catalog[fid]["dependencies"]):
                    raise Rejected("Complete and install all required dependencies before preparing this build.")
                state["features"][fid]["approval"] = copy.deepcopy(record["approval"])
                state["features"][fid]["status"] = "APPROVED"
                build_queue.retire(state, fid, "PROMOTED", now())
                message = f"{fid} is the sole active approval. Copy its individual request to ChatGPT manually; no build started."
        else:
            raise Rejected("Unknown queue action.")
        self.validate(state)
        self.registry_backup("F12 queue " + action)
        self.commit(state, fid, "QUEUE " + action.upper(), message)
        return message

    def queue_summary(self, body):
        self.require_queue(body.get("revision"))
        return build_queue.summary(self)

    def feature(self, fid):
        if fid not in self.catalog:
            raise Rejected("Unknown feature ID.")
        return self.state["features"][fid]

    @staticmethod
    def note(value, required=False):
        if not isinstance(value, str) or len(value) > 4000 or (required and not value.strip()):
            raise Rejected("Enter a non-empty note (maximum 4,000 characters)." if required else "Note is too long or invalid.")
        return value.strip()

    def commit(self, state, fid, action, note):
        state["revision"] += 1
        state["log"].append({"at": now(), "feature": fid, "action": action, "note": note})
        self.validate(state)
        write_json_atomic(self.path, self.disk_state(state))
        self.state = state

    def change(self, body, *, course_running=False, manager_port=None):
        fid, action = body.get("feature"), body.get("action")
        self.feature(fid)
        if type(body.get("revision")) is not int or body["revision"] != self.state["revision"]:
            raise Rejected("Registry changed. Refresh and review before trying again.")
        if body.get("confirm") is not True:
            raise Rejected("Explicit confirmation is required for this change.")
        if build_queue.item(self.state, fid) and action in ("planning", "propose", "approve", "defer"):
            raise Rejected("This feature has a queued approval. Withdraw it from the queue before changing its proposal.")
        if action == "approve" and self.queue_available() and build_queue.ids(self.state):
            raise Rejected("Prepare the next queued feature or add this proposal to the queue; do not bypass the reviewed order.")
        state = copy.deepcopy(self.state)
        entry = state["features"][fid]
        status = entry["status"]
        meta = self.catalog[fid]
        if action == "theme":
            if (fid not in ("F08", "F13") or fid not in self.installed or status != "COMPLETE"
                    or "F08" not in self.installed or state["features"]["F08"]["status"] != "COMPLETE"):
                raise Rejected("An installed appearance feature is required.")
            choice = body.get("theme")
            if choice in DARK_THEMES:
                if fid != "F13":
                    raise Rejected("F13 must be installed and selected before choosing a dark palette.")
                entry["settings"] = {"theme": choice}
                entry["enabled"] = True
                # Preserve the last F08 choice as a safe rollback fallback.
            elif choice in THEMES:
                light = state["features"]["F08"]
                light["settings"] = {"theme": choice}
                light["enabled"] = choice == PURPLE
                if "F13" in self.installed:
                    dark = state["features"]["F13"]
                    dark["settings"] = {"theme": None}
                    dark["enabled"] = False
            else:
                raise Rejected("Choose one of the installed appearance palettes.")
            message = f"Saved {PALETTES[choice][0]} theme. Course and manager update without restart."
        elif action == "settings":
            if fid != "F01" or fid not in self.installed:
                raise Rejected("No runtime settings are installed for this feature.")
            settings = body.get("settings")
            if not isinstance(settings, dict):
                raise Rejected("Settings object required.")
            self.validate_settings(settings)
            if settings["course_port"] == manager_port:
                raise Rejected("The course and manager must use different ports.")
            if course_running and settings["course_port"] != entry["settings"]["course_port"]:
                raise Rejected("Stop the managed course before changing its port.")
            entry["settings"] = settings
            message = "Saved F01 settings. They apply on the next relevant operation."
        elif action == "activate":
            if fid in ("F08", "F13"):
                raise Rejected("Select an installed theme in the appearance setting.")
            if fid in ("F10", "F11", "F12", "F14", "F15"):
                raise Rejected("Standalone/core infrastructure is not toggled by the manager.")
            if fid not in self.installed or status != "COMPLETE":
                raise Rejected("Only installed, completed features can be activated.")
            if type(body.get("enabled")) is not bool:
                raise Rejected("Choose an activation state.")
            entry["enabled"] = body["enabled"]
            if fid == "F09":
                entry["settings"] = {"typesetting": entry["enabled"]}
            message = "Activated." if entry["enabled"] else "Deactivated (does not stop a running course)."
        elif action == "planning":
            if status in ACTIVE_BUILD:
                raise Rejected("Approved scope is locked; withdraw approval before revising it.")
            if status == "COMPLETE":
                raise Rejected("Completed feature is locked; request a separately approved upgrade.")
            entry["planning_note"] = self.note(body.get("note", ""))
            message = "Planning note saved; no approval or implementation."
        elif action == "propose":
            if status not in ("PLANNED", "DEFERRED", "PARTIAL", "BLOCKED"):
                raise Rejected("This feature is not available for a new proposal.")
            entry["status"] = "AWAITING APPROVAL"
            message = "Proposal ready for explicit approval; no implementation."
        elif action == "approve":
            if meta["development_status"] == "COMPLETE" and fid not in self.installed:
                raise Rejected("Development is recorded complete; install a compatible approved release or request a new scoped upgrade.")
            if status not in ("PLANNED", "AWAITING APPROVAL", "DEFERRED", "PARTIAL", "BLOCKED"):
                raise Rejected("This feature cannot be approved in its current state.")
            if any(not self.dependency_met(d) for d in meta["dependencies"]):
                raise Rejected("Complete the required dependencies first.")
            if any(x["status"] in ACTIVE_BUILD for x in state["features"].values()):
                raise Rejected("Only one feature may be approved or in progress at a time.")
            if body.get("scope_hash") != meta["scope_hash"]:
                raise Rejected("The displayed scope changed; review the current feature specification.")
            entry["approval"] = {"id": str(uuid.uuid4()), "at": now(),
                "source": "Explicit local confirmation", "scope_hash": meta["scope_hash"],
                "spec": meta["spec"], "planning_note": entry["planning_note"]}
            entry["status"] = "APPROVED"
            message = f"Approved {fid} only. Copy the handover to ChatGPT to authorise external work."
        elif action == "withdraw":
            if status != "APPROVED":
                raise Rejected("Only a not-yet-started approval can be withdrawn.")
            entry["status"], entry["approval"] = "AWAITING APPROVAL", None
            message = "Approval withdrawn; no build authorised."
        elif action == "start_build":
            if status != "APPROVED" or not entry["approval"]:
                raise Rejected("Approve the specific feature before recording a build start.")
            if (entry["approval"]["scope_hash"] != meta["scope_hash"]
                    or entry["approval"]["spec"] != meta["spec"]
                    or entry["approval"]["planning_note"] != entry["planning_note"]):
                raise Rejected("Scope or clarification changed. Withdraw approval and reapprove.")
            if any(not self.dependency_met(d) for d in meta["dependencies"]):
                raise Rejected("Complete and install all required dependencies before recording a build start.")
            entry["status"] = "IN PROGRESS"
            message = "External build recorded as in progress. No code was generated."
        elif action == "report":
            target = body.get("status")
            if status not in ACTIVE_BUILD or target not in ("COMPLETE", "PARTIAL", "BLOCKED"):
                raise Rejected("An approved build is required before recording its outcome.")
            if target == "COMPLETE" and (status != "IN PROGRESS" or fid not in self.installed):
                raise Rejected("Cannot mark complete until an installed release is present and the build is in progress.")
            entry["report"] = self.note(body.get("note"), required=True)
            entry["status"] = target
            if target != "COMPLETE":
                entry["enabled"] = False
            message = f"Recorded {target}: {entry['report']}"
        elif action == "defer":
            if status not in ("PLANNED", "AWAITING APPROVAL", "PARTIAL", "BLOCKED"):
                raise Rejected("Withdraw or finish the active build before deferring.")
            entry["status"] = "DEFERRED"
            message = "Deferred; no implementation authorised."
        else:
            raise Rejected("Unknown registry action.")
        self.commit(state, fid, action.upper(), message)
        return message

    def handover(self, fid):
        entry = self.feature(fid)
        if entry["status"] not in ACTIVE_BUILD or not entry["approval"]:
            raise Rejected("Approve this feature first to generate an authorised handover.")
        a = entry["approval"]
        if (a["scope_hash"] != self.catalog[fid]["scope_hash"] or a["spec"] != self.catalog[fid]["spec"]
                or a["planning_note"] != entry["planning_note"]
                or any(not self.dependency_met(d) for d in self.catalog[fid]["dependencies"])):
            raise Rejected("Approval, scope or dependencies no longer match; review before handing over.")
        queue_reference = (f"Batch approval reference: {a['batch_id']}; approved roadmap revision {a['roadmap_revision']}. "
                           "Only this promoted feature is authorised; other queue entries remain waiting.\n" if "batch_id" in a else "")
        return (f"I approve {fid} — {self.catalog[fid]['title']} only. "
                "Implement it according to the agreed Features.txt development roadmap, "
                "test it, report resource estimates and update the feature register. "
                "Do not implement any subsequent feature without my explicit approval.\n\n"
                f"Local approval reference: {a['id']} ({a['at']}).\n"
                f"{queue_reference}"
                f"Roadmap revision: {self.roadmap['revision']}; scope SHA-256: {a['scope_hash']}.\n"
                "Approved scope (review against the current files before implementation):\n"
                f"{a['spec']}\n\n"
                f"Planning note: {a['planning_note'] or '(none)'}\n"
                "Remaining ChatGPT plan allowance: unknown. Preserve data, stable IDs and offline "
                "operation. Back up before changes. No autonomous code generation or external API. "
                "If scope or dependencies differ, pause and ask before changes.\n"
                "This request must be copied into ChatGPT manually; no approval or status was sent automatically.")

    def backup(self, progress_path):
        """Create a consistent SQLite snapshot even if the course is running."""
        dest_root = self.data_dir / "backups"
        dest_root.mkdir(parents=True, exist_ok=True)
        name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
        temp = Path(tempfile.mkdtemp(prefix=".backup-", dir=dest_root))
        files = []
        try:
            progress_path = Path(progress_path)
            if progress_path.exists():
                source = sqlite3.connect(progress_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
                try:
                    target = sqlite3.connect(temp / "progress.sqlite3")
                    try:
                        source.backup(target)
                        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                            raise ValueError("Backup integrity check failed.")
                    finally:
                        target.close()
                finally:
                    source.close()
                files.append("progress.sqlite3")
            (temp / "manager.json").write_bytes(self.path.read_bytes())
            (temp / "Features.txt").write_text(roadmap.render(self.roadmap), encoding="utf-8")
            (temp / "features.json").write_text(roadmap.encoded(self.roadmap), encoding="utf-8")
            files.extend(["manager.json", "Features.txt", "features.json"])
            metadata = {"created": now(), "files": {p: hashlib.sha256((temp / p).read_bytes()).hexdigest() for p in files},
                        "progress_present": "progress.sqlite3" in files}
            write_json_atomic(temp / "backup.json", metadata)
            dest = dest_root / name
            temp.rename(dest)
            return {"name": name, "path": str(dest), **metadata}
        finally:
            if temp.exists():
                import shutil
                shutil.rmtree(temp)
