"""Dependency-free local HTTP API, loopback only."""
import json, argparse, mimetypes, webbrowser, threading, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from .course import ROOT, COURSE, SECTIONS, EXERCISES, public_course, evaluate
from .store import Store
from .theme import effective_theme, theme_html
from .notation import enabled as math_enabled, for_texts
class Handler(BaseHTTPRequestHandler):
    def send(self,status,data,ctype='application/json; charset=utf-8'):
        if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(data))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; frame-ancestors 'none'"); self.end_headers(); self.wfile.write(data)
    def error(self,status,message): self.send(status,{'error':message})
    def local_host(self):
        return self.headers.get('Host','').split(':')[0] in ('127.0.0.1','localhost')
    def do_GET(self):
        if not self.local_host(): return self.error(403,'Local host required.')
        path=urlparse(self.path).path
        if path=='/api/course': return self.send(200,public_course())
        if path=='/api/state': return self.send(200,self.server.store.snapshot())
        if path=='/api/math': return self.send(200,{'enabled':math_enabled(ROOT,self.server.store.path.parent)})
        if path=='/api/theme': return self.send(200,{'theme':effective_theme(ROOT,self.server.store.path.parent)})
        if path=='/api/health':
            result={'status':'ok'}
            if getattr(self.server,'managed_session',None): result['managed_session']=self.server.managed_session
            return self.send(200,result)
        if path=='/api/export': return self.send(200,self.server.store.snapshot())
        if path in ('/','/index.html','/style.css','/theme.css','/theme.js','/app.js','/circuits.js','/math.js','/math.css','/fonts/DejaVuMathTeXGyre.ttf','/fonts/LICENSE-DejaVu.txt'):
            p=ROOT/'static'/('index.html' if path=='/' else path[1:])
            if p.exists():
                content=p.read_bytes()
                if p.name=='index.html': content=theme_html(content,effective_theme(ROOT,self.server.store.path.parent))
                return self.send(200,content,'font/ttf' if p.suffix=='.ttf' else (mimetypes.guess_type(p)[0] or 'application/octet-stream'))
        self.error(404,'Not found.')
    def do_POST(self):
        if not self.local_host(): return self.error(403,'Local host required.')
        # Protect the local service against cross-origin form submissions.
        origin=self.headers.get('Origin')
        if origin and origin not in ('http://'+self.headers.get('Host',''),): return self.error(403,'Cross-origin request rejected.')
        if self.headers.get('Content-Type','').split(';')[0]!='application/json': return self.error(415,'JSON required.')
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=200000: return self.error(413,'Invalid request size.')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict): raise ValueError('Invalid request.')
            path=urlparse(self.path).path; store=self.server.store
            if path=='/api/evaluate':
                eid=data['exercise']; _,e=EXERCISES[eid]; answers=data['answers']
                result=evaluate(e,answers); aid=store.attempt(eid,answers,result)
                return self.send(200,{'attempt_id':aid,'result':result})
            if path=='/api/reveal':
                eid=data['exercise']; _,e=EXERCISES[eid]
                if not store.reveal(eid,int(data['attempt_id'])): return self.error(403,'Evaluate your answer before revealing the solution.')
                return self.send(200,{'steps':e['steps'],'check':e.get('check',''),'notation':for_texts(e['steps']+[e.get('check','')])})
            if path=='/api/complete':
                sid=data['section']
                if sid not in SECTIONS: return self.error(404,'Unknown section.')
                if not store.complete(sid): return self.error(409,'Solve every exercise correctly before completing this section.')
                return self.send(200,store.snapshot())
            if path=='/api/note':
                sid=data['section']; value=data['notes']
                if sid not in SECTIONS or not isinstance(value,str) or len(value)>50000: raise ValueError('Invalid notes.')
                store.note(sid,value); return self.send(200,{'saved':True})
            if path=='/api/resume':
                sid=data['section']
                if sid not in SECTIONS: raise ValueError('Unknown section.')
                store.setting('resume',sid); return self.send(200,{'saved':True})
            self.error(404,'Not found.')
        except KeyError: self.error(404,'Unknown item or missing field.')
        except (ValueError,TypeError,OverflowError) as e: self.error(400,str(e))
    def log_message(self,fmt,*args): pass
def make_server(port=8765,db=None):
    srv=ThreadingHTTPServer(('127.0.0.1',port),Handler); srv.store=Store(db or ROOT/'data/progress.sqlite3'); return srv
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=8765); parser.add_argument('--no-browser',action='store_true'); parser.add_argument('--db'); parser.add_argument('--managed-session',help=argparse.SUPPRESS); args=parser.parse_args()
    srv=make_server(args.port,args.db); srv.managed_session=args.managed_session
    if args.managed_session:
        # Private parent-owned pipe. EOF or a byte requests orderly shutdown.
        def wait_for_parent():
            try: sys.stdin.buffer.read(1)
            finally: srv.shutdown()
        threading.Thread(target=wait_for_parent,daemon=True).start()
    url=f'http://127.0.0.1:{srv.server_port}'
    print(f'Analogue Academy is running at {url}\nKeep this window open. Press Ctrl+C to stop.',flush=True)
    if not args.no_browser: threading.Timer(0.7,lambda:webbrowser.open(url)).start()
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
    finally: srv.server_close()
