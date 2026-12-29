"""Core repair logic for YAML Medic.

Works for (almost) any YAML: Docker Compose (Dockhand), Home Assistant, ESPHome,
Homepage, Kubernetes, GitHub Actions, ...

Strategy
  1. clean      - BOM, CRLF, tabs in indentation, non-breaking spaces, trailing spaces
  2. solve      - error-guided repair: parse, look at the line the parser complains
                  about, try a few well-known fixes on that line (and its neighbours),
                  keep the first one that makes the parser get further. Repeat.
                  Fixes: re-indent, missing space after ':', unquoted values such as
                  "{{ template }}" or "text: with colon".
  3. structure  - schema.py: re-indent Compose / Home Assistant / Homepage based on
                  what the keys mean (also repairs "valid but nonsense" input)

Block scalars (| and >) are never touched, only moved along with their header.
A valid and sensible input is never modified (except BOM / CRLF / NBSP cleanup).
"""
import re
import time

import yaml

import schema

MODES = ("auto", "homepage", "generic")
KIND_LABELS = {
    "homepage": "Homepage",
    "compose": "Docker Compose / Dockhand",
    "homeassistant": "Home Assistant",
    "esphome": "ESPHome",
    "kubernetes": "Kubernetes",
    "actions": "GitHub Actions",
    "generic": "Algemene YAML",
}

MAX_CHANGES = 60
TIME_BUDGET = 6.0  # seconds

HA_TOP = {
    "homeassistant", "automation", "script", "scene", "sensor", "binary_sensor", "template",
    "input_boolean", "input_number", "input_select", "input_text", "input_datetime",
    "input_button", "group", "lovelace", "default_config", "mqtt", "logger", "recorder",
    "http", "light", "switch", "climate", "cover", "fan", "media_player", "notify",
    "shell_command", "rest_command", "utility_meter", "counter", "timer", "zone", "person",
    "history", "logbook", "energy", "frontend", "mobile_app", "cloud", "tts", "camera",
}
HA_INNER = ("platform", "trigger", "condition", "action", "entity_id", "alias", "service")


# --------------------------------------------------------------------------
# parsing (tolerant of !secret / !include / !lambda ..., reports duplicate keys)
# --------------------------------------------------------------------------
class _Loader(yaml.SafeLoader):
    def __init__(self, stream):
        super().__init__(stream)
        self.dups = []

    def construct_mapping(self, node, deep=False):
        if isinstance(node, yaml.MappingNode):
            seen = set()
            for key_node, _ in node.value:
                if key_node.tag == "tag:yaml.org,2002:merge":
                    continue
                try:
                    key = self.construct_object(key_node, deep=True)
                    if key in seen:
                        self.dups.append((key, key_node.start_mark.line + 1))
                    else:
                        seen.add(key)
                except Exception:
                    continue
        return super().construct_mapping(node, deep=deep)


def _any_tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


_Loader.add_multi_constructor("!", _any_tag)


def _err_dict(exc):
    mark = getattr(exc, "problem_mark", None)
    msg = getattr(exc, "problem", None) or str(exc).replace("\n", " ")
    return {
        "line": mark.line + 1 if mark else None,
        "column": mark.column + 1 if mark else None,
        "message": msg,
    }


def parse(text):
    """Return (docs, error, duplicate_keys)."""
    loader = _Loader(text)
    docs = []
    try:
        while loader.check_data():
            docs.append(loader.get_data())
        return docs, None, list(loader.dups)
    except yaml.YAMLError as exc:
        return None, _err_dict(exc), []
    except Exception as exc:  # noqa: BLE001 - never crash on weird input
        return None, {"line": None, "column": None, "message": str(exc)}, []
    finally:
        loader.dispose()


def parse_error(text):
    return parse(text)[1]


# --------------------------------------------------------------------------
# cleaning
# --------------------------------------------------------------------------
def light_clean(text):
    """Line-count preserving cleanup: BOM, CRLF, NBSP in indentation / after ':'."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for line in text.split("\n"):
        m = re.match(r"[ \t ]*", line)
        line = m.group().replace(" ", " ") + line[m.end():]
        out.append(line.replace(": ", ": "))
    return "\n".join(out)


def _expand_leading(line):
    m = re.match(r"[ \t]+", line)
    if m and "\t" in m.group():
        return m.group().expandtabs(4) + line[m.end():]
    return line


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _skippable(line):
    return not line.strip() or line.lstrip().startswith("#")


_BLOCK_HDR = re.compile(
    r"^(?P<ind>[ ]*)(?P<dash>(?:-[ ]+)*)"
    r"(?P<key>(?:[^\s#'\"\-\[{][^#]*?:[ ]+)?)"
    r"(?:[!&]\S*[ ]+)*[|>][+-]?[1-9]?[+-]?[ ]*(?:#.*)?$"
)


def _protected(lines):
    """Lines that are block-scalar content (| / >) -> (set, {header: (start, end)})."""
    prot, ranges = set(), {}
    i, n = 0, len(lines)
    while i < n:
        m = _BLOCK_HDR.match(lines[i])
        if not m:
            i += 1
            continue
        ind, dash = len(m["ind"]), m["dash"]
        if m["key"]:
            base = ind + len(dash)
        elif dash:
            base = ind + len(dash) - len(re.findall(r"-[ ]+", dash)[-1])
        else:
            base = ind - 1
        j, last = i + 1, i
        while j < n:
            if not lines[j].strip():
                j += 1
            elif _indent(lines[j]) > base:
                last = j
                j += 1
            else:
                break
        if last > i:
            ranges[i] = (i + 1, last + 1)
            prot.update(range(i + 1, last + 1))
        i = last + 1
    return prot, ranges


_FENCE = re.compile(r"^\s*```[\w-]*\s*$")
_SMART = re.compile(r"^(?P<pre>\s*(?:-\s+)?(?:[^:#'\"]+:\s+)?)[“”„‘’](?P<body>[^“”„\"]*)[“”‘’](?P<post>\s*)$")


def _strip_wrapping(lines):
    """Drop ``` fences and a common left margin (copied from chat / docs)."""
    used = [l for l in lines if l.strip()]
    if used and _FENCE.match(used[0]):
        lines = [l for l in lines if not _FENCE.match(l)]
        used = [l for l in lines if l.strip()]
    margin = min((_indent(l) for l in used), default=0)
    return [l[margin:] for l in lines] if margin else lines


def _plain_quotes(line):
    m = _SMART.match(line)
    return m["pre"] + _quote(m["body"]) + m["post"] if m else line


def _clean_lines(text):
    lines = [_expand_leading(l) for l in light_clean(text).split("\n")]
    lines = _strip_wrapping(lines)
    prot, _ = _protected(lines)
    lines = [l if i in prot else _plain_quotes(l.rstrip()) for i, l in enumerate(lines)]
    joined = "\n".join(lines).rstrip("\n") + "\n"
    return joined.split("\n")


# --------------------------------------------------------------------------
# error-guided solver
# --------------------------------------------------------------------------
def _key_col(line):
    m = re.match(r"^( *)((?:-[ ]+)*)", line)
    return len(m.group(1)) + len(m.group(2))


def _opens_block(line):
    s = re.sub(r"\s+#.*$", "", line).rstrip()
    return s.endswith(":")


def _reindent(lines, i, new_indent, ranges):
    delta = new_indent - _indent(lines[i])
    out = list(lines)
    out[i] = " " * new_indent + lines[i].lstrip(" ")
    if i in ranges:
        start, end = ranges[i]
        for j in range(start, end):
            if not out[j].strip():
                continue
            if delta >= 0:
                out[j] = " " * delta + out[j]
            else:
                out[j] = out[j][min(-delta, _indent(out[j])):]
    return out


def _indent_candidates(lines, t, structural):
    cur = _indent(lines[t])
    above = [j for j in structural if j < t]
    if not above:
        return [0] if cur else []
    p = above[-1]
    kc, pi = _key_col(lines[p]), _indent(lines[p])
    cands = []
    if _opens_block(lines[p]):
        cands += [kc + 2, kc]
    else:
        cands += [kc, pi]
    for j in reversed(above):
        cands += [_indent(lines[j]), _key_col(lines[j])]
    seen, out = set(), []
    for c in cands:
        if c >= 0 and c != cur and c not in seen:
            seen.add(c)
            out.append(c)
    return out[:12]


_KEY_NOSPACE = re.compile(r"^(?P<pre> *(?:-[ ]+)*)(?P<key>[A-Za-z_][\w.\-]*):(?P<rest>[^\s/:].*)$")
_KV = re.compile(
    r"^(?P<pre> *(?:-[ ]+)*)"
    r"(?:(?P<key>[^\s'\"#\[\]{}&*!|>%@`,?:\-][^:]*?):[ ]+)?"
    r"(?P<val>\S.*?)[ ]*$"
)


def _fix_colon_space(line):
    m = _KEY_NOSPACE.match(line)
    return f"{m['pre']}{m['key']}: {m['rest']}" if m else None


def _quote(s):
    if '"' not in s and "\\" not in s:
        return f'"{s}"'
    return "'" + s.replace("'", "''") + "'"


def _quote_value(line):
    m = _KV.match(line)
    if not m:
        return None
    val, has_key = m["val"], bool(m["key"])
    if val[0] in "\"'|>&*!":
        return None
    if val[0] in "[{" and not val.startswith(("{{", "{%")):
        return None
    comment = ""
    mc = re.search(r"\s+#", val)
    if mc and not any(q in val[:mc.start()] for q in "\"'"):
        val, comment = val[:mc.start()], val[mc.start():]
    val = val.rstrip()
    needs = (
        val.startswith(("{{", "{%"))
        or val[0] in "@`%"
        or ": " in val
        or (has_key and val.endswith(":"))
    )
    if not needs:
        return None
    return line[:m.start("val")] + _quote(val) + comment


def _fix_alias(line):
    """`cron: */5` or `host: *.lan` - a '*' or '&' that is not a real alias / anchor."""
    m = _KV.match(line)
    if not m or m["val"][0] not in "*&" or re.match(r"^[*&][\w-]+(\s|$)", m["val"]):
        return None
    return line[:m.start("val")] + _quote(m["val"])


def _fix_unclosed(line):
    """Close a quote or bracket that was opened on this line and never closed."""
    m = _KV.match(line)
    if not m:
        return None
    val = m["val"]
    q = val[0]
    if q in "\"'":
        body = val[1:].replace("\\" + q, "").replace("''", "")
        return line.rstrip() + q if body and q not in body else None
    if q in "[{" and len(val) > 1 and not val.startswith(("{{", "{%")):
        close = "]" if q == "[" else "}"
        if close not in val:
            return line.rstrip().rstrip(",") + close
    return None


_NO_COLON = re.compile(r"^(?P<pre> *(?:-[ ]+)?)(?P<key>[a-z_][\w.\-]*)(?:[ ]*=[ ]*|[ ]+)(?P<val>[^:]+?)[ ]*$")
_BARE_KEY = re.compile(r"^ *(?:-[ ]+)?[a-z_][\w\-]*$")


def _fix_missing_colon(line):
    m = _NO_COLON.match(line)
    if m:
        return f"{m['pre']}{m['key']}: {m['val']}"
    return line + ":" if _BARE_KEY.match(line) else None


def _progress(lines, err_line):
    _, err, _ = parse("\n".join(lines))
    return err is None or (err["line"] or 0) > err_line


def _fix_step(lines, err, deadline):
    n = len(lines)
    err_line = err["line"] or 0
    ln = min(max(err_line - 1, 0), n - 1)
    prot, ranges = _protected(lines)
    structural = [j for j in range(n) if not _skippable(lines[j]) and j not in prot]
    if not structural:
        return None
    before = [j for j in structural if j <= ln]
    after = [j for j in structural if j > ln]
    t0 = before[-1] if before else structural[0]
    targets = [t0]
    if len(before) > 1:
        targets.append(before[-2])
    if after:
        targets.append(after[0])

    # 1) content fixes first (they never change the structure), 2) then indentation
    for t in targets:
        for fn in (_fix_colon_space, _quote_value, _fix_alias, _fix_unclosed, _fix_missing_colon):
            new = fn(lines[t])
            if new and new != lines[t]:
                cand = list(lines)
                cand[t] = new
                if _progress(cand, err_line):
                    return cand
    for t in targets:
        for ind in _indent_candidates(lines, t, structural):
            if time.monotonic() > deadline:
                return None
            cand = _reindent(lines, t, ind, ranges)
            if _progress(cand, err_line):
                return cand
    return None


def solve(lines, deadline):
    """Return (lines, remaining_error)."""
    lines = list(lines)
    for _ in range(max(len(lines) + 5, 20)):
        _, err, _ = parse("\n".join(lines))
        if err is None:
            return lines, None
        if time.monotonic() > deadline:
            return lines, err
        step = _fix_step(lines, err, deadline)
        if step is None:
            return lines, err
        lines = step
    return lines, parse("\n".join(lines))[1]


# --------------------------------------------------------------------------
# kind detection + warnings
# --------------------------------------------------------------------------
def detect_kind(text):
    lines = text.split("\n")

    def has(pattern):
        rx = re.compile(pattern)
        return any(rx.match(l) for l in lines)

    if has(r"^apiVersion:") and has(r"^kind:"):
        return "kubernetes"
    if has(r"^esphome:"):
        return "esphome"
    if has(r"^jobs:") and has(r"^(on|'on'|\"on\"):"):
        return "actions"
    if has(r"^\s*services:\s*$") and has(r"^\s*(image|build)\s*:"):
        return "compose"
    if (has(r"^\s*-\s+[^:#]+:\s*$")
            and has(r"^\s*(icon|href|widget|ping|siteMonitor|showStats|statusStyle):")
            and not has(r"^\s*-\s+(abbr|icon|href|description)\s*:")):
        return "homepage"
    if has(r"^\s*-\s+(alias|id)\s*:") and has(r"^\s*(triggers?|actions?|sequence)\s*:"):
        return "homeassistant"
    if has(r"^homeassistant:"):
        return "homeassistant"
    score = 0
    tops = {m.group(1) for l in lines for m in [re.match(r"^([A-Za-z_]+):", l)] if m}
    score += len(tops & HA_TOP)
    score += sum(1 for k in HA_INNER if has(rf"^\s*(-\s+)?{k}\s*:"))
    if re.search(r"!(secret|include\w*|input|env_var)\b", text):
        score += 2
    return "homeassistant" if score >= 2 else "generic"


def _homepage_warnings(data):
    w = []
    if not isinstance(data, list):
        return ["Top level is geen lijst van groepen (Homepage verwacht '- Groep:')."]
    seen = set()
    for group in data:
        if not isinstance(group, dict) or len(group) != 1:
            w.append("Een groep heeft niet de vorm '- Groepsnaam:'.")
            continue
        (gname, services), = group.items()
        if not isinstance(services, list):
            w.append(f"Groep '{gname}' bevat geen lijst met services.")
            continue
        for svc in services:
            if not isinstance(svc, dict) or len(svc) != 1:
                w.append(f"In groep '{gname}' staat een service met een vreemde vorm.")
                continue
            (sname, body), = svc.items()
            if sname in seen:
                w.append(f"Dubbele servicenaam: '{sname}'.")
            seen.add(sname)
            if not isinstance(body, dict):
                w.append(f"Service '{sname}' heeft geen eigenschappen (icon, href, widget...).")
                continue
            widget = body.get("widget")
            if widget is not None and (not isinstance(widget, dict) or "type" not in widget):
                w.append(f"Widget van '{sname}' mist 'type:'.")
    return w


_PORT_RE = re.compile(r"^\s*-\s+([0-5]?\d):([0-5]?\d)\s*$")


def _compose_warnings(text, data):
    w = []
    for i, line in enumerate(text.split("\n"), 1):
        m = _PORT_RE.match(line)
        if m:
            w.append(f"Regel {i}: '{m[1]}:{m[2]}' wordt door YAML als getal gelezen. "
                     f"Zet het tussen aanhalingstekens: \"{m[1]}:{m[2]}\".")
    if isinstance(data, dict) and "version" in data:
        w.append("Tip: 'version:' is verouderd in Docker Compose v2 en mag weg.")
    return w


def _warnings(kind, text, docs, dups):
    w = [f"Dubbele sleutel '{k}' (regel {l}): de laatste waarde wint, veel apps geven hier een fout op."
         for k, l in dups[:10]]
    data = docs[0] if docs else None
    if kind == "homepage":
        w += _homepage_warnings(data)
    elif kind == "compose":
        w += _compose_warnings(text, data)
    structural = schema.lint(kind, text, data)
    return (structural + [x for x in w if x not in structural])[:15]


# --------------------------------------------------------------------------
# public API
# --------------------------------------------------------------------------
def _show(line):
    return line.replace("\t", "→   ").replace(" ", "·")


def _changes(before_text, after_text):
    before = before_text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    after = after_text.split("\n")
    changes, total = [], 0
    for i, (b, a) in enumerate(zip(before, after), start=1):
        if b != a:
            total += 1
            if len(changes) < MAX_CHANGES:
                changes.append({"line": i, "before": _show(b), "after": a})
    return changes, total


def _result(status, ok, fixed, error, warnings, changes, total, kind):
    return {"status": status, "ok": ok, "fixed": fixed, "error": error,
            "warnings": warnings, "changes": changes, "changes_total": total,
            "kind": kind, "kind_label": KIND_LABELS[kind]}


def _quote_ports(text):
    """`- 22:22` is read by YAML 1.1 as the number 1342: quote it."""
    lines, notes, section = text.split("\n"), [], None
    for i, line in enumerate(lines):
        m = re.match(r"^\s*([A-Za-z_]+):", line)
        if m:
            section = m[1]
        p = re.match(r"^(\s*-\s+)([0-5]?\d:[0-5]?\d)(\s*(?:#.*)?)$", line)
        if p and section == "ports":
            lines[i] = f'{p[1]}"{p[2]}"{p[3]}'
            notes.append(f"Regel {i + 1}: poort {p[2]} tussen aanhalingstekens gezet (anders leest YAML een getal).")
    return "\n".join(lines), notes


def _score(kind, text):
    """Lower is better; None = does not parse."""
    docs, err, dups = parse(text)
    if err:
        return None
    data = docs[0] if docs else None
    return len(schema.lint(kind, text, data)) + len(dups)


def repair(text, mode="auto"):
    """Return a result dict. Input that is valid and sensible is returned untouched."""
    mode = mode if mode in MODES else "auto"
    deadline = time.monotonic() + TIME_BUDGET
    base_lines = _clean_lines(text)
    base = "\n".join(base_lines)
    kind = "homepage" if mode == "homepage" else detect_kind(base)
    if mode == "generic" and kind == "homepage":
        kind = "generic"

    docs, err, dups = parse(text)
    untouched_ok = (err is None and light_clean(text) == text
                    and not schema.lint(kind, text, docs[0] if docs else None))
    if untouched_ok and not (kind == "compose" and _quote_ports(text)[1]):
        return _result("valid", True, text, None, _warnings(kind, text, docs, dups), [], 0, kind)

    candidates = [base]
    rebuilt = None
    if _score(kind, base) != 0:
        rebuilt = schema.rebuild(kind, base)
        if rebuilt:
            candidates.append("\n".join(_clean_lines(rebuilt)))
    solve_err = None
    if parse_error(base) is not None:
        solved_lines, solve_err = solve(base_lines, deadline)
        solved = "\n".join(solved_lines)
        candidates.append(solved)
        if solve_err is None:
            again = schema.rebuild(kind, solved) if _score(kind, solved) else None
            if again:
                candidates.append(again)
        if rebuilt and parse_error(rebuilt) is not None:  # first structure, then content
            lines2, e2 = solve(_clean_lines(rebuilt), deadline)
            if e2 is None:
                candidates.append("\n".join(lines2))
    else:
        solved = base

    scored = []
    for n, cand in enumerate(candidates):
        score = _score(kind, cand)
        if score is not None:
            moved = sum(a != b for a, b in zip(base.split("\n"), cand.split("\n")))
            structural = bool(rebuilt) and n == 1
            scored.append((score, not structural, moved, n, cand))

    if not scored:
        return _result("failed", False, solved, solve_err or err, [], [], 0, kind)

    score, *_, fixed = min(scored)
    notes = []
    if kind == "compose":
        fixed, notes = _quote_ports(fixed)
    d, _, du = parse(fixed)
    warns = notes + _warnings(kind, fixed, d, du)
    changes, total = _changes(text, fixed)
    status = "suspect" if schema.lint(kind, fixed, d[0] if d else None) else ("fixed" if total or fixed != text else "valid")
    return _result(status, status != "suspect", fixed, None, warns, changes, total, kind)
