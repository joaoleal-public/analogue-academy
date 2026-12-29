"""Portable, inert development metadata; never an installation or approval manifest."""
import hashlib
import json
import re
from pathlib import Path

FORMAT = "analogue-academy-roadmap"
LEGACY_IDS = {f"F{i:02}" for i in range(1, 8)}
STATUSES = ("PLANNED", "AWAITING APPROVAL", "APPROVED", "IN PROGRESS",
            "COMPLETE", "PARTIAL", "BLOCKED", "DEFERRED")
ID = re.compile(r"F(?:0[1-9]|[1-9][0-9]{1,5})\Z")
HEADING = re.compile(r"^(F(?:0[1-9]|[1-9][0-9]{1,5})) — (.+)$", re.M)
LIMIT = 256 * 1024


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def decode(raw):
    if len(raw.encode("utf-8") if isinstance(raw, str) else raw) > LIMIT:
        raise ValueError("Roadmap exceeds the 256 KiB limit.")
    return validate(json.loads(raw, object_pairs_hook=pairs))


def read(path):
    with Path(path).open("rb") as f:
        return decode(f.read(LIMIT + 1))


def encoded(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def digest(doc):
    return hashlib.sha256(encoded(doc).encode()).hexdigest()


def string(value, maximum, single=False):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError("Invalid or oversized roadmap text.")
    if any(ord(c) < 32 and c not in "\n\t" or 0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError("Roadmap contains unsupported control characters.")
    if single and ("\n" in value or "\t" in value):
        raise ValueError("Invalid single-line roadmap field.")


def meta(f):
    spec = f"{f['id']} — {f['title']}\n{f['body']}"
    dep = re.search(r"^Dependencies: (.+)$", f["body"], re.M)
    # A semicolon introduces optional dependencies (e.g. F07); first sentence
    # is the required dependency definition, matching the written roadmap.
    required = re.split(r"[.;]", dep[1], maxsplit=1)[0] if dep else ""
    deps = re.findall(r"\bF\d+\b", required)
    est = re.search(r"^Estimate: (.+)$", f["body"], re.M)
    return {"id": f["id"], "title": f["title"], "spec": spec,
            "estimate": est[1] if est else "See roadmap",
            "dependencies": deps, "scope_hash": hashlib.sha256(spec.encode()).hexdigest(),
            "development_status": f["status"], "delivery_note": f["activation"]}


def validate(doc):
    if not isinstance(doc, dict) or set(doc) != {"format", "schema", "revision", "preamble", "features", "appendix"}:
        raise ValueError("Unsupported roadmap format.")
    if doc["format"] != FORMAT or type(doc["schema"]) is not int or doc["schema"] != 1:
        raise ValueError("Unsupported roadmap schema.")
    if type(doc["revision"]) is not int or not 1 <= doc["revision"] <= 2**31 - 1:
        raise ValueError("Invalid roadmap revision.")
    string(doc["preamble"], 30000)
    string(doc["appendix"], 150000)
    if HEADING.search(doc["preamble"]) or HEADING.search(doc["appendix"]) or "\nSUMMARY (" in doc["preamble"] or not doc["appendix"].startswith("SUMMARY ("):
        raise ValueError("Invalid roadmap framing.")
    fs = doc["features"]
    if not isinstance(fs, list) or not 7 <= len(fs) <= 200:
        raise ValueError("Roadmap must contain 7–200 features.")
    known = {}
    for f in fs:
        if not isinstance(f, dict) or set(f) != {"id", "title", "body", "status", "activation"}:
            raise ValueError("Invalid feature fields.")
        if not isinstance(f["id"], str) or not ID.fullmatch(f["id"]) or f["id"] in known:
            raise ValueError("Invalid or duplicate feature ID.")
        string(f["title"], 180, True); string(f["body"], 24000)
        string(f["activation"], 600, True)
        if f["status"] not in STATUSES or HEADING.search(f["body"]) or "\nSUMMARY (" in f["body"]:
            raise ValueError("Invalid status or feature body.")
        if not re.search(r"^Estimate: .+$", f["body"], re.M) or not re.search(r"^Dependencies: .+$", f["body"], re.M):
            raise ValueError("Estimate and Dependencies lines are required.")
        known[f["id"]] = meta(f)["dependencies"]
    if not LEGACY_IDS <= known.keys():
        raise ValueError("Original F01–F07 IDs are required.")
    visiting, done = set(), set()
    def visit(fid):
        if fid in visiting:
            raise ValueError("Cyclic feature dependencies.")
        if fid in done:
            return
        visiting.add(fid)
        for dep in known[fid]:
            if dep not in known:
                raise ValueError(f"Unknown dependency {dep} in {fid}.")
            visit(dep)
        visiting.remove(fid); done.add(fid)
    for fid in known:
        visit(fid)
    if len(encoded(doc).encode()) > LIMIT:
        raise ValueError("Roadmap exceeds the 256 KiB limit.")
    return doc


def catalog(doc):
    return {f["id"]: meta(f) for f in doc["features"]}


def from_text(text, revision):
    """One-time migration/developer utility; human-readable output is generated thereafter."""
    start = text.index("\nSUMMARY (")
    heads = list(HEADING.finditer(text[:start]))
    features = []
    for i, h in enumerate(heads):
        block = text[h.end():heads[i+1].start() if i+1 < len(heads) else start].strip()
        status, body = block.split("\n", 1)
        m = re.fullmatch(r"Status: (.+) \| Activation: (.+)", status)
        if not m:
            raise ValueError(f"Missing status line for {h[1]}.")
        features.append({"id": h[1], "title": h[2], "status": m[1],
                         "activation": m[2], "body": body})
    return validate({"format": FORMAT, "schema": 1, "revision": revision,
                     "preamble": text[:heads[0].start()].rstrip(), "features": features,
                     "appendix": text[start:].strip()})


def render(doc):
    validate(doc)
    blocks = [doc["preamble"]]
    for f in doc["features"]:
        blocks.append(f"{f['id']} — {f['title']}\nStatus: {f['status']} | Activation: {f['activation']}\n{f['body']}")
    return "\n\n".join(blocks + [doc["appendix"]]) + "\n"


def compare(current, proposed, entries):
    """Only newer snapshots, no deletions or silent changes to locked scope."""
    previous, incoming = catalog(current), catalog(proposed)
    if proposed["revision"] < current["revision"]:
        raise ValueError("Stale roadmap revision.")
    if proposed["revision"] == current["revision"]:
        if digest(proposed) != digest(current):
            raise ValueError("Different content at the same roadmap revision.")
        return {"added": [], "changed": [], "identical": True, "document_changed": False}
    if not previous.keys() <= incoming.keys():
        raise ValueError("Import would remove stable feature IDs; defer instead.")
    changed = []
    for fid in previous:
        if previous[fid] != incoming[fid]:
            changed.append(fid)
        item = entries.get(fid, {})
        if (previous[fid]["scope_hash"] != incoming[fid]["scope_hash"]
                and item.get("status") in ("APPROVED", "IN PROGRESS", "COMPLETE")):
            raise ValueError(f"{fid} scope is locked by local approval/completion.")
    return {"added": [fid for fid in incoming if fid not in previous],
            "changed": changed, "identical": False,
            "document_changed": (current["preamble"], current["appendix"]) != (proposed["preamble"], proposed["appendix"])}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Validate or render an inert roadmap file.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--render", type=Path, help="Write generated human-readable register to a new file.")
    args = parser.parse_args()
    doc = read(args.file)
    if args.render:
        with args.render.open("x", encoding="utf-8", newline="\n") as out:
            out.write(render(doc))
    print(f"Roadmap revision {doc['revision']}, {len(doc['features'])} IDs; SHA-256 {digest(doc)}")
