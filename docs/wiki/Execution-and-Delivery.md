# 執行、驗收與交付

[回技術文件目錄](Technical-Home.md) · [架構與識別碼](Architecture.md) · [FAQ](FAQ.md)

前置條件是已有可執行的定稿版本、有效的必要工具綁定、可使用的輸入，以及已啟動的獨立 Worker（佇列模式）。本頁說明提交後如何判斷工作進度、處理校閱與確認正式成果。

## 提交前先看計畫

指定工作流及版本，核對輸入、可用工具、權限與成果位置。MCP 的基本順序是 `plan_workflow`、`submit_workflow`，再用 `get_workflow_status` 和 `get_workflow_result` 查詢。

相同 `idempotency_key` 與相同規格重送會回原 `execution_id`，避免因連線重試產生另一份工作。需要明確重做時，依宿主提供的新操作流程處理。

## 三種狀態分別看

| 要回答的問題 | 主要狀態 | 如何理解 |
| --- | --- | --- |
| 程序是否處理完成？ | 執行狀態，例如 `queued`、`succeeded` | `queued` 尚未執行；`succeeded` 仍不等於成果合格 |
| 結果是否符合要求？ | 品質狀態，例如 `review_required`、`accepted` | 必要評估器與人工校閱各依品質契約判定 |
| 是否已成為正式成果？ | 交付狀態，例如 `withheld`、`published` | 正式交付需符合版本化成果與相關收據條件 |

請以回傳欄位與當版操作文件為準。不同入口的公開狀態名稱可能不同，不能把某個單一成功訊息當成所有階段完成。

## 查進度與接續

- **排隊中：** 保存 `execution_id`。Worker 領取後才建立 `run_id`。
- **執行中：** 查看實際步驟事件及已完成節點。可計算總量時才顯示百分比，否則顯示活動與耗時。
- **等待校閱：** 閱讀當版問題及成果，在原對話回覆；宿主依 `blueprint_session_id` 和對應操作續接。
- **連線中斷：** 重開宿主後，提供原執行或工作識別碼，先讀回狀態，再決定下一步。
- **要求取消：** 提出取消後持續確認，直到終態顯示已停止。已送出的外部動作仍需對帳。

關閉宿主不會清除 SQLite 中的入列紀錄，但能否繼續執行仍取決於獨立 Worker、主機、必要工具及當前節點條件。重新開啟 Worker 可以繼續領取待辦；不保證任意中斷都能從原指令位置接回。

## 品質判定與修正

Graph 的品質契約可引用具名、版本化評估器。底座提供等值、長度、數值範圍與 JSON Schema 檢查；領域評估器則需實際安裝並取得相應核准。必備評估器缺失會留下 `not_run` 並阻擋驗收。

`workflow_quality` 的預覽提供具名成果、量測、指紋與預覽識別碼。使用者可接受、拒絕、修正或撤回回饋；每次回覆綁定評估、預覽及版次。修正後產生新版本並重新評估，舊成果與舊回饋保留。

若只需要改這次交付，沿當次成果修正；若要改以後每次的處理方式，走[工作流改版](Workflow-Design.md)與案例比較。

## 正式對話交付

受管正式案件把原生使用者事件、`case_id`、計畫指紋與實際提交綁在一起。必要能力、可信供應商或授權缺失時，保留原案並停止派送。明示試作使用另建案件，避免混入正式案件證據。

目前正式交付程式會核對：

1. 有可驗證的案件及提交關聯。
2. 執行狀態為 `succeeded`。
3. 品質結果為 `accepted`，交付狀態為 `published`。
4. 成果屬於同一正式交付清單，下載時路徑與檔案指紋仍相符。

符合條件才提供 `routinekeel://deliveries/...` 形式的正式引用。這是宿主整合引用，不能假設一般瀏覽器可直接開啟；目標桌面宿主仍需驗收將引用轉為正式回覆與下載的完整操作。

## 成果與診斷在哪裡

每個流程的 `outputs/` 保存執行輸出；`docs/` 保存該次工作文件，`artifacts/` 保存實際成果。正式版依交付清單與版本紀錄判斷，不能只取某個「最新修改」檔案。

維護者可透過 `doctor` 檢視工作區，以 `workflow-timeline` 查設計到成果的時間軸。遇錯時保存 `run_id` 或 `error_id`，再用 `diagnose`、`explain-error` 查詢。診斷匯出先檢視遮罩後預覽，核對目的地後才寫入，不會自動上傳。

## 用量與費用怎麼看

| 項目 | 計量原則 |
| --- | --- |
| 流程直接 API 用量 | 依流程取得的請求收據記錄 |
| Codex 對話用量 | 需明確綁定 Session 紀錄或宿主通知；無來源時未知 |
| 工具派送與重用 | 實際派送與合格純呼叫重用分列 |
| 估算與實收 | 分開記錄，不把設定費率的估算當成帳單 |
| 每個合格交付的成本 | 必須有結算與已發布合格交付證據；缺少時不可計 |

對話累計不等於單次工作的新增量。已快取輸入包含於輸入總量，推理輸出包含於輸出總量，不重複加總。沒有新收據不代表免費。

## 來源

[佇列與用量](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/mcp-local.md) · [品質與回饋](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/graph-quality.md) · [正式交付核對程式](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/src/flow_base/core/conversation_delivery.py) · [診斷與退出碼](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/error-catalog.md)
