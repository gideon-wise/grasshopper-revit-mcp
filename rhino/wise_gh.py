#! python3
# -*- coding: utf-8 -*-
"""grasshopper-revit-mcp, Rhino side: a thin Grasshopper adapter. Runs inside Rhino 8 (CPython 3) on the UI thread.

Every function here is called on Rhino's UI thread (by the listener's job queue or by a script run with
_-RunPythonScript). Changing Grasshopper from any other thread hard-crashes Rhino (LAMCP changelog).

Ported ideas (all MIT, see NOTICE.md):
  - validate everything before changing anything, one atomic apply, rollback on failure (Hyperceps gh_batch)
  - strict component lookup: exact name, nickname or Category/Name, error on ties, no substring fallback
    (Cordyceps TypeNameRule; McNeel RhinoAI proxy ranking; the opposite of rhinomcp/GHPT fuzzy matching)
  - Python 3 script component built from a GH_IO XML fragment, no reflection (LAMCP add_python_component)
  - bake through the output data, tagged, replacing the previous bake of the same stage (WiseStack rebuild-don't-patch)
Kept free of f-strings so the helpers read the same in IronPython 2.7 where possible.
"""
import base64
import json
import math
import os
import time
import uuid

import Rhino
import System
import scriptcontext as sc
import Grasshopper as gh
import GH_IO.Serialization as ghser

SCRIPT_PY3 = "c9b2d725-6f87-4b07-af90-bd9aefef68eb"
SCRIPT_PARAM = "08908df5-fa14-4982-9ab2-1aa0927566aa"
TYPEHINT_OBJECT = "1c282eeb-dd16-439f-94e4-7d92b542fe8b"


class GhError(Exception):
    pass


# ---------------------------------------------------------------- editor and documents

def editor(show=True):
    """Load the Grasshopper editor if needed. Returns the active GH document or None."""
    ghp = Rhino.RhinoApp.GetPlugInObject("Grasshopper")
    if ghp is None:
        raise GhError("Grasshopper is not available (Rhino in Safe Mode does not load it)")
    if not ghp.IsEditorLoaded():
        ghp.LoadEditor()
    if show:
        ghp.ShowEditor()
    canvas = gh.Instances.ActiveCanvas
    return canvas.Document if canvas is not None else None


def new_document(name="wise"):
    editor(True)
    doc = gh.Kernel.GH_Document()
    gh.Instances.DocumentServer.AddDocument(doc)
    canvas = gh.Instances.ActiveCanvas
    if canvas is not None:
        canvas.Document = doc
    doc.Enabled = True
    return doc


def active_document():
    canvas = gh.Instances.ActiveCanvas
    doc = canvas.Document if canvas is not None else None
    if doc is None:
        raise GhError("no Grasshopper document is open")
    return doc


def save_copy(doc, path, overwrite=False):
    """Save the definition to a new file. Never over an existing file unless asked."""
    if os.path.exists(path) and not overwrite:
        raise GhError("exists, not overwriting: " + path)
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    io = gh.Kernel.GH_DocumentIO(doc)
    ok = io.SaveQuiet(path)
    return {"saved": bool(ok), "path": path}


# ---------------------------------------------------------------- component lookup

def _proxies():
    return list(gh.Instances.ComponentServer.ObjectProxies)


def find_components(query, category=None, include_obsolete=False, limit=20):
    """Exact (case-insensitive) matches on name, nickname or 'Category/Name'. No substring matching."""
    q = query.strip().lower()
    cat = (category or "").strip().lower()
    if "/" in q and not cat:
        cat, q = [s.strip() for s in q.split("/", 1)]
    hits = []
    for p in _proxies():
        d = p.Desc
        if not include_obsolete and p.Obsolete:
            continue
        if str(p.Exposure) == "hidden":
            continue
        if q in (d.Name.lower(), d.NickName.lower()) and (not cat or d.Category.lower() == cat):
            lib, core = _library(p)
            hits.append({"name": d.Name, "nickname": d.NickName, "category": d.Category,
                         "subcategory": d.SubCategory, "guid": str(p.Guid),
                         "library": lib, "core": core, "exposure": str(p.Exposure)})
    # built-in Grasshopper components first when a plug-in duplicates a name
    hits.sort(key=lambda h: (not h["core"], h["category"], h["name"]))
    return hits[:limit]


def _library(proxy):
    """(library name, is a core Grasshopper library). Unknown counts as not core."""
    try:
        lib = gh.Instances.ComponentServer.FindAssemblyByObject(proxy.Guid)
        if lib is None:
            return "?", False
        return lib.Name, bool(getattr(lib, "IsCoreLibrary", False))
    except Exception:
        return "?", False


def resolve(name, category=None, guid=None):
    """One component GUID for a name, or GhError with the candidates."""
    if guid:
        return System.Guid(guid)
    hits = find_components(name, category)
    if not hits:
        raise GhError("no component named '%s'%s" % (name, " in " + category if category else ""))
    builtin = [h for h in hits if h["core"]]
    pool = builtin or hits
    # an exact Name beats a matching NickName ("Extrude" vs "Extrude Linear", whose nickname is also Extrude)
    by_name = [h for h in pool if h["name"].lower() == name.strip().split("/")[-1].strip().lower()]
    if by_name:
        pool = by_name
    if len(pool) > 1:
        raise GhError("'%s' is ambiguous: %s. Add a category." % (
            name, "; ".join("%s/%s (%s)" % (h["category"], h["name"], h["library"]) for h in pool)))
    return System.Guid(pool[0]["guid"])


def describe(name, category=None, guid=None):
    obj = gh.Instances.ComponentServer.EmitObject(resolve(name, category, guid))
    if obj is None:
        raise GhError("could not create " + name)
    out = {"name": obj.Name, "nickname": obj.NickName, "category": obj.Category,
           "guid": str(obj.ComponentGuid), "inputs": [], "outputs": []}
    if hasattr(obj, "Params"):
        for p in obj.Params.Input:
            out["inputs"].append({"name": p.Name, "nickname": p.NickName, "type": p.TypeName,
                                  "access": str(p.Access), "optional": bool(p.Optional)})
        for p in obj.Params.Output:
            out["outputs"].append({"name": p.Name, "nickname": p.NickName, "type": p.TypeName,
                                   "access": str(p.Access)})
    else:
        out["kind"] = "parameter"
    return out


# ---------------------------------------------------------------- building objects

def _xml_escape(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _script_xml(code, name, inputs, outputs, x, y):
    """GH_IO fragment for a Rhino 8 Python 3 script component. Adapted from LAMCP (MIT, Gramazio Kohler Research)."""
    name_e = _xml_escape(name)
    code_b64 = base64.b64encode(code.encode("utf-8")).decode("ascii")
    bx, by = x - 52, y - 22
    ins, outs = [], []
    for i, raw in enumerate(inputs):
        pn = _xml_escape(raw)
        yy = by + 2 + i * 20
        ins.append(
            '<chunk name="InputParam" index="%d"><items count="10">'
            '<item name="AllowTreeAccess" type_name="gh_bool" type_code="1">true</item>'
            '<item name="Description" type_name="gh_string" type_code="10">%s</item>'
            '<item name="InstanceGuid" type_name="gh_guid" type_code="9">%s</item>'
            '<item name="Name" type_name="gh_string" type_code="10">%s</item>'
            '<item name="NickName" type_name="gh_string" type_code="10">%s</item>'
            '<item name="Optional" type_name="gh_bool" type_code="1">true</item>'
            '<item name="ScriptParamAccess" type_name="gh_int32" type_code="3">0</item>'
            '<item name="ScriptParameterVersion" type_name="gh_int32" type_code="3">2</item>'
            '<item name="ShowTypeHints" type_name="gh_bool" type_code="1">true</item>'
            '<item name="SourceCount" type_name="gh_int32" type_code="3">0</item></items>'
            '<chunks count="1"><chunk name="Attributes"><items count="2">'
            '<item name="Bounds" type_name="gh_drawing_rectanglef" type_code="35"><X>%d</X><Y>%d</Y><W>35</W><H>20</H></item>'
            '<item name="Pivot" type_name="gh_drawing_pointf" type_code="31"><X>%d</X><Y>%d</Y></item>'
            '</items></chunk></chunks></chunk>'
            % (i, pn, uuid.uuid4(), pn, pn, bx + 2, yy, bx + 20, yy + 10))
    for i, raw in enumerate(outputs):
        pn = _xml_escape(raw)
        yy = by + 2 + i * 20
        outs.append(
            '<chunk name="OutputParam" index="%d"><items count="11">'
            '<item name="AllowTreeAccess" type_name="gh_bool" type_code="1">false</item>'
            '<item name="Description" type_name="gh_string" type_code="10">%s</item>'
            '<item name="InstanceGuid" type_name="gh_guid" type_code="9">%s</item>'
            '<item name="Name" type_name="gh_string" type_code="10">%s</item>'
            '<item name="NickName" type_name="gh_string" type_code="10">%s</item>'
            '<item name="Optional" type_name="gh_bool" type_code="1">false</item>'
            '<item name="ScriptParamAccess" type_name="gh_int32" type_code="3">0</item>'
            '<item name="ScriptParameterVersion" type_name="gh_int32" type_code="3">2</item>'
            '<item name="ShowTypeHints" type_name="gh_bool" type_code="1">true</item>'
            '<item name="SourceCount" type_name="gh_int32" type_code="3">0</item>'
            '<item name="TypeHintID" type_name="gh_guid" type_code="9">%s</item></items>'
            '<chunks count="2"><chunk name="Attributes"><items count="2">'
            '<item name="Bounds" type_name="gh_drawing_rectanglef" type_code="35"><X>%d</X><Y>%d</Y><W>35</W><H>20</H></item>'
            '<item name="Pivot" type_name="gh_drawing_pointf" type_code="31"><X>%d</X><Y>%d</Y></item></items></chunk>'
            '<chunk name="ConverterData"><items count="2">'
            '<item name="AssemblyName" type_name="gh_string" type_code="10">System.Private.CoreLib</item>'
            '<item name="TypeName" type_name="gh_string" type_code="10">System.Object</item>'
            '</items></chunk></chunks></chunk>'
            % (i, pn, uuid.uuid4(), pn, pn, TYPEHINT_OBJECT, bx + 70, yy, bx + 87, yy + 10))
    pd = ['<item name="InputCount" type_name="gh_int32" type_code="3">%d</item>' % len(inputs)]
    pd += ['<item name="InputId" index="%d" type_name="gh_guid" type_code="9">%s</item>' % (i, SCRIPT_PARAM) for i in range(len(inputs))]
    pd.append('<item name="OutputCount" type_name="gh_int32" type_code="3">%d</item>' % len(outputs))
    pd += ['<item name="OutputId" index="%d" type_name="gh_guid" type_code="9">%s</item>' % (i, SCRIPT_PARAM) for i in range(len(outputs))]
    return (
        '<Fragment name="ScriptComp"><items count="11">'
        '<item name="Description" type_name="gh_string" type_code="10">%(n)s</item>'
        '<item name="GraftStandardOutputLines" type_name="gh_bool" type_code="1">true</item>'
        '<item name="InstanceGuid" type_name="gh_guid" type_code="9">%(g)s</item>'
        '<item name="MarshGuids" type_name="gh_bool" type_code="1">true</item>'
        '<item name="Name" type_name="gh_string" type_code="10">%(n)s</item>'
        '<item name="NickName" type_name="gh_string" type_code="10">%(n)s</item>'
        '<item name="ScriptComponentVersion" type_name="gh_int32" type_code="3">3</item>'
        '<item name="UsingLibraryInputParam" type_name="gh_bool" type_code="1">false</item>'
        '<item name="UsingScriptInputParam" type_name="gh_bool" type_code="1">false</item>'
        '<item name="UsingScriptOutputParam" type_name="gh_bool" type_code="1">false</item>'
        '<item name="UsingStandardOutputParam" type_name="gh_bool" type_code="1">false</item>'
        '</items><chunks count="3">'
        '<chunk name="Attributes"><items count="2">'
        '<item name="Bounds" type_name="gh_drawing_rectanglef" type_code="35"><X>%(bx)d</X><Y>%(by)d</Y><W>104</W><H>44</H></item>'
        '<item name="Pivot" type_name="gh_drawing_pointf" type_code="31"><X>%(x)d</X><Y>%(y)d</Y></item></items></chunk>'
        '<chunk name="ParameterData"><items count="%(pdn)d">%(pd)s</items><chunks count="%(npc)d">%(pc)s</chunks></chunk>'
        '<chunk name="Script"><items count="5">'
        '<item name="MarshGuids" type_name="gh_bool" type_code="1">true</item>'
        '<item name="MarshInputs" type_name="gh_bool" type_code="1">false</item>'
        '<item name="MarshOutputs" type_name="gh_bool" type_code="1">true</item>'
        '<item name="Text" type_name="gh_string" type_code="10">%(code)s</item>'
        '<item name="Title" type_name="gh_string" type_code="10">%(n)s</item></items>'
        '<chunks count="1"><chunk name="LanguageSpec"><items count="2">'
        '<item name="Taxon" type_name="gh_string" type_code="10">*.*.python</item>'
        '<item name="Version" type_name="gh_string" type_code="10">3.*</item>'
        '</items></chunk></chunks></chunk></chunks></Fragment>'
    ) % {"n": name_e, "g": uuid.uuid4(), "bx": bx, "by": by, "x": x, "y": y, "pdn": len(pd), "pd": "".join(pd),
         "npc": len(inputs) + len(outputs), "pc": "".join(ins) + "".join(outs), "code": code_b64}


def _pivot(c):
    pv = c.get("pivot", "0,0")
    if isinstance(pv, str):
        x, y = [float(v) for v in pv.split(",")]
    elif isinstance(pv, dict):
        x, y = float(pv["x"]), float(pv["y"])
    else:
        x, y = float(pv[0]), float(pv[1])
    return x, y


def _make(c):
    """Create one object from a wise.ghjson component, not yet added to a document."""
    ext = (c.get("componentState") or {}).get("extensions") or {}
    x, y = _pivot(c)
    if "gh.python" in ext:
        ins = [s["parameterName"] for s in c.get("inputSettings", [])]
        outs = [s["parameterName"] for s in c.get("outputSettings", [])]
        if not outs:
            raise GhError("a script component with no outputs crashes Rhino, refusing")
        chunk = ghser.GH_LooseChunk("ScriptComp")
        chunk.Deserialize_Xml(_script_xml(ext["gh.python"]["code"], c.get("nickName") or "Script", ins, outs, int(x), int(y)))
        obj = gh.Instances.ComponentServer.EmitObject(System.Guid(SCRIPT_PY3))
        if obj is None:
            raise GhError("the Rhino 8 Python 3 script component is not available")
        if not obj.Read(chunk):
            raise GhError("could not read the script component fragment")
        return obj
    obj = gh.Instances.ComponentServer.EmitObject(resolve(c["name"], c.get("category"), c.get("componentGuid")))
    if obj is None:
        raise GhError("could not create " + c["name"])
    obj.CreateAttributes()
    obj.Attributes.Pivot = System.Drawing.PointF(x, y)
    if c.get("nickName"):
        obj.NickName = c["nickName"]
    s = ext.get("wisestack.slider")
    if s is not None:
        _set_slider(obj, s["value"], s["min"], s["max"], s.get("decimals", 2), s.get("integer", False))
    return obj


def _set_slider(obj, value, lo=None, hi=None, decimals=None, integer=None):
    sl = obj.Slider
    if integer is not None:
        sl.Type = gh.GUI.Base.GH_SliderAccuracy.Integer if integer else gh.GUI.Base.GH_SliderAccuracy.Float
    if decimals is not None and not integer:
        sl.DecimalPlaces = int(decimals)
    if lo is not None:
        sl.Minimum = System.Decimal(float(lo))
    if hi is not None:
        sl.Maximum = System.Decimal(float(hi))
    obj.SetSliderValue(System.Decimal(float(value)))


def _param(obj, name, side):
    """The input or output parameter called name. A slider or panel is its own parameter."""
    if not hasattr(obj, "Params"):
        return obj
    plist = obj.Params.Input if side == "in" else obj.Params.Output
    want = name.lower()
    hits = [p for p in plist if p.Name.lower() == want or p.NickName.lower() == want]
    if len(hits) == 1:
        return hits[0]
    names = ", ".join("%s (%s)" % (p.Name, p.NickName) for p in plist)
    if not hits:
        raise GhError("%s has no %s called '%s'. It has: %s" % (obj.NickName, "input" if side == "in" else "output", name, names))
    raise GhError("%s has several %s called '%s'" % (obj.NickName, side, name))


def apply(defn, doc=None, solve=True):
    """Build a wise.ghjson definition on the canvas, atomically.

    Phase 1 creates every object and resolves every wire without touching the document.
    Phase 2 adds them all, wires, records one undo step, then solves once.
    Any error in phase 1 leaves the document untouched; every error is reported, not just the first.
    """
    doc = doc or active_document()
    errors, objs = [], {}
    for c in defn["components"]:
        try:
            objs[c["id"]] = _make(c)
        except Exception as e:
            errors.append("components[id=%s, %s]: %s" % (c.get("id"), c.get("name"), e))
    links = []
    for i, k in enumerate(defn.get("connections", [])):
        f, t = k["from"], k["to"]
        if f["id"] not in objs or t["id"] not in objs:
            continue
        try:
            links.append((_param(objs[f["id"]], f.get("paramName", ""), "out"),
                          _param(objs[t["id"]], t.get("paramName", ""), "in")))
        except Exception as e:
            errors.append("connections[%d]: %s" % (i, e))
    if errors:
        return {"ok": False, "applied": False, "errors": errors}
    doc.Enabled = False
    added = []
    try:
        for cid, o in objs.items():
            doc.AddObject(o, False)
            added.append(o)
        for src, dst in links:
            dst.AddSource(src)
        try:
            lst = System.Collections.Generic.List[gh.Kernel.IGH_DocumentObject]()
            for o in added:
                lst.Add(o)
            rec = doc.UndoUtil.CreateAddObjectEvent("grasshopper-revit-mcp apply", lst)
            doc.UndoServer.PushUndoRecord(rec)
            undo = True
        except Exception:
            undo = False
    except Exception as e:
        for o in added:
            try:
                doc.RemoveObject(o, False)
            except Exception:
                pass
        doc.Enabled = True
        return {"ok": False, "applied": False, "errors": ["rolled back: %s" % e]}
    doc.Enabled = True
    refs = dict((str(cid), str(o.InstanceGuid)) for cid, o in objs.items())
    out = {"ok": True, "applied": True, "objects": len(added), "wires": len(links), "undo_record": undo, "refs": refs}
    if solve:
        out["solve"] = solve_doc(doc)
    return out


# ---------------------------------------------------------------- solving and reading back

def solve_doc(doc=None):
    doc = doc or active_document()
    t0 = time.time()
    doc.NewSolution(True)
    return {"seconds": round(time.time() - t0, 3), "messages": messages(doc)}


def messages(doc=None):
    doc = doc or active_document()
    E = gh.Kernel.GH_RuntimeMessageLevel
    out = {"errors": [], "warnings": []}
    for o in doc.Objects:
        if not hasattr(o, "RuntimeMessageLevel"):
            continue
        for lvl, key in ((E.Error, "errors"), (E.Warning, "warnings")):
            for m in o.RuntimeMessages(lvl):
                out[key].append({"object": o.NickName, "guid": str(o.InstanceGuid), "message": m})
    return out


def find_object(doc, guid):
    o = doc.FindObject(System.Guid(guid), True)
    if o is None:
        raise GhError("no object " + guid)
    return o


def output_items(doc, guid, port):
    o = find_object(doc, guid)
    p = _param(o, port, "out")
    items = []
    for goo in p.VolatileData.AllData(True):
        if goo is None:
            items.append(None)
            continue
        v = goo.ScriptVariable()
        items.append(v)
    return items, {"paths": p.VolatileData.PathCount, "items": p.VolatileData.DataCount}


def set_slider_by_nick(doc, nick, value):
    hits = [o for o in doc.Objects if o.NickName == nick and hasattr(o, "Slider")]
    if len(hits) != 1:
        raise GhError("expected one slider called %s, found %d" % (nick, len(hits)))
    before = System.Convert.ToDouble(hits[0].Slider.Value)
    _set_slider(hits[0], value)
    hits[0].ExpireSolution(False)
    return before


# ---------------------------------------------------------------- baking into Rhino

def layer_index(path, color=None):
    """Find or create a nested layer 'A::B::C'. Returns its index."""
    parts = path.split("::")
    parent = System.Guid.Empty
    idx = -1
    for i, name in enumerate(parts):
        full = "::".join(parts[:i + 1])
        idx = sc.doc.Layers.FindByFullPath(full, -1)
        if idx < 0:
            lay = Rhino.DocObjects.Layer()
            lay.Name = name
            if parent != System.Guid.Empty:
                lay.ParentLayerId = parent
            if color is not None and i == len(parts) - 1:
                lay.Color = color
            idx = sc.doc.Layers.Add(lay)
            if idx < 0:
                raise GhError("could not create layer " + full)
        parent = sc.doc.Layers[idx].Id
    return idx


def clear_tag(stage, role=None):
    n = 0
    for o in list(sc.doc.Objects):
        if o.Attributes.GetUserString("wise.stage") == stage and (role is None or o.Attributes.GetUserString("wise.role") == role):
            sc.doc.Objects.Delete(o, True)
            n += 1
    return n


def bake(items, layer, stage, role, basis="generated", offset=None, color=None):
    """Add geometry to Rhino on a WISE layer, tagged. Earlier objects with the same stage and role are replaced."""
    removed = clear_tag(stage, role)
    li = layer_index(layer, color)
    xf = Rhino.Geometry.Transform.Translation(offset[0], offset[1], offset[2]) if offset else None
    ids = []
    for g in items:
        if g is None or not isinstance(g, Rhino.Geometry.GeometryBase):
            continue
        g = g.Duplicate()
        if xf is not None:
            g.Transform(xf)
        a = Rhino.DocObjects.ObjectAttributes()
        a.LayerIndex = li
        a.SetUserString("wise.stage", stage)
        a.SetUserString("wise.role", role)
        a.SetUserString("wise.basis", basis)
        gid = sc.doc.Objects.Add(g, a)
        if gid != System.Guid.Empty:
            ids.append(str(gid))
    return {"baked": len(ids), "replaced": removed, "layer": layer}


def hide_gh_preview():
    """Turn off Grasshopper's own viewport preview so captures show only baked objects."""
    n = 0
    try:
        for d in gh.Instances.DocumentServer:
            d.PreviewMode = gh.Kernel.GH_PreviewMode.Disabled
            n += 1
    except Exception:
        pass
    sc.doc.Views.Redraw()
    return n


def capture_view(path, view_name="Perspective", width=1600, height=1000, zoom_layers=None, hide_preview=True):
    if hide_preview:
        hide_gh_preview()
    views = [v for v in sc.doc.Views]
    view = next((v for v in views if v.ActiveViewport.Name == view_name), None) or sc.doc.Views.ActiveView
    if zoom_layers:
        bb = Rhino.Geometry.BoundingBox.Empty
        for o in sc.doc.Objects:
            ln = sc.doc.Layers[o.Attributes.LayerIndex].FullPath
            if any(ln.startswith(z) for z in zoom_layers):
                bb.Union(o.Geometry.GetBoundingBox(True))
        if bb.IsValid:
            view.ActiveViewport.ZoomBoundingBox(bb)
    cap = Rhino.Display.ViewCapture()
    cap.Width, cap.Height = int(width), int(height)
    cap.DrawGrid = cap.DrawAxes = False
    bmp = cap.CaptureToBitmap(view)
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    bmp.Save(path, System.Drawing.Imaging.ImageFormat.Png)
    return {"path": path, "view": view.ActiveViewport.Name}


def capture_canvas(path):
    """PNG of the visible Grasshopper canvas. Best effort: only what is on screen (Grasshopper_MCP_Starter notes)."""
    canvas = gh.Instances.ActiveCanvas
    if canvas is None:
        raise GhError("no canvas")
    for fit in ("ZoomExtents", "Zoom_Extents"):
        try:
            getattr(canvas.Document, fit)()
            break
        except Exception:
            pass
    try:
        canvas.Refresh()
    except Exception:
        pass
    bmp = System.Drawing.Bitmap(int(canvas.Width), int(canvas.Height))
    canvas.DrawToBitmap(bmp, System.Drawing.Rectangle(0, 0, int(canvas.Width), int(canvas.Height)))
    bmp.Save(path, System.Drawing.Imaging.ImageFormat.Png)
    return {"path": path, "size": [int(canvas.Width), int(canvas.Height)]}


# ---------------------------------------------------------------- measuring a tower result

def measure_plates(curves, mode="max", period=120.0):
    """Floor count, closure, levels, areas, radii and rotation of the plates actually in Grasshopper.

    Rotation is tracked on a feature that repeats every `period` degrees: the farthest point from the
    centroid (mode "max", e.g. the corners of a rounded triangle) or the nearest one (mode "min", e.g. the
    apex of a lightwell notch). It is unwrapped floor by floor, so it is measured, not read from a slider.
    """
    ok = [c for c in curves if c is not None and c.IsClosed and c.IsPlanar()]
    areas, feats, radii = [], [], []
    for c in ok:
        amp = Rhino.Geometry.AreaMassProperties.Compute(c)
        areas.append(amp.Area if amp else 0.0)
        cen = amp.Centroid if amp else Rhino.Geometry.Point3d.Origin
        best, best_d, far = None, None, 0.0
        for i in range(720):
            pt = c.PointAt(c.Domain.ParameterAt(i / 720.0))
            d = (pt.X - cen.X) ** 2 + (pt.Y - cen.Y) ** 2
            far = max(far, d)
            if best_d is None or (d > best_d if mode == "max" else d < best_d):
                best, best_d = pt, d
        radii.append(math.sqrt(far))
        feats.append(math.degrees(math.atan2(best.Y - cen.Y, best.X - cen.X)))
    rot = None
    if len(feats) >= 2:
        acc = 0.0
        half = period / 2.0
        for a, b in zip(feats[:-1], feats[1:]):
            acc += (b - a + half) % period - half
        rot = acc
    wi = max(range(len(radii)), key=lambda i: radii[i]) if radii else None
    return {
        "floor_count": len(ok),
        "plates_closed_planar": len(ok),
        "top_level_z": ok[-1].PointAtStart.Z if ok else None,
        "top_rotation_deg": rot,
        "base_area": areas[0] if areas else None,
        "top_area": areas[-1] if areas else None,
        "top_scale": math.sqrt(areas[-1] / areas[0]) if areas and areas[0] > 0 else None,
        "widest_diameter": 2 * radii[wi] if radii else None,
        "widest_level": wi,
        "areas": areas,
    }
