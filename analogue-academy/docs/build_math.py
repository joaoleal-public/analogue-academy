"""Developer-only offline TeX compiler. Pandoc is not needed to run the course."""
import hashlib
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT = Path(__file__).resolve().parents[1]
TAGS = set("math semantics mrow mi mn mo mfrac msqrt mroot msub msup msubsup munder mover munderover mtable mtr mtd mtext mspace mstyle mpadded mphantom menclose annotation".split())
ATTRS = set("display mathvariant stretchy fence form movablelimits columnalign rowalign columnspacing rowspacing linethickness width height depth mathsize scriptlevel displaystyle accent accentunder notation encoding lspace rspace largeop separator".split())
def visible_text(sections, solutions=False):
    for s in sections:
        yield from s["objectives"]
        for t in s["theory"]:
            yield t["body"]
            if t.get("formula"): yield t["formula"]
            yield from t["definitions"]
            yield from t["derivation"]
        for e in s["exercises"]:
            yield e["prompt"]
            for f in e["fields"]: yield f["label"]
            if solutions:
                yield from e["steps"]
                yield e.get("check", "")
        if s.get("lab"):
            yield from s["lab"]["steps"]
            yield s["lab"]["observations"]
def ast(e):
    tag=e.tag.split("}")[-1]
    if tag not in TAGS: raise ValueError(f"Unknown MathML tag {tag}")
    attrs={}
    for k,v in e.attrib.items():
        if k=="style" and tag=="mtd" and v.strip().rstrip(";") in ("text-align: left","text-align: right","text-align: center"):
            attrs["columnalign"]=v.split(":")[1].strip().rstrip(";")
        elif k in ATTRS: attrs[k]=v
        else: raise ValueError(f"Unknown MathML attribute {tag}/{k}={v}")
    children=[]
    if e.text: children.append(e.text)
    for child in e:
        children.append(ast(child))
        if child.tail: children.append(child.tail)
    return {"tag":tag,"attrs":attrs,"children":children}
def main():
    source=(ROOT/"content/math-source.json").read_bytes()
    records=json.loads(source)["records"]
    sections=[s for p in sorted((ROOT/"content").glob("week-*.json")) for s in json.loads(p.read_text(encoding="utf-8"))]
    valid=set(visible_text(sections, True))
    all_tex=list(dict.fromkeys((sp["tex"],sp["display"]) for r in records for sp in r["spans"]))
    api=json.loads(subprocess.run(["pandoc","-t","json"],input="",text=True,capture_output=True,check=True).stdout)["pandoc-api-version"]
    doc={"pandoc-api-version":api,"meta":{},"blocks":[{"t":"Para","c":[{"t":"Math","c":[{"t":"DisplayMath" if display else "InlineMath"},tex]}]} for tex,display in all_tex]}
    p=subprocess.run(["pandoc","-f","json","-t","html","--mathml"],input=json.dumps(doc),text=True,capture_output=True,check=True)
    if p.stderr.strip(): raise ValueError(p.stderr)
    nodes=ET.fromstring("<root>"+p.stdout+"</root>")
    if len(nodes)!=len(all_tex): raise ValueError("Incomplete conversion")
    compiled={}
    for (tex,display),para in zip(all_tex,nodes):
        if len(para)!=1 or para[0].tag!="{http://www.w3.org/1998/Math/MathML}math": raise ValueError(f"Unconverted TeX: {tex}")
        annotation=para[0].find(".//{http://www.w3.org/1998/Math/MathML}annotation")
        if annotation is None or annotation.text!=tex: raise ValueError(f"Changed TeX: {tex}")
        compiled[tex,display]=ast(para[0])
    out={}
    for r in records:
        raw=r["source"]
        if raw not in valid or raw in out: raise ValueError("Unrecognised or duplicate curriculum text")
        pos=0; segments=[]
        for sp in r["spans"]:
            start,end=sp["start"],sp["end"]
            if not (pos<=start<end<=len(raw)) or raw[start:end]!=sp["source"]: raise ValueError("Invalid source span")
            if start>pos: segments.append({"text":raw[pos:start]})
            segments.append({"text":sp["source"],"math":compiled[sp["tex"],sp["display"]],"display":sp["display"]})
            pos=end
        if pos<len(raw): segments.append({"text":raw[pos:]})
        out[raw]=segments
    for s in sections:
        for t in s["theory"]:
            if t.get("formula") and t["formula"] not in out: raise ValueError("Missing formula")
    version=subprocess.run(["pandoc","--version"],text=True,capture_output=True,check=True).stdout.splitlines()[0]
    target={"schema":1,"generator":version,"source_sha256":hashlib.sha256(source).hexdigest(),"records":out}
    (ROOT/"content/math-rendered.json").write_text(json.dumps(target,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    print(f"{len(sections)} sections; {len(records)} annotated texts; {len(all_tex)} distinct TeX variants")
if __name__=="__main__": main()
