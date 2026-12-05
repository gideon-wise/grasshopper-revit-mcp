# Lessons from live Revit runs (revit_plan.py, Revit 2026, Dynamo CPython 3)

Each entry: what Revit (or Dynamo) said, why, and what the code does now. Newest last.

1. **"TypeError: Duplicate type name within an assembly"** on the second run in the same Dynamo session.
   A .NET class written in Python (our `IFailuresPreprocessor`) can only be defined once per process, and the runner
   graph reloads the module every run. The class is now created once and kept on `builtins`.
2. **Every step reported "transaction 3" although it had committed.** pythonnet 3 turns the `TransactionStatus` enum
   into its number when you call `str()`, so the check `str(status) == "Committed"` never matched. Compare with
   `DB.TransactionStatus.Committed`. The run then lost its level ids and every wall failed with a KeyError: one wrong
   check cascaded into 100 "failures". Check the report for the first failure, not the count.
3. **"unsupported operand type(s) for -: 'XYZ' and 'XYZ'"** when aiming cameras. Revit's `XYZ` operators are not
   exposed to CPython; use `a.Subtract(b)`, `a.Add(b)`, `a.Multiply(k)`.
4. **StairsEditScope not found.** It lives in `Autodesk.Revit.DB`, not `DB.Architecture` (where `StairsRun` is).
5. **"property cannot be read" on `Room.Name`** (pythonnet). Read rooms through their parameters:
   `ROOM_NAME`, `ROOM_AREA`.
6. **A Revit dialog stopped the run** ("Actual Riser Height ... greater than the Maximum Riser Height") inside the
   stair edit. Our failure preprocessor was only on the step transactions, not on the transaction inside the
   `StairsEditScope`. Every transaction now carries it, so warnings are deleted and logged instead of popping up.
