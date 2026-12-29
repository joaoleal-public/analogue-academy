"""Own exactly one course child process; never adopt or signal foreign PIDs."""
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from .registry import Rejected

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class CourseProcess:
    def __init__(self, root, data_dir):
        self.root = Path(root)
        self.data_dir = Path(data_dir)
        self.progress_path = self.data_dir / "progress.sqlite3"
        self.process = None
        self.session = None
        self.port = None
        self.last = "Course has not been started by this manager."

    def alive(self):
        return self.process is not None and self.process.poll() is None

    @staticmethod
    def occupied(port):
        with socket.socket() as sock:
            try:
                # Match bind semantics on this platform without accepting other traffic.
                if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                elif os.name != "nt":
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", port))
                return False
            except OSError:
                return True

    def health(self):
        if not self.alive():
            return False
        try:
            with OPENER.open(f"http://127.0.0.1:{self.port}/api/health", timeout=0.5) as res:
                return json.load(res).get("managed_session") == self.session and self.alive()
        except (OSError, ValueError, AttributeError):
            return False

    def status(self, desired_port):
        if self.alive():
            healthy = self.health()
            return {"state": "running" if healthy else "unhealthy", "owned": True,
                    "healthy": healthy, "url": f"http://127.0.0.1:{self.port}/" if healthy else None,
                    "port": self.port, "pid": self.process.pid, "message": self.last}
        if self.process is not None:
            self.last = f"Managed course exited (code {self.process.returncode})."
            self._clear()
        busy = self.occupied(desired_port)
        return {"state": "port_busy" if busy else "stopped", "owned": False, "healthy": False,
                "url": None, "port": desired_port, "pid": None,
                "message": "Port already in use by another process; it will not be controlled." if busy else self.last}

    def start(self, port):
        if self.alive():
            raise Rejected("The managed course is already running.")
        if self.occupied(port):
            raise Rejected("Course port is occupied; stop the external service yourself or choose another port.")
        self._clear()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.session, self.port = secrets.token_hex(16), port
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        with (self.data_dir / "manager-course.log").open("ab") as log:
            self.process = subprocess.Popen(
                [sys.executable, str(self.root / "run.py"), "--no-browser", "--port", str(port),
                 "--db", str(self.progress_path), "--managed-session", self.session],
                cwd=self.root, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, **kwargs)
        deadline = time.monotonic() + 8
        while self.alive() and time.monotonic() < deadline:
            if self.health():
                self.last = "Managed course health check passed."
                return
            time.sleep(.1)
        self.stop()
        raise Rejected("Course failed to become healthy. See data/manager-course.log.")

    def _clear(self):
        if self.process is not None and self.process.stdin is not None:
            try: self.process.stdin.close()
            except OSError: pass
        self.process, self.port, self.session = None, None, None

    def stop(self):
        p = self.process
        if p is None:
            self.last = "No managed course to stop; external processes are untouched."
            return
        if p.poll() is None:
            try:
                p.stdin.write(b"x")
                p.stdin.flush()
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.terminate()
                try: p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=3)
                self.last = "Managed course required forced shutdown."
                self._clear()
                return
        self.last = "Managed course stopped."
        self._clear()
