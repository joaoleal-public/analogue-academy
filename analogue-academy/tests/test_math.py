import hashlib, json, struct, tempfile, threading, unittest
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from academy.course import COURSE, EXERCISES, public_course, evaluate
from academy.notation import RECORDS, enabled, for_texts
from academy.server import make_server
from manager.registry import Registry
ROOT=Path(__file__).resolve().parents[1]
class NotationTests(unittest.TestCase):
    def test_explicit_source_and_all_formulas(self):
        source=json.loads((ROOT/'content/math-source.json').read_text(encoding='utf-8'))
        self.assertEqual(len(COURSE['sections']),17)
        self.assertEqual(len(EXERCISES),21)
        self.assertEqual(len(source['records']),361)
        tags=set()
        def visit(n):
            if isinstance(n,str):return
            tags.add(n['tag'])
            self.assertNotIn('href', n['attrs'])
            self.assertNotIn('style',n['attrs'])
            self.assertFalse(any(k.startswith('on') for k in n['attrs']))
            for c in n['children']:visit(c)
        for r in source['records']:
            text=r['source']; parts=RECORDS[text]
            self.assertEqual(''.join(p['text'] for p in parts),text)
            math=[p for p in parts if 'math' in p]
            self.assertEqual(len(math),len(r['spans']))
            for p,span in zip(math,r['spans']):
                self.assertEqual(text[span['start']:span['end']],p['text'])
                self.assertEqual(p['display'],span['display'])
                self.assertEqual(p['math']['children'][0]['children'][-1]['children'],[span['tex']])
                visit(p['math'])
        self.assertTrue({'mfrac','msub','msup','msqrt','mtable','mi','mo'}<=tags)
        for s in COURSE['sections']:
            for t in s['theory']:
                if t['formula']:self.assertTrue(RECORDS[t['formula']][0]['display'])
        for eid,(_,e) in EXERCISES.items():
            self.assertEqual(evaluate(e,{f['id']:str(f['expected']) for f in e['fields']})['status'],'correct',eid)
    def test_font_and_source_hash(self):
        data=(ROOT/'static/fonts/DejaVuMathTeXGyre.ttf').read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),'f7a5e6bcc7747e7488634c8b94684a71596b1b3bc1d39f3c4600fc7677458f9e')
        n=struct.unpack_from('>H',data,4)[0]
        self.assertIn(b'MATH',[data[12+i*16:16+i*16] for i in range(n)])
        self.assertIn('Permission is hereby granted',(ROOT/'static/fonts/LICENSE-DejaVu.txt').read_text())
        self.assertEqual(json.loads((ROOT/'content/math-rendered.json').read_text())['source_sha256'],hashlib.sha256((ROOT/'content/math-source.json').read_bytes()).hexdigest())
    def test_public_projection(self):
        data=public_course(); public=data['notation']
        self.assertGreater(len(public),200)
        for _,ex in EXERCISES.values():
            self.assertNotIn('steps',next(e for s in data['sections'] for e in s['exercises'] if e['id']==ex['id']))
            for t in ex['steps']+[ex.get('check','')]:
                # Identical verbatim text legitimately visible elsewhere is public.
                if t not in json.dumps(data['sections'],ensure_ascii=False):
                    self.assertNotIn(t,public)
        self.assertNotIn('netlist',public)
    def test_registry_persistence_and_direct_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);self.assertTrue(enabled(ROOT,p));r=Registry(ROOT,p)
            self.assertEqual(r.feature('F09')['settings'],{'typesetting':True})
            for value in (False,True,False):
                r.change({'feature':'F09','action':'activate','enabled':value,'confirm':True,'revision':r.state['revision']})
                before=r.path.read_bytes()
                self.assertEqual(enabled(ROOT,p),value)
                self.assertEqual(Registry(ROOT,p).feature('F09')['enabled'],value)
                self.assertEqual(r.path.read_bytes(),before)
            r.path.write_text('{broken')
            self.assertFalse(enabled(ROOT,p))
    def test_real_http_reveal_and_local_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);srv=make_server(0,p/'progress.sqlite3');thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
            base=f'http://127.0.0.1:{srv.server_port}'
            def req(path,body=None):
                try:
                    with urlopen(Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})) as r:return r.status,r.read(),r.headers
                except HTTPError as e:return e.code,e.read(),e.headers
            try:
                self.assertEqual(json.loads(req('/api/math')[1]),{'enabled':True})
                public=json.loads(req('/api/course')[1])
                self.assertNotIn('steps',public['sections'][0]['exercises'][0])
                self.assertEqual(req('/content/math-rendered.json')[0],404)
                self.assertEqual(req('/content/math-source.json')[0],404)
                self.assertEqual(req('/fonts/DejaVuMathTeXGyre.ttf')[2]['Content-Type'],'font/ttf')
                self.assertEqual(req('/math.js')[0],200)
                code,body,_=req('/api/reveal',{'exercise':'series-example','attempt_id':999})
                self.assertEqual(code,403);self.assertNotIn('notation',json.loads(body))
                _,e=EXERCISES['series-example']
                code,body,_=req('/api/evaluate',{'exercise':e['id'],'answers':{f['id']:str(f['expected']) for f in e['fields']}})
                self.assertEqual(code,200);attempt=json.loads(body)['attempt_id']
                self.assertEqual(req('/api/reveal',{'exercise':'series-practice','attempt_id':attempt})[0],403)
                code,body,_=req('/api/reveal',{'exercise':e['id'],'attempt_id':attempt})
                self.assertEqual(code,200);data=json.loads(body)
                self.assertEqual(data['steps'],e['steps']);self.assertEqual(data['notation'],for_texts(e['steps']+[e['check']]))
                self.assertTrue(data['notation'])
                r=Registry(ROOT,p)
                r.change({'feature':'F09','action':'activate','enabled':False,'confirm':True,'revision':r.state['revision']})
                self.assertEqual(json.loads(req('/api/math')[1]),{'enabled':False})
            finally:srv.shutdown();srv.server_close();thread.join()
if __name__=='__main__':unittest.main()
