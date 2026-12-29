"""Read-only F10 handoff. Never imports/executes the sibling updater or mutates it."""
import json
import re
from pathlib import Path


def regular_text(path, limit):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Not a regular local file.")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File exceeds display limit.")
    return data.decode("utf-8")


def overview(root):
    root = Path(root)
    folder = root.parent / "updater"
    history = root.parent / (root.name + ".update-history")
    info = {"folder": str(folder), "history_folder": str(history), "available": False,
            "version": None, "transactions": [], "history_note": "No history summary found."}
    try:
        if folder.is_symlink():
            raise ValueError("Linked updater folder.")
        script = regular_text(folder / "project_update.py", 512 * 1024)
        match = re.search(r'^VERSION = "(\d+\.\d+\.\d+)"\r?$', script, re.M)
        if not match:
            raise ValueError("Version declaration not found.")
        info["available"] = True
        info["version"] = match[1]
    except (OSError, ValueError):
        pass
    try:
        if history.is_symlink():
            raise ValueError("Linked history folder.")
        summary = history / "history.json"
        if summary.exists():
            doc = json.loads(regular_text(summary, 8 * 1024 * 1024))
            if doc.get("schema") != 1 or not isinstance(doc.get("transactions"), list):
                raise ValueError("Invalid history summary.")
            for item in reversed(doc["transactions"][-8:]):
                keys = ("transaction_id", "update_id", "feature_id", "status", "direction", "date")
                if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and len(item[k]) <= 300 for k in keys):
                    raise ValueError("Invalid history entry.")
                info["transactions"].append({k: item[k] for k in keys})
            info["history_note"] = "Read-only F10 summary; may lag the authoritative transaction journals."
    except (OSError, ValueError, TypeError, AttributeError):
        info["transactions"] = []
        info["history_note"] = "History summary unavailable or invalid; inspect the standalone updater."
    info["handoff"] = (
        "Save your lesson work, stop the course, and close the Feature Manager (including its terminal).\n"
        f"Open the sibling updater folder: {folder}\n"
        "On Windows double-click Update-Windows.bat. On Linux/macOS run ./update.sh.\n"
        f"If needed, Select project folder: {root}\n"
        "Select Preview update bundle, Apply update bundle, History, Rollback or Recover. "
        "Only use a trusted approved update and confirm the exact operation in the updater. "
        "After operation completes, restart the Feature Manager to reconcile installed versions.\n"
        f"Transaction history: {history}"
    )
    return info
