# 維護與打包


在儲存庫根目錄執行維護指令。維護者需要 Python 3.12 及 uv。一般開發回歸在 Windows 從底座與 Studio 合併清單隨機抽取最多 50 個案例。


```sh
uv run --locked --project workflow_studio --only-group dev ruff check .
python tools/release.py
python tools/verify_product_release.py --release dist/release --manifest-only --expect-channel candidate
python tools/run_sampled_regression.py --output dist/sampled-regression
```


`dist/workspace/` 是供測試的套件布局，`dist/release/` 放完整產品 ZIP、`SHA256SUMS` 與 `versions.json`。全包解壓後的 `workflows/` 初始為空。抽樣前建置同版套件，或將 `ROUTINEKEEL_TEST_RELEASE_DIR` 指向已驗證的候選 `release/`。

抽樣報告 `sample.json` 記錄亂數種子與實際選取的 pytest node ID。重跑時在相同的來源與鎖定環境加上 `--seed`，並指定新的輸出目錄。整庫或其他平台的回歸依 [專案授權規則](../AGENTS.md#開發宿主與測試) 另行確認。

可沿既有回歸收集結果試行語義抽樣，預覽只產生清單。若要驗證局部收集，指定 `--verify-collection` 及新的 `<目錄>/sample.json`。若有索引過期，`--refresh-stale` 只重收受影響的已登錄模組，並另存新版索引。未對映變更會留在報告中供補收。現行回歸仍使用均勻抽樣及既有上限。

```powershell
python tools/semantic_regression.py index --collections dist/sampled-regression --output dist/regression-index.json
New-Item -ItemType Directory -Path dist/regression-preview
python tools/semantic_regression.py preview --index dist/regression-index.json --changed flow_base/src/flow_base/blueprints/workflow_design.py --seed 1 --verify-collection --output dist/regression-preview/sample.json
```


`--manifest-only` 核對該提交的套件版本、實際 ZIP、產品 README、發行通道與雜湊，無需啟動產品。各平台的安裝與回復結果由下方的整合產品驗收確認。

工作流在工作區以 Studio 設計或匯入。需要散布時，另行匯出可重新綁定工具的流程圖分享包，並於產品原始碼儲存庫之外交付。

## 建立本機候選包

執行 `python tools/release.py --candidate rk-0.5.0-rc1`，取得獨立的 `dist/candidate-rk-0.5.0-rc1/release/`、`workspace/` 與 `wheels/`。每個候選名稱對應一份建置，名稱已存在時請使用另一個名稱以保留兩份版本。完整工作區 ZIP 內附底座、Studio、共享契約與 Adapter SDK、Blueprint Media、四份內建技能、使用指南及鎖定的 Python 相依清單。用 `SHA256SUMS` 核對下載內容，從 `versions.json` 查閱版本、大小與組成。

單元件開發測試使用具名候選，例如 `python tools/release.py --project flow_base --candidate base-dev`。底座或 Studio 的測試 ZIP、雜湊及清單都位於該候選的 `components/`。

整包內附的 Documa 0.9.0 與底座及 Studio 共用 CPython 3.12。建置器可從 `ROUTINEKEEL_DOCUMA_ASSETS` 指定的目錄讀取官方 Linux wheel，或核對上游 SHA-256 後下載到 `dist/documa-assets/`。整包 `--prepare-only` 回傳 `documa` 就緒狀態及本機命令。離線準備須先備妥 CPython 與鎖定相依快取。

## 整合產品驗收

在各目標平台以同一份候選包執行下列命令。Windows 使用 PowerShell 7，macOS 與 Linux 使用系統的 `sh`。輸出目錄每次使用新名稱。

```sh
python tools/verify_product_release.py --release dist/candidate-rk-0.5.0-rc1/release --output dist/product-acceptance
```

驗收會校驗 ZIP、確認空快取的缺件收據、準備及重啟共用環境，並檢查 CLI 說明、MCP 工具清單與舊命令的接續提示。它也檢查草案是否要求本版確認、改版後舊確認是否失效，以及 Studio 逐段串流與中斷狀態。升級、重送及回復使用測試草案、Run、事件與成果來驗證，包含過期升級範圍及錯誤回復範圍的拒絕收據。

驗證 Studio 首次安裝時，沿同一 `work_id` 核對 `finalization_attempt.accepted_at` 與 `finalization.installation.handoff_receipt.created_at`。已安裝待補強的版本應有真實安裝回執，必要能力未就緒時正式派送應回 `WORKFLOW_NOT_READY`。另查啟用收據和實際 Run 成果。Windows 隔離回歸用簡短的工作目錄，重驗沿用原 50 案清單。 [首次安裝驗收](specs/workflow-finalization-latency/verification.md)

可用 `--seed-cache` 指定本機已備妥的相依快取，測試離線準備。整包啟用自檢會透過 CLI 建立草案，並由 MCP 讀回。輸出保留各步日誌與 `receipt.json`。

既有工作區升級前，先停寫並備份底座的 `state.sqlite3`、Studio 的 `studio.sqlite3`、工作流來源、已安裝流程和成果。用整包根目錄啟動器取得升級預覽，依預覽的範圍雜湊套用。需要回復時用升級識別碼取得狀態和回復範圍雜湊。已安裝工作流自己的套件更新仍沿用該次更新收據。[命令與範例](../flow_base/docs/user-guide.md)

### 動態工作流工具驗收

開發修正先重跑受影響的定向測試。若修正需交付候選包，再用安裝版執行對應的冒煙測試。準備放行時，Windows 與 WSL 使用同一份候選及鎖定的相依環境，核對 SHA-256 和來源，完成底座與 Studio 整庫回歸。在剛安裝的候選工作區驗證固定探索和可選具名模式，逐宿主保存探索、預檢、提交、續查、成果、訂閱通知、重新連線、撤權及版本失效的證據。端到端演練使用隔離工作區的測試圖。

```text
uv run --locked --project flow_base --extra mcp --group dev python -m pytest tests/test_workflow_tool_registry.py tests/test_workflow_tool_invocation.py tests/test_mcp_dynamic_workflow_tools.py tests/test_append_only_tool_loading.py tests/test_prompt_cache_evidence.py
```

升級及回復的測例使用隔離副本。記錄套用前後的資料庫版本、備份指紋及原執行識別，回復後用原識別查回同一次提交。供應商用量、合成比較和宿主實機回執各自保存，據此判斷是否啟用受管追加。[宿主操作](../flow_base/docs/mcp-local.md) · [逐階段驗收紀錄](specs/cache-aware-dynamic-tools/verification.md)

## n8n 匯入與效率驗收

匯入預覽與純資料對映可離線執行。重跑雙引擎案例時，使用隔離的 n8n 2.49.9、Node 24.13.0 與本庫的 Studio 開發環境。測具只會送入其內建的安全合成案例。以同一份原始資料比較每步順序、輸出、分支及效果。

```sh
python tools/verify_n8n_import.py --n8n /path/to/isolated/n8n --output dist/n8n-equivalence.json
```

`tools/compare_workflow_finalization.py compare --help` 列出冷、暖 A/B 的基線、候選和 A/A 收據參數。各追加樣本及效能判定按環境保存。整庫回歸使用具名候選時，先將 `ROUTINEKEEL_TEST_RELEASE_DIR` 設為該候選的 `release` 目錄。量測、門檻與採用結果見 [本機驗證紀錄](specs/workflow-efficiency-and-import/verification.md)。

需要暫停新預覽與套用時，將 `ROUTINEKEEL_N8N_IMPORT_DISABLED` 設為 `1`，重啟宿主後可繼續查閱原校閱。只暫停第一版對映時，將 `ROUTINEKEEL_N8N_MAPPING_V1_DISABLED` 設為 `1`，保留靜態預覽、原草案及既有安裝。設定值回復後重新核對同一來源與版次，再進行下一次校閱。

## ToolAnything 整合驗收

先按 [CSV 範例](../examples/toolanything/README.md) 準備鎖版的選用執行環境。底座與 ToolAnything 分用各自的 Python。Windows 抽樣回歸與已獲授權的效能驗證在隔離目錄進行。

```sh
python tools/run_sampled_regression.py --output dist/toolanything-sampled-regression
<installed-candidate-python> tools/verify_toolanything.py --output <new-native-workdir> --provider-python <toolanything-python> --baseline-python <prior-python> --baseline-label <prior-candidate> --candidate-sha256 <candidate-zip-sha256>
```

正式量測使用已安裝的候選與基準 ZIP。將兩個 Python 環境安裝在同一原生磁碟區，以控制載入成本。當前執行範圍限 Windows，獲准驗證其他平台時沿用同一組 ZIP。量測器在計時前確認清冊有效期，並保存 A/A、逐項／批次和舊版／候選單次的每組耗時、實際啟動數、呼叫數及回執。加上 `--stop-on-aa-failure` 可在 A/A 超標時保存已完成的樣本並提前結束正式量測。若同平台同候選已有達標的 A/A 與批次收據，可加 `--single-only` 補做單次配對，產出的 `comparison.json` 只判定單次門檻。若需停止批次，從受信來源撤回 `batch_reuse` 並更新清冊與綁定，既有待辦仍可由單次入口查詢與接續。完整門檻見 [整合驗收條件](specs/toolanything-integration/technical.md#驗收條件及測試矩陣)。

## GitHub 發行

手動啟動 `Build and release packages` 時，選擇 `product_only` 可單獨驗收整合產品。建置產出一份完整 ZIP，Windows、Linux 及 macOS 都使用這份 ZIP，並留下各自的日誌及收據。

正式整包使用原生 Windows x64 和 ARM64 runner 建置 Documa CPython 3.12 wheel，並核對官方 Linux wheel 的 SHA-256。Windows ARM64 runner 也建置 tiktoken wheel。組裝時把它的雜湊加入鎖檔，整包驗收則在原生 ARM64 共用環境載入 Studio 技能。Apple Silicon 的內附 Documa 仍待相容 wheel。`product/requirements.in` 記錄額外版本下限，`product/locks/` 保存發行時驗證的 wheel 與 SHA-256。

原生 wheel 驗收涵蓋 Windows、Linux 與 macOS 的 Python 3.11、3.12、3.13。各環境實際安裝底座、Studio 與共享契約，檢查 CLI、MCP、FileLock 與舊版 SQLite 資料。完整產品另以 Python 3.12 驗收。

正式發布工作先簽發 ZIP、`versions.json` 和 `SHA256SUMS` 的 GitHub 建置證明，再下載草稿資產核對已上傳位元、發行標籤提交及簽發工作流程。下載後，可從獨立取得的發行提交執行下列安裝前驗證。

```sh
python tools/verify_release_provenance.py --release <下載目錄> --commit <發行提交SHA>
python tools/verify_product_release.py --release <下載目錄> --provenance-commit <發行提交SHA> --output <新驗收目錄>
```

離線驗證同時提供 `--offline --bundle <建置證明>` 及 `--trusted-root <獨立可信根>`。舊 ZIP 以 `--historical` 校驗原雜湊並記錄 `provenance_unavailable`。候選、來源不可用或未完成驗證的狀態可由 JSON 查詢。[GitHub 驗證選項](https://cli.github.com/manual/gh_attestation_verify)

以同一個整合 ZIP 逐項核對該版的平台驗收結果與 wheel 收據。正式發布需完成走查與授權，再在 `main` 手動啟動同一工作流程並勾選 `publish_release`。若 PR 已抽樣，將該次 `sample.json` 的種子填入 `regression_seed`，沿用同一批案例。`product_only` 模式產出候選驗收資料。以提交與套件雜湊比對遠端產物和驗收收據。[目前支援範圍](../flow_base/docs/known-issues.md)

使用者從 Releases 下載 `RoutineKeel-workspace-*.zip` 更新整個產品。可另外下載需要的工作流包。各元件內的 `source.zip` 供離線查閱。要建置及測試整個專案，請從同一提交取出完整 GitHub 原始碼。
