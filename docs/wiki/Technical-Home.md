# RoutineKeel 技術文件

[切換至一般使用指南](Home.md)

**在熟悉的桌面對話裡，把日常任務變成可設計、可執行、可追蹤、可驗收及持續改版的本機優先工作流。**

RoutineKeel 將一套反覆使用的工作方法，保存為具版本、輸入輸出契約與驗收條件的工作流。使用者透過 Codex 或 Claude Code 等桌面宿主提出任務；Workflow Studio 協助訪談、流程設計與定稿；Flow Base 負責工具綁定、資格驗證、執行、品質判定及成果管理。

這份 Wiki 主要寫給想理解產品、開始使用工作流，以及替團隊維護或擴充流程的人。以產品說明為主，操作指南與技術參考分頁提供。

> 文件基準：2026-12-05（Asia/Taipei），原始碼 `main` 的 `5b04618bf71dedc5dc13ec0a6e78443b48177f34`；最新查得發行為 **0.5.7**。功能實作、特定候選驗收與正式產品發行是不同證據，詳見[版本與限制](Versions-and-Limitations.md)。本次文件整理未重新執行產品驗收。

## 從哪裡開始

| 你的目的 | 建議閱讀 |
| --- | --- |
| 判斷 RoutineKeel 是否適合自己的工作 | [產品定位與適用情境](Product-Positioning.md) |
| 查詢目前已開發的能力與條件 | [已開發功能總覽](Features.md) |
| 安裝並完成第一個工作 | [快速開始](Getting-Started.md) |
| 把工作方法設計成可重用流程 | [工作流設計與定稿](Workflow-Design.md) |
| 查進度、處理校閱、取得正式成果 | [執行、驗收與交付](Execution-and-Delivery.md) |
| 接宿主、匯入 n8n、開發 Adapter | [整合與擴充](Integrations.md) |
| 理解元件、資料與識別碼 | [架構與核心概念](Architecture.md) |
| 確認版本、平台及未完成範圍 | [版本與限制](Versions-and-Limitations.md) |
| 排除常見操作問題 | [FAQ 與疑難排解](FAQ.md) |

## 產品的三個核心工作

| 工作 | 使用者可以怎麼說 | 系統保存什麼 |
| --- | --- | --- |
| 設計 | 「每次輸入都要保留原文、產生大寫版本，交付前讓我看一次。」 | 訪談、Graph、當版確認、能力綁定與驗收案例 |
| 執行 | 「用剛定稿的版本處理 Gear。」 | 提交識別、步驟事件、Run、成果、品質及交付收據 |
| 改進 | 「這次空白輸入的處理不對，請修正以後的流程。」 | 回饋、候選版、案例比較、採用與回退紀錄 |

使用者可以先指定 `workflow_id@version` 執行已定稿版本，也可以將它安裝到日常工作流清單。分享時匯出流程定義與允許分享的技能，接收端再依自己的工具和環境完成綁定與驗證。

## 開始使用前要知道

- 完整產品包提供設計與執行底座，初始 `workflows/` 為空；領域工作流另行建立或匯入。
- 本機優先代表工作與狀態以本機工作區為中心。首次準備相依、下載模型，以及使用外部服務時，仍可能需要網路。
- MCP 提交成功只代表已入列；獨立 Worker 領取後才開始執行。
- 「執行完成」、「品質通過」與「正式交付」分別判定。預覽檔不能直接當成正式成果。
- 工具、模型或環境變更後可能需要重新驗證；外部副作用不明時先核對原收據。

## 專案入口與來源

[GitHub 專案](https://github.com/AllanYiin/RoutineKeel) · [Releases](https://github.com/AllanYiin/RoutineKeel/releases) · [原始碼 README](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/README.md) · [使用指南](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/user-guide.md)

程式碼授權採 MIT，詳見 [LICENSE](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/LICENSE)。
