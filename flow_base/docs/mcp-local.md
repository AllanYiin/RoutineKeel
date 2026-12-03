# 桌面宿主的 MCP 連線與本機佇列

新增、改版或匯入工作流時，先用 `workflow_design` 查詢 `host_contract`，依同一工作完成設計、校閱與定稿。通過驗證後可指定 `workflow_id@version` 執行。佇列執行到宿主待辦時，用 `get_workflow_result` 回傳的 `blueprint_session_id` 呼叫 `workflow_task` 接續。[定稿與分享](user-guide.md) · [工作流來源匯入](blueprint-install.md)

RoutineKeel 的 MCP 入口只處理短時間的提交、查詢和取消。任務先寫入 SQLite，立即回 `execution_id`；**另外啟動**的本機 `queue-worker` 逐件領取，正式執行時才建立 `run_id`。關閉 Codex、重啟 MCP 或換對話，都可用相同 `execution_id` 查狀態與結果。若 Worker 未啟動，任務會保持 `queued`；提交成功並不代表流程已開始。

## 啟動順序

1. 在完整產品根目錄準備共用環境。Windows 用 `& .\start.ps1 --prepare-only`，macOS／Linux 用 `sh ./start.sh --prepare-only`。啟用收據同時驗證底座、Studio 與 MCP。
2. 以就緒收據的 `result.python` 作為 MCP 的 `command`，參數為 `-X utf8 -I -B -m flow_base --workspace <工作區根目錄> mcp-stdio`。讓 `stdout` 專供 MCP 協定訊息，診斷由 stderr 或本機檔案提供。
3. 使用佇列時，另從 `flow_base/` 開啟 `queue_worker.bat`（Windows）、`queue_worker.command`（macOS）或 `queue_worker.sh`（Linux）。保留該程序以領取工作，可用 Ctrl+C 停止。
4. 先 `plan_workflow`，再 `submit_workflow` 並記下 `execution_id`。同一 `idempotency_key` 和相同規格重送會回原 ID。`get_workflow_status` 提供執行進度、`run_id` 與輪詢間隔，`get_workflow_result` 提供已驗證成果與審閱狀態。以 `cancel_workflow` 取消工作，正在執行的 Run 以終態確認是否停止。

在開發環境執行：

```powershell
uv sync --project flow_base --extra mcp --group dev
uv run --locked --project flow_base --extra mcp flow_base --workspace <工作區根目錄> mcp-stdio
```

MCP 工具：`list_workflows`、`describe_workflow`、`plan_workflow`、`submit_workflow`、`get_workflow_status`、`get_workflow_result`、`cancel_workflow`。CLI 也有 `submit`、`execution-status`、`execution-result`、`execution-cancel`、`queue-worker`，共用相同 Service。CLI 原有 `run` 仍可同步執行，不受佇列模式影響。

### 受管宿主的正式案件

擁有 Codex App Server 連線的整合端可把指定聊天的原生通知餵給 `CodexUserTurns`，並把該來源注入 `create_server(..., user_turn_source=...)` 或 `cli.main(..., user_turn_source=...)`。事件來源由宿主程式持有。工具參數沿用案件識別，使用者身分與文字由該來源提供。一般 `mcp-stdio` 啟動維持原有工具與行為。

收到使用者事件後，用 `agent_workflow` 的 `case_action="open"` 帶入原 `work_id`、已知 `workflow_id` 或既有 `case_id`。重送同一事件會回原案件，續作請沿原 `case_id`。明確要求的試剪會另建案件。回傳的 `next_action` 指出缺件時的原工作查詢，或帶 `case_id` 的計畫入口。正式對話案件由 `plan_workflow` 取得計畫指紋後，帶同一 `case_id` 與 `execution_spec_hash` 呼叫 `submit_workflow`。寫入 SQLite 的提交收據可與原案件與實際使用者事件對帳。

`doctor` 提供與 CLI `doctor --format=json` 相同的唯讀診斷。`checks` 保留原有環境檢查，`observations` 提供 `queue`、`worker`、`versions` 和 `product`。個別項目含觀測時間、問題代碼和查詢入口。資料庫忙碌時回傳 `DB_BUSY`，仍提供可獨立讀取的環境與套件觀測。[工作區診斷](user-guide.md#檢查本機工作區)

0.2.13 新增 `preview_workflow_update`、`update_workflow`、`rollback_workflow_update`、`recover_workflow_update`。使用者要求以附件更新既有流程時，宿主先將指定 ZIP 放入工作區，再預覽並以回傳的 plan_hash 套用；不需手動解壓或覆蓋。更新工具只處理套件檔，不執行附件程式，也不啟動模型。設定、成果、歷史與快取保留；執行中／排隊工作會阻擋更新。CLI／復原及限制見 [流程更新](workflow-updates.md)。

佇列第一版只接受工作區內的輸入與輸出；外部檔案須先明確匯入工作區。MCP 不允許任意 shell、不安裝未授權流程、不傳原始診斷或檔案內容，也不綁定 HTTP Port。`result_status=review_required` 表示處理完成但仍待人工審閱，與 `execution_status=succeeded` 分開。資料庫升級至 v005 前會建立可核對 SHA-256 的 SQLite 備份；回退舊版底座須先還原與舊版相容的 DB。

MCP 2026-07-28 的協定核心無 Session；RoutineKeel 的持久化來自本機 SQLite，不能單靠協定無狀態推論程序會存活。Worker 必須獨立於 MCP 程序啟動。原生 MCP Tasks 擴充只在目標 Client 確認支援後另行映射，普通工具不依賴它。完整契約見 `specs/mcp-queue-v1.md`。

驗證命令：

```powershell
uv run --locked --project flow_base --extra mcp --group dev python -m pytest tests/test_execution_queue.py tests/test_mcp_stdio.py tests/test_integration_mcp_cli.py -q
```
## 在對話裡接續工作

`agent_workflow` 可列出已安裝流程。提供 `execution_id` 可回到同一次提交，提供 `session_id` 可查看待答問題和具名成果。加上 `proposal_id` 可接續版本比較。CLI 的對等入口是 `agent-workflow`，接受 `--execution-id`、`--session-id`、`--proposal-id`。

## 比較已執行的模型路由

用 `efficiency_inspect` 的 `model_routing` 查閱同一批品質案例的已結算用量，CLI 對等操作是 `efficiency inspect --model-routing <比較 JSON>`。比較物件包含具名 `node`、有 `id`、`inputs`、`expected` 與可選 `config` 的 `cases`，以及每條路由的 `id`、`strategy` 和 `runs`。`runs` 以案例 ID 對應依序執行的 Run ID 清單。直接策略用同一個模型，分級策略按案例選模型，升級策略另列未達標後換模型的 Run。

報告重新核對原案例輸入、期待輸出、模型與已結算收據，將失敗請求算入每個合格交付的分母比較。它只讀本機既有證據，路由重算與用量不會執行新的模型請求。當前支援同一流程合約的一個具名本機 Ollama 節點。不同模型的回報 token 分列在各路由，費用比較只使用已結算金額。

## 工具的原始計量與費用

工具可在 `routinekeel/usage` 第 1 版回執的每筆 `requests` 記錄加上 `metering`。其中 `service`、`pricing_version` 代表該服務及費率版本，`quantities` 保存原單位和數量。`charge` 以 `currency`、`amount`、`basis` 回報幣別、主要貨幣單位金額及實收 `provider_reported` 或估算 `estimated`。小數以字串提供，例如 `"1.75"`。`outcome` 可回報成功、失敗或取消。此欄是最後結算的完整計量，後續更正沿相同請求的 `sequence` 提交。

`efficiency_inspect` 的 `cost_accounting` 按服務、單位、費率及幣別列小計。已發布且合格的交付才計入分母；用量照實保留，零筆或缺少交付證據時單位成本顯示不可計。API 設定費率的估算和供應商回報金額各自列示。

工具模式以 `tool_submissions` 顯示實際派送，`tool_reuses` 保留重用的呼叫與來源。宿主可在已核准的 `tool_mode` 設定 `reuse_verified_pure_calls: true`，讓同一次領取內、同一工具與相同參數的 `text.copy`、`text.upper` 或 `json.identity` 共用已核對的結果。每個工具呼叫 ID 仍有自己的回覆，並占用原有 `max_tool_calls` 額度。修改設定後須重新確認綁定。預設逐次派送。

批量工具可用 `items` 和 `results` 各自承載含 `item_id` 的物件陣列。若工具同時提供完整的 `routinekeel/usage` 收據，檢核可比較底層請求數、輸出大小與逐項順序。效率報告保存項目數與指紋。原始輸出仍由流程合約提供。

排隊中的工作只有提交編號。Worker 啟動後才會產生 Run；需要使用者判斷時會另外顯示待辦節點。當次 Run 已結束時，工作仍可能停在校閱點。宿主以 `pending` 的問題及實際輸入向使用者提問，再使用 `next_actions` 中相符的工具與版本回傳答覆。結果品質另由 `workflow_quality` 查詢。
