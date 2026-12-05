#! python3
# -*- coding: utf-8 -*-
"""Grasshopper operations the listener exposes. Each returns JSON-able data. Runs on Rhino's UI thread."""
import json
import os

import wise_gh as W


def _summary(items):
    kinds = {}
    for g in items:
        k = type(g).__name__ if g is not None else "None"
        kinds[k] = kinds.get(k, 0) + 1
    return kinds


def _load(args):
    if "definition" in args:
        d = args["definition"]
        return json.loads(d) if isinstance(d, str) else d
    with open(args["path"], encoding="utf-8") as f:
        return json.load(f)


def dispatch(op, a):
    if op == "status":
        doc = None
        try:
            doc = W.active_document()
        except W.GhError:
            pass
        return {"editor": True, "document": None if doc is None else {
            "name": doc.DisplayName, "path": doc.FilePath, "objects": doc.ObjectCount, "enabled": doc.Enabled}}
    if op == "find":
        return W.find_components(a["query"], a.get("category"), a.get("include_obsolete", False), a.get("limit", 20))
    if op == "describe":
        return W.describe(a["name"], a.get("category"), a.get("guid"))
    if op == "new_document":
        d = W.new_document(a.get("name", "wise"))
        return {"name": d.DisplayName}
    if op == "apply":
        return W.apply(_load(a), None, a.get("solve", True))
    if op == "solve":
        return W.solve_doc()
    if op == "messages":
        return W.messages()
    if op == "outputs":
        doc = W.active_document()
        items, shape = W.output_items(doc, a["guid"], a["port"])
        return {"shape": shape, "kinds": _summary(items),
                "preview": [str(i) for i in items[: int(a.get("preview", 5))]]}
    if op == "set_slider":
        doc = W.active_document()
        before = W.set_slider_by_nick(doc, a["nickname"], a["value"])
        out = {"before": before, "after": a["value"]}
        if a.get("solve", True):
            out["solve"] = W.solve_doc(doc)
        return out
    if op == "measure_plates":
        doc = W.active_document()
        items, _ = W.output_items(doc, a["guid"], a.get("port", "plates"))
        m = W.measure_plates(items)
        m.pop("areas", None)
        return m
    if op == "bake":
        doc = W.active_document()
        items, _ = W.output_items(doc, a["guid"], a["port"])
        return W.bake(items, a["layer"], a["stage"], a.get("role", a["port"]), a.get("basis", "generated"), a.get("offset"))
    if op == "save_copy":
        return W.save_copy(W.active_document(), a["path"], a.get("overwrite", False))
    if op == "capture_canvas":
        return W.capture_canvas(a["path"])
    if op == "capture_view":
        return W.capture_view(a["path"], a.get("view", "Perspective"), a.get("width", 1600), a.get("height", 1000), a.get("zoom_layers"))
    raise W.GhError("unknown op " + op)
