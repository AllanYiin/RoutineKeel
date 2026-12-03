# flow_base 執行準則

## 常駐技能

- 每次開啟或恢復 RoutineKeel 專案或獨立流程對話，先透過 MCP `workflow_design`（`operation="host_contract"`）或 CLI `workflow-design host_contract` 確認本版的[工作流交付技能](skills/routinekeel-internal/SKILL.md)、[Mermaid 技能](skills/mermaid-diagram/SKILL.md)、[Documa 文件技能](skills/documa-evidence/SKILL.md)及[技能載入指引](skills/documa-skill-loader/SKILL.md)。
- 技能一律使用 Documa Skill Loader。用 `skill_section` 載入指定階段、`mermaid`、`documa` 或 `skill-loader`。工作流專用技能從該流程的 `skills/` 依步驟載入。來源或 Documa 缺失時回報卡點並保留原工作。
- 文件標準讀取方式為 Documa。透過本機 Documa MCP 或 CLI 處理、搜尋及讀取所需區塊，保存來源定位。格式不支援或證據缺失時回報原因。

## 執行與交付

- 已安裝流程先讀目標 `AGENTS.md`、`flow.json` 及 `README.md`，按 `catalog → plan → run` 或等效 MCP 入口執行。使用本工作區的工具及已宣告能力，依已核對的資料與設定執行。
- 從目前流程存取必要的共用底座、狀態與日誌。共用工作區可服務各自獨立的對話專案。
- 人類透過宿主啟動的業務案件按正式案件處理。只有使用者明確指定測試或預覽時，才按該範圍執行。必要步驟未就緒時回報受阻、保存原工作及下一步。替代方案須證明符合原品質門檻並取得方案變更確認。
- 沿同一工作使用實際版本、核准範圍及收據。正式執行用生命週期事件及報告回報進度和結果。外部操作結果不明時先查原回執。

命令與復原細節見 [agent-operation.md](agent-operation.md)及[blueprint-install.md](blueprint-install.md)。
