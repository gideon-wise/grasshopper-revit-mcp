# Revit leg (no Rhino inside Revit)

Verified families go into Revit as **native levels, floors (not structural) and DirectShape massing**, through Revit's built-in Dynamo. Revit only reads a file: no Rhino.Inside, no Rhino licence, no network.

```
family spec ──► grmcp/exchange.py ──► <name>.exchange.json ──► Dynamo: wise_revit_build.dyn ──► revit_build.py ──► Revit
 (verified)      same geometry as the      levels, exact floor      Repo folder, Families,        one transaction     levels, floors,
                 Grasshopper script        outlines, massing        Mode: dry | build | remove     per family          massing + read-back
```

## Run it

1. Exchange files (any machine with Python 3, no packages): `python revit/make_exchanges.py`
2. Revit: open or start a project, **Manage > Dynamo**, open `revit/wise_revit_build.dyn`.
3. Set **Repo folder** to this repo. Leave **Mode** on `dry`, press **Run**: the Report shows what would be written and deleted.
4. Set **Mode** to `build`, press **Run**. Run it again to check nothing duplicates. `remove` deletes only what this tool wrote.

The Python node is set to CPython3. If your Dynamo shows PythonNet3 instead, pick it from the node's engine menu: the script runs on both.

## What gets checked, in Revit, after every build
| Check | Gate |
|---|---|
| Floors in Revit | equal to the exchange (Torso 54, 30 St Mary Axe 41, Shanghai 128) |
| Level elevations | every level within 0.1 mm of the exchange |
| Floor areas (Revit's computed area) | worst floor within 0.2% of the exchange |
| Structural floors | 0 |
| Slab thickness | every floor within 0.5 mm of the family's slab thickness |
| Massing | one DirectShape per role (skin, core, diagrid, spine) |
| Rerun | same element counts (replace, never duplicate) |

Reports are written next to each exchange file as `<name>.exchange.revit_report_<time>.json`.

## Live result (Revit 2026, 4 Dec 2026)
All three families PASS on the first run and on a rerun (same counts, levels reused). Worst floor area against the exchange: 0.99995 (Shanghai), 0.999946 (30 St Mary Axe), 1.000007 (Turning Torso). See the main README table.

## Limits
- Floors use `WISE slab <mm> mm` types at the family's slab thickness (one concrete layer). The Torso's conical slab is modelled flat at 900 mm.
- Massing is DirectShape: smooth lofts and round members, triangulated only if Revit refuses a loft. It schedules as Mass or Generic Models, not as walls or curtain walls; Revit curtain walls can't follow a twist.
- Levels are never deleted. If a variant has fewer floors, the extra levels are reported as stale for a person to remove.


## Floor plans: revit_plan.py

Builds a `wise.revit-plan` spec (see `grmcp/plan.py`) as native Revit elements. Open `wise_revit_run.dyn` in Dynamo, set Repo to the repo folder, Module `revit_plan` and Arguments, for example `{"plan": "examples/villa_savoye/villa_savoye.plan.json", "mode": "dry", "n": 1}`. Then `"mode": "build"`. Change `n` to make Dynamo run the node again. `"mode": "remove"` deletes everything the plan made (found by its Comments tag). The run writes `<plan>.revit_report_<time>.json` next to the plan. Read [LESSONS.md](LESSONS.md) before changing the builder.
