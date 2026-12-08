# 架構與核心概念

[回技術文件目錄](Technical-Home.md) · [整合與擴充](Integrations.md)

RoutineKeel 以 Python／CPython、uv、SQLite 與 FileLock 為基礎，在本機工作區保存設計與執行資料。日常操作由桌面宿主驅動；使用佇列時，由使用者另行啟動的 Worker 負責領取與執行。

## 元件分工

| 元件 | 責任 | 主要來源位置 |
| --- | --- | --- |
| 桌面宿主 | 取得使用者需求與答覆，展示校閱內容，呼叫本機工具 | MCP／CLI 整合入口 |
| Workflow Studio | 訪談、來源、Graph、版次、校閱、編譯與設計證據 | `workflow_studio/` |
| Flow Base | 能力綁定、資格、建置、安裝、佇列、Run、品質與交付 | `flow_base/` |
| 共享契約與 SDK | Graph、能力、環境、Adapter 等公開資料邊界 | `flow_base/components/workflow_contracts/` |
| Blueprint Media | 共用媒體支援元件 | `flow_base/components/blueprint_media/` |
| 能力元件 | 領域工具與 Adapter，依實際工作需要準備 | `capability_packs/` |
| Documa | 文件索引、證據查詢與技能載入 | 由整包準備，版本依就緒收據 |
| 工作流包 | 領域規則、流程定義、技能與驗收案例 | 安裝工作區的 `workflows/` |

Flow Base 與 Studio 在完整產品中共用準備好的執行環境，但維持不同責任與持久資料。新增領域工作流時，領域模型與驗收規則應放在對應流程或能力元件，透過公開契約接入。

## 識別碼對照

| 名稱 | 代表什麼 | 常見用途 |
| --- | --- | --- |
| `project_id` | Studio 專案 | 重新開啟訪談與來源 |
| `work_id` | 設計、補強及定稿的同一份工作 | 避免缺件或修訂時另起無關案件 |
| `workflow_id@version` | 具版本的可執行工作流 | 指定版本執行、安裝與分享 |
| `import_id` | 一次來源匯入及其校閱 | 恢復 n8n 預覽及對應草案 |
| `case_id` | 受管正式對話案件 | 勾稽使用者事件、計畫與正式交付 |
| `execution_id` | 一次持久佇列提交 | 跨宿主重連查狀態與結果 |
| `run_id` | 一次實際執行紀錄 | 查看事件、品質及成果 |
| `session_id`／`blueprint_session_id` | 對話接續或 Graph 待辦的會話識別 | 查詢待答節點與接續入口 |
| `assessment_id` | 一次品質評估 | 綁定預覽、回饋與修訂 |
| `delivery_id` | 一份正式版本化交付 | 核對具名成果與下載引用 |
| `proposal_id` | 工作流修訂提案 | 接續版本比較及採用 |

同一執行可以因校閱與接續關聯到後續 Run，因此不要假設所有 ID 一對一，也不要自行由名稱推導另一個 ID。使用工具回傳的關聯與下一步。

## 資料與操作邊界

設計資料描述「要做什麼」；環境綁定描述「由哪個已驗證工具來做」；執行與品質收據記錄「實際做了什麼、結果是否合格」。版本、指紋與範圍核對讓這三者能相互追溯。

MCP 入口負責短時間的提交與查詢，Worker 獨立於 MCP。持久性來自本機 SQLite 與檔案紀錄，不是依靠聊天介面保持開啟。外部工具的呼叫、回執與副作用仍需按當次操作對帳。

## 工作區與原始碼

| 路徑 | 內容 |
| --- | --- |
| `flow_base/`、`workflow_studio/` | 產品底座及 Studio |
| `workflows/` | 安裝的工作流；新整包預設為空 |
| `flow_base/share_states/` | 共用狀態與準備／升級相關紀錄 |
| `flow_base/share_logs/` | 啟動及診斷日誌 |
| 各流程的 `outputs/docs/` | 該次工作文件 |
| 各流程的 `outputs/artifacts/` | 實際成果 |
| 原始碼的 `docs/`、`tests/`、`tools/` | 規格、驗證與打包工具 |

原始碼樹與發行包並不完全相同。完整 workspace ZIP 才是使用者安裝入口；原始碼中的範例、候選紀錄或能力元件不應被自動視為已預裝。

## 維護入口

維護前讀取根目錄與受影響子樹的 `AGENTS.md`。目前專案規則指定以 Windows 進行功能與回歸驗證，回歸由指定抽樣器隨機不放回抽取最多 50 個案例；整庫及其他平台驗證需對應當次明確授權。本 Wiki 為文件整理，沒有執行產品回歸。

維護者應讓文件主張對應實際版本與收據。舊測試通過只代表當時候選的結果，不能據此宣稱最新包在所有平台及真實供應商均已驗收。

## 來源

[專案目錄](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/structure.md) · [底座架構](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/architecture.md) · [Studio 架構](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/workflow_studio/docs/architecture.md) · [MCP 佇列](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/mcp-local.md) · [維護指南](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/maintenance.md) · [專案準則](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/AGENTS.md)
