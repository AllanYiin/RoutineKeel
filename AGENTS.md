# RoutineKeel 專案準則

- 以繁體中文協作。這份檔案保存行為、內部流程及取捨原則。使用方式放在 [README.md](README.md)，維護命令放在 [docs/maintenance.md](docs/maintenance.md)，詳細契約放在 [docs/specs/](docs/specs/)。
- 修改前讀受影響子樹的 `AGENTS.md`。子樹只補適用差異，衝突依最近的指引。設計、執行及領域能力各自遵循公開邊界與資料契約。
- 保留 Python／CPython、uv、SQLite、FileLock 與本機無常駐服務的架構。優先做最小相容修改，維持已安裝流程、Run、Artifact、CLI、manifest 及既有資料可用。
- 從儲存庫根執行開發驗證，使用獨立候選包留存測試和回復證據。資料庫遷移先備份並驗證還原。版本庫及發行包只收對應來源與交付內容，私人設定、資料、模型、成果和運行環境另存。
- 依本次實際答覆及收據判斷進度。可逆且具證據的工作由宿主與應用程式接續。付費、外傳、發布、清除與私人環境變更依具體內容及現有授權處理。

## 開發宿主與測試

- 以 Codex 與 Claude Code 為主要開發宿主。宿主整合優先涵蓋兩者，專案準則以本檔為準。
- 新功能先在原生 Windows 完成開發與驗證，回歸也只在 Windows 執行。WSL、macOS 與 Linux 的測試延期至使用者明確要求當次跨平台驗證。
- 每次變更累計最多執行 50 個不重複的回歸測例。pytest 以 node ID 計數，參數化項目各算一例，重跑同一例不增加抽樣數。先選涵蓋本次變更與原故障的直接測例，再依風險補足受影響入口、錯誤路徑、共用契約與既有相容性。同風險按 node ID 排序，執行前確認清單與總數，交付時回報範圍與結果。
- 未經使用者對當次整庫測試明確授權，禁止啟動整庫測試，包括透過腳本、CI 或拆批執行。維護文件、既有開發計畫與子樹指引均受本節測試範圍和上限約束。必要驗證超出範圍時，先回報未覆蓋項目，取得授權後再執行。

## 常駐技能

- 每次開啟或恢復 RoutineKeel 專案對話，先確認同版內建的 [routinekeel-internal](skills/routinekeel-internal/SKILL.md)、[mermaid-diagram](skills/mermaid-diagram/SKILL.md)、[documa-evidence](skills/documa-evidence/SKILL.md) 與 [documa-skill-loader](skills/documa-skill-loader/SKILL.md)。操作安裝工作區時，以該環境的 `workflow_design host_contract`（MCP）或 `workflow-design host_contract`（CLI）為準。
- 技能一律使用 Documa Skill Loader。內建技能透過 `workflow_design` 的 `skill_section` 載入指定階段、`mermaid`、`documa` 或 `skill-loader`。工作流專用技能存於該工作流的 `skills/`，依當版附件與步驟載入。缺少來源或 Documa 時回報路徑與卡點，保留已有進度。
- 文件標準讀取方式為 Documa。用本機 Documa MCP 或 CLI 處理文件，再搜尋、讀取所需區塊及保存來源定位。格式不支援或無法取得可用證據時回報原因。

## 工作流交付

- 新建、改版、定稿、補強、驗證、安裝或分享指定工作流時，按常駐技能的入口與階段指引辦理，續作沿原 `work_id` 查狀態。
- 初稿與每次流程變更先展示當版流程並取得確認，再選擇並試測工具。送交前另校閱同版定稿並取得實際答覆。技術缺口由底座與宿主補強，使用者決定流程、交付、風險和必須由本人提供的資料。
- 候選先通過必要驗證，再依原請求交付或接續安裝。以收據分開判斷設計、可執行版本、安裝與品質驗收。停在無法取得的實際前提時，保存原工作證據與下一步。
- 已安裝流程的例行執行先讀該包的指引，透過底座 CLI 或 MCP 執行。設定、領域模型與驗收依實際流程包。一般程式維護使用所屬子樹規則。
- 人類透過宿主啟動的業務案件按正式案件處理。只有使用者明確指定測試或預覽時，才按該範圍執行。必要步驟未就緒時回報受阻、保存原工作及下一步。替代方案須證明符合原品質門檻並取得方案變更確認。

操作與本版欄位見 [宿主對話](workflow_studio/docs/host-conversation.md)及[工作流建置與安裝](flow_base/docs/blueprint-install.md)。
