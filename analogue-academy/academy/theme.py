"""Read installed local F08/F13 appearance without mutating learner data."""
import json
from pathlib import Path

ORIGINAL = "original"
PURPLE = "purple"
THEMES = (ORIGINAL, PURPLE)  # Keep the original F08 state schema unchanged.
PALETTES = {
    ORIGINAL: ("Original", "#F4F6F2", "#FFFFFF", "#116B61", "#172A2A", "#607270"),
    PURPLE: ("Purple Light", "#F4EFFA", "#FFFFFF", "#532B88", "#2F184B", "#503B63"),
    "dark-midnight-amethyst": ("Midnight Amethyst", "#191127", "#2A1D40", "#AD8AF1", "#F5EFFC", "#C5B6DA"),
    "dark-royal-aubergine": ("Royal Aubergine", "#2F184B", "#402460", "#C8B1E4", "#F4EFFA", "#D5C6E9"),
    "dark-indigo-dusk": ("Indigo Dusk", "#151527", "#22243E", "#A49BFA", "#EEEEFF", "#B8B8D5"),
    "dark-plum-noir": ("Plum Noir", "#241522", "#38243A", "#D397C5", "#FFF0F9", "#D1B3CE"),
    "dark-smoky-lavender": ("Smoky Lavender", "#24232C", "#35323F", "#B9A6E4", "#F5F1FC", "#C6BECF"),
    "dark-electric-violet": ("Electric Violet", "#160F2C", "#271C48", "#B997FF", "#F8F3FF", "#C9B9E9"),
}
DARK_THEMES = tuple(k for k in PALETTES if k not in THEMES)


def theme_options(dark=False):
    return [{"id": key, "name": value[0], "colors": list(value[1:])}
            for key, value in PALETTES.items() if dark or key in THEMES]


def selected(entry):
    """Effective legacy choice; activation is Purple selection, not build completion."""
    if (isinstance(entry, dict) and entry.get("status") == "COMPLETE"
            and entry.get("enabled") is True
            and entry.get("settings") == {"theme": PURPLE}):
        return PURPLE
    return ORIGINAL


def saved_dark(entry):
    """Read only allowlisted dark preference; an old release may disable enabled."""
    if not isinstance(entry, dict) or entry.get("status") != "COMPLETE":
        return None
    settings = entry.get("settings")
    if not isinstance(settings, dict) or set(settings) != {"theme"}:
        return None
    choice = settings["theme"]
    return choice if choice in DARK_THEMES else None


def installed_feature(manifest, fid):
    record = manifest.get("features", {}).get(fid, {})
    return (manifest.get("schema") == 1 and record.get("installed") is True
            and isinstance(record.get("version"), str) and bool(record["version"]))


def effective_theme(root, data_dir):
    """Fail closed to the legacy appearance if F13 is unavailable or invalid."""
    try:
        manifest = json.loads((Path(root) / "manager" / "installed.json").read_text(encoding="utf-8"))
        if not installed_feature(manifest, "F08"):
            return ORIGINAL
        state = json.loads((Path(data_dir) / "manager.json").read_text(encoding="utf-8"))
        if state.get("schema") != 1:
            return ORIGINAL
        entries = state["sync"]["features"]
        fallback = selected(entries.get("F08"))
        if installed_feature(manifest, "F13"):
            # Read preference even after an older manager disabled activation on
            # rollback. Reapplying the approved source restores the saved choice.
            return saved_dark(entries.get("F13")) or fallback
        return fallback
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ORIGINAL


def theme_html(content, theme):
    """Set an allowlisted theme before the first CSS paint."""
    value = theme if isinstance(theme, str) and theme in PALETTES else ORIGINAL
    content = content.replace(b'<html lang="en">', f'<html lang="en" data-theme="{value}">'.encode(), 1)
    if value in DARK_THEMES:
        content = content.replace(b'<meta name="color-scheme" content="light">', b'<meta name="color-scheme" content="dark">', 1)
    return content
