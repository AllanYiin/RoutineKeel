---
name: tsp-documa-skill-loader
description: Load a small skills bundle from an already configured and trusted Documa skills catalog.
---

Use Documa's existing trusted catalog and bounded task lookup. For the compatible local CLI, call `documa skills load TASK --max-skills 3 --max-tokens 2000`, stating only the task context needed for selection. Do not add new roots or sync untrusted repositories. Load only selected assets and avoid loading their duplicate native Skills. If no appropriate trusted bundle is found, use the host's normal Skills selection.
