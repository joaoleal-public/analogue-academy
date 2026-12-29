"""Presentation regression checks, including actual POSIX pseudo-terminal output."""
import contextlib
import io
import os
import re
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import project_update as u

CSI = re.compile(r"\x1b\[[0-9;]*m")


class FakeTerminal(io.StringIO):
    encoding = "utf-8"
    def isatty(self):
        return True


def plain(value):
    return CSI.sub("", value)


def project_fixture(parent):
    project = parent / "analogue-academy"
    (project / "academy").mkdir(parents=True)
    (project / "content").mkdir()
    (project / "run.py").write_text("# Test fixture\n")
    (project / "academy/course.py").write_text("# Fixture\n")
    (project / "content/manifest.json").write_text("{}\n")
    return project


class PresentationTests(unittest.TestCase):
    def make_console(self, width=88, color=True):
        stream = FakeTerminal()
        env = {"TERM": "xterm-256color", "COLORTERM": "truecolor"}
        if not color:
            env["NO_COLOR"] = "1"
        with patch.dict(os.environ, env, clear=True), patch.object(u, "windows_vt", return_value=True):
            c = u.Terminal(stream, width)
        return c, stream

    def test_sanitized_terminal_text(self):
        self.assertNotIn("\x1b", u.terminal_text("hi\x1b[2J"))
        self.assertEqual(u.terminal_text("a\r\nb\t"), "a\nb    ")
        self.assertNotIn("\u202e", u.terminal_text("a\u202eb"))

    def test_piped_output_plain(self):
        stream = io.StringIO()
        with patch.dict(os.environ, {"TERM":"xterm-256color","COLORTERM":"truecolor"}, clear=True):
            c = u.Terminal(stream,88)
        c.banner()
        self.assertFalse(c.color)
        self.assertNotIn("\x1b",stream.getvalue())
        self.assertIn("PROJECT UPDATER",stream.getvalue())

    def test_no_color_and_truecolor(self):
        c, stream = self.make_console(color=False)
        c.banner()
        self.assertNotIn("\x1b",stream.getvalue())
        c, stream = self.make_console()
        c.banner()
        self.assertIn("\x1b[1;38;2;244;239;250;48;2;47;24;75m",stream.getvalue())
        self.assertIn("\x1b[0m",stream.getvalue())
        self.assertIn("F10 v1.1.0",plain(stream.getvalue()))

    def test_unsupported_vt_disabled(self):
        stream=FakeTerminal()
        with patch.dict(os.environ,{"TERM":"xterm-256color"},clear=True),patch.object(u,"windows_vt",return_value=False):
            c=u.Terminal(stream,80)
        c.banner()
        self.assertNotIn("\x1b", stream.getvalue())

    def test_menu_narrow_and_wide(self):
        for width in (34,48,88,104):
            with self.subTest(width=width):
                c,stream=self.make_console(width=width)
                with patch.object(u,"workspace_summary",return_value=("Project located",None,[],None)):
                    u.draw_menu("/tmp/project with a long path/analogue-academy",c)
                rendered=plain(stream.getvalue())
                self.assertIn("UPDATES",rendered)
                self.assertIn("RECOVERY",rendered)
                self.assertIn("PROJECT",rendered)
                for num in range(9):self.assertIn(f"[{num}]",rendered)
                self.assertIn("Preview update bundle",rendered)
                self.assertTrue(all(len(line)<=width for line in rendered.splitlines()),
                    [(len(line),line) for line in rendered.splitlines() if len(line)>width])

    def test_workspace_summary_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=project_fixture(root)
            result=u.workspace_summary(p)
            self.assertEqual(result,("Project located",None,[],None))
            self.assertFalse(u.history_root(p).exists())
            result=u.workspace_summary(root/"missing")
            self.assertIsNotNone(result[3])

    def test_file_changes_full_and_compact(self):
        before="1"*64
        after="2"*64
        changes=[{"path":"static/style.css","op":"replace","before":before,"after":after},
                 {"path":"docs/added.txt","op":"add","before":None,"after":after},
                 {"path":"tests/old.py","op":"delete","before":before,"after":None}]
        c,stream=self.make_console()
        u.print_changes(changes,console=c)
        rendered=plain(stream.getvalue())
        self.assertIn("+1 add",rendered)
        self.assertIn("~1 replace",rendered)
        self.assertIn("-1 delete",rendered)
        self.assertIn("111111111111...",rendered)
        self.assertNotIn(before,rendered)
        self.assertIn("--full-hashes",rendered)
        c,stream=self.make_console()
        u.print_changes(changes,True,c)
        self.assertIn(before,plain(stream.getvalue()))
        self.assertIn(after,plain(stream.getvalue()))
        pipe=io.StringIO()
        u.print_changes(changes,console=u.Terminal(pipe,88))
        self.assertIn(before,pipe.getvalue())
        self.assertNotIn("\x1b",pipe.getvalue())

    def test_confirmation_remains_exact(self):
        phrase="APPLY qa-example"
        for value,expected in [(phrase,phrase),("yes",None),("APPLY different",None)]:
            with patch("builtins.input",return_value=value),contextlib.redirect_stdout(io.StringIO()) as buffer:
                self.assertEqual(u.confirm(phrase),expected)
            self.assertIn(phrase,buffer.getvalue())
            self.assertIn("Close the course AND Feature Manager",buffer.getvalue())

    def test_history_summary_and_full_details(self):
        records=[{"update_id":"qa-update","direction":"apply","status":"COMMITTED",
                   "feature_id":"F10","base_release":"2.1","target_release":"QA",
                   "transaction_id":"qa-id","date":"2026-12-28T00:00:00Z",
                   "changes":[{"op":"replace","path":"README.md","before":"1"*64,"after":"2"*64}],
                   "description":"QA test","events":[{"at":"test-time","status":"COMMITTED","note":"Validated"}],
                   "recovery_issues":[],"backup":"backup-x","before_fingerprint":"1"*64,
                   "after_fingerprint":"2"*64,"validation":["observed"],"supplied_validation_unverified":"test note"}]
        c,stream=self.make_console()
        with patch.object(u,"Terminal",return_value=c):
            u.print_history(records,Path("history"))
        output=plain(stream.getvalue())
        self.assertIn("qa-update",output)
        self.assertIn("COMMITTED",output)
        self.assertIn("--details",output)
        self.assertNotIn("1"*64,output)
        c,stream=self.make_console()
        with patch.object(u,"Terminal",return_value=c):
            u.print_history(records,Path("history"),True)
        self.assertIn("1"*64,plain(stream.getvalue()))
        self.assertIn("test note",plain(stream.getvalue()))


@unittest.skipIf(os.name=="nt","POSIX pseudo-terminal test; native Windows VT not available here")
class PTYTests(unittest.TestCase):
    def run_pty(self, args, stdin="", width=88, no_color=False):
        import fcntl
        import pty
        import struct
        import termios
        master,slave=pty.openpty()
        fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack("HHHH",32,width,0,0))
        env=os.environ.copy()
        env.pop("NO_COLOR",None)
        env.update(TERM="xterm-256color",COLORTERM="truecolor",COLUMNS=str(width))
        if no_color: env["NO_COLOR"]="1"
        p=subprocess.Popen([sys.executable,str(Path(u.__file__).resolve()),*args],
                           stdin=slave,stdout=slave,stderr=slave,env=env)
        os.close(slave)
        if stdin:os.write(master,stdin.encode())
        chunks=[]
        deadline=time.monotonic()+10
        try:
            while time.monotonic()<deadline:
                readable,_,_=select.select([master],[],[],.1)
                if readable:
                    try:
                        data=os.read(master,65536)
                    except OSError:
                        break
                    if not data:break
                    chunks.append(data)
                elif p.poll() is not None:break
            if p.poll() is None:p.wait(timeout=2)
            return p.returncode,b"".join(chunks).decode("utf-8","replace")
        finally:
            os.close(master)
            if p.poll() is None:p.kill();p.wait()

    def test_actual_menu_pty_and_monochrome(self):
        with tempfile.TemporaryDirectory() as d:
            p=project_fixture(Path(d))
            for no_color in (False,True):
                code,out=self.run_pty(["menu","--project",str(p)],"0\n",width=88,no_color=no_color)
                self.assertEqual(code,0,out)
                self.assertEqual("\x1b[" in out,not no_color)
                self.assertIn("Project located",plain(out))
                self.assertIn("Rollback latest update",plain(out))
                self.assertFalse(u.history_root(p).exists())

    def test_actual_preview_pty_and_full_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            base=project_fixture(root)
            target=root/"candidate"
            import shutil
            shutil.copytree(base,target)
            (target/"README.md").write_text("New test file.")
            bundle=root/"qa.zip"
            m=u.make_bundle(base,target,bundle,update_id="qa-ui",feature_id="F10",
                base_release="2.1",target_release="qa",description="Presentation-only test")
            digest=m["changes"][0]["after"]
            args=["plan","--project",str(base),str(bundle)]
            code,out=self.run_pty(args,width=88)
            self.assertEqual(code,0,out)
            output=plain(out)
            self.assertIn(digest[:12]+"...",output)
            self.assertNotIn(digest,output)
            self.assertIn("Dry run",output)
            code,out=self.run_pty(args+["--full-hashes"],width=88)
            self.assertEqual(code,0,out)
            self.assertIn(digest,plain(out))
            self.assertFalse(u.history_root(base).exists())


if __name__=="__main__":unittest.main()
