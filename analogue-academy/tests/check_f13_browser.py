"""Optional actual desktop/mobile dark theme test; requires separately installed Playwright/Chromium."""
import os,tempfile,threading
from pathlib import Path
from academy.server import make_server as course_server
from manager.server import make_server as manager_server
from academy.theme import PALETTES, DARK_THEMES
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1]
def rgb(value):return "rgb("+", ".join(str(int(value[i:i+2],16)) for i in (1,3,5))+")"
with tempfile.TemporaryDirectory() as tmp:
    data=Path(tmp);m=manager_server(0,ROOT,data);c=course_server(0,data/'progress.sqlite3')
    threads=[threading.Thread(target=x.serve_forever,daemon=True) for x in (m,c)]
    for thread in threads:thread.start()
    try:
        with sync_playwright() as p:
            executable=os.environ.get('CHROMIUM_EXECUTABLE')
            browser=p.chromium.launch(**({'executable_path':executable} if executable else {}),args=['--no-sandbox'])
            for width in (1280,390):
                context=browser.new_context(viewport={'width':width,'height':900})
                page=context.new_page();course=context.new_page()
                page.on("dialog",lambda d:d.accept())
                page.goto(f"http://127.0.0.1:{m.server_port}/")
                course.goto(f"http://127.0.0.1:{c.server_port}/#lesson/series")
                expect(page.locator("#appearance-panel select option")).to_have_count(8)
                expect(course.locator("#notepad")).to_be_visible()
                course.locator("#notepad").fill("Unsaved study notes")
                course.locator("#series-example-req").fill("6")
                for key in (*PALETTES.keys(), "original"):
                    choice=page.locator("#appearance-panel select")
                    choice.select_option(key)
                    expect(page.locator(".appearance-preview")).to_have_attribute("data-preview",key)
                    if page.locator("html").get_attribute("data-theme")!=key:
                        page.get_by_role("button",name="Apply theme").click()
                    expect(page.locator("html")).to_have_attribute("data-theme",key)
                    expect(course.locator("html")).to_have_attribute("data-theme",key,timeout=6000)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
                    assert course.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
                    expect(course.locator("#notepad")).to_have_value("Unsaved study notes")
                    expect(course.locator("#series-example-req")).to_have_value("6")
                    if key in DARK_THEMES:
                        for pg in (page,course):
                            assert pg.locator("body").evaluate("(el)=>getComputedStyle(el).backgroundColor")==rgb(PALETTES[key][1])
                        choice.focus();page.keyboard.press("Tab")
                        assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle !== 'none'")
                course.goto(f"http://127.0.0.1:{c.server_port}/#lab")
                expect(course.locator("canvas")).to_be_visible()
                slider=course.locator("input[type=range]").first
                slider.fill("5");value=slider.input_value()
                page.locator("#appearance-panel select").select_option(DARK_THEMES[0])
                page.get_by_role("button",name="Apply theme").click()
                expect(course.locator("html")).to_have_attribute("data-theme",DARK_THEMES[0],timeout=6000)
                expect(slider).to_have_value(value)
                page.locator("#appearance-panel select").select_option("original")
                page.get_by_role("button",name="Apply theme").click()
                context.close()
            browser.close()
    finally:
        for x in (m,c):x.shutdown();x.server_close()
        for thread in threads:thread.join()
print("Desktop/mobile actual eight-theme appearance, draft inputs, focus, live circuit controls passed.")
