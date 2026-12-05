# Design draft: text/image → Grasshopper → Rhino → Revit, verified

Name: `grasshopper-revit-mcp` (chosen 3 Dec 2026). Brand: WiseGH.
Status: research done 3 Dec 2026, 14 repos cloned and audited. v0.1 built and run live in Rhino 8.18 the same day (see README).

## 1. What it does

An agent gets a text brief or reference images of a building ("the Shanghai Tower", three photos, a sketch). It:

1. Writes the **rules first**: a family spec with every parameter labelled measured, inferred, assumed or unknown (WiseStack's spec, extended for parametric families).
2. Builds a **Grasshopper definition** for that family through MCP on the live canvas, in small atomic batches. Script components (Python 3 or C#) only where native components can't do it.
3. **Proves it in Rhino**: solve with no errors, data-tree counts as expected, sweep each slider across its range, bake to tagged `WISE::` layers, run WiseStack's checks (closed solids, levels, height, area, silhouette against the reference).
4. Generates **variants inside the design language**: invariants fixed, knobs bounded to bands around the measured values, each variant scored for novelty and for similarity to the original (silhouette and image-embedding gates).
5. Pushes the chosen option to **Revit as native elements** through Rhino.Inside.Revit: levels, floors, adaptive facade panels, DirectShape only as a fallback. Element tracking set to Update so re-runs never duplicate.
6. Saves the definition as a `.gh` that Grasshopper itself wrote, plus a `.wise.ghjson` source, a report and a lessons log.

Nothing on GitHub does this end to end. The closest open examples stop at "agent places components on a canvas". No open, reproducible example takes a prompt to native Revit elements through RiR.

## 2. What we borrow, from where (all MIT, Apache or CC0)

| Piece | Source | What we take | What we fix |
|---|---|---|---|
| Graph build contract | Hyperceps `gh_batch` (MIT) | Validate everything first, fixed order (delete, disconnect, create, set, insert, wires, groups, solve), atomic, one undo step, solver paused then one solve, `watch` counts, errors tied to the entry with "did you mean" | Refs persisted to disk and on the objects (they were in memory only). No substring fallback anywhere |
| Solve, scripts, undo | Cordyceps (MIT) | Lock with time limit, solve waits that don't hold the lock, solve states (completed, aborted, over_budget...), `GH_UndoRecord` per call with rollback, script ports as JSON, type hints, "running source matches stored source" check | Token auth (it had none). Unknown type hint is an error, not a debug log. Bake only after a completed solve, keep tree paths, create nested layers properly. Snapshots on disk, not in memory |
| Component describe and lookup | McNeel RhinoAI (MIT) | `describe_component` shape (inputs and outputs with names, types, access, optional), ranking by exposure, error on ties, GH1 and GH2 variants for Rhino 9 | Atomic apply, no wire stripping by default |
| Lost replies | rhinomcp (MIT) | `get_last_change_result`, aliases stored on the objects so they survive save and reopen, recovery guide ("a lost reply doesn't mean it didn't run") | No substring matching, real undo for canvas edits |
| Script component creation | LAMCP (MIT) | Create the Python 3 script component from a GH_IO XML fragment (no reflection), capture fixes (`System.Convert` for base64, canvas framing) | Bound every script run with a timeout and a fetchable job id |
| Bake and layout | hov172 rhino_mcp (MIT) | `IGH_BakeAwareObject.BakeGeometry`, topological layout | Its UI-thread re-entry bug, writing script code into the user's first string input |
| Definition format | GhJSON 1.0 (CC0) | Canonical, diffable, patchable format (`ghpatch` with base checksum), strict identity (resolve by name, never invent GUIDs), Python 3 code first-class | Profile `wise.ghjson`: typed sliders with unit, step, basis; family `variants`; `asserts`; `rir.tracking` |
| Offline `.gh` read/write | grasshopper-ai-toolkit codec (MIT, ~250 lines) | Raw-DEFLATE chunk codec, verified byte-identical on 26 real files | Its GHX reader (12 of 21 files fail) and its builder (no ObjectCount, wrong wiring, 28 wrong GUIDs). We never author chunks from catalogs: only from templates Grasshopper itself serialised |
| Script component layout | compas componentizer (MIT) | Exact Rhino 8 Python 3 component layout and type-hint GUIDs | — |
| Headless verify | Rhino.Compute / Hops (MIT) | `POST /grasshopper` returns every component's runtime errors and warnings: the "does it open and solve" check for CI | Local only, on the user's own licence |
| Revit safety | rvt-mcp (Apache-2.0), pyRevit 7 (design only, GPL) | Named pipe limited to the current user (Revit 2025+), token, document-id guard, read-only by default, TransactionGroup with Assimilate or RollBack, dry-run with plan hash, Keep/Discard approval, dialog deny-list | We write our own code for the pyRevit ideas (GPL) |
| Revit elements | Rhino.Inside.Revit (MIT) | Add Level `C6DEC111…`, Add Floor `DC8DAF4F…`, Add Component (Adaptive) `E8DDC0E4…`, Add DirectShape (Geometry) `0BFBDA45…`, Query Types, Load Component Family. Grasshopper Player runs a .gh inside one TransactionGroup | Set `TrackingMode = 2` (Update) explicitly. Offline files default to 0 (duplicates on every re-run). Match Rhino units to Revit before solving, or RiR shows a modal dialog that blocks automation. Floor `Structural` defaults to true, set it false |

Reference only (not copied): SmartHopper (LGPL), Physalia (AGPL), pyRevit (GPL), aec-model-bridge (GPL), Raven, Ant, GXD (closed).

## 3. Architecture

```
AI app (Claude Code / Desktop / Cursor)
   │ stdio MCP
   ▼
server/ (Python, standard library + mcp)      ← planner, validator, ghjson, family, variants, scoring: pure Python, unit-tested offline
   │ HTTP 127.0.0.1 + token (WiseRhino listener, one port, one job queue)
   ▼
Rhino 8 (CPython 3)  rhino/wise_gh.py          ← thin Grasshopper adapter on the UI thread, Idle-drained job queue
   │                                              GH_UndoRecord per call, persisted refs, snapshots as .ghx on disk
   ├── Grasshopper canvas (GH1; GH2 later for Rhino 9)
   └── inside Revit via Rhino.Inside.Revit      ← same adapter, RiR components placed live, Grasshopper Player + TransactionGroup
WiseStack MCP (existing)                        ← spec, checks, ledger, lessons, report
```

Design rules carried over from WiseStack and the field notes, now enforced by tools:

| Lesson (where we learnt it) | Rule in the new repo |
|---|---|
| "Done" when it isn't (14% silent failures in CAD agent study) | Only a completed solve with zero errors, expected `watch` counts and passing asserts counts. INCONCLUSIVE is not a pass |
| Numeric checks passed visibly wrong models (WiseStack v0.3) | Blind verifier compares the baked model with the reference from a matched camera, element by element, at every gate |
| A timeout was read as failure and the script resent, duplicating geometry | Every mutating call returns a job id. Fetch, never resend. Bakes replace their own tagged objects. RiR tracking = Update |
| Guesses became design | Family spec: each parameter measured / inferred / assumed / unknown, with a range. Unknowns block the rules gate |
| One image can't fix what's outside its view | Twist, taper and floor count measured from two or more photos that agree; anything from one view is `inferred` |
| Agent saved over the working file | Snapshots and `save_copy` only. Never overwrite the user's .gh, .3dm or .rvt |
| Pasted paths with spaces never ran, clipboard shared with the person, focus stolen | Launchers in a folder without spaces, typed key by key, command line clicked first |
| Bridge scripts must survive IronPython 2.7 | Rhino-side helpers stay 2.7-safe. The listener itself is CPython 3 (Rhino 8) |
| Big files froze mutating calls | Explicit checkpoints, no automatic snapshots on big files, bounded checker scripts |
| LLMs wiring components by hand fail as tasks grow (Text2VP; GHPT name mismatches) | The agent writes GhJSON batches of 20 to 80 objects against `describe_component` output, never free-form C# that builds the canvas. Families are clusters with named inputs (Liu & Tian, NeurIPS 2025: 20 to 40 s prompt to geometry) |
| Vision models writing low-level code directly succeed 68%, through an intermediate schema 98% (Zhu et al. 2026) | Images go to a parameter schema first (YAML/JSON), then a fixed compiler builds the graph |
| Lessons got lost between rounds | `lesson_add` on every failure, fix and piece of feedback; reviewed at handover |
| Credits burned on retries | Estimate first, budget in the spec, approval past it (any generator or paid compute) |

## 4. MCP tools (about 22)

Grasshopper (Rhino side): `gh_status`, `gh_result`, `gh_find_component`, `gh_describe_component`, `gh_outline`, `gh_tree`, `gh_messages`, `gh_batch`, `gh_script_set`, `gh_script_edit`, `gh_script_get`, `gh_sweep`, `gh_solve`, `gh_bake`, `gh_capture_canvas`, `gh_snapshot`, `gh_revert`, `gh_document` (info, new, open, save_copy).

Family and variants (pure Python): `family_spec_check`, `family_variants` (sample inside the bands, Latin hypercube or Sobol, seeded), `variant_score` (novelty vs similarity: normalised parameter distance, silhouette IoU from fixed views, optional CLIP/DINO embedding if installed).

Revit (inside RiR): `rir_status` (RiR loaded, document, units match), `rir_push` (applies the Revit-leg patch, Player run in a TransactionGroup, dry-run first, approval), `rir_verify` (read back levels, floors, panels, areas, in WiseStack check format).

## 5. Skills and playbooks

Router skill plus leaf skills, pstack shape like WiseStack: `gh-author` (the batch loop and every lesson from Cordyceps, Hyperceps, LAMCP and rhinomcp guides), `image-to-family` (measure twist, taper, floor lines from photos; schema first), `text-to-family`, `family-variants` (invariants, bands, novelty vs similarity front), `gh-to-revit` (RiR tracking, units, categories, adaptive panels, DirectShape fallback), `verify-family` (sweep, asserts, matched-camera overlay, blind verifier), plus the WiseStack principles reused, not copied.

Playbook for the demo: rules → S1 graph (no errors, floor count = N) → S2 sweep (every knob value gives N closed slabs) → S3 bake and checks → S4 overlay against the photos → gate → S5 variants (front of 12, person picks 3) → gate → S6 Revit push and read-back → report.

## 6. Demo tower (research ranking)

| Rank | Tower | Why | Catch |
|---|---|---|---|
| 1 | Shanghai Tower (Gensler, 632 m) | 120° twist, plan scales to about 55% on a curve, 9 zones, f2f 4.5 m: all in Gensler's own paper, which describes a Grasshopper process. Best numbers to verify against | 120+ floors are heavy in Revit, push selected zones |
| 2 | 30 St Mary Axe (Foster/Arup, 180 m) | Best LinkedIn hook for a London audience. Widest 56.15 m at level 17, 6 lightwells offset 5° per floor, diagrid nodes every 2 storeys | Profile fitted from 3 diameters; diagrid harder in Revit |
| 3 | Turning Torso (Calatrava, 190 m) | Easiest: 9 segments of 5 storeys, 90° total twist. Perfect first Revit test | Fewer published numbers |

Name use: the repo stays generic ("twisting tower family, after the Shanghai Tower"), massing level only, no logos or architects' drawings, images linked with attribution rather than bundled. Not legal advice.

## 7. What can't be tested on this laptop yet

- **Revit is not installed**, so the RiR leg can be written but not run. Needs Revit 2025 to 2027 (trial or education licence) plus Rhino.Inside.Revit 1.36.
- Rhino.Compute headless verification needs a local compute server on Windows (free with his Rhino licence).
- Rhino 9 / GH2 support later.

## 8. Name options (findability)

GitHub search weights the repo name, description and topics. People search "grasshopper mcp", "rhino mcp", "revit mcp", "text to grasshopper".

| Name | Pros | Cons |
|---|---|---|
| `grasshopper-revit-mcp` | Hits the three searches people make; says exactly what it does | Generic, no brand |
| `text-to-grasshopper` | Matches the outcome people want | Hides image and Revit |
| `wise-grasshopper` | Matches WiseStack and WiseRhino | Nobody searches "wise" |
| `gh-agent` | Short | Clashes with GitHub CLI "gh" results |

Suggested: repo `grasshopper-revit-mcp`, product name "WiseGH", topics `grasshopper`, `rhino`, `revit`, `rhino-inside-revit`, `mcp`, `claude`, `parametric-design`, `ai-architecture`.
