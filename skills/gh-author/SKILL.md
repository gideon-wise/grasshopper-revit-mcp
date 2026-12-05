---
name: gh-author
description: How an agent writes and edits Grasshopper definitions safely through grasshopper-revit-mcp. Use before any gh_* call.
---

# gh-author

## Working loop

1. `gh_status`. If the listener is down: in Rhino 8 (not Safe Mode) run `_-RunPythonScript <repo>\rhino\start_listener.py`.
2. Write or compile a **wise.ghjson** (GhJSON 1.0 profile). Validate it with `ghjson_validate`.
3. `gh_describe_component` for every component you have not used before in this session. Wire by the real port names it returns.
4. `gh_apply` once per block of 20 to 80 objects. It resolves every component and wire first and adds nothing if anything fails, reporting all errors at once.
5. `gh_messages` and `gh_outputs` on the outputs that matter. Check counts: N plates, 1 path, no nulls.
6. Fix with a new small apply or `gh_set_slider`. Rebuild, don't patch around errors.

## Lessons from other tools (Cordyceps, Hyperceps, LAMCP, rhinomcp, McNeel RhinoAI)

- Exact names only. "Extrude" matched both Extrude and Extrude Linear on a real canvas: the resolver now prefers the exact Name, and an ambiguous name is an error that lists `Category/Name` options.
- Python 3 script components must start with `#! python 3`, define `class Script_Instance` with `RunScript`, and have at least one output (zero outputs crashes Rhino on insert).
- Inputs may arrive as floats or as GH goo: coerce (`float(v.Value) if hasattr(v, "Value") else float(v)`).
- Change Grasshopper only on Rhino's UI thread. The listener does this for you.
- N×M expected but max(N, M) returned: graft one input.
- A running script can't be stopped: bound loops in checker scripts.
- Storing source is not recompiling: after editing a script, solve and read its outputs.
- Never rename native components; nicknames on sliders are how the agent finds them.
- Rhino keeps modules loaded between script runs: reload after editing files on disk.
