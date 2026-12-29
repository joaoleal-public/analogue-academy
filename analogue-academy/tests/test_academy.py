import unittest, tempfile, threading, json, urllib.request, urllib.error
from pathlib import Path
from academy.course import COURSE, EXERCISES, evaluate, public_course
from academy.server import make_server
class TestAcademy(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.server=make_server(0,Path(self.temp.name)/'test.sqlite')
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.url=f'http://127.0.0.1:{self.server.server_port}/api/'
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(); self.temp.cleanup()
    def req(self,path,body=None):
        req=urllib.request.Request(self.url+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req) as r: return r.status,json.load(r)
        except urllib.error.HTTPError as e: return e.code,json.load(e)
    def test_curriculum_and_no_keys(self):
        self.assertEqual(len({s['week'] for s in COURSE['sections']}),12)
        for s in public_course()['sections']:
            for e in s['exercises']:
                self.assertNotIn('steps',e)
                for f in e['fields']: self.assertNotIn('expected',f)
    def test_all_answer_keys(self):
        for eid,(_,e) in EXERCISES.items():
            answers={f['id']:str(f['expected']) for f in e['fields']}
            self.assertEqual(evaluate(e,answers)['status'],'correct',eid)
    def test_units_and_gate(self):
        eid='series-example'
        self.assertEqual(self.req('reveal',{'exercise':eid,'attempt_id':999})[0],403)
        self.assertEqual(self.req('complete',{'section':'series'})[0],409)
        ans={'req':'6000 Ω','i':'0.002 A','v1':'2','v2':'4 V','v3':'5 V'}
        code,res=self.req('evaluate',{'exercise':eid,'answers':ans})
        self.assertEqual(code,200); self.assertEqual(res['result']['status'],'partial'); self.assertEqual(res['result']['score'],4)
        self.assertNotIn('steps',res)
        self.assertEqual(self.req('reveal',{'exercise':'series-practice','attempt_id':res['attempt_id']})[0],403)
        self.assertEqual(self.req('reveal',{'exercise':eid,'attempt_id':res['attempt_id']})[0],200)
        ans['v3']='6 V'
        self.assertEqual(self.req('evaluate',{'exercise':eid,'answers':ans})[1]['result']['status'],'correct')
        self.assertEqual(self.req('state')[1]['best'][eid],1)
    def test_completion_and_notes(self):
        sid='fundamentals'; eid='fund-1'
        self.assertEqual(self.req('evaluate',{'exercise':eid,'answers':{'i':'6 mA','p':'0.09 W'}})[1]['result']['status'],'correct')
        self.assertEqual(self.req('complete',{'section':sid})[0],200)
        self.assertEqual(self.req('note',{'section':sid,'notes':'Verified.'})[0],200)
        self.assertEqual(self.req('resume',{'section':sid})[0],200)
        view=self.req('state')[1]
        self.assertIn(sid,view['completed']); self.assertEqual(view['notes'][sid],'Verified.');self.assertEqual(view['settings']['resume'],sid)
    def test_blank_and_bad_units(self):
        self.assertEqual(self.req('evaluate',{'exercise':'fund-1','answers':{'i':'','p':'90'}})[0],400)
        self.assertEqual(self.req('evaluate',{'exercise':'fund-1','answers':{'i':'6 V','p':'90 mW'}})[1]['result']['status'],'partial')
if __name__=='__main__': unittest.main()
