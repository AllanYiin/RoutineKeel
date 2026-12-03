# 規格整理 v 1.2.0

## Codex 分階段開發計畫

本計畫的貼用宿主為目前的 Codex Desktop。被驗收的產品宿主包含 Codex 與 Claude Code，並有通用 MCP 客戶端相容路徑。請依序完成各階段與收據，每階段依儲存庫 `AGENTS.md` 讀取交接與子樹指引。各階段從儲存庫根執行凍結依賴測試。實作的變更範圍依同目錄 [技術規格](technical.md) 與 [使用規格](plain-language.md)。

### Stage 0　固定基線與宿主矩陣

前置條件為本規格已交付、可用本機測試環境。使用現有 Python、uv、SQLite/FileLock、ruff 及 pytest。此階段可獨立交付協定與正規入口可重跑紀錄。

**Codex Instructions**

```text
直接貼給 Codex。在 RoutineKeel 根讀 AGENTS.md、DEVNOTE.md 及 docs/specs/cache-aware-dynamic-tools/technical.md，完成動態工具 Stage 0。
檔案範圍　flow_base/pyproject.toml、flow_base/uv.lock、flow_base/docs/mcp-local.md、既有 AGENTS.md 與 docs/maintenance.md 供讀取。測資循 tests/fixtures，基線放獨立候選目錄，保留使用者既有修改。
步驟　記錄來源指紋、現有 MCP 工具定義順序、SQLite schema 與原動作回執。以同一本機檔案複製工作流固定 CLI、stdio、受管正式入口的基準。用握手探針記 SDK、Codex、Claude Code 與參考客戶端的版本、協定、transport、通知及可見用量來源。確認現有 lint、format、測試環境與帶版本的 SQLite 備份還原流程。沿既有環境設定放新選配欄位範例及 seed 測資。使用假憑證或離線替身，無需新增全域依賴。記錄可用的 Streaming delta 來源，純文字輸出須 Streaming。
測試　使用 flow_base 的 locked dev+mcp 測試環境，執行 test_workflow_service.py、test_mcp_stdio.py、test_integration_mcp_cli.py、test_execution_queue.py、test_db_migrations.py。保留已知失敗和跳過。只讀取得無法驗證的能力標 unknown。
DoD　可重跑的基線清單、同一份工作流、宿主能力矩陣、測試收據、備份還原演練、正式進階功能預設與效能測試計畫。回報實測、模擬、未知及下一個入口。
```

風險與回滾。實驗性協定或本機宿主無法探測時保留證據、以既有 MCP 記錄基線。只移除本階段可重建的隔離產物，不修改私人設定。

### Stage 1　讓已安裝流程可探索

前置條件為 Stage 0 基線保存。可交付預覽、啟用、停用、搜尋、描述與精確版本選取。

**Codex Instructions**

```text
直接貼給 Codex。以 docs/specs/cache-aware-dynamic-tools/technical.md 的 DT-01、DT-02 與 AC-01 完成首個可探索版本。
檔案範圍　flow_base/src/flow_base/dynamic_tools/{contracts,registry}.py、core/service.py、storage/migrations/、cli.py、adapters/mcp_stdio.py 與 tests/test_workflow_tool_registry.py。需要時重用現有安裝、雜湊及 schema 程式。共享契約若必須擴充，再驗 Studio 與底座隔離環境。
步驟　由已驗證的工作流公開輸入 contract 產生穩定名稱、指紋、效果與輸出種類。以 SQLite 保存作用域、版次、啟停與 tombstone，觸發每版可重算 revision。提供 CLI 管理與穩定 MCP 搜尋和描述。首批保持檔案複製工作流，拒絕跨工作區、未驗收、損毀和不支援定義。既有流程保持原入口。本階段不新增模型輸出。既有 Streaming 行為須回歸。
測試　重排 JSON、多程序修改、過期 CAS、更新回退、分頁失效、舊庫與備份復原、非本機工作區、摘要資料遮罩。
DoD　工具清冊變動可在同一 MCP 會話重新搜尋，舊工具簽章與固定入口順序回歸通過，未啟用流程不出現在工具探索結果。回報差異、命令、候選收據及限制。
```

風險與回滾。新 Profile 及附加投影可停用。SQLite 降版依 Stage 0 備份還原方式驗證，保留原 Run。

### Stage 2　接上預檢、即時授權及工作收據

前置條件為 Stage 1 的精確版次已可查。可交付完整的本機工具工作流及具名呼叫的共用服務路徑。

**Codex Instructions**

```text
直接貼給 Codex。以 docs/specs/cache-aware-dynamic-tools/technical.md 的 DT-04、AC-02、AC-05、AC-06、AC-07 實作。
檔案範圍　flow_base/src/flow_base/core/{service,service_execution}.py、adapters/{mcp_stdio,host_dispatch}.py、既有 QueueStore、必要的 runtime 授權檢查與 tests/test_workflow_tool_invocation.py。先讀 flow_base/AGENTS.md 與正式交付規格。
步驟　把 plan/submit 接到現有 PlanRequest、SubmitRequest。鎖定曝光、版次、資格、可信主體／案件、計畫及授權範圍。沿既有 receipt 與 operation_id 做跨程序去重、未知結果先對帳、明示重做才建新操作。將未領取工作在 worker/provider claim 前重新核對。正式下載沿底座驗收結果。呈現現有 Streaming 文字與持久化進度，避免在未完成的串流回覆中入列。
測試　測正常、撤權在 claim 前後、失效版本、對帳、錯誤收據、跨工作區、停用後對既有入口影響、崩潰前後與雙宿主重送。
DoD　三個入口等價，零未授權入列或派送，重送只產生原收據，未驗收零正式連結。輸出可定位的運行證據與回復點。
```

風險與回滾。撤權競態依指定 claim 邊界對帳。關閉新增入口後，已提交的工作與原收據仍透過底座查詢。

### Stage 3　驗證 Dynamic MCP 清單刷新

前置條件為 Stage 2 的執行授權已通過隔離案例。可交付標準 MCP 具名工具 Profile，並建立 Codex、Claude Code 的使用證據。

**Codex Instructions**

```text
直接貼給 Codex。依 docs/specs/cache-aware-dynamic-tools/technical.md 的 DT-05、AC-02、AC-03、AC-09 完成 Dynamic MCP。
檔案範圍　flow_base/src/flow_base/adapters/{mcp_stdio,mcp_workflow_tools}.py、flow_base/docs/mcp-local.md、tests/{test_mcp_stdio,test_integration_mcp_cli,test_mcp_dynamic_workflow_tools}.py。
步驟　沿固定 MCP Profile 註冊長期介面。另開可選具名 Profile 註冊確定性工具清單。依握手和協定支援送工具清單異動通知，處理訂閱、合併、錯失及重連。只因清單實際變動送通知。在固定模式以重新搜尋發現。同一具名 handler 走 Stage 2 共用服務。用 Codex、Claude Code 和參考 Client 驗證清單、查詢與執行路徑，記實際版本與通知能力。現有對話文字必須 Streaming。
測試　固定前綴順序、原版 protocol 相容、已支援各協定的通知、工作階段沒有通知、通知遺失及刷新失敗、雙宿主查詢及操作、取消和重連。
DoD　兩個目標宿主以通用 MCP 走通。通知另在已證實的客戶端與協議版本留收據。具名 Profile 快速回退到固定模式，保留被阻擋的訂閱與版本範圍。
```

風險與回滾。既有宿主可能自行重排工具或忽略通知。關閉具名 Profile，固定 MCP 入口仍然能見到最新可用流程。

### Stage 4　保存會話快照並追加工具定義

前置條件為 Stage 2 的呼叫契約與 Stage 3 的穩定 MCP fallback。交付兩個可測試的受管追加配接器，以及真實產品宿主可用的固定路徑。

**Codex Instructions**

```text
直接貼給 Codex。按 docs/specs/cache-aware-dynamic-tools/technical.md 實作 DT-03 與 AC-04，保留五項原則和雙宿主驗收。
檔案範圍　flow_base/src/flow_base/dynamic_tools/session.py、adapters/prompt_tool_loading.py、storage/migrations/、既有宿主會話及事件入口、tests/test_session_tool_snapshot.py、tests/test_append_only_tool_loading.py。
步驟　持久化核心順序、base hash、版本、主體及 epoch，按序追加並記 pending/confirmed/reconciled。建立只接納可信主機證據的恢復流程。以 OpenAI Responses Tool Search/追加項與 Anthropic 受支援的 Inline Tools 實作供應商投影，保留已發送歷史。檢查同 epoch 原前綴不動。原生追加未支援或未知即用固定 MCP 呼叫，恢復及 compaction 依規格。維持使用者可見輸出 Streaming。工具 partial 參數不產生操作。
測試　擷取兩家受管請求驗舊項不動、固定 hash、可重播、斷線對帳、拒絕後回退、未知狀態、capability negotiation、舊工具被撤權與工具上限。
DoD　兩種投影通過可重跑合約測試，Append-only 的聲明綁定實際請求證據。已獲授權後才跑受管供應商實機。記清現成 Codex/Claude Code 通用能力與受管 API 能力。回報關閉 C、保留 B 的回滾證據。
```

風險與回滾。供應商 Beta 或模型支援可能改變。關閉單一配接器後使用固定 MCP。若原請求可能已接觸外部工具，先對帳。

### Stage 5　量測前綴與快取

前置條件為 Stage 4 可區分受管請求和不透明宿主。交付跨供應商用量正規化、診斷及 A/B/C 比較工具。

**Codex Instructions**

```text
直接貼給 Codex。依 docs/specs/cache-aware-dynamic-tools/technical.md 的 DT-06、AC-08 與三組量測契約完成。
檔案範圍　flow_base/src/flow_base/efficiency/{prompt_cache,evidence}.py、codex_tokens.py、cli.py、既有用量收據路徑、tests/test_prompt_cache_evidence.py、tests/fixtures/ 的合成用量資料。模擬與候選證據存隔離目錄。
步驟　接收版本化的可信用量與事件，自 OpenAI/Anthropic 原欄位分別正規化。記工具前綴、追加、覆蓋率、TTFT、成功率、正確率、請求數及可核對估算成本。Streaming 以第一段非空可見文字事件作 TTFT，無事件標未知。先離線重算 A/B/C，再依授權使用同模型同工作流做配對試驗。量測現成宿主時標明可見層級與供應商用量不可得的情況。
測試　缺值、計量分母、零值、非法用量、串流末端、重送、版本費率、生效期間、縮減與工作區遮罩、同收據可重算。
DoD　兩供應商固定輸入的數據測試通過，估算、實際回報及未觀察區分清楚。交付可重跑量測命令、原始計數和逐宿主採用判定，不隱藏不利或失敗結果。
```

風險與回滾。測試缺支出授權、用量或有效配對時保留本機收據與未知項，C 維持選配。停用新觀測不影響底座實際工作。

### Stage 6　重跑整合、相容性與邊界驗收

前置條件為 Stage 0–5 已交付可重跑證據。此階段產出同候選的測試、發布前驗收與失敗清單。

**Codex Instructions**

```text
直接貼給 Codex。對照 docs/specs/cache-aware-dynamic-tools/technical.md 的 AC-01 至 AC-09 逐項驗收，同來源候選在 Windows 和 WSL 重跑。讀 docs/maintenance.md。
檔案範圍　tests/test_mcp_stdio.py、tests/test_integration_mcp_cli.py、tests/test_execution_queue.py、tests/test_db_migrations.py、功能專項 tests/test_*tool*.py、tests/test_prompt_cache_evidence.py 與正式交付回歸。依現況核對檔名，避免為重測擾動他人工作。
步驟　重播版本滯後、授權撤回競態、工具描述注入、重複收據、兩個活躍宿主、中斷續作、舊 SQLite 升級及回退、正式交付負例。驗證 Stream 中斷的安全重接與使用者可見 Streaming。Codex、Claude Code 各保留真實 MCP 探索與執行證據，快取報表分受管 API 與不可觀察宿主。執行適用的 Ruff/format、底座全測與 Studio 回歸。原生 Linux/macOS 或外部服務如屬目標候選，記錄授權、版本與對應證據。
測試　依維護指南操作。先定向再整庫，保留每次失敗、跳過、版本與差異。輸出候選摘要、配對數據、逐 AC 映射與實機／模擬標記。
DoD　功能出貨範圍全部 AC 具對應證據，兩宿主通用路徑可實際使用，受管 C 或真實付費測試缺證據時只能維持選配或阻擋該項放行。
```

風險與回滾。發現回歸先隔離候選。以逐模式的開關、環境快照及既有資料還原路徑退回，保留結果紀錄。

### Stage 7　完成文件與可驗證交付

前置條件為 Stage 6 有明確通過、受限與未放行範圍。文件覆蓋雙宿主支援矩陣、可操作可回退步驟與已知限制。

**Codex Instructions**

```text
直接貼給 Codex。以 docs/specs/cache-aware-dynamic-tools/technical.md、plain-language.md 及 Stage 6 收據完成 RoutineKeel 動態工具交付文件。
檔案範圍　README.md、flow_base/docs/mcp-local.md、docs/maintenance.md、docs/specs/cache-aware-dynamic-tools/verification.md。如需 DEVNOTE，沿專案現行格式記摘要，不改寫其他任務的紀錄。
步驟　寫 Codex 和 Claude Code 的動手查驗、工作流啟停、查回原工作、可選具名 MCP、會話快照、可追加的受管範圍、無證據時的固定入口、Streaming 及快取資料限制。撰寫關閉、升降版與資料還原操作。文件連結移交到相同候選，比對版本、雜湊和測試收據，再驗安裝版文件與 CLI 範例。保持現有發布與安裝授權界線。
測試　重跑文件連結、CLI help、兩宿主 smoke、範例及候選指紋比對。記錄若有不能重跑的外部能力。
DoD　三份讀者文件一致，主路徑按文件走通，選用功能逐宿主有證據或明確標示限制，交付紀錄列出真正完成的驗收與回滾點。
```

風險與回滾。文件可獨立回退至上一已知操作方式。候選仍保留對應來源與實測收據。
