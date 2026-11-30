# 工作流設計與定稿整併驗證

## 內建交付技能 0.2.3

`routinekeel-internal-v023` 採 E2 證據。依序盤點工作入口、精簡作用域規則、接上內建資源，再驗證來源安裝與實際工具呼叫。0.2.2 的 `SKILL.md` 有 86 行且無內建讀取入口。0.2.3 的入口有 22 行，將初稿、送交及交付移入三個按需章節。既有 27 筆案例保留，新增兩筆早期載入案例。

| 檢查 | 證據 |
| --- | --- |
| 載入邊界 | `tests/test_workflow_design.py` 記錄檔案讀取。例行清冊讀取零份技能檔，`host_contract` 讀入口，`skill_section` 讀指定章節。未知章節拒絕且未建立工作。 |
| 實際宿主介面 | `tests/test_mcp_stdio.py` 透過 SDK 連線測試初始化提示及設計、藍圖兩個 MCP 工具。再用最終候選的底座及契約 wheel 啟動獨立 MCP stdio，兩個入口及按需章節均可讀取，未建立任何工作狀態。Studio `guide` 與分包測試共 10 項通過。 |
| 指令作用域 | 根、底座、Studio、字幕四份 `AGENTS.md` 分別為 16、16、9、10 行。逐份核對連結與本層獨有規則，測試確認新入口只有根層擁有。套件各有直接可讀的操作入口。現有適用目錄無 `CLAUDE.md`。 |
| SkillOps | `revise --require-security` 與 `evolve --require-security` 均通過。報告為 `dist/routinekeel-internal-v023-revise.json` 與 `dist/routinekeel-internal-v023-evolve.json`。 |
| sdist | Windows 沙盒阻擋 uv 暫存解壓。改為在工作區驗證每個 tar 成員並解壓，再以獨立目錄重建 wheel。核對八個技能檔，隔離 CLI 成功載入 0.2.3。 |
| 最終候選包 | `dist/candidate-internal-skill-023-final/release/` 的五份 ZIP 完整性與 SHA-256 均通過。底座和 Studio 的技能目錄與 `source.zip` 各自包含與來源逐位元組一致的八份檔案。解壓後的 CLI、套件結構及 Agent 指引專項 7 項通過。見 `dist/routinekeel-internal-v023-final-package.xml`。 |
| 例行執行 | 較早一輪 20 項通過，複製範例的第二次 CLI 超過 45 秒測試上限。使用最終候選包獨立重跑，同一案例通過，包含空清冊、首次執行、第二次快取及成果內容。見 `dist/routinekeel-internal-v023-clean-workspace.xml`。 |
| 工作契約回歸 | 技能載入、初稿確認停點、同版校閱、CLI／MCP 續作及中斷回復的 8 項專項全數通過。見 `dist/routinekeel-internal-v023-focused.xml`。涵蓋設計與藍圖補強全部 74 項的擴大測試未跑完。 |

本次證據支持應用程式的載入順序、範圍及既有工作入口。Codex 等桌面模型的實際觸發、工具選用與原事故軌跡尚未重播。來源回復點在 `dist/internal-skill-023-rollback/`，安裝環境以同批底座及 Studio 套件回復。

[技術規格](technical.md) · [分階段開發計畫](implementation-plan.md)

## 本階段驗收結案

2026-11-29，工作流設計與定稿整併的 Stage 0–7 本機驗收與交付通過。Windows／WSL 效率驗收涵蓋 80 對、16 組，Windows 設備維護通知通過 20 個受控案例。Codex 與 Claude Code 的對話問答、定稿及執行均有實測證據。候選包、回復方式與可重跑命令見下方紀錄。

使用者確認本機 Cowork 的定稿與執行、原生 macOS 驗收可移到後續階段。兩項維持待實機狀態。驗收決定與套件指紋記於 `dist/workflow-design-finalization/stage7-acceptance-closeout.json`。

## Stage 0　固化基線與回復點

2026-11-28，基準提交 `1800fc7`。本機 Windows 使用底座及 Studio 各自的 CPython 3.12.11。已辨識 Codex CLI 0.147.0、Claude Code 2.1.252、uv 0.8.8。WSL 的 OpenClawGateway 在預設沙箱內拒絕查詢，經允許後確認 Python 3.12.3。Cowork 實際會話與原生 macOS 留待宿主及發行矩陣驗證。

| 檢查 | 結果與證據 |
| --- | --- |
| 原流程、預檢、上傳、MCP、安裝、執行與回退 | Windows 首輪 55 項通過、5 項失敗。逐項補驗後 60 項均有通過證據。原批次 `dist/workflow-design-finalization/stage0-regression.xml` |
| Windows 短路徑 | 預設測試暫存含井字符，改用工作區內短路徑。測試替身原先同時攔到 Python 查 Windows 版本的程序，範圍改為只模擬 uv 安裝後 2 項通過。收據 `stage0-staging-retry-final.xml` |
| Studio 附件與匯出 | 底座測試環境缺 Studio 的 Pillow。以既有 Studio Python 重跑整檔 4 項通過。收據 `stage0-studio-export.xml` |
| 設備通知案例史實 | 讀取舊工作區原始及改用 Outlook 外掛的兩個版本。原版有 17 個節點、20 項案例與 4 個郵件相關節點。兩版品質契約的 SHA-256 均為 `a8fb7e9e54a4375466a56c868425a126ebadbd26f896e68cdbc87dbe329682ed`。量測使用合成的草稿與直寄文字樣本，完整業務案例仍在 A02 驗收 |
| 資料回復點 | 以隔離的 SQLite v8 工作區備份再還原，`integrity_check=ok`，原流程識別與版本可讀。證據 `dist/workflow-design-finalization/restore-probe/report.json` |
| 舊流程計時 | 20 次通過，均有建置與具名 Run 證據。對兩個樣本各跑 5 次冷啟動和 5 次暖啟動。原始結果為 `dist/workflow-design-finalization/stage0-baseline.json` |

### 量測口徑

| 樣本 | 設計至送交中位數 | 需求至可執行中位數 |
| --- | ---: | ---: |
| 本機文字／冷 | 4.156 秒 | 29.563 秒 |
| 本機文字／暖 | 0.984 秒 | 17.203 秒 |
| 通知模擬／冷 | 3.000 秒 | 30.406 秒 |
| 通知模擬／暖 | 0.906 秒 | 27.859 秒 |

每次樣本皆經歷 2 次設計確認、1 次交接匯出及 1 次匯入。此為固定答覆的本機實測，不代表使用者回覆所需的時間。

記錄從接受需求、送交、可啟動到正式測試 Run 的單調時鐘。兩版使用同一工作區形態、案例、固定答覆和模型條件。冷啟動每次使用新的工作區與 Studio 程序，暖啟動重用已建立的工作區與 Studio 連線。基線樣本固定輸入，模型與郵件用合成內容隔離。各樣本須有具名成果、候選驗證和真實 Run ID。樣本中若有失敗，保留錯誤與環境，再核對受影響的測項。

速度門檻照技術規格。需求至可執行的配對中位數至少縮短 20%，自動耗時中位數增幅上限 10%。人工確認既已確認且未改範圍的項目及手動匯入匯出均為 0。發行時原業務輸出、必要資格、資料去向及實際核准同樣納入驗收。

```powershell
$env:PYTHONPATH = 'flow_base/src;workflow_studio/src;flow_base/components/workflow_contracts/src'
$env:ROUTINEKEEL_STUDIO_PYTHON = (Resolve-Path 'workflow_studio/.venv/Scripts/python.exe').Path
& 'flow_base/.venv/Scripts/python.exe' tools/benchmark_workflow_finalization.py --output dist/workflow-design-finalization/stage0-baseline.json --samples 5
```

本階段回復採原 `1800fc7` 相符套件與已驗證的隔離備份。正式工作區的資料及工具設定維持原狀。

## Stage 1　同一筆工作交付可執行版本

2026-11-28，Windows。新增 `workflow-design` CLI 與 `workflow_design` MCP 工具，沿既有 Studio 校閱、底座補強和候選驗證。使用者在同一份完整流程校閱作一次送交確認。底座讀取確認證據並自動接續，保留原工作 ID。受測工作區沒有公開中間匯出。非安裝的已定稿版本用 `workflow_id@version` 可從底座正常計畫、佇列及執行。

| 驗證 | 證據 |
| --- | --- |
| 可執行版本及舊入口 | `stage1-regression.xml`，12 項通過。清單之外的已定稿版本成功執行兩次，含 MCP 計畫與工作佇列；安裝意圖成功安裝和執行。Graph Builder 及舊 Studio 雙輪確認照原入口驗證 |
| 失敗候選 | `stage1-failed-candidate.xml`，1 項通過。具名驗收輸出不符時保留原工作和缺口，沒有可執行版本或正式安裝 |
| Studio 舊匯出 | `stage1-studio.xml`，4 項通過。含舊檔指紋、技能附件、拒絕及過期內容 |
| 靜態檢查 | 新模組、測試、基線腳本及 Studio 變更的 Ruff 檢查通過 |

收據位於 `dist/workflow-design-finalization/`。原始第一次定稿執行驗證發現輸出路徑保護，第二輪發現目錄預覽讀取位置。已分開可執行套件保存與成果目錄，並由計畫讀取實際套件位置，重跑使用正常 CLI／MCP／Runtime 通過。Stage 2 再把實質工具取捨移入確認、接上題型與補件續作。

回復可停用此新入口，保留舊 Studio 及藍圖補強工具。既有資料表結構維持相容，新工作與定稿版本的內容仍可供版本查核。此階段未調整正式已安裝的使用者工作區。

## Stage 2　流程確認前的工具與案例選擇

2026-11-28，Windows。Studio 預檢沿用底座實際工具清冊與同一綁定方案解析，回傳具名選擇題、是非題及文字題。宿主可提交部分實際回覆，也可在同一則回覆呈現工具選擇、案例方式和送交核准。底座在啟動後續工作前核對已選方案與最新範圍。新增未選方案可保留同範圍決策，已選方案變動會保留同一工作並列出差異。

- `stage2-regression.xml` 10 項通過。涵蓋正常 CLI／MCP 執行、合成試做、首次安裝待實際執行、過期題目、文字輸入、同一工作選擇及工具變動後的重新選擇。
- `stage2-negative-reply-final.xml` 1 項通過。保存「否」與對話參照，回到同一草稿，未啟動候選。
- Outlook 外掛選擇使用測試指引與合成內容，無實際外部寄送。原業務流程的 20 項端到端驗收仍依 A02 及 Stage 6 取證。

收據目錄為 `dist/workflow-design-finalization/`。若需回復，可改用舊補強入口，保留已完成的確認、選擇及資格收據。後續 Stage 3 驗證程序中止、跨宿主競寫、實質設計修訂、歷史版與既有正式版本。

## Stage 3　續作、修訂及正式版本採用

2026-11-28，Windows。本階段新增同一工作查找、暫停、續作、封存與解除封存。工作流版本在派送前綁定唯一工作，候選失敗後可在原工作提高修訂，在新一輪確認後直接採用內部來源。從正式版發起改版，可使用獨立變更案例及未見資料比較，並以同一版本範圍進行明確採用與回退。

| 檢查 | 已有證據 |
| --- | --- |
| 狀態和原位修訂 | `stage3-revision.xml`，2 項通過。封存再解除後回到原階段。候選失敗後同一筆工作採用修訂並取得可執行版 |
| 中止、競寫與既有回退 | `stage3-recovery.xml`，5 項通過。已確認後中止、跨客戶端續作、只允許一個寫入、原 Worker 回復及既有正式更新 |
| 版本競爭 | `stage3-version-reservation.xml`，1 項通過。多個工作申請同一版本時只接受原所有者 |
| 已安裝版本改版 | `stage3-update.xml`，1 項通過。v1.1.0 候選定稿後，v1.0.0 仍為正式版。比較與實際採用後更新至 v1.1.0，再把正式版回復至 v1.0.0 |
| 最新變更的舊入口與一般 Run 回歸 | `stage3-legacy-final.xml`，3 項通過。舊版完整訪談、匯出、執行、改善提案與回退，以及新版首次安裝與單獨定稿均通過 |

受測範圍為隔離的 Windows 工作區，實際更新與回退透過既有套件收據。原版本及正式工作區可依舊底座機制回復，工作歷史保留在既有本機儲存。

## Stage 4　跨宿主驗收

2026-11-28，Windows。新增宿主工具契約、具體 Graph 與校閱樣本，以及適合對話的小型回覆。原完整資料可依章節讀取與核對指紋。Claude Code 實測曾將 62.4 KB 校閱回覆截成預覽，改為對話格式後同一路徑能完成。

| 環境 | 目前證據 |
| --- | --- |
| Claude Code 2.1.252 | 實際 CLI 發現 stdio 伺服器，以本機合成模型經 MCP 建立、校閱、定稿、計畫及佇列執行，具名輸出 `original=host smoke`、`upper=HOST SMOKE`。`stage4-claude-unique/report.json` |
| Codex CLI 0.147.0 | 實際 CLI 以測試範圍的工具允許清單及本機合成模型，完成相同流程與具名輸出。`stage4-codex-required/report.json`。臨時參數限測試程序 |
| Claude Desktop 6.28899.6.0 的本機 Cowork | 使用者授權暫時連線至隔離工作區。實際 Cowork 已發現伺服器、建立工作、保存合成草稿及校閱，並等待使用者對此版本送交定稿的答覆。工作狀態已核對為 `needs_review` |
| Windows 發行候選 | `stage4-package-replay/windows-local-delivery.json` 通過，含整合版與獨立 Studio 冷啟動、底座隔離執行及具名輸出。發行檔位於 `dist/candidate-workflow-finalization-stage4/release/` |

收據位於 `dist/workflow-design-finalization/`。Cowork 僅臨時設定一條 MCP 連線，驗證後須還原並核對原始設定指紋。工具名稱清冊限當次 MCP 連線，外掛安裝及帳號權限由各宿主管理。

Cowork 工作 `design_c1c4af04263a9d4cc8072b42bf6b898e` 仍是 `needs_review` 第 3 版。已核對送交答覆的格式及章節指紋，使用者會在原會話送交。Claude Desktop 的測試連線與側邊欄設定已還原，原始檔案逐位元組一致。兩個 CLI 宿主的封包端到端證據分別為 `stage4-codex-package-final/report.json` 與 `stage4-claude-package-final/report.json`。

最新 `workflow-finalization-trial-planner` 的 Windows 發行候選亦使用實際 Codex 及 Claude Code CLI 通過本機合成驗證。兩者完成送交、執行佇列及具名輸出 `host smoke` 和 `HOST SMOKE`，分別見 `dist/rkh/codex-isolated/report.json` 及 `dist/rkh/claude/report.json`。Codex 第一次測試發現測試連線與既有宿主設定同名。測試以獨立的暫時 MCP 名稱重跑後通過，沒有寫入使用者設定。

交接續作候選 `workflow-finalization-handoff-replay` 的最新版 Windows 完整旅程也由兩個實際 CLI 各自通過。Codex 與 Claude Code 都經 MCP 回填合成文字、選擇與是非題，送交一次，接續安裝與執行，核對具名輸出後產生分享 ZIP。另實測 Codex 送交後關閉，Claude Code 查詢原工作並用 `advance` 續作試做。Windows SQLite 收據核對兩次試做派送使用同一 `build_id`，確認一次，最後同版執行與分享。證據 `dist/rkj/codex/report.json`、`dist/rkj/claude/report.json`、`dist/rkj/cross-host/report.json` 與 `stage7-windows-cross-host-audit.json`。這輪使用合成模型回覆，原生問答畫面仍需真人走查。

## Stage 5　分享與移轉

已定稿版本可先預覽，再以版本、目標路徑、技能清單指紋及實際確認匯出。分享包重組受控執行器、流程與經確認的技能資料，保留必要的執行與品質規則，移除本機 Studio 歷史識別。核對原候選、分享包本身與接收端 IR 和 wheel，分別保存來源及分享檔的指紋。若資料格式不可檢查、含私人資料或移除會改變行為，保留原版本並提示改成可攜的具名輸入後重驗。

`stage5-sharing-final.xml` 共 7 項通過。涵蓋定稿前拒絕、目標位置與覆寫防護、版本與核准範圍、巢狀技能包、私人或無法稽核的資料、以及接收端經 MCP 匯入後重新綁定和執行。接收端 MCP 客戶端離開後若試做程序已終止，沿原工作續做。此案例以不同工作區獨立執行 `graph_copy@1.0.0`，輸出 `original=移轉 sample`、`upper=移轉 SAMPLE`。

故障可停用新的分享入口。已完成的分享檔與原定稿仍由各工作區保存，移轉端可沿原驗證入口處理缺少的資源。

## Stage 6　整合、回歸與量測

測試包位於 `dist/candidate-workflow-finalization-stage6/release/`，發行摘要為 `versions.json`。整合 ZIP 的 SHA-256 為 `f90e4760a3c0c599e2ddff9e334a898e35288c6f11b57f99104bc84890b5ac48`。該候選打包後，原始碼樹另更新了操作文件和發行引導，最終交付包須重新建置和核對。

| 查核 | 結果與證據 |
| --- | --- |
| Windows 定稿送交契約 | PASS。`stage6-submission-contract.xml` 共 3 項。把 `question_id` 放在頂層或送 `decision=yes` 都會收到明確提示，工作版次及答案維持原值。使用內建範例提交實際拒絕會保存答覆並回到原草稿。亦通過定稿後執行及按請求安裝兩條路徑 |
| Windows Stage 6 候選冷啟動 | 未完成。整合包已取得成功啟動輸出。原包裝驗證在整合和獨立兩輪共用的 400 秒上限結束前未取得獨立 Studio 收據。Stage 4 同類檢查的通過證據仍適用於其原候選 |
| Windows 安裝續作候選冷啟動 | FAIL 測試路徑。整合包的 `routinekeel-contracts` 安裝在巢狀的 uv 快取路徑寫入時收到 Windows os error 3。原日誌 `stage6-windows-install-package/windows-cold-integrated.log`。同候選的 WSL 冷啟動已通過，Windows 重驗採工作區內的較短測試路徑 |
| WSL 2／Linux CPython 3.12.3 | PASS。`stage6-wsl-package.json` 記錄整合包及獨立 Studio 以全新虛擬環境啟動。從已安裝 wheel 跑完全套 `test_workflow_design.py`，22 項通過，含版本執行、安裝、拒絕與錯誤提示、分享往返、版本採用及回退。收據 `stage6-wsl-linux-installed-full.xml` |
| A02 舊設備案例 | FAIL 原合成素材 19/20。兩版既有預期相同，但原 `draft` 合成素材含一筆今日到期，品質契約要求一筆即將到期。原素材和 `.whl` 內的素材程式雜湊一致。同一 Adapter 改用隔離的一筆明日到期資料後，草稿案例符合原預期，報告 `stage6-equipment-cases-controlled.json`。兩輪均無實際 Outlook 連線或寄送，範圍為領域 Adapter、勾稽、交付及模擬 Outlook 回執 |
| A12 首輪 Windows 量測 | FAIL。`stage6-unified-benchmark.json` 的 20 個樣本中有 8 個超過 90 秒的觀測上限。文字暖啟動 5 次中位數為 43.922 秒，基線為 17.203 秒。部分逾時工作之後在原工作留下候選或安裝收據。已啟動新版同機交錯配對量測 |
| A12 首輪 WSL 配對量測 | FAIL 速度門檻。`stage6-wsl-paired-benchmark.json` 共 20 對，每項均有具名結果。文字冷／暖和通知模擬冷／暖的配對耗時中位數分別增加 3.483%、11.638%、0.730%、9.120%。新流程各只一次設計確認，手動交接匯出及匯入各為 0。這輪使用已安裝候選，後續效能修正須以新候選重測 |
| A12 移除重複解析及初始化後的 WSL 配對量測 | FAIL 20% 的速度門檻，PASS 自動處理增幅上限。`stage6-wsl-status-source-paired-benchmark.json` 共 20 對，全數有具名結果。文字冷／暖和通知模擬冷／暖的逐對耗時改善中位數分別為 7.624%、7.266%、3.372%、5.062%。本輪使用套件的獨立環境副本驗證修訂程式 |
| A12 候選隔離程序內重用唯讀 Planner | 暖組 PASS、冷組 FAIL。`stage6-wsl-isolated-planner-paired-benchmark.json` 共 20 對，全數有具名結果。文字冷／暖和通知模擬冷／暖分別縮短 15.025%、31.499%、19.689%、28.795%。試做仍走相同唯讀規劃、隔離載入、具名結果與候選驗證，直接在已隔離的試做程序呼叫 Planner。這輪使用獨立原始碼副本 |
| A12 冷啟動優化後的 WSL 配對量測 | 3 組 PASS、文字冷啟動 FAIL。`stage6-wsl-cold-tuning-paired.json` 共 20 對，四組依序縮短 17.349%、28.196%、23.746%、33.377%。同一隔離副本的 25 項工作流測試和通用節點清單複本測試通過，收據 `stage6-wsl-cold-tuning-suite.xml` 及 `stage6-wsl-cold-tuning-contract.xml` |
| A12 最新發行候選的 WSL 配對量測 | 3 組 PASS、文字冷啟動 FAIL。`stage7-wsl-trial-planner-paired-benchmark.json` 共 40 對，文字冷／暖、通知模擬冷／暖依序改善 17.734%、27.967%、23.524%、33.098%。每個樣本均有版本、建置及 Run。數據來自從 ZIP 安裝的底座與 Studio，固定答覆不含人工等待 |
| A12 最新套件的 WSL 宿主連線配對量測 | 4 組 PASS。`stage7-wsl-host-session-paired-benchmark.json` 共 40 對，文字冷／暖、通知模擬冷／暖依序改善 24.267%、26.987%、30.261%、34.227%。冷啟動每個樣本各開一條全新的 Studio 連線，新舊流程在同一樣本條件下都重用該連線。此補測保留上述獨立 Studio 命令條件的結果 |
| A12 先前啟動的 Windows 交錯配對 | 診斷資料。`stage6-windows-paired-benchmark.json` 共 20 對，文字冷／暖分別變慢 7.775% 與 17.753%，通知冷／暖分別縮短 22.712% 與 4.951%。該輪使用工作樹的開發環境，執行期間仍有原始碼變更及其他驗證，正式候選需在固定來源與較穩定的負載重測 |
| A12 固定候選的 Windows 命令程序配對 | FAIL。`stage7-windows-equipment-recheck-paired-benchmark.json` 使用從 ZIP 安裝的 `workflow-finalization-equipment-recheck`，20 對均完成並產出預期結果。文字冷／暖、通知模擬冷／暖的配對等待時間中位數各增加 10.894%、10.254%、13.397%、20.611%，四組均超過 10% 自動處理增幅上限。冷樣本逐次啟動 Studio 命令程序，Windows 宿主連線模式須另外量測 |
| A12 固定候選的 Windows 宿主連線配對 | 20 對均完成，四組皆未達 20% 縮短目標，且自動處理增幅皆在 10% 以內。`stage7-windows-handoff-host-paired-benchmark.json` 使用已安裝的 `workflow-finalization-handoff-replay`。文字冷／暖、通知模擬冷依序增加 1.485%、5.659%、1.252%，通知模擬暖縮短 0.198%。每個冷樣本各開一條新 Studio 連線並沿用，案例與答覆為合成資料 |
| A12 暫存寫入候選的 Windows 宿主配對 | FAIL 效率門檻。從 ZIP 安裝的 `workflow-finalization-disposable-writes` 完成 20 對，全部產出預期結果。依序為文字冷／暖與通知模擬冷／暖，配對可執行時間中位數增加 16.388%、20.584%、11.907%、11.368%，四組均超過 10% 自動處理增幅上限。整併路徑每案僅一次確認，人工匯入及匯出均為 0。`stage7-windows-disposable-writes-host-paired.json` 記錄完整樣本 |
| A12 暫存寫入候選的 Windows 命令程序配對 | FAIL 效率門檻。從 ZIP 安裝的 `workflow-finalization-disposable-writes` 完成 20 對，全部產出預期結果。依序為文字冷／暖及通知模擬冷／暖，可執行時間的逐對中位數增加 11.160%、18.184%、9.890%、13.155%；通知模擬冷符合 10% 自動處理增幅上限，四組皆未達縮時 20%。整併路徑每案一次確認，人工匯入與匯出均為 0。證據 `stage7-windows-disposable-writes-command-paired.json` |
| A12 案例暫存候選的 Windows 宿主連線配對 | 20 對功能全部通過；獨立核對 30 組案例的輸出雜湊及觀察紀錄。文字冷／暖、通知模擬冷／暖，配對可執行耗時中位數增幅 29.936%、28.757%、24.311%、22.595%，四組未達 20% 縮時與 10% 自動處理增幅上限。證據 `stage7-windows-case-storage-host-paired.json`、`stage7-case-storage-paired-audit.json`、`stage7-windows-case-storage-host-evidence-audit.json` |
| A12 案例暫存候選的 Windows 命令程序配對 | 20 對功能全部通過，獨立核對 30 組案例的輸出雜湊與觀察紀錄。文字冷／暖、通知模擬冷／暖，配對可執行耗時中位數增加 24.947%、17.893%、15.786%、20.177%。四組均未達縮時 20% 及自動處理增幅上限 10%。證據 `stage7-windows-case-storage-command-paired.json`、`stage7-windows-case-storage-command-evidence-audit.json` |
| A12 案例暫存候選的 WSL 兩種正式配對 | 宿主連線和命令程序各 20 對，所有樣本成功。文字冷／暖、通知模擬冷／暖的逐對縮時，宿主連線為 32.821%、38.152%、42.966%、47.674%；命令程序為 24.066%、38.387%、33.609%、47.595%。八組均通過 20% 縮時及自動處理上限。證據 `stage7-wsl-case-storage-host-paired.json`、`stage7-wsl-case-storage-command-paired.json` 與 `stage7-case-storage-paired-audit.json` |
| Windows 隔離試做 I/O 診斷 | 同一已安裝候選的兩個設備合成案例重播四次，正常寫入耗時 28.006、31.071 秒，僅對可丟棄的測試子目錄略過 146 次檔案同步時耗時 17.326、18.554 秒，四次均產出預期結果。`dist/rkp/installed-trial-flush-probe.json` 記錄數據。產品仍使用正常寫入，這組診斷無 A12 判定 |
| 暫存寫入調整候選的 WSL 裝包後回歸 | PASS。整合包與獨立 Studio 冷啟動均通過。隨附範例 ZIP 按發行指紋解壓後，沿同一隔離候選完成 44 項定稿與日誌回歸、2 項暫存寫入邊界及驗證程序退出測試，另重跑 A03／A07／A10 既有 30 項裝包後矩陣。證據為 `stage7-wsl-disposable-writes-retry.xml`、`stage7-wsl-disposable-writes-durability-boundary.xml`、`stage7-wsl-disposable-writes-boundary-matrix.xml` 與兩環境啟動收據 |
| 暫存寫入調整候選的 Windows 啟動 | PASS。從已核對指紋的整合與獨立 ZIP 在新工作區啟動。第一次離線嘗試缺 `annotated-types` 快取，將先前已驗證的套件快取複製到同一測試目錄後續跑通過。兩個環境與整合包 SHA-256 見 `dist/rksd/windows-installed.json` |
| Windows 暫存寫入調整的驗證程序重播 | 兩個固定合成設備案例各重播四次，實際驗證子程序均通過，兩個輸出指紋逐次相同，且有完整進度與驗收材料。正常同步耗時 77.922、59.907 秒，暫存寫入調整後為 67.362、56.268 秒。`dist/rkp/windows-real-verifier-replay.json` 為開發程序診斷，同時有其他回歸在跑，A12 以正式配對為準 |
| Windows 並行事件記錄回歸 | 首輪 93 項中 92 項通過，100 筆並行事件的測試因 `flight.lock` 逾時，單獨重跑及前一版已裝 wheel 都重現。源碼修正先協調同程序執行緒，再以剩餘時間取得跨程序檔案鎖。Windows 源碼已通過並行 100 筆、兩程序共用鎖及逾時錯誤碼共 3 項。對照收據 `dist/rkp/previous-wheel-event-concurrency.xml`、`dist/rkp/event-lock-fix-windows.xml` |
| Windows 階段診斷 | `stage7-windows-phase-timing.json` 依工作收據的 UTC 事件拆解。文字冷／暖的試做建置中位數由 19.855／21.905 秒降至 19.084／20.122 秒，試做程序外的合計時間由 4.303／1.716 秒增至 6.747／4.464 秒。通知模擬的試做建置及程序外時間都增加。程序外含設計、派送前準備、輪詢及版本提交。量測的 `design_seconds` 在舊路徑止於 Studio 匯出，在整併路徑含啟動底座定稿；`ready_seconds` 的起迄點相同。階段歸因須依同一類生命週期事件 |
| Windows 宿主連線的定稿登錄診斷 | 依配對樣本已提交的 UTC 事件，文字冷／暖及通知模擬冷／暖的隔離試做中位數均縮短（4.479→4.001、4.273→3.755、5.148→4.296、5.372→4.589 秒）。整併路徑在安裝後新增的版本登錄中位數分別為 2.162、1.947、1.462、1.469 秒。`stage7-windows-disposable-writes-host-phases.json` 保留各階段個別樣本；A12 採正式配對的完整時間 |
| Windows 命令程序的文字階段診斷 | 同批文字冷／暖各 5 對的 UTC 收據顯示，隔離試做中位數由 3.714／3.717 秒降至 3.047／3.154 秒。整併路徑安裝後登錄中位數為 1.347／1.414 秒。`stage7-windows-disposable-writes-command-phases.json` 為已完成文字樣本的階段資料；四組整體效率以正式配對報告判定 |
| 定稿版執行目錄與安裝重驗精簡 | 修正後新定稿的執行目錄只保存已驗證的 wheel。完整候選 ZIP 供安裝、分享及指紋驗證；暫存重驗只解出驗證器使用的 manifest 與 wheel。Windows 以同一份已驗證候選做五次交替寫入，執行目錄落盤中位數由 0.9876 降至 0.0457 秒。WSL 原始碼隔離副本通過 6 項定稿、執行、分享及必要驗證、舊版七檔目錄執行和正式版本採用回退。證據 `dist/rkp/windows-finalized-wheel-only-profile.json`、`stage7-wsl-wheel-only-validation.xml`、`stage7-wsl-wheel-only-legacy-runtime.json`、`stage7-wsl-wheel-only-rollback.xml` |
| A12 新候選效能差距估計 | 按目前 Windows 兩組完整配對，若整併路徑的每次樣本各省相同秒數，八個分組需省 2.794 到 4.128 秒才滿足 20% 縮時。以版本目錄的 0.9419 秒受控寫入收益代入，仍需省 1.852 到 3.186 秒。`stage7-windows-version-storage-gap-estimate.json` 保存計算；門檻依新版完整配對判定 |
| A12 案例暫存候選首組 Windows 階段資料 | 宿主連線的文字冷啟動已跑完 5 對。舊／新兩路徑的可執行耗時中位數為 10.953／14.250 秒。按同類持久化事件拆解，試做到可安裝的中位數為 4.067／4.884 秒，整併路徑安裝後登錄為 0.669 秒。來源 `stage7-windows-case-storage-host-phases.json`。完整報告出爐後以逐對資料重算四組的 20% 縮時及 10% 自動處理增幅門檻 |
| Windows 文字冷啟動試做尾段定位 | 以同一批 5 對已驗證候選的檔案時間計算，建包至最後試做進度的中位數為 1.475／1.133 秒，最後進度至驗證收據為 0.651／2.092 秒。兩臂各保留 5 個驗收檔。文字暖啟動 5 對同一尾段為 0.865／2.387 秒。尾段包含案例比對、結束子程序與保留證據，待整機配對結束再用相同已驗證檔案比較同步複製策略。證據 `stage7-windows-case-storage-evidence-tail.json` |
| Windows 設備冷啟動及驗收證據對照 | 宿主連線 5 對可執行耗時中位數為 16.688／20.188 秒。試做最後進度到驗證收據的中位數為 1.416／3.832 秒，每案保留十個檔案。以完成的 16 對工作區盤點兩臂 22 組案例，驗證建置、實際保留結果雜湊及觀察紀錄全數吻合。證據 `stage7-windows-case-storage-host-evidence-audit.json` 與 `stage7-windows-case-storage-evidence-tail.json`。完整效率門檻以正式配對報告重算 |
| Windows 宿主連線的效能差距拆解 | 對同批完整配對，把整併各樣本的最後試做進度到驗證收據、安裝後版本登錄這兩段假設為零，四組縮時仍分別只有 −2.072%、−2.236%、4.980%、11.840%。這是定位其餘差距的上限估算。證據 `stage7-windows-case-storage-host-phase-gap.json` |
| Windows 宿主連線的確認前耗時與就緒工具預覽 | 按 Studio 實際提交版次拆解，四組的準備到校閱中位數增幅約 0.18 到 0.51 秒。整併路徑 40 個初稿及校閱提案皆無能力缺口，原預覽仍執行缺口選項生成。已使就緒路徑沿用可用工具，不進入缺口選項生成；能力預檢和有缺口時的工具選項沿既有路徑。Windows 源碼回歸已通過，尚未併入正在執行配對的套件。證據 `stage7-windows-case-storage-host-design-phases.json`、`dist/rkp/ready-tool-preview-unit.xml` |
| 底座補強預檢共用驗證過的案源 | 能力解析後沿用從案源 ZIP 核對指紋及驗證過的 Graph，避免為補強再讀草稿摘要及歷史建置收據。沒有能力缺口時沿用該次觀測，而且不再要求宿主準備方案或重算缺口選項。能力查詢公開契約維持原報告格式。Windows 集中測試確認就緒狀態與驗收選項一致。證據 `dist/rkp/ready-preflight-unit.xml`。此源碼調整待進下一候選 |
| 補強狀態與同請求選擇合成試做 | 外層沿用工作鎖序列化，內層完成必要 Runtime 初始化後，以已提交狀態進行重送、取得版次及寫入前核對。新建定稿當次已完成案例預檢且選擇合成試做時，依已校閱範圍保存選擇並沿用原結果。觀察實跑、稍後答覆及範圍變更仍執行完整預檢。Windows 3 項集中測試通過，涵蓋重送、案源替換、同案重用及範圍變更。證據 `dist/rkp/synthetic-review-state.xml` |
| 安裝前記憶體驗證原型 | 使用新版 Windows 已完成的合成候選，以已讀取的套件位元組進行原本的 IR、wheel SHA-256、RECORD 及建置收據驗證，避免另解出暫存目錄。合法套件與現行磁碟路徑回傳相同結果。更新外層雜湊後的錯誤 RECORD 仍被拒絕，修改 Graph 時也有相同拒絕結果。證據 `stage7-in-memory-package-prototype-proof.json`。原型尚待裝包與階段計時 |
| Windows 同步複製與預檢開銷細部量測 | 逐檔同步／並行同步中位數為文字 1.933／1.918 秒及通知 3.169／2.936 秒。記憶體套件重驗約省 1.5 毫秒，同案合成試做沿用校閱約省 27.3 毫秒。WSL 原型初輪 18 項通過，宿主準備一項因漏帶 `report_case.json` 失敗，補入同一隔離副本重跑通過。證據 `dist/rkp/windows-case-storage-copy-profile.json` 與 `stage7-wsl-in-memory-package-host-setup-retry.xml` |
| 單一耐久試做證據封裝 | Windows 三輪交替對照，逐檔同步與證據 ZIP 同步後產生檢閱檔的中位數為文字 2.019／0.661 秒，通知 3.239／1.177 秒。6 次合成檔遺失均可復原。已在隔離試做接入有大小上限的證據封裝，正式變更時允許依已驗證封裝修補檢閱檔，只讀操作核對封裝本身，大型案例沿原逐檔同步。證據 `dist/rkp/windows-trial-evidence-bundle-profile.json` 及 `dist/rkp/trial-evidence-bundle-recovery-proof.json` |
| WSL 隔離 SQLite 診斷 | 同平台已驗證的本機文字和通知合成候選共 12 次執行，分別使用原設定、保留 FULL 連線、保留 NORMAL 連線。相同案例的輸出指紋每次一致，進度與觀察收據均產出。保留 NORMAL 連線的試做時間中位數由 0.1918／0.2993 秒降至 0.1452／0.2742 秒。`stage7-wsl-sqlite-trial-diagnostic.json` 為診斷證據；Windows 同條件比對待原配對與設備測試完成 |
| Windows WAL 可見性對照 | 暫存資料庫保留連線時，一般唯讀查詢可讀到已提交的修訂版 2；現行計畫查詢使用的 immutable 模式只看見 checkpoint 的修訂版 1。`dist/rkp/windows-sqlite-plan-visibility.json`。Windows 試做對照加入不保留連線的 NORMAL 模式，以分辨同步設定及長連線各自的影響 |
| Windows 暫存寫入及 SQLite 實際對照 | 五種模式各重播兩次文字與通知合成候選，共 20 次，逐案輸出指紋一致。案例暫存寫入中位數由 13.463／23.958 秒降至 10.496／22.491 秒；SQLite NORMAL 且每次關閉連線為 11.842／21.636 秒。正式原始碼只在隔離試做套用兩項調整，保留證據改用同步原子複製。兩個變更合用通過 WSL 隔離副本 7 項與 Windows 源碼 2 項重驗。完整 Windows 配對另測。收據 `dist/rkp/windows-sqlite-trial-diagnostic.json`、`stage7-wsl-combined-trial-storage-prototype.xml`、`dist/rkp/case-storage-native-unit.xml` |
| WSL 試做暫存檔與計畫快取對照 | 12 次合成試做的輸出指紋與證據一致。僅調整案例暫存檔的 flush 策略時，文字／通知試做中位數由 0.1885／0.2985 秒降為 0.1478／0.2778 秒；兩案例通知模擬共用計畫快取時為 0.3105 秒。證據 `stage7-wsl-case-storage-diagnostic.json`。Windows 對照加入案例暫存檔方案，證據和程序外進度照原契約落盤 |
| 案例暫存寫入與保留證據原型 | WSL 隔離副本 7 項通過。試做輸入與暫存輸出維持原子寫入；驗收證據、程序外進度及結果收據維持同步落盤，並同步複製正式保留的驗收檔案。涵蓋暫存寫入邊界、候選完整性、定稿、實際執行、分享及失敗留在原工作。證據 `stage7-wsl-case-scratch-prototype.xml`；新版套件的驗收另依實際發行包回報 |
| A02 設備工作流的 Runtime 冒煙驗證 | PASS 兩案。將已裝設備流程、綁定及必要資格收據唯讀複製到隔離目錄，以正常 Runtime 跑日期邊界與模擬直寄，兩案都有具名摘要和追蹤報告。`dist/rke/smoke.json` 記錄各階段 Run。後續完整 20 案改用最新發行候選執行，Outlook 仍只回填模擬回執 |
| A02 實際設備 Graph 的定稿前校閱 | PASS。用最新發行候選的 `workflow_design` 帶入原 17 節點及 20 個業務案例，匯入相同技能與原始研究收據。在同一筆工作得到四個工具選擇、一個驗收方式選擇與一個送交是非題。校閱顯示 Outlook、HTML 草稿及純文字直寄，沒有交付中間 ZIP。收據 `dist/rke/equipment-design-review.json` |
| A02 真實設備 Graph 的單次定稿送交 | PASS 送交。沿原工作第 4 版的校閱指紋保存合成核准，進入第 5 版的 `finalizing`。保存 20 案及「先安裝，於實際執行時驗收」選擇，初檢顯示 13 個待資格驗證的節點。收據 `dist/rke/equipment-design-submit.json`。資格驗證沿同一工作提交已保存的合成案例 |
| A02 設備 Runtime 的完整業務案例 | PASS 20/20。`dist/rke/packaged-controlled-20.json` 記錄由現在的發行候選執行原已安裝 Graph，每案均有實際 Run ID 與預期具名成果。草稿仍依原契約驗收一筆即將到期設備，測試素材的保養到期日改為明日。勾稽不符和寫入失敗亦以隔離資料注入。外部通訊為 0 |
| A02 同一設計工作完成定稿、安裝與版號執行 | PASS。工作 `design_bcf979690a13caa2387ef7683d0633bf` 的 13 個節點資格均通過。沿一次合成送交取得 `equipment-maintenance-notification@1.0.0`，安裝收據保留首次實際執行待驗收標記。以版本號執行沒有歷史資料的合成案例，摘要、追蹤報告和模擬直寄均符合原預期。收據 `dist/rke/equipment-design-final-run.json` |
| A02 暫存寫入調整候選的 Windows 設備重驗 | PASS 兩案。從新版整合 ZIP 安裝的 Runtime，在隔離工作區完成 HTML 草稿與首次執行的模擬直寄。具名結果分別為 `draft_saved` 與 `submitted`，外部通訊 0。草稿使用一筆明日到期的受控素材，收據 `dist/rksd/equipment-smoke-v2.json` |
| A02 暫存寫入候選的 Windows 設備全案與交付證據 | PASS 20/20。使用從 `workflow-finalization-disposable-writes` 安裝的 Runtime，對原設備 Graph 全案輸入及合成 Outlook 回執執行。逐案以 Run 勾稽已發佈交付、具名輸出及交付清單，核對 120 個實體檔案雜湊；外部通訊為 0。收據 `dist/rksd/equipment-controlled-20.json`、`dist/rksd/equipment-controlled-delivery-audit.json` |

A12 的設備通知量測採用兩個合成輸入，使用回傳原文及大寫的測試流程。A02 另從已安裝的原設備通知 Graph 重播完整 20 案，檢驗設備判斷、通知草稿策略與交付檔案。耐久證據候選的 Windows A02 重驗通過 20/20，獨立核對 20 筆已發布交付及 120 個實體檔案雜湊，實際外部通訊為零。首次啟動因沙箱無法解析既有安裝路徑而中止，使用同一發行包在隔離工作區重跑通過。證據 `dist/rkeb/equipment-controlled-20.json`、`dist/rkeb/equipment-controlled-delivery-audit.json`。
| A03／A07／A10 聯合回歸 | PASS。`stage6-wsl-boundary-matrix.xml` 26 項通過，含真實本機 stdio `tools/list` 及同名路由、撤回授權、宿主代派模擬收據、舊 v1 匯入、必要驗證缺失、受阻候選與原工作續作 |
| A03／A07／A10 最新候選聯合回歸 | PASS。`stage7-wsl-handoff-boundary-matrix.xml` 的 30 項測試全數使用 `workflow-finalization-handoff-replay` 裝好的 wheel。涵蓋必要驗證器缺失時禁止建置或安裝、工具與資格撤回、同名工具路由、舊版匯入、環境重驗範圍、交接重送及隔離本機寫入 |
| A03 實際 IR 與 wheel RECORD 異常 | PASS。新版 WSL 裝包後邊界矩陣通過 32 項，包括兩項實際修改候選內容的測試。錯誤 IR 回 `IR_SCHEMA_INVALID`，wheel 內部 RECORD 指紋不符回 `CONTRACT_MISMATCH`。兩案均在候選試做前阻擋安裝、保存原草稿，修復後沿同一草稿建置並安裝。收據 `stage7-wsl-disposable-writes-integrity-matrix.xml` 及 `stage7-wsl-disposable-writes-integrity-reasons.xml` |
| A03／A07／A10 案例暫存候選裝包回歸 | WSL 已安裝最終 ZIP 的 32 項必要驗證、工具授權、隔離及版本相容測試全過。證據 `stage7-wsl-case-storage-integrity-matrix.xml` |
| A03／A07／A10 耐久證據候選裝包回歸 | 新版 WSL 已安裝套件通過 32 項必要驗證、授權、隔離及版本相容測試。證據 `stage7-wsl-evidence-bundle-integrity-matrix.xml` |
| A08／A11 純文字 CLI | PASS。`stage6-wsl-plain-cli.xml` 以一般 `workflow-design` 命令收集文字、驗收策略與是非題，沿同一工作完成安裝，使用版本號產生 `plain text` 和 `PLAIN TEXT`，依實際確認匯出分享 ZIP。宿主原生問答另依各宿主收據判定 |
| A11 最新發行候選的附件與模型串流 | PASS 接口回歸。`stage7-wsl-attachments-stream.xml` 5 項通過，含 40×10 圖片的原比例資料、媒體預覽限制、過期問題、拒絕與增量回覆。`stage7-wsl-runtime-stream.xml` 4 項通過，以本機合成模型驗證逐段回報與執行終態。宿主畫面的實機原生問答另依各宿主收據判定 |
| A11 暫存寫入調整候選的附件與模型串流 | PASS。新版 WSL 裝包後重跑 5 項附件維度、問答範圍及串流介面測試，以及 4 項使用本機合成模型的 Runtime 串流測試。收據為 `stage7-wsl-disposable-writes-attachments-stream.xml`、`stage7-wsl-disposable-writes-runtime-stream.xml`。宿主原生畫面仍依實機收據判定 |
| A11 案例暫存候選附件及模型串流 | WSL 從新版 ZIP 安裝後通過 5 項附件、問答及串流介面測試與 4 項 Runtime 串流測試。證據 `stage7-wsl-case-storage-attachments-stream.xml`、`stage7-wsl-case-storage-runtime-stream.xml` |
| A11 耐久證據候選附件及模型串流 | 新版 WSL 已安裝套件的 5 項附件與問答介面、4 項 Runtime 串流均通過。證據 `stage7-wsl-evidence-bundle-attachments-stream.xml`、`stage7-wsl-evidence-bundle-runtime-stream.xml` |
| A08／A11 完整宿主測試腳本 | PASS 合成 SDK stdio 驅動。在最新 WSL 候選回填文字、選擇題和是非題，保存 `synthetic_trial`，一次送交後實際安裝和執行。輸出 `host smoke` 和 `HOST SMOKE`，分享 ZIP 的指紋與收據一致。`stage7-sdk-host-complete-journey.json` 只證明工具呼叫，不涵蓋各宿主畫面的原生元件 |
| A05／A08／A11 案例暫存候選的試做中斷與續作 | 已安裝 WSL MCP SDK 合成測試在確認後終止該案試做子程序，第二條 stdio 以 `advance` 使用同一工作 ID 和建置 ID 續作。一次確認、三種題型及執行均通過。結果 `host smoke`、`HOST SMOKE`，依明確請求匯出分享 ZIP，獨立核對其雜湊與已完成 Run。證據 `stage7-sdk-case-storage-worker-loss.json`、`stage7-sdk-case-storage-worker-loss-audit.json` |
| 本機 Cowork／原生 macOS | NOT_RUN。Cowork 原工作仍待實際送出定稿，原生 macOS 缺實機資料 |

Windows 配對量測使用同樣的合成輸入及固定答覆。兩路依樣本交替先後順序，暖啟動各保留自己的 Studio 連線。留存每對測試的時間、版本、Run ID 和交接步驟。

```powershell
$env:ROUTINEKEEL_STUDIO_PYTHON = (Resolve-Path 'workflow_studio/.venv/Scripts/python.exe').Path
& 'flow_base/.venv/Scripts/python.exe' tools/benchmark_workflow_finalization.py --path paired --samples 5 --timeout 360 --output dist/workflow-design-finalization/stage6-paired-benchmark.json
```

宿主連線模式另使用 `--cold-studio-bridge`。每一個冷樣本從新的工作區及一條新 Studio 連線開始，沿用該次連線完成工作。兩條比較路徑使用相同模式，輸出保留與每次請求各自啟動 Studio 的區別。

首輪量測後，已把新入口的兩次相同匯入解析合併。Studio 提供確認後的 Graph 指紋，底座在內部交接時以既有解析器核對內容並保存。既有藍圖匯出、IR、wheel RECORD、隔離試做及安裝重驗仍走原檢查。新舊耗時與行為需用修訂候選重測。

### 主驗收追蹤

| ID | 目前證據與缺口 |
| --- | --- |
| A01 | WSL 實際 CLI 交付可執行版本、輸出原文與大寫。耐久證據候選的 WSL 40 對樣本均有 Studio 持久紀錄，舊流程每案確認兩次並匯出一份中間藍圖，整併流程每案確認一次且中間匯出數為零。Windows 已通過相同生命週期的 CLI／MCP 回歸 |
| A02 | 原設備 Graph 的 20 個受控案例已從發行候選的 Runtime 通過。同一 Graph 另由整併入口校閱 Outlook 工具與格式，一次送交後沿原工作完成資格、定稿、安裝及版本化合成執行。原草稿素材的到期日差異仍保留在驗證紀錄 |
| A03 | 裝包矩陣涵蓋工具缺口、候選失敗及原工作續作。錯誤 IR、wheel RECORD 的兩案保留草稿並可修復再安裝。新版另重驗本機工具資格失敗後續作、宿主資格收據過期與重驗 |
| A04 | 同範圍工具選擇保留。Outlook 方案遭移除，或名稱維持相同而草稿從 HTML 改為純文字時，底座只要求重選受影響的工具，確認後沿原工作續作 |
| A05 | 請求重送、兩宿主競寫、工作程序中止及安裝續作已驗證。WSL 實際停止該案試做程序後，第二條 stdio 以 `advance` 沿原工作與建置完成。Windows 的 Codex 送交後由 Claude Code 交接，亦以 `advance` 沿原建置續做，且只有一次送交。分別見 `stage7-sdk-host-worker-loss.json` 與 `stage7-windows-cross-host-audit.json` |
| A06 | 以版本執行、當次安裝、安裝受阻、後續核准與首次執行待驗收均有回歸證據 |
| A07 | 實際 stdio、同名路由、授權撤回、缺少來源及宿主代派的隔離測試有收據 |
| A08 | 耐久證據候選的 Windows Codex、Claude Code 與跨宿主續作通過。兩個 CLI 使用隔離合成模型與 MCP 後，都執行出具名結果，跨宿主使用同一工作及建置。本機 Cowork 已草擬與校閱，第 3 版定稿題與送交參數已核對，定稿、續作及執行待原會話驗證 |
| A09 | 合成版本的分享預覽、資料保護、匯入重驗、接收端執行有收據 |
| A10 | 舊 v1／v2 匯入、從 Windows 發行包以舊入口安裝及執行、版本比較採用和回退有收據 |
| A11 | CLI 純文字可走完定稿、執行、分享，部分回覆、拒絕和過期問題有測試。最新套件附件比例與模型串流共 9 項接口測試通過。Windows Codex 與 Claude Code 的原生及純文字回覆經發行包 MCP 保存，題目、範圍與答案一致。兩個宿主的實際終端畫面與鍵盤回覆已核對，Cowork 的問答畫面待驗 |
| A12 | 耐久證據候選的 Windows 和 WSL 合計完成 80 對正式量測，16 組效率驗收通過。15 組依原門檻通過，Windows 宿主連線文字冷啟動實測縮時 19.308%，由使用者同意本次計為通過。原生 macOS 待實機 |

### 定稿後安裝與中斷續作

| 查核 | 結果與證據 |
| --- | --- |
| 原請求含安裝，正式安裝位置被占用 | PASS。實際隔離試做通過後保留定稿版本。使用版本號成功輸出 `ready` 和 `READY`。移除測試用占位資料夾後，沿同一 `work_id` 重驗安裝。同一套件的 `build_id` 與版本未變 |
| 定稿後才授權安裝 | PASS。CLI 取得版本及工作區範圍。拒絕與過期指紋皆未安裝。保存核准後模擬宿主程序退出，重新開啟後沿原工作安裝，重送取得同一收據 |
| 跨程序狀態觀測 | PASS。底座讀取已提交的 SQLite 版次，查詢未完成工作不重跑遷移或其他 Run 的恢復。候選驗證完成時取得原工作鎖再發布版本，避免觀測與工作修訂競寫 |

WSL 的工作流定稿測試共 24 項通過，收據 `stage6-wsl-install-status-source.xml`。這輪在獨立的已安裝環境副本替換此次變更的原始檔。後續以 `workflow-finalization-install-recovery` ZIP 重跑同套用例，整合版與獨立 Studio 冷啟動通過，整合版 24 項通過，收據 `stage6-wsl-install-package.json`。Windows 先前修訂版有兩項超過測試端 90 秒觀測上限，至少一筆已在工作資料庫完成驗證。回歸等待時間已與底座隔離試做的 300 秒上限對齊，效能量測仍獨立記錄。

設備定稿實測發現，主程序能讀到 Adapter 時，資格子程序仍可能因尚未安裝相同 Adapter 而回報 `BINDING_STALE`。補齊隔離執行環境後，只用 `resolve` 的 `refresh_environment` 沿原工作重驗，驗證過期範圍會拒絕、重送會取得同一結果。兩個已選本機寫入節點也已驗證，資格測試用獨立工作區提供等效 Run 檢查點。WSL 原始碼隔離副本 28 項通過，收據 `stage6-wsl-isolated-write-probe-suite.xml`。

Studio 在首次送交的同一請求內直接傳回已核對的封裝內容。若 Studio 已保存確認而底座接收中斷，原請求重送會從歷史重建並核對相同指紋。WSL 隔離副本通過 29 項工作流回歸，含實際中斷、回復與定稿。收據 `stage7-wsl-handoff-replay-source-suite.xml`。

## Stage 7　本機發行內容核對

| 本機候選 | 整合包位置 | 已驗證範圍 |
| --- | --- | --- |
| 耐久證據候選 | `dist/candidate-workflow-finalization-evidence-bundle/release/RoutineKeel-workspace-0.3.0.zip` | Windows／WSL 效率驗收、Windows 雙宿主與跨宿主續作、設備通知 20 案 |
| 版本鎖候選 | `dist/candidate-workflow-finalization-version-lock/release/RoutineKeel-workspace-0.3.0.zip` | Windows／WSL 裝包、WSL 試做中斷續作、POSIX 啟動入口 |

本機交付稽核已核對兩個候選各五份 ZIP 的指紋，並確認 Windows／WSL 裝包、效率核准及宿主收據各自對應的候選包。Cowork 原工作仍在待答版次，原生 macOS 尚待實機。證據 `stage7-local-delivery-audit.json`。

`workflow-finalization-evidence-bundle` 整合 ZIP 的 SHA-256 為 `e2c0443839a803bf5fd914ed76dcea69881d622cc6746e0d772571c24058f4b1`。五份發行 ZIP 及四份內附共用底座 wheel 已核對。WSL 源碼隔離副本 8 項通過，涵蓋只讀驗證、保留檔修復再安裝、定稿、實際執行、分享及重複預檢精簡。WSL 從新版發行 ZIP 完成整合、獨立啟動與 55 項裝包回歸。受控中斷後沿原建置續作，執行成功，耐久封裝內的 5 個檢閱檔及分享 ZIP 指紋均核對。證據 `stage7-evidence-bundle-fingerprints.json`、`stage7-wsl-evidence-bundle-package.json`、`stage7-sdk-evidence-bundle-worker-loss-audit.json`。

耐久證據候選的五個 POSIX `.command` 在 ZIP 標示 `0755` 且通過 shell 語法檢查。從新版安裝後，整合包與獨立 Studio 以 `.command --prepare-only` 離線啟動。這份 Linux WSL 收據為 `stage7-evidence-bundle-posix-launchers.json`，原生 macOS 保留實機驗收。

Windows 已完成新版整合與獨立離線啟動。裝包測試的不安裝定稿情境已通過，並獨立核對同一版本成功執行兩次、沒有安裝清單項目，且五個檢閱檔案皆與耐久封裝一致。證據 `dist/rkeb/build-only-evidence-audit.json`，全套裝包結果記於 `dist/rkeb/windows-installed.json`。

Windows 耐久證據候選已完成一組分享往返。按請求匯出的 ZIP 共七個套件項目，內附 wheel 與流程宣告指紋一致。接收工作區以同一份 ZIP 的指紋完成重新驗證，並取得兩組成功執行輸出。證據 `dist/rkeb/packaged-sharing-evidence-audit.json`。

同一份 Windows 整合 ZIP 通過 8 項裝包回歸。首輪 7 項通過，兩程序日誌測試於等待子程序 20 秒後逾時。原始日誌後續保存兩個程序各 25 筆事件，共 50 個唯一識別碼，首尾相隔 38.531 秒。測試等待改為正式日誌鎖等待上限的兩倍，並在例外時回收測試子程序。沿用同一發行包重跑失敗項，兩程序正常退出且 50 筆唯一事件均讀取成功。保留 `dist/rkeb/windows-packaged-lifecycle.xml` 首輪收據、`dist/rkeb/windows-packaged-event-retry-confirmed.xml` 重跑收據與 `dist/rkeb/windows-installed.json` 合併結果。

WSL 同一候選在宿主連線與逐次啟動 Studio 各完成 20 對固定樣本。八組就緒時間縮短 24.347% 至 48.283%，各組均通過 20% 縮時及 10% 自動處理增幅上限。證據 `stage7-wsl-evidence-bundle-host-paired.json`、`stage7-wsl-evidence-bundle-command-paired.json`、`stage7-evidence-bundle-paired-audit.json`。

另從同版 WSL 兩種量測工作區核對 40 對 Studio 確認紀錄、60 組案例及 180 個交付 ZIP 成員。每案舊流程有兩次確認與一份中間匯出，整併流程有一次確認與零份中間匯出。新舊兩路輸出、觀察紀錄和交付檔案均吻合，索引內的 Run ID 各自與來源核對，300 個耐久證據成員逐一與檢閱檔比對。證據 `stage7-wsl-evidence-bundle-host-evidence-audit.json`、`stage7-wsl-evidence-bundle-command-evidence-audit.json`。

同版 Windows 宿主連線完成 20 對，原始樣本及獨立重算均保留。文字冷／暖啟動分別縮時 19.308%、23.881%，通知模擬冷／暖啟動分別縮時 28.387%、36.616%。四組自動處理均在增幅上限內。另獨立核對 30 組案例輸出、觀察、交付檔案及一次定稿確認，零份中間藍圖。文字冷啟動在這五對樣本約需再省 0.288 秒才能讓逐對中位數過門檻。證據 `stage7-windows-evidence-bundle-host-paired.json`、`stage7-evidence-bundle-paired-audit.json`、`stage7-windows-evidence-bundle-host-evidence-audit.json`。

使用者同意本次候選的 Windows 宿主連線文字冷啟動計為驗收通過。實測縮時 19.308%，與原訂 20% 門檻差 0.692 個百分點。原始樣本及門檻判定照錄，驗收決定綁定耐久證據候選的發行包指紋。證據 `stage7-evidence-bundle-efficiency-acceptance.json`。

同版 Windows 逐次啟動 Studio 完成另外 20 對。文字冷／暖啟動分別縮時 25.384%、21.500%，通知模擬冷／暖啟動分別縮時 23.081%、39.707%。四組全數通過兩項門檻。另從 Studio 及本機 Run 核對一次確認、零中間匯出、30 組案例與 90 個交付檔案。證據 `stage7-windows-evidence-bundle-command-paired.json`、`stage7-windows-evidence-bundle-command-evidence-audit.json`。

後續源碼將定稿版本保留與登錄放在同一把鎖內，並在建立新設計時只遷移所需的資料庫結構。以同版 WSL 安裝機制建立隔離副本，置入修改後源碼，通過 9 項回歸，含草稿初建、資料遷移、版本保留、定稿、安裝、分享及回退。Windows 各做七次交替對照，版本登錄減為一次取鎖，中斷後可沿原保留續作，配對耗時中位數增加 0.067 秒。只初始化結構使資料庫連線由四次減為一次，配對耗時中位數減少 0.009 秒。證據 `stage7-wsl-version-lock-source.xml`、`stage7-windows-version-lock-audit.json`。

耐久證據候選的 Windows Codex、Claude Code 及交接驗收均通過。首輪 Codex 在 CLI 建立暫存路徑時被沙箱拒絕，未送出任何 MCP 呼叫；Claude Code 有成功 Run 與分享 ZIP，首輪獨立稽核在解析路徑時被拒絕。以同一份發行包重跑 Codex 與交接，另核對原 Claude Code 工作的 Run、分享及建置。交接從 Codex 送交後由 Claude Code 沿單一工作和單一建置續作，僅一次送交確認。證據 `stage7-evidence-bundle-windows-host-checks.json`、`stage7-evidence-bundle-windows-host-checks-retry.json`。測試使用本機合成模型，原生問答的畫面驗收仍待實機。

版本鎖候選 `workflow-finalization-version-lock` 的整合 ZIP SHA-256 為 `55852926feab71117a5fbc2e4f402324643d5f7a87491d2ca69e332f3f405ceb`。五份 ZIP 與四份內附底座 wheel 均核對。每份底座 wheel 的三個修改模組與通過 WSL 源碼回歸的檔案逐位元組吻合。從新 ZIP 完成 WSL 整合及獨立 Studio 的離線啟動，並通過 47 項工作生命週期與日誌回歸、9 項耐久性及必要驗證測試。證據 `stage7-version-lock-fingerprints.json`、`stage7-wsl-version-lock-package.json` 及對應的兩份 XML。

同一版本鎖候選另通過 WSL 32 項完整性與權限案例、5 項附件與問答介面、4 項 Runtime 串流。從新版 MCP stdio 工作只送交一次定稿，停止該案的隔離試做程序後，由第二條連線沿原建置接續。同一版本的實際 Run 成功，五個檢閱檔與耐久封裝、按請求匯出的分享 ZIP 均獨立核對。證據 `stage7-wsl-version-lock-integrity-matrix.xml`、`stage7-wsl-version-lock-attachments-stream.xml`、`stage7-wsl-version-lock-runtime-stream.xml` 及 `stage7-sdk-version-lock-worker-loss-audit.json`。

另用本機已安裝的 Windows Codex App Server 與隔離會話驗證問答。選擇題與是非題都產生原生事件並送達實際客戶端回覆。這版內建 `request_user_input` 的每題需有選項，純文字題沿用同一對話輸入。使用發行包 MCP 比對兩個相同的隔離工作副本，原生及純文字路徑均保存相同選項 ID、是非值、題目識別碼、範圍及訪談文字。Windows Codex 0.147.0 實際終端在 Plan mode 顯示同一組題目，從鍵盤完成兩題並續收純文字。測試使用不保存的本機會話。證據 `dist/rknative/codex-form-transport-audit.json`、`dist/rknative/rk-codex-binding-092vomyu/receipt.json`、`dist/rknative/codex-terminal-screen-audit.json`。

Windows Claude Code 的 `AskUserQuestion` 也完成相同案例的選擇題、是非題與同會話純文字，經發行包 MCP 保存的覆核題和訪談答覆與 Codex 一致。最初使用 `--bare` 時模型沒有取得問答工具，隔離重驗改用 `--restricted` 並只開啟問答工具。實際 Claude Code 2.1.252 終端顯示兩道題目及送出前摘要，透過鍵盤選擇後繼續輸入訪談文字，與隔離會話紀錄核對。首輪測試的自動檢查漏讀字串格式的文字回覆，已從原會話逐筆覆核並修正檢查格式。證據 `dist/rknative/claude-code-question-binding.json`、`dist/rknative/claude-terminal-screen-audit.json`。 [Claude Code 問答契約](https://code.claude.com/docs/en/agent-sdk/user-input)

版本鎖候選的 Windows 整合版與獨立 Studio 均離線啟動，通過 11 項裝包回歸。既有候選的 Windows／WSL 效率已核准，本次保留新版裝包結果並停止附加效率重測。證據 `dist/rkvl/windows-installed.json`、`dist/rkvl/windows-packaged-lifecycle.xml`。

版本鎖候選的兩份 ZIP 共五個 `.command` 都具 `0755` 權限並通過 shell 語法檢查。以發行包權限解壓到兩個全新隔離目錄，整合版與獨立 Studio 各以 `studio.command --prepare-only` 在 WSL Linux 離線冷啟動成功。原生 macOS 待實機。證據 `stage7-version-lock-posix-launchers.json`。

版本鎖候選的 WSL 資格與範圍重驗通過 10 項。新增同名 Outlook 方案的格式變更案例，原核准的 HTML 草稿改為純文字後，底座讓該工具回到待選。以新的範圍指紋確認後沿原工作續作。首次測試把待選工具當成自動處理項，已修正測試並以同一發行包重跑。證據 `stage7-wsl-version-lock-qualification-drift-retry.xml`。

#### 重跑已裝包的定稿工具契約

執行已解壓套件的 Studio 啟動器加上 `--prepare-only`。從啟動結果取得 `runtime_python` 與 `workspace`，再使用這兩個路徑執行下列命令。

```sh
"$rk_runtime" -I -X utf8 -B -m flow_base --workspace "$rk_workspace" workflow-design host_contract
```

```powershell
& $rkRuntime -I -X utf8 -B -m flow_base --workspace $rkWorkspace workflow-design host_contract
```

版本鎖候選的 Windows／WSL 整合版與獨立 Studio 共四組，均回傳相同的定稿送交範例。肯定送交使用 `decision=approve`，題目 ID、範圍、布林值及實際原話在 `answers` 同一筆答案內，四個校閱章節的指紋在 `shown_sections`。上述命令只讀工具契約。證據 `stage7-host-contract-delivery-audit.json`。

#### 從已驗證的 Windows 發行包重跑

在儲存庫根目錄讀取 `dist/rkeb/windows-installed.json` 安裝收據。以收據中的 Runtime、Studio 與量測腳本重跑兩種模式。每次把報告寫到新目錄，量測腳本會在該目錄建立獨立工作區。兩種模式依序執行，使它們各自在同一台機器上取得完整樣本。

```powershell
$rkReceipt = Get-Content -Raw -LiteralPath 'dist/rkeb/windows-installed.json' | ConvertFrom-Json
if ($rkReceipt.status -ne 'PASS') { throw 'Windows 發行包驗收尚未通過。' }
$rkArchive = 'dist/candidate-workflow-finalization-evidence-bundle/release/RoutineKeel-workspace-0.3.0.zip'
if ((Get-FileHash -LiteralPath $rkArchive -Algorithm SHA256).Hash -ne $rkReceipt.archive_sha256.'RoutineKeel-workspace-0.3.0.zip') {
    throw '發行包指紋與安裝收據不同。'
}
$rkInstalled = $rkReceipt.boot.integrated
$rkBundle = Get-Content -Raw -LiteralPath (Join-Path $rkInstalled.workspace 'workflow_studio/bundle.json') | ConvertFrom-Json
$rkBenchmark = Join-Path $rkReceipt.benchmark 'tools/benchmark_workflow_finalization.py'
$rkResults = Join-Path 'dist' ('rk-paired-' + [guid]::NewGuid().ToString('N'))
$env:ROUTINEKEEL_STUDIO_PYTHON = $rkInstalled.studio_python
$env:UV_CACHE_DIR = (Resolve-Path 'dist/workflow-design-finalization/uv-cache').Path
$env:FLOW_BASE_CODEX_SESSION_FILE = Join-Path (Get-Location).Path (Join-Path $rkResults 'no-session.jsonl')
$rkArgs = @('--path', 'paired', '--samples', '5', '--timeout', '360', '--revision', $rkBundle.source_commit)
& $rkInstalled.runtime_python -B -u $rkBenchmark @rkArgs --cold-studio-bridge --output (Join-Path $rkResults 'host.json')
if ($LASTEXITCODE -ne 0) { throw '宿主連線量測有未完成的樣本。' }
& $rkInstalled.runtime_python -B -u $rkBenchmark @rkArgs --output (Join-Path $rkResults 'command.json')
if ($LASTEXITCODE -ne 0) { throw '逐次啟動量測有未完成的樣本。' }
```

在兩份報告的 `rows` 核對每組五對樣本及具名 Run，在 `comparison` 核對逐對縮時的中位數是否至少 20%、自動處理增幅是否最多 10%。固定答覆立即送出，因此本組合成案例的就緒耗時也用於比較自動處理時間。

`workflow-finalization-version-storage`（整合 ZIP SHA-256 `bc99a3d95088bfa7fbad5c363738cf3048f8ba9a4fa00169f99af5a939caa8c1`）完成建置。Windows 安裝底座後取 Studio 鎖定依賴遇到 DNS 失敗，WSL 下載 PyYAML 逾時。Windows 以已複製快取開啟 uv 的離線解析，9 個 Studio 鎖定依賴皆可由快取取得。

`workflow-finalization-case-storage` 整合 ZIP SHA-256 `f2075273e9b43eda475d4332c86feb3d374641d446a3faf7a1366c71b732865e`。五個 ZIP 雜湊及兩種 Studio 包裝內容均核對，四份內附底座 wheel 全部一致。此版保留 Studio 啟動時的 `UV_OFFLINE`，並從已驗證的依賴快取重測兩平台啟動。WSL 整合包與獨立 Studio 離線啟動均通過，從整合包執行 45 項定稿與日誌及 5 項耐久性與必要驗證回歸。證據 `stage7-case-storage-fingerprints.json`、`stage7-wsl-case-storage-package.json` 和對應的兩份 XML。

Windows 用同一版 ZIP 從已核對的依賴快取離線啟動整合包與獨立 Studio。裝包後 6 項通過，涵蓋不安裝定稿、同案定稿與安裝、分享往返、100 筆並行日誌、兩程序共用鎖及逾時錯誤碼。無跳過。收據 `dist/rksc/windows-installed.json` 與 `dist/rksc/windows-packaged-lifecycle.xml`。Windows 兩種模式的正式配對先跑，WSL 檢查等兩輪結束再執行。

版本登錄精簡候選的 Windows 裝包驗收會執行不安裝定稿、同案定稿與安裝、分享往返，以及三項並行日誌／逾時回歸。已在獨立目錄確認測試清單收集到完整 6 項。從新版 ZIP 安裝後另保存 `dist/rksv/windows-packaged-lifecycle.xml`，六項通過且跳過為 0 才接續正式配對。收集證據見 `dist/rkp/windows-version-storage-lifecycle-selection.json`。

安裝包內的工作區、底座及 Studio 三份 `AGENTS.md` 都已指向同一宿主定稿入口。使用者指南與宿主指南說明一次流程確認、定稿後執行、安裝與按需分享，並保存舊版藍圖入口對照。

安裝續作候選的實際 ZIP 檢查發現底座及 Studio 內附的底座 wheel 不同。原發行工具在兩個階段分別編譯，而來源恰在建置期間修改。發行流程已改為同批建置只產生一份底座 wheel 與一份契約 wheel，兩個套件直接沿用。獨立建置 Studio 時仍由其準備所需 wheel，兩條路徑都做 wheel 來源內容核對。含修正的本機候選重建後須比對雙份 wheel 指紋及重跑冷啟動。

`stage7-shared-wheels.xml` 的 7 項打包回歸通過，包含獨立建置、同批 wheel 重用、維持來源完整性與排除本機私人資料。

`workflow-finalization-shared-runtime` 的五個 ZIP 雜湊與清單一致。整合包內的底座、整合包內的 Studio 和獨立 Studio 使用逐位元組相同的底座與契約 wheel，見 `stage7-shared-runtime-fingerprints.json`。Windows 以較短測試目錄實跑，整合版及獨立 Studio 都冷啟動成功。舊入口在同個發行包完成候選驗收、安裝及真實 Run，具名結果 `output=TEST`，收據 `dist/rkw/windows-local-delivery.json`。後加的試做效率優化由另一次候選重驗。

`workflow-finalization-trial-planner` 為含試做效率優化的本機候選。整合 ZIP 的 SHA-256 是 `53fd19017b490e47d2297ae98dcfc207e3103a50ff001becca85ab50b1d8a5de`。五個 ZIP 和共用 wheel 的雜湊均取得實測，wheel 的 Python 內容與當版原始檔一致。Windows 由短路徑完成整合版與獨立 Studio 冷啟動，並以舊入口完成隔離試做、安裝和 Run `output=TEST`。WSL 兩種包裝均冷啟動，從整合包完成 25 項新工作流入口回歸。收據分別為 `stage7-trial-planner-fingerprints.json`、`dist/rkt/windows-local-delivery.json`、`stage7-wsl-trial-planner-package.json` 和 `stage7-wsl-trial-planner-linux-installed-package.xml`。

`workflow-finalization-equipment-recheck` 包含環境重驗和隔離本機寫入案例的修正。整合 ZIP 的 SHA-256 為 `6fb0fd313462008a2803b691eec503aaf7f1f6f1c995e435e7a5eb2e880e9bc9`。五個 ZIP 與共用 wheel 驗證通過。Windows 整合版和獨立 Studio 冷啟動通過，舊入口隔離試做、安裝及同步執行得到 `output=TEST`。WSL 兩種包裝均冷啟動，整合包的 28 項工作流測試通過。收據為 `stage7-equipment-recheck-fingerprints.json`、`dist/rkf/windows-local-delivery.json` 與 `stage7-wsl-equipment-recheck-package.json`。Windows 固定套件配對量測以本候選執行，另有 40 對已完成的安裝版 WSL 數據可對照。

`workflow-finalization-handoff-replay` 為含定稿交接續作的較新候選。整合 ZIP 的 SHA-256 為 `f60eb70b337b601713600e466c7183e0f191317b864a20e5150d0ae3e480f709`。五個 ZIP、整合與獨立包共用的 wheel，以及 wheel 與當版 Python 原始檔皆取得一致證據。WSL 整合版及獨立 Studio 冷啟動後，從整合包通過 29 項工作流回歸。收據 `stage7-handoff-replay-fingerprints.json` 與 `stage7-wsl-handoff-replay-package.json`。

同一交接續作候選已取得 WSL 宿主連線的第二組配對證據。`stage7-wsl-handoff-host-paired-benchmark.json` 共 20 對，文字冷／暖、通知模擬冷／暖依序縮短 25.309%、28.435%、30.223%、34.849%。此次量測使用正式候選的 wheel、固定合成答覆與相同 Studio 連線策略。

同候選的 WSL 命令程序模式另跑 20 對，見 `stage7-wsl-handoff-command-paired-benchmark.json`。文字冷／暖、通知模擬冷／暖依序縮短 16.686%、20.078%、25.294%、40.714%。文字冷啟動仍低於 20%，其餘三組達標。

Windows 從同一交接續作候選完成整合版及獨立 Studio 冷啟動。獨立版首次取得 Pillow 時遇到 PyPI 逾時，使用整合版已驗證的依賴快取從原測試目錄續跑後通過。曾因在試做 CLI 執行期間並行安裝 MCP 選用依賴，出現一次暫時性的 `idna.IDNAError` 匯入失敗。選用套件安裝結束後沿原工作讀到已安裝收據，CLI 計畫、驗證與實際執行皆通過，具名輸出 `output=TEST`。收據 `dist/rkr/windows-local-delivery.json`。

`stage7-posix-launchers.json` 核對同一候選的五個 `.command` 成員均具 `0755` 權限，且通過 POSIX shell 語法檢查。依 ZIP 權限解壓後，獨立 Studio 以 `studio.command --prepare-only` 實際冷啟動成功。此收據來自 WSL Linux，原生 macOS 的執行驗收仍待實機。
