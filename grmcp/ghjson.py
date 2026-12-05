# -*- coding: utf-8 -*-
"""wise.ghjson: a GhJSON 1.0 profile (https://github.com/architects-toolkit/ghjson-spec, CC0).

Plain GhJSON 1.0 fields only, plus two extension keys (allowed by the spec as `<plugin>.<topic>`):
  metadata.extensions["wisestack.family"]           the family spec the definition was compiled from
  componentState.extensions["wisestack.slider"]     typed slider: min, max, value, decimals, integer, basis, unit
  componentState.extensions["rir.tracking"]         Rhino.Inside.Revit element tracking, {"mode": "update"}

Rules taken from the GhJSON spec and from the failures of other tools:
  - Components are resolved by name (optionally "Category/Name"), never by a GUID the model invented.
    The only GUIDs written here are verified against real files (see VERIFIED).
  - No fuzzy matching anywhere. An unknown or ambiguous name is an error with candidates.
  - Connections name both ends by id and paramName.
"""
import json

# GUIDs checked against real .gh/.ghx files in McNeel, RiR and compas repos (audit, 3 Dec 2026).
VERIFIED = {
    "Number Slider": "57da07bd-ecab-415d-9d86-af36d7073abc",
    "Panel": "59e0b89a-e487-49f8-bab8-b5bab16be14c",
    "Python 3 Script": "c9b2d725-6f87-4b07-af90-bd9aefef68eb",   # Rhino 8 ScriptEditor component
}


class GhJsonError(ValueError):
    pass


def validate(doc):
    """Structural checks before anything touches a canvas. Returns a list of errors (empty = ok)."""
    errs = []
    if doc.get("schema") != "1.0":
        errs.append("schema must be '1.0'")
    comps = doc.get("components") or []
    if not comps:
        errs.append("components: empty")
    ids = {}
    for i, c in enumerate(comps):
        w = "components[%d]" % i
        if "id" not in c:
            errs.append(w + ": missing id")
            continue
        if c["id"] in ids:
            errs.append(w + ": duplicate id %s" % c["id"])
        ids[c["id"]] = c
        if not c.get("name"):
            errs.append(w + ": missing name")
        g = c.get("componentGuid")
        if g and VERIFIED.get(c.get("name")) not in (None, g):
            errs.append(w + ": componentGuid %s is not the verified GUID for %s" % (g, c["name"]))
        if g and c.get("name") not in VERIFIED:
            errs.append(w + ": don't write componentGuid for %s, resolve it by name" % c.get("name"))
        ext = (c.get("componentState") or {}).get("extensions") or {}
        s = ext.get("wisestack.slider")
        if s:
            if not (s["min"] <= s["value"] <= s["max"]):
                errs.append(w + ": slider value %s outside %s..%s" % (s["value"], s["min"], s["max"]))
        py = ext.get("gh.python")
        if py is not None:
            code = py.get("code", "")
            if not code.lstrip().startswith("#! python 3") and not code.lstrip().startswith("#! python3"):
                errs.append(w + ": a Rhino 8 Python 3 script must start with '#! python 3'")
            if "class Script_Instance" not in code:
                errs.append(w + ": script must define class Script_Instance with RunScript")
            if not c.get("outputSettings"):
                errs.append(w + ": a script component with no outputs crashes Rhino when inserted, give it at least one")
    for i, k in enumerate(doc.get("connections") or []):
        w = "connections[%d]" % i
        for end in ("from", "to"):
            e = k.get(end) or {}
            if e.get("id") not in ids:
                errs.append(w + ": %s.id %s is not a component id" % (end, e.get("id")))
            if not e.get("paramName") and e.get("paramIndex") is None:
                errs.append(w + ": %s needs paramName" % end)
    return errs


def slider(cid, nick, value, lo, hi, x, y, decimals=2, integer=False, basis=None, unit=None):
    return {
        "name": "Number Slider", "componentGuid": VERIFIED["Number Slider"], "id": cid, "nickName": nick,
        "pivot": "%d,%d" % (x, y),
        "componentState": {"extensions": {
            "gh.numberslider": {"value": "%s<%s~%s>" % (value, lo, hi), "rounding": "Round" if integer else "Float"},
            "wisestack.slider": {"min": lo, "max": hi, "value": value, "decimals": 0 if integer else decimals,
                                 "integer": bool(integer), "basis": basis, "unit": unit},
        }},
    }


def component(cid, name, x, y, nick=None, category=None):
    c = {"name": name, "id": cid, "pivot": "%d,%d" % (x, y)}
    if nick:
        c["nickName"] = nick
    if category:
        c["category"] = category      # disambiguation hint for the resolver, e.g. "Surface"
    return c


def python3(cid, nick, code, inputs, outputs, x, y):
    return {
        "name": "Python 3 Script", "componentGuid": VERIFIED["Python 3 Script"], "id": cid, "nickName": nick,
        "pivot": "%d,%d" % (x, y),
        "inputSettings": [{"parameterName": n, "access": "item"} for n in inputs],
        "outputSettings": [{"parameterName": n} for n in outputs],
        "componentState": {"extensions": {"gh.python": {"code": code}}},
    }


def wire(src, sparam, dst, dparam):
    return {"from": {"id": src, "paramName": sparam}, "to": {"id": dst, "paramName": dparam}}


def dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=False)
