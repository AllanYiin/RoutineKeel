# RoutineKeel 效率檢核本機候選

本操作指引適用於 `workflow-efficiency-audit-stage6`。它涵蓋本機檢核、候選比較、安裝與回復。以本資料夾的 [驗證紀錄](verification.md) 核對實測平台、案例及尚待觀測的項目。

## 目標與前置條件

從儲存庫根目錄讀取 `dist/candidate-workflow-efficiency-audit-stage6/release/versions.json` 與 `SHA256SUMS`。完整 ZIP 內含底座及 Studio，範例流程在 `examples/workflows/`。分裝 ZIP 可部署到自己的隔離工作區。維持原工作區、前版 ZIP 及對應的 SQLite 備份，讓候選和原版可以分開執行。

```powershell
Get-FileHash 'dist/candidate-workflow-efficiency-audit-stage6/release/RoutineKeel-workspace-0.3.0.zip' -Algorithm SHA256
Get-Content 'dist/candidate-workflow-efficiency-audit-stage6/release/SHA256SUMS'
```

完整包中解壓出的目錄是 `RoutineKeel`。照包內 `AGENTS.md` 啟用底座。離線重跑前，先準備對應版本的 Python 套件快取。測試工作區以完整包或同一次建置的分裝包為準，避免混用不同候選的 Runtime、Studio 或共用合約。

## 查閱原工作

在已啟用底座的 Python 環境執行下列命令。以實際的工作區與識別碼替換引數。

```powershell
python -m flow_base --workspace $workspace efficiency inspect --run $runId
python -m flow_base --workspace $workspace efficiency inspect --run $runId --node $nodePath
python -m flow_base --workspace $workspace efficiency inspect --work $workId
python -m flow_base --workspace $workspace efficiency pending-dispatches
```

MCP 的對等工具是 `efficiency_inspect` 與 `efficiency_pending_dispatches`。先讀 `assessment.findings` 的判定和證據，再依節點回查用量、品質及外部收據。`needs_evidence` 表示資料不足，`blocked` 應依所列硬性條件處理。待對帳的派送保留原請求識別碼。確認原請求結果後，沿原工作續作。

## 候選比較與採用流程

1. 從原 Run 找到具名修正的 `finding_ref`，以 CLI `workflow-evolution` 或 MCP `workflow_evolution` 的 `prepare_efficiency` 建立候選。提供同一次證據的 `node_path`、`expected_version`、`request_id` 和具名 `action`。支援的動作與比較門檻見 [候選與採用](stage3.md)。
2. 對同一提案執行 `compare`。保留原驗收案例、此次缺陷和獨立案例。先看品質與合約，再檢視可比的用量、成品數和耗時。只有預設品質門檻與必要限制均通過，且比較指紋仍與候選相符時，才進入採用。
3. 已安裝流程用同一比較指紋取得真人確認，再執行 `activate`。首次安裝用 `resolve-blueprint --offline` 查可用綁定，以 `install-workflow` 的試做回執核對候選，依原工作續接安裝。

```powershell
python -m flow_base --workspace $workspace workflow-evolution $runId prepare_efficiency --payload $prepareJson
python -m flow_base --workspace $workspace workflow-evolution $runId compare --payload $compareJson
python -m flow_base --workspace $workspace resolve-blueprint --draft-id $draftId --offline
```

固定資料轉送、內建純工具和可依原順序接回的集合查詢可做隔離比較。需要語義判斷、人審或會發生外部副作用的節點，沿既有流程的確認與對帳機制運作。供應商回報、費率估算和本機運算各自列在報告；合格交付數為零時單位成本留空。

| 納入方式 | 適用情況 |
| --- | --- |
| 在底座提供收據和檢核 | 已有 Run、派送與結算識別碼，能先查證據再決定要改哪一步。適合優先納入。 |
| 在特定流程試做確定性替代、原生合批或純結果共用 | 前置資料齊備，且隔離比較能核對每個具名結果、原順序和品質。核准後按版本採用。 |
| 保留待觀測 | 缺真實費用或硬體資料，或目前候選的品質、延遲未達門檻。保留原流程，等同條件證據補齊再比較。 |

## 驗證結果與故障排除

`versions.json` 和 `SHA256SUMS` 的 SHA-256 應與 ZIP 相符。若安裝前檢查找不到綁定，先在同一草稿重查已安裝的工具和資格。若試做條件失敗，從 `verification.json` 查失敗案例。比較指紋改變時，重做比較並核對同一次候選，原確認不再適用。

## 回復與待驗

尚未採用的候選可在原提案執行 `reject`。已採用的候選用同一提案、目前修訂及回復確認執行 `rollback`。回復後重新查看同一工作，核對流程版本、既有成果和待對帳紀錄。若需回到舊資料庫，在獨立工作區從對應的 SQLite 備份還原，先檢查資料完整性和舊成果，再確認要使用的套件版本。

現有 Windows CUDA 證據限合成短音訊與舊檢查點續跑。正式長片、macOS 原生、外部服務實收與正式採用仍需對應環境的證據。暫置的模型等值、例外欄位格式、Gemma 視覺及字幕品質，以及小型跨迭代效能負例，均可回查原判準。見 [4C](stage4c.md) 與 [4D](stage4d.md#迴圈止損與純計算共用)。
