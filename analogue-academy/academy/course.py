"""Load and validate data-driven curriculum. No answers in public responses."""
from pathlib import Path
import json, math, re, copy
ROOT = Path(__file__).resolve().parents[1]
def load_course():
    manifest = json.loads((ROOT/'content/manifest.json').read_text(encoding='utf-8'))
    sections=[]; ids=set(); exids=set()
    for path in sorted((ROOT/'content').glob('week-*.json')):
        for s in json.loads(path.read_text(encoding='utf-8')):
            if s['id'] in ids: raise ValueError('Duplicate section '+s['id'])
            ids.add(s['id'])
            if not s['theory'] or not s['exercises']: raise ValueError('Incomplete section '+s['id'])
            for e in s['exercises']:
                if e['id'] in exids: raise ValueError('Duplicate exercise '+e['id'])
                exids.add(e['id'])
                if not e['steps'] or not e['fields']: raise ValueError('Incomplete exercise '+e['id'])
                for f in e['fields']:
                    if f['kind']=='number' and not math.isfinite(f['expected']): raise ValueError('Invalid expected value')
                    if f['kind']=='choice' and f['expected'] not in f['options']: raise ValueError('Invalid choice answer')
            sections.append(s)
    manifest['sections']=sections
    return manifest
COURSE=load_course()
SECTIONS={s['id']:s for s in COURSE['sections']}
EXERCISES={e['id']:(s,e) for s in COURSE['sections'] for e in s['exercises']}
def public_course():
    data=copy.deepcopy(COURSE)
    for s in data['sections']:
        for e in s['exercises']:
            e.pop('steps'); e.pop('check',None)
            for f in e['fields']:
                for key in ('expected','tolerance','hint'): f.pop(key,None)
    from .notation import public_notation
    data["notation"]=public_notation(data)
    return data

# Units are case sensitive (mA != MA); support a bare number in the requested unit.
UNITS={'V':('voltage',1),'mV':('voltage',1e-3),'A':('current',1),'mA':('current',1e-3),'uA':('current',1e-6),'Ω':('resistance',1),'kΩ':('resistance',1e3),'MΩ':('resistance',1e6),'W':('power',1),'mW':('power',1e-3),'Hz':('frequency',1),'kHz':('frequency',1e3),'MHz':('frequency',1e6),'s':('time',1),'ms':('time',1e-3),'us':('time',1e-6),'F':('capacitance',1),'uF':('capacitance',1e-6),'nF':('capacitance',1e-9),'°':('angle',1),'dB':('decibel',1),'rad/s':('angular_frequency',1),'V/us':('slew',1),'':('dimensionless',1),'%':('percent',1)}
def evaluate(exercise, answers):
    if not isinstance(answers,dict): raise ValueError('Answers must be an object.')
    result=[]
    for f in exercise['fields']:
        raw=str(answers.get(f['id'],'')).strip()
        if not raw: raise ValueError('Answer every part before evaluating.')
        if len(raw)>150: raise ValueError('Answer too long.')
        if f['kind']=='choice':
            ok=raw==f['expected']; msg='Correct.' if ok else f.get('hint','Reconsider the underlying circuit principle.')
        else:
            m=re.fullmatch(r'([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)\s*(.*?)',raw)
            if not m: ok=False; msg='Enter a numerical value and optionally its unit (e.g. 2.5 mA).'
            else:
                value=float(m[1].replace(',','.')); given=m[2].replace('μ','u').replace('µ','u').replace('Ω','Ω').replace('ohms','Ω').replace('ohm','Ω')
                requested=f['unit'].replace('µ','u')
                supplied=UNITS.get(given or requested); target=UNITS.get(requested)
                if not supplied or not target or supplied[0]!=target[0]:
                    ok=False; msg='Check the unit and physical quantity.'
                else:
                    value=value*supplied[1]/target[1]
                    ok=math.isfinite(value) and math.isclose(value,f['expected'],rel_tol=f.get('tolerance',0.005),abs_tol=max(abs(f['expected'])*0.00001,1e-8))
                    msg='Correct.' if ok else f.get('hint','Check your equation, substitution and unit conversion.')
        result.append({'id':f['id'],'correct':ok,'feedback':msg})
    count=sum(x['correct'] for x in result)
    return {'status':'correct' if count==len(result) else 'partial' if count else 'incorrect','score':count,'total':len(result),'fields':result}
