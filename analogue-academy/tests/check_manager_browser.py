"""Optional Chromium end-to-end QA (Playwright/Chromium required only for this check)."""
import argparse
import json
import copy
import re
import socket
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from manager.server import make_server

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium", default="/usr/bin/chromium")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        data = Path(temp)
        server=make_server(0,data_dir=data)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f"http://127.0.0.1:{server.server_port}/"
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=args.chromium,args=["--no-sandbox"])
                context=browser.new_context(viewport={"width":1440,"height":1080},permissions=["clipboard-read","clipboard-write"])
                page=context.new_page()
                errors=[]
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.goto(url)
                expect(page.locator("#installed")).to_have_text("8 / 15")
                expect(page.get_by_role("button",name="Start course")).to_be_enabled()
                expect(page.locator("#detail-title")).to_have_text("FEATURE MANAGER TOOL")
                if args.screenshots:
                    args.screenshots.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(args.screenshots/"manager-desktop.png"),full_page=True)
                # Change settings, start/stop and restart the owned process.
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
                page.on("dialog",lambda d:d.accept())
                page.get_by_label("Course port (change while stopped)").fill(str(port))
                page.get_by_role("button",name="Save settings").click()
                expect(page.locator("#notice")).to_contain_text("Saved F01 settings")
                page.get_by_role("button",name="Start course").click()
                expect(page.locator("#course-status")).to_have_text("RUNNING",timeout=12000)
                with context.expect_page() as course_popup:
                    page.get_by_role("link",name="Open course").click()
                course=course_popup.value; course.wait_for_load_state()
                expect(course).to_have_title("Analogue Academy")
                # F08 live appearance while draft learning input is present.
                course.goto(course.url.split("#")[0]+"#lesson/series")
                expect(course.locator("#notepad")).to_be_visible()
                course.locator("#notepad").fill("Unsaved browser-test draft")
                page.get_by_role("button",name=re.compile("F08 APPLICATION THEME")).click()
                expect(page.locator("html")).to_have_attribute("data-theme","original")
                page.get_by_label("Theme for course and Feature Manager").select_option("purple")
                page.get_by_role("button",name="Apply theme").click()
                expect(page.locator("html")).to_have_attribute("data-theme","purple")
                expect(course.locator("html")).to_have_attribute("data-theme","purple",timeout=6000)
                assert course.locator("body").evaluate("(el)=>getComputedStyle(el).backgroundColor")=="rgb(244, 239, 250)"
                assert page.locator("body").evaluate("(el)=>getComputedStyle(el).backgroundColor")=="rgb(244, 239, 250)"
                expect(course.locator("#notepad")).to_have_value("Unsaved browser-test draft")
                page.get_by_label("Theme for course and Feature Manager").select_option("original")
                page.get_by_role("button",name="Apply theme").click()
                expect(course.locator("html")).to_have_attribute("data-theme","original",timeout=6000)
                expect(course.locator("#notepad")).to_have_value("Unsaved browser-test draft")
                page.get_by_role("button",name=re.compile("F01 FEATURE MANAGER TOOL")).click()
                course.close()
                page.get_by_role("button",name="Restart",exact=True).click()
                expect(page.locator("#notice")).to_contain_text("health check passed",timeout=15000)
                expect(page.locator("#backup-result")).to_contain_text("Progress and settings saved")
                page.get_by_role("button",name="Deactivate feature").click()
                expect(page.get_by_role("button",name="Restart",exact=True)).to_be_disabled()
                expect(page.get_by_role("button",name="Stop",exact=True)).to_be_enabled()
                page.get_by_role("button",name="Stop",exact=True).click()
                expect(page.locator("#course-status")).to_have_text("STOPPED",timeout=12000)
                page.get_by_role("button",name="Activate feature").click()
                expect(page.get_by_role("button",name="Start course")).to_be_enabled()
                # Dependency and planning checks in an isolated test registry.
                page.get_by_role("button",name="F03 RELATED VIDEO CONTENT",exact=False).click()
                expect(page.get_by_role("button",name="Approve F03 only")).to_be_disabled()
                page.get_by_role("button",name="F02 BIBLIOGRAPHY",exact=False).click()
                page.get_by_label("Planning note (included in the handover)").fill("Browser test only")
                page.get_by_role("button",name="Save planning note").click()
                expect(page.locator("#notice")).to_contain_text("Planning note saved")
                page.get_by_role("button",name="Prepare proposal").click()
                expect(page.locator("#notice")).to_contain_text("Proposal ready")
                page.get_by_role("button",name="Approve F02 only").click()
                expect(page.locator("#approval")).to_have_text("F02")
                page.get_by_role("button",name="Copy approved build request").click()
                expect(page.get_by_label("Approved ChatGPT build request")).to_have_value(re.compile(r"I approve F02"))
                # An approved feature cannot silently be activated and scope is locked.
                expect(page.get_by_label("Planning note (included in the handover)")).to_be_disabled()
                expect(page.get_by_role("button",name="Activate feature")).to_have_count(0)
                page.get_by_role("button",name="Record build start").click()
                expect(page.locator("#notice")).to_contain_text("in progress")
                page.get_by_label("Outcome").select_option("PARTIAL")
                page.get_by_label("Tests, resource estimates and limitations").fill("Isolated browser check, no real feature implemented.")
                page.get_by_role("button",name="Save outcome").click()
                expect(page.locator("#notice")).to_contain_text("Recorded PARTIAL")
                page.reload()
                expect(page.get_by_role("button",name="F02 BIBLIOGRAPHY",exact=False)).to_contain_text("PARTIAL")
                page.get_by_role("button",name="Create backup").click()
                expect(page.locator("#notice")).to_have_text("Backup created and checked.")
                # Real file-picker import/export and update handoff.
                doc=copy.deepcopy(server.manager.registry.roadmap); doc["revision"]+=1
                doc["features"].append({"id":"F99","title":"Browser-test proposal","status":"AWAITING APPROVAL",
                    "activation":"not installed","body":"Estimate: 1k tokens.\nScope: test metadata.\nDependencies: F01."})
                page.locator("#roadmap-file").set_input_files({"name":"features.json","mimeType":"application/json",
                    "buffer":json.dumps(doc).encode()})
                page.get_by_role("button",name="Preview import").click()
                expect(page.locator("#roadmap-preview")).to_contain_text("1 added")
                expect(page.locator("#import-roadmap")).to_be_enabled()
                page.locator("#import-roadmap").click()
                expect(page.locator("#notice")).to_contain_text(f"Roadmap revision {doc['revision']} imported")
                expect(page.locator("#features")).to_contain_text("F99")
                page.get_by_role("button",name=re.compile("F99 Browser-test proposal")).click()
                expect(page.get_by_role("button",name="Approve F99 only")).to_be_enabled()
                with page.expect_download() as download:
                    page.get_by_role("link",name="Export JSON").click()
                assert json.loads(Path(download.value.path()).read_text()) == doc
                with page.expect_download() as download:
                    page.get_by_role("link",name="Export Features.txt").click()
                assert "F99 — Browser-test proposal" in Path(download.value.path()).read_text()
                page.get_by_role("button",name="Copy updater handoff").click()
                expect(page.locator("#updater-handoff")).to_have_value(re.compile("Update-Windows.bat"))
                # F12 real browser approval review and ordered queue interaction.
                page.locator("#queue-candidates label").filter(has_text="F04 ·").locator("input").check()
                page.locator("#queue-candidates label").filter(has_text="F05 ·").locator("input").check()
                page.get_by_role("button",name="Review selected proposals").click()
                expect(page.locator("#queue-review")).to_contain_text("Scope SHA-256")
                page.get_by_role("button",name="Approve 2 selected features").click()
                expect(page.locator("#queue-count")).to_have_text("2 queued")
                expect(page.locator("#approval")).to_have_text("None")
                page.get_by_role("button",name="Copy batch summary").click()
                expect(page.locator("#queue-handoff")).to_have_value(re.compile("Do NOT implement the entire batch"))
                page.get_by_role("button",name="Move F05 up").click()
                expect(page.locator("#queue-items")).to_contain_text("1. F05")
                page.get_by_role("button",name="Prepare next build").click()
                expect(page.locator("#approval")).to_have_text("F05")
                expect(page.locator("#queue-count")).to_have_text("1 queued")
                page.get_by_role("button",name="F05 EMBEDDED SCIENTIFIC CALCULATOR",exact=False).click()
                page.get_by_role("button",name="Copy approved build request").click()
                expect(page.get_by_label("Approved ChatGPT build request")).to_have_value(re.compile("I approve F05"))
                page.get_by_role("button",name="Withdraw approval").click()
                page.get_by_role("button",name="Withdraw F04").click()
                expect(page.locator("#queue-count")).to_have_text("0 queued")
                # Mobile layout should have no horizontal overflow.
                page.set_viewport_size({"width":390,"height":844})
                page.reload()
                expect(page.locator("#detail-title")).to_have_text("FEATURE MANAGER TOOL")
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if args.screenshots:
                    page.screenshot(path=str(args.screenshots/"manager-mobile.png"),full_page=True)
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)
    print("Chromium desktop/mobile UI: settings, process operations, course link, backup, activation, dependency block, approval/handover, build report, registry file import/export and updater handoff passed.")

if __name__=="__main__":
    main()
