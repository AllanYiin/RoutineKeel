# 批次能力綁定驗收紀錄

## 當前驗收狀態

原生 Windows 候選整包已驗。固定 50 案首跑為 48 通過、1 跳過、1 失敗。失敗測例以同一個 `ZipInfo` 同時讀寫兩份封存，寫入時改動原 ZIP 的標頭位置。測具已改為寫入副本，待原清單重驗。

定向測試選入了一個會展開為兩項的參數化測例，因此實際執行 21 個定向 node ID。與 50 個固定抽樣 node ID 無重疊，合計 71 個，原核准上限為 70。額度與原清單重播仍待確認。本紀錄的局部證據不具整體放行效力。 [範圍與案例對帳](../../../dist/batched-capability-binding/stage7/case-accounting.json)

## 階段對帳

| 項目 | 已取得的證據 | 續作 |
| --- | --- | --- |
| Stage 0 基線 | 凍結現用開發 tree、正式 0.6.0 參照、鎖檔指紋、固定抽樣清單、合成驗收範圍與量測門檻。 | 重播使用相同清單與種子。 [基線清冊](../../../dist/batched-capability-binding/stage0/baseline-manifest.json) |
| BB-01／BB-02 清冊、分頁與準備 | 同輪本機枚舉 1／8／32 項都只做一次；分頁、局部結果、MCP 來源變更後重用仍有效的來源，以及兩個缺口共享準備的測例已通過。 | 隨本輪原清單驗證其餘相容範圍。 [輪次測試](../../../dist/batched-capability-binding/stage1/targeted.xml) · [準備測試](../../../dist/batched-capability-binding/stage2/targeted.xml) · [來源重查](../../../dist/batched-capability-binding/stage2/refresh.xml) |
| BB-03 判定與資格相容 | 前檢及鎖定提交的配對判定一致。同輪與不同來源的工具鏈材料均有隔離驗證。 | 正式放行依完整回歸結果。 [資格與候選測試](../../../dist/batched-capability-binding/stage4/targeted.xml) |
| BB-04／BB-05 有界派送與同版回填 | 已驗證就緒工作補位、共享寫入排他、租約過期與不重送、另一組等待核准、逐項範圍及選擇回填。 | 原清單重驗後一起核對。 [派送測試](../../../dist/batched-capability-binding/stage2/targeted.xml) · [校閱測試](../../../dist/batched-capability-binding/stage3/targeted.xml) |
| BB-06 能力類別 | 既有接線測試和本輪定向驗證已留存。A2A 使用合成卡片、技能、權限與任務回執。 | 真實代理接線屬後續階段。 [類型矩陣](../../../dist/batched-capability-binding/stage4/coverage-matrix.json) · [A2A 測例](../../../dist/batched-capability-binding/stage5/targeted.xml) |
| BB-07／BB-09 一致性、回退及包內預檢 | Windows 整包通過啟動、重啟、CLI／MCP、校閱、Studio Streaming 及升級回退。包內八項預檢在原路徑掃描八次，選用批次後掃描一次，判定指紋相同。 | 沿候選自己的收據查驗。 [整包收據](../../../dist/rkbbw/receipt.json) · [包內批次驗證](../../../dist/batched-capability-binding/stage7/packaged-batch-proof.json) |
| BB-08 效能採用 | 前檢六組及鎖定提交冷暖測例，各組皆有 40 對與相符的配對判定。暖提交通過本組門檻，冷提交及前檢 A/A 校準未過。 | 保留原預設，批次由 `ROUTINEKEEL_BINDING_BATCH_ENABLED=1` 明確啟用。 [前檢量測](../../../dist/batched-capability-binding/stage6/windows-pairs.json) · [提交量測](../../../dist/batched-capability-binding/stage6/windows-commit-pairs.json) |
| Stage 7／8 最終回歸與交接 | 候選已封裝，與包內改動相符。 | 固定抽樣重驗及最終交接待本輪額度確認。 [候選檔案](../../../dist/candidate-rk-batched-capability-binding-v1/release/RoutineKeel-workspace-0.5.7.zip) · [打包來源](../../../dist/batched-capability-binding/stage7/packaged-source.json) |

冷、暖的鎖定提交 p50 分別是 4,894.42 → 1,440.97 ms 與 72.70 → 39.31 ms。冷組 A/A 差值 p95 為 644.16 ms，超過 257.49 ms 門檻。暖組為 10.05 ms，低於 20 ms 門檻。候選 SHA-256 為 `3f6b3468f561ea0a516718ddc6d3513b922a6595d51f7c8045597a1232f10946`，沿現用工作樹的 0.5.7 包版號。
