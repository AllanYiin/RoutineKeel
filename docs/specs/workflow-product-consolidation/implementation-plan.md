# 規格整理 v 1.2.0

## Codex 分階段開發計畫

本次由 Codex 桌面工作區提供執行環境與專案上下文，因此採 Codex 版。各階段從儲存庫根目錄執行，依序完成。每階段保存候選編號、實際命令、輸出與回復點。驗收編號對應[技術規格](technical.md)。給使用者的提示與操作方式見[白話規格](user.md)。

| 階段 | 交付切片 | 驗收對應 |
| --- | --- | --- |
| Stage 0 | 基準與遷移對照 | A01–A12 的可重現前置證據 |
| Stage 1 | 整包安裝後可直接建立草案 | A01、A02、A03 |
| Stage 2 | 同一工作流從草案走到執行 | A03–A05、A08、A11、A12 |
| Stage 3 | 既有工作區升級與回復 | A05–A10、A11 |
| Stage 4 | 整合、回歸與發行候選驗收 | A01–A12 |
| Stage 5 | 文件、操作指引與交付 | 以 Stage 4 證據覆核 A01–A12 |

### 候選與回歸的執行安排

- 每階段先用快速檢查驗證主入口、套件結構及當前變更最容易打壞的行為，盡早找出需要改程式的問題。啟動完整回歸後，可並行準備相互獨立的資料副本、測試素材與路徑盤點。進入下一階段前，仍核對這一階段的必要驗收與重跑證據。
- 命名候選固定使用同一份來源。打包及來源一致性檢查期間，從固定副本建置，或等會影響 wheel 的修改完成後再建置。端到端驗收使用同一候選，避免重複建包後才發現內容已不一致。
- 長回歸用 `pytest -vv --durations=10 --junitxml=<報告路徑>` 留下目前案例、耗時與結果。候選就緒、案例逾時及重跑結果各自回報。完整回歸仍在執行時，明確指出最後完成的檢查與目前正在跑的案例。
- Windows 冷安裝使用指定候選和已核對快取，並與大量子程序的回歸錯開。合成案例使用獨立測試目錄和程序環境，避免讀取目前聊天的工作階段紀錄。個別逾時先核對原 Run、收據與實際耗時，再重跑該案例。只有量測顯示原等待上限不足時才調整，並保留原成果與失敗條件的斷言。
- 離線測試保存實際使用的 uv、候選鎖與快取。若解析回報缺件，保留第一筆缺件及下一步。長案例使用足以涵蓋試跑和正式執行的樣本清冊效期，另以過期清冊驗證重新綁定。

### Stage 0｜建立基準與遷移對照

- **目標與前置**。讀取根層與受影響元件的 `AGENTS.md`、工作區 `DEVNOTE.md`、三份規格及現有維護命令。在工作區的獨立候選位置準備可驗證的 0.4.5 發行基準與可重現的 0.4.6 工作樹候選。
- **檔案與證據**。`tools/release.py`、`tools/studio_release.py`、`.github/workflows/packages.yml`、兩套 `pyproject.toml`／`uv.lock`、兩個 SQLite schema、`flow_base/src/flow_base/blueprints/`、`workflow_studio/src/workflow_studio/`、`docs/maintenance.md`。
- **測試與 DoD**。盤點公開發行檔、產品 launcher、CLI/MCP、宿主技能、環境解析、綁定指引、歷史版本、已安裝 Adapter 與正常工作流，逐項記錄原生產路徑、目標、相容與退場方式。保存現有安裝時間、工作流開始耗時、基本自檢與至少一個舊安裝回放的基準。確認基準資料可唯讀開啟且在副本上還原。
- **風險與回滾**。基準資料破損、缺舊包或實際版本與宣稱不符時，記錄證據缺口並隔離候選。維持原工作區和既有基準不受候選測試影響。

```text
Codex Instructions — Stage 0
讀取 technical.md 的 R1–R5、A01–A12，再以唯讀盤點找出公開元件包、正式入口、blueprints/ 的讀寫、版本關聯、舊 Adapter 匯入及兩套資料的原路徑。
在受管候選中建立舊工作區樣本，覆蓋底座單裝、獨立 Studio 與完整分裝。記錄包指紋、舊 ID、版本及 Run/Artifact 指紋。
列出 CLI/MCP/技能/文檔的退場對應，定案整包準備入口與升級參數。以實際匯出的整包和一次工作流開始建立基準。回報缺失和回復點。
```

### Stage 1｜整包安裝後直接建立草案

- **目標與前置**。Stage 0 有可重跑基準。乾淨機拿到完整包即可準備共用環境並啟動 Studio 及底座。
- **檔案**。`tools/release.py`、`tools/studio_release.py`、`workflow_studio/scripts/studio_bootstrap.py`、`flow_base/src/flow_base/studio.py` 與環境解析層、整包安裝腳本和鎖定檔、`tests/test_release_layout.py`、`tests/test_powershell_bootstrap.py`、`tests/studio/test_distribution_package.py`。
- **測試與 DoD**。驗證單一產品鎖、同一 `sys.executable` 和版本、`uv pip check`、準備冪等、缺件處理、具名候選 ZIP 與安裝收據。真實 CLI `start`／`status` 及 MCP 工具探測成功後，核對首筆真實設計無第二套 venv 或 Studio 下載。
- **風險與回滾**。Windows 環境不可直接搬移，採最終位置與啟用指標。準備中斷時仍可使用先前的啟用版本。測試失敗隔離候選並保留日誌。

```text
Codex Instructions — Stage 1
依 technical.md 的產品安裝契約，以完整包準備同一套 CPython venv 和產品依賴鎖，讓 CLI/MCP 與 Studio 子程序解析到同一套已啟用的環境。
把整包的安裝自檢接到正常入口。用拋棄式工作區測通 host_contract、start、status 與 MCP 工具清單，再寫入啟用收據。修正發行清單讓公開產品只提供完整安裝。
覆蓋離線資源齊備、缺件、重送及切換前失敗。記錄環境個數、雜湊、依賴下載和首次建立時間，交付 A01–A03 的候選證據。
```

### Stage 2｜同一工作流從草案走到執行

- **目標與前置**。Stage 1 的產品入口已通過本機整包 smoke，Stage 0 已盤點舊能力。先完成替代路徑，再將一般設計和管理從舊儲存區轉出。
- **檔案**。`tools/release.py`、`flow_base/src/flow_base/cli.py`、`adapters/mcp_stdio.py`、`core/service.py`、`blueprints/workflow_design.py`、`completion_store.py`、`finalized_versions.py`、`workflow_share.py`、`binding_options.py`、`workflow_purge.py`、Studio 的 `conversation/` 與 `storage/`、`skills/routinekeel-internal/` 及其宿主契約測試。
- **測試與 DoD**。以 `tests/test_workflow_design.py`、`tests/test_mcp_stdio.py`、`tests/test_toolchain_lifecycle.py`、`tests/test_workflow_updates.py`、`tests/test_blueprint_install.py` 和 `tests/studio/test_llm_streaming.py` 為回歸起點。驗證同一工作版次接續、版本變更失效舊核准、已有流程執行、舊目錄拒讀、字幕綁定及清除預覽。測試能從串流節點取得片段事件並讀回完整狀態。
- **風險與回滾**。避免擴大成整套圖契約重寫。第 2 階段使用候選切換，留下前一可運作候選與回復證據。保留現有生成包需要的執行匯入，舊工作在第 3 階段完成資料接軌。

```text
Codex Instructions — Stage 2
讓同一筆 workflow-design 工作走完草案、同版確認、工具補強、定稿、試跑、交付及安裝。沿用 work_id、版本指紋、確認及安裝收據。過期版本和不符作用域的重送需回傳可接續結果。
把藍圖相關公開操作的可用功能接上正式工作流入口，依 Stage 0 的退場對照處理舊工具。保留已安裝流程的相容執行匯入。移轉字幕綁定參考及測例資源，讓發布包與一般運作都脫離工作區 blueprints/。
從正常 CLI/MCP 流程實測匯入分享、更新、清除預覽及執行。保留既有 LLM Streaming、事件順序、取消與保存結果。交付 A03–A05、A08、A11、A12 的本階段證據。
```

### Stage 3｜既有工作區升級與回復

- **目標與前置**。新工作流入口已能完整運作，Stage 0 樣本及故障切點可用。保留資料與原工作識別，完成可重送、可回復的遷移。
- **檔案**。兩端 `storage/migrations/` 與既有備份機制，整包啟動及升級入口、`flow_base/src/flow_base/blueprints/` 的舊格式讀取、版本和工作映射、資源路徑，`tests/test_db_migrations.py`、`tests/studio/test_migrations.py`、`tests/test_windows_bootstrap_recovery.py` 及候選回放測具。
- **測試與 DoD**。在副本重跑升級預覽、還原演練、壞 ZIP、未知私人檔、同 ID 異內容、已完成核准、未完成補強、已有 Run/Artifact、兩程序競爭，以及備份／資料提交／啟用前後中斷。確認新舊版本可用狀態可預測。已知資料能重複升級而不增加重複項，未辨識內容可恢復並能說明阻塞原因。
- **風險與回滾**。以原版 ZIP 和已驗證備份練習恢復。新版已寫入時，先保存新版快照與預覽影響再操作。實作及測試使用隔離副本，不對使用者資料套用遷移。

```text
Codex Instructions — Stage 3
依 technical.md 的遷移順序建立升級預覽、可重送的映射、影子資料、FileLock、備份還原驗證及可恢復啟用收據。
將有效舊資料歸到已知工作流版本，保留 work_id、flow_id、run_id、產物和原證據。未知或有衝突的來源列明待處理，保留原檔。舊工具在新版使用新入口接續，不得把舊路徑當成正常工作區儲存區。
在獨立候選上逐一模擬中斷、重送及回滾，確認舊核准僅在完全相同的作用域沿用。保存 A05–A11 遷移與回復相關的收據。
```

### Stage 4｜整合測試、回歸與邊界驗收

- **目標與前置**。Stage 1–3 通過各階段檢查。使用固定原始碼、候選版本、樣本和平台清單完成正式驗收。
- **檔案**。`tests/test_release_layout.py`、`tests/test_bootstrap.py`、`tests/test_workflow_design.py`、`tests/test_toolchain_lifecycle.py`、`tests/test_workflow_updates.py`、`tests/test_mcp_stdio.py`、`tests/test_db_migrations.py`、`tests/studio/`、`tests/e2e/`、`.github/workflows/packages.yml` 及獨立候選。
- **測試與 DoD**。從 Windows、Linux、macOS 整包進行乾淨安裝、離線試驗、真實 MCP、舊工作區升級、安裝及回執、Run/Artifact 歷史回放、回滾和串流。回歸範圍採本次改動直接影響的產品契約與遷移案例。核對 ZIP 目錄、發行清單、SHA256、資料關聯、各 CLI 入口與錯誤／恢復內容。逐項記錄 A01–A12 的候選證據與重跑命令。[技術規格](technical.md)
- **風險與回滾**。任一必要平台或樣本缺少實際證據，該項記為待補，候選留待修復後在新候選重跑。維持既有發布、測試樣本與可恢復備份。

```text
Codex Instructions — Stage 4
從儲存庫根依 docs/maintenance.md 選擇本次整合、儲存、公開入口與升級直接涉及的測試，再用具名完整 ZIP 回放 A01–A12。資料升級在各來源形態副本實作備份、還原和轉換，使用既有代表性回放核對已安裝版本與 Run/Artifact。
檢查 Windows、Linux、macOS 的就緒、MCP 與升級回復。包含目錄拒讀、公開安裝包、正常導覽、同版確認、LLM Streaming 順序與斷線接續。
保存實際命令、包指紋、執行收據、回復資料指紋、前後時間量測與 PASS/FAIL/BLOCKED。必要項目失敗或缺證據時停在候選。
```

### Stage 5｜文件化與交付

- **目標與前置**。Stage 4 有完整驗收與回復證據。正式交付產品文件、宿主指引、遷移說明與驗證紀錄。
- **2026-12-01 交付順序**。使用者指定 Linux、macOS 原生驗收交由後續系統測試。Windows 驗收證據已取得，本機文件與候選包先收尾。正式發布沿用三平台驗收與既有授權條件。
- **檔案**。`README.md`、`docs/maintenance.md`、各元件 README、`workflow_studio/docs/host-conversation.md`、現有版本相容文件、內建技能、公開下載清單與本目錄的驗證紀錄。更新專案指引與 DEVNOTE 依各自的維護流程完成。
- **測試與 DoD**。從候選包逐條重跑安裝、首次設計、升級、回復和工作流執行的公開說明。檢查 CLI help、MCP 清單和內建技能對照實際回傳。發行資產、雜湊、已知限制、驗收與指令轉接表同步。發布需要既有發布權限與真實確認。
- **風險與回滾**。文件命令和實際入口必須連動回復，保留上一個已驗候選、回復步驟和相應版本說明。

```text
Codex Instructions — Stage 5
依通過的候選收據更新完整安裝包、共用環境、工作流草案與版本、升級和回復的所有公開說明。保留舊名與舊格式的歷史對照及錯誤接續指引，從一般操作移除藍圖儲存入口與獨立元件安裝指引。
以全新工作區和完成升級的副本重跑文件命令，核對宿主的 host_contract、已保存狀態、同版確認與 LLM Streaming 提示。交付測試、限制、回復證據與發行包清單，按既有授權處理正式發布。
```

### 本次規格文件驗證

| 日期 | 實際檢查 | 結果 |
| --- | --- | --- |
| 2026-11-30 | 使用 `spec-organizer` 的 `python -B scripts/check_plain_language.py` 檢查本目錄的 `user.md`。 | PASS，無禁用術語命中。 |
| 2026-11-30 | 以 Python 標準函式庫核對規格標題、驗收編號、階段內容、本機連結及 SVG XML 和無障礙標籤。 | PASS，3 份文件、12 項驗收條件、6 個 Codex 階段、10 個本機連結、2 張 SVG。 |

規格文件檢查屬本次交付。整包冷啟動、舊工作區遷移和三平台回放的產品證據，須按 Stage 4 逐項留下實際結果。
