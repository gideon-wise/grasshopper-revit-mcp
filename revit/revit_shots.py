# -*- coding: utf-8 -*-
"""Export every 'WISE ..' camera view (and plan views if asked) as PNG, to check a build by eye. Changes no elements.

Module = revit_shots, Arguments = {"out": "examples/villa_savoye/shots", "px": 1200, "prefix": "WISE "}
"""
import os
import time

import clr
clr.AddReference("RevitAPI")
from System.Collections.Generic import List  # noqa: E402
import Autodesk.Revit.DB as DB  # noqa: E402


def _doc():
    clr.AddReference("RevitServices")
    from RevitServices.Persistence import DocumentManager
    from RevitServices.Transactions import TransactionManager
    TransactionManager.Instance.ForceCloseTransaction()
    return DocumentManager.Instance.CurrentDBDocument


def run(out="shots", px=1200, prefix="WISE ", plans="", style="", repo=None, doc=None, **_):
    doc = doc or _doc()
    folder = out if os.path.isabs(out) else os.path.join(repo or "", out)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    names = [n.strip() for n in plans.split(",") if n.strip()]
    views = [v for v in DB.FilteredElementCollector(doc).OfClass(DB.View) if not v.IsTemplate and
             (v.Name.startswith(prefix) or v.Name in names)]
    rep = {"folder": folder, "views": []}
    if style:
        t = DB.Transaction(doc, "wise shot style")
        t.Start()
        for v in views:
            try:
                v.DisplayStyle = getattr(DB.DisplayStyle, style)
            except Exception:
                pass
        t.Commit()
    for v in sorted(views, key=lambda x: x.Name):
        before = set(os.listdir(folder))
        o = DB.ImageExportOptions()
        o.ZoomType = DB.ZoomFitType.FitToPage
        o.PixelSize = int(px)
        o.FilePath = os.path.join(folder, v.Name.replace(" ", "_"))
        o.HLRandWFViewsFileType = DB.ImageFileType.PNG
        o.ShadowViewsFileType = DB.ImageFileType.PNG
        o.ImageResolution = DB.ImageResolution.DPI_150
        o.ExportRange = DB.ExportRange.SetOfViews
        o.SetViewsAndSheets(List[DB.ElementId]([v.Id]))
        t0 = time.time()
        try:
            doc.ExportImage(o)
            new = [f for f in os.listdir(folder) if f not in before]
            rep["views"].append({"view": v.Name, "files": new, "s": round(time.time() - t0, 1)})
        except Exception as e:
            rep["views"].append({"view": v.Name, "error": str(e)[:200]})
    return rep
