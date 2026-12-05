# -*- coding: utf-8 -*-
"""Family specs: the rules before the geometry.

A family spec is JSON. Every parameter says how it is known:
  measured  from a named source (paper, drawing, survey)
  inferred  derived from measured facts or read off images (say how)
  assumed   a choice, with a range, that a person must accept at the rules gate
  unknown   not known yet: blocks the rules gate until a person decides

Knobs may vary in variants, inside their band. Invariants never change: they are the design language.
"""
import json

BASES = ("measured", "inferred", "assumed", "unknown")
ROLES = ("knob", "invariant")


class SpecError(ValueError):
    pass


def load(path):
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    return spec


def check(spec):
    """Return {'ok', 'errors', 'warnings', 'open', 'gate'}. 'gate' is 'pass' only when nothing is open."""
    errors, warnings, open_items = [], [], []
    params = spec.get("parameters")
    if not isinstance(params, dict) or not params:
        errors.append("parameters: missing or empty")
        params = {}
    for name, p in params.items():
        where = "parameters." + name
        for key in ("value", "basis", "role"):
            if key not in p:
                errors.append(where + ": missing " + key)
        b = p.get("basis")
        if b not in BASES:
            errors.append(where + ": basis must be one of " + ", ".join(BASES))
        if p.get("role") not in ROLES:
            errors.append(where + ": role must be knob or invariant")
        if b in ("measured", "inferred") and not p.get("source"):
            errors.append(where + ": " + str(b) + " needs a source")
        if b == "unknown":
            open_items.append(where + ": unknown, a person must decide")
        if b == "assumed" and not p.get("approved"):
            open_items.append(where + ": assumed " + repr(p.get("value")) + ", needs approval")
        v = p.get("value")
        if isinstance(v, (int, float)):
            rng = p.get("range")
            band = p.get("band")
            if rng and not (rng[0] <= v <= rng[1]):
                errors.append(where + ": value %s outside range %s" % (v, rng))
            if p.get("role") == "knob":
                if not band:
                    errors.append(where + ": a knob needs a band [min, max] for variants")
                elif not (band[0] <= v <= band[1]):
                    errors.append(where + ": value %s outside its band %s" % (v, band))
                if band and rng and (band[0] < rng[0] or band[1] > rng[1]):
                    errors.append(where + ": band %s goes outside range %s" % (band, rng))
    for a in spec.get("asserts", []):
        if "metric" not in a or ("equals" not in a and "approx" not in a and "between" not in a):
            errors.append("asserts: each needs metric and equals, approx or between: " + json.dumps(a))
    if not spec.get("invariants_note"):
        warnings.append("invariants_note: say in words what makes this family recognisable")
    gate = "pass" if not errors and not open_items else ("blocked" if open_items and not errors else "fail")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "open": open_items, "gate": gate}


def values(spec, overrides=None):
    """Plain {name: value} for the geometry, with overrides applied. Overrides may only touch knobs."""
    out = dict((k, p["value"]) for k, p in spec["parameters"].items())
    for k, v in (overrides or {}).items():
        p = spec["parameters"].get(k)
        if p is None:
            raise SpecError("unknown parameter " + k)
        if p["role"] != "knob":
            raise SpecError(k + " is an invariant of this family and cannot vary")
        band = p.get("band")
        if band and not (band[0] - 1e-9 <= v <= band[1] + 1e-9):
            raise SpecError("%s=%s is outside its band %s" % (k, v, band))
        out[k] = v
    return out


def knobs(spec):
    return [k for k, p in spec["parameters"].items() if p["role"] == "knob"]


def evaluate_asserts(spec, measured):
    """Compare measured metrics (from Rhino) with the spec's asserts. Returns a list of results."""
    res = []
    for a in spec.get("asserts", []):
        m = a["metric"]
        got = measured.get(m)
        r = {"metric": m, "got": got}
        if got is None:
            r.update(status="INCONCLUSIVE", why="not measured")
        elif "equals" in a:
            r.update(expected=a["equals"], status="PASS" if got == a["equals"] else "FAIL")
        elif "approx" in a:
            tol = a.get("rel_tol", 0.01)
            exp = a["approx"]
            ok = abs(got - exp) <= tol * max(abs(exp), 1e-9)
            r.update(expected=exp, rel_tol=tol, status="PASS" if ok else "FAIL")
        else:
            lo, hi = a["between"]
            r.update(expected=[lo, hi], status="PASS" if lo <= got <= hi else "FAIL")
        if a.get("note"):
            r["note"] = a["note"]
        res.append(r)
    return res
