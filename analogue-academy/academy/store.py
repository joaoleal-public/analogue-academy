"""SQLite storage, scoped to one local learner."""
import sqlite3, json
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from .course import SECTIONS, EXERCISES
class Store:
    def __init__(self,path):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, exercise TEXT NOT NULL, answers TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL, revealed INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS attempts_exercise ON attempts(exercise,id);
            CREATE TABLE IF NOT EXISTS completed(section TEXT PRIMARY KEY, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS recorded(section TEXT PRIMARY KEY, notes TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10); c.row_factory=sqlite3.Row
        try:
            with c: yield c
        finally: c.close()
    def now(self): return datetime.now(timezone.utc).isoformat()
    def attempt(self,eid,answers,result):
        with self.db() as c:
            return c.execute('INSERT INTO attempts(exercise,answers,result,created) VALUES(?,?,?,?)',(eid,json.dumps(answers),json.dumps(result),self.now())).lastrowid
    def reveal(self,eid,attempt):
        with self.db() as c:
            row=c.execute('SELECT * FROM attempts WHERE id=? AND exercise=?',(attempt,eid)).fetchone()
            if not row: return False
            c.execute('UPDATE attempts SET revealed=1 WHERE id=?',(attempt,)); return True
    def snapshot(self):
        with self.db() as c:
            history=c.execute('SELECT * FROM attempts ORDER BY id').fetchall()
            last={}; best={}
            for r in history:
                if r['exercise'] not in EXERCISES: continue
                result=json.loads(r['result']); eid=r['exercise']
                last[eid]={'attempt_id':r['id'],'answers':json.loads(r['answers']),'result':result,'revealed':bool(r['revealed'])}
                best[eid]=max(best.get(eid,0),result['score']/result['total'])
            return {'completed':[r[0] for r in c.execute('SELECT section FROM completed') if r[0] in SECTIONS],'last':last,'best':best,'attempt_count':len(history),'notes':{r[0]:r[1] for r in c.execute('SELECT section,notes FROM recorded')},'settings':{r[0]:r[1] for r in c.execute('SELECT key,value FROM settings')}}
    def complete(self,sid):
        with self.db() as c:
            for e in SECTIONS[sid]['exercises']:
                rows=c.execute('SELECT result FROM attempts WHERE exercise=?',(e['id'],)).fetchall()
                if not any(json.loads(r[0])['status']=='correct' for r in rows): return False
            c.execute('INSERT OR IGNORE INTO completed VALUES(?,?)',(sid,self.now())); return True
    def note(self,sid,value):
        with self.db() as c: c.execute('INSERT INTO recorded VALUES(?,?) ON CONFLICT(section) DO UPDATE SET notes=excluded.notes',(sid,value))
    def setting(self,key,value):
        with self.db() as c: c.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,value))
