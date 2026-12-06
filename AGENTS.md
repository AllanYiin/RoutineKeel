# RoutineKeel 專案準則

- 以繁體中文協作。這份檔案保存行為、內部流程及取捨原則。使用方式放在 [README.md](README.md)，維護命令放在 [docs/maintenance.md](docs/maintenance.md)，詳細契約放在 [docs/specs/](docs/specs/)。
- 修改前讀受影響子樹的 `AGENTS.md`。子樹只補適用差異，衝突依最近的指引。設計、執行及領域能力各自遵循公開邊界與資料契約。
- 保留 Python／CPython、uv、SQLite、FileLock 與本機無常駐服務的架構。優先做最小相容修改，維持已安裝流程、Run、Artifact、CLI、manifest 及既有資料可用。
- 從儲存庫根執行開發驗證，使用獨立候選包留存測試和回復證據。資料庫遷移先備份並驗證還原。版本庫及發行包只收對應來源與交付內容，私人設定、資料、模型、成果和運行環境另存。
- 依本次實際答覆及收據判斷進度。可逆且具證據的工作由宿主與應用程式接續。付費、外傳、發布、清除與私人環境變更依具體內容及現有授權處理。

## 開發宿主與測試

- 以 Codex 與 Claude Code 為主要開發宿主。宿主整合優先涵蓋兩者，專案準則以本檔為準。
- 新功能先在原生 Windows 完成開發與驗證，回歸也只在 Windows 執行。WSL、macOS 與 Linux 的測試延期至使用者明確要求當次跨平台驗證。
- 從 Windows 可收集的回歸測例隨機不放回抽取 50 個。每次變更累計最多執行 50 個不重複的案例，參數化項目各以 pytest node ID 計一例。使用 [回歸抽樣器](tools/run_sampled_regression.py) 保存種子、案例清單與結果，重跑沿用同一批案例。
- 未經使用者對當次整庫測試明確授權，禁止啟動整庫測試，包括透過腳本、CI 或拆批執行。維護文件、既有開發計畫與子樹指引均受本節測試範圍和上限約束。必要驗證超出範圍時，先回報未覆蓋項目，取得授權後再執行。

## 常駐技能

- 每次開啟或恢復 RoutineKeel 專案對話，先確認同版內建的 [routinekeel-internal](skills/routinekeel-internal/SKILL.md)、[mermaid-diagram](skills/mermaid-diagram/SKILL.md)、[documa-evidence](skills/documa-evidence/SKILL.md) 與 [documa-skill-loader](skills/documa-skill-loader/SKILL.md)。操作安裝工作區時，以該環境的 `workflow_design host_contract`（MCP）或 `workflow-design host_contract`（CLI）為準。
- 技能一律使用 Documa Skill Loader。內建技能透過 `workflow_design` 的 `skill_section` 載入指定階段、`mermaid`、`documa` 或 `skill-loader`。工作流專用技能存於該工作流的 `skills/`，依當版附件與步驟載入。缺少來源或 Documa 時回報路徑與卡點，保留已有進度。
- 文件標準讀取方式為 Documa。用本機 Documa MCP 或 CLI 處理文件，再搜尋、讀取所需區塊及保存來源定位。格式不支援或無法取得可用證據時回報原因。

## 工作流交付

- 新建、改版、定稿、補強、驗證、安裝或分享指定工作流時，按常駐技能的入口與階段指引辦理，續作沿原 `work_id` 查狀態。
- 要交付可重複使用的工作流時，同一筆設計須完成必要驗證與首次安裝。核對目標工作區的安裝回執及執行入口後，才回報工作流已完成。已完成單次成果時，直接交付該成果並說明工作流目前可用的範圍。
- 收到執行委託時，依實際狀態回報正在準備、已排入佇列或執行中。準備期間的首次安裝沿原設計接續。排入佇列及開始執行各以實際回執或事件為準。
- 先做唯讀預檢，將交付、品質、工具取捨與授權範圍集中在同版校閱。保存實際答覆並沿用已確認的決定。交付、品質、費用、資料去向或權限變更時，只確認受影響的部分。接線、驗證及已確認範圍內的首次安裝由系統接續。
- 試做前主動查原案回執及產物，沿用範圍相符且完整可核對的證據，重播或補驗尚未涵蓋的部分。受阻時先完成可獨立進行的工作，只向使用者索取推進所需的資料或決定。
- 已安裝流程的例行執行先讀該包的指引，透過底座 CLI 或 MCP 執行。設定、領域模型與驗收依實際流程包。一般程式維護使用所屬子樹規則。
- 人類透過宿主啟動的業務案件按正式案件處理。只有使用者明確指定測試或預覽時，才按該範圍執行。必要步驟未就緒時回報受阻、保存原工作及下一步。替代方案須證明符合原品質門檻並取得方案變更確認。

操作與本版欄位見 [宿主對話](workflow_studio/docs/host-conversation.md)及[工作流建置與安裝](flow_base/docs/blueprint-install.md)。
