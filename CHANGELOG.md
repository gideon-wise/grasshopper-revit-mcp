# Changelog

## 0.5.0 (5 Dec 2026)
- Floor plans to Revit: `grmcp/plan.py` defines the `wise.revit-plan` schema (levels, walls as lines and arcs, openings, curtain walls, floors with holes and sloped ramps, round columns, parapets, stairs, doors, rooms, cameras) with `validate`, `summary` and `plan_png` drawings. Worked example: Le Corbusier's Villa Savoye, every assumed value labelled.
- `revit/revit_plan.py` builds a plan spec in Revit through Dynamo: one transaction per element, every refusal logged, elements tagged `wise:<stage>:<kind>:<id>` and replaced on rerun, modes `dry`, `build` and `remove`. Native spiral stairs through `StairsEditScope`, ramps as sloped floors, strip glazing embedded in walls, perspective cameras aimed from the spec, room areas read back.
- `revit/wise_revit_run.dyn`: one generic Dynamo runner for any module in `revit/` (Repo, Module, Arguments as JSON).
- `revit/revit_probe_types.py` (read-only list of the template's types and families) and `revit/revit_shots.py` (exports the camera views as PNGs).
- New MCP tools `plan_check`, `plan_drawing` and `plan_example`.
- Optional `live` pause between build steps, so a screen recording shows the house going up (written, not yet run in Revit).
- Live in Revit 2026: Villa Savoye PASS in 6.5 s with 0 failures (26 walls, 6 curtain walls, 11 floors and ramps, 25 columns, 2 spiral stairs, 7 doors, 10 rooms, 9 cameras). Salon read back at 85.27 m² against about 84 m² published. D5 Sync for Revit carried the model and all 9 cameras into D5 Render as scenes.
- `revit/LESSONS.md`: six failures from the live runs and their fixes (pythonnet enum strings, duplicate .NET types on reload, XYZ operators, the StairsEditScope namespace, Room.Name, a riser dialog inside the stair edit).
- 39 offline tests.

## 0.4.1 (4 Dec 2026)
- Floors get the family's slab thickness: `WISE slab <mm> mm` floor types (one concrete layer), made once and reused; the read-back checks every floor's thickness. Torso housing 270 mm and conical-slab levels 900 mm; 30 St Mary Axe and Shanghai 300 mm. The first live run had used the template's timber joist floor.
- Smooth massing: skins and the core are Revit lofts through the floor profiles, diagrid and spine members are round extrusions. Triangulated geometry is kept only as a fallback (a long loft is first retried in chunks of 16 profiles). The report says how many items were smooth and how many fell back.
- Exchange schema 1.1: per-floor `thickness`, `lofts` and `members` on massing.
- If any floor of a family fails, that family's whole write is rolled back, so the model is never left half built. (The first 0.4.1 run hit Revit's "wrong EndCap condition" on a fresh single-layer floor structure; the type's own structure is now edited instead.)
- Live in Revit 2026: all three PASS, 0 triangulated items, slab thickness error 0.0 mm, rerun replaced 57, 43 and 129 elements with the same counts.

## 0.4.0 (4 Dec 2026)
- Revit leg without Rhino inside Revit: `grmcp/exchange.py` writes a wise.revit-exchange file (levels, exact floor outlines as arcs and lines, triangulated massing) from the same geometry the Grasshopper script runs; `revit/revit_build.py` builds it in Revit through Dynamo (`revit/wise_revit_build.dyn`, modes dry, build, remove).
- Native floors are never structural; levels are found by name and moved, never deleted; every element is tagged `wise:<stage>:...` and replaced on rerun.
- Read-back in Revit: floor count, level elevations within 0.1 mm, Revit's computed floor areas within 0.2%, 0 structural floors, one DirectShape per massing role.
- New MCP tool `family_revit_exchange`; `revit/make_exchanges.py` for the three demos.
- Live in Revit 2026 through Dynamo: all three families PASS (floors 54, 41, 128; worst area 0.99995 to 1.000007; 0 structural); a second run replaced every element with no duplicates.
- Offline tests run the Revit build against a stand-in Revit API (`tests/revit_stub.py`): build, rerun without duplicates, remove. 29 tests.
- Optional Rhino.Inside route (`rhino/revit_push.py`, `rhino/revit_probe.py`) written, not run. Notes on Rhino.Inside.Revit v1.32 RC3 for Revit 2026 with Rhino 8.11 to 8.20, and the licence check that starting Rhino inside Revit triggers.

## 0.3.0 (4 Dec 2026)
- Third family: segmented twist after the Turning Torso (`grmcp/torso.py`, `families/turning_torso.family.json`): 9 cubes of 5 housing floors plus a recessed conical-slab level, 90 degree twist per level, square-plus-point plan with curved walls, tapering core, spine braced to every cube. All 9 asserts PASS live.
- Each family's definition is saved on its own as `examples/<family>/<family>_family.gh` and `.ghx`, replaced on every passing run, next to the timestamped copies in `out/`.
- `family_check` now builds every knob at both band edges offline (`variants.edge_check`). The live sweep caught a side band (17 m) where the core no longer fits; the band now starts at 18 m.
- Variant bakes from earlier runs are cleared before new picks are baked, so a changed shortlist never leaves stray towers.
- Sweep and variant checks compare floor counts with each variant's own oracle (the number of cubes can vary).
- `save_all_3dm.py` replaces `save_both_3dm.py`.

## 0.2.0 (3 Dec 2026)
- Second family: diagrid tower after 30 St Mary Axe (`grmcp/gherkin.py`, `families/gherkin.family.json`): profile peaking at level 17, plates with spiralling lightwells, dome, diagrid with half-bay offset rings, piped.
- Compiler, variants and server work for any registered family (`compile.definition`, `variants.geometry`).
- Plate measurement tracks rotation on corners (max) or lightwell apexes (min), and reports the widest floor.
- Shared runner `rhino/run_demo.py`; launchers for each family; `save_both_3dm.py` writes one picture and a new .3dm of both.
- Live run: all 9 Gherkin asserts PASS, 16 of 16 sweep cases, 3 variants built; Shanghai saved as its own .3dm.
- Captures turn off Grasshopper's own preview so only baked objects show.

## 0.1.0 (3 Dec 2026)
- Family specs with basis per value and a rules gate (`grmcp/family.py`).
- Twisting-tower family geometry, pure Python, shared by the script component and the oracle (`grmcp/tower.py`).
- Fixed compiler from spec to wise.ghjson, a GhJSON 1.0 profile (`grmcp/compile.py`, `grmcp/ghjson.py`).
- Variants inside the bands: seeded Latin hypercube, novelty and silhouette similarity, Pareto front (`grmcp/variants.py`).
- Rhino side: atomic apply, exact component lookup, Python 3 script components from GH_IO XML, solve and messages, plate measurement, tagged bakes, save copies, captures (`rhino/wise_gh.py`), listener on 127.0.0.1:9656 (`rhino/gh_listener.py`).
- MCP server, standard library only, 20 tools (`server/gh_revit_mcp.py`).
- Live run: Shanghai Tower family, all 7 asserts PASS, 12 of 12 sweep cases, 3 variants built (Rhino 8.18).
- Fixed during the live run: "Extrude" was ambiguous with "Extrude Linear" (exact Name now beats NickName); slider values are .NET Decimals (converted with System.Convert); Rhino caches modules between runs (the demo reloads them).
- Revit leg written as a skill, untested.
