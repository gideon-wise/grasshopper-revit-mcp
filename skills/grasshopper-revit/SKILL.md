---
name: grasshopper-revit
description: Router for grasshopper-revit-mcp. Use when someone wants a Grasshopper definition written from text or images, a parametric family of a building (e.g. a twisting tower) with variants in its design language, or that family pushed to Revit through Rhino.Inside.Revit.
---

# grasshopper-revit (router)

Pick the playbook, then follow the leaf skills it names. Never skip a gate.

| Ask | Playbook |
|---|---|
| "Recreate <building> as a parametric model", photos or a name | `image-to-family` → `gh-author` → `verify-family` → gate |
| "Write me a Grasshopper definition that does X" | `gh-author` (spec of inputs and expected outputs first) → `verify-family` |
| "Give me variations that still look like it" | `family-variants` (needs a passed family) |
| "Put it in Revit" | `gh-to-revit`: `family_revit_exchange`, then Dynamo in Revit (no Rhino inside Revit). Rhino.Inside only if asked |

## The loop

```
evidence ──► family spec ──► rules gate ──► compile ──► gh_apply ──► checks ──► sweep ──► bake ──► overlay gate ──► variants ──► gate ──► Revit ──► gate ──► report
 photos        every value      person          wise.ghjson   one atomic    asserts vs    every knob   WISE::      matched camera   in family,     person    exchange +      read back
 text, sources basis + range    decides         (fixed code)  batch         oracle        band edge    layers      vs reference     scored        picks     Dynamo, tagged  levels, floors
```

## Rules that the tools enforce

1. **Rules before geometry.** `family_check` must return `gate: pass` (or the person accepts the open items by name) before anything is built.
2. **The graph is compiled, not hand-wired.** Fill the spec; `family_compile` builds the definition. Only add components by hand for things the compiler doesn't cover, and then through `gh_apply` with a small wise.ghjson, never one component per call.
3. **Done means measured.** Only `gh_solve` with zero errors, expected tree counts and passing asserts counts. INCONCLUSIVE is not PASS.
4. **A timeout is not a failure.** Use `gh_result`. Never resend a job that changes the model.
5. **Never touch the only copy.** `gh_save_copy` writes new files. Bakes replace their own tagged objects only.
6. **Label everything.** measured (source), inferred (how), assumed (needs approval), unknown (blocks).
