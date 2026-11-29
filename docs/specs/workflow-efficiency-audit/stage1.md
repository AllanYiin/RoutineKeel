# Stage 1　效率收據與檢核

## 已驗證的端點與資料

- `efficiency inspect --run ID` 及 `efficiency_inspect` 透過同一個 WorkflowService 查 Run。`--node PATH` 與 `--attempt ID` 分別指定 Graph 節點及發生的 Step Attempt。設計及補強工作使用 `--work ID`，回傳已保存的資格收據。
- 已登記 API 收據按請求識別與結算狀態重播。晚到的結算保留當前已知值，重複紀錄只計一次，部分用量保留缺件。推理 token 和快取相關數值各有欄位。按配置費率的估算與待結算預留分欄，供應商實收維持未知。
- Codex 對話差值、Graph 節點值與已登記 API 分別呈現。Graph 投影保留節點、分批量、模型回合、工具提交及供應商請求的原始歸屬。未回報內部計量的工具保持未知。
- Worker 收據以 Flight Recorder 的 Run、Attempt、Span 及 Graph 節點關聯裝置與程序耗時。完全命中時，裝置判定為不適用。字幕保留本次實跑區段、人聲分離階段、快取命中的歷史指紋及原本的品質契約。

第三方 MCP 可在工具結果的 `_meta["routinekeel/usage"]` 提供 `schema_version=1`、`coverage` 和 `requests`。每筆需要 `request_id`、`settlement_state`，並可附 `item_id`、`provider`、`model_version` 及計量 `usage`。同一請求多次更新時使用正整數 `sequence` 和 `measurement`（`delta` 或 `cumulative`），以最後的已結算累計或相連增量為準。工作區只保留關聯指紋與計量欄位。只有工具明示 `coverage="complete"` 且清單完整可核對時才顯示該工具請求總數，來源標記為工具回報。

`ROUTINEKEEL_EFFICIENCY_COLLECTION=0` 可做停用收據採集的對照。基礎事件和原工作流成果仍由既有路徑寫入。

## 收集開銷

執行 `stage1_benchmark.py --output dist/workflow-efficiency-audit/stage1/paired-observation-cost.json`。冷態和暖態各 7 組交錯配對，輸出指紋逐組相同。受控 CPU 子程序及直接 API 收據測具的冷態中位額外耗時 26.478 ms，暖態 21.039 ms，皆通過 50 ms 門檻。實際付費供應商和長片 ASR 需各自的工作量證據。

## 已跑範圍

| 驗收 | 本機結果 | 證據 |
| --- | --- | --- |
| 02 裝置判定 | 隔離安裝的新複製包首次執行與快取命中均通過，原件與輸出位元組一致。指定 CPU 的 Worker 有實際執行證據，複製及全部命中為不適用 | `packaged-copy-device.json`、`stage1-corrections.xml` |
| 04 階段與歷史出處 | 人聲分離與 ASR 的 Worker 事件分開。受控區段部分命中能保留歷史指紋，Graph 便攜節點的本機呼叫與 API 收據同時綁定節點、嘗試及父 Span | `stage1-corrections.xml`、`paired-observation-cost.json` |
| 09 去重與缺件 | Run 及宿主對話分欄。直接收據晚到、MCP 子項累計重播、缺件及衝突均有斷言。CLI／MCP 回同一份 Run 摘要 | `stage1-full.xml`、`stage1-corrections.xml` |
| 九條規則 | 表列規則已進入 Run 摘要。只有具備收據的範圍作判定，時鐘重疊、其他程序、第三方未知及截斷保留缺證 | `stage1-corrections.xml`、`paired-observation-cost.json` |

證據位於 `dist/workflow-efficiency-audit/stage1/`。擴大回歸初跑 151 項通過、1 項失敗、零跳過。失敗測例將內建純複製當成會呼叫 Worker 的節點。兩個路徑分開驗證後，受影響的 52 項重跑全數通過、零跳過。宿主收據最後再驗共 18 項通過、零跳過，含使用既有 `gemma4:e2b` 的 3 項實際串流與工具往返，證據為 `stage1-host-final.xml`。

Stage 1 的 Windows 本機驗收通過。以鎖定依賴建置底座隔離發行包，APSM strict 通過。封裝 ZIP 的 SHA-256 與 wheel 中 11 個效率及公開入口來源檔均已核對，見 `base-package.json`。

## 回復與驗收邊界

可用收集開關停用新採集，或用 Stage 0 隔離包比對原入口。此階段使用原有 Run、事件與收據儲存，回到舊版前先保留新收據或原件。正式 GPU、長片 ASR、其他供應商及原生 macOS 待各自取證。Stage 2 的硬額度與送出前止損獨立驗收。
