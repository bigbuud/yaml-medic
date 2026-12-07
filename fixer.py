"""Core repair logic for YAML Medic.

Two modes:
  homepage - knows the structure of a Homepage (gethomepage.dev) services.yaml
             and re-indents it by content (group / service / key / widget).
  generic  - only cleans whitespace problems (tabs, BOM, CRLF, NBSP).

A valid input is never modified.
"""
import re

import yaml

SERVICE_KEYS = {
    "icon", "href", "ping", "description", "server", "container", "widget",
    "siteMonitor", "statusStyle", "showStats", "target", "weight", "abbr",
}
IND_GROUP, IND_SERVICE, IND_KEY, IND_WIDGET = 0, 4, 8, 10
ITEM_RE = re.compile(r"^- [^:#]+:\s*$")
MAX_CHANGES = 60


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def light_clean(text):
    """Line-count preserving cleanup (no tab expansion)."""
    text = text.lstrip("﻿")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace(" ", " ")


def normalize(text):
    """light_clean + tabs -> spaces + trailing whitespace removed."""
    text = light_clean(text).expandtabs(4)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return text if text.endswith("\n") else text + "\n"


def parse_error(text):
    """Return None when text is valid YAML, else a dict describing the error."""
    try:
        yaml.safe_load(text)
        return None
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        msg = getattr(exc, "problem", None) or str(exc).replace("\n", " ")
        return {
            "line": mark.line + 1 if mark else None,
            "column": mark.column + 1 if mark else None,
            "message": msg,
        }


def structure_warnings(text):
    """Soft checks against the Homepage services.yaml layout."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return []
    warnings = []
    if not isinstance(data, list):
        return ["Top level is geen lijst van groepen (Homepage verwacht '- Groep:')."]
    seen = set()
    for group in data:
        if not isinstance(group, dict) or len(group) != 1:
            warnings.append("Een groep heeft niet de vorm '- Groepsnaam:'.")
            continue
        (gname, services), = group.items()
        if not isinstance(services, list):
            warnings.append(f"Groep '{gname}' bevat geen lijst met services.")
            continue
        for svc in services:
            if not isinstance(svc, dict) or len(svc) != 1:
                warnings.append(f"In groep '{gname}' staat een service met een vreemde vorm.")
                continue
            (sname, body), = svc.items()
            if sname in seen:
                warnings.append(f"Dubbele servicenaam: '{sname}'.")
            seen.add(sname)
            if not isinstance(body, dict):
                warnings.append(f"Service '{sname}' heeft geen eigenschappen (icon, href, widget...).")
                continue
            widget = body.get("widget")
            if widget is not None and (not isinstance(widget, dict) or "type" not in widget):
                warnings.append(f"Widget van '{sname}' mist 'type:'.")
            stray = [k for k in body if k not in SERVICE_KEYS]
            if stray:
                warnings.append(f"Service '{sname}' heeft onbekende sleutel(s): {', '.join(map(str, stray))}.")
    return warnings


# --------------------------------------------------------------------------
# homepage re-indent
# --------------------------------------------------------------------------
def reindent_homepage(text):
    """Re-indent by content: group (0) / service (4) / key (8) / widget (10)."""
    lines = text.split("\n")
    item_indents = [len(l) - len(l.lstrip()) for l in lines if ITEM_RE.match(l.strip())]
    group_indent = min(item_indents) if item_indents else 0

    out, in_widget = [], False
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#"):
            out.append(raw.rstrip())
            continue
        ind = len(raw) - len(raw.lstrip())
        if ITEM_RE.match(s):
            in_widget = False
            level = IND_GROUP if ind <= group_indent else IND_SERVICE
            out.append(" " * level + s)
            continue
        if s.startswith("- "):  # list item inside a widget value
            out.append(" " * (IND_WIDGET + 2) + s)
            continue
        key = s.split(":", 1)[0].strip()
        if key in SERVICE_KEYS:
            in_widget = key == "widget"
            out.append(" " * IND_KEY + s)
        elif in_widget:
            out.append(" " * IND_WIDGET + s)
        else:
            out.append(" " * IND_KEY + s)
    return "\n".join(out)


# --------------------------------------------------------------------------
# public API
# --------------------------------------------------------------------------
def _show(line):
    return line.replace("\t", "→").replace(" ", "·") if line.strip() == "" else line.replace("\t", "→   ")


def _changes(before_text, after_text):
    before = light_clean(before_text).split("\n")
    after = after_text.split("\n")
    changes, total = [], 0
    for i, (b, a) in enumerate(zip(before, after), start=1):
        if b != a:
            total += 1
            if len(changes) < MAX_CHANGES:
                changes.append({"line": i, "before": _show(b), "after": a})
    return changes, total


def repair(text, mode="homepage"):
    """Return a result dict. Valid input is returned untouched."""
    mode = mode if mode in ("homepage", "generic") else "homepage"
    err = parse_error(text)
    if err is None and light_clean(text) == text:
        warnings = structure_warnings(text) if mode == "homepage" else []
        return {"status": "valid", "ok": True, "fixed": text, "error": None,
                "warnings": warnings, "changes": [], "changes_total": 0}

    candidates = [normalize(text)]
    if mode == "homepage":
        candidates.append(normalize(reindent_homepage(normalize(text))))

    best = None
    for cand in candidates:
        if parse_error(cand) is not None:
            continue
        warns = structure_warnings(cand) if mode == "homepage" else []
        if best is None or len(warns) < len(best[1]):
            best = (cand, warns)
        if not warns:
            break

    if best is None:
        fallback = candidates[-1]
        return {"status": "failed", "ok": False, "fixed": fallback,
                "error": parse_error(fallback) or err, "warnings": [],
                "changes": [], "changes_total": 0}

    fixed, warns = best
    changes, total = _changes(text, fixed)
    return {"status": "fixed", "ok": True, "fixed": fixed, "error": None,
            "warnings": warns, "changes": changes, "changes_total": total}
