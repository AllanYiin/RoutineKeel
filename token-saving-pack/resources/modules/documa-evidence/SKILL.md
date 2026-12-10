---
name: tsp-documa-evidence
description: Use an existing Documa installation to find and cite bounded evidence in a document or collection.
---

Prefer Documa's configured evidence tools when available. Reuse the existing IR or registered document before considering reprocessing. Search with the compact navigation profile, open only candidate blocks, then cite source identifiers or page references from the evidence receipt.

With the local CLI, begin with `documa search-blocks IR --query QUERY --limit 5 --response-profile nav --max-response-tokens 1000`. Read selected IDs with `documa read-blocks IR --id BLOCK --total-max-tokens 1800 --include-evidence-receipt`. Confirm supported flags with the installed version's help when needed. If Documa or the required source is unavailable, state the gap and fall back to the host's ordinary read-only tools.
