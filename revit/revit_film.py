# -*- coding: utf-8 -*-
"""Film frames of the towers in Revit, straight from the model (no screen recording, no Rhino).

Two shots, written as numbered PNGs that ffmpeg turns into video:
  grow   the camera holds while a section box rises from the ground to the top, so the towers build floor by floor
  orbit  a slow camera arc around all three, section box off

It makes (or reuses) one 3D view called "WISE film": isometric, shaded with edges, levels, grids and the section
box outline hidden, fixed 4:5 crop. It changes only that view, never the model, and never saves.

From Dynamo: revit/wise_revit_film_local.dyn. quality "test" writes 3 frames per shot to check the framing first.
"""
import math
import os
import time
import traceback

import clr
clr.AddReference("RevitAPI")
from System.Collections.Generic import List  # noqa: E402
import Autodesk.Revit.DB as DB  # noqa: E402

FT = 0.3048
VIEW_NAME = "WISE film"

# composition, metres: the three towers sit along -y (Shanghai 0, Gherkin -300, Torso -550)
TARGET = (0.0, -275.0, 380.0)          # high enough to leave the top third of the frame for captions
CROP_W, CROP_H = 800.0, 1000.0         # 4:5
HIDE = ("OST_Levels", "OST_Grids", "OST_SectionBox", "OST_Cameras", "OST_Elev", "OST_Sections", "OST_CLines")


def _xyz(x, y, z):
    return DB.XYZ(x / FT, y / FT, z / FT)


def _host():
    """Dynamo keeps a transaction open; close it so we can commit view changes frame by frame."""
    try:
        clr.AddReference("RevitServices")
        from RevitServices.Persistence import DocumentManager
        from RevitServices.Transactions import TransactionManager
        TransactionManager.Instance.ForceCloseTransaction()
        return DocumentManager.Instance.CurrentDBDocument
    except Exception:
        return None


def film_view(doc):
    v = next((x for x in DB.FilteredElementCollector(doc).OfClass(DB.View3D) if not x.IsTemplate and x.Name == VIEW_NAME), None)
    t = DB.Transaction(doc, "wise film view")
    t.Start()
    if v is None:
        vft = next(x for x in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType)
                   if x.ViewFamily == DB.ViewFamily.ThreeDimensional)
        v = DB.View3D.CreateIsometric(doc, vft.Id)
        v.Name = VIEW_NAME
    v.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
    v.DetailLevel = DB.ViewDetailLevel.Fine
    for name in ("OST_Mass", "OST_GenericModel", "OST_Floors"):
        try:
            v.SetCategoryHidden(DB.ElementId(getattr(DB.BuiltInCategory, name)), False)
        except Exception:
            pass
    for name in HIDE:
        try:
            cid = DB.ElementId(getattr(DB.BuiltInCategory, name))
            if v.CanCategoryBeHidden(cid):
                v.SetCategoryHidden(cid, True)
        except Exception:
            pass
    try:
        v.SetBackground(DB.ViewDisplayBackground.CreateGradient(DB.Color(236, 239, 243), DB.Color(214, 219, 226), DB.Color(198, 200, 204)))
    except Exception:
        pass
    t.Commit()
    return v


def _orient(az_deg, el_deg, dist=2000.0, target=TARGET):
    a, e = math.radians(az_deg), math.radians(el_deg)
    fwd = (-math.cos(e) * math.cos(a), -math.cos(e) * math.sin(a), -math.sin(e))
    up = (-math.sin(e) * math.cos(a), -math.sin(e) * math.sin(a), math.cos(e))
    eye = tuple(target[k] - fwd[k] * dist for k in range(3))
    return eye, up, fwd


def set_camera(v, az, el, dist=2000.0, target=TARGET, crop_w=CROP_W):
    crop_h = crop_w * 1.25
    eye, up, fwd = _orient(az, el, dist, target)
    v.SetOrientation(DB.ViewOrientation3D(_xyz(*eye), DB.XYZ(*up), DB.XYZ(*fwd)))
    right = (fwd[1] * up[2] - fwd[2] * up[1], fwd[2] * up[0] - fwd[0] * up[2], fwd[0] * up[1] - fwd[1] * up[0])
    tr = DB.Transform.Identity
    tr.Origin = _xyz(*eye)
    tr.BasisX = DB.XYZ(*right)
    tr.BasisY = DB.XYZ(*up)
    tr.BasisZ = DB.XYZ(-fwd[0], -fwd[1], -fwd[2])
    bb = DB.BoundingBoxXYZ()
    bb.Transform = tr
    bb.Min = DB.XYZ(-crop_w / 2 / FT, -crop_h / 2 / FT, -(2 * dist) / FT)
    bb.Max = DB.XYZ(crop_w / 2 / FT, crop_h / 2 / FT, 0.0)
    v.CropBoxActive = True
    v.CropBoxVisible = False
    v.CropBox = bb


def set_section(v, top_m):
    if top_m is None:
        v.IsSectionBoxActive = False
        return
    bb = DB.BoundingBoxXYZ()
    bb.Min = _xyz(-1500.0, -2000.0, -5.0)
    bb.Max = _xyz(1500.0, 1500.0, max(0.5, top_m))
    v.SetSectionBox(bb)
    v.IsSectionBoxActive = True


def export(doc, v, path_no_ext, px):
    folder = os.path.dirname(path_no_ext)
    before = set(os.listdir(folder))
    o = DB.ImageExportOptions()
    o.ZoomType = DB.ZoomFitType.FitToPage
    o.PixelSize = px
    o.FitDirection = DB.FitDirectionType.Vertical
    o.FilePath = path_no_ext
    o.HLRandWFViewsFileType = DB.ImageFileType.PNG
    o.ShadowViewsFileType = DB.ImageFileType.PNG
    o.ImageResolution = DB.ImageResolution.DPI_150
    o.ExportRange = DB.ExportRange.SetOfViews
    o.SetViewsAndSheets(List[DB.ElementId]([v.Id]))
    doc.ExportImage(o)
    new = [f for f in os.listdir(folder) if f not in before and f.lower().endswith(".png")]
    if not new:
        raise IOError("Revit wrote no image for " + path_no_ext)
    src = os.path.join(folder, new[0])
    dst = path_no_ext + ".png"
    if os.path.exists(dst):
        os.remove(dst)
    os.rename(src, dst)
    return dst


def _ease(t):
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, t)))


TORSO, GHERKIN, SHANGHAI = (0.0, -550.0, 126.0), (0.0, -300.0, 120.0), (0.0, 0.0, 368.0)

SHOTS = {
    # name: (frames, function(i, n) -> (azimuth, elevation, section top or None, target, crop width in metres))
    "grow": (96, lambda i, n: (22.0 + 6.0 * i / (n - 1), 14.0, 2.0 + 600.0 * _ease(i / (n - 1.0)), TARGET, CROP_W)),
    "orbit": (96, lambda i, n: (-35.0 + 75.0 * _ease(i / (n - 1.0)), 12.0 + 6.0 * _ease(i / (n - 1.0)), None, TARGET, CROP_W)),
    "torso": (72, lambda i, n: (-60.0 + 70.0 * _ease(i / (n - 1.0)), 10.0, None, TORSO, 220.0)),
    "gherkin": (72, lambda i, n: (-40.0 + 70.0 * _ease(i / (n - 1.0)), 10.0, None, GHERKIN, 210.0)),
    "shanghai": (72, lambda i, n: (120.0 + 70.0 * _ease(i / (n - 1.0)), 8.0, None, SHANGHAI, 640.0)),
}


FIELDS = ("Level", "Type", "Default Thickness", "Area", "Structural", "Comments")


def floor_schedule(doc, folder):
    """A native Revit schedule of every floor this tool wrote, exported as text: the data, not a picture of it."""
    name = "WISE floor schedule"
    t = DB.Transaction(doc, "wise floor schedule")
    t.Start()
    old = [v for v in DB.FilteredElementCollector(doc).OfClass(DB.ViewSchedule) if v.Name == name]
    for v in old:
        doc.Delete(v.Id)
    sch = DB.ViewSchedule.CreateSchedule(doc, DB.ElementId(DB.BuiltInCategory.OST_Floors))
    sch.Name = name
    d = sch.Definition
    added = []
    fields = {sf.GetName(doc): sf for sf in d.GetSchedulableFields()}
    ids = {}
    for f in FIELDS:
        if f in fields:
            ids[f] = d.AddField(fields[f]).FieldId
            added.append(f)
    if "Comments" in ids:
        d.AddFilter(DB.ScheduleFilter(ids["Comments"], DB.ScheduleFilterType.BeginsWith, "wise:"))
    t.Commit()
    if not os.path.isdir(folder):
        os.makedirs(folder)
    o = DB.ViewScheduleExportOptions()
    sch.Export(folder, "floor_schedule.txt", o)
    return {"fields": added, "file": os.path.join(folder, "floor_schedule.txt")}


def run(out_root, shots="grow,orbit", quality="test", px=1350, doc=None):
    t0 = time.time()
    rep = {"out": out_root, "quality": quality, "shots": {}}
    try:
        doc = doc or _host()
        v = film_view(doc)
        rep["view"] = v.Name
        for name in [s.strip() for s in shots.split(",") if s.strip()]:
            if name == "schedule":
                rep["schedule"] = floor_schedule(doc, os.path.join(out_root, "schedule"))
                continue
            n, fn = SHOTS[name]
            if quality == "test":
                idx = [0, n // 2, n - 1]
            else:
                idx = list(range(n))
            folder = os.path.join(out_root, name)
            if not os.path.isdir(folder):
                os.makedirs(folder)
            done = []
            for i in idx:
                az, el, top, target, crop = fn(i, n)
                t = DB.Transaction(doc, "wise film frame")
                t.Start()
                set_camera(v, az, el, 2000.0, target, crop)
                set_section(v, top)
                t.Commit()
                done.append(os.path.basename(export(doc, v, os.path.join(folder, "f_%04d" % i), px)))
            rep["shots"][name] = {"frames": len(done), "first": done[0], "last": done[-1], "t": round(time.time() - t0, 1)}
        t = DB.Transaction(doc, "wise film reset")
        t.Start()
        set_section(v, None)
        t.Commit()
        rep["verdict"] = "PASS"
    except Exception:
        rep["verdict"] = "FAIL"
        rep["error"] = traceback.format_exc()
    rep["seconds"] = round(time.time() - t0, 1)
    try:
        import json
        with open(os.path.join(out_root, "film_report.json"), "w") as f:
            json.dump(rep, f, indent=1)
    except Exception:
        pass
    return rep
