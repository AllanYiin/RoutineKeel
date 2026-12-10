---
name: tsp-devnote-format
description: Write or update an explicitly requested project DEVNOTE with a current SNAPSHOT and an append-only HISTORY. Use for development handoffs, checkpoints and release notes for the current project.
---

Resolve the current project root and verify its applicable instructions. Unless the task calls for a DEVNOTE update, only read the current SNAPSHOT for handoff. Use relevant code, verification results and receipt paths as evidence. Keep any existing native DEVNOTE writer and its hooks in charge if configured; otherwise use the Pack runtime steps below. Never send private history to another project or a public search.

### SNAPSHOT

Maintain the latest `需求狀態` with checkboxes, `未解問題`, `關鍵技術決策（當前有效）`, `已知地雷（仍需注意）`, and `驗證與下一步`. Keep each item concise. Drop superseded decisions and resolved pitfalls from the snapshot. Refer to the matching history entry for details. State which tests ran and which still need work.

### HISTORY

Append one local-time entry for material changes. Under `本次做了什麼（增量）`, record only new or changed work. Under `本次重大技術決策`, record the choice, reason and impact. Under `本次失敗經驗與填坑`, record the symptom, failed attempts, fix and root cause when verified. Write `（本次無新增）` for an empty section. Keep relevant paths, commands and evidence references concise and omit raw transcripts and credentials. Skip a write when nothing material changed.

### Pack runtime

Decode the installed runtime path from the JSON literal below. Run `<tsp> devnote prepare ROOT` to get the current snapshot and `base_sha256`. Consult a targeted history entry only if needed. Write a UTF-8 JSON candidate with that `base_sha256` (null for a new file), `timestamp` as `YYYY-MM-DD HH:MM` in local time, `title`, `snapshot` and `history`. For `snapshot` and `history`, supply the Markdown sections listed above as `###` headings. The runtime adds the outer headings and timestamps. Call `<tsp> devnote apply ROOT CANDIDATE`. On a stale base, prepare again and reconcile the delta; do not overwrite manually. Report the file, whether the snapshot changed and the appended entry's title.
