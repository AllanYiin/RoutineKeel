# flow_base 準則

- 底座持有通用執行契約。CLI 與 MCP stdio 共用 `WorkflowService`，正式執行走既有執行器及 SQLite 佇列。由使用者啟動本機 Worker。
- 透過 manifest 與 Adapter 派送，底座保持獨立於任何領域模型或審核政策。輸入、輸出、快取及版本相容，每次實際執行建立新的 `run_id`。
- 驗證政策維持工具資格、IR、wheel RECORD、隔離載入及安裝前重驗一致。改動 [components/workflow_contracts/](components/workflow_contracts/) 時一併驗證 Studio 與底座隔離環境。品質驗收與可執行資格用各自的證據表達。
- `REBIND_REQUIRED` 沿原 `session_id`、Run 及 `rebind_work_id` 處理。外部操作已被領取而結果不明時，先查原回執。
- 文件解析、索引、查詢及區塊讀取使用本機 Documa。技能使用 Documa Skill Loader，受管理的外部技能依工作流 `skills/` 或宿主已配置的受信目錄及能力綁定載入。
- 啟動器維持既有 APSM 擴充與一鍵進入流程。驗證 uv 執行檔可用，保留非互動命令輸出。結構化錯誤僅記必要診斷並遮罩已知金鑰。
- 產物預設交由目前流程工作資料夾管理。底座維護報告及索引。交付腳本按需建立，由適用授權決定執行。

| 依據 | 路徑 |
| --- | --- |
| 底座規格與啟動器 | [specs/requirements.md](specs/requirements.md) |
| CLI 與宿主操作 | [specs/agent-operation.md](specs/agent-operation.md) |
| 工作流建置與收據 | [docs/blueprint-install.md](docs/blueprint-install.md) |
| 開發驗證及候選打包 | [../docs/maintenance.md](../docs/maintenance.md) |
