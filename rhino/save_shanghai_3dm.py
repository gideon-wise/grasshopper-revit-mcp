#! python3
"""Save the open Rhino document as a NEW file for the Shanghai demo. Refuses to overwrite."""
import os
import Rhino, scriptcontext as sc
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
path = os.path.join(root, "examples", "shanghai", "shanghai_tower_family_and_variants.3dm")
if os.path.exists(path):
    print("exists, not overwriting: " + path)
else:
    opts = Rhino.FileIO.FileWriteOptions()
    opts.UpdateDocumentPath = False   # a copy: the open document stays as it is
    opts.SuppressAllInput = True
    ok = sc.doc.WriteFile(path, opts)
    print("saved %s: %s" % (ok, path))
