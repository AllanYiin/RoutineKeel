---
name: tsp-web-fetch
description: Delegate a public web research task that needs searching or reading pages to an isolated web_fetch worker. Use for cited findings when raw tool output would fill the conversation.
---

Send the public topic, explicit scope and any public URLs to the worker. Keep local files, private conversation, credentials and raw parent context out of the request.

Decode the installed Pack runtime path from its JSON literal below. Run that executable with the single `web-fetch` argument and pass the brief UTF-8 task on stdin. The command starts a separate Claude Code session pinned to Sonnet 4.5, with extended thinking disabled for that process. Do not use resume, fork or a nested native Agent call for this route.

Use the returned findings, source URLs and uncertainty. Keep only this handoff in the main conversation. If the worker cannot start or cannot verify a source, report the gap. Do not silently try another model or repeat a full search in the main conversation.
