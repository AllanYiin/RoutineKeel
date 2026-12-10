---
name: tsp-documa-codegraph
description: Use an existing indexed Documa workspace to trace definitions, callers, or bounded repository impact.
---

Confirm the current workspace ID and index generation. Prefer the configured Documa graph lookup and read tools. With a compatible local CLI, call `documa code-graph-query WORKSPACE QUERY --max-hops 2 --max-nodes 20 --max-response-tokens 1200`. Read only selected verified block IDs with `documa code-graph-read WORKSPACE --block-id BLOCK --total-max-tokens 1600`. Do not claim freshness from a stale graph. Use direct search and source files when the appropriate graph is missing.
