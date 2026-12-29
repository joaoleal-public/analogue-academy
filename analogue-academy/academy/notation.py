"""F09 source-bound offline MathML. Only explicitly released text is projected."""
import json
from pathlib import Path
from hashlib import sha256
ROOT=Path(__file__).resolve().parents[1]
def load():
    try:
        source=(ROOT/"content/math-source.json").read_bytes()
        doc=json.loads((ROOT/"content/math-rendered.json").read_text(encoding="utf-8"))
        if doc["schema"]!=1 or doc["source_sha256"]!=sha256(source).hexdigest(): return {}
        records=doc["records"]
        if not isinstance(records,dict): return {}
        return records
    except (OSError,ValueError,TypeError,KeyError): return {}
RECORDS=load()
def for_texts(texts):
    return {t:RECORDS[t] for t in texts if isinstance(t,str) and t in RECORDS}
def public_notation(course):
    texts=[]
    for s in course["sections"]:
        texts.extend(s["objectives"])
        for t in s["theory"]:
            texts.extend([t["body"],t.get("formula",""),*t["definitions"],*t["derivation"]])
        for e in s["exercises"]:
            texts.append(e["prompt"])
            texts.extend(f["label"] for f in e["fields"])
        if s.get("lab"): texts.extend([*s["lab"]["steps"],s["lab"]["observations"]])
    return for_texts(texts)
def enabled(root,data_dir):
    """Read without writes; an installed F09 defaults on, corrupt state falls back."""
    try:
        manifest=json.loads((Path(root)/"manager/installed.json").read_text(encoding="utf-8"))
        if manifest["schema"]!=1 or manifest["features"]["F09"]["installed"] is not True: return False
        path=Path(data_dir)/"manager.json"
        if not path.exists(): return True
        state=json.loads(path.read_text(encoding="utf-8"))
        if state["schema"]!=1: return False
        entry=state.get("sync",{}).get("features",{}).get("F09",{})
        settings=entry.get("settings",{})
        if settings=={}: return True
        return settings.get("typesetting") is True
    except (OSError,ValueError,KeyError,AttributeError,TypeError): return False
