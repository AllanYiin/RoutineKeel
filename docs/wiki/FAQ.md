# FAQ 與疑難排解

[回技術文件目錄](Technical-Home.md) · [快速開始](Getting-Started.md)

適用目前 0.5.7 文件基準。診斷前先保留工作區版本、`work_id`、`execution_id`、`run_id` 或 `error_id`，優先讀取現有狀態，避免重複提交造成另一份工作。

## 安裝後沒有工作流，是不是安裝失敗？

新整包的 `workflows/` 預設為空。完成環境準備後，可由宿主設計工作流，或匯入另行取得的分享包。以就緒收據確認底座與 Studio；是否已有流程則是另一件事。

## 已取得 execution_id，為什麼還沒有 run_id？

`execution_id` 表示工作已入列；Worker 實際領取並開始執行後才建立 `run_id`。先確認 `flow_base/queue_worker.*` 已另外啟動。再次查狀態，確認工作是否離開 `queued`，不要為了催動排隊而重複建立新工作。

## 關閉 Codex 後，工作會繼續嗎？

提交紀錄保存在本機 SQLite。獨立 Worker 仍執行且主機與工具可用時，可以繼續處理；若卡在宿主待辦或需要人回覆，仍須接回對話。重開時用原 ID 查詢，不能只因聊天關閉就判定失敗或成功。

## 已顯示 succeeded，為什麼沒有正式成果？

先看品質與交付狀態。可能仍需人工校閱、必要評估器尚未執行，或成果尚未發布。受管正式案件還需案件與交付收據相符。依 `get_workflow_result` 的問題及下一步處理，直到品質與正式交付各自通過。

## 工具存在，為什麼還說能力不可用？

工具名稱只是其中一項。系統也核對 Provider 版本、具名埠、權限、執行位置、清冊有效期與資格收據。先讀回原工作的綁定缺口；若有 `REBIND_REQUIRED`，保留回傳的執行、會話及重綁工作 ID，沿原案完成預覽與確認。

## n8n JSON 可以預覽，為什麼不能執行？

預覽只代表來源可被靜態讀取。首版可轉換的範圍是指定版本的 Manual Trigger、Edit Fields 與有限 IF 單筆純資料語義。查看診斷中的受阻節點，在同一草案重新設計；可轉換部分仍須經初稿確認、定稿與試做。詳見[支援表](Integrations.md)。

## 為什麼更新後還要重新確認流程圖？

確認與游標綁定當版設計及指紋。修改流程、案例或必要條件後，舊回覆不能直接代表同意新版本。新版會保留仍適用的圖形識別與內容，讓使用者對照改變，再完成當版確認。

## 能完全離線嗎？

已備妥的本機流程可以在其離線條件下執行。首次相依或模型下載、外部模型、雲端服務及對外發布仍可能需要網路。離線準備失敗時先檢查快取是否包含當版鎖定相依，不要把「本機優先」理解為所有功能都無網路需求。

## Token 或費用顯示未知，可以當作零嗎？

不可以。未知表示缺少可信用量來源或結算證據。流程 API 與 Codex 對話用量分列；估算與實收也分列。只有對應收據、期間與合格交付都完整，才能解讀單位成本。

## 更新或升級失敗，要直接覆蓋資料夾嗎？

先區分「工作流套件更新」與「整個工作區升級」。

| 操作 | 處理方式 | 恢復確認 |
| --- | --- | --- |
| 工作流更新 | 使用更新預覽與 plan hash，由底座備份及套用 | 以更新收據查詢、復原或回退；設定及成果保留 |
| 工作區升級 | 停止執行、Worker 與編輯，在新工作區預覽舊來源 | 依原來源及相同 scope hash 接續；回退前核對受影響資料 |

不要在執行中的工作區手動混合不同版本的套件與資料庫。詳細命令見[升級與回復](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/user-guide.md)。

## 如何提供維護者足夠的診斷？

先記下版本、工作識別、症狀與發生階段。請宿主執行唯讀 `doctor`，必要時以 `diagnose <run_id>` 或 `explain-error <error_id>` 查詢。分享前檢視遮罩預覽，選擇必要欄位及新檔案目的地，再匯出。

`DB_BUSY` 或 `unavailable` 表示當時無法可靠讀取部分資料，不直接代表資料已損壞。先保留問題代碼與觀測時間，等工作區穩定後重查。若仍失敗，將已確認的診斷範圍交給維護者，不自行清除資料庫。

## 常見症狀速查

| 症狀 | 先檢查 | 預期確認 |
| --- | --- | --- |
| MCP 無法啟動 | `result.python`、工作區絕對路徑、就緒收據 | 宿主可列出底座工具 |
| 工作一直排隊 | 獨立 Worker 與 `doctor` 觀測 | 原 execution 有領取及 Run |
| 工作等待回覆 | result 中的 pending 與接續入口 | 同版答覆被保存並接續 |
| 工具契約變更 | 清冊與資格、原工作重綁預覽 | 新綁定有效且原待辦可處理 |
| 沒有正式下載 | 品質、案件關聯與交付清單 | 同案 published 成果及有效引用 |
| 文件讀取失敗 | Documa 就緒、格式及解析器 | 有可讀索引或明確格式缺口 |
| 來源匯入變更 | 原始檔指紋與 import report | 新預覽與當版草案相符 |

## 來源

[使用指南](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/user-guide.md) · [MCP 與 Worker](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/mcp-local.md) · [錯誤目錄](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/error-catalog.md) · [已知限制](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/known-issues.md) · [來源匯入與重綁](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/workflow_studio/docs/host-conversation.md)
