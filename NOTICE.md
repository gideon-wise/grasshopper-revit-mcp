# Notices

grasshopper-revit-mcp is MIT licensed. It ports code or design from these projects. Their licences require the notices below.

| Project | Licence | What we used | Where |
|---|---|---|---|
| [LAMCP](https://github.com/gramaziokohler/lamcp), Gramazio Kohler Research, ETH Zurich | MIT | GH_IO XML fragment for a Rhino 8 Python 3 script component, script component and type-hint GUIDs | `rhino/wise_gh.py` `_script_xml` |
| [Cordyceps](https://github.com/brookstalley/cordyceps), Brooks Talley | MIT | Design: strict type-name rules, one undo record per call, script ports as JSON, "busy is not dead" | design only |
| [Hyperceps](https://github.com/yang-yibinn/hyperceps) | MIT | Design: validate everything first, atomic batch, one solve, errors tied to entries | `rhino/wise_gh.py` `apply` |
| [RhinoAI](https://github.com/mcneel/RhinoAI), Robert McNeel & Associates | MIT | Design: describe_component shape, ties are errors | `rhino/wise_gh.py` `describe`, `resolve` |
| [rhinomcp](https://github.com/jingcheng-chen/rhinomcp), Jingcheng Chen | MIT | Design: lost-reply recovery ("a lost reply doesn't mean it didn't run") | skills |
| [GhJSON spec](https://github.com/architects-toolkit/ghjson-spec) | CC0 1.0 | Definition format (wise.ghjson is a profile of GhJSON 1.0) | `grmcp/ghjson.py` |
| [compas componentizer](https://github.com/compas-dev/compas-actions.ghpython_components) | MIT | Script component layout reference | reference |
| [Rhino.Inside.Revit](https://github.com/mcneel/rhino.inside-revit), Robert McNeel & Associates | MIT | Component GUIDs, tracking modes, units behaviour | `skills/gh-to-revit` |
| [rvt-mcp](https://github.com/bimwright/rvt-mcp) | Apache-2.0 | Design: named pipe per user, token, read-only default, TransactionGroup | `skills/gh-to-revit` (design only) |
| [WiseRhino MCP](https://github.com/gideon-wise/wise-rhino-mcp), Gideon Wise | MIT | Listener: 127.0.0.1, token, UI-thread job queue, results by id | `rhino/gh_listener.py` |

Studied, not copied (copyleft or closed): SmartHopper (LGPL-3.0), Physalia (AGPL-3.0), pyRevit (GPL-3.0), aec-model-bridge (GPL-3.0), Raven, Ant, GXD.

MIT notice for LAMCP: Copyright (c) 2026 Gramazio Kohler Research, ETH Zurich. Permission is hereby granted, free of charge, to any person obtaining a copy of this software... (full text in the LAMCP repository's LICENSE, reproduced by reference as the MIT License above).
