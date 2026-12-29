"""Actual desktop/mobile browser via installed Chromium. Local synthetic feed only."""
import argparse
import re
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from manager.server import make_server
from test_online_updates import OnlineTests

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--chromium",default=None)
    parser.add_argument("--screenshots",type=Path)
    args=parser.parse_args()
    fixture=OnlineTests()
    fixture.setUp()
    server=None
    try:
        fixture.fixture()
        server=make_server(0,root=fixture.root)
        server.manager.updates.http=fixture.http
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        with sync_playwright() as p:
            b=p.chromium.launch(executable_path=args.chromium,args=["--no-sandbox"])
            page=b.new_page(viewport={"width":1440,"height":1080})
            errors=[];page.on("pageerror",lambda e: errors.append(str(e)))
            page.on("dialog",lambda d:d.accept())
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            panel=page.locator("#software-updates")
            expect(panel).to_be_visible();expect(page.locator("#updates-check")).to_be_disabled()
            expect(page.locator("#updates-prerelease")).not_to_be_checked()
            assert fixture.http.calls==[]
            page.locator("#updates-repo").select_option("joaoleal-public/analogue-academy")
            page.locator("#updates-enabled").check()
            page.locator("#updates-save").click()
            expect(page.locator("#updates-message")).to_contain_text("Settings saved")
            assert fixture.http.calls==[]
            page.locator("#updates-check").click()
            expect(panel.get_by_text("v99.1-F99 · Stable",exact=True)).to_be_visible()
            panel.get_by_text("Release notes",exact=True).click()
            expect(panel.locator("pre").first).to_contain_text("<script>")
            assert panel.locator("script").count()==0
            panel.get_by_role("button",name="Download and verify").click()
            expect(panel.get_by_text("Verified F10 preview",exact=False)).to_be_visible()
            panel.get_by_role("button",name="Prepare F10 handoff").click()
            expect(panel.get_by_label("Verified F10 handoff")).to_have_value(re.compile("APPLY v99.1-F99"))
            assert fixture.registry.path.read_bytes()==fixture.before
            if args.screenshots:
                args.screenshots.mkdir(parents=True,exist_ok=True)
                panel.screenshot(path=str(args.screenshots/"f15-desktop.png"))
            page.set_viewport_size({"width":390,"height":844})
            panel.scroll_into_view_if_needed()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"),"Mobile overflow"
            expect(page.locator("#updates-save")).to_be_visible()
            if args.screenshots: panel.screenshot(path=str(args.screenshots/"f15-mobile.png"))
            assert not errors,errors
            b.close()
        print("F15 rendered Chromium desktop/mobile, controls, inert notes, verified staged download and handoff passed (synthetic feed).")
    finally:
        if server: server.shutdown();server.server_close();t.join()
        fixture.doCleanups()
if __name__=="__main__":main()
