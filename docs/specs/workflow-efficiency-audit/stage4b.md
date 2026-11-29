# Stage 4B　快取、I/O 與續跑

## 量測方式

以 [基線程式](stage4b_progress_baseline.py) 跑既有字幕 Worker 的傳統檔案與 Graph 封存路徑。兩側使用等長且內容一致的本機合成輸入，以確定性辨識測具產生相同字詞及時間座標。計數取自 Worker 真正寫入磁碟後的檔案位元組數，分列進度、區段檢查點和最終產物。保留每次測試的來源清單、原格式檢查點與輸出。

冷態逐筆辨識與同輸入暖態命中分開計量。N 為 16，2N 為 32，共 5 組配對。兩條路徑分別注入一次中斷，保留中斷前的區段並驗證恢復輸出。傳統檔案與封存路徑的清單對應不同的儲存欄位，對照產物保留區段 ID、時間座標、字幕內容、語言及模型修訂。

## 既有快取與續跑

基線 8 項通過。涵蓋硬體記憶體波動、工作區或來源搬移、成果清冊及內容驗證、不可快取的工作、損毀快取與檢查點、Graph 中斷接續。`dist/workflow-efficiency-audit/stage4b/cache-resume-baseline.xml`。

這組基線保留給案例 11 與 16 的候選比較。

## 原版寫入量

| 路徑與狀態 | 16 段進度 bytes 中位數 | 32 段進度 bytes 中位數 | 倍率 |
| --- | ---: | ---: | ---: |
| 傳統冷態 | 5,877 | 22,205 | 3.778 |
| 傳統暖態 | 5,605 | 21,149 | 3.773 |
| Graph 冷態與暖態 | 1,349 | 2,645 | 1.961 |

兩條路徑各在第 8 段注入故障，留下 7 筆完成檢查點，重跑只辨識剩餘 9 段。恢復後成果指紋與原冷態一致，傳統與 Graph 的可比成果指紋也一致。

執行 `flow_base/.venv/Scripts/python.exe docs/specs/workflow-efficiency-audit/stage4b_progress_baseline.py dist/workflow-efficiency-audit/stage4b/progress-comparable --regions 16 --samples 5` 可產生同樣的受控案例。基線收據及舊檢查點位於 `dist/workflow-efficiency-audit/stage4b/progress-comparable/`。

## 增量候選與配對結果

傳統路徑以倍增區段數發佈原格式完整進度快照，完成及可捕捉的中斷時再寫入最新快照。每段持續發送即時進度，並在逐段完成後保存原子檢查點。強制停止後可由留下的逐段檢查點續跑。同一檢查點目錄使用程序鎖，持有者終止後可由下一個 Worker 接手。

| 路徑與狀態 | 16 段原版 → 候選 | 32 段原版 → 候選 |
| --- | ---: | ---: |
| 傳統冷態進度 bytes | 5,877 → 1,376 | 22,205 → 2,704 |
| 傳統暖態進度 bytes | 5,605 → 1,314 | 21,149 → 2,578 |
| Graph 冷態及暖態進度 bytes | 1,349 → 1,349 | 2,645 → 2,645 |

本機 5 組交錯配對核對字幕成果雜湊及暖態零辨識。傳統 32 段冷態的進度寫入量降低 87.8%，成對端到端中位耗時縮短 1.468 秒，通過該條件的 314.85 ms 門檻。其餘傳統條件均通過各自的端到端門檻。Graph 的四組端到端量測仍在各自門檻內。耗時僅涵蓋確定性辨識測具與實際檔案 I/O。

加入實際進度收據後，以同原版 wheel 重作 5 組配對。傳統路徑的各組位元組數與上表一致，32 段冷態的成對中位耗時縮短 1.142 秒，通過本次的 502 ms 門檻。四組 Graph 結果均在其端到端量測門檻內。見 `operation-paired/comparison.json`。目前候選也讀回兩個既有 Stage 4A CUDA 檢查點，兩段皆通過原輸出驗收。新收據量得 3 次進度寫入與 234 bytes，模型載入及推論均為 0。見 `operational-cuda-resume/receipt.json`。

兩條路徑分別從 Stage 4A 套件中斷後接續。候選保留原有 7 個檢查點，只處理餘下 9 段，其結果也能由 Stage 4A 套件回讀。變更提示後，另以隔離副本驗證 16 段皆重新處理。相容簽章限定經核對的 Worker 來源。另用真實 Stage 4A CUDA 產生的兩個檢查點，候選在本機命中 2 段、模型載入及推論皆為 0，兩個輸出案例通過既有驗收。

強制終止的兩組對照均留下 3 個完整檢查點。傳統路徑的最後快照停在第 2 段，Graph 停在第 3 段，接續後兩者均只執行剩餘 3 段，並產生一致的成果指紋。證據位於 `abrupt-checkpoint-resume/receipt.json`。

配對程式為 `stage4b_progress_comparison.py`，以 Stage 4A 的原版 wheel 作參照。結果與檢查點位於 `dist/workflow-efficiency-audit/stage4b/progress-paired/`，CUDA 接續收據位於 `cuda-stage4a-resume/resume-receipt.json`。

## 快取作用域與收據

Step 快取鍵加入穩定的流程識別碼、授權政策、離線模式及副作用範圍。不同 Run 在相同作用域可命中，政策變更後重新執行。首次使用新版鍵會建立該授權範圍的快取，舊 Step 記錄則由原工作按既有鍵讀回。字幕辨識快取鍵使用已驗證的後端環境指紋，排除程序 ID、可用顯存與等待耗時。提示、模型或後端指紋改變會使快取鍵失效。

效率查詢列出命中、未命中、略過、內容失效及作用域拒絕，分列鎖等待、讀取驗證和主要成果檔大小。跨工作區或連結到工作區外的快取路徑會拒絕。

## I/O、快取與重試判定

| 規則 | 證據與判定範圍 |
| --- | --- |
| IO-01 至 IO-04 | 同一操作的大小輸入與記憶體觀測、16／32 段進度寫入配對、SQLite 查詢數及掃描、Worker 進度寫入次數與耗時。記憶體測具使用 Python heap 範圍，進度統計以核對後的寫入值計算。 |
| IO-05 至 IO-08 | 資源指紋與實際驗證位元組、磁碟空間檢查、受控 loopback 的連線及回傳完整性、重複讀取後檔案串流的開關記錄。 |
| CACHE-01 至 CACHE-04 | 重算或命中、內容與授權擾動、Run ID／空閒顯存等揮發欄位、作用域拒絕或匹配。鍵值比較只採納有同一組前提的對照。 |
| CACHE-05 至 CACHE-08 | 實際略過、損毀成果重做、保留容量或同鍵讀回成本，以及本次命中與實際辨識的關聯。 |
| RETRY-02、04、05 | 永久、限流、短暫與逾期失敗的處置、已確認項目是否重送、舊或過期檢查點的使用情形。 |
| RETRY-06、07 | 程序退出收據、仍需對帳的外部請求，以及 Graph 子工作傳給本機 Worker 的剩餘期限。 |

`efficiency inspect` 依 Run、Step Attempt 或 Graph 節點限縮收據。判定可同時出現已觀測異常及待取證欄位。SQLite、網路和資源測具各使用隔離資料。網路測具在本機以同一 HTTP 連線實際取回三筆相同回應，檔案測具核對同一指紋及串流關閉，資源測具核對不可變檔案的驗證量。外部供應商網路、大檔系統 RSS 與跨平台啟動各保留其獨立觀測範圍。

本機迭代沿既有父層絕對期限限制 Worker，巢狀迭代採最早期限。期限已到時停止啟動，執行中耗盡時沿既有取消與檢查點契約處理。整體期限與待確認的外部副作用各自保留證據。

## 本機候選驗證

完整候選執行 `tools/release.py --candidate workflow-efficiency-audit-stage4b-checkpoint`，建置通過 APSM strict，5 份 ZIP 的 CRC／SHA-256 和底座、字幕 wheel 中 10 個來源檔已核對。由同一候選執行的 `checkpoint-package-final.xml` 有 206 項通過。兩個 POSIX 啟動測試由 Windows 平台條件略過，已查現有 WSL 缺少工作區掛載及 pytest。分項收集成本的 5 組配對，中位額外耗時冷態 36.364 ms、暖態 33.560 ms，均低於 50 ms 上限。見 `checkpoint-package.json` 與 `observer-recheck.json`。

補齊規則後，首次收集成本回歸的暖態為 53.356 ms，超過 50 ms 上限。成功的舊 Worker 若只有既有裝置回報，沿用既有裝置收據。具有效能量測或程序身分的成功收據，以及失敗收據，仍可回查。重測冷態為 14.806 ms、暖態為 10.332 ms，均通過上限。見 `operation-observer-recheck.json` 與 `operation-observer-optimized.json`。

Stage 4B 的 Windows 本機驗收通過。21 條規則各有獨立驗證，案例 11 與 16 涵蓋授權與指紋失效、增量寫入、故障接續及同版回復。最終候選以 `tools/release.py --candidate workflow-efficiency-audit-stage4b-verified` 建置，通過 APSM strict。五份 ZIP 與 wheel 內 65 個修改來源檔均已核對。最終候選回歸 296 項通過，兩個 POSIX 專用測試依 Windows 平台條件略過。見 `operation-verified-final.xml` 與 `stage4b-acceptance.json`。

候選沿舊檢查點簽章保存逐段結果，`progress-paired` 與 `operation-paired` 均核對原版讀回候選工作。回復時可沿封存的 Stage 4A Worker 與原工作索引讀回舊記錄，並以保留的輸入和檢查點重建成果。實測耗時適用於本機控制組；外部供應商網路及大檔系統 RSS 各有其觀測範圍。
