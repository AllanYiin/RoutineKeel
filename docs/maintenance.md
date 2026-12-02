# 維護與打包

在儲存庫根目錄執行維護指令。維護者需要 Python 3.12 及 uv。以下是整庫測試，包含個別工作流。

```sh
uv run --locked --project workflow_studio --only-group dev ruff check .
python tools/release.py
python tools/verify_product_release.py --release dist/release --manifest-only --expect-channel candidate
uv export --frozen --project "workflows/FLOW_課程影片產生字幕/src/ai_flow01/profiles/asr-cpu" --no-dev --no-emit-project --output-file dist/subtitle-test-requirements.txt --quiet
uv run --locked --project flow_base --group dev --extra mcp --with-requirements dist/subtitle-test-requirements.txt python -m pytest tests workflows --ignore=tests/studio -q
uv run --locked --project workflow_studio --group dev python -m pytest tests/studio -q
```

`dist/workspace/` 是供測試的套件布局，`dist/release/` 放完整產品、可獨立下載的工作流 ZIP、`SHA256SUMS` 與 `versions.json`。全包解壓後的 `workflows/` 初始為空，參考流程 ZIP 收在 `examples/workflows/`。流程可用中文目錄名稱或 Python 套件名選取。執行完整測試前請先打包所有元件。

`--manifest-only` 核對該提交的套件版本、實際 ZIP、產品 README、發行通道與雜湊，無需啟動產品。各平台的安裝與回復結果由下方的整合產品驗收確認。

新增工作流時，在 `workflows/` 建立使用者看得懂的子目錄，提供 `pyproject.toml`、`flow.template.json`、`README.md` 與程式碼。打包工具會發現有模板的流程，檢查套件與模板版本，並生成相應入口。可在 `[tool.routinekeel]` 的 `archive-name` 指定唯一的英數下載名稱。更改執行邏輯時，更新相應套件版本與模板、鎖定檔。

## 建立本機候選包

執行 `python tools/release.py --candidate rk-next-0.4.6-rc1`，取得獨立的 `dist/candidate-rk-next-0.4.6-rc1/release/`、`workspace/` 與 `wheels/`。每個候選名稱對應一份建置，名稱已存在時請使用另一個名稱以保留兩份版本。完整工作區 ZIP 包含使用指南、底座、Studio 與兩個參考流程。用 `SHA256SUMS` 核對下載內容，從 `versions.json` 查閱版本、大小與組成。

單元件開發測試使用具名候選，例如 `python tools/release.py --project flow_base --candidate base-dev`。底座或 Studio 的測試 ZIP、雜湊及清單都位於該候選的 `components/`。

## 整合產品驗收

在各目標平台以同一份候選包執行下列命令。Windows 使用 PowerShell 7，macOS 與 Linux 使用系統的 `sh`。輸出目錄每次使用新名稱。

```sh
python tools/verify_product_release.py --release dist/candidate-rk-next-0.4.6-rc1/release --output dist/product-acceptance
```

驗收會校驗 ZIP、確認空快取的缺件收據、準備及重啟共用環境，並檢查 CLI 說明、MCP 工具清單與舊命令的接續提示。它也檢查草案是否要求本版確認、改版後舊確認是否失效，以及 Studio 逐段串流與中斷狀態。升級、重送及回復使用測試草案、Run、事件與成果來驗證，包含過期升級範圍及錯誤回復範圍的拒絕收據。

可用 `--seed-cache` 指定本機已備妥的相依快取，測試離線準備。整包啟用自檢會透過 CLI 建立草案，並由 MCP 讀回。輸出保留各步日誌與 `receipt.json`。

既有工作區升級前，先停寫並備份底座的 `state.sqlite3`、Studio 的 `studio.sqlite3`、工作流來源、已安裝流程和成果。用整包根目錄啟動器取得升級預覽，依預覽的範圍雜湊套用。需要回復時用升級識別碼取得狀態和回復範圍雜湊。已安裝工作流自己的套件更新仍沿用該次更新收據。[命令與範例](../flow_base/docs/user-guide.md)

## GitHub 發行

手動啟動 `Build and release packages` 時，選擇 `product_only` 可單獨驗收整合產品。建置產出一份完整 ZIP，Windows、Linux 及 macOS 都使用這份 ZIP，並留下各自的日誌及收據。

原生 wheel 驗收涵蓋 Windows、Linux 與 macOS 的 Python 3.11、3.12、3.13。各環境實際安裝底座、Studio 與共享契約，檢查 CLI、MCP、FileLock 與舊版 SQLite 資料。完整產品另以 Python 3.12 驗收。

正式發布工作先簽發 ZIP、`versions.json` 和 `SHA256SUMS` 的 GitHub 建置證明，再下載草稿資產核對已上傳位元、發行標籤提交及簽發工作流程。下載後，可從獨立取得的發行提交執行下列安裝前驗證。

```sh
python tools/verify_release_provenance.py --release <下載目錄> --commit <發行提交SHA>
python tools/verify_product_release.py --release <下載目錄> --provenance-commit <發行提交SHA> --output <新驗收目錄>
```

離線驗證同時提供 `--offline --bundle <建置證明>` 及 `--trusted-root <獨立可信根>`。舊 ZIP 以 `--historical` 校驗原雜湊並記錄 `provenance_unavailable`。候選、來源不可用或未完成驗證的狀態可由 JSON 查詢。[GitHub 驗證選項](https://cli.github.com/manual/gh_attestation_verify)

0.4.6 整合候選需以同一 ZIP 核對三平台結果。Windows 與 WSL 的本機收據可查，最新原生 Linux、macOS 及九格 wheel 依當次候選逐項核對。正式發布需完成走查與授權，再在 `main` 手動啟動同一工作流程並勾選 `publish_release`。`product_only` 模式產出候選驗收資料。以提交與套件雜湊比對遠端產物和驗收收據。[目前支援範圍](../flow_base/docs/known-issues.md)

使用者從 Releases 下載 `RoutineKeel-workspace-*.zip` 更新整個產品。可另外下載需要的工作流包。各元件內的 `source.zip` 供離線查閱。要建置及測試整個專案，請從同一提交取出完整 GitHub 原始碼。
