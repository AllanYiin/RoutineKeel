# Paradoxism 整合驗收

2026-12-07 的原生 Windows 整合候選使用 RoutineKeel 0.5.7 candidate 管道。ZIP SHA-256 為 `3d9f41246a4ea6e9c0393003d85863716a2840f2ad1d98da39c6dac3b6ab3106`。先依固定來源 `2b1fbfe` 核對 Paradoxism 六種集合模式，再將它們納入 Graph 2.4 的選用執行契約。

| 最終驗收 | 觀察結果 |
| --- | --- |
| 固定隨機回歸 | 執行原種子 `13097133378269093319` 的原 50 案，未重新選樣。 |
| 定向驗證 | 30 案補驗中有 1 案已在固定樣本，同一候選共執行 79 個不重複 node ID。77 通過，2 依環境條件跳過，0 失敗。 |
| 集合工作流 | 以單一工作流覆蓋逐項、轉換、篩選、組合、分支及累計。隔離試做、安裝、執行和成果核對通過。通過具名品質規則時提交正式結果，未通過時保留預覽。再以整包所安裝的 Python 與底座重播相同案例。 |
| 品質與授權 | 欄位選擇和來源匯入沿原草稿確認。替身模型檢查分段串流、巢狀輸出、缺用量及失敗時保留成果。 |
| Windows 完整產品包 | 空快取回報可處理的缺件，已鎖定的快取可離線準備並離線重啟，CLI／MCP、工作流設計確認、Studio 串流和升級復原均完成。 |
| 並行採用 | 首批候選完成冷、暖各 40 對有效 A/B。兩組 A/A 噪音超標，並行維持選用。 |

保留早期分支重試在限速等待時提前合流的失敗紀錄。最終版已更新完成計數，並用同一測例固定重現限速等待後再重跑。第一次完整產品安裝的路徑過長，之後以短路徑、原鎖定套件快取完成同一原生 Windows 驗收。

## 本機證據

- [最終整合回歸收據](../../../dist/paradoxism-integration/stage10-208c8945/approved-r3/integration-receipt.json)
- [完整產品包](../../../dist/candidate-paradoxism-integration-208c8945-r3/release/RoutineKeel-workspace-0.5.7.zip) · [Windows 整包驗收收據](../../../dist/rkp10w/receipt.json) · [包內六模式實跑](../../../dist/rkp10m/receipt.json)
- [首批品質與正式交付](../../../dist/paradoxism-integration/stage4-208c8945/quality-acceptance.json) · [首批效能判定](../../../dist/paradoxism-integration/stage4-208c8945/windows-efficiency/ac6-receipt.json)
- [審查、修訂與回審範本](quality-template.md) · [文件取證與語意步驟觀測](evidence-template.md) · [集合操作指南](usage.md)

與環境相關的跳過項目：

- `test_missing_base_explains_layout_without_creating_private_environment` — POSIX sh is required
- `test_cli_roundtrip_from_real_local_ollama[True-peer.echo]` — local model integration opt-in

## 使用與回復

新設計可用 `workflow_design` 經校閱、隔離試做及安裝。限制新集合派送時，設 `ROUTINEKEEL_COLLECTION_EXECUTION_DISABLED=1`，沿原工作核對已領取項目及回執。既有已安裝版本依原更新收據回復，完整工作區依[升級與復原流程](../../maintenance.md)備份並確認範圍。需要切回舊版 Runtime 時，先保留新工作的版本與證據，以相容版本接續未結案的 Graph 2.4 工作。

封裝通道為本機 candidate。範本是儲存庫的設計來源。真實付費模型、外部服務驗收及正式發布依各案既有授權處理。
