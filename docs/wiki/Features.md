# 已開發功能總覽

[回技術文件目錄](Technical-Home.md) · [版本與限制](Versions-and-Limitations.md)

本頁盤點 2026-12-05 原始碼基準中的功能。**「已實作」表示存在相應程式路徑與操作文件；「已有驗收紀錄」只涵蓋該紀錄指定的候選、環境與案例。** 本次整理沒有重跑這些產品測試，也沒有把舊候選的驗收直接套用至 0.5.7。

## 設計、定稿與改版

| 能力 | 已實作內容 | 使用條件或界線 |
| --- | --- | --- |
| 持久化訪談 | 專案、問題、回答、批次訪談、草案版次與續編 | 使用原專案或工作識別碼接續 |
| Graph 設計 | 具名輸入輸出、穩定節點／連線 ID、分支、匯合與有界迴圈 | 流程仍須符合 Graph 契約及驗證器 |
| Mermaid 校閱 | 初稿與定稿 TD 投影、大圖分頁、繁體中文顯示名稱 | 核准綁定當版圖與章節證據 |
| 流程圖延續修訂 | 保留仍適用的節點、連線識別與相對順序；定稿接入底座步驟 | Mermaid 會自動排版，不保證像素位置固定 |
| 能力與工具規劃 | 比對能力、可信工具清冊、Provider 版本、輸入輸出與權限 | 實際派送前重新查證工具狀態 |
| 同工作補強 | 工具缺口、環境刷新、資格驗證與重綁沿原工作保存 | 流程或授權有實質改變時需重新確認 |
| 隔離試做與定稿 | 候選建置、驗收案例、定稿版本登錄 | 定稿、安裝及正式成果是不同狀態 |
| 工作流演進 | 回饋、修訂提案、版本化案例比較、採用與回退 | 未通過比較時保留原版；歷史成果保留 |

主要依據：[宿主對話](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/workflow_studio/docs/host-conversation.md)、[版本演進](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/workflow-evolution.md)、[工作流定稿測例](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/tests/test_workflow_design.py)。

## 執行、回饋與成果

| 能力 | 已實作內容 | 使用條件或界線 |
| --- | --- | --- |
| CLI／MCP 共用執行 | 同一底座 Service、持久 SQLite 佇列與獨立 Worker | Worker 必須另外啟動 |
| 冪等提交 | 相同提交鍵和規格回原執行識別 | 新一次執行需有相應的新操作意圖 |
| 長任務觀測 | 真實步驟事件、事件分頁、Graph 進度游標、日誌 | 總量未知時呈現活動與耗時 |
| 受控接續 | 檢查點、宿主待辦、重綁及原執行查詢 | 外部效果不明時先對帳，不盲目重送 |
| 取消工作 | 提出取消並查詢終態 | 取消請求送出不等於已停止 |
| 品質評估 | 等值、長度、數值範圍、JSON Schema 及已安裝領域評估器 | 必備評估器缺失會阻擋驗收 |
| 人工校閱 | 接受、拒絕、修正、撤回及具版本回饋 | 回饋綁定當次預覽與評估，不跨版沿用 |
| 版本化交付 | 預覽與正式成果分離、成果清單及雜湊查驗 | 未通過品質的預覽不更新正式成果 |
| 正式對話案件 | 原生使用者事件、`case_id`、計畫與提交收據、下載引用核對 | 需要整合端注入可信事件來源；目標桌面交付仍須個別驗收 |

主要依據：[MCP 與佇列](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/mcp-local.md)、[品質契約](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/graph-quality.md)、[正式交付程式](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/src/flow_base/core/conversation_delivery.py)、[正式交付驗收](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/formal-host-delivery/verification.md)。

## 可攜能力與整合

| 能力 | 已實作內容 | 使用條件或界線 |
| --- | --- | --- |
| 工作流分享與匯入 | 分享 ZIP、來源指紋、技能附件、接收端綁定預覽 | 接收端重新確認工具與權限 |
| Pack／Pattern | 版本化設計與案例、可展開子圖、Pattern 資格與採用 | 參考 Pack 的存在不代表完整產品預裝 |
| 公開 Adapter SDK | 獨立 wheel、entry point、具名 JSON 契約、版本及副作用宣告 | 本機自動發現要求符合離線、零費用與允許副作用等條件 |
| Documa 文件與技能 | 本機文件處理、索引、搜尋、證據讀取及受信技能載入 | 依 Documa、解析器和平台就緒狀態；技能文字不授權外部動作 |
| 動態工作流工具 | 管理者啟停曝光，搜尋、描述、預檢及提交已安裝版本 | 預設固定探索入口；具名清單與受管追加另行選用 |
| n8n 匯入 | 靜態解析、遮蔽預覽、同一匯入 ID 恢復草案，有限子集轉 Graph | 單筆純資料子集；詳見[整合頁](Integrations.md) |
| ToolAnything 接入 | 受信 stdio 工具派送、契約漂移診斷、逐項回執 | 選用獨立工具環境，逐項派送仍為預設 |
| ToolAnything 單批重用 | 同工作、同來源的 2–16 項就緒待辦共用連線 | 本機免費純工具；完整批次採用證據仍待補 |

主要依據：[Pack 與 SDK](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/domain-packs.md)、[動態工具驗收](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/cache-aware-dynamic-tools/verification.md)、[n8n 轉換實作](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/workflow_studio/src/workflow_studio/imports/n8n_graph.py)、[ToolAnything 驗收](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/toolanything-integration/verification.md)。

## 維運、可靠性與成本

| 能力 | 已實作內容 | 使用條件或界線 |
| --- | --- | --- |
| 整包環境準備 | 根目錄啟動器、鎖定相依、共用 Python 環境與就緒收據 | 首次準備通常需網路；離線需要齊備快取 |
| 工作區升級與回復 | 範圍預覽、作用域雜湊、遷移收據與回退 | 先停止執行、Worker 及編輯，再依同範圍操作 |
| 工作流更新 | 套件預檢、備份、保留設定與成果、更新復原 | 執行中或排隊工作會阻擋更新 |
| 唯讀診斷 | `doctor`、排隊年齡、Worker 租約、版本與產品摘要 | 無法可靠讀取時明示 unavailable |
| 工作時間軸 | 從設計、安裝到執行、品質及交付的有界查詢 | 部分來源不可讀時保留缺口與游標 |
| 可攜證據 | 預覽、遮罩／省略欄位、匯出及內容與成果指紋查驗 | 分享前確認實際欄位及目的地 |
| 用量與費用 | 工具派送、純呼叫重用、請求、token、估算與實收分列 | 缺量測維持未知；有結算及合格交付才計單位成本 |
| 效率檢核 | 既有 Run 證據檢查、隔離候選與配對比較 | 局部改善不代表整體採用門檻通過 |

主要依據：[操作與診斷](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/user-guide.md)、[可靠性驗證](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/reliability-and-release/implementation-verification.md)、[效率檢核操作](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/workflow-efficiency-audit/stage6.md)。

## 能力元件不等於隨附成品流程

原始碼保留 Data、課程字幕、短影音等領域 Adapter，以及公開 SDK 範例。它們證明擴充方式及部分處理能力，不能據此宣稱完整產品已預裝所有領域工作流。

例如短影音 Adapter 有對白解析、音軌安排、混音、字幕及格式檢查；正式成片仍要求對應外部供應商的可信綁定、資格回執及逐項審看。來源：[能力元件目錄](https://github.com/AllanYiin/RoutineKeel/tree/5b04618bf71dedc5dc13ec0a6e78443b48177f34/capability_packs)、[短影音驗收說明](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/capability_packs/short_video_adapter/README.md)。
