# Stage 4A　裝置、推論與排程

## 已接入的證據

`efficiency inspect` 從原 Run 保留的飛行紀錄取得 Worker 樣本，並依 Step Attempt 或 Graph 節點限縮結果。程序收據分別識別受管理的啟動程序與回報量測的 Worker。在 Windows 的 Python 虛擬環境，兩者可能是父子程序。只有量測程序與受管理程序相符時，才把該程序的峰值常駐記憶體列為 Worker 的數值。

字幕 ASR Worker 分報模型載入、素材準備和取完推論結果的耗時，也保留執行、命中檢查點、單筆批、實際處理樣本及已知不重疊樣本數。Graph Adapter 沿原 Run 的 Runtime 登記證據。每個 Worker 執行最多保留 64 組單項時間。完整樣本達 5 組才顯示中位數，達 20 組才顯示 p95。較大工作保留各階段總量，分位數以完整取樣為前提。

完整 Run 也可讀取 SQLite 佇列的實際等待時間、Run 連結、租約狀態及接手事件。原 Worker 失聯後重新接手已保留的 Run 時，會記錄該執行的接手回執。既有佇列鎖、冪等鍵及重啟契約繼續負責單次執行。

27 條首交規則均接入效率報告。每個發現可回查原 Worker 事件或佇列識別碼。判定採用實際具備的欄位，觀測範圍不足時顯示待取證。

| 規則 | 主要證據 |
| --- | --- |
| DEV-01、05、06、07、08、09、10 | 主機與 Worker 的裝置觀測、確定的後端和版本、算子位置、已分配裝置容量、使用者選擇、資格指紋、程序與快取歸屬。相容性指紋依 profile、後端與版本、模型修訂、驅動、精度及可見範圍建立。即時顯存使用量獨立留在容量證據。 |
| INF-01 至 INF-11 | 載入與批次計數、推論模式、實際精度與轉型、補齊及 OOM、同步與搬移、準備與推論耗時、必要輸出、編譯與暖機、重複工作及資源駐留。 |
| SCHED-01 至 SCHED-08 | CPU 執行緒比對、共同資源 OOM、工作量及位元組上限、供應商退避、互動等待、租約佔用、分片，以及原 Run 的持久連結。 |
| QA-03 | 已完成計時、取樣範圍與樣本數。樣本充足時顯示分位數。 |

發現已量得的 OOM 或補齊浪費，且同一 Worker 已提供完整項目大小、核定容量、常駐開銷及每單位記憶體上界時，報告可產生保持順序的限批投影。投影明列超出單項容量的項目，候選採用仍循原比較與確認。路由供應商回傳帶有 `Retry-After` 的 HTTP 429 時，同一工作區、同一供應商範圍的不同請求會共用期限，並在取得新派送預留前檢查。

## 已執行驗證

Windows 隔離測具實際啟動正常及非零退出的 Python Worker，核對回報 PID、啟動 PID、保留的分階段樣本、長短輸入和終態。佇列測試驗證兩個獨立 Worker 的競爭，以及在 Run 保留後、佇列連結寫入前中斷的原 Run 接手。字幕工作以已知區段測具驗證部分命中與全部命中，保持時間座標、詞級輸出及續跑行為。`worker-and-queue.xml` 共 73 項通過。擴大至 Graph、派送、綁定及 MCP stdio 的 `initial-regression.xml` 共 141 項通過、零跳過。修正字幕 Graph 的 Runtime 證據歸屬後，`course-context-and-queue.xml` 再驗 49 項通過、零跳過。

Windows 本機設備清冊列出 RTX 5090 Laptop GPU，驅動 616.87、Compute Capability 12.0、總顯示記憶體 24,463 MiB。CUDA Driver API 及已配置 ASR Worker 的 CTranslate2 4.6.0 各看見一個 CUDA 裝置，該 Worker 環境可用的精度包含 FP16。沿同一已配置環境，現行 `Runtime.worker` 完成一秒零值音訊的模型及 VAD 驗證，faster-whisper 回報 CUDA／FP16，單次耗時 77.906 秒，包含程序啟動與模型驗證。證據位於 `dist/workflow-efficiency-audit/stage4a/` 的 `host-gpu-inventory.json`、`host-cuda-driver.json`、`asr-cuda-worker-backend.json` 及 `asr-cuda-model-verification.json`。

同一 CUDA Adapter 把兩段既有合成語音放在同一 Worker 執行，每段 35,456 個音訊樣本。兩例都通過段落及編輯資料的既有輸出判準，回報裝置均為 CUDA。收據顯示模型載入一次，耗時 4.422 秒。第一段與第二段的推論觀測值分別為 26.047 秒及 0.485 秒，總共有兩個樣本。這次測試保留單段觀測值，後續用同條件多次配對驗證首段成本與長尾。見 `asr-cuda-speech-validation.json`。

加入相容性指紋後重跑兩段語音，兩案皆符合既有輸出判準。模型驗證和轉錄的 Worker 後端指紋一致，DEV-01、DEV-05、DEV-09、INF-03 及 INF-08 皆通過本次作用範圍。第一輪實跑發現 Graph 轉錄只帶入已選裝置，缺少原主機快照，修正後沿同一驗證收據重跑通過。見 `asr-cuda-fingerprinted-validation.json` 及 `asr-cuda-fingerprinted-recheck.json`。

案例 13 以本機 Python Worker 執行長短混合輸入，在受控記憶體上限觸發一次超額，限批後重跑各項並核對相同 SHA-256。測具注入慢讀取，保留實際準備計時。額外超出單項容量的輸入保留其位置。這組資源上限是受控配置，實體 GPU 驗收採前述 CUDA 樣本。省時、長尾及多卡競爭僅能對應各自的實測範圍。

## 本機驗收與回復

Stage 4A 的 Windows 本機驗收通過。`stage4a-regression.xml` 有 175 項通過，`audio-profile-final.xml` 有 26 項通過，兩組零跳過。音訊套件測試使用已配置的 Demucs 與 ASR 相依套件。固定版本的 CTranslate2 顯示套件棄用警告，Windows 終端擴充套件在 pytest 結束後的清理訊息未改變成功退出碼。

以 `tools/release.py --project flow_base --candidate workflow-efficiency-audit-stage4a-base` 與 `--project ai_flow01 --candidate workflow-efficiency-audit-stage4a-subtitles` 離線建置。底座通過 APSM strict。兩份 ZIP 和內部 wheel 的 CRC 及 SHA-256 已核對，底座 52 個與字幕 5 個修改過的來源檔均與 wheel 位元組一致。`stage4a-acceptance.json` 保存逐規則測試對照與兩份封裝指紋。

本次實機覆蓋 Windows 已配置的 CUDA Worker。各框架算子放置、共享裝置競爭、其他加速後端與外部供應商部署使用可取得的觀測或控制組。GPU 省時與長尾需要代表流程的成對證據。回復可重選原 Adapter 與既有資格收據，保留本階段 Worker 及容量紀錄供比對。
