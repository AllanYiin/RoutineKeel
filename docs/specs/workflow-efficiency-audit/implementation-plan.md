## Codex / Claude Code 分階段開發計畫

每段可獨立開工、驗收和回復。第一版是 Stage 0–3，加上針對第一版範圍的 Stage 5、6。完成 Stage 4A–4D 後再跑完整 Stage 5、6。四個切片沿 4A → 4B → 4C → 4D 驗收；若實測顯示影響排序不同，可從具備前置證據的切片開始，最終仍須覆蓋全部 117 條。每階段以原工作追蹤和原始證據為準，較早的完成結果不能放行較新的候選。

| 階段 | 首交規則數 | 交付門檻 |
| --- | ---: | --- |
| 0 | 0 | 盤點 117 條、16 組與目前基線。確認驗收門檻與回復點 |
| 1 | 9 | 裝置、派工、token 與費用收據，涵蓋未知及負對照 |
| 2 | 9 | 硬性前置、共用額度、重試所有權與不明回執 |
| 3 | 9 | 自動候選、隔離試做、比較、確認後採用與可回復 |
| 4A | 27 | 實際裝置、推論、排程 |
| 4B | 21 | 快取、I/O、續跑 |
| 4C | 26 | 上下文、模型、檢索 |
| 4D | 16 | 工作圖、工具、費用與工作量 |
| 5 | 0 | 整合、邊界、舊包相容、故障及跨平台測試 |
| 6 | 0 | 文件、候選包、雜湊、冷啟動與回復指引 |

共用驗證命令從儲存庫根目錄執行。Stage 0 先確認工具版本與 mcp 附加依賴，再記下實際命令與執行數。套件選項以當前 AGENTS.md 與 pyproject.toml 為準。

```powershell
uv run --project flow_base --group dev pytest tests workflows -q
uv run --project workflow_studio --group dev python -m pytest tests/studio -q
uv run --locked --project flow_base python tools/release.py --project flow_base
```

讀 [技術規格](technical.md) 及 [規則矩陣](rule-matrix.md) 取得完整情境、證據欄位與門檻。測具、實驗結果及私人資料遵守現有版控與發行排除。既有品質與發行政策不因效率規則改動。發布、付費、資料外送與正式工作區變更以實際授權為準。

### Stage 0 · 建立基線與規則登錄

使用者已確認自動準備／隔離驗證，正式採用須確認。以此分支實際 HEAD、既有包與附件索引為輸入。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 0 建立基線與規則登錄。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：使用者已確認自動準備／隔離驗證，正式採用須確認。以此分支實際 HEAD、既有包與附件索引為輸入。
文件及程式範圍：docs/specs/workflow-efficiency-audit/、tests/test_progress_usage.py、tests/test_event_trace.py、tests/test_workflow_evolution.py；新增實測基線及 QA 證據，位置依專案發行排除規則。
工作：盤點傳統與 Graph 派送、額度及候選接點。核對 117 個唯一 ID、各階段歸屬和 16 個案例。分開採集字幕 Graph ZIP／傳統路徑、純複製及 100 筆控制組的基線，標示平台、輸入、快取、不可見欄位。凍結效能門檻、現有可重跑命令、原套件與 SQLite 回復點。確認哪些共用結構可直接重用。
測試：現有 progress_usage、event_trace、workflow_evolution 的專項回歸。核對兩條字幕路徑、冷暖基線與無副作用測具。
驗收：117/117 ID、16/16 主驗收對應、可重跑基線與回復指引齊備。資料未知以缺證記錄。
回復：移除新增的暫存測具與基線工作區。保留原包、原提交與原資料庫。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 0 建立基線與規則登錄。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：使用者已確認自動準備／隔離驗證，正式採用須確認。以此分支實際 HEAD、既有包與附件索引為輸入。
文件及程式範圍：docs/specs/workflow-efficiency-audit/、tests/test_progress_usage.py、tests/test_event_trace.py、tests/test_workflow_evolution.py；新增實測基線及 QA 證據，位置依專案發行排除規則。
工作：盤點傳統與 Graph 派送、額度及候選接點。核對 117 個唯一 ID、各階段歸屬和 16 個案例。分開採集字幕 Graph ZIP／傳統路徑、純複製及 100 筆控制組的基線，標示平台、輸入、快取、不可見欄位。凍結效能門檻、現有可重跑命令、原套件與 SQLite 回復點。確認哪些共用結構可直接重用。
測試：現有 progress_usage、event_trace、workflow_evolution 的專項回歸。核對兩條字幕路徑、冷暖基線與無副作用測具。
驗收：117/117 ID、16/16 主驗收對應、可重跑基線與回復指引齊備。資料未知以缺證記錄。
回復：移除新增的暫存測具與基線工作區。保留原包、原提交與原資料庫。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 1 · 交付每步驟的裝置、派工與用量收據

Stage 0 基線及控制組。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 1 交付每步驟的裝置、派工與用量收據。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 0 基線及控制組。
文件及程式範圍：flow_base/src/flow_base/observability/、usage.py、codex_tokens.py、engine.py、graph/qualification.py、graph/tool_calls.py、core/service.py、cli.py、adapters/mcp_stdio.py。必要共用形狀放 workflow_contracts。新增收據契約測試。
工作：加入唯讀檢核入口及可重播的證據聚合。核對每次執行的裝置、後端來源及分段涵蓋。整合直接、宿主、工具子呼叫及第三方未知範圍。保留供應商包含關係，對請求與事件做去重與晚到修訂。遵守 Flight Recorder 白名單及資源採樣上限。
測試：跑案例 02、04、09 及 9 條規則的正負例。包含無 LLM 呼叫、部分收據、子項與累計重播，CLI 和 MCP 針對同一證據的摘要一致。
驗收：可查同一 Run、節點及嘗試。完全快取、明選 CPU 及資料缺件的判定符合規格。原 report 與既有事件仍可讀。
回復：停用新增收集與入口以回復舊行為。必要時依遷移備份還原相符 wheel；先記錄並核對新收據與歷史。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 1 交付每步驟的裝置、派工與用量收據。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 0 基線及控制組。
文件及程式範圍：flow_base/src/flow_base/observability/、usage.py、codex_tokens.py、engine.py、graph/qualification.py、graph/tool_calls.py、core/service.py、cli.py、adapters/mcp_stdio.py。必要共用形狀放 workflow_contracts。新增收據契約測試。
工作：加入唯讀檢核入口及可重播的證據聚合。核對每次執行的裝置、後端來源及分段涵蓋。整合直接、宿主、工具子呼叫及第三方未知範圍。保留供應商包含關係，對請求與事件做去重與晚到修訂。遵守 Flight Recorder 白名單及資源採樣上限。
測試：跑案例 02、04、09 及 9 條規則的正負例。包含無 LLM 呼叫、部分收據、子項與累計重播，CLI 和 MCP 針對同一證據的摘要一致。
驗收：可查同一 Run、節點及嘗試。完全快取、明選 CPU 及資料缺件的判定符合規格。原 report 與既有事件仍可讀。
回復：停用新增收集與入口以回復舊行為。必要時依遷移備份還原相符 wheel；先記錄並核對新收據與歷史。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 2 · 交付檢核告警、硬額度與重試止損

Stage 1 已提供可歸屬的 Step、request 與作用域。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 2 交付檢核告警、硬額度與重試止損。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 1 已提供可歸屬的 Step、request 與作用域。
文件及程式範圍：flow_base/src/flow_base/efficiency/、llm.py、graph/model_budget.py、graph/iterations.py、graph/tool_calls.py、adapters/host_dispatch.py、execution/、storage/migrations/ 與對應測試。
工作：接入批次結構、回傳過量、輪詢及 Graph 放大檢查，純靜態只形成疑點。把生效的 GPU 契約、硬上限和外部不明狀態接回原錯誤流程。直接、Graph 及可核算的宿主派送共用原子預留，結算、釋放及對帳用獨立記錄處理。跨層共享重試所有權與剩餘上界。
測試：跑案例 01、03、10 及 9 條規則正負例。雙程序競爭，注入送出前後崩潰、取消、晚到與重複事件，核對真正發送數。驗證資料庫備份及獨立還原。
驗收：硬性拒絕發生在受影響派送前，未知外部回執維持風險金額及查核，不明請求不重送。
回復：停止新派送並核對在途與未知請求，匯出未結案對帳清冊。還原相符 SQLite 備份及 wheel，以隔離環境確認原流程可打開並續作。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 2 交付檢核告警、硬額度與重試止損。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 1 已提供可歸屬的 Step、request 與作用域。
文件及程式範圍：flow_base/src/flow_base/efficiency/、llm.py、graph/model_budget.py、graph/iterations.py、graph/tool_calls.py、adapters/host_dispatch.py、execution/、storage/migrations/ 與對應測試。
工作：接入批次結構、回傳過量、輪詢及 Graph 放大檢查，純靜態只形成疑點。把生效的 GPU 契約、硬上限和外部不明狀態接回原錯誤流程。直接、Graph 及可核算的宿主派送共用原子預留，結算、釋放及對帳用獨立記錄處理。跨層共享重試所有權與剩餘上界。
測試：跑案例 01、03、10 及 9 條規則正負例。雙程序競爭，注入送出前後崩潰、取消、晚到與重複事件，核對真正發送數。驗證資料庫備份及獨立還原。
驗收：硬性拒絕發生在受影響派送前，未知外部回執維持風險金額及查核，不明請求不重送。
回復：停止新派送並核對在途與未知請求，匯出未結案對帳清冊。還原相符 SQLite 備份及 wheel，以隔離環境確認原流程可打開並續作。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 3 · 交付兩條自動候選與正式採用流程

Stage 2 止損與收據可用，第一版具名修正動作已核對。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 3 交付兩條自動候選與正式採用流程。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 2 止損與收據可用，第一版具名修正動作已核對。
文件及程式範圍：flow_base/src/flow_base/blueprints/、graph/qualification.py、evolution/comparison.py、evolution/promotion.py、efficiency/、workflow_studio/src/workflow_studio/conversation/、capability_packs/ 或 workflows/ 中既有對應 Adapter 與測試。
工作：以原 work_id 或 Run 發現建立候選。先準備合法、已配置裝置的重新綁定，及可安全合批的本機 Adapter。以固定、缺陷、獨立案例做品質與配對量測。對 100 筆保留順序、責任範圍、逐項回執與安全重試。執行兩輪及費用上限，核對實際確認與採用指紋，使用原操作回復。
測試：案例 05–08、14；加 9 條規則正負例。候選過期、缺失回執、擴權、品質退步或重放外部寫入時不得生效。證明宿主文字 Streaming 與回復結果。
驗收：可自動完成兩條可安全隔離驗證的工作。實裝 GPU 或真實題材若不可用，保留待驗收範圍，控制組只能證明機制。採用需實際確認，舊版本及產物可回復。
回復：在原提案拒絕未啟用候選。已採用時用既有 rollback 和回復憑據，以原輸出及版本讀取驗收。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 3 交付兩條自動候選與正式採用流程。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 2 止損與收據可用，第一版具名修正動作已核對。
文件及程式範圍：flow_base/src/flow_base/blueprints/、graph/qualification.py、evolution/comparison.py、evolution/promotion.py、efficiency/、workflow_studio/src/workflow_studio/conversation/、capability_packs/ 或 workflows/ 中既有對應 Adapter 與測試。
工作：以原 work_id 或 Run 發現建立候選。先準備合法、已配置裝置的重新綁定，及可安全合批的本機 Adapter。以固定、缺陷、獨立案例做品質與配對量測。對 100 筆保留順序、責任範圍、逐項回執與安全重試。執行兩輪及費用上限，核對實際確認與採用指紋，使用原操作回復。
測試：案例 05–08、14；加 9 條規則正負例。候選過期、缺失回執、擴權、品質退步或重放外部寫入時不得生效。證明宿主文字 Streaming 與回復結果。
驗收：可自動完成兩條可安全隔離驗證的工作。實裝 GPU 或真實題材若不可用，保留待驗收範圍，控制組只能證明機制。採用需實際確認，舊版本及產物可回復。
回復：在原提案拒絕未啟用候選。已採用時用既有 rollback 和回復憑據，以原輸出及版本讀取驗收。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 4A · 裝置、推論與排程專項

Stage 3 候選比較可用。依現有目標裝置與已授權的工作類型進行。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4A 裝置、推論與排程專項。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用。依現有目標裝置與已授權的工作類型進行。
文件及程式範圍：flow_base/src/flow_base/graph/、execution/、resources.py、efficiency/、各 Adapter 遙測與設備測試。
工作：啟用矩陣中 Stage 4A 的規則。以每 Worker 及每階段證據定位重載、回落、混批及資源競爭。比較必要項目使用的資料量、設備與啟動成本。任何裝置策略候選須用已配置合法後端及同品質條件。
測試：案例 13，補 01–04 的裝置覆蓋。覆蓋小樣本、長尾、低顯存、失聯 Worker、明選 CPU 與裝置證據缺失。
驗收：27 條首交規則可獨立驗證，實測欄位及不可用範圍可追溯。刊載的 GPU 改善有目標裝置證據。
回復：回復該 Adapter 綁定／排程設定及原驗收收據。保留裝置與資源證據。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4A 裝置、推論與排程專項。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用。依現有目標裝置與已授權的工作類型進行。
文件及程式範圍：flow_base/src/flow_base/graph/、execution/、resources.py、efficiency/、各 Adapter 遙測與設備測試。
工作：啟用矩陣中 Stage 4A 的規則。以每 Worker 及每階段證據定位重載、回落、混批及資源競爭。比較必要項目使用的資料量、設備與啟動成本。任何裝置策略候選須用已配置合法後端及同品質條件。
測試：案例 13，補 01–04 的裝置覆蓋。覆蓋小樣本、長尾、低顯存、失聯 Worker、明選 CPU 與裝置證據缺失。
驗收：27 條首交規則可獨立驗證，實測欄位及不可用範圍可追溯。刊載的 GPU 改善有目標裝置證據。
回復：回復該 Adapter 綁定／排程設定及原驗收收據。保留裝置與資源證據。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 4B · 快取、I/O 與續跑專項

Stage 3 候選比較可用，須保存對應舊檢查點及產物。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4B 快取、I/O 與續跑專項。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用，須保存對應舊檢查點及產物。
文件及程式範圍：flow_base/src/flow_base/engine.py、execution/、storage/、efficiency/、字幕 worker.py 與本機測試。
工作：啟用 4B 規則。比較兩條字幕路徑 N／2N 寫入量，驗證進度與最終資料相符。若實測達到已凍結門檻，提出保留外部格式與可讀舊記錄的增量候選。正規化快取鍵的結果與授權因子。復用有效檢查點，隔離並發初算及半成品。
測試：案例 11、16，加取消、崩潰、舊格式回讀、工作區搬移、併發搶鎖及檔案大小驗收。
驗收：21 條首交規則可獨立驗證。相容恢復與資料指紋符合，量測範圍及無收益的候選有紀錄。
回復：回復原快取／進度讀取版本，以保留的舊路徑與資料重建相同進度和成果。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4B 快取、I/O 與續跑專項。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用，須保存對應舊檢查點及產物。
文件及程式範圍：flow_base/src/flow_base/engine.py、execution/、storage/、efficiency/、字幕 worker.py 與本機測試。
工作：啟用 4B 規則。比較兩條字幕路徑 N／2N 寫入量，驗證進度與最終資料相符。若實測達到已凍結門檻，提出保留外部格式與可讀舊記錄的增量候選。正規化快取鍵的結果與授權因子。復用有效檢查點，隔離並發初算及半成品。
測試：案例 11、16，加取消、崩潰、舊格式回讀、工作區搬移、併發搶鎖及檔案大小驗收。
驗收：21 條首交規則可獨立驗證。相容恢復與資料指紋符合，量測範圍及無收益的候選有紀錄。
回復：回復原快取／進度讀取版本，以保留的舊路徑與資料重建相同進度和成果。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 4C · 上下文、模型與檢索專項

Stage 3 候選比較可用，有受控的測試資料及獨立品質案例。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4C 上下文、模型與檢索專項。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用，有受控的測試資料及獨立品質案例。
文件及程式範圍：flow_base/src/flow_base/efficiency/、graph/tool_calls.py、adapters/host_model.py、workflow_studio/src/workflow_studio/llm/，及各流程已配置檢索或媒體 Adapter 的測試。
工作：啟用 4C 規則。按欄位限制回傳摘要和成果引用，找出重複材料或無界搜尋。比對內容截短、固定計算本機化、保留參考與難例的品質。模型與解析度變更依業務或授權契約取得確認。
測試：驗證多語、來源引用、媒體比例、附件預覽、串流首個可用結果及上下文預算。另測過期索引、只改局部、檢索不足與長文低回傳的品質。
驗收：26 條首交規則可獨立驗證。測試涵蓋過量、品質下降及不透明工具，資料範圍受控。
回復：回復提示、模型、檢索與傳回欄位版本。保留舊索引或原重建指引，核對必要來源及業務輸出。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4C 上下文、模型與檢索專項。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用，有受控的測試資料及獨立品質案例。
文件及程式範圍：flow_base/src/flow_base/efficiency/、graph/tool_calls.py、adapters/host_model.py、workflow_studio/src/workflow_studio/llm/，及各流程已配置檢索或媒體 Adapter 的測試。
工作：啟用 4C 規則。按欄位限制回傳摘要和成果引用，找出重複材料或無界搜尋。比對內容截短、固定計算本機化、保留參考與難例的品質。模型與解析度變更依業務或授權契約取得確認。
測試：驗證多語、來源引用、媒體比例、附件預覽、串流首個可用結果及上下文預算。另測過期索引、只改局部、檢索不足與長文低回傳的品質。
驗收：26 條首交規則可獨立驗證。測試涵蓋過量、品質下降及不透明工具，資料範圍受控。
回復：回復提示、模型、檢索與傳回欄位版本。保留舊索引或原重建指引，核對必要來源及業務輸出。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 4D · 工具、圖形工作量與成本專項

Stage 3 候選比較可用，已有樣本可計算按合格分母的量。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4D 工具、圖形工作量與成本專項。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用，已有樣本可計算按合格分母的量。
文件及程式範圍：flow_base/src/flow_base/graph/、efficiency/、usage.py、core/service.py、宿主對話回報及專項測試。
工作：啟用 4D 規則。檢查重覆準備、圖依賴與分支放大。對小輸入、相依工作和不可重放外部操作維持原邊界。分服務／貨幣／單位保留成功及失敗的用量，按合格項目和交付列小計及樣本涵蓋。
測試：供應商混用、不同幣別、非模型計費、零個合格項目、相依分支、N+1 往返及長尾案例。驗證報告不重複加總。
驗收：16 條首交規則可獨立驗證。發現、修正候選、合格分母及比較收據可相互定位。
回復：回復圖與 Adapter 版本。以資料及價格指紋重新產出舊報表，仍可追到已結算結果。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 4D 工具、圖形工作量與成本專項。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 3 候選比較可用，已有樣本可計算按合格分母的量。
文件及程式範圍：flow_base/src/flow_base/graph/、efficiency/、usage.py、core/service.py、宿主對話回報及專項測試。
工作：啟用 4D 規則。檢查重覆準備、圖依賴與分支放大。對小輸入、相依工作和不可重放外部操作維持原邊界。分服務／貨幣／單位保留成功及失敗的用量，按合格項目和交付列小計及樣本涵蓋。
測試：供應商混用、不同幣別、非模型計費、零個合格項目、相依分支、N+1 往返及長尾案例。驗證報告不重複加總。
驗收：16 條首交規則可獨立驗證。發現、修正候選、合格分母及比較收據可相互定位。
回復：回復圖與 Adapter 版本。以資料及價格指紋重新產出舊報表，仍可追到已結算結果。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 5 · 整合測試、故障注入與回歸

Stage 0–4 政策、收據及修正均已完成。只有第一版交付時可沿 Stage 0–3 跑同名縮限 gate，Stage 4 的範圍與狀態必須列清。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 5 整合測試、故障注入與回歸。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 0–4 政策、收據及修正均已完成。只有第一版交付時可沿 Stage 0–3 跑同名縮限 gate，Stage 4 的範圍與狀態必須列清。
文件及程式範圍：tests/test_efficiency_*.py、tests/studio/、流程套件測試、docs/specs/workflow-efficiency-audit/verification.md、既有發行測具。
工作：串接藍圖初檢、舊流程載入、Run 收據、跨程序止損、候選、採用與回復。跑 Windows、WSL／Linux、適用原生 macOS，以安裝後候選測 CLI／MCP。對未結算請求、Worker stop、SQLite 從舊版遷移到新版再還原與重放做故障注入。
測試：跑所有 16 組附件驗收，依平台記 PASS／FAIL／BLOCKED／NOT_RUN，含案例 12、15 主驗收。核對規則矩陣 ID、兩套共用合約 wheel、IR／RECORD、私資遮罩、回滾、檢核成本與符合品質的配對樣本。
驗收：必要 gate 具實際成功證據且無未處理失敗。硬體或權限缺件的專項保留明確狀態，限制對該平台與規則的宣稱及放行。
回復：用對應舊包與已核對 SQLite 備份重建工作區，確認仍可開舊成果。保留尚需對帳的外部記錄。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 5 整合測試、故障注入與回歸。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 0–4 政策、收據及修正均已完成。只有第一版交付時可沿 Stage 0–3 跑同名縮限 gate，Stage 4 的範圍與狀態必須列清。
文件及程式範圍：tests/test_efficiency_*.py、tests/studio/、流程套件測試、docs/specs/workflow-efficiency-audit/verification.md、既有發行測具。
工作：串接藍圖初檢、舊流程載入、Run 收據、跨程序止損、候選、採用與回復。跑 Windows、WSL／Linux、適用原生 macOS，以安裝後候選測 CLI／MCP。對未結算請求、Worker stop、SQLite 從舊版遷移到新版再還原與重放做故障注入。
測試：跑所有 16 組附件驗收，依平台記 PASS／FAIL／BLOCKED／NOT_RUN，含案例 12、15 主驗收。核對規則矩陣 ID、兩套共用合約 wheel、IR／RECORD、私資遮罩、回滾、檢核成本與符合品質的配對樣本。
驗收：必要 gate 具實際成功證據且無未處理失敗。硬體或權限缺件的專項保留明確狀態，限制對該平台與規則的宣稱及放行。
回復：用對應舊包與已核對 SQLite 備份重建工作區，確認仍可開舊成果。保留尚需對帳的外部記錄。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

### Stage 6 · 操作文件與本機候選交付

Stage 5 針對此次交付範圍完成必要 gate。

#### Codex Instructions

```text
從 RoutineKeel 根目錄進行 Stage 6 操作文件與本機候選交付。
讀根目錄 AGENTS.md 與會改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 5 針對此次交付範圍完成必要 gate。
文件及程式範圍：docs/specs/workflow-efficiency-audit/、flow_base/docs/、必要的流程操作指引、tools/release.py 的既有入口及 dist/ 候選。
工作：記錄第一版或完整矩陣所涵蓋的規則、測試平台與證據。說明檢核、比較、放行、回復與待觀測狀態。建立本機候選，核對 ZIP、wheel、版本與 SHA-256，從空白工作區離線走查安裝前檢查、試做、採用預覽及回復。
測試：檢查連結、指令、ZIP 雜湊和清單。從整合與獨立佈局驗證 CLI／MCP、舊 IR、工具包及復原。同一次交付列出缺少的實收、GPU、macOS 或真實長片結果。
驗收：本機候選與操作文件可依證據重跑，未實測的範圍清楚可查。有正式發布需求時另走生效授權。
回復：保留前版 ZIP 及備份，驗證回復後仍能開同一工作或成果。候選可以封存。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```

#### Claude Code Instructions

```text
從 RoutineKeel 根目錄進行 Stage 6 操作文件與本機候選交付。
讀現有 CLAUDE.md 或 .claude/CLAUDE.md（如有）、根目錄及改動子樹的 AGENTS.md。 讀 DEVNOTE.md 的最新交接，以及 docs/specs/workflow-efficiency-audit/technical.md 與 rule-matrix.md。
前置：Stage 5 針對此次交付範圍完成必要 gate。
文件及程式範圍：docs/specs/workflow-efficiency-audit/、flow_base/docs/、必要的流程操作指引、tools/release.py 的既有入口及 dist/ 候選。
工作：記錄第一版或完整矩陣所涵蓋的規則、測試平台與證據。說明檢核、比較、放行、回復與待觀測狀態。建立本機候選，核對 ZIP、wheel、版本與 SHA-256，從空白工作區離線走查安裝前檢查、試做、採用預覽及回復。
測試：檢查連結、指令、ZIP 雜湊和清單。從整合與獨立佈局驗證 CLI／MCP、舊 IR、工具包及復原。同一次交付列出缺少的實收、GPU、macOS 或真實長片結果。
驗收：本機候選與操作文件可依證據重跑，未實測的範圍清楚可查。有正式發布需求時另走生效授權。
回復：保留前版 ZIP 及備份，驗證回復後仍能開同一工作或成果。候選可以封存。
在證據紀錄列本階段修改、實跑命令、環境、結果、限制及回復點；參照實際 stdout／機器可讀報告。
保留原公開契約與隔離驗證。任何使用者可見模型輸出必須 Streaming；採用須保存同版本真人確認。只變更本階段所需內容。
```
