"""F12: durable, inert scoped approvals. No execution or installation path.

Queue items are distinct from the single active APPROVED/IN PROGRESS entry.
The top-level extension survives F08/F11 rollback; those versions do not act
on it. On return, recheck every locked scope/clarification and dependency.
"""
import copy
import hashlib
import re
import uuid
from decimal import Decimal
from . import roadmap

ELIGIBLE = ("PLANNED", "AWAITING APPROVAL", "DEFERRED", "PARTIAL", "BLOCKED")
ACTIVE = ("APPROVED", "IN PROGRESS")


def empty():
    return {"schema": 1, "items": [], "history": []}


def ids(state):
    return [x["feature"] for x in state["queue"]["items"]]


def item(state, fid):
    return next((x for x in state["queue"]["items"] if x["feature"] == fid), None)


def active(state):
    return next((fid for fid, f in state["features"].items() if f["status"] in ACTIVE), None)


def validate(queue, catalog):
    """Structural validation including the retained historical approval objects.

    Stale snapshots are deliberately retained for explicit withdrawal, not
    discarded or silently reapproved (e.g. changes during a source rollback).
    """
    if (not isinstance(queue, dict) or set(queue) != {"schema", "items", "history"}
            or type(queue["schema"]) is not int or queue["schema"] != 1
            or not isinstance(queue["items"], list) or not isinstance(queue["history"], list)):
        raise ValueError("Invalid F12 queue; inspect a verified registry backup.")
    seen = set()
    for entry in queue["items"] + [h.get("item") if isinstance(h, dict) else None for h in queue["history"]]:
        if (not isinstance(entry, dict) or set(entry) != {"feature", "approval", "estimate"}
                or not isinstance(entry["feature"], str) or not roadmap.ID.fullmatch(entry["feature"])
                or not isinstance(entry["estimate"], str)):
            raise ValueError("Invalid queue approval record; inspect a backup.")
        a = entry["approval"]
        if (not isinstance(a, dict) or set(a) != {"id", "at", "source", "scope_hash", "spec",
                "planning_note", "batch_id", "roadmap_revision"}
                or not all(isinstance(a[k], str) for k in a if k != "roadmap_revision")
                or type(a["roadmap_revision"]) is not int or a["roadmap_revision"] < 1
                or not a["id"] or not a["batch_id"]
                or not a["spec"].startswith(entry["feature"] + " — ")
                or hashlib.sha256(a["spec"].encode()).hexdigest() != a["scope_hash"]
                or a["id"] in seen):
            raise ValueError("Invalid or duplicate queue approval snapshot; inspect a backup.")
        seen.add(a["id"])
    queued = [x["feature"] for x in queue["items"]]
    if len(queued) != len(set(queued)) or not set(queued) <= catalog.keys():
        raise ValueError("Duplicate or unknown queued feature.")
    for h in queue["history"]:
        if (set(h) != {"item", "at", "outcome"} or not isinstance(h["at"], str)
                or h["outcome"] not in ("WITHDRAWN", "PROMOTED", "INSTALLED")):
            raise ValueError("Invalid queue history.")


def retire(state, fid, outcome, stamp):
    q = state["queue"]
    record = item(state, fid)
    if record is None:
        raise ValueError("Feature is not queued.")
    q["items"].remove(record)
    q["history"].append({"item": record, "at": stamp, "outcome": outcome})
    return record


def conflict(registry, record):
    fid, a = record["feature"], record["approval"]
    entry, meta = registry.feature(fid), registry.catalog[fid]
    if a["scope_hash"] != meta["scope_hash"] or a["spec"] != meta["spec"]:
        return "Scope changed; withdraw and explicitly reapprove."
    if a["planning_note"] != entry["planning_note"]:
        return "Planning note changed; withdraw and explicitly reapprove."
    if entry["status"] not in ELIGIBLE or fid in registry.installed:
        return "Local state conflicts with queued approval; inspect status and withdraw the queue record."
    if meta["development_status"] == "COMPLETE":
        return "Development recorded complete; install a compatible approved release instead."
    return ""


def locked_import(registry, proposed):
    incoming = roadmap.catalog(proposed)
    for record in registry.state["queue"]["items"]:
        fid = record["feature"]
        if incoming[fid]["scope_hash"] != registry.catalog[fid]["scope_hash"]:
            raise ValueError(f"{fid} scope is locked by queued approval. Withdraw it before importing a changed scope.")


def resources(estimates):
    """Sum only recognized reported ranges; never invent missing estimates."""
    totals = {"tokens_k": [Decimal(0), Decimal(0)], "minutes": [Decimal(0), Decimal(0)],
              "runtime_eur": [Decimal(0), Decimal(0)]}
    unknown = {key: [] for key in totals}
    patterns = {"tokens_k": r"(\d+(?:\.\d+)?)(?:\s*[–-]\s*(\d+(?:\.\d+)?))?k\s+tokens\b",
                "minutes": r"(\d+(?:\.\d+)?)(?:\s*[–-]\s*(\d+(?:\.\d+)?))?\s*min\b",
                "runtime_eur": r"€(\d+(?:\.\d+)?)\s+runtime API cost"}
    for fid, estimate in estimates:
        for key, pattern in patterns.items():
            match = re.search(pattern, estimate)
            if not match:
                unknown[key].append(fid)
                continue
            lo = Decimal(match[1]); hi = Decimal(match[2] or match[1]) if key != "runtime_eur" else lo
            if hi < lo:
                unknown[key].append(fid)
                continue
            totals[key][0] += lo
            totals[key][1] += hi
    def number(x):
        return str(x.normalize()) if x == 0 else format(x.normalize(), "f")
    units = {"tokens_k": "k tokens", "minutes": " min", "runtime_eur": " runtime API cost"}
    result = {}
    for key, (lo, hi) in totals.items():
        value = number(lo) + ("–" + number(hi) if lo != hi else "")
        result[key] = ("€" if key == "runtime_eur" else "") + value + units[key]
        if unknown[key]:
            result[key] = ("Known subtotal: " + result[key] if len(unknown[key]) < len(estimates) else "Unknown") + "; missing: " + ", ".join(unknown[key])
    return result


def preview(registry, selected, revision):
    if type(revision) is not int or revision != registry.state["revision"]:
        raise ValueError("Registry changed; refresh and review again.")
    if (not isinstance(selected, list) or not 1 <= len(selected) <= len(registry.catalog)
            or not all(isinstance(fid, str) for fid in selected) or len(set(selected)) != len(selected)):
        raise ValueError("Select distinct feature IDs in the intended order.")
    prior = set(ids(registry.state))
    available = {fid for fid in registry.catalog if registry.dependency_met(fid)}
    current = active(registry.state)
    if current and set(registry.catalog[current]["dependencies"]) <= available:
        available.add(current)
    # Previously queued work must itself be valid and dependency-ordered to
    # serve as a prerequisite. Do not promise completion of held entries.
    for record in registry.state["queue"]["items"]:
        fid = record["feature"]
        if not conflict(registry, record) and set(registry.catalog[fid]["dependencies"]) <= available:
            available.add(fid)
    rows = []
    for fid in selected:
        entry, meta = registry.feature(fid), registry.catalog[fid]
        if (fid in prior or fid in registry.installed or meta["development_status"] == "COMPLETE"
                or entry["status"] not in ELIGIBLE):
            raise ValueError(f"{fid} is already queued, active, delivered or not eligible for approval.")
        missing = [d for d in meta["dependencies"] if d not in available]
        if missing:
            raise ValueError(f"{fid} needs {', '.join(missing)} installed or explicitly queued earlier. Review the order.")
        waiting = [d for d in meta["dependencies"] if not registry.dependency_met(d)]
        rows.append({"feature": fid, "title": meta["title"], "scope_hash": meta["scope_hash"],
                     "spec": meta["spec"], "planning_note": entry["planning_note"],
                     "estimate": meta["estimate"], "dependencies": meta["dependencies"],
                     "waiting_for": waiting, "position": len(prior) + len(rows) + 1})
        available.add(fid)
    review = {"revision": revision, "roadmap_revision": registry.roadmap["revision"], "items": rows,
              "totals": resources([(r["feature"], r["estimate"]) for r in rows])}
    review["digest"] = roadmap.digest(review)
    return review


def approve(registry, body, stamp):
    review = preview(registry, body.get("features"), body.get("revision"))
    if body.get("digest") != review["digest"]:
        raise ValueError("Confirm the exact previewed batch, including order and scope.")
    state = copy.deepcopy(registry.state)
    batch = str(uuid.uuid4())
    for row in review["items"]:
        fid = row["feature"]
        a = {"id": str(uuid.uuid4()), "at": stamp, "source": "Explicit local batch confirmation",
             "scope_hash": row["scope_hash"], "spec": row["spec"], "planning_note": row["planning_note"],
             "batch_id": batch, "roadmap_revision": review["roadmap_revision"]}
        state["queue"]["items"].append({"feature": fid, "approval": a, "estimate": row["estimate"]})
    return state, f"Approved and queued {', '.join(body['features'])}. No build started or installed. Batch {batch}."


def view(registry):
    state = registry.state
    current = active(state)
    rows = []
    for index, record in enumerate(state["queue"]["items"]):
        fid = record["feature"]
        reason = conflict(registry, record)
        unmet = [d for d in registry.catalog[fid]["dependencies"] if not registry.dependency_met(d)]
        wait = reason or ("Requires installed: " + ", ".join(unmet) if unmet else "")
        rows.append({**copy.deepcopy(record), "title": registry.catalog[fid]["title"], "position": index + 1,
                     "hold": wait, "conflict": reason,
                     "can_prepare": index == 0 and not current and not wait})
    return {"items": rows, "active": current,
            "totals": resources([(r["feature"], r["estimate"]) for r in rows]) if rows else {},
            "history_count": len(state["queue"]["history"]),
            "recent_history": copy.deepcopy(state["queue"]["history"][-10:][::-1])}


def reorder(registry, state, order):
    old = ids(state)
    if (not isinstance(order, list) or not all(isinstance(fid, str) for fid in order)
            or len(order) != len(old) or set(order) != set(old) or not order):
        raise ValueError("Reorder must contain every queued feature exactly once.")
    for pos, fid in enumerate(order):
        if any(dep in order[pos + 1:] and not registry.dependency_met(dep)
               for dep in registry.catalog[fid]["dependencies"]):
            raise ValueError(f"Place required dependencies before {fid}.")
    state["queue"]["items"] = [item(state, fid) for fid in order]


def summary(registry):
    q = view(registry)
    if not q["items"]:
        raise ValueError("No queued approvals to copy.")
    lines = ["Analogue Academy — reviewed local batch approval queue (planning record only).",
             "Do NOT implement the entire batch. Each build requires explicit promotion of the next",
             "eligible feature and its separate, feature-specific handover pasted into ChatGPT.",
             "No code generation, installation, activation or automatic submission is authorised.",
             f"Current roadmap revision: {registry.roadmap['revision']}; active feature: {q['active'] or 'none'}.",
             "Queue order:"]
    for row in q["items"]:
        a = row["approval"]
        lines += [f"{row['position']}. {row['feature']} — {row['title']}",
                  f"   Approval {a['id']} ({a['at']}); batch {a['batch_id']}; approved revision {a['roadmap_revision']}",
                  f"   Scope SHA-256: {a['scope_hash']}; estimate: {row['estimate']}",
                  f"   Dependencies: {', '.join(registry.catalog[row['feature']]['dependencies']) or 'none'}",
                  f"   Saved clarification: {a['planning_note'] or '(none)'}",
                  f"   Status: {row['hold'] or 'queued'}"]
    lines += ["Initial queue estimates (not measured plan usage): " + "; ".join(q["totals"].values()),
              "Remaining ChatGPT plan allowance: unknown. Use F10 for separately reviewed deployment."]
    return "\n".join(lines)
