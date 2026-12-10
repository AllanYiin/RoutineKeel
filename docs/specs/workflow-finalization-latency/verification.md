# 定稿、首次安裝與能力補強驗證

2026-12-09 在原生 Windows 隔離工作區驗證。R2 候選 ZIP 通過清冊、啟動器雜湊及套件來源核對，SHA-256 為 `7634d6d23e3cee34bdd6d9ca752be5ee2c12f09cae566013a2bf435c36e28c55`。Windows 原生啟動、離線重啟、MCP、Studio 串流、升級和回退均通過。整包首次安裝四案均已取得收據。固定樣本在短路徑重跑有 49 案通過，原清單中唯一跳過項目另以本機模型補驗通過。 [候選清冊](../../../dist/candidate-workflow-finalization-latency-r2/release/versions.json) · [原生產品收據](../../../dist/rkfl2/receipt.json) · [最終對帳](../../../dist/workflow-finalization-latency-devloop/stage-5/r2-final-audit.json)

| 規格 | 已取得的證據 |
| --- | --- |
| WF-01 快速受理及安裝回執 | R2 整包在冷、暖、缺工具、背景驗證未啟動四個案例分別於 23.179、36.835、24.313、25.073 秒提交首次安裝回執。冷案正式輸出相符，缺工具案例由佇列擋下，背景驗證未啟動的版本也拒絕正式執行。前三案從底座受理到 CLI 回覆為 4.138、7.434、3.828 秒，暖案高於建議的 5 秒目標。 [整包工作流驗收](../../../dist/workflow-finalization-latency-devloop/stage-5/packaged-workflow-acceptance.json) · [背景驗證未啟動的安裝](../../../dist/workflow-finalization-latency-devloop/stage-5/packaged-r2-qualification-offline/qualification-offline.json) · [同版啟用](../../../dist/workflow-finalization-latency-devloop/stage-3/activation-e2e/smoke.json) |
| WF-02 時限與續作 | 模擬時鐘檢查 599、600、601 秒、缺回執、重送與舊收據重播。舊案初始受理時間沿用封存的核准時間，保留逾期事實。 [時限邊界](../../../dist/workflow-finalization-latency-devloop/stage-1/deadline-boundary.json) · [原案重播](../../../dist/workflow-finalization-latency-devloop/stage-5/classroom-replay/smoke.json) |
| WF-03 並行與依賴 | 確認 `foreach` 的作業時間可重疊、同一準備只做一次、依賴失敗只阻下游。實際 CSV Adapter 的兩項通過及一項預期失敗在重查時沿用原世代結果。原生準備程序另外驗證有界逾時、授權撤回與範圍漂移。 [並行](../../../dist/workflow-finalization-latency-devloop/stage-2/overlap/smoke.json) · [資格重查](../../../dist/workflow-finalization-latency-devloop/stage-2/portable-e2e/smoke.json) · [正式 Run 資源優先及過期租約](../../../dist/workflow-finalization-latency-devloop/stage-2/authority/smoke.json) · [準備程序](../../../dist/workflow-finalization-latency-devloop/stage-5/guarded-preparation-r2/smoke.json) |
| WF-04 失敗、重送與復原 | Worker 無法啟動時原定稿可續作。安裝目錄切換後中斷，沿原意圖恢復同一套件並提交唯一的安裝回執。 [Worker 復原](../../../dist/workflow-finalization-latency-devloop/stage-1/worker-recovery/smoke.json) · [安裝復原](../../../dist/workflow-finalization-latency-devloop/stage-5/install-interruption/smoke.json) |
| WF-05 執行擋點與套件完整性 | 待補強的版本確實在安裝清冊。CLI、佇列、直接執行與動態工具先回工作流未就緒，Run 計數維持為零。破損套件及遭竄改的啟用計畫遭拒絕。 [正式入口](../../../dist/workflow-finalization-latency-devloop/stage-3/pending-execution-guard.json) · [動態工具](../../../dist/workflow-finalization-latency-devloop/stage-5/dynamic-pending-gate.json) · [損毀候選](../../../dist/workflow-finalization-latency-devloop/stage-5/pending-package-integrity.json) |
| WF-06 校閱與查詢 | MCP 一次取回同版摘要、Mermaid、章節及送交指紋，觀測為 0.437 秒。原章節查詢與唯讀行為相容。R2 整包的 Studio 串流及中斷回報通過。以四個已領取的補強槽模擬配額滿載，第五項未能領取。定稿回覆 0.846 秒，只讀狀態 0.657 秒。本頁保留暖案 7.434 秒的觀測。 [定稿校閱](../../../dist/workflow-finalization-latency-devloop/stage-4/review-bundle.json) · [配額滿載](../../../dist/workflow-finalization-latency-devloop/stage-5/r2-quota-load/quota-timing.json) · [原生產品收據](../../../dist/rkfl2/receipt.json) |
| WF-07 課堂字幕原案 | 以原封存來源、原核准與同一 `work_id` 重播，保留七份相符的通過證據以及安裝後驗收選擇。從隔離續作到查得新安裝約 209 秒，原本的定稿逾期沒有重設。真實錄影品質仍待授權片段，隔離環境未配置正式課堂工具。 [原案重播](../../../dist/workflow-finalization-latency-devloop/stage-5/classroom-replay/smoke.json) |
| WF-08 Windows 整包與回歸 | R2 底座及 Studio wheel 已逐檔對照來源。Windows x64 原生啟動、離線重啟及升級回退已驗。由 1,909 個 node ID 固定抽取 50 個，種子為 `15817410962357282153`。首輪發生 Windows 暫存存取及 Studio 子程序逾時。改用短路徑重跑後，底座 31 通過、1 跳過，Studio 18 通過。跳過項目以本機 `gemma4:e2b` 單獨補驗通過，取得兩次模型呼叫回執。合計 50 個不重複案例各有通過證據。 [來源核對](../../../dist/workflow-finalization-latency-devloop/stage-5/r2-wheel-source-audit.json) · [抽樣清單](../../../dist/workflow-finalization-latency-devloop/stage-0/sample.json) · [短路徑重跑](../../../dist/workflow-finalization-latency-devloop/stage-5/windows-sampled-r2-short/summary.json) · [本機模型補驗](../../../dist/workflow-finalization-latency-devloop/stage-5/sample-local-model.xml) |

WF-07 的原案重播在程式開發工作區的獨立副本進行。授權錄影的語音轉錄、波形對時及字幕清稿品質需要各自的實跑證據。整包測試、回歸及句段品質各以自己的收據判定。[逐項驗收索引](../../../dist/workflow-finalization-latency-devloop/stage-5/acceptance-audit.json)

## 使用候選與回復

使用通過清冊檢查的 [R2 候選 ZIP](../../../dist/candidate-workflow-finalization-latency-r2/release/RoutineKeel-workspace-0.5.7.zip)。在獨立工作區解壓並執行 `start.ps1 --prepare-only`。用 `workflow-design status --work-id <work_id>` 查看安裝或待補強狀態。既有已核准首次安裝的舊案以 `advance` 接續原工作和核准時間。

正式工作區的產品升級依預覽範圍執行，回復使用該次升級識別碼與回復範圍雜湊。本輪驗收已在隔離工作區實際驗證升級、同請求重送、錯誤回復範圍的拒絕及回退。 [正式操作指引](../../../flow_base/docs/user-guide.md) · [原生回復收據](../../../dist/rkfl2/receipt.json) · [維護與驗收](../../maintenance.md)
