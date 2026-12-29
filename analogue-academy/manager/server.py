"""Local Feature Manager HTTP service, Python standard library only."""
import argparse
import json
import secrets
import sqlite3
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .lifecycle import CourseProcess
from .lock import InstanceLock
from .registry import Registry, Rejected, read_json
from . import roadmap, updater_bridge
from .online_updates import OnlineUpdates, UpdateProblem
from academy.theme import theme_html

ROOT = Path(__file__).resolve().parents[1]
ASSETS = Path(__file__).resolve().parent / "assets"
ASSET_TYPES = {"/": ("index.html", "text/html; charset=utf-8"),
               "/manager.css": ("manager.css", "text/css; charset=utf-8"),
               "/manager.js": ("manager.js", "application/javascript; charset=utf-8")}


class Manager:
    def __init__(self, root, data_dir):
        self.root = Path(root).resolve()
        self.data_dir = Path(data_dir).resolve()
        self.guard = InstanceLock(self.data_dir / "manager.lock")
        try:
            self.registry = Registry(self.root, self.data_dir)
            self.course = CourseProcess(self.root, self.data_dir)
        except BaseException:
            self.guard.close()
            raise
        self.token = secrets.token_urlsafe(32)
        self.mutex = threading.RLock()
        self.updates = OnlineUpdates(self.registry)
        self.backup_result = None
        backup_dir = self.data_dir / "backups"
        for folder in sorted(backup_dir.glob("20*"), reverse=True):
            try:
                meta = read_json(folder / "backup.json")
                self.backup_result = {"name": folder.name, "path": str(folder), **meta}
                break
            except (OSError, ValueError, TypeError):
                continue
        self.updates.launch_check()

    def snapshot(self):
        result = self.registry.snapshot()
        result["token"] = self.token
        result["course"] = self.course.status(self.registry.feature("F01")["settings"]["course_port"])
        result["last_backup"] = self.backup_result
        result["updater"] = updater_bridge.overview(self.root)
        result["online_updates"] = self.updates.view()
        return result

    def operate(self, body, manager_port):
        if body.get("confirm") is not True:
            raise Rejected("Explicit confirmation is required.")
        action = body.get("action")
        if action == "backup":
            self.backup_result = self.registry.backup(self.course.progress_path)
            return "Backup created and checked."
        settings = self.registry.feature("F01")["settings"]
        if action == "stop":
            self.course.stop()
            return self.course.last
        if action not in ("start", "restart"):
            raise Rejected("Unknown operation.")
        if not self.registry.feature("F01")["enabled"]:
            raise Rejected("Activate F01 to start or restart the managed course.")
        if settings["course_port"] == manager_port:
            raise Rejected("Choose a course port different from the manager port.")
        if action == "restart":
            if not self.course.alive():
                raise Rejected("There is no managed course to restart.")
            if settings["backup_on_restart"]:
                self.backup_result = self.registry.backup(self.course.progress_path)
            self.course.stop()
        self.course.start(settings["course_port"])
        if settings["open_on_start"]:
            threading.Thread(target=webbrowser.open, args=(f"http://127.0.0.1:{settings['course_port']}/",), daemon=True).start()
        return self.course.last

    def close(self):
        with self.mutex:
            try: self.course.stop()
            finally: self.guard.close()


class Handler(BaseHTTPRequestHandler):
    def send(self, code, payload, ctype="application/json; charset=utf-8", filename=None):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        for k, v in {"Content-Type": ctype, "Content-Length": str(len(payload)),
                     "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"}.items():
            self.send_header(k, v)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(payload)

    def error(self, code, message):
        self.send(code, {"error": message})

    def valid_host(self):
        port = self.server.server_port
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def do_GET(self):
        if not self.valid_host():
            return self.error(403, "Loopback Host required.")
        path = urlparse(self.path).path
        if path in ("/theme.css", "/theme.js"):
            ctype = "text/css; charset=utf-8" if path.endswith(".css") else "application/javascript; charset=utf-8"
            return self.send(200, (self.server.manager.root / "static" / path[1:]).read_bytes(), ctype)
        if path in ASSET_TYPES:
            name, ctype = ASSET_TYPES[path]
            content = (ASSETS / name).read_bytes()
            if path == "/":
                with self.server.manager.mutex:
                    content = theme_html(content, self.server.manager.registry.selected_theme())
            return self.send(200, content, ctype)
        if path == "/api/state":
            with self.server.manager.mutex:
                return self.send(200, self.server.manager.snapshot())
        if path in ("/api/roadmap.json", "/api/Features.txt"):
            with self.server.manager.mutex:
                doc = self.server.manager.registry.roadmap
                if path.endswith(".json"):
                    return self.send(200, roadmap.encoded(doc).encode(), filename="features.json")
                return self.send(200, roadmap.render(doc).encode(), "text/plain; charset=utf-8", filename="Features.txt")
        self.error(404, "Not found.")

    def do_POST(self):
        if not self.valid_host():
            return self.error(403, "Loopback Host required.")
        origin = self.headers.get("Origin")
        if origin is not None and origin != "http://" + self.headers["Host"]:
            return self.error(403, "Cross-origin mutation rejected.")
        mgr = self.server.manager
        if not secrets.compare_digest(self.headers.get("X-Manager-Token", "").encode(), mgr.token.encode()):
            return self.error(403, "Invalid manager session. Refresh this page.")
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.error(415, "JSON required.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            path = urlparse(self.path).path
            limit = 512 * 1024 if path in ("/api/roadmap/preview", "/api/roadmap/import") else 64000
            if not 0 < size <= limit:
                return self.error(413, "Invalid request size.")
            body = json.loads(self.rfile.read(size), object_pairs_hook=roadmap.pairs)
            if not isinstance(body, dict):
                raise Rejected("JSON object required.")
            path = urlparse(self.path).path
            if path == "/api/updates":
                # Separate bounded operation lock; do not hold manager mutex while waiting on GitHub.
                result = mgr.updates.operate(body)
                with mgr.mutex:
                    return self.send(200, {"message": mgr.updates.last_result, "state": mgr.snapshot(), **result})
            with mgr.mutex:
                if path == "/api/change":
                    message = mgr.registry.change(body, course_running=mgr.course.alive(), manager_port=self.server.server_port)
                elif path == "/api/operate":
                    message = mgr.operate(body, self.server.server_port)
                elif path == "/api/roadmap/preview":
                    return self.send(200, mgr.registry.preview_import(body.get("document"), body.get("revision")))
                elif path == "/api/roadmap/import":
                    message = mgr.registry.import_roadmap(body)
                elif path == "/api/queue/preview":
                    return self.send(200, mgr.registry.queue_preview(body))
                elif path == "/api/queue/change":
                    message = mgr.registry.queue_change(body)
                elif path == "/api/queue/summary":
                    return self.send(200, {"text": mgr.registry.queue_summary(body)})
                elif path == "/api/handover":
                    return self.send(200, {"text": mgr.registry.handover(body.get("feature"))})
                else:
                    return self.error(404, "Unknown operation.")
                return self.send(200, {"message": message, "state": mgr.snapshot()})
        except (Rejected, ValueError, TypeError, KeyError, RecursionError) as e:
            self.error(400, str(e))
        except (OSError, sqlite3.Error) as e:
            self.error(500, f"Local operation failed: {e}")

    def log_message(self, fmt, *args):
        pass


class ManagerServer(ThreadingHTTPServer):
    daemon_threads = True
    def server_close(self):
        try:
            if getattr(self, "manager", None):
                self.manager.close()
                self.manager = None
        finally:
            super().server_close()


def make_server(port=8766, root=ROOT, data_dir=None):
    root = Path(root).resolve()
    server = ManagerServer(("127.0.0.1", port), Handler)
    try:
        server.manager = Manager(root, data_dir or root / "data")
    except BaseException:
        server.server_close()
        raise
    return server


def main():
    parser = argparse.ArgumentParser(description="Analogue Academy Feature Manager")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a port from 1024 to 65535.")
    try:
        server = make_server(args.port)
    except (OSError, ValueError, RuntimeError) as e:
        print(f"Cannot start Feature Manager: {e}", flush=True)
        return 1
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Feature Manager: {url}\nKeep this window open. Ctrl+C stops the manager and its own course process.", flush=True)
    if not args.no_browser:
        threading.Timer(.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
