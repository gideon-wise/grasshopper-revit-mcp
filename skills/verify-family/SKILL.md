---
name: verify-family
description: Prove a Grasshopper family in Rhino before anyone calls it done: asserts against sources, agreement with the pure-Python oracle, a sweep of every knob, tagged bakes and a matched-camera overlay.
---

# verify-family

| Check | Passes when |
|---|---|
| Solve | zero runtime errors (warnings listed) |
| Tree | each output has the expected paths and items (e.g. 1 path, 128 plates) |
| Asserts | every published number within its tolerance (floor count, top level, top rotation, top scale) |
| Oracle | Grasshopper plate areas / pure-Python areas within 0.1% on every floor |
| Geometry | every plate closed and planar; corner rotation measured from the plates, not read from sliders |
| Sweep | every knob at both band edges still builds N closed plates with no errors |
| Bake | objects on `WISE::` layers, tagged `wise.stage`, `wise.role`, `wise.basis`; reruns replace, never duplicate |
| Overlay (gate) | the person compares a capture from a matched camera with the reference photos |

`rhino/run_tower_demo.py` runs all of these and writes `examples/shanghai/out/report.json`.

A numeric pass is not a design pass. The overlay gate and the person's eye decide (WiseStack v0.3: numbers passed models that were visibly wrong).
