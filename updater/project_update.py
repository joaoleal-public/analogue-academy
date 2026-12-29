#!/usr/bin/env python3
"""Analogue Academy F10: offline, journalled source updates (Python 3.10+)."""
from __future__ import annotations

import argparse
import atexit
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import sys
import tempfile
import textwrap
import time
import unicodedata
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

VERSION = "1.1.0"
ROOT_FILES = {".gitignore", "README.md", "Features.txt", "CHANGELOG.md",
              "run.py", "manage.py", "Start-Windows.bat", "Start-Manager-Windows.bat",
              "start.sh", "start-manager.sh", "requirements.txt", "LICENSE", "LICENSE.txt"}
SOURCE_DIRS = {"academy", "content", "static", "manager", "tests", "docs", "assets", "vendor"}
EXCLUDED = {".git", ".svn", ".hg", ".venv", "venv", "node_modules", "__pycache__",
            ".pytest_cache", ".mypy_cache", "data", "backups", "updates", "updater",
            ".env", ".DS_Store", "Thumbs.db", "desktop.ini"}
REQUIRED = {"run.py", "academy/course.py", "content/manifest.json"}
FILE_LIMIT = 64 * 1024 * 1024
TOTAL_LIMIT = 256 * 1024 * 1024
MANIFEST_LIMIT = 2 * 1024 * 1024
MAX_FILES = 4000
CHUNK = 1024 * 1024
HASH_RE = re.compile(r"[0-9a-f]{64}")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
DEVICE = re.compile(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?")
PENDING = {"PREPARING", "APPLYING", "RECOVERY_REQUIRED"}


class UpdateError(RuntimeError):
    """Refused or failed safe update operation."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]


def compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise UpdateError(f"Duplicate JSON key: {key}")
        out[key] = value
    return out


def parse_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=no_duplicates,
                          parse_constant=lambda x: (_ for _ in ()).throw(UpdateError(f"Invalid JSON number: {x}")))
    except (ValueError, UnicodeError, RecursionError) as e:
        raise UpdateError(f"Invalid JSON: {e}") from e


def read_json(path):
    if path.stat().st_size > MANIFEST_LIMIT * 8:
        raise UpdateError(f"Unusually large metadata: {path.name}")
    return parse_json(path.read_bytes())


def sync_directory(path):
    # Directory metadata durability where the platform supports directory fsync.
    if os.name != "nt":
        try:
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try: os.fsync(fd)
            finally: os.close(fd)
        except OSError:
            pass


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".f10-write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
        sync_directory(path.parent)
    finally:
        try: os.unlink(name)
        except FileNotFoundError: pass


def atomic_json(path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8") + b"\n")


def digest_stream(stream, output=None, size_limit=FILE_LIMIT):
    h = hashlib.sha256()
    size = 0
    while True:
        chunk = stream.read(CHUNK)
        if not chunk: break
        size += len(chunk)
        if size > size_limit:
            raise UpdateError("File exceeds the configured size limit.")
        h.update(chunk)
        if output is not None: output.write(chunk)
    return h.hexdigest(), size


def hash_file(path, limit=FILE_LIMIT):
    with path.open("rb") as file:
        return digest_stream(file, size_limit=limit)[0]


def reparse(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def lst(path):
    try: return path.lstat()
    except FileNotFoundError: return None


def regular(path):
    st = lst(path)
    if st is None or reparse(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
        raise UpdateError(f"Not a regular, non-linked file: {path}")
    return st


def directory(path):
    st = lst(path)
    if st is None or reparse(st) or not stat.S_ISDIR(st.st_mode):
        raise UpdateError(f"Not a real directory: {path}")
    return path


def root_path(path):
    p = Path(path).expanduser().absolute()
    directory(p)
    return p.resolve(strict=True)


def norm_key(value):
    return unicodedata.normalize("NFC", value).casefold()


def component(name):
    if (not name or name in (".", "..") or len(name) > 160 or name[-1] in ". "
        or any(ord(c) < 32 or ord(c) == 127 or c in '<>:"\\|?*' for c in name)
        or any(unicodedata.category(c) in ("Cc", "Cf") for c in name)
        or DEVICE.fullmatch(name) or unicodedata.normalize("NFC", name) != name):
        raise UpdateError(f"Unsafe or non-portable path component: {name!r}")


def split_rel(path):
    if not isinstance(path, str) or not path or len(path) > 240 or path.startswith("/") or "\\" in path:
        raise UpdateError(f"Unsafe relative path: {path!r}")
    parts = path.split("/")
    if len(parts) > 20:
        raise UpdateError("Path exceeds the depth limit.")
    for part in parts: component(part)
    return parts


def ignored(name):
    return (norm_key(name) in {norm_key(n) for n in EXCLUDED}
            or name.lower().endswith((".pyc", ".pyo", ".sqlite", ".sqlite3", ".db", "-wal", "-shm", "-journal"))
            or name.lower().startswith((".env.", ".f10-write-"))
            or name.endswith("~"))


def source_parts(path):
    parts = split_rel(path)
    if (len(parts) == 1 and parts[0] not in ROOT_FILES) or (len(parts) > 1 and parts[0] not in SOURCE_DIRS):
        raise UpdateError(f"Disallowed source path: {path}")
    if any(ignored(p) for p in parts):
        raise UpdateError(f"Runtime/cache/protected path is not a source target: {path}")
    return parts


def check_case(parent, part):
    if lst(parent) is None:
        return
    directory(parent)
    for entry in parent.iterdir():
        if norm_key(entry.name) == norm_key(part) and entry.name != part:
            raise UpdateError(f"Case/Unicode collision: {entry.name!r} vs {part!r}")


def target_path(root, relative, create_parents=False):
    """Resolve only allowlisted source paths; prohibit symlink/junction traversal."""
    parts = source_parts(relative)
    current = root
    for part in parts[:-1]:
        check_case(current, part)
        current = current / part
        st = lst(current)
        if st is None:
            if create_parents:
                current.mkdir()
            else:
                continue
        else:
            directory(current)
    check_case(current, parts[-1])
    path = current / parts[-1]
    if lst(path) is not None:
        regular(path)
    return path


def check_tree_paths(paths):
    """Detect case collisions, including directories, and file/parent conflicts."""
    seen = {}
    types = {}
    for path in paths:
        parts = source_parts(path)
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            key = norm_key(prefix)
            if key in seen and seen[key] != prefix:
                raise UpdateError(f"Case/Unicode collision: {seen[key]} and {prefix}")
            seen[key] = prefix
            kind = "file" if i == len(parts) else "directory"
            if key in types and types[key] != kind:
                raise UpdateError(f"File/directory collision: {prefix}")
            types[key] = kind


def source_inventory(root):
    root = root_path(root)
    result = {}
    total = 0
    def add(path, relative):
        nonlocal total
        source_parts(relative)
        st = regular(path)
        total += st.st_size
        if st.st_size > FILE_LIMIT or total > TOTAL_LIMIT or len(result) >= MAX_FILES:
            raise UpdateError("Source inventory exceeds bundle limits.")
        result[relative] = hash_file(path)

    def visit(folder, relative):
        directory(folder)
        for child in sorted(folder.iterdir(), key=lambda p: p.name):
            if ignored(child.name): continue
            component(child.name)
            rel = relative + "/" + child.name
            st = child.lstat()
            if reparse(st):
                raise UpdateError(f"Linked source entry: {rel}")
            if stat.S_ISDIR(st.st_mode):
                visit(child, rel)
            else:
                add(child, rel)

    for path in sorted(root.iterdir(), key=lambda p: p.name):
        # Case aliases of protected source roots cannot be treated as unrelated.
        known = ROOT_FILES | SOURCE_DIRS
        if path.name not in known and norm_key(path.name) in {norm_key(x) for x in known}:
            raise UpdateError(f"Non-canonical source entry: {path.name}")
        if path.name in ROOT_FILES:
            add(path, path.name)
        elif path.name in SOURCE_DIRS:
            visit(path, path.name)
    check_tree_paths(result)
    if not REQUIRED.issubset(result):
        raise UpdateError("This is not an Analogue Academy project root (required source files missing).")
    return result


def fingerprint(files):
    return hashlib.sha256(compact(sorted(files.items()))).hexdigest()


def hash_value(x):
    return isinstance(x, str) and HASH_RE.fullmatch(x) is not None


def short_string(value, field, limit=4000, allow_empty=False):
    if not isinstance(value, str) or len(value) > limit or (not value.strip() and not allow_empty):
        raise UpdateError(f"Invalid {field}.")
    if any(ord(c) < 32 and c not in "\r\n\t" for c in value) or "\x7f" in value:
        raise UpdateError(f"Control characters in {field}.")
    return value


def validate_manifest(m):
    keys = {"schema", "product", "update_id", "feature_id", "base_release", "target_release",
            "description", "supplied_validation", "base_fingerprint", "target_fingerprint", "changes"}
    if not isinstance(m, dict) or set(m) != keys or type(m["schema"]) is not int or m["schema"] != 1 or m["product"] != "Analogue Academy":
        raise UpdateError("Unsupported or malformed manifest.")
    if not isinstance(m["update_id"], str) or not ID_RE.fullmatch(m["update_id"]):
        raise UpdateError("Invalid update ID.")
    component(m["update_id"])
    if not isinstance(m["feature_id"], str) or not re.fullmatch(r"F\d{2,3}", m["feature_id"]):
        raise UpdateError("A single feature ID (e.g. F08) is required.")
    for key in ("base_release", "target_release"):
        short_string(m[key], key, 100)
    short_string(m["description"], "description")
    short_string(m["supplied_validation"], "supplied validation", allow_empty=True)
    for key in ("base_fingerprint", "target_fingerprint"):
        if not hash_value(m[key]): raise UpdateError(f"Invalid {key}.")
    if m["base_fingerprint"] == m["target_fingerprint"]:
        raise UpdateError("No source change.")
    changes = m["changes"]
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_FILES:
        raise UpdateError("Invalid change list length.")
    seen = set(); total = 0
    for c in changes:
        if not isinstance(c, dict) or set(c) != {"path", "op", "before", "after", "size", "executable"}:
            raise UpdateError("Malformed change entry.")
        path = c["path"]
        source_parts(path)
        if norm_key(path) in seen: raise UpdateError(f"Duplicate change target: {path}")
        seen.add(norm_key(path))
        before, after = c["before"], c["after"]
        if (before is not None and not hash_value(before)) or (after is not None and not hash_value(after)) or before == after:
            raise UpdateError(f"Invalid before/after hashes for {path}.")
        op = "add" if before is None else ("delete" if after is None else "replace")
        if c["op"] != op or type(c["size"]) is not int or not 0 <= c["size"] <= FILE_LIMIT or type(c["executable"]) is not bool:
            raise UpdateError(f"Invalid metadata for {path}.")
        if after is None and (c["size"] != 0 or c["executable"]):
            raise UpdateError("Deletion cannot contain payload metadata.")
        if path in REQUIRED and op == "delete":
            raise UpdateError(f"Cannot delete required project marker: {path}")
        total += c["size"]
    if total > TOTAL_LIMIT: raise UpdateError("Bundle payload exceeds limit.")
    check_tree_paths(c["path"] for c in changes)
    return m


def zip_entry_ok(info):
    # No directory entries are needed; never extract a ZIP into the project.
    if info.is_dir() or info.orig_filename != info.filename or info.flag_bits & 1:
        raise UpdateError(f"Invalid/encrypted ZIP entry: {info.filename!r}")
    mode = (info.external_attr >> 16) & 0xffff
    ftype = stat.S_IFMT(mode)
    if ftype not in (0, stat.S_IFREG) or info.external_attr & (0x10 | 0x400):
        raise UpdateError(f"ZIP special/reparse entry: {info.filename}")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise UpdateError("Unsupported ZIP compression.")
    if info.file_size < 0 or info.file_size > FILE_LIMIT:
        raise UpdateError("ZIP entry is too large.")
    split_rel(info.filename)


class Bundle:
    """Open ZIP, validate manifest and all payloads; extraction is explicit and bounded."""
    def __init__(self, path):
        self.path = Path(path)
        self.zf = zipfile.ZipFile(self.path, "r")
        try:
            infos = self.zf.infolist()
            if len(infos) > MAX_FILES + 1:
                raise UpdateError("Too many archive entries.")
            seen = set()
            for item in infos:
                zip_entry_ok(item)
                if norm_key(item.filename) in seen:
                    raise UpdateError(f"Duplicate/case-colliding ZIP entry: {item.filename}")
                seen.add(norm_key(item.filename))
            self.entries = {x.filename: x for x in infos}
            i = self.entries.get("manifest.json")
            if i is None or i.file_size > MANIFEST_LIMIT:
                raise UpdateError("Missing or oversized manifest.")
            self.manifest = validate_manifest(parse_json(self.zf.read(i)))
            expected = {"manifest.json"} | {"payload/" + c["path"] for c in self.manifest["changes"] if c["after"] is not None}
            if set(self.entries) != expected:
                raise UpdateError("Archive contains missing or undeclared entries.")
            for c in self.manifest["changes"]:
                if c["after"] is not None: self.payload(c)
        except BaseException:
            self.zf.close()
            raise

    def payload(self, change, target=None):
        info = self.entries["payload/" + change["path"]]
        if info.file_size != change["size"]:
            raise UpdateError(f"Payload size mismatch: {change['path']}")
        with self.zf.open(info) as inp:
            if target is None:
                h, size = digest_stream(inp)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out:
                    h, size = digest_stream(inp, out)
                    out.flush()
                    os.fsync(out.fileno())
        if h != change["after"] or size != change["size"]:
            raise UpdateError(f"Payload hash mismatch: {change['path']}")

    def __enter__(self): return self
    def __exit__(self, *_): self.zf.close()


def make_bundle(base, target, out, *, update_id, feature_id, base_release, target_release,
                description, supplied_validation=""):
    base, target = root_path(base), root_path(target)
    if base == target: raise UpdateError("Before and after trees must be distinct.")
    out = Path(out).absolute()
    if any(out.resolve().is_relative_to(root) for root in (base, target)):
        raise UpdateError("Write the bundle outside both source trees.")
    if lst(out) is not None: raise UpdateError("Bundle already exists; choose a fresh name.")
    old, new = source_inventory(base), source_inventory(target)
    changes = []
    for path in sorted(set(old) | set(new)):
        if old.get(path) == new.get(path): continue
        dest = target / path
        changes.append({"path": path, "op": "add" if path not in old else "delete" if path not in new else "replace",
                        "before": old.get(path), "after": new.get(path),
                        "size": dest.stat().st_size if path in new else 0,
                        "executable": bool(dest.stat().st_mode & 0o111) if path in new and os.name != "nt" else path.endswith(".sh") and path in new})
    manifest = validate_manifest({"schema": 1, "product": "Analogue Academy",
        "update_id": update_id, "feature_id": feature_id, "base_release": base_release,
        "target_release": target_release, "description": description,
        "supplied_validation": supplied_validation, "base_fingerprint": fingerprint(old),
        "target_fingerprint": fingerprint(new), "changes": changes})
    if not out.parent.is_dir():
        raise UpdateError("Bundle output directory must already exist.")
    fd, name = tempfile.mkstemp(prefix=".f10-bundle-", suffix=".zip", dir=out.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
            for c in changes:
                if c["after"] is not None:
                    z.write(target_path(target, c["path"]), "payload/" + c["path"])
        with Bundle(name):
            pass
        if source_inventory(base) != old or source_inventory(target) != new:
            raise UpdateError("Source tree changed during bundle creation.")
        # Exclusive destination creation avoids replacing an existing release.
        created = False
        try:
            with open(name, "rb") as source, out.open("xb") as dest:
                created = True
                shutil.copyfileobj(source, dest)
                dest.flush(); os.fsync(dest.fileno())
            with Bundle(out):
                pass
            sync_directory(out.parent)
        except BaseException:
            if created:
                out.unlink(missing_ok=True)
            raise
    finally:
        Path(name).unlink(missing_ok=True)
    return manifest


def projected(files, changes):
    result = dict(files)
    for c in changes:
        if result.get(c["path"]) != c["before"]:
            raise UpdateError(f"Base file conflict: {c['path']}")
        if c["after"] is None: del result[c["path"]]
        else: result[c["path"]] = c["after"]
    check_tree_paths(result)
    if not REQUIRED.issubset(result):
        raise UpdateError("Target would remove a required project marker.")
    return result


def plan(root, manifest):
    root = root_path(root)
    current = source_inventory(root)
    conflicts = [c["path"] for c in manifest["changes"] if current.get(c["path"]) != c["before"]]
    if conflicts: raise UpdateError("Base file conflict(s): " + ", ".join(conflicts))
    if fingerprint(current) != manifest["base_fingerprint"]:
        raise UpdateError("Source fingerprint mismatch (different release or modified tracked files).")
    for c in manifest["changes"]: target_path(root, c["path"])
    after = projected(current, manifest["changes"])
    if fingerprint(after) != manifest["target_fingerprint"]:
        raise UpdateError("Projected target fingerprint mismatch.")
    return current, after


class FileLock:
    """Cross-process OS advisory lock. Never signal or kill another process."""
    def __init__(self, path, label):
        self.path = path
        self.label = label
    def __enter__(self):
        if lst(self.path) is not None: regular(self.path)
        self.file = self.path.open("a+b")
        try:
            self.file.seek(0, 2)
            if self.file.tell() == 0:
                self.file.write(b"0"); self.file.flush()
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            self.file.close()
            raise UpdateError(f"{self.label} is in use; close it and retry.") from e
        return self
    def __exit__(self, *_): self.file.close()


def history_root(project):
    return project.parent / (project.name + ".update-history")


def check_known_ports(project):
    ports = {8765, 8766}
    data = project / "data"
    if lst(data) is not None:
        directory(data)
        settings = data / "manager.json"
        if lst(settings) is not None:
            regular(settings)
            try:
                port = read_json(settings)["features"]["F01"]["settings"]["course_port"]
                if type(port) is not int or not 1024 <= port <= 65535: raise ValueError("invalid course port")
                ports.add(port)
            except (KeyError, TypeError, ValueError, UpdateError) as e:
                raise UpdateError("Cannot verify configured course port; inspect manager.json before updating.") from e
    for port in sorted(ports):
        with socket.socket() as sock:
            sock.settimeout(.18)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                raise UpdateError(f"Loopback port {port} is in use. Close the app/manager or other listener yourself.")


@contextlib.contextmanager
def locked_project(project):
    project = root_path(project)
    history = history_root(project)
    # This sibling is deliberately outside the source tree.
    if lst(history) is None: history.mkdir()
    else: directory(history)
    with FileLock(history / "update.lock", "Another updater"):
        with contextlib.ExitStack() as stack:
            data = project / "data"
            if lst(data) is not None:
                directory(data)
                stack.enter_context(FileLock(data / "manager.lock", "Feature Manager/data lock"))
            check_known_ports(project)
            yield history


def copy_checked(source, dest, expected, limit=TOTAL_LIMIT):
    regular(source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as inp, dest.open("xb") as out:
        digest, _ = digest_stream(inp, out, size_limit=limit)
        out.flush()
        os.fsync(out.fileno())
    shutil.copystat(source, dest)
    if digest != expected or hash_file(dest, limit) != expected:
        raise UpdateError(f"Backup/staging verification failed: {dest.name}")


def backup_create(project, history, name, source_files):
    backups = history / "backups"
    if lst(backups) is None: backups.mkdir()
    else: directory(backups)
    final = backups / name
    if lst(final) is not None: raise UpdateError("Backup ID already exists.")
    temp = Path(tempfile.mkdtemp(prefix=".preparing-", dir=backups))
    data_files = {}
    try:
        for path, digest in source_files.items():
            copy_checked(target_path(project, path), temp / "source" / path, digest)
        if source_inventory(project) != source_files:
            raise UpdateError("Source changed during backup; stop and retry.")
        data = project / "data"
        if lst(data) is not None:
            directory(data)
            dest = temp / "data"
            dest.mkdir()
            # Preserve known learner data, other regular configuration files,
            # and nested data. Do not copy lock/log/cache/backup or SQLite sidecars.
            def backup_data(folder, rel=""):
                directory(folder)
                for child in sorted(folder.iterdir(), key=lambda p:p.name):
                    name = child.name
                    if norm_key(name) in {"backups", "manager.lock", "__pycache__"} or name.endswith((".log", "-wal", "-shm", "-journal", ".tmp", ".pyc")):
                        continue
                    component(name)
                    relative = rel + name
                    st = child.lstat()
                    if reparse(st): raise UpdateError(f"Linked data entry: {relative}")
                    if stat.S_ISDIR(st.st_mode):
                        backup_data(child, relative + "/")
                        continue
                    regular(child)
                    destfile = dest / relative
                    destfile.parent.mkdir(parents=True, exist_ok=True)
                    # SQLite databases are backed up through SQLite, not copied raw.
                    if child.suffix.lower() in (".sqlite", ".sqlite3", ".db"):
                        src = sqlite3.connect(child.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
                        try:
                            out = sqlite3.connect(destfile)
                            try:
                                deadline = time.monotonic() + 30
                                def progress(status, remaining, total):
                                    if time.monotonic() > deadline:
                                        raise UpdateError(f"SQLite backup timed out: {relative}")
                                src.backup(out, pages=128, progress=progress, sleep=.05)
                                if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                                    raise UpdateError(f"SQLite integrity check failed: {relative}")
                            finally: out.close()
                        finally: src.close()
                        data_files[relative] = hash_file(destfile, TOTAL_LIMIT)
                    else:
                        digest = hash_file(child, TOTAL_LIMIT)
                        copy_checked(child, destfile, digest)
                        data_files[relative] = digest
            backup_data(data)
        meta = {"schema": 1, "created": now(), "source_fingerprint": fingerprint(source_files),
                "source": source_files, "data": data_files,
                "data_exclusions": ["backups", "manager.lock", "logs", "SQLite sidecars", "cache/temp"]}
        atomic_json(temp / "backup.json", meta)
        verify_backup(temp, source_files)
        temp.rename(final)
        sync_directory(backups)
        return final
    except BaseException:
        # Keep incomplete backups outside final directory, clearly named; no
        # source mutation may follow a failed backup.
        raise


def verify_backup(path, source_files=None):
    directory(path)
    regular(path / "backup.json")
    doc = read_json(path / "backup.json")
    if (not isinstance(doc, dict) or doc.get("schema") != 1 or not isinstance(doc.get("source"), dict)
            or not isinstance(doc.get("data"), dict)):
        raise UpdateError("Malformed backup metadata.")
    files = doc["source"]
    check_tree_paths(files)
    if doc.get("source_fingerprint") != fingerprint(files) or (source_files is not None and files != source_files):
        raise UpdateError("Backup fingerprint mismatch.")
    directory(path / "source")
    for relative, digest in files.items():
        if not hash_value(digest) or hash_file(target_path(path / "source", relative)) != digest:
            raise UpdateError(f"Backup source verification failed: {relative}")
    for relative, digest in doc["data"].items():
        parts = split_rel(relative)
        directory(path / "data")
        loc = path / "data"
        for comp in parts[:-1]:
            loc = directory(loc / comp)
        loc = loc / parts[-1]
        regular(loc)
        if not hash_value(digest) or hash_file(loc, TOTAL_LIMIT) != digest:
            raise UpdateError(f"Backup learner data verification failed: {relative}")
    return doc


def transactions_dir(history, create=False):
    if lst(history) is None:
        if not create: return None
        history.mkdir()
    directory(history)
    path = history / "transactions"
    if lst(path) is None:
        if not create: return None
        path.mkdir()
    return directory(path)


def safe_id(value):
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise UpdateError("Invalid transaction ID.")
    component(value)
    return value


def validate_journal(j, dirname):
    required = {"schema", "id", "created", "updated", "status", "direction", "origin_transaction",
                "manifest", "changes", "backup", "before_fingerprint", "after_fingerprint",
                "attempted", "events", "validation", "recovery_issues"}
    if not isinstance(j, dict) or set(j) != required or type(j.get("schema")) is not int or j.get("schema") != 1 or j.get("id") != dirname:
        raise UpdateError("Invalid transaction journal.")
    for key in ("created", "updated"):
        if not isinstance(j[key], str) or not j[key]:
            raise UpdateError("Invalid transaction timestamp.")
    for key in ("validation", "recovery_issues"):
        if not isinstance(j[key], list) or not all(isinstance(x, str) for x in j[key]):
            raise UpdateError("Invalid journal records.")
    safe_id(dirname)
    m = validate_manifest(j.get("manifest"))
    direction = j.get("direction")
    if direction not in ("apply", "rollback"):
        raise UpdateError("Invalid transaction direction.")
    if j.get("status") not in PENDING | {"COMMITTED", "ABORTED", "RECOVERED"}:
        raise UpdateError("Invalid transaction status.")
    if j.get("backup") != dirname or not isinstance(j.get("events"), list) or not isinstance(j.get("attempted"), list):
        raise UpdateError("Invalid transaction metadata.")
    if (j.get("before_fingerprint"), j.get("after_fingerprint")) != (
        (m["base_fingerprint"], m["target_fingerprint"]) if direction == "apply"
        else (m["target_fingerprint"], m["base_fingerprint"])):
        raise UpdateError("Journal fingerprint mismatch.")
    changes = j.get("changes")
    if not isinstance(changes, list) or len(changes) != len(m["changes"]):
        raise UpdateError("Journal change mismatch.")
    for c, original in zip(changes, m["changes"]):
        if not isinstance(c, dict) or set(c) != set(original) or c["path"] != original["path"]:
            raise UpdateError("Journal target mismatch.")
        source_parts(c["path"])
        if direction == "apply":
            if c != original: raise UpdateError("Journal does not match manifest.")
        else:
            if (c["before"], c["after"]) != (original["after"], original["before"]):
                raise UpdateError("Rollback journal hash mismatch.")
            op = "add" if c["before"] is None else "delete" if c["after"] is None else "replace"
            if c["op"] != op or type(c["size"]) is not int or not 0 <= c["size"] <= FILE_LIMIT or type(c["executable"]) is not bool:
                raise UpdateError("Invalid rollback change.")
    paths = [c["path"] for c in changes]
    if j["attempted"] != paths[:len(j["attempted"])]:
        raise UpdateError("Invalid attempted-file sequence.")
    if j["status"] == "COMMITTED" and j["attempted"] != paths:
        raise UpdateError("A committed transaction must record every file.")
    if j["status"] == "PREPARING" and j["attempted"]:
        raise UpdateError("Preparing transaction cannot contain attempted writes.")
    if not all(isinstance(e, dict) and set(e) == {"at", "status", "note"}
               and all(isinstance(e[k], str) for k in e) for e in j["events"]):
        raise UpdateError("Invalid journal event records.")
    if direction == "rollback": safe_id(j.get("origin_transaction"))
    elif j.get("origin_transaction") is not None: raise UpdateError("Unexpected transaction origin.")
    return j


def read_journals(history):
    folder = transactions_dir(history)
    if folder is None: return []
    result = []
    for path in folder.iterdir():
        directory(path)
        safe_id(path.name)
        journal = path / "journal.json"
        if lst(journal) is None:
            # Directory could be created immediately before first journal write.
            # No source operation is permitted until a durable APPLYING journal.
            if any(not x.name.startswith(".f10-write-") for x in path.iterdir()):
                raise UpdateError(f"Unrecognised transaction folder {path.name}. Inspect history before continuing.")
            continue
        regular(journal)
        result.append(validate_journal(read_json(journal), path.name))
    return sorted(result, key=lambda x: (x["created"], x["id"]))


def pending_journal(history):
    pending = [j for j in read_journals(history) if j["status"] in PENDING]
    if len(pending) > 1:
        raise UpdateError("Multiple pending transactions; manual review required.")
    return pending[0] if pending else None


def require_no_pending(history):
    pending = pending_journal(history)
    if pending:
        raise UpdateError(f"Interrupted transaction {pending['id']} needs recovery before another update.")


def backup_path(history, jid):
    safe_id(jid)
    return history / "backups" / jid


def journal_path(history, jid):
    return directory(transactions_dir(history) / safe_id(jid)) / "journal.json"


def journal_save(history, journal):
    validate_journal(journal, journal["id"])
    atomic_json(journal_path(history, journal["id"]), journal)


def event(history, journal, status=None, note=None):
    if status is not None: journal["status"] = status
    journal["updated"] = now()
    journal["events"].append({"at": journal["updated"], "status": journal["status"], "note": str(note or "")})
    journal_save(history, journal)


def make_journal(history, manifest, direction, changes, origin=None):
    jid = stamp()
    folder = transactions_dir(history, create=True) / jid
    folder.mkdir()
    before = manifest["base_fingerprint"] if direction == "apply" else manifest["target_fingerprint"]
    after = manifest["target_fingerprint"] if direction == "apply" else manifest["base_fingerprint"]
    j = {"schema": 1, "id": jid, "created": now(), "updated": now(),
         "status": "PREPARING", "direction": direction, "origin_transaction": origin,
         "manifest": manifest, "changes": changes, "backup": jid,
         "before_fingerprint": before, "after_fingerprint": after,
         "attempted": [], "events": [], "validation": [],
         "recovery_issues": []}
    event(history, j, note="Confirmed operation; no project source changed yet.")
    return j


def summarize(j):
    m = j["manifest"]
    return {"transaction_id": j["id"], "update_id": m["update_id"], "feature_id": m["feature_id"],
            "direction": j["direction"], "origin_transaction": j["origin_transaction"],
            "date": j["created"], "updated": j["updated"], "status": j["status"],
            "base_release": m["base_release"] if j["direction"] == "apply" else m["target_release"],
            "target_release": m["target_release"] if j["direction"] == "apply" else m["base_release"],
            "description": m["description"], "supplied_validation_unverified": m["supplied_validation"],
            "before_fingerprint": j["before_fingerprint"], "after_fingerprint": j["after_fingerprint"],
            "backup": "backups/" + j["backup"], "changes": j["changes"], "validation": j["validation"],
            "events": j["events"], "recovery_issues": j["recovery_issues"]}


def history_text(records):
    lines = ["# Analogue Academy update history", "", "Generated from transaction journals; do not edit this summary.",
             "Source fingerprints validate bytes, not bundle authenticity. Learner progress is never rolled back here.", ""]
    if not records: lines.append("No transactions recorded.")
    for item in reversed(records):
        lines.extend([f"## {item['update_id']} — {item['direction'].upper()} — {item['status']}", "",
            f"- Transaction: `{item['transaction_id']}` | {item['date']}",
            f"- Feature: {item['feature_id']} | {item['base_release']} → {item['target_release']}",
            f"- Backup: `{item['backup']}` (if completed)",
            f"- Before: `{item['before_fingerprint']}`",
            f"- After: `{item['after_fingerprint']}`", "",
            item["description"], "", "### Files"])
        for c in item["changes"]:
            lines.append(f"- {c['op']}: `{c['path']}` — {c['before'] or '(absent)'} → {c['after'] or '(absent)'}")
        lines.extend(["", "### Validation and events"])
        for value in item["validation"]: lines.append(f"- Observed: {value}")
        if item["supplied_validation_unverified"]:
            lines.append("- Supplied release note (not independently executed by updater): " + item["supplied_validation_unverified"])
        for value in item["events"]:
            lines.append(f"- {value['at']} · {value['status']}: {value['note']}")
        for value in item["recovery_issues"]: lines.append("- Recovery issue: " + value)
        lines.append("")
    return "\n".join(lines) + "\n"


def refresh_history(history):
    records = [summarize(j) for j in read_journals(history)]
    atomic_json(history / "history.json", {"schema": 1, "transactions": records})
    atomic_bytes(history / "CHANGELOG.md", history_text(records).encode("utf-8"))
    return records


def maybe_refresh(history):
    try:
        refresh_history(history)
    except (OSError, UpdateError, ValueError) as e:
        print(f"Warning: transaction journal retained, summary refresh failed: {e}. Run history --refresh.", file=sys.stderr)


def stage_dir(history, j):
    return directory(journal_path(history, j["id"]).parent) / "stage"


def stage_path(stage, c):
    # Stage file names are deterministic numeric/hash IDs, not user paths.
    return stage / (hashlib.sha256(c["path"].encode("utf-8")).hexdigest() + ".payload")


def current_hash(root, path):
    f = target_path(root, path)
    return hash_file(f) if lst(f) is not None else None


def mutate_one(root, c, staged):
    # Recheck just before writing; caller has durable attempted-file journal.
    if current_hash(root, c["path"]) != c["before"]:
        raise UpdateError(f"Concurrent source change detected: {c['path']}")
    dest = target_path(root, c["path"], create_parents=c["after"] is not None)
    if c["after"] is None:
        dest.unlink()
    else:
        regular(staged)
        if hash_file(staged) != c["after"]:
            raise UpdateError(f"Staged file hash mismatch: {c['path']}")
        if os.name != "nt":
            mode = stat.S_IMODE(dest.stat().st_mode) & 0o777 if c["before"] is not None else 0o644
            mode = (mode | 0o100) if c["executable"] else (mode & ~0o111)
            os.chmod(staged, mode)
        # Sibling history normally shares the project filesystem. EXDEV is a
        # detected failure, not a non-atomic fallback/copy into the project.
        os.replace(staged, dest)
    sync_directory(dest.parent)
    if current_hash(root, c["path"]) != c["after"]:
        raise UpdateError(f"Post-write hash mismatch: {c['path']}")


def restore_transaction(project, history, j, reason):
    """Recover only attempted targets whose current bytes match before/after."""
    if j["status"] == "PREPARING":
        j["recovery_issues"] = []
        event(history, j, "ABORTED", reason + " No source mutation was started.")
        return j
    issues = []
    try:
        backup = backup_path(history, j["backup"])
        doc = verify_backup(backup)
        if doc["source_fingerprint"] != j["before_fingerprint"]:
            raise UpdateError("Backup does not match transaction pre-state.")
    except (OSError, UpdateError, ValueError) as e:
        j["recovery_issues"] = [f"Backup not verified: {e}"]
        event(history, j, "RECOVERY_REQUIRED", reason + "; no recovery attempted.")
        return j
    stage = stage_dir(history, j)
    if lst(stage) is None: stage.mkdir()
    else: directory(stage)
    by_path = {c["path"]: c for c in j["changes"]}
    for relative in reversed(j["attempted"]):
        c = by_path[relative]
        try:
            actual = current_hash(project, relative)
            if actual == c["before"]: continue
            if actual != c["after"]:
                raise UpdateError("Unexpected current bytes; will not overwrite local edits.")
            dest = target_path(project, relative, create_parents=c["before"] is not None)
            if c["before"] is None:
                dest.unlink()
            else:
                source = target_path(backup / "source", relative)
                temp = stage / ("restore-" + uuid.uuid4().hex)
                copy_checked(source, temp, c["before"])
                # Backup metadata preserves pre-update file permissions on POSIX.
                os.replace(temp, dest)
            sync_directory(dest.parent)
            if current_hash(project, relative) != c["before"]:
                raise UpdateError("Recovered bytes do not match backup.")
        except (OSError, UpdateError, ValueError) as e:
            issues.append(f"{relative}: {e}")
    try:
        if fingerprint(source_inventory(project)) != j["before_fingerprint"]:
            issues.append("Overall source fingerprint differs from the pre-operation state; inspect unrelated edits/conflicts.")
    except (OSError, UpdateError, ValueError) as e:
        issues.append(f"Could not verify recovered source: {e}")
    j["recovery_issues"] = issues
    if issues:
        event(history, j, "RECOVERY_REQUIRED", reason + "; inspect conflicts and rerun recovery after resolution.")
    else:
        j["validation"].append("Recovered source fingerprint matches pre-operation state.")
        event(history, j, "RECOVERED", reason + "; source restored, learner data unchanged.")
    return j


def execute(project, history, j, files, stage_fn, fault=None):
    """A transaction is journalled before any project source write.

    fault is an internal test seam only, never populated by the CLI/bundle.
    """
    try:
        stage = stage_dir(history, j)
        stage.mkdir()
        for c in j["changes"]:
            if c["after"] is not None:
                stage_fn(c, stage_path(stage, c))
                if hash_file(stage_path(stage, c)) != c["after"]:
                    raise UpdateError(f"Staging hash mismatch: {c['path']}")
        j["validation"].append("All staged payload hashes verified.")
        backup_create(project, history, j["backup"], files)
        verified = verify_backup(backup_path(history, j["backup"]), files)
        j["validation"].append(f"Backup verified: {len(verified['source'])} source and {len(verified['data'])} data files.")
        check_known_ports(project)
        if source_inventory(project) != files:
            raise UpdateError("Project changed after preview/backup; no source files written.")
        # Persist the APPLYING record before any source writes.
        event(history, j, "APPLYING", "Pre-update backup verified; beginning only listed source mutations.")
        for c in j["changes"]:
            j["attempted"].append(c["path"])
            journal_save(history, j)
            if fault: fault("before_mutation", c, j)
            mutate_one(project, c, stage_path(stage, c))
            if fault: fault("after_mutation", c, j)
        if fingerprint(source_inventory(project)) != j["after_fingerprint"]:
            raise UpdateError("Resulting source fingerprint is not the expected target.")
        j["validation"].append("Post-update source fingerprint matches target.")
        j["validation"].append("Source operations do not write learner database or manager registry.")
        # Commit only after all filesystem operations verified.
        event(history, j, "COMMITTED", "Source operation committed successfully.")
    except (Exception, KeyboardInterrupt) as e:
        # A journal write can fail after os.replace; reload durable state instead
        # of trusting a partially modified in-memory journal.
        try:
            disk = validate_journal(read_json(journal_path(history, j["id"])), j["id"])
            if disk["status"] == "COMMITTED":
                maybe_refresh(history)
                return disk
            restore_transaction(project, history, disk, f"Operation failed: {type(e).__name__}: {e}")
            maybe_refresh(history)
            raise UpdateError(f"Update failed; transaction {disk['id']} status {disk['status']}. {e}") from e
        except UpdateError:
            raise
        except (OSError, ValueError) as recovery_error:
            raise UpdateError(f"Operation failed and recovery could not be recorded. Journal {j['id']}; run recover. {recovery_error}") from e
    maybe_refresh(history)
    return j


def apply_bundle(project, bundle_path, *, confirmation, stopped, expected_manifest_hash=None, fault=None):
    project = root_path(project)
    with Bundle(bundle_path) as bundle:
        m = bundle.manifest
        if expected_manifest_hash is not None and hashlib.sha256(compact(m)).hexdigest() != expected_manifest_hash:
            raise UpdateError("Bundle changed after preview; review the new manifest before applying.")
        if not stopped or confirmation != "APPLY " + m["update_id"]:
            raise UpdateError("Application requires stopped-app confirmation and exact update ID.")
        plan(project, m)
        with locked_project(project) as history:
            require_no_pending(history)
            for recorded in read_journals(history):
                if recorded["direction"] == "apply" and recorded["status"] == "COMMITTED" and recorded["manifest"]["update_id"] == m["update_id"]:
                    raise UpdateError("This update ID was already committed. Use a new, reviewed bundle ID for reapplication.")
            files, _ = plan(project, m)
            j = make_journal(history, m, "apply", m["changes"])
            return execute(project, history, j, files, bundle.payload, fault)


def latest_rollback_candidate(history):
    require_no_pending(history)
    entries = read_journals(history)
    rolled_back = {j["origin_transaction"] for j in entries if j["direction"] == "rollback" and j["status"] == "COMMITTED"}
    matches = [j for j in entries if j["direction"] == "apply" and j["status"] == "COMMITTED" and j["id"] not in rolled_back]
    if not matches: raise UpdateError("No compatible committed update remains to roll back.")
    return matches[-1]


def rollback_plan(project, applied):
    project = root_path(project)
    history = history_root(project)
    files = source_inventory(project)
    if fingerprint(files) != applied["after_fingerprint"]:
        raise UpdateError("Current source has changed since the latest update; refusing rollback.")
    source = backup_path(history, applied["backup"])
    backup = verify_backup(source)
    if backup["source_fingerprint"] != applied["before_fingerprint"]:
        raise UpdateError("Original backup does not match the applied update.")
    changes = []
    for original in applied["changes"]:
        before, after = original["after"], original["before"]
        path = original["path"]
        target_path(project, path)
        prev = target_path(source / "source", path) if after is not None else None
        changes.append({"path": path, "before": before, "after": after,
                        "op": "add" if before is None else "delete" if after is None else "replace",
                        "size": prev.stat().st_size if prev else 0,
                        "executable": bool(prev.stat().st_mode & 0o111) if prev and os.name != "nt" else bool(prev and path.endswith(".sh"))})
    if fingerprint(projected(files, changes)) != applied["before_fingerprint"]:
        raise UpdateError("Rollback projection mismatch.")
    return files, source, changes


def rollback(project, *, confirmation, stopped, fault=None):
    project = root_path(project)
    applied = latest_rollback_candidate(history_root(project))
    expected = "ROLLBACK " + applied["manifest"]["update_id"]
    if not stopped or confirmation != expected:
        raise UpdateError("Rollback requires stopped-app confirmation and exact update ID.")
    with locked_project(project) as history:
        fresh = latest_rollback_candidate(history)
        if fresh["id"] != applied["id"]:
            raise UpdateError("Rollback candidate changed; review again.")
        files, source, changes = rollback_plan(project, fresh)
        j = make_journal(history, fresh["manifest"], "rollback", changes, fresh["id"])
        def stage(c, dest): copy_checked(target_path(source / "source", c["path"]), dest, c["after"])
        return execute(project, history, j, files, stage, fault)


def recover(project, *, confirmation, stopped):
    project = root_path(project)
    pending = pending_journal(history_root(project))
    if not pending: raise UpdateError("No interrupted transaction requires recovery.")
    if not stopped or confirmation != "RECOVER " + pending["id"]:
        raise UpdateError("Recovery requires stopped-app confirmation and exact transaction ID.")
    with locked_project(project) as history:
        fresh = pending_journal(history)
        if fresh is None or fresh["id"] != pending["id"]:
            raise UpdateError("Pending transaction changed; review again.")
        j = restore_transaction(project, history, fresh, "Explicit interrupted-update recovery")
        maybe_refresh(history)
        if j["status"] == "RECOVERY_REQUIRED":
            raise UpdateError("Some recovery issues remain; review the journal. " + "; ".join(j["recovery_issues"]))
        return j



# Presentation only. All update, validation, backup, journal and recovery
# operations above remain unchanged.

def terminal_text(value):
    """Display user/file metadata literally; never allow terminal control injection."""
    text = str(value).replace("\r\n", "\n").replace("\t", "    ")
    return "".join(c if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs")
                   else "\\u" + f"{ord(c):04x}" for c in text)


def windows_vt(stream):
    """Enable Windows virtual-terminal processing when supported, otherwise plain text."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetConsoleMode.restype = wintypes.BOOL
        kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.SetConsoleMode.restype = wintypes.BOOL
        handle = kernel.GetStdHandle(-12 if stream is sys.stderr else -11)
        mode = wintypes.DWORD()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        previous = mode.value
        if previous & 0x0004:
            return True
        if not kernel.SetConsoleMode(handle, previous | 0x0004):
            return False
        atexit.register(kernel.SetConsoleMode, handle, previous)
        return True
    except (OSError, AttributeError, ValueError):
        return False


class Terminal:
    """Small dependency-free terminal renderer with safe plain-text fallback."""
    BASIC = {
        "accent": "1;35", "muted": "2", "title": "1", "good": "1;32",
        "warning": "1;33", "bad": "1;31", "banner": "1;37;45",
        "banner_secondary": "37;45", "key": "1;35",
    }
    RGB = {
        "accent": "1;38;2;155;114;207", "muted": "2", "title": "1",
        "good": "1;32", "warning": "1;33", "bad": "1;31",
        "banner": "1;38;2;244;239;250;48;2;47;24;75",
        "banner_secondary": "38;2;200;177;228;48;2;47;24;75",
        "key": "1;38;2;155;114;207",
    }

    def __init__(self, stream=None, width=None):
        self.stream = sys.stdout if stream is None else stream
        try: self.tty = bool(self.stream.isatty())
        except (AttributeError, OSError): self.tty = False
        self.width = max(24, min(104, width if width is not None else shutil.get_terminal_size((88, 24)).columns))
        self.color = self.tty and "NO_COLOR" not in os.environ and os.environ.get("TERM", "") != "dumb" and windows_vt(self.stream)
        self.rgb = self.color and (os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit") or bool(os.environ.get("WT_SESSION")))
        try:
            "─".encode(getattr(self.stream, "encoding", None) or "utf-8")
            self.rule_char = "─" if self.tty else "-"
        except (UnicodeError, LookupError):
            self.rule_char = "-"
        self.rule_char = self.rule_char if self.tty else "-"

    def paint(self, text, role=None):
        plain = terminal_text(text)
        if not self.color or not role:
            return plain
        code = (self.RGB if self.rgb else self.BASIC).get(role)
        return f"\x1b[{code}m{plain}\x1b[0m" if code else plain

    def write(self, text="", role=None):
        print(self.paint(text, role), file=self.stream)

    def wrap(self, value, indent=2, role=None, subsequent=None):
        pad = " " * indent
        later = " " * (indent if subsequent is None else subsequent)
        for line in terminal_text(value).split("\n"):
            if not line:
                self.write()
                continue
            parts = textwrap.wrap(line, width=max(12, self.width - max(len(pad), len(later))),
                                  break_long_words=True, break_on_hyphens=False,
                                  replace_whitespace=False, drop_whitespace=True) or [""]
            for i, part in enumerate(parts):
                self.write((pad if i == 0 else later) + part, role)

    def banner(self):
        self.write()
        first = "  ANALOGUE ACADEMY"
        second = "  PROJECT UPDATER  /  F10 v" + VERSION
        self.write(first.ljust(self.width), "banner")
        if len(second) <= self.width:
            self.write(second.ljust(self.width), "banner_secondary")
        else:
            self.write("  PROJECT UPDATER", "banner_secondary")
            self.write(("  F10 v" + VERSION).ljust(self.width), "banner_secondary")
        self.write()

    def section(self, label):
        self.write()
        self.wrap(label.upper(), 2, "accent")
        self.write("  " + self.rule_char * max(1, self.width - 4), "muted")

    def field(self, label, value, role=None):
        label = terminal_text(label)
        value = terminal_text(value)
        label_width = 16 if self.width >= 64 else 12
        if len(label) >= label_width or self.width < 42:
            self.wrap(label, 2, "muted")
            self.wrap(value, 4, role)
            return
        available = self.width - label_width - 4
        lines = []
        for paragraph in value.split("\n"):
            lines.extend(textwrap.wrap(paragraph, width=max(10, available), break_long_words=True,
                                       break_on_hyphens=False) or [""])
        prefix = "  " + label.ljust(label_width)
        print(self.paint(prefix, "muted") + self.paint(lines[0], role), file=self.stream)
        for line in lines[1:]:
            self.write(" " * len(prefix) + line, role)

    def message(self, label, message, role=None):
        self.write()
        self.wrap(f"[{label}] {message}", 2, role)

    def option(self, number, label, description=""):
        prefix = f"  [{number}] "
        if self.width >= 72:
            left = label.ljust(25)
            available = self.width - len(prefix) - len(left) - 2
            if len(description) <= available:
                print(self.paint(prefix, "key") + self.paint(left, "title") +
                      self.paint("  " + description, "muted"), file=self.stream)
                return
        name = terminal_text(label)
        lines = textwrap.wrap(name, width=max(10, self.width - len(prefix)),
                              break_long_words=True, break_on_hyphens=False) or [""]
        print(self.paint(prefix, "key") + self.paint(lines[0], "title"), file=self.stream)
        for line in lines[1:]:
            self.write(" " * len(prefix) + line, "title")
        # Keep small terminal menus concise; descriptions are secondary to the labels.
        if self.width >= 50 and description:
            self.wrap(description, 6, "muted")

    def prompt(self, label):
        return input(self.paint(f"  {label} ", "key"))


def workspace_summary(project):
    """Lightweight, read-only overview; not a base-compatibility check."""
    try:
        p = root_path(project)
        for marker in REQUIRED:
            regular(target_path(p, marker))
        records = read_journals(history_root(p))
        last = records[-1] if records else None
        pending = [j for j in records if j["status"] in PENDING]
        return ("Project located", last, pending, None)
    except (OSError, UpdateError, ValueError) as e:
        return ("Project or history needs attention", None, [], terminal_text(e))


def draw_menu(project, console):
    console.banner()
    console.field("Project", project)
    label, last, pending, problem = workspace_summary(project)
    console.field("Workspace", label, "warning" if problem else "good")
    if problem:
        console.wrap(problem, 4, "warning")
    if not problem:
        if last:
            console.field("Last update", f"{last['manifest']['update_id']} / {last['status']}",
                          "good" if last["status"] == "COMMITTED" else "warning")
        else:
            console.field("History", "No recorded updates")
        console.field("Recovery", f"{len(pending)} pending transaction(s)" if pending else "No pending transaction",
                      "warning" if pending else "good")
    console.section("Updates")
    console.option("1", "Preview update bundle", "Inspect changes; no files written")
    console.option("2", "Apply update bundle", "Verify, back up, then apply")
    console.section("Recovery")
    console.option("4", "Rollback latest update", "Restore previous source version")
    console.option("5", "Recover interrupted update", "Resolve an unfinished operation")
    console.option("7", "Verify backup", "Check saved files and hashes")
    console.section("Project")
    console.option("3", "View update history", "Versions, changes and outcomes")
    console.option("6", "View project status", "Source fingerprint and pending work")
    console.option("8", "Select project folder", "Use a different project location")
    console.option("0", "Exit")
    console.write()


def change_counts(changes):
    return {op: sum(c["op"] == op for c in changes) for op in ("add", "replace", "delete")}


def print_changes(changes, full_hashes=False, console=None):
    console = console or Terminal()
    counts = change_counts(changes)
    console.section(f"File changes ({len(changes)})")
    labels = [(f"+{counts['add']} add", "good"), (f"~{counts['replace']} replace", "accent"),
              (f"-{counts['delete']} delete", "warning")]
    if sum(len(x[0]) for x in labels) + 8 <= console.width:
        print("  " + "   ".join(console.paint(label, role) for label, role in labels), file=console.stream)
    else:
        for label, role in labels:
            console.wrap(label, role=role)
    full = full_hashes or not console.tty
    for op, role in (("add", "good"), ("replace", "accent"), ("delete", "warning")):
        for c in changes:
            if c["op"] != op:
                continue
            prefix = f"  {op.upper():7} "
            # Render the full path; wrap rather than clip when a path is long.
            path = terminal_text(c["path"])
            parts = textwrap.wrap(path, width=max(10, console.width - len(prefix)),
                                  break_long_words=True, break_on_hyphens=False) or [""]
            print(console.paint(prefix, role) + console.paint(parts[0], "title"), file=console.stream)
            for part in parts[1:]:
                console.write(" " * len(prefix) + part)
            before, after = c["before"], c["after"]
            if full:
                console.wrap("before  " + (before or "(absent)"), 10, "muted")
                console.wrap("after   " + (after or "(absent)"), 10, "muted")
            else:
                console.wrap((before[:12] + "..." if before else "(absent)") + " -> " +
                             (after[:12] + "..." if after else "(absent)"), 10, "muted")
    if not full:
        console.wrap("Hash display abbreviated; use --full-hashes for complete per-file SHA-256 values.", 2, "muted")


def print_plan(project, m, full_hashes=False):
    console = Terminal()
    console.section("Update preview")
    console.field("Update", m["update_id"], "title")
    console.field("Feature", m["feature_id"])
    console.field("Release", m["base_release"] + " -> " + m["target_release"])
    console.wrap(m["description"])
    if m["supplied_validation"]:
        console.section("Supplied release validation")
        console.wrap("Not independently executed by the updater.", role="muted")
        console.wrap(m["supplied_validation"])
    print_changes(m["changes"], full_hashes, console)
    console.section("Integrity and backup")
    console.field("Base SHA-256", m["base_fingerprint"])
    console.field("Target SHA-256", m["target_fingerprint"])
    console.field("History folder", history_root(project))
    console.wrap("Use trusted update bundles only. Hashes verify contents, not authenticity.", role="warning")


def print_history(records, history, details=False):
    console = Terminal()
    if details or not console.tty:
        # Keep complete text/Markdown available for redirected output.
        console.write(history_text(records))
        return
    console.section("Update history")
    if not records:
        console.wrap("No transactions recorded.")
        return
    for item in reversed(records):
        role = "good" if item["status"] == "COMMITTED" else "warning" if item["status"] in PENDING else "bad"
        console.write()
        console.wrap(f"{item['update_id']}  /  {item['direction'].upper()}  /  {item['status']}", role=role)
        console.field("Feature", item["feature_id"])
        console.field("Release", item["base_release"] + " -> " + item["target_release"])
        console.field("Date (UTC)", item["date"])
        console.field("Transaction", item["transaction_id"])
        counts = change_counts(item["changes"])
        console.field("Files", f"+{counts['add']} add, ~{counts['replace']} replace, -{counts['delete']} delete")
        console.wrap(item["description"], 4)
        if item["events"]:
            console.field("Last event", item["events"][-1]["note"])
        for issue in item["recovery_issues"]:
            console.wrap("Recovery issue: " + issue, 4, "warning")
    console.section("Full history")
    console.field("Changelog", history / "CHANGELOG.md")
    console.field("History data", history / "history.json")
    console.wrap("Run history --details for all file hashes, validation notes and recorded events.", role="muted")


def confirm(phrase):
    console = Terminal()
    console.section("Confirmation required")
    console.wrap("Close the course AND Feature Manager, including independently launched instances.", role="warning")
    console.wrap("Do not edit source files during this operation. Known ports/locks are checked, but custom instances may be undetectable.")
    console.wrap("Source changes will occur only after a verified backup. Learner data is not replaced.")
    console.write()
    console.field("Type exactly", phrase, "title")
    console.wrap("This confirms closure and the specific operation. Enter anything else to cancel.", role="muted")
    try: answer = console.prompt("Confirm >").strip()
    except (EOFError, KeyboardInterrupt): return None
    return answer if answer == phrase else None


def menu(project):
    """Windows-friendly launcher; delegates to the unchanged CLI confirmation gates."""
    project = str(Path(project).expanduser().absolute())
    while True:
        console = Terminal()
        draw_menu(project, console)
        try: choice = console.prompt("Select:").strip()
        except (EOFError, KeyboardInterrupt): return 0
        if choice.lower() in ("0", "q"): return 0
        if choice == "8":
            try: value = console.prompt("Project folder (contains run.py):").strip()
            except (EOFError, KeyboardInterrupt): continue
            if not value: continue
            if len(value) > 1 and value[0] == value[-1] == '"': value = value[1:-1]
            try:
                candidate = root_path(value)
                source_inventory(candidate)
                if Path(__file__).resolve().is_relative_to(candidate):
                    raise UpdateError("Keep the updater outside the target project tree.")
                project = str(candidate)
                console.message("PROJECT", "Project location selected.", "good")
            except (OSError, UpdateError, ValueError) as e:
                console.message("REFUSED", f"Project not selected: {e}", "bad")
            continue
        commands = {"1": "plan", "2": "apply", "3": "history", "4": "rollback",
                    "5": "recover", "6": "status", "7": "verify-backup"}
        if choice not in commands:
            console.message("INPUT", "Choose a listed action.", "warning")
            continue
        args = [commands[choice], "--project", project]
        if choice in ("1", "2", "7"):
            try: value = console.prompt("Bundle ZIP path:" if choice != "7" else "Backup transaction ID:").strip()
            except (EOFError, KeyboardInterrupt): continue
            if not value: continue
            if len(value) > 1 and value[0] == value[-1] == '"': value = value[1:-1]
            args.append(value)
        main(args)
        if console.tty:
            try: console.prompt("Press Enter to return to the menu.")
            except (EOFError, KeyboardInterrupt): return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Analogue Academy F10: safe local source update, backup and rollback.")
    parser.add_argument("--version", action="version", version=VERSION)
    default_project = Path(__file__).resolve().parent.parent / "analogue-academy"
    sub = parser.add_subparsers(dest="command", required=True)
    mnu = sub.add_parser("menu", help="Interactive local update menu")
    mnu.add_argument("--project", default=str(default_project))
    pack = sub.add_parser("make-bundle", help="Package changed source files from verified before/after trees.")
    for arg in ("base", "target", "out", "update-id", "feature-id", "base-release", "target-release", "description"):
        pack.add_argument("--" + arg, required=True)
    pack.add_argument("--validation-note", default="", help="Supplied release test notes, not an observed updater test.")
    for command, desc in (("plan", "Read-only bundle preview"), ("apply", "Preview and apply after confirmation"),
                          ("rollback", "Reverse latest compatible source update"), ("recover", "Recover interrupted transaction"),
                          ("history", "Inspect transaction journals"), ("status", "Show current fingerprint and pending status"),
                          ("verify-backup", "Check saved backup hashes")):
        p = sub.add_parser(command, help=desc)
        p.add_argument("--project", default=str(default_project))
        if command in ("plan", "apply"): p.add_argument("bundle")
        if command in ("plan", "apply", "rollback"):
            p.add_argument("--full-hashes", action="store_true", help="Show complete per-file SHA-256 values in terminal previews.")
        if command == "history":
            p.add_argument("--refresh", action="store_true", help="Rebuild local history summaries (no source changes).")
            p.add_argument("--details", action="store_true", help="Show complete changelog and validation details.")
        if command == "verify-backup": p.add_argument("transaction_id")
    args = parser.parse_args(argv)
    console = Terminal()
    try:
        if args.command == "menu":
            return menu(args.project)
        if args.command == "make-bundle":
            m = make_bundle(args.base, args.target, args.out, update_id=args.update_id, feature_id=args.feature_id,
                base_release=args.base_release, target_release=args.target_release, description=args.description,
                supplied_validation=args.validation_note)
            console.message("CREATED", f"Bundle created ({len(m['changes'])} changed source files).", "good")
            console.field("Bundle", args.out)
            console.field("Base SHA-256", m["base_fingerprint"])
            console.field("Target SHA-256", m["target_fingerprint"])
            return 0
        project = root_path(args.project)
        if Path(__file__).resolve().is_relative_to(project):
            raise UpdateError("Keep the updater outside the target project tree.")
        history = history_root(project)
        if args.command in ("plan", "apply"):
            with Bundle(args.bundle) as bundle:
                m = bundle.manifest
                print_plan(project, m, args.full_hashes)
                require_no_pending(history)
                plan(project, m)
            console.message("PASSED", "Preview passed: manifest, payload hashes, source fingerprint and projected target match.", "good")
            if args.command == "plan":
                console.message("READ ONLY", "Dry run: no files written, no backup/history created.", "good")
                return 0
            phrase = "APPLY " + m["update_id"]
            if confirm(phrase) is None:
                console.message("CANCELLED", "Cancelled; no changes made.", "warning")
                return 2
            j = apply_bundle(project, args.bundle, confirmation=phrase, stopped=True,
                             expected_manifest_hash=hashlib.sha256(compact(m)).hexdigest())
        elif args.command == "rollback":
            applied = latest_rollback_candidate(history)
            _, _, changes = rollback_plan(project, applied)
            console.section("Rollback preview")
            console.field("Update", applied["manifest"]["update_id"])
            console.wrap("Source only; learner progress is not rolled back.", role="warning")
            print_changes(changes, args.full_hashes, console)
            console.field("History folder", history)
            console.wrap("If the newer app has migrated its data/schema, check compatibility separately before opening the old version.", role="warning")
            phrase = "ROLLBACK " + applied["manifest"]["update_id"]
            if confirm(phrase) is None:
                console.message("CANCELLED", "Cancelled; no changes made.", "warning")
                return 2
            j = rollback(project, confirmation=phrase, stopped=True)
        elif args.command == "recover":
            pending = pending_journal(history)
            if pending is None:
                console.message("STATUS", "No interrupted transaction.", "good")
                return 0
            console.section("Interrupted transaction")
            console.field("Transaction", pending["id"])
            console.field("Status", pending["status"], "warning")
            console.wrap("Recover only attempted source files. Unexpected edits are never overwritten.")
            phrase = "RECOVER " + pending["id"]
            if confirm(phrase) is None:
                console.message("CANCELLED", "Cancelled; no changes made.", "warning")
                return 2
            j = recover(project, confirmation=phrase, stopped=True)
        elif args.command == "history":
            if args.refresh:
                if lst(history) is None:
                    console.message("HISTORY", "No history exists.")
                    return 0
                directory(history)
                with FileLock(history / "update.lock", "Another updater"):
                    records = refresh_history(history)
            else:
                records = [summarize(x) for x in read_journals(history)]
            print_history(records, history, args.details)
            return 0
        elif args.command == "status":
            console.section("Project status")
            console.field("Project", project)
            console.field("Source SHA-256", fingerprint(source_inventory(project)))
            console.field("History folder", history)
            pending = pending_journal(history)
            console.field("Pending", pending["id"] + " " + pending["status"] if pending else "none",
                          "warning" if pending else "good")
            return 0
        elif args.command == "verify-backup":
            backup = backup_path(history, safe_id(args.transaction_id))
            meta = verify_backup(backup)
            console.message("VERIFIED", "Backup hashes verified.", "good")
            console.field("Backup", backup)
            console.field("Source files", len(meta["source"]))
            console.field("Data files", len(meta["data"]))
            return 0
        console.section("Transaction result")
        console.field("Result", j["status"], "good" if j["status"] in ("COMMITTED", "RECOVERED") else "warning")
        console.field("Update", j["manifest"]["update_id"])
        console.field("Transaction", j["id"])
        for observation in j["validation"]:
            console.wrap("PASS  " + observation, role="good")
        console.field("History folder", history)
        console.field("Backup", str(backup_path(history, j["backup"])) + " (if completed)")
        return 0
    except (UpdateError, OSError, ValueError, sqlite3.Error, zipfile.BadZipFile, RuntimeError) as e:
        Terminal(sys.stderr).message("REFUSED/FAILED", str(e), "bad")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
