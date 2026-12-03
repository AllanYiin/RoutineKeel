# 工作流設計、執行與匯入驗證

## Stage 0 基線與採用門檻

- 開發範圍依本目錄的技術規格及 Codex 階段計畫，第一版匯入 n8n。凍結來源以 `76c841298ddbccddb0dcbd34c600ac22a4aae87f` 為 Git 基底，並納入工作樹當時的變更與新規格。`baseline-source.zip` 含 952 個檔案，SHA-256 為 `d1517b5522c95b81fcd70c47531704b6d92ad384d1e72d6942d8127fcc916efe`。逐檔對照清單與既有 0.4.6 候選 wheel 摘要見本機 `dist/devloop-workflow-interop/stage0/baseline-source.json`。
- 本機 Windows 與隔離 WSL 使用相同的兩份參考流程 wheel。Windows CPython 3.12.11 和 WSL CPython 3.12.3 各 70 項契約回歸通過，零跳過。WSL 第一輪缺少打包測資且以 quiet 模式執行終端提示測試。保留原失敗收據，補上相同測資並恢復正常輸出後重跑。記錄為 `dist/devloop-interop-stage0-windows.xml`、`stage0/wsl-contract-regression.xml` 和 `stage0/wsl-contract-regression-v2.xml`。
- 固定參考 n8n 2.49.9、Node 24.13.0 與 Mermaid 11.12.0。n8n 套件要求 Node 24 以上，本機既有 Node 22.18.0 留作相容工具，實跑驗收另用隔離執行環境。套件完整性與版本查證見 `stage0/toolchain.json`。WSL 測試的 uv 0.8.8 與兩份專案依賴鎖已實際安裝驗證。
- A/A 用 `tools/benchmark_workflow_finalization.py --path aa --samples 5 --cold-studio-bridge`，同一份來源以對調順序執行文字與設備合成案例，各分冷、暖兩種。記錄到首稿、重畫、確認至安裝就緒及執行時間。每組五對用於校準，正式候選比較仍須每個適用組別至少 40 對。

| 測量 | 已取得證據 | 判定 |
| --- | --- | --- |
| Windows A/A | 四組各五對，20 對完整。重畫四組通過噪音界線，首稿與資格到安裝各三組通過，執行兩組通過。SHA-256 `51bcf7a323df021dbee839ccfeddc44f681e137909281eb6634967678335e860` | 完整保存；超界項無法支持效率採用判定 |
| WSL A/A | 四組各五對，20 對完整。重畫四組通過噪音界線，首稿兩組通過；確認至安裝、執行四組的 A/A 波動都超界 | 完整保存；超界項無法支持效率採用判定 |

Stage 0 的來源凍結、工具鎖定、雙平台回歸及 A/A 校準已完成。WSL 原始收據 SHA-256 為 `15602ccc3b018af9a0ce372181f11d10ff454b8e2737aa13184d405b5b4a19f2`。Windows 的 Mermaid 11.12.0 已以停用安裝腳本的方式在隔離資料夾安裝，鎖檔 SHA-256 為 `4a82dc60313c976eac8d428966c0b6d779fbefccfbb197d8c3f96761abf63049`。採用門檻仍依技術規格 `P-D1` 至 `P-I1`，正式 A/B 另核對品質、權限與收據等價。超界資料保留，採用維持原設定。

## Stage 1 首稿、圖義投影與分頁

- Studio 初稿與定稿由 Graph 投影產生 TD 圖。使用穩定的節點和連線識別碼、具名資料埠、明確的分支及迴圈出口。當版校閱保存圖義指紋，既有歷史提案可讀。大型對話提案回傳摘要，沿原版次使用 `review_diagram` 分頁或取得完整版。修改後不能混用前一版的分頁游標。
- Windows 47 項、WSL 46 項及同一個 MCP stdio 案例各自通過，零跳過。涵蓋 200 節點、舊答覆、穩定 ID、巢狀控制流與 Mermaid 注入測資。Windows 收據為 `stage1-projection-v4.xml`，WSL 為 `stage1/wsl-projection-v3.xml`、`stage1/wsl-mcp.xml`。較早的 WSL 子程序因隔離啟動沿用了 Stage 0 的套件；改為從 Stage 1 目錄依鎖檔離線建立獨立環境，並確認實際載入候選模組。
- Mermaid 11.12.0 在離線、隔離的 Edge 中實際解析並渲染初稿、定稿、特殊字元及 200 任務節點案例；收據為 `stage1/mermaid-render-limits.json`。獨立 Flow Base／Studio 候選 wheel 已核對包含當前來源，摘要見 `stage1/wheels.json`。
- 回復點為 Stage 0 已凍結的來源與候選。Stage 1 的對帳與分頁不改寫已確認版本及既有 Run。正式宿主權限與採用效能仍依後續關口驗收。

## Stage 2 受管品質及必要項補強

- 草案工具預檢的顯示與解析共用同一份現場清冊快照。補強則每波按需讀取一次，重用於固定工具、替代候選、宿主準備及缺口診斷。下一次預檢與實際派送重新查證。測試在取樣後撤銷允許，確認本次畫面範圍一致，下一次預檢回報權限不足。
- 八項必要及兩項選用的測資中，必要選擇合併為一次預檢，沒有自動準備待選項。隔離案例也覆蓋必要本機資格先行、錯誤或未核准的供應商、舊版授權及外部結果對帳。
- Windows 53 項加一項清冊波次專測，WSL 完整 54 項通過，零跳過。收據為 `stage2-quality-v2.xml`、`stage2-wave.xml`、`stage2/wsl-quality.xml`。共同候選來源 SHA-256 為 `ce01427d24fa43b8fd008854076a774aefd23f7de65213003de73a35528738ef`。真實宿主權限隔離及外部供應商留待整合驗收。

## Stage 3 持久回饋與純節點執行

- 事件頁用可驗證的檔案位置跳讀。輪轉或格式舊時依 durable event ID 重新定位，超窗回報重置，不推測或重送。Graph 頁面另有以 session 和序號鎖定的游標。高頻百分比合併；等待、開始及節點結束仍取真實狀態與持久事件。
- 已核對的純內建操作把 ready 寫入合併到下一個 running／失敗檢查點。先保存 running 才計算輸出，未改跨外部效果的分界。
- Windows 75 項通過。WSL 的事件、進度、分支、迴圈與介面套件 68 項通過、1 項因隔離環境無 Tk 而由測試標記跳過；同一桌面案例已在 Windows 執行通過。WSL 的排程及復原再驗證 6 項。收據為 `stage3-events-v3.xml`、`stage3/wsl-events.xml` 及 `stage3/wsl-scheduler.xml`。

| 隔離合成比較 | Windows 基線 → 候選 | WSL 基線 → 候選 |
| --- | --- | --- |
| 10,000 筆獨立事件、5 個讀取者，分頁 p95 | 88.31 → 6.77 ms | 222.55 → 152.11 ms |
| 24 個純節點，Graph 執行 p50 | 192.91 → 138.02 ms | 148.52 → 105.61 ms |
| 同一純案例首個持久節點 p50 | 19.68 → 17.68 ms | 8.93 → 7.28 ms |

上述各比較均使用 40 對交錯執行，兩側回傳相同事件或成果。原始結果與測具在本機 `dist/devloop-workflow-interop/stage3`。已確認受測切片行為及護欄；不以 Graph 微型負載或純分頁查詢代替 Stage 6 整合採用測試。

## Stage 4 n8n 靜態匯入與原草案恢復

- 官方 `n8n-nodes-base@2.49.9` 來源套件的 SHA-512 與 npm registry 完整性紀錄一致。此階段讀取手動觸發 v1、Edit Fields v3.5、IF v2.4 的狀態和參數契約。來源參考檔位於本機 `stage4/n8n-reference/reference.json`，測資為 `tests/fixtures/n8n/single-item-if.json`。
- CLI 與 MCP 可保存遮蔽的來源校閱，第一個要求由 `preview_import_source` 接收。以原報告指紋開啟可編輯草案，並使用 `import_source_status` 或底座 `status` 回到同一工作。檔案已換版時要求重新預覽。預覽只留節點來源位置、雜湊識別、分支與連線索引。支援的小圖是 TD，較大的檔案保留結構預覽。所有預覽與開啟收據的 `executable` 皆為 `false`。未採用校閱可取消。設 `ROUTINEKEEL_N8N_IMPORT_DISABLED=1` 可關閉新預覽與套用並保留查詢。
- Windows／WSL 各 15 項靜態 Studio 測試及 3 項入口回歸通過，零跳過。驗證來源大小、深度、節點、連線、編碼、重複鍵與名稱、懸空及循環、具型別取值、憑證遮蔽、連結拒絕、連線中斷後原工作恢復及舊 ZIP 匯入。收據為 `stage4/windows-static-v2.xml`、`stage4/windows-mcp-v2.xml`、`stage4/wsl-static.xml`、`stage4/wsl-mcp.xml`。受測封存來源 SHA-256 `5b92d18149b4ad6f74f948bed4a76a5c816bfb46ec6398bd170099dc8f5f250a`。
- 引擎行為對照與安裝准入在 Stage 5 獨立驗收。阻擋的來源仍可開同一編輯草案，由使用者修訂需求後沿現有設計流程校閱。

## Stage 5 雙引擎對照與安裝准入

- 在獨立 WSL 目錄以 Node 24.13.0 和鎖定的 n8n 2.49.9 實跑五個合成工作流。對照組為同一份 RoutineKeel 階段候選建立、試做且安裝後的正常 Runtime。逐節點比較物件值、執行索引、原 IF 輸出位置、單筆次數及最終具名交付。五案涵蓋字串等值、大小寫不符、空字串、中英文及重複值的欄位更名、最大安全整數及布林分支。兩側均為單筆且無外部效果，只有選中的 IF 支線執行。
- Node 的 SHA-256 與官方清單一致，n8n 依賴鎖已封存。參考 CLI 載入的 SQLite 原生模組來自官方 v5.1.7 Linux x64 發行資產，資產大小依發布 API 核對，下載後另記 SHA-256。發布 API 未提供上游 digest。n8n 匯入僅在參考環境執行合成測資。
- 開啟原匯入工作後，可用 `prepare_imported_source` 產生具名 Graph 初稿。首版只開單一手動入口、每出口一路、最多一個兩支線 IF、64 欄位的單筆純資料代換和相容等值判斷。欄位原值保留在本機受管設定，對話校閱遮蔽原常值、判斷值與來源檔路徑。同版確認、品質案例、能力驗證及安裝收據沿既有鏈。Code、HTTP、任意表達式、未證逐筆及迴圈仍受阻。設定 `ROUTINEKEEL_N8N_MAPPING_V1_DISABLED=1` 可暫停對映準備及新安裝，既有已安裝候選可讀、可執行。
- 最終階段來源 SHA-256 `fb97023d86f29cfe3b7e78d0938650bde29bc7e4db7952a52025aa56fc40c2b7`。Windows 18 項 Studio、4 項底座入口回歸通過。WSL 3 項候選測試、4 項入口測試和 5 項雙引擎對照通過。驗收資料見 `stage5/windows-studio-final.xml`、`stage5/windows-public-final.xml`、`stage5/wsl-candidate.xml`、`stage5/wsl-public.xml` 及 `stage5/wsl-dual-engine.json`。

## Stage 6 整合驗收進度

- Windows Tk 已實測選取 n8n JSON、以 TD 顯示來源節點與分支、鍵盤可讀的文字清單、開啟草案及依同一識別碼重開。既有工作台的真實預覽和執行測試也通過。收據為 `stage6/windows-tk-both.xml`。
- 100 節點、300 邊的靜態遮蔽預覽，兩邊在已預熱的 Studio bridge 各 40 筆。Windows p50 14.25 ms、p95 15.69 ms。WSL p50 8.19 ms、p95 11.34 ms。均低於 `P-I1` 的 800 ms 門檻。測具故意包含不支援的連線，量測預覽及保存問題，不涉及安裝或執行。收據為 `stage6/windows-n8n-warm.json` 和 `stage6/wsl-n8n-warm.json`。
- 整庫首輪辨識出新診斷碼缺少中文引導，以及新增純資料映射時變更既有純工具呼叫介面。補上診斷目錄並恢復三參數介面後，Windows 的迴圈、排程、快取與診斷共 32 項重跑全過，另有 18 項 n8n 靜態與候選測試通過。保留原整庫輸出及已核對的舊版發行路徑負例。Windows 工作樹預設的 `dist/release` 是 0.3.0 的歷史套件，改用同一份既有 0.4.6 候選後，文件與套件對帳通過。
- Windows 及 WSL 都已走通原 n8n 工作，由新版初稿、圖義範圍與實際合成答覆進入正式候選、獨立安裝核准及安裝後執行。Windows 另驗兩個宿主重送同一請求只開一個草案。鎖定 Mermaid 11.12.0 在無外網解析設定的 Edge 實際產生 7 節點定稿迴圈與 5 節點來源預覽 SVG，兩張都有 `viewBox`。收據為 `stage6/windows-n8n-guided-final.xml`、`stage6/wsl-final-runtime-slices.xml`、`stage6/mermaid-render.json`。
- Windows Tk 接收 40 筆持久事件到更新節點文字的 p95 為 544.51 ms，通過 `P-R3` 的 1 秒條件。本案事件由測具寫入實際底座事件紀錄，Tk 使用正式讀取入口，流程回饋沒有模型請求。收據為 `stage6/windows-tk-feedback-latency.json`。
- 欄位未宣告能力要求的舊資格測具走一般兩例門檻，有明確離線本機條件的無輸入能力才使用單例門檻。Windows 更正後的用量與綁定資格測試 43 項通過，WSL 的 6 項 FFmpeg 跳過案例已在隔離環境以先前 SHA-256 核對的媒體工具補跑。收據為 `stage6/windows-qualification-repair.xml` 和 `stage6/wsl-final-studio-slices.xml`。
- 整庫初輪及修正後的定向重跑以測例識別碼對帳。Studio 在 Windows 和 WSL 各 615 項通過。底座及流程在 Windows 1,303 項通過、52 項環境跳過，在 WSL 1,293 項通過、61 項環境跳過，兩側均無未解的失敗。跳過原因與逐次測試檔指紋見 `stage6/regression-reconciled.json`。跳過項包含平台專屬測試、選用 Adapter、本機模型、Torch 及 WSL 缺少的個別工具。初輪環境失敗及原始完整輸出均保留。
- 隔離整合候選 ZIP SHA-256 `a5be6e10969bff8b0287cab282fdac5951e3a77fe8f045e4340bd36608048798` 在 Windows 和 WSL 通過啟動、離線重啟、CLI／MCP、舊工作重新開啟與回退。最初快取不足的離線錯誤保留，依產品鎖取得缺少依賴後再次驗證。兩側也以已安裝 CLI 預覽 n8n 來源，經真實 MCP 重連開啟原草案，回到 CLI 取得同版 TD 圖。回執為 `stage6/windows-package-receipt.json`、`stage6/wsl-package-receipt.json`、`stage6/windows-installed-n8n.json` 及 `stage6/wsl-installed-n8n.json`。
- WSL 交錯比較中，文字及設備各分冷、暖，每組 40 對完整，共 160 對。當次案例與核准數一致。重畫 p50 變化介於慢 8.3% 與快 1.9%，四組均未達減少 25% 的門檻；其他受噪音或效能護欄影響的結果逐項保留。預設效能設定維持原值。

### 交錯效能採用判定

同一份封存基線與各平台隔離候選交錯比較。Windows 與 WSL 各四組、每組 40 對，共 320 對完成且案例與核准數一致。量測同機仍有其他回歸程序活動的情形，適合按已保存的 A/A 雜訊界線及 p95 護欄判讀。表格單位為秒，每格依序列出 p50、p95 的變化。

| 情境 | 首稿 p50／p95 | 重畫 p50／p95 | 確認至安裝就緒 p50／p95 | 執行 p50／p95 |
| --- | --- | --- | --- | --- |
| Windows 文字/冷 | 0.500 → 0.508／0.594 → 0.594 | 0.032 → 0.046／0.047 → 0.063 | 3.359 → 3.446／3.796 → 3.781 | 1.297 → 1.343／1.563 → 1.547 |
| Windows 文字/暖 | 0.047 → 0.047／0.078 → 0.078 | 0.031 → 0.031／0.047 → 0.047 | 5.883 → 6.211／8.109 → 8.188 | 3.148 → 3.218／4.813 → 5.156 |
| Windows 設備/冷 | 0.500 → 0.500／0.672 → 0.563 | 0.047 → 0.032／0.109 → 0.047 | 4.750 → 4.758／5.235 → 5.094 | 1.320 → 1.367／1.640 → 1.610 |
| Windows 設備/暖 | 0.047 → 0.047／0.078 → 0.078 | 0.031 → 0.031／0.047 → 0.047 | 7.227 → 7.289／9.750 → 9.422 | 3.031 → 3.157／4.796 → 5.031 |
| WSL 文字/冷 | 0.229 → 0.231／0.957 → 1.150 | 0.024 → 0.026／0.080 → 0.386 | 0.940 → 0.950／3.914 → 4.556 | 0.308 → 0.308／5.585 → 5.125 |
| WSL 文字/暖 | 0.032 → 0.033／0.248 → 0.061 | 0.024 → 0.024／0.129 → 0.044 | 1.423 → 1.402／3.529 → 1.698 | 0.535 → 0.538／4.207 → 0.772 |
| WSL 設備/冷 | 0.213 → 0.215／0.776 → 0.272 | 0.023 → 0.023／0.122 → 0.034 | 1.135 → 1.137／1.957 → 1.280 | 0.263 → 0.275／2.003 → 0.431 |
| WSL 設備/暖 | 0.029 → 0.030／0.049 → 0.082 | 0.021 → 0.023／0.034 → 0.039 | 1.581 → 1.563／1.979 → 1.925 | 0.455 → 0.445／0.771 → 0.649 |

維持 `adopt_default=false`。各組可判定及未達標的指標見 `stage6/windows-paired.json`、`stage6/wsl-paired.json`，逐案順序、耗時和收據索引存於同名 JSONL。此矩陣與 Stage 3 的 Graph 純節點和進度查詢測量各自保存。

## Stage 7 本機候選與封裝驗收

- 具名候選 `dist/candidate-workflow-interop-final/release/RoutineKeel-workspace-0.4.6.zip`，5,198,518 bytes，SHA-256 `2986b44027813cfa9f799b50d94084e676d737170091a21ee6109fa40ba12a37`。`versions.json` 與 `SHA256SUMS` 同版本，通道為 `candidate`。發行清單及 ZIP 內容核對通過。封裝工作區與指定來源文件共查 71 份文件及 98 個本機連結，無缺件。
- Windows 與 WSL 的最終安裝收據均對應同一 ZIP。空快取診斷、以已驗證快取離線準備、暖重啟、CLI／MCP、當版草案核准、舊工作與成果回讀、過期範圍拒絕及回復通過。原資料及回復用的收據留在隔離工作區。
- 兩側從已安裝 CLI 做 n8n 遮蔽預覽，經真實 MCP 開啟同一個工作、斷線重連並準備受支援的來源對映，再由 CLI 讀回同版初稿。對映 Graph 指紋及 TD 圖指紋兩平台一致，工作仍待初稿確認。收據在 `stage7/windows-package-receipt.json`、`stage7/wsl-package-receipt.json`、`stage7/windows-installed-n8n.json` 和 `stage7/wsl-installed-n8n.json`。
- 本機候選完成。正式環境的安裝及公開發布沿各自授權與收據。Temporal 及反向匯出列為獨立切片。
