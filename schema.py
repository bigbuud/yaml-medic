"""Structure knowledge for Compose / Home Assistant / Homepage.

Two jobs:
  * lint(kind, text, data) - find YAML that parses but has an impossible structure
  * rebuild(kind, text)    - recompute indentation from the *meaning* of the keys
                             (only indentation changes, never the content)
"""
import re


class M:
    """Mapping. keys: known key -> node. other: node for user-chosen keys."""
    def __init__(self, keys=None, other=None):
        self.keys, self.other = keys or {}, other


class L:
    """List of `item`."""
    def __init__(self, item):
        self.item = item


class U:
    """Either a list or a mapping."""
    def __init__(self, lst, mp):
        self.lst, self.mp = lst, mp


class _Any:
    """Free-form subtree."""


ANY, SCALAR = _Any(), "scalar"


def keys(names, node=ANY):
    return {n: node for n in names.split()}


# ------------------------------------------------------------------ compose
SCALARS = M(other=SCALAR)
STRLIST = U(L(SCALAR), SCALARS)
SERVICE = M({
    **keys("image container_name hostname domainname restart user working_dir network_mode "
           "pid ipc platform runtime privileged read_only tty stdin_open init shm_size "
           "stop_signal stop_grace_period mem_limit memswap_limit mem_reservation cpus "
           "cpu_shares cpuset pull_policy mac_address cgroup_parent userns_mode isolation "
           "scale pids_limit oom_score_adj oom_kill_disable uts cgroup attach", SCALAR),
    **keys("command entrypoint env_file tmpfs dns dns_search", U(L(ANY), SCALARS)),
    **keys("ports expose volumes devices cap_add cap_drop security_opt group_add links "
           "external_links device_cgroup_rules profiles volumes_from configs secrets", L(ANY)),
    **keys("environment labels extra_hosts sysctls annotations", STRLIST),
    "depends_on": U(L(SCALAR), M(other=M(keys("condition restart required", SCALAR)))),
    "networks": U(L(SCALAR), M(other=M(keys("aliases ipv4_address ipv6_address priority")))),
    "build": M(keys("context dockerfile args target cache_from labels network shm_size platforms")),
    "healthcheck": M({**keys("interval timeout retries start_period start_interval disable", SCALAR),
                      "test": U(L(SCALAR), SCALARS)}),
    "logging": M({"driver": SCALAR, "options": SCALARS}),
    "deploy": M({**keys("mode replicas endpoint_mode labels update_config rollback_config "
                        "restart_policy placement"),
                 "resources": M(keys("limits reservations", M(keys("cpus memory pids devices"))))}),
    "ulimits": M(other=ANY),
    **keys("extends develop blkio_config credential_spec gpus storage_opt post_start pre_stop"),
})
COMPOSE = M({
    "version": SCALAR, "name": SCALAR, "include": L(ANY),
    "services": M(other=SERVICE),
    "volumes": M(other=M(keys("driver driver_opts external name labels"))),
    "networks": M(other=M(keys("driver driver_opts external name labels ipam internal attachable enable_ipv6"))),
    "configs": M(other=M(keys("file external name content environment"))),
    "secrets": M(other=M(keys("file external name environment"))),
})

# ------------------------------------------------------------------ home assistant
TARGET = M(keys("entity_id device_id area_id floor_id label_id"))
TRIGGER = M(keys("trigger platform entity_id from to for at event event_type event_data offset "
                 "above below attribute value_template device_id domain type id hours minutes "
                 "seconds topic payload webhook_id zone enabled alias subtype"))
CONDITION = M(keys("condition entity_id state above below after before weekday value_template "
                   "attribute for zone conditions alias enabled device_id domain type id after_offset "
                   "before_offset"))
ACTION = M({
    **keys("service action service_template data_template delay wait_template wait_for_trigger "
           "timeout continue_on_timeout event event_data scene alias enabled continue_on_error "
           "response_variable stop error device_id domain type entity_id metadata set_conversation_response"),
    "data": M(other=ANY), "variables": M(other=ANY), "target": TARGET,
    "condition": ANY, "value_template": SCALAR, "state": SCALAR,
})
ACTIONS = L(ACTION)
ACTION.keys.update({
    "choose": L(M({"alias": SCALAR, "conditions": L(CONDITION), "sequence": ACTIONS})),
    "default": ACTIONS, "sequence": ACTIONS, "parallel": ACTIONS, "then": ACTIONS, "else": ACTIONS,
    "if": L(CONDITION),
    "repeat": M({"count": SCALAR, "while": L(CONDITION), "until": L(CONDITION),
                 "for_each": ANY, "sequence": ACTIONS}),
})
AUTOMATION = M({
    **keys("id alias description mode max max_exceeded initial_state trace use_blueprint variables "
           "trigger_variables"),
    "trigger": L(TRIGGER), "triggers": L(TRIGGER),
    "condition": L(CONDITION), "conditions": L(CONDITION),
    "action": ACTIONS, "actions": ACTIONS,
})
SCRIPT = M({**keys("alias description mode max max_exceeded icon fields variables"), "sequence": ACTIONS})
ENTITY = M(keys("platform name unique_id state sensors switches value_template friendly_name "
                "unit_of_measurement device_class state_class icon attributes availability "
                "command_on command_off command turn_on turn_off scan_interval host port "
                "entities entity_id source"))
HA = M({
    "automation": L(AUTOMATION),
    "script": M(other=SCRIPT),
    "scene": L(M(keys("id name entities icon"))),
    **keys("sensor binary_sensor switch light climate cover fan media_player notify camera", L(ENTITY)),
    **keys("homeassistant http mqtt logger recorder frontend history logbook default_config "
           "lovelace template input_boolean input_number input_select input_text input_datetime "
           "input_button group shell_command rest_command utility_meter counter timer zone "
           "person energy mobile_app cloud tts"),
}, other=ANY)

# ------------------------------------------------------------------ homepage
HP_SERVICE = M({
    **keys("icon href ping description server container siteMonitor statusStyle showStats target "
           "weight abbr namespace app podSelector proxmoxNode proxmoxVMID proxmoxType", SCALAR),
    "widget": M(other=ANY), "widgets": L(ANY),
})

# ------------------------------------------------------------------ lint
EXTRA_TOP = ("x-",)


def lint(kind, text, data):
    """Problems that indicate a broken structure (not style tips)."""
    w = []
    lines = text.split("\n")
    for i in range(len(lines) - 1):
        a, b = lines[i], lines[i + 1]
        ia, ib = len(a) - len(a.lstrip()), len(b) - len(b.lstrip())
        if (a.lstrip().startswith("- ") and b.lstrip().startswith("- ") and ib > ia
                and not re.search(r"(:|^\s*-(\s+-)*|[|>][+-]?)\s*(#.*)?$", a)):
            w.append(f"Regel {i + 2}: dit lijst-item is te ver ingesprongen en wordt aan de vorige regel geplakt.")
    if kind == "compose" and isinstance(data, dict):
        for k, v in data.items():
            if k not in COMPOSE.keys and not str(k).startswith(EXTRA_TOP):
                w.append(f"'{k}' hoort niet op het hoogste niveau van een compose-bestand.")
        services = data.get("services")
        if services is None and "services" in data:
            w.append("'services:' is leeg.")
        for name, svc in (services or {}).items() if isinstance(services, dict) else []:
            if not isinstance(svc, dict):
                w.append(f"Service '{name}' is leeg of heeft een vreemde vorm.")
                continue
            if not {"image", "build", "extends"} & set(svc):
                w.append(f"Service '{name}' heeft geen 'image' of 'build'.")
            for k in svc:
                if k not in SERVICE.keys and not str(k).startswith("x-"):
                    w.append(f"Service '{name}': onbekende sleutel '{k}'.")
    elif kind == "homeassistant":
        docs = data if isinstance(data, dict) else {}
        for k in ("trigger", "triggers", "action", "actions", "entity_id", "target", "platform", "data"):
            if k in docs:
                w.append(f"'{k}' staat op het hoogste niveau; het hoort ergens onder.")
        autos = docs.get("automation", data if isinstance(data, list) else None)
        for a in autos if isinstance(autos, list) else []:
            if isinstance(a, dict) and "alias" in a and not (
                    {"trigger", "triggers", "use_blueprint"} & set(a)):
                w.append(f"Automation '{a['alias']}' heeft geen trigger.")

        def walk(node):
            if isinstance(node, dict):
                for k in ("target", "choose", "sequence", "default"):
                    if k in node and node[k] is None:
                        w.append(f"'{k}:' is leeg.")
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(data)
    elif kind == "homepage" and isinstance(data, list):
        for group in data:
            if isinstance(group, dict):
                for name, val in group.items():
                    if not isinstance(val, list):
                        w.append(f"Groep '{name}' bevat geen lijst met services.")
                        continue
                    for svc in val:
                        if not isinstance(svc, dict):
                            continue
                        for sname, body in svc.items():
                            if body is None:
                                w.append(f"Service of groep '{sname}' in '{name}' is leeg.")
                            elif isinstance(body, dict):
                                stray = [str(k) for k in body if k not in HP_SERVICE.keys]
                                if stray:
                                    w.append(f"Service '{sname}' heeft onbekende sleutel(s): {', '.join(stray)}.")
    return w


# ------------------------------------------------------------------ rebuild
LINE = re.compile(
    r"^(?P<ind> *)(?P<dash>-(?: +|$))?"
    r"(?:(?P<key>\"[^\"]*\"|'[^']*'|<<|[^\s#'\"\[\]{}&*!|>-][^#]*?|-[^ #][^#]*?) *:(?= |$))?"
    r" *(?P<val>.*)$"
)
_BLOCK = re.compile(r"^([!&]\S+ +)*[|>][+-]?\d?[+-]?( +#.*)?$")


def _open_brackets(s):
    s = re.sub(r"\"(\\.|[^\"])*\"|'[^']*'", "", s).split(" #")[0]
    return s.count("[") + s.count("{") - s.count("]") - s.count("}")


def _tokens(text):
    lines = text.split("\n")
    toks, pre, i = [], [], 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        if not s or s.startswith("#"):
            pre.append(raw)
            i += 1
            continue
        if s in ("---", "..."):
            return None  # multi-document: leave to the line solver
        m = LINE.match(raw)
        val = m["val"].strip()
        if val.startswith("#"):
            val = ""
        if not m["dash"] and m["key"] is None:
            return None  # continuation line we do not understand
        t = {"ind": len(m["ind"]), "dash": bool(m["dash"]), "key": (m["key"] or "").strip("\"'") or None,
             "val": val, "text": s, "pre": pre, "tail": []}
        pre = []
        i += 1
        if _BLOCK.match(val):
            while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > t["ind"]):
                t["tail"].append(lines[i])
                i += 1
        else:
            depth = _open_brackets(val)
            while depth > 0 and i < len(lines):
                t["tail"].append(lines[i])
                depth += _open_brackets(lines[i])
                i += 1
        toks.append(t)
    return toks, pre


class _C:
    """An open container in the output."""
    def __init__(self, node, col, orig, owner=None):
        self.node, self.col, self.orig, self.owner = node, col, orig, owner
        self.type = None  # "map" | "list"
        self.seen = set()


def _list_of(node):
    if isinstance(node, L):
        return node.item
    if isinstance(node, U):
        return node.lst.item
    return ANY if node is ANY else None


def _map_of(node):
    if isinstance(node, M):
        return node
    if isinstance(node, U):
        return node.mp
    return M(other=ANY) if node is ANY else None


def _child(node, key, val):
    """(accept level, child node). 2 = known key, 1 = free key, 0 = no."""
    mp = _map_of(node)
    if mp is None:
        return 0, ANY
    if key in mp.keys:
        return 2, mp.keys[key]
    if key == "<<" or (node is COMPOSE and key.startswith("x-")):
        return 2, ANY
    other = mp.other
    if other is None:
        return 0, ANY
    if other is SCALAR and (not val or ("=" in key)):
        return 0, ANY
    if isinstance(other, M) and val and val[0] not in "&*{":
        return 0, ANY
    return 1, other


def _fits(child, nxt):
    if nxt is None:
        return True
    if nxt["dash"]:
        return _list_of(child) is not None
    return _map_of(child) is not None


def rebuild(kind, text):
    """Return re-indented text, or None when this kind / input is not supported."""
    root = {"compose": COMPOSE, "homeassistant": HA, "homepage": "homepage"}.get(kind)
    if root is None:
        return None
    parsed = _tokens(text)
    if not parsed or not parsed[0]:
        return None
    toks, trailing = parsed
    if root == "homepage":
        return _rebuild_homepage(toks, trailing)
    if root is HA and toks[0]["dash"]:
        root = L(AUTOMATION)  # automations.yaml
    stack = [_C(root, 0, toks[0]["ind"])]
    out = []

    def emit(t, col):
        out.extend(t["pre"])
        out.append(" " * col + t["text"])
        delta = col - t["ind"]
        for line in t["tail"]:
            if not line.strip():
                out.append(line)
            elif delta >= 0:
                out.append(" " * delta + line)
            else:
                out.append(line[min(-delta, len(line) - len(line.lstrip())):])

    def add_key(t, nxt, depth):
        """Put a key into stack[depth] and open its child container if it has none."""
        c = stack[depth]
        del stack[depth + 1:]
        c.type = "map"
        c.seen.add(t["key"])
        _, child = _child(c.node, t["key"], t["val"])
        if not t["val"] or re.fullmatch(r"&\S+", t["val"]):
            stack.append(_C(child, c.col + 2, None, t))

    for n, t in enumerate(toks):
        nxt = toks[n + 1] if n + 1 < len(toks) else None
        if t["dash"]:
            # keys that follow inside this list item help to pick the right list
            item = [t] if t["key"] else []
            for u in toks[n + 1:]:
                if u["dash"]:
                    break
                item.append(u)
            item_keys = [u["key"] for u in item]
            opens_triggers = any(u["key"] in ("trigger", "triggers") and not u["val"] for u in item)
            best = None
            for d in range(len(stack) - 1, -1, -1):
                c = stack[d]
                item = _list_of(c.node)
                if item is None or c.type == "map" or (c.node is ANY and c.owner is None):
                    continue
                score = 0
                if t["key"]:
                    known = _map_of(item)
                    if known:
                        score += 2 if t["key"] in known.keys else 0
                        if opens_triggers and "triggers" in known.keys:
                            score += 10
                        if "sequence" in item_keys and "sequence" in known.keys:
                            score += 3
                if c.type is None and d == len(stack) - 1:
                    score += 5  # "key:" directly above asks for a list
                if c.orig is not None and c.orig == t["ind"] and c.orig > stack[0].orig:
                    score += 3
                if best is None or score > best[0]:
                    best = (score, d)
            if best is None:
                return None
            d = best[1]
            c = stack[d]
            del stack[d + 1:]
            if c.type is None:
                c.type, c.orig = "list", t["ind"]
            emit(t, c.col)
            item = _list_of(c.node)
            if t["key"]:
                if _map_of(item) is None:
                    return None
                ic = _C(item, c.col + 2, None)
                stack.append(ic)
                add_key(t, nxt, len(stack) - 1)
            elif not t["val"]:
                stack.append(_C(item, c.col + 2, None))
            continue

        key, found = t["key"], []
        for d in range(len(stack) - 1, -1, -1):
            c = stack[d]
            if c.type == "list":
                continue
            level, child = _child(c.node, key, t["val"])
            if not level:
                continue
            fits = bool(t["val"]) or _fits(child, nxt)
            score = level * 10 + (4 if fits else 0)
            if c.type is None and d == len(stack) - 1:
                score += 15 if level == 2 or c.owner else 0  # fill the block just opened
            if c.orig is not None and c.orig == t["ind"] and c.orig > stack[0].orig:
                score += 3
            # "default:" belongs to the choose, "else:" / "then:" to the if
            if {"default": "choose", "else": "if", "then": "if"}.get(key) in c.seen:
                score += 8
            # peek one level deeper: top-level networks vs. service networks
            if nxt and not nxt["val"] and n + 2 < len(toks):
                mp = _map_of(child)
                sub = _map_of(mp.other) if mp and mp.other else None
                if sub and toks[n + 2]["key"] in sub.keys:
                    score += 4
            found.append((score, d))
        if found:
            d = max(found)[1]
        else:  # unknown key: keep it in the innermost mapping
            maps = [i for i, c in enumerate(stack) if c.type != "list" and _map_of(c.node)]
            if not maps:
                return None
            d = maps[-1]
        c = stack[d]
        if c.type is None:
            c.orig = t["ind"]
        emit(t, c.col)
        add_key(t, nxt, d)

    return "\n".join(out + trailing)


def _rebuild_homepage(toks, trailing):
    out = []
    block = None  # output column of the open widget/list block
    group_orig = toks[0]["ind"]
    for n, t in enumerate(toks):
        nxt = toks[n + 1] if n + 1 < len(toks) else None
        if t["dash"] and t["key"] and not t["val"]:
            is_group = nxt is not None and nxt["dash"]
            if block is not None and t["ind"] > group_orig and nxt and not nxt["dash"] \
                    and nxt["key"] not in HP_SERVICE.keys:
                col = block  # entry of a list inside a widget
            else:
                col, block = (0 if is_group else 4), None
        elif t["dash"]:
            col = block if block is not None else 12
        elif t["key"] in HP_SERVICE.keys:
            col = 8
            block = 10 if t["key"] in ("widget", "widgets") else None
        else:
            prev = toks[n - 1] if n else None
            if block is None:
                col = 8
            else:
                col = block + (2 if prev and prev["dash"] else 0)
        out.extend(t["pre"])
        out.append(" " * col + t["text"])
        delta = col - t["ind"]
        out.extend((" " * delta + x if delta >= 0 else x[min(-delta, len(x) - len(x.lstrip())):])
                   if x.strip() else x for x in t["tail"])
    return "\n".join(out + trailing)
