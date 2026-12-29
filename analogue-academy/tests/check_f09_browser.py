"""Optional actual native MathML smoke test; requires separately installed Playwright/browser."""
import os, tempfile, threading
from pathlib import Path
from academy.server import make_server
from manager.registry import Registry
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    data=Path(tmp);server=make_server(0,data/'progress.sqlite3')
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        with sync_playwright() as p:
            executable=os.environ.get('CHROMIUM_EXECUTABLE')
            browser=p.chromium.launch(**({'executable_path':executable} if executable else {}),args=['--no-sandbox'])
            for width in (1280,390):
                page=browser.new_page(viewport={'width':width,'height':900})
                external=[]
                url=f'http://127.0.0.1:{server.server_port}'
                page.on('request',lambda r:external.append(r.url) if not r.url.startswith(url+'/') else None)
                page.goto(url+'/#lesson/series')
                page.wait_for_selector('html[data-math="on"]',timeout=8000)
                assert page.locator('.math-typeset mfrac').first.is_visible()
                assert page.locator('.math-plain').first.is_hidden()
                assert page.locator('math').count()>0
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
                assert page.locator('[data-action="reveal"]').first.is_disabled()
                for field,value in {'req':'6','i':'2','v1':'2','v2':'4','v3':'6'}.items():
                    page.locator('#series-example-'+field).fill(value)
                page.locator('#ex-series-example [data-action="evaluate"]').click()
                page.locator('#ex-series-example [data-action="reveal"]').click()
                page.wait_for_selector('#ex-series-example [data-solution] math')
                r=Registry(ROOT,data)
                r.change({'feature':'F09','action':'activate','enabled':False,'confirm':True,'revision':r.state['revision']})
                page.wait_for_selector('html[data-math="off"]')
                assert page.locator('#ex-series-example [data-solution] .math-plain').first.is_visible()
                assert page.locator('#series-example-req').input_value()=='6'
                r.change({'feature':'F09','action':'activate','enabled':True,'confirm':True,'revision':r.state['revision']})
                page.wait_for_selector('html[data-math="on"]')
                for sid in ('ac','diodes','bjt','mosfet','opamp','filters'):
                    page.goto(url+'/#lesson/'+sid)
                    page.wait_for_selector('html[data-math="on"]')
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
                assert not external,external
                page.close()
            browser.close()
    finally:server.shutdown();server.server_close();thread.join()
print('Browser desktop/mobile native MathML, reveal, toggle, local assets passed.')
