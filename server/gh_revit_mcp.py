#!/usr/bin/env python3
"""grasshopper-revit-mcp: MCP server (stdio, standard library only).

Two kinds of tools:
  family_*  pure Python, no Rhino needed: check a family spec, compile it to a Grasshopper definition
            (wise.ghjson), sample and score variants that stay in the family.
  gh_*      Grasshopper inside Rhino 8, through the listener (127.0.0.1:9656, token shared with WiseRhino).

    python gh_revit_mcp.py            run as an MCP server (your AI app starts it)
    python gh_revit_mcp.py --check    test the connection to Rhino and exit
"""
import json
import os
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from grmcp import compile as C          # noqa: E402
from grmcp import family as F           # noqa: E402
from grmcp import ghjson as G           # noqa: E402
from grmcp import variants as V         # noqa: E402
from grmcp import exchange as X         # noqa: E402
from grmcp import plan as P             # noqa: E402

VERSION = "0.5.0"
HOST = "127.0.0.1"
PORT = int(os.environ.get("GH_REVIT_MCP_PORT", "9656"))
TOKEN_FILE = os.path.join(os.path.expanduser("~"), ".wise-rhino", "token")
PROTOCOL = "2025-06-18"


def _obj(props=None, required=None):
    s = {"type": "object", "properties": props or {}}
    if required:
        s["required"] = required
    return s


S, N, I, B, O = ({"type": "string"}, {"type": "number"}, {"type": "integer"}, {"type": "boolean"}, {"type": "object"})

TOOLS = [
    # --- families (offline)
    ("family_check", "Check a family spec (JSON): every parameter has a basis (measured, inferred, assumed, unknown), sources for measured and inferred values, bands for knobs. Returns the rules gate: pass, blocked (a person must decide the open items) or fail.",
     _obj({"path": S}, ["path"])),
    ("family_metrics", "Pure-Python numbers for a family with optional knob overrides: floor count, top level, top rotation, areas, top scale. These are the oracle the Grasshopper result must match.",
     _obj({"path": S, "overrides": O}, ["path"])),
    ("family_compile", "Compile a family spec into a Grasshopper definition (wise.ghjson, a GhJSON 1.0 profile) and save it. The graph is built by fixed code from the spec, not wired by hand. Overrides may only change knobs, inside their bands.",
     _obj({"path": S, "out": S, "overrides": O}, ["path", "out"])),
    ("family_variants", "Sample variants inside the family's bands (seeded Latin hypercube) and score each for novelty and silhouette similarity to the original. Returns the in-family set, the Pareto front and a shortlist for a person to pick from.",
     _obj({"path": S, "n": I, "seed": I, "pick": I, "min_similarity": N, "min_novelty": N}, ["path"])),
    ("family_revit_exchange", "Write a Revit exchange file (wise.revit-exchange) for a family: levels, exact floor outlines (arcs and lines) and triangulated massing, from the same geometry the Grasshopper script runs. Revit builds it with revit/revit_build.py in Dynamo, with no Rhino in Revit. Overrides may only change knobs, inside their bands.",
     _obj({"path": S, "out": S, "name": S, "stage": S, "prefix": S, "origin": {"type": "array", "items": N}, "overrides": O},
          ["path", "out", "name", "stage", "prefix"])),
    # --- floor plans to Revit (offline; Revit builds them with revit/revit_plan.py in Dynamo)
    ("plan_check", "Check a floor plan spec (wise.revit-plan JSON) before Revit sees it: known levels and wall types, unique ids, closed floor loops, doors and openings on real walls, ramps no steeper than 25%. Returns the problems and the element counts.",
     _obj({"path": S}, ["path"])),
    ("plan_drawing", "Draw one level of a plan spec as a PNG (walls cut at 1.2 m, glazing, columns, stairs, room names) so a person can check it before the Revit build.",
     _obj({"path": S, "level": S, "out": S, "px_per_m": N}, ["path", "level", "out"])),
    ("plan_example", "Write the worked example plan: Le Corbusier's Villa Savoye (pilotis on a 4.75 m grid, 4-flight ramp, 2 spiral stairs, strip windows, roof solarium, 9 cameras). Every assumed value is labelled in the spec's notes.",
     _obj({"out": S}, ["out"])),
    ("ghjson_validate", "Validate a wise.ghjson definition before it touches a canvas: ids, names, verified GUIDs only, script components start with '#! python 3' and have outputs, every wire names both ends.",
     _obj({"path": S}, ["path"])),
    # --- grasshopper (Rhino)
    ("gh_status", "Is the listener up, is Grasshopper loaded, which definition is open. Call first.", _obj()),
    ("gh_find_component", "Exact lookup of a Grasshopper component by name, nickname or 'Category/Name'. No fuzzy matching: zero hits means use another name; several hits means add a category.",
     _obj({"query": S, "category": S, "limit": I}, ["query"])),
    ("gh_describe_component", "Inputs and outputs (names, nicknames, types, access) of a component. Read it before wiring.",
     _obj({"name": S, "category": S, "guid": S}, ["name"])),
    ("gh_new_document", "Open a new empty Grasshopper definition (the user's open definitions are left alone).", _obj({"name": S})),
    ("gh_apply", "Build a wise.ghjson definition on the canvas atomically: every component and wire is resolved first, nothing is added if anything fails, all errors are reported, one undo step, one solve. Returns refs (definition id -> instance GUID).",
     _obj({"path": S, "solve": B, "timeout": N}, ["path"])),
    ("gh_solve", "Recompute the definition and return runtime errors and warnings per object.", _obj({"timeout": N})),
    ("gh_messages", "Runtime errors and warnings of every object, without solving.", _obj()),
    ("gh_outputs", "Data on one output: tree shape (paths, items), item types, a short preview. Use it to check counts after every change.",
     _obj({"guid": S, "port": S, "preview": I}, ["guid", "port"])),
    ("gh_set_slider", "Set a number slider by nickname and solve. Returns the value before, so you can put it back.",
     _obj({"nickname": S, "value": N, "solve": B}, ["nickname", "value"])),
    ("gh_measure_plates", "Measure floor plates on an output inside Rhino: closed and planar count, top level, rotation of the corners from base to top, base and top area, top scale.",
     _obj({"guid": S, "port": S}, ["guid"])),
    ("gh_bake", "Bake one output to a WISE layer, tagged with stage and role. Earlier objects with the same stage and role are replaced, so a rerun never duplicates. Only bake after a solve with no errors.",
     _obj({"guid": S, "port": S, "layer": S, "stage": S, "role": S, "offset": {"type": "array", "items": N}}, ["guid", "port", "layer", "stage"])),
    ("gh_save_copy", "Save the definition as a new .gh or .ghx file written by Grasshopper itself. Refuses to overwrite unless overwrite is true.",
     _obj({"path": S, "overwrite": B}, ["path"])),
    ("gh_capture_canvas", "PNG of the visible Grasshopper canvas (for the gate, not every step).", _obj({"path": S}, ["path"])),
    ("gh_capture_view", "PNG of a Rhino viewport, optionally zoomed to WISE layers.",
     _obj({"path": S, "view": S, "width": I, "height": I, "zoom_layers": {"type": "array", "items": S}}, ["path"])),
    ("gh_result", "Fetch the result of a job that was still running when its call returned. A timeout is not a failure: never resend a job that changes the model.",
     _obj({"id": S}, ["id"])),
]

GH_OPS = {"gh_status": "status", "gh_find_component": "find", "gh_describe_component": "describe",
          "gh_new_document": "new_document", "gh_apply": "apply", "gh_solve": "solve", "gh_messages": "messages",
          "gh_outputs": "outputs", "gh_set_slider": "set_slider", "gh_measure_plates": "measure_plates",
          "gh_bake": "bake", "gh_save_copy": "save_copy", "gh_capture_canvas": "capture_canvas",
          "gh_capture_view": "capture_view"}


class RhinoError(Exception):
    pass


def _token():
    try:
        with open(TOKEN_FILE) as f:
            return f.read().strip()
    except OSError:
        raise RhinoError("No token at %s. In Rhino 8: _-RunPythonScript <repo>\\rhino\\start_listener.py" % TOKEN_FILE)


def call_rhino(method, path, body=None, timeout=60.0):
    data = json.dumps(body or {}).encode("utf-8") if method == "POST" else None
    req = urllib.request.Request("http://%s:%d%s" % (HOST, PORT, path), data=data, method=method)
    req.add_header("X-Token", _token())
    req.add_header("Content-Type", "application/json")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout + 10) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RhinoError("listener error %d: %s" % (e.code, e.read().decode("utf-8", "replace")[:500]))
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise RhinoError("Can't reach Rhino on %s:%d (%s). Start the listener in Rhino 8: _-RunPythonScript <repo>\\rhino\\start_listener.py"
                         % (HOST, PORT, getattr(e, "reason", e)))


def _vals(spec, overrides=None):
    """Family values with overrides, ready for the geometry module."""
    return F.values(spec, overrides)


def run_tool(name, a):
    if name == "family_check":
        spec = F.load(a["path"])
        res = F.check(spec)
        try:
            res["band_edges"] = V.edge_check(spec)
        except F.SpecError as e:
            res["band_edges"] = [{"error": str(e)}]
        if res["band_edges"]:
            res["ok"] = False
            res["gate"] = "fail"
            res["errors"].append("knob bands include values that don't build: see band_edges")
        return res
    if name == "family_metrics":
        spec = F.load(a["path"])
        return V.geometry(spec).metrics(_vals(spec, a.get("overrides")))
    if name == "family_compile":
        spec = F.load(a["path"])
        vals = _vals(spec, a.get("overrides"))
        doc = C.definition(spec, {k: vals[k] for k in (a.get("overrides") or {})})
        with open(a["out"], "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2)
        return {"saved": a["out"], "components": len(doc["components"]), "connections": len(doc["connections"]),
                "outputs": doc["metadata"]["extensions"]["wisestack.family"]["outputs"], "oracle": V.geometry(spec).metrics(vals)}
    if name == "family_variants":
        spec = F.load(a["path"])
        kw = {k: a[k] for k in ("min_similarity", "min_novelty") if k in a}
        return V.shortlist(spec, a.get("n", 12), a.get("seed", 1), a.get("pick", 3), **kw)
    if name == "family_revit_exchange":
        return X.write(a["path"], a["out"], a["name"], a["stage"], a["prefix"], tuple(a.get("origin") or (0.0, 0.0, 0.0)),
                       a.get("overrides"))
    if name == "plan_check":
        with open(a["path"], encoding="utf-8") as f:
            spec = json.load(f)
        probs = P.validate(spec)
        return {"ok": not probs, "problems": probs, "counts": P.summary(spec)}
    if name == "plan_drawing":
        with open(a["path"], encoding="utf-8") as f:
            spec = json.load(f)
        P.plan_png(spec, a["level"], a["out"], px_per_m=a.get("px_per_m", 40), title=a["level"])
        return {"saved": a["out"]}
    if name == "plan_example":
        spec = P.villa_savoye()
        P.write(spec, a["out"])
        return {"saved": a["out"], "counts": P.summary(spec), "problems": P.validate(spec)}
    if name == "ghjson_validate":
        with open(a["path"], encoding="utf-8") as f:
            errs = G.validate(json.load(f))
        return {"ok": not errs, "errors": errs}
    if name == "gh_result":
        return call_rhino("GET", "/result/" + str(a["id"]))
    if name in GH_OPS:
        args = dict(a)
        timeout = float(args.pop("timeout", 120))
        return call_rhino("POST", "/gh", {"op": GH_OPS[name], "args": args, "timeout": timeout}, timeout)
    raise RhinoError("Unknown tool: " + name)


def handle(msg):
    mid = msg.get("id")
    method = msg.get("method", "")
    if mid is None:
        return None
    if method == "initialize":
        asked = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": asked, "capabilities": {"tools": {}},
            "serverInfo": {"name": "grasshopper-revit-mcp", "version": VERSION},
            "instructions": ("Rules first: family_check before building. Build with family_compile then gh_apply, "
                             "never by wiring components one at a time. Only a solve with zero errors, expected counts "
                             "and passing asserts counts as done. A timeout is not a failure: use gh_result."),
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [
            {"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS]}}
    if method == "tools/call":
        p = msg.get("params") or {}
        try:
            res = run_tool(p.get("name", ""), p.get("arguments") or {})
            failed = isinstance(res, dict) and res.get("ok") is False
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(res, indent=1, default=str)}], "isError": failed}}
        except Exception as e:  # report every failure to the agent, never crash the server
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": "%s: %s" % (type(e).__name__, e)}], "isError": True}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found: " + method}}


def serve(stdin=sys.stdin, stdout=sys.stdout):
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            out = handle(msg)
        if out is not None:
            stdout.write(json.dumps(out) + "\n")
            stdout.flush()


if __name__ == "__main__":
    if "--check" in sys.argv:
        try:
            print("CONNECTED: " + json.dumps(call_rhino("POST", "/ping", {}, 10).get("info"), indent=1))
            sys.exit(0)
        except RhinoError as e:
            print("NOT CONNECTED: " + str(e))
            sys.exit(1)
    if "--version" in sys.argv:
        print(VERSION)
        sys.exit(0)
    serve()
