# Stage 0　效率檢核基線

基準為 `e1282d7`，本機 Windows x64、CPython 3.12.11、SQLite 3.49.1、uv 0.8.8、pytest 9.2.0、MCP 2.3.0。本階段保存規則對照、對照組及原版本回復點，供 Stage 1–6 使用。

## 本機基線結果

附件與規則矩陣逐列相同，117 條唯一規則、13 類及 16 個主驗收案例均已核對。92 項專項回歸全數通過，零跳過。既有 `dist/release` 的 5 份 ZIP 逐包對上 `SHA256SUMS`。以固定的 `e1282d7` 源碼快照離線重建，6 個 wheel 與 5 份 ZIP 完成裝包，新 ZIP 的雜湊也逐包通過。隔離 SQLite schema 8 備份已在新路徑還原，完整轉儲相同，`integrity_check` 通過，共 10 筆 Run。

| 場景 | 樣本及判定 | 觀測中位數 |
| --- | --- | --- |
| 既有封裝的純複製 | 五組首次與快取命中，實際交付位元組均相等，已登記 API 請求為零 | 首次 605.16 ms，命中 760.86 ms |
| 100 筆序列提交 | 十次受控執行，每次 100 個提交、100 個正確 ID，使用內建唯讀 ToolCalling 路徑。外部請求為零，宿主 token 未知 | 首次 1,565.33 ms，重複 1,625.63 ms |
| 字幕 Worker 20／40 段 | Graph ZIP 與傳統分支各五組首次及檢查點命中，兩分支輸出雜湊一致。測具用固定 ASR 回應，涵蓋進度與續跑 I/O | Graph ZIP 57.20／117.23 ms，傳統 84.40／168.83 ms，為首次執行 |
| 逐段進度寫入 | 20／40 段，Graph ZIP 分別寫 21／41 次固定欄位摘要，傳統重寫 20／40 次累積清單 | Graph ZIP 1,673／3,293 bytes，傳統 8,975／34,305 bytes |

機器可讀證據位於 `dist/workflow-efficiency-audit/stage0/windows.json`、`windows.sqlite3`、`source-regression.xml` 和 `frozen-release.json`。固定版本的發行包在 `dist/candidate-workflow-efficiency-audit-stage0-e1282d7/release/`。初次在開發工作樹打包時，並行修改使後段來源驗證失敗。改用固定提交，並使用不含 `#` 的暫存路徑避開 uv 對 Windows 檔案網址的解析問題後通過。當前兩次真實 CPU 探測均達 240 秒逾時，已配置 Profile 的 NumPy、CTranslate2 與 faster-whisper 可匯入。真實推論的耗時及裝置對照仍待取證。

## 可直接重用的接點

| 接點 | Stage 0 觀察 | 後續接點 |
| --- | --- | --- |
| 傳統執行 | Step Attempt 已能關聯 `step.cache_hit` 與前後事件 | 使用同一 Run／Attempt 查詢執行和重用情形 |
| Graph 資格及正式執行 | Adapter 資格含環境指紋及試做耗時。字幕 Graph 與傳統走同一 Worker 的 ZIP 與檔案分支 | 各自保存正式裝置和命中證據，資格收據沿原版本查閱 |
| 派送及額度 | 直接 API Ledger 有 SQLite 預留，Graph 有迭代、模型額度及工具回合紀錄 | 計量先保留來源和涵蓋範圍，再接跨程序預留及對帳 |
| 比較及採用 | Graph 有固定、缺陷及獨立案例比較，切版與回復使用原套件更新程序 | 沿原工作和候選指紋保存效率比較，向使用者取得同版本採用確認 |

## 配對量測門檻

- 比較前固定輸入指紋、配置、版本、權限、平台、品質條件和快取模式。工程觀測至少五組交錯配對，分別保存全數樣本及中位數。已命中檢查點或 Step 快取列在暖態。未控制的作業系統頁面快取列為未知。批次基線固定無快取，`first` 和 `repeat` 只記同程序的先後次序。
- 輕量收集額外負擔的中位數上限為同範圍基線的 5% 或 50 ms，取較寬者。要宣稱縮時，配對中位差須同時大於基線中位數 5%、實際可比較作業的絕對門檻及兩倍基線 MAD。絕對門檻依量測範圍為 Worker 寫入與本機操作 1 ms、流程端到端 20 ms、真實 ASR 100 ms。重大環境差異時先另立基線及門檻版本，再看候選結果。
- 依相同品質契約驗收，確定性對照組核對輸出雜湊、項目 ID、順序和完整性。字幕核對字詞時間及既有人工覆核要求。用量比較需同來源及涵蓋範圍，未知保留未知。有明示硬性契約時直接以契約驗收。
- CPU 實跑選用已配置的 Profile 和固定合成語音。GPU、外部計量、正式課程長片與原生 macOS 各保留之後的對應驗收。

## 重跑與回復

以下命令從 repo 根目錄執行。Windows 環境測得系統暫存和 repo 的 E 槽暫存有不同 I/O 行為。基線測具把執行暫存設在系統暫存，證據留在 `dist`。請使用新的候選及輸出名稱保存原證據。

```powershell
& 'flow_base/.venv/Scripts/python.exe' docs/specs/workflow-efficiency-audit/baseline.py `
  --attachment 'C:/Users/allan/Downloads/RoutineKeel-工作流效率與Token檢核清單 (1).md' `
  --package-set dist `
  --output dist/workflow-efficiency-audit/stage0/windows.json

& 'flow_base/.venv/Scripts/python.exe' -m pytest -p no:cacheprovider -q `
  tests/test_progress_usage.py tests/test_event_trace.py tests/test_workflow_evolution.py `
  tests/test_codex_tokens.py tests/test_binding_qualification.py tests/test_tool_round_journal.py `
  'workflows/FLOW_課程影片產生字幕/tests/test_course_graph_adapter.py' `
  'workflows/FLOW_課程影片產生字幕/tests/test_local_pipeline.py' `
  --junitxml=dist/workflow-efficiency-audit/stage0/source-regression.xml
```

需要從同一工具附帶重跑實機時，加上 `--asr-receipt dist/asr-loop/native-qualification.json --speech-zip dist/asr-loop/native-052/stage7-asr-speech.zip`，使用資格收據指定的既有 CPU Profile 與權重。需重建隔離包時，先設 `UV_CACHE_DIR` 為 repo 的 `dist/.uv-cache`、`UV_OFFLINE=1`，再執行 `tools/release.py --candidate <新候選名>`。基線的 `--package-set` 可改指向該候選目錄。

基線工具使用個別暫存工作區，並逐包核對 `SHA256SUMS`。SQLite 回復點取自隔離複製流程的資料庫，使用 SQLite backup API 在另一處還原，核對完整轉儲及 `integrity_check`。原提交、原有發行包和現有工作區資料可沿原路徑取用。開發候選發生問題時可停用候選，回到同一套原版 wheel 和對應的 SQLite 備份。
