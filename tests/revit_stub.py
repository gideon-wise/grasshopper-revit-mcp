"""A tiny stand-in for the Revit API (clr, System, Autodesk.Revit.DB) so revit_build.py can run offline.
It records what would be created; it does not model Revit geometry beyond what the read-back needs."""
import math
import sys
import types


def install():
    clr = types.ModuleType("clr")
    clr.AddReference = lambda name: None
    system = types.ModuleType("System")
    generic = types.ModuleType("System.Collections.Generic")

    class _ListT(list):
        @property
        def Count(self):
            return len(self)

        def Add(self, x):
            self.append(x)

    class _ListFactory(object):
        def __getitem__(self, t):
            return _ListT
    generic.List = _ListFactory()
    coll = types.ModuleType("System.Collections")
    system.Collections = coll
    coll.Generic = generic

    DB = types.ModuleType("Autodesk.Revit.DB")
    model = {"elements": [], "next": 1}

    class BIP(object):
        ALL_MODEL_INSTANCE_COMMENTS = "comments"
        SYMBOL_NAME_PARAM = "symname"
        FLOOR_HEIGHTABOVELEVEL_PARAM = "offset"
        HOST_AREA_COMPUTED = "area"
        FLOOR_PARAM_IS_STRUCTURAL = "structural"
        FLOOR_ATTR_THICKNESS_PARAM = "thickness"
    DB.BuiltInParameter = BIP

    class BIC(object):
        OST_Mass = "mass"
        OST_GenericModel = "generic"
    DB.BuiltInCategory = BIC

    class Param(object):
        def __init__(self, v=None):
            self.v = v
            self.IsReadOnly = False

        def AsString(self):
            return self.v

        def AsDouble(self):
            return self.v

        def AsInteger(self):
            return self.v

        def Set(self, v):
            self.v = v

    class ElementId(object):
        InvalidElementId = None

        def __init__(self, v):
            self.v = v
    ElementId.InvalidElementId = ElementId(-1)
    DB.ElementId = ElementId

    class Element(object):
        def __init__(self):
            self.Id = ElementId(model["next"])
            model["next"] += 1
            self.params = {"comments": Param("")}
            model["elements"].append(self)

        def get_Parameter(self, bip):
            return self.params.get(bip)

    class Level(Element):
        def __init__(self, z):
            Element.__init__(self)
            self.Elevation = z
            self.Name = "Level %d" % self.Id.v

        @property
        def ProjectElevation(self):
            return self.Elevation

        @staticmethod
        def Create(doc, z):
            return Level(z)
    DB.Level = Level

    class CompoundStructureLayer(object):
        def __init__(self, width, func, mat):
            self.Width = width
    DB.CompoundStructureLayer = CompoundStructureLayer

    class CompoundStructure(object):
        def __init__(self, width, layers=1, fresh=False):
            self.width, self.LayerCount, self.fresh = width, layers, fresh
            self.VariableLayerIndex = 1

        def GetWidth(self):
            return self.width

        def SetLayers(self, layers):
            self.LayerCount = len(layers)
            self.width = sum(l.Width for l in layers)

        def SetNumberOfShellLayers(self, side, n):
            pass

        @staticmethod
        def CreateSingleLayerCompoundStructure(func, width, mat):
            return CompoundStructure(width, 1, fresh=True)   # like Revit: not accepted by floor types
    DB.CompoundStructure = CompoundStructure
    DB.MaterialFunctionAssignment = types.SimpleNamespace(Structure=1)
    DB.ShellLayerType = types.SimpleNamespace(Exterior=0, Interior=1)

    class Material(Element):
        def __init__(self, name):
            Element.__init__(self)
            self.Name = name
    DB.Material = Material

    class FloorType(Element):
        IsFoundationSlab = False

        def __init__(self, name, width=0.82):
            Element.__init__(self)
            self.params["symname"] = Param(name)
            self.cs = CompoundStructure(width, 3)

        def Duplicate(self, name):
            model["dups"] = model.get("dups", 0) + 1
            return FloorType(name, self.cs.width)

        def __repr__(self):
            return "FloorType"

        def GetCompoundStructure(self):
            return self.cs

        def SetCompoundStructure(self, cs):
            if cs.fresh:
                raise ValueError("Input compound structure has wrong EndCap condition for this element type.")
            self.cs = cs
    DB.FloorType = FloorType

    class SolidOptions(object):
        def __init__(self, a, b):
            pass
    DB.SolidOptions = SolidOptions

    class GeometryCreationUtilities(object):
        @staticmethod
        def CreateLoftGeometry(loops, opts):
            loops = list(loops)
            n = set(len(l.crvs) for l in loops)
            if len(n) != 1 or len(loops) < 2:
                raise ValueError("profiles must match and be at least two")
            if len(loops) > model.get("max_loft", 10 ** 6):
                raise ValueError("loft too complex (stub limit)")
            model["lofts"] = model.get("lofts", 0) + 1
            return "solid"

        @staticmethod
        def CreateExtrusionGeometry(loops, direction, dist):
            if dist <= 0:
                raise ValueError("bad extrusion")
            model["extrusions"] = model.get("extrusions", 0) + 1
            return "solid"
    DB.GeometryCreationUtilities = GeometryCreationUtilities
    DB.GeometryObject = object

    class XYZ(object):
        def __init__(self, x, y, z):
            self.X, self.Y, self.Z = x, y, z
    DB.XYZ = XYZ

    class Line(object):
        @staticmethod
        def CreateBound(a, b):
            if math.dist((a.X, a.Y, a.Z), (b.X, b.Y, b.Z)) < 0.00256:
                raise ValueError("Curve length is too small for Revit's tolerance")
            o = Line()
            o.pts = [a, b]
            return o
    DB.Line = Line

    class Arc(object):
        @staticmethod
        def Create(e0, e1, mid):
            o = Arc()
            o.pts = [e0, mid, e1]
            return o
    DB.Arc = Arc
    DB.Curve = object

    class CurveLoop(object):
        @staticmethod
        def Create(crvs):
            o = CurveLoop()
            o.crvs = list(crvs)
            for a, b in zip(o.crvs, o.crvs[1:] + o.crvs[:1]):
                p, q = a.pts[-1], b.pts[0]
                if math.dist((p.X, p.Y, p.Z), (q.X, q.Y, q.Z)) > 1e-6:
                    raise ValueError("curves are not contiguous")
            return o

        def area_sqft(self):
            pts = []
            for c in self.crvs:
                if isinstance(c, Line):
                    pts.append((c.pts[0].X, c.pts[0].Y))
                else:
                    (x1, y1), (x2, y2), (x3, y3) = [(p.X, p.Y) for p in c.pts]
                    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
                    ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d
                    uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d
                    r = math.hypot(x1 - ux, y1 - uy)
                    a0, am, a1 = [math.atan2(y - uy, x - ux) for x, y in ((x1, y1), (x2, y2), (x3, y3))]
                    sw = (a1 - a0) % (2 * math.pi)
                    if (am - a0) % (2 * math.pi) > sw:
                        sw -= 2 * math.pi
                    pts += [(ux + r * math.cos(a0 + sw * i / 300.0), uy + r * math.sin(a0 + sw * i / 300.0)) for i in range(300)]
            return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))) / 2.0
    DB.CurveLoop = CurveLoop

    class Floor(Element):
        @staticmethod
        def Create(doc, loops, type_id, level_id, structural, arrow, slope):
            f = Floor()
            ft = next(e for e in model["elements"] if e.Id is type_id)
            f.params.update({"offset": Param(0.0), "area": Param(loops[0].area_sqft()), "structural": Param(1 if structural else 0),
                             "thickness": Param(ft.cs.width)})
            return f
    DB.Floor = Floor

    class DirectShape(Element):
        @staticmethod
        def CreateElement(doc, cat):
            return DirectShape()

        def SetShape(self, g):
            self.shape = g

        def SetName(self, n):
            self.name = n
    DB.DirectShape = DirectShape

    class TessellatedFace(object):
        def __init__(self, pts, mat):
            if len(pts) != 3:
                raise ValueError("triangles only here")
    DB.TessellatedFace = TessellatedFace

    class _Res(object):
        def __init__(self, n):
            self.n = n

        def GetGeometricalObjects(self):
            return ["solid"] * self.n

    class TessellatedShapeBuilder(object):
        def __init__(self):
            self.open = False
            self.sets = 0

        def OpenConnectedFaceSet(self, solid):
            assert not self.open
            self.open = True

        def AddFace(self, f):
            assert self.open

        def CloseConnectedFaceSet(self):
            self.open = False
            self.sets += 1

        def Build(self):
            pass

        def GetBuildResult(self):
            return _Res(self.sets)
    DB.TessellatedShapeBuilder = TessellatedShapeBuilder
    DB.TessellatedShapeBuilderTarget = types.SimpleNamespace(AnyGeometry=1)
    DB.TessellatedShapeBuilderFallback = types.SimpleNamespace(Mesh=1)

    class FilteredElementCollector(object):
        def __init__(self, doc):
            pass

        def OfClass(self, cls):
            return [e for e in model["elements"] if isinstance(e, cls)]
    DB.FilteredElementCollector = FilteredElementCollector

    class Transaction(object):
        def __init__(self, doc, name):
            self.s = 0

        def Start(self):
            self.s = 1

        def Commit(self):
            self.s = 2

        def RollBack(self):
            self.s = 3

        def HasStarted(self):
            return self.s >= 1

        def HasEnded(self):
            return self.s >= 2
    DB.Transaction = Transaction

    class Doc(object):
        Title = "Stub"
        PathName = ""
        IsFamilyDocument = False

        def Delete(self, ids):
            gone = set(i.v for i in ids)
            model["elements"][:] = [e for e in model["elements"] if e.Id.v not in gone]

        def Regenerate(self):
            pass

    autodesk = types.ModuleType("Autodesk")
    revit = types.ModuleType("Autodesk.Revit")
    autodesk.Revit = revit
    revit.DB = DB
    sys.modules.update({"clr": clr, "System": system, "System.Collections": coll, "System.Collections.Generic": generic,
                        "Autodesk": autodesk, "Autodesk.Revit": revit, "Autodesk.Revit.DB": DB})
    FloorType("Floor_Timber_22Cbd-225Joist")
    Material("Concrete, Cast-in-Place gray")
    return Doc(), model
