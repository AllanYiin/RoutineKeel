# ToolAnything 整合驗證

## 階段收據

| 階段 | 觀察結果 | 證據與限制 |
|---|---|---|
| 0 基準 | Windows 已有 ToolAnything 0.1.0／MCP SDK 2.3.0 的隔離單次安裝、Run 及回執，18 項既有派送與圖形安裝測試通過。 | 基準 RoutineKeel 來源 6b3583e0447a8677a6cbedf56da76e9a056f65bc。產品既有測試包 SHA-256 588fc6e435f43acd3c873c9e2fe94accff1f47d2803f89a6f119ab064ecd9cb7。 |
| 1 選用接入 | Windows 真實 ToolAnything CSV 範例由已安裝工作流取得 2 列、2 欄及 name、qty 標頭。 | Run run_de3b858ea9234a25847b7437ec37d291。資料與工作區隔離。 |
| 2 診斷 | CLI 以原 CAPABILITY_UNAVAILABLE 信封保留 HOST_TOOL_CONTRACT_CHANGED 與 review_rebinding。和真斷線的兩項測試通過，兩者都尚未領取且零工具呼叫。 | tests/test_host_mcp_dispatch.py 的合約漂移／斷線參數案例，恢復後由原待辦取得結果。 |
| 3 單批重用 | Windows 15 項批次及圖形排程定向通過。五項只啟動一個子程序，逐項有回執。重送不增加實際呼叫。 | tests/test_host_mcp_dispatch_batch.py 與 tests/test_graph_scheduler.py。另通過跨單次競態、取消清理、跨工作拒絕與批次上限四項。 |
| 4 跨平台與效能 | 候選 713a3e445ae6c372db5b299456046cac8d4da001d69d6b998ab05e33f1d68750 的 WSL 原生整包安裝、離線重啟、CLI／MCP 與回復通過。已安裝候選實接 ToolAnything 的 CSV Run `run_f85d2077675d4eeabb74f2ff91d62797` 通過。Windows 校驗同一 ZIP，首次環境準備在 600 秒逾時，已改用先前候選的可驗證快取重跑。 | 隔離來源提交 5d9f972b10336955504e18249323b9cca5ef5dc9。WSL 整庫已知既有檔案複製測例逾時，保留證據尚待排除。Windows 開發量測單次五項 11.17 秒、批次五項 4.01 秒，僅為單一開發配對。正式配對等候各平台安裝與整庫。 |
| 5 文件與交付 | 設定方式、停用與量測命令已寫入使用指南。 | 正式候選、原生驗收、採用判定與實際放行證據仍待第 4 階段產生。 |

## 重跑與證據索引

執行 [維護指南](../../maintenance.md#toolanything-整合驗收) 的定向與正式命令，並保留同版候選 ZIP、環境版本與逐樣本資訊。ToolAnything 原始碼封存使用提交 16b9f0f9eb6947540a54594a148f1cd32860e287，原始碼 ZIP SHA-256 為 9c40289d6ee602422cd39920f909fb5801ea30a0c346ecd8247030c8dd6a9aff。

本機階段紀錄位於隔離 ToolAnything PoC 目錄的 goal-stage0-tests.xml、goal-stage1-example、goal-stage2-tests.xml、goal-stage3-retest.xml、goal-stage4-edges-r3.xml 與 development-pair-check/comparison.json。新候選來源包與原生整庫證據保存在 dist/toolanything-devloop。量測報告的 sample_only、fail 與數據缺漏沒有正式放行效力。

續驗依 dist/toolanything-devloop 內 native-logs-v3、windows-logs-v1、windows-installed-v3-offline，以及 windows-comparison-v3.status 和 native-comparison-v3.status。Windows 冷準備逾時的原日誌留在 windows-installed-v3。恢復環境使用同一候選來源與同一 ZIP SHA-256。
