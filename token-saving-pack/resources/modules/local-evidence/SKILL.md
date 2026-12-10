---
name: tsp-local-evidence
description: Locate repository evidence, inspect focused line ranges, and summarize safe read-only Git output.
---

Use a path list or a narrow `rg` search before opening large files. Keep line numbers and enough surrounding context to make the result checkable.

When this skill lists an installed Pack runtime, decode its JSON path and use it as one literal executable argument. Its arguments are `read FILE FIRST LAST` for a bounded range or `run git status --short` and `run git diff --stat` for compatible Git calls. Use native commands if no Pack runtime is listed or when you need other tools or Git flags. When the wrapper reports that output was shortened, read the named raw capture only if more evidence is needed. Treat the original exit code and error as authoritative.
