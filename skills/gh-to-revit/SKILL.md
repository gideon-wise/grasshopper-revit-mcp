---
name: gh-to-revit
description: Put a verified Grasshopper family into Revit as native levels, floors and massing. Default route needs only Revit and its built-in Dynamo (no Rhino inside Revit). Use after verify-family passes.
---

# gh-to-revit

Two routes. Use the first unless the person asks for Rhino.Inside.

## Route A (default): exchange file + Dynamo. No Rhino in Revit, no licence check, no network
1. **Write the exchange** offline: `family_revit_exchange` (or `python revit/make_exchanges.py` for the three demos). It carries levels, exact floor outlines (arcs and lines) and triangulated massing, from the same geometry functions the Grasshopper script component runs. `exchange.validate` refuses open loops, duplicate level names and segments under 10 mm.
2. **Dry run in Revit.** Open a project (not a family), open `revit/wise_revit_build.dyn` in Dynamo (Manage > Dynamo), set *Repo folder*, leave *Mode* on `dry`, press Run. It reads the file and the model and reports what it would write and delete. Nothing changes.
3. **Build.** Set *Mode* to `build`, Run. One transaction per family:
   - levels found by name (`TOR L06`, `GHK L17`, `SHA L128`) and moved, or created; no plan views are made
   - native floors, **not structural**, generic floor type, from the exact outlines
   - DirectShapes: skins as Mass, core, diagrid and spine as Generic Models
   - every element tagged `Comments = wise:<stage>:<kind>:<n>`
4. **Read-back gate** (in the report): floor count = exchange, every level within 0.1 mm, worst floor area within 0.2% of the exchange, 0 structural floors, one DirectShape per massing role. Reports land next to the exchange file.
5. **Run it again**: counts must not change. Our elements for that stage are deleted before writing, so a rerun replaces, never duplicates. `remove` deletes only our tagged elements. Levels are never deleted (others may be hosted on them); stale ones are reported.

Never save, sync or close the model from the script. Never touch untagged elements.

## Route B (optional): Rhino.Inside.Revit. Written, not run on a real machine yet
`rhino/revit_push.py` builds the definition on a Grasshopper canvas inside Revit and converts with Rhino.Inside's own encoders.
- Revit 2026 with Rhino 8 below 8.21: the last Rhino.Inside.Revit build that installs on 2026 and accepts Rhino 8.11+ is **v1.32 RC3 (1.32.9320.16107)**. From 1.32 (16 Jul 2025) the minimum is 8.21; 1.36 needs 8.32.
- **Ask before clicking Start.** Starting Rhino inside Revit runs Rhino's normal licence check. With "Isolate Rhino settings" on (the default) it starts with blank settings and asks for a sign-in. Never type an email, accept a EULA or update Rhino for the person.
- Match units first, or Rhino.Inside shows a modal dialog.
