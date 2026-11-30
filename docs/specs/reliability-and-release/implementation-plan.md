# 規格整理 v 1.2.0

## Codex 分階段開發計畫

本規格在 Codex 桌面工作區定稿，以下 instructions 可一段一段貼給 Codex。範圍經 2026-12-01 使用者確認。所有階段從專案根執行，先讀根層與受影響子樹 `AGENTS.md`、本 [技術規格](technical.md)、[白話規格](user.md) 與現有 [維護命令](../../maintenance.md)。已存在的工作樹成果先錄狀態，保留並在其上增量實作。每階段收據至少記錄規格 ID、候選來源與雜湊、實際命令、結果、未驗範圍及回復點。新增測試檔名為實作建議，優先增補同責任的既有案例。

本機產品測試基準命令為 `uv run --locked --project flow_base --group dev --extra mcp python -m pytest` 與 `uv run --locked --project workflow_studio --group dev python -m pytest`，後接指定檔案。含字幕流程的整合測試沿用維護指南的 `--with-requirements`。打包使用 `python tools/release.py --candidate <name>`，再以 `tools/verify_product_release.py --release <候選 release 目錄> --output <隔離證據目錄>` 查核。全庫 lint 由 Studio 鎖定環境提供 Ruff。候選與原工作區分離。長回歸可與獨立切片並行，但採用與正式放行以該候選的完整結果為準。需要模型的階段沿用 Streaming 呈現使用者可見文字，生成中的內容不代表確認或終態。

| Stage | 驗收責任 | 依賴 |
| --- | --- | --- |
| 0 基線 | 建立全部 RK 項的證據起點 | 已確認方向及可重開的 0.4.5／0.4.6 實物或明確缺件 |
| 1 發行與 Ruff | RK01、RK02 | 0 |
| 2 效能量測 | RK03 | 0，保留 Stage 1 前後的候選證據 |
| 3 基本診斷與新鮮度 | RK04、RK05 | 0、2 的測量定義 |
| 4 跨庫交接 | RK07、RK08 | 3 |
| 5 查完整時間軸 | RK06 | 3、4 |
| 6 依賴、來源與支援 | RK09、RK10、RK13 | 1 |
| 7 套件預檢 | RK11 | 3、6 的版本與來源契約 |
| 8 證據的匯出與查驗 | RK12 | 4、5、6、7 |
| 9 服務與公開擴充 | RK15、RK16 | 5、7、8 的公開入口 |
| 10 演進案例 | RK17 | 4、6、8 |
| 11 整合、邊界與回歸 | 全部實作切片的合併候選 | 1–10 |
| 12 文件與交付 | RK14，整理全案收據與回復 | 0 起擬本機條目，11 後核對交付狀態 |

### Stage 0｜固定基線與開發骨架

**目標與前置。** 核實產品、依賴、架構、測試及復原基準。先有工作樹狀態和候選位置。**風險與回復。** 版本或環境互相污染時重新取基準副本，原工作區保留。

```text
Codex Instructions
直接貼給 Codex。執行技術規格 RK01–RK17 的 Stage 0。讀取 AGENTS.md 與子樹準則、DEVNOTE、產品整合驗證與本計畫。盤點 Git 來源與變更、0.4.5 舊資料和 0.4.6 整合候選，保存 ZIP、wheel、兩庫 schema、鎖版本、lint 規則及可執行入口。把測試資源、環境變數及格式檢查沿現在的 pyproject、tests/conftest.py、.github/workflows 與 docs/maintenance.md。記錄合成種子和停寫後備份／隔離還原步驟。只在 dist/rk-reliability/stage0/ 留新基線、私有檔不送出。重跑鎖定 Ruff 統計、release manifest 雜湊及最小的 CLI/MCP、SQLite 還原 smoke，盤點遠端規則及未結清議題的可用讀權限。輸出 baseline.json、測試日誌、已核對的權威持久化與中斷邊界清單、各 RK 級別與候選回復點。DoD 為基準對照可重建，舊資料可由隔離副本恢復，每個缺件獨立標狀態；本階段只記基線。
```

### Stage 1｜統一發行版本並清理 Ruff

**目標與前置。** 有 Stage 0 的實際候選與 Ruff 規則。**風險與回復。** 發行清單兼容舊客戶，將版本檢查、Ruff 修正分段保存，必要時回前一份候選與文件。

```text
Codex Instructions
直接貼給 Codex。落實 RK01、RK02。更新 tools/release.py、tools/verify_product_release.py、根／底座／Studio README、.github/workflows/packages.yml、.github/workflows/studio-acceptance.yml 和 tests/test_release_layout.py。以 package metadata 產生或核對現版資訊，保留舊 manifest 欄位；把產品、元件、附加包和發行通道逐一對上。依鎖定 Ruff 結果修正現有 Python 來源，保留現有功能。建隔離候選，刻意破壞一組 README 版號、一個檔名及一個摘要，並植入一個 lint 負例，逐項確認 CI 驗證非零。核對遠端 required check 實際狀態；有授權時才改遠端設定。輸出正反例、檔案覆蓋、已授權合併規則證據與候選 SHA。DoD 為 RK01、RK02 的正常和負例均可重跑，全庫及 Studio 加嚴範圍為零。遠端規則缺授權時明列阻擋。
```

### Stage 2｜量測各路徑並接上採用門檻

**目標與前置。** 準備可固定的 Windows／WSL 機器及兩份候選。**風險與回復。** 環境噪音或業務品質漂移時保留原始資料，讓採用停在原路徑。

```text
Codex Instructions
直接貼給 Codex。落實 RK03。在 tools/ 下用現有測量模式整理可重跑的配對入口，沿用 tests/bench_run_status.py、已有 Stage 7 配對證據與 tests/test_efficiency_worker_metrics.py。新增或補齊階段所需的合成案例與統計判斷測試；保持 Windows／WSL 分組、40 對、AB／BA、冷暖、重連、草案續作及入列至首進度。記錄等值結果、品質、授權及失敗分母。另做 A/A 噪音量測。根據 technical.md 的 p50／p95 和既有 A12 規則接入採用報告；合成超標及逾時需確實阻擋預設採用。宿主可見模型文字維持 Streaming，採樣以固定回覆重播。輸出原始 JSON、重算程式、硬體及鎖定環境資訊、各組狀態和原候選指紋。DoD 為兩平台各必備情境可重算，超標、證據不足、結果等值失敗各有阻擋結果。既有負效能停點維持。
```

### Stage 3｜提供唯讀基本診斷與可靠身分

**目標與前置。** 有既有 Doctor、Queue、Workspace、Plan 及 Run 讀取的行為基線。**風險與回復。** 若活庫安全讀取無法保證副作用邊界，暫以可信快照或可讀性未知呈現，保留原資料與識別。

```text
Codex Instructions
直接貼給 Codex。落實 RK04、RK05。在 flow_base/src/flow_base/workspace.py、core/plan_probe.py、core/service.py、observability/commands.py、cli.py、adapters/mcp_stdio.py 找出讀取來源並重用安全讀取。擴充既有 Doctor JSON 與 MCP 查詢。逐項定義代碼、觀測時間、下一步和有界等待。正面測試使用 writer 保持連線、已提交但未 checkpoint 的真 SQLite；同時覆蓋缺旁檔、最後 writer 退出、唯讀目錄、DB 忙碌及尚未初始化，逐次比對目錄新增檔、主檔和旁檔內容。補 tests/test_diagnostic_cli.py、tests/test_workflow_service.py、tests/test_mcp_stdio.py 及必要的 WAL 專項。輸出 Windows／WSL 已安裝候選的診斷與無副作用收據。DoD 為活庫有安全讀取時看得到舊正式 ID 及新已提交紀錄，無法讀取時無假身分及無副作用；新舊診斷入口相容。
```

### Stage 4｜保存收據並重播中斷邊界

**目標與前置。** 隔離候選、已核對的 durable write 清單及 Stage 3 的可靠查詢。**風險與回復。** 涉及 schema 時先備份兩庫及檔案，保留隔離還原。確認外部結果後再決定是否安全重送。

```text
Codex Instructions
直接貼給 Codex。落實 RK07、RK08。從 flow_base/src/flow_base/blueprints/{workflow_design,installer}.py、core/{queue,lifecycle}.py、package_updates.py、storage/migrations/ 與 workflow_studio/src/workflow_studio/{conversation,governance,storage}/ 找現有權威收據。每個實際邊界採同交易關聯、意圖後落地、完成收據及原鍵回放。保存版本、輸入指紋、工作與前序引用。先在獨立副本演示升級、異常結束與還原，再跑 tests/test_blueprint_install.py、tests/test_execution_queue.py、tests/test_artifact_sets.py、tests/test_workflow_updates.py、tests/studio/test_release_recovery.py 和專項終止測試。逐點分前後，重啟、雙重送、雙客戶競態、未知外部收據都保存原 ID 和副作用次數。實際宿主回覆用 Streaming；核准仍依原同版規則。輸出逐點矩陣、收據及復原路徑。DoD 為無重複安裝、入列或交付，對不明外部結果保留原收據待查。
```

### Stage 5｜查詢完整工作時間軸

**目標與前置。** 完成有據來源、收據和舊工作回讀。**風險與回復。** 單一來源不可用時仍要保留其他來源結果。回退查詢層可由既有入口取得原資料。

```text
Codex Instructions
直接貼給 Codex。落實 RK06。使用 flow_base/src/flow_base/core/service.py、observability/{commands,recovery}.py、cli.py、adapters/mcp_stdio.py 與 Stage 4 契約實作唯讀 projection。先把完整反映來源的報告接到 CLI／MCP，再保留宿主的摘要與詳細紀錄位置。核對 work_id、execution_id、run_id 在重開、切版、分頁（高水位）、權限拒絕、收據缺項及復原中的呈現，採用 tests/test_workflow_service.py、tests/test_diagnostic_cli.py、tests/test_integration_mcp_cli.py 補測。模型解說應使用 Streaming。輸出已安裝候選兩個入口的對照和至少一條帶卡點的時間軸。DoD 為工作到產物可追、舊工作可讀、每種 deferred 有機器代碼與具名動作，查詢不建立第二份狀態。
```

### Stage 6｜驗證依賴、發行來源和 Python 支援

**目標與前置。** 發行不變量已證實，且可重用產品的多平台候選流程。**風險與回復。** 依賴更新先獨立候選。正式發布、簽發及遠端設定按實際授權，未簽發的測試候選保留其通道。

```text
Codex Instructions
直接貼給 Codex。落實 RK09、RK10、RK13。核對 filelock 維護者通報和直接／間接引用。更新 flow_base/、workflow_studio/ 與 tools/product_environment/ 的 pyproject 與 uv.lock。使用 .github/workflows/packages.yml、studio-acceptance.yml、platform-checks.yml 及 tools/verify_product_release.py 驗證實際發行 bytes、SHA 清單，並接上選定 repository／workflow／commit 的建置來源查驗。先以測試候選覆蓋錯簽發身分、錯摘要／commit、歷史無證明和離線缺證明。原生 Windows／Linux／macOS 測 wheel 3.11／3.12／3.13，再跑三平台 3.12 整包。Windows／WSL 做正常鎖互斥、期限及崩潰恢復，macOS 做核心 smoke。輸出依賴解算、適用公告判定、九格 wheel 與三份產品收據和每個公開 ZIP 來源查驗紀錄。DoD 為 RK09、RK10、RK13 的檢查均有實際證據，任何授權或機器前提未齊明列待驗。
```

### Stage 7｜預檢工作流套件與環境

**目標與前置。** 確定相容版本來源與權限模型。**風險與回復。** 讀取不可信套件只用有界 metadata，遇未知維持原安裝判斷與明示提示。

```text
Codex Instructions
直接貼給 Codex。落實 RK11。使用 flow_base/src/flow_base/workflow_sources.py、blueprints/installer.py、core/service.py、cli.py、adapters/mcp_stdio.py、flow_base/components/workflow_contracts/ 及 tools/product_upgrade.py 的現有責任。新增靜態資料驗證及有界摘要解析，讓 CLI/MCP 列出每個缺項、未知與需人確認的權限。命令不得載入 Adapter 或呼叫它，預檢只讀握有授權的包與本機可觀測清冊。補 tests/test_blueprint_install.py、tests/test_product_upgrade.py、tests/test_mcp_stdio.py、tests/studio/test_runtime_compatibility.py 的測試。監測不執行、不寫入、不連網；驗證舊包未知、包在兩次步驟間改變、缺憑證、越界路徑及無對應直譯器。輸出每種判定的收據與安裝重新核對結果。DoD 為雙入口一致且所有預檢樣本零副作用。
```

### Stage 8｜匯出與查驗可攜證據

**目標與前置。** 有統一收據、生命週期投影及發行證明。**風險與回復。** 查驗明示必要資料缺失，匯出前列出可分享欄位並保存授權，取消只清自身 staging。

```text
Codex Instructions
直接貼給 Codex。落實 RK12。在 flow_base/src/flow_base/observability/ 內沿現有匯出與遮罩邊界實作預覽、JSON/ZIP 匯出和離線查驗，由 core/service.py、cli.py、adapters/mcp_stdio.py 共用。重用 tests/test_artifact_sets.py、tests/test_diagnostics_redaction.py、tests/test_security_diagnostics.py 並新增證據包專項。驗證不同的來源證明狀態、成功與資料不足的舊 Run、縮減分享資料、同指紋重驗、變更檔案、缺外部成果、寫入拒絕及取消。輸出可攜的合成範例、資料範圍和接收端離線結果。DoD 為每種完整／部分結果可核驗，預設匯出符合資料最小化，資料庫與舊成果維持原樣。
```

### Stage 9｜拆開既有服務並穩定擴充入口

**目標與前置。** 設計、套件、執行、查詢的契約可重播。**風險與回復。** 每次移動一片，前後比較相同樣本，任一片可回到原 facade 委派。

```text
Codex Instructions
直接貼給 Codex。落實 RK15、RK16。先在 tests/test_workflow_service.py、tests/test_integration_mcp_cli.py 擷取設計、包、執行和查詢的公開回應與副作用。分片移動 flow_base/src/flow_base/core/service.py 的責任到同層合適模組，保留既有 facade。SDK 選用 flow_base/components/workflow_contracts/ 的既有公開責任，以及現有 graph/qualification.py、workflow_studio/src/workflow_studio/registry/ 和現行 Pack 契約。維護 docs/specs/domain-packs.md 並提供最小獨立 Adapter 範例和實裝測試。測舊包、公開匯入、錯版本、資格不符和去除私有 import，既有宿主可見 Streaming 依原入口驗證。輸出逐片 parity 證據、SDK 版本約定和回復路徑。DoD 為 CLI/MCP 與舊 Adapter 合約不變，第三方範例只用公開入口且可通過資格及執行。
```

### Stage 10｜用案例集驗證工作流演進

**目標與前置。** 原版比較、收據及既有回退入口都可用。**風險與回復。** 不符門檻時原工作繼續用原版，保持新版試做收據待補驗。

```text
Codex Instructions
直接貼給 Codex。落實 RK17。沿 flow_base/src/flow_base/evolution/ 的 proposal、comparison、promotion 接入具版本且可重用的合成案例集。依現有 tests/test_workflow_evolution.py 與 tests/studio/test_pattern_evolution.py 補固定、保留及異常案例，驗證原版和候選使用等值環境，輸出逐案品質差異與對應原收據。模型參與時使用者可見文字必須 Streaming，確認和品質以持久化結果表達。持續測採用、拒絕、例外留痕與 rollback，補 flow_base/docs/workflow-evolution.md 的操作說明。輸出案例摘要、比較結果和回退收據。DoD 為必要案例未達標時可完整回到原版本，採用時舊證據仍可查。
```

### Stage 11｜補足整合、回歸與邊界測試

**目標與前置。** Stage 1–10 合併成一份可重建候選。**風險與回復。** 測試環境與外部服務分離。壞候選停用並保留證據，從基準隔離還原。

```text
Codex Instructions
直接貼給 Codex。對 RK01–RK17 的合併候選逐案驗收，沿本計畫開頭的鎖定環境及維護指南執行既有 Runtime、Studio 與安裝包回歸。補 tests/ 和 tests/studio/ 尚無的邊界測試。測 0.4.5 遷移、跨庫終止恢復、活 WAL、Windows/WSL 效能、三平台整包、管理過的工作流相容、同版實際確認、來源選取預覽及比例、以及真實或明列替身的宿主 Streaming。使用無私人資料、無實際外送的證據包做黑箱走查。輸出各 RK 對應的 PASS/FAIL/BLOCKED/NOT_RUN、實際命令、平台、報告、候選 SHA、失敗原樣及回復證據。DoD 為必要正確性、相容性、品質與各適用採用閘門均有結果，功能綠燈不得覆蓋待驗的採用或原生環境。
```

### Stage 12｜文件化、追蹤與交付候選

**目標與前置。** 已拿到 Stage 11 報告與適用授權。**風險與回復。** 草稿在本機可修訂。公開 issue、發行與外部寫入各依授權和實際收據處理。

```text
Codex Instructions
直接貼給 Codex。執行 RK14 與文件交付。更新根 README、docs/maintenance.md、flow_base/docs/user-guide.md、顯示的已知問題及本規格下實作驗證紀錄。依 Stage 0 本機盤點查遠端，去重後為每項環境及暫置負例製作精簡 issue 草稿，明列負責角色、阻礙、驗收條件和證據。僅在有授權時建立／更新 issue 或發布，將可查 ID 或本機草稿索引寫回 DEVNOTE，按 Devnote 正式流程操作。做官方文件／候選實物版號核對、可用連結檢查、乾淨環境操作與還原測試。輸出候選、QA 收據、已知限制、確認過與未確認的 tracker 狀態、回復指引和發布狀態。DoD 為所有要求都可定位到證據、關閉條件和原候選，發布與合併等外部步驟如實列狀態。
```

### 規格文件驗證紀錄

2026-12-01 從專案根執行。`dist/rk-reliability-spec-qa/` 是本機檢查資料，含可重跑腳本和三張渲染圖。覆蓋與連結檢查需要原附件留在本機原路徑。

| 檢查 | 實際結果 |
| --- | --- |
| `python -B dist/rk-reliability-spec-qa/check_spec.py` | PASS。三份文件開頭與章節、17 項附件追溯及一對一驗收、13 個 Codex 階段、28 個本機連結和 3 個 SVG 結構一致。 |
| 以 `python -B` 執行 `spec-organizer` 的 `scripts/check_plain_language.py`，輸入 `docs/specs/reliability-and-release/user.md` | PASS。白話禁語掃描零命中。 |
| `python -B dist/rk-reliability-spec-qa/render_svg.py` | PASS。Chromium 渲染三張 SVG，文字均在畫布內。另目視核對架構圖及共用介面版型。 |
| 產品程式、真實宿主及遠端發行 | 本輪範圍為規格交付。驗收項及回復路徑已列在 Stage 0–12。原生平台、實際服務、效能採用與正式發布各依實作候選的證據更新。 |
