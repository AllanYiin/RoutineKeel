# RoutineKeel 整合發行驗證

## Stage 0｜基線與退場對照

基線使用 0.4.5 GitHub Release 和 0.4.6 本機工作樹。來源及執行樣本放在獨立候選，原安裝工作區不參與測試。0.4.5 五個公開 ZIP 已逐檔比對本機保存的 Release、同版 Actions 和 `SHA256SUMS`，共 5／5 一致。完整包 SHA-256 為 `69da9e3b58b48769a0a6cb1ec430bdb5a8441229d99183e548d1d8d64fafb4e1`。[0.4.5 Actions](https://github.com/AllanYiin/RoutineKeel/actions/runs/46259925254)

### 安裝入口定案

| 操作 | 整合產品入口 | 驗收行為 |
| --- | --- | --- |
| 準備整包 | 根層 PowerShell／POSIX launcher 的 `--prepare-only`。 | 取得受支援 CPython 和產品依賴，準備共用環境，以拋棄式工作區跑 CLI 與 MCP 自檢後啟用。 |
| 日常啟動 | 根層 launcher，或完整包之內相容的底座和 Studio 入口。 | 由同一個受管產品環境啟動。Studio 可由底座另開子程序，使用同一支 Python。 |
| 盤點及升級 | 產品入口預留 `upgrade preview`、`upgrade apply`、`upgrade status`、`upgrade rollback`。 | 預覽提供識別、範圍與指紋。套用與回復帶入對應範圍，進度可用同一升級識別查詢。命令所需的 JSON 選項依現有 CLI 結構落實。 |
| 分裝環境代換 | 從舊 launcher、`.venv`、`.studio-venv` 和受信環境覆寫盤點。 | 保留復原用資訊。啟用後由整包解析受管環境。 |

### 發行、接口與資料退場

| 現行所有者／介面 | 現行用途 | 新版接續及驗收 |
| --- | --- | --- |
| `tools/release.py`、`tools/studio_release.py`、`.github/workflows/packages.yml` | 元件 ZIP 與完整包均可公開上傳。Studio ZIP 另帶一份 Runtime。 | 完整產品 ZIP 統一啟用，公開清單只納入完整產品與允許的工作流包。個別 wheel 可作建置素材。A01、A02。 |
| `workflow_studio/scripts/studio_bootstrap.py`、底座 `start.*`、`studio.py` | 底座建 `.venv`，Studio 建 `.studio-venv`。`studio_python` 可由環境變數指定。 | 調整產品啟用與共同的直譯器解析。舊路徑進入升級預覽。安裝後檢查首次設計與 MCP。A02、A06、A09。 |
| `workflow-design`／`workflow_design` | 使用 `work_id` 保存與繼續 Studio 設計。送交後由底座補強與發行。 | 正常公開入口，保有階段指引、同版確認、工具選擇、試跑及安裝。A03、A04、A11、A12。 |
| `blueprint-completion`／`blueprint_completion` | 依補強工作識別查缺口、資格、試做及安裝。 | 映射至原工作流及修訂，從新版的 `status`、`resolve` 和安裝操作續作。原收據以指紋佐證，重新授權的範圍依規格判定。A04、A06、A07、A11。 |
| `resolve-blueprint`、`resolve_blueprint_capabilities`、`qualify-blueprint` | 以舊來源草稿獨立做能力選擇與資格。 | 在工作流版本的工具預檢及補強執行。舊資料先轉為可定位工作版本。A04、A07、A11。 |
| `blueprint-task`／`blueprint_task` | 處理舊補強工作階段的輸入、回傳與重試。 | 對可續作的舊工作保留會話對應及歷史，藉正式工作流入口取得下一步。A06、A11。 |
| `studio_preview_blueprint`、`studio_export_blueprint`、舊 `install-workflow` 參數 | 預覽並把舊格式封包寫入工作區，再匯入試做及安裝。 | 同版校閱、工作流版本匯入／分享、正常安裝。舊格式只由遷移或明示匯入解析，舊 CLI 呼叫收到替代入口說明。A04、A05、A07、A11。 |
| 根層 `blueprints/`、`binding_options.py`、`workflow_purge.py` | 保存舊匯出、參考綁定及預算案例。清除流程會發現指引，並允許明列附帶檔案。 | 從正式布局和正常讀寫移除。指南改用版本化資源及附件，清除只處理工作流版本及受授權項。以舊目錄拒讀和字幕案例驗證。A05、A07、A10。 |
| `workflow_share.py`、`outputs.py` | 保護產品目錄與分享／輸出目標。 | 為新版產品及受管狀態路徑保持越界保護，舊備份、私人資料不被輸出覆蓋。A05、A10。 |
| `state.sqlite3`、`studio.sqlite3`、`finalized_workflows` | 分屬底座與 Studio 的 Run、Artifact、專案與版本索引，並保有歷史收據。 | 保留識別與雜湊，處理指向舊路徑的已知參照，完成備份還原和重送驗證。A06–A09。 |
| `flow_base.blueprints.adapter.BlueprintAdapter`、舊 `flow.json` 與圖入口 | 既有生成 wheel 可透過舊 Python 匯入路徑執行。 | 執行相容層沿用現有身分及介面，正常安裝、指定版本及歷史回放以既有已安裝 wheel 測試。A08、A11。 |
| 內建技能、現行 README 與宿主入口文件 | 描述雙份安裝、舊補強入口、藍圖儲存及轉換。 | 更新宿主學習入口和階段指引，既有名稱進歷史與升級說明。A11、A12。 |

### 基線命令和回復

```powershell
python tools/release.py --candidate rk-consolidation-s0
python tools/verify_product_baseline.py --version 0.4.5 --release dist/routinekeel-0.4.5-github-46259925254 --output dist/rk0/v045
python tools/verify_product_baseline.py --version 0.4.6 --release dist/candidate-rk-consolidation-s0/release --output dist/rk0/v046 --profile full
```

基線工具從 SHA-256 相符的舊 ZIP 分別建立底座、Studio 與完整安裝工作區。它留存冷／暖啟動、草案建立、同版回讀、實際複製流程及資料備份結果。每一輪使用新的 `--output` 目錄。回復點是 0.4.5 發行 ZIP、兩端資料備份及舊資料指紋。任何測試失敗都以該樣本的日誌與重跑結果判定。

### 已取得的 Stage 0 證據

| 日期 | 檢查 | 結果 |
| --- | --- | --- |
| 2026-11-30 | 0.4.5 GitHub Release 對 Actions 46259925254 | 五份 ZIP 的 SHA-256 全數一致。 |
| 2026-11-30 | `pytest tests/studio/test_distribution_package.py tests/studio/test_migrations.py` | 16 項通過。包測試使用 0.4.6 既有候選 `candidate-internal-skill-023-final`。報告 `dist/rk0/studio-baseline.xml`。 |
| 2026-11-30 | `python tools/release.py --candidate rk-consolidation-s0` | PASS。在 `d0d6697a09b1` 的現有工作樹以離線 uv 重建 0.4.6。完整包 SHA-256 `506636778a8810f638444697a3071ab9fe42d7e907fa5be2c8c57123555d779c`，清單在 `dist/candidate-rk-consolidation-s0/release/`。 |
| 2026-11-30 | 0.4.5 首輪安裝和回放 | FAIL。`dist/rk0/v045/receipt.json` 記錄 Studio／完整包等候下載逾時。底座安裝和複製已執行，測具誤將進度與 JSON 合流。重跑已改用串列樣本，保持 stdout／stderr 分流，從計畫結果定位產物。 |
| 2026-11-30 | 0.4.5 底座首輪 Run 和 SQLite 還原查核 | PASS。原 Run `run_fcdcc1d8896d40ccacd3fc04148b6efc` 的產物與輸入逐位元相符，SHA-256 `a9471c93b807d5466f29f38cc03b9beb5ec52f5fad6dd2f78c98a5b71a4470c6`。唯讀開啟 v9 資料庫，備份、副本重開、完整性及資料內容比對通過。收據 `dist/rk0/v045/base/base-recovery.json`。 |
| 2026-11-30 | 0.4.6 底座封裝、SQLite 備份、MCP 回歸 | 38 項通過，2 項 Windows 子程序逾時。分別是複製範例執行的 45 秒上限和 MCP 佇列 Worker 的 40 秒上限。首輪報告 `dist/rk0/base-baseline.xml`。這兩項以剛重建的候選和原超時值獨立重跑。 |
| 2026-11-30 | 0.4.6 兩個逾時案例接續 | 複製範例以原上限重跑通過。Worker 原上限重跑仍逾時，紀錄顯示已開始執行原 Run。單案等待改用相鄰 MCP 冷啟動測試既有的 120 秒上限後，重新提交、Worker 終態及重連取回成果均通過。pytest 單案耗時 42.02 秒。報告 `dist/rk0/base-timeout-rerun.xml`、`dist/rk0/queue-rerun.xml`。 |
| 2026-11-30 | 0.4.5 底座獨立 ZIP 從新路徑重跑 | PASS。冷啟動 233.432 秒，重啟 1.736 秒，檔案複製 43.162 秒。資料庫 v9 與產物指紋留存於 `dist/rk0/v045-r2/base/receipt.json`。冷啟動含公共依賴下載。 |
| 2026-11-30 | 共用依賴可行性探測 | 在 `dist/rk0/product-lock` 以底座、Studio 與 MCP 的實際依賴進行解析，共解析 41 個套件項目。匯出的鎖定需求保留 MCP 2.3.0、Pillow 13.0.0、FileLock 3.32.7、Pydantic 2.14.3，排除本機元件路徑。第一次離線解析因現有快取缺少索引而失敗，改用既有底座鎖與 PyPI 解析後完成。 |
| 2026-11-30 | 0.4.6 全包冷／暖安裝和回放 | PASS。Windows 冷啟動 592.491 秒（含公共依賴下載），重啟 2.030 秒，建立工作 7.442 秒。CLI 讀回同一草案和版次。複製流程 28.739 秒，產物指紋與 0.4.5 樣本一致，底座 v9 與 Studio v19 備份均能唯讀重開。收據 `dist/rk0/v046/full/receipt.json`。 |
| 2026-11-30 | 0.4.5 完整包離線重跑 | PASS。以已驗證的公共依賴快取搭配全新工作區，安裝 84.937 秒，重啟 2.489 秒，建立並重開原草案。複製流程 38.517 秒，產物指紋相同，底座與 Studio 備份皆通過內容比對及唯讀重開。收據 `dist/rk0/off45/full/receipt.json`。 |
| 2026-11-30 | 0.4.5 Studio 獨立包離線重跑 | PASS。安裝 67.857 秒，重啟 2.410 秒，建立工作 27.964 秒，重開維持原草案版次。底座 v9 與 Studio v19 備份皆可唯讀重開。收據 `dist/rk0/off45s/studio/receipt.json`。 |

Stage 0 通過。Windows 基線包含三種 0.4.5 安裝形態和一份重建的 0.4.6 全包。封裝、MCP、資料備份的 56 項案例均有通過結果，其中兩項以各自的重跑報告佐證。不同依賴快取條件的冷啟動時間個別保留，Stage 1 的前後效能比較使用相同快取條件。

## Stage 1｜整包安裝與共用環境

| 日期 | 檢查 | 結果 |
| --- | --- | --- |
| 2026-11-30 | `uv lock --check --project tools/product_environment` 及鎖定匯出 | PASS。41 個項目，匯出清單包含 MCP 與 Studio 依賴，產品元件以發行 wheel 雜湊管理。 |
| 2026-11-30 | 新啟用邏輯、Studio 子程序、Runtime 環境辨識 | PASS，11 項。含暖機重用、候選自檢失敗時原啟用收據可用、舊環境辨識回歸。報告 `dist/rk0/stage1-source-r2.xml`。 |
| 2026-11-30 | Stage 1 首輪候選 `rk-consolidation-s1` | 建置成功。公開清單含完整產品與兩份參考工作流。完整 ZIP SHA-256 `e540969c0392419dc95b952d45b0b5a7f9d556d151ef2aecb11b77988649e024`。公開清單、相依鎖與檔案雜湊通過。文件鏈結測試找到既有使用指南在封裝位置失效的相對路徑，已修正建置轉換，等第二候選複驗。 |
| 2026-11-30 | Stage 1 首輪 Windows 完整 ZIP 的空快取離線案例 | PASS。實際入口約 9.25 秒回傳缺少快取，未寫入啟用收據。日誌 `dist/rk0/p1/missing/offline-missing.stderr`。 |
| 2026-11-30 | 產生的 PowerShell 腳本解析 | PASS。根目錄、底座及 Studio 三個 Windows 入口可解析。POSIX 測試是平台限定項，目前 Windows 沙盒拒絕啟動 Git Bash 或讀取 WSL 清單。 |
| 2026-11-30 | Stage 1 首輪 Windows 完整 ZIP 共用環境 | PASS。以已備的依賴快取離線準備 136.984 秒，重啟 1.453 秒，沿用同一環境。Studio 入口 1.485 秒，另建並讀回首筆真實草案，建立耗時 4.000 秒。產品啟用前的自檢已透過實際 CLI 建立及讀回草案，也用 MCP 工具清單及狀態呼叫讀回同一修訂。根目錄及 Studio 目錄皆未建立額外 venv。收據 `dist/rk0/p1/receipt.json`。 |
| 2026-11-30 | Stage 1 第二候選 `rk-consolidation-s1-r2` | 建置成功，完整 ZIP SHA-256 `9f2fec2740c8b7a1fd55b1f7b43b080601b11c515e496cde4078517cf783e863`。排除 Studio 的獨立 Bootstrap 與內附 Runtime，並重跑包裝測試及 Windows 實際啟動。 |
| 2026-11-30 | Stage 1 第二候選封裝與空快取回歸 | PASS。8 項涵蓋公開清單與套件雜湊、同版環境清單、舊包驗證器與文件鏈結。報告 `dist/rk0/stage1-package-r2.xml`。空快取離線準備 10.469 秒回傳缺件，仍無啟用收據。 |
| 2026-11-30 | Stage 1 第二候選 Studio 發行回歸 | PASS，7 項。報告 `dist/rk0/stage1-studio.xml`。 |
| 2026-11-30 | Stage 1 第二候選 Windows 完整包 | PASS。離線冷啟動 155.750 秒，重啟 1.656 秒，Studio 入口 1.500 秒，首筆草案建立 3.703 秒並可讀回。就緒前自檢 MCP 及 CLI，套件檢查通過 39 個套件。重啟及設計後仍只有原產品環境。收據 `dist/rk0/p1r2/receipt.json`。 |
| 2026-11-30 | Stage 1 完整套件配置回歸 | PASS，17 項。報告 `dist/rk0/stage1-layout.xml`。 |

Stage 1 的 Windows 串接與套件配置驗收通過。已以第二候選核對 A01–A03 涉及的發行、啟動、共用直譯器與草案續作。原生 POSIX 的整合回放列入 Stage 4。

## Stage 2｜工作流入口與版本來源

| 日期 | 檢查 | 結果 |
| --- | --- | --- |
| 2026-11-30 | 正常 CLI／MCP、工作流回讀、同版校閱與字幕案例 | PASS，31 項。CLI 匯入舊版工作流來源，MCP 可沿同一工作重開與預覽。公開工具清單與文件指引均使用新版入口。報告 `dist/rk0/stage2-public.xml`。 |
| 2026-11-30 | 首輪 Studio 與工作流管理回歸 | 9 項通過，1 項失敗。新版 Studio 匯出目錄尚未建立時，先檢查連結會觸發 FileNotFoundError。已修正為逐層建立後立刻核對，舊版同一資料夾的防連結界線維持有效。報告 `dist/rk0/stage2-studio.xml`。 |
| 2026-11-30 | 首輪 Stage 2 封裝 | FAIL。建置期間程式碼更新，Studio 封裝的來源一致性檢查攔下過期底座 wheel。原有候選未受影響。第二候選以修正完成的快照重建。 |
| 2026-11-30 | 受管指引與舊工作回讀 | PASS，2 項。拒絕讀取舊工作區目錄時仍從當時的版本資源載入字幕綁定指引。既有補強工作的識別碼和來源可從新版 CLI 接續。報告 `dist/rk0/stage2-compat.xml`。 |
| 2026-11-30 | Studio 批次匯出回歸接續 | PASS。修正後重跑首輪失敗項，實際匯出可重開及按原指紋重取，匯出留在 Studio 受管狀態。報告 `dist/rk0/stage2-export-r2.xml`。 |
| 2026-11-30 | 第二候選封裝檢查 | 完整 ZIP SHA-256 `4ec280fb35dae683ae8cdea21937a07d3595a006fce426f50ff700fd927ee3d0`，7 項通過、1 項失敗。既有隔離檢查發現底座 wheel 包含字幕指引。已將指引改由 Studio 資源提供，底座沿用通用讀取契約，待最新候選重驗。報告 `dist/rk0/stage2-package.xml`。 |
| 2026-11-30 | 舊安裝 CLI 與新工作流匯入、再連線 | PASS，3 項。`install-workflow --archive` 可讀取使用者指定的舊來源，重送沿用原 `work_id`，接收端待確認時無安裝寫入。報告 `dist/rk0/stage2-install.xml`。 |
| 2026-11-30 | 0.4.5 生成工作流的升級重播樣本 | PASS。由正式 0.4.5 Runtime 讀入、建置並安裝原 Graph Adapter，再實際執行。保存原工作流、Run、版本來源、套件及產物位置於 `dist/rk0/oldg/legacy-fixture-receipt.json`，供後續相容執行與升級測試。 |
| 2026-11-30 | 底座原始碼的舊已安裝 Adapter 重播 | PASS。複製 0.4.5 工作區後以新版底座執行原工作流，`flow_id` 一致，新 Run 成功。原 Run 仍可讀取，其產物 SHA-256 `1e4af25fd1afb2f33de07399145f7ece48743958684f95670f96c8cce541bd01` 與重播前相同。收據 `dist/rk0/oldg-s2/stage2-replay.json`。 |
| 2026-11-30 | 第二候選的 Windows 啟用自檢 | 第一次平行啟動時，39 項套件檢查通過，產品自檢超過 180 秒，未啟用該環境。以同一套已備環境在新測試目錄單獨重跑完整 CLI 與 MCP 自檢通過，耗時 14.768 秒。原啟動日誌 `dist/rk0/p2/ready/cold.stderr`。 |
| 2026-11-30 | CLI 定稿後實際執行與匯出 | 首輪及第一次複驗的定稿已保存。CLI 實際執行超過測試原 40 秒等待值，第二次逾時的報告為 `dist/rk0/stage2-scope.xml`。此冷執行案例沿用其他 Windows worker 回歸使用的 120 秒等待值重跑，工作流執行與分享斷言保留。 |
| 2026-11-30 | CLI 定稿、執行與分享的針對性重跑 | PASS。原工作完成定稿、執行已安裝版本並匯出分享。測試命令使用新的個案等待值，在獨立測試程序中移除外層聊天的工作階段環境變數。報告 `dist/rk0/stage2-cli-rerun.xml`。 |
| 2026-11-30 | Stage 2 最新候選 `rk-consolidation-s2-r5` | 建置成功，完整 ZIP SHA-256 `96853e55fce550eee36a1626dbd6928661bf7a77e33a49642f6aba9c7e9d6043`。封裝、公開清單、文件與底座獨立性 8 項通過。字幕指引由 Studio wheel 提供，ZIP 根層未建立舊儲存區。報告 `dist/rk0/stage2-package-r5.xml`。Windows 空快取案例 18.812 秒回報缺件，未產生啟用收據。 |
| 2026-11-30 | Stage 2 最新候選 Windows 完整包 | PASS。完整 ZIP 離線冷啟動 199.937 秒，重開 2.235 秒，Studio 入口 2.547 秒，建立草案 6.407 秒。共用環境通過 CLI 與 MCP 啟用自檢，實際從 Studio wheel 讀得字幕指引，CLI help 除去已退場的名稱，並確認工作區未建立 `blueprints/`。收據 `dist/rk0/p2r5/receipt.json`。 |
| 2026-11-30 | 最新候選的舊工作流回放和舊目錄拒讀 | PASS。用完整包已啟用的底座執行 0.4.5 Adapter，阻止開啟根層舊儲存區中的任何檔案。新 Run 成功，原 Run 與原產物 SHA-256 一致。收據 `dist/rk0/oldg-r5/stage2-packaged-replay.json`。 |
| 2026-11-30 | 隔離的舊 Studio 定稿樣本 | PASS。在 0.4.5 獨立 Studio 的 SQLite 備份副本中，以舊版實際契約保存校閱確認和工作流版本 `graph_copy@1.0.0`。原 `work_id`、專案 ID、版次、範圍雜湊和建置回執留存於 `dist/rk0/olds/legacy-draft-receipt.json`。 |
| 2026-11-30 | 工作流生命週期和宿主引導的完整回歸 | 首輪 48 項通過，1 項在 Windows CLI 的 40 秒等待值逾時。相同案例以 120 秒等待值完整重跑通過，原執行結果與分享斷言保留。首輪耗時 2,192.81 秒，其中已安裝版本的比較、採用與回退耗時 638.347 秒，分享往返 273.868 秒，試做失敗後改版續作 243.616 秒。報告 `dist/rk0/stage2-design.xml`、`dist/rk0/stage2-cli-rerun.xml`。 |

Stage 2 通過 Windows 與本階段工作流驗收。最新候選已取回正式工具與套件證據，生命週期回歸共有 49 項取得通過結果，其中一項以獨立重跑佐證。下一階段以保存的舊版工作區副本驗證資料升級與回復。

## Stage 3｜舊工作區升級與回復

| 日期 | 檢查 | 結果 |
| --- | --- | --- |
| 2026-11-30 | 舊版真實樣本的唯讀預覽 | PASS，5 份。包含獨立底座、獨立 Studio、完整分裝、已安裝 Adapter，以及已定稿工作。底座及 Studio 資料位置、已裝工作流、舊版指引和待匯入定義皆可辨識。新工作區維持空白。收據 `dist/rk0/stage3-legacy-previews.json`。 |
| 2026-11-30 | 升級和回復交易、底座及 Studio 的 SQLite 回歸 | PASS，32 項，87.78 秒。驗證範圍變更、同版異內容、執行中資料、未知檔案、與已存在的 FileLock 互斥、中斷後接續，以及回復後保留升級後新增的歷史。報告 `dist/rk0/stage3-transaction-r3.xml`。 |
| 2026-11-30 | 正式完整包回放準備 | 固定候選 `rk-consolidation-s3` 的建置已啟動。Windows 驗收腳本 `dist/rk0/verify-stage3-upgrade.py` 會使用一套已準備的產品環境回放各資料形態，並在每個案例開始及結束時輸出進度。 |
| 2026-11-30 | 正式 Stage 3 候選與唯讀預覽 | 建置與快速套件驗收通過，共 6 項。完整 ZIP SHA-256 `316badbdf1864ab3e33e5cd0c954c04467157a09d72210bc68f26286897e7f7f`。解壓後以正式 PowerShell 啟動器預覽舊版已安裝工作區，列出 9 項映射與 1 份來源定義。目標沒有建立產品環境或執行資料庫。報告 `dist/rk0/stage3-package.xml`，預覽 `dist/rk0/s3p/preview.json`。 |
| 2026-11-30 | 正式包冷啟動後的歷史日誌衝突 | 新候選離線準備通過，耗時 107.2 秒。實際升級預覽攔下新舊 `launcher` 目錄的衝突，兩端資料均保留。改為依每個啟動日誌檔案預覽及合併。修正後的快速回歸 10 項通過，22.52 秒。報告 `dist/rk0/stage3-logs.xml`。 |
| 2026-11-30 | 修正後的升級程式與已準備環境回放 | PASS，6 份。依序驗證獨立底座、獨立 Studio、完整分裝、已安裝 Adapter、已定稿工作及未登錄的舊版來源 ZIP。讀回原 Run、核對原產物內容、以原識別碼開啟定稿。未登錄 ZIP 建立待確認的工作。六份都完成真實回復，且沿用同一套產品環境。收據 `dist/rk0/stage3-warm-source-smoke.json`。 |
| 2026-11-30 | Stage 3 修正後封裝 | PASS。固定候選 `rk-consolidation-s3-r2` 完整 ZIP SHA-256 `e49b1b0841c68d9714cadbe94f6da0da0580d81a83bea6c7c60c01dd09ad770d`，快速套件檢查 6 項通過，0.97 秒。報告 `dist/rk0/stage3-package-r2.xml`。同一程序正在回放六種外部來源及原位套用、回復案例。 |
| 2026-11-30 | Windows 兩程序互斥 | PASS。第一個子程序持有 Runtime 的 FileLock，第二個無法進入資料切換。第一個結束後第三個能正常取得同一批鎖。`dist/rk0/stage3-concurrency.xml`。 |
| 2026-11-30 | 已準備環境的原位升級回放 | PASS。原位合併後，能以原 Run ID 讀回舊資料，產物內容一致。原根層舊存放區已移入回復備份，回復時取回原封存和 SQLite 歷史。收據 `dist/rk0/stage3-warm-in-place.json`。 |
| 2026-11-30 | 正式候選 `rk-consolidation-s3-r2` 的 Windows 升級回放 | PASS，7 種情境。完整 ZIP 新建共用環境 94.1 秒，後續各情境沿用同一環境。獨立底座、獨立 Studio、完整分裝、已安裝 Adapter、已定稿工作、未登錄 ZIP 和原位移轉均完成套用及回復。已安裝舊版 Adapter 以原工作流 ID 重跑成功，實際耗時 28.2 秒。原資料及新增成果依切換收據保留。收據 `dist/rk0/s3r2/receipt.json`，安裝包 SHA-256 `e49b1b0841c68d9714cadbe94f6da0da0580d81a83bea6c7c60c01dd09ad770d`。 |

Stage 3 的 Windows 資料升級與回復驗收通過。Stage 4 先完成本機的完整驗收，沿用相同候選及舊版樣本。原生 Linux 與 macOS 結果另行取得。

## Stage 4｜本機整合驗收

Windows 初次使用維護手冊的全庫命令，Runtime 收集 1,090 項、Studio 收集 592 項。依使用者確認的範圍，已停止全庫批次，集中驗證共用環境、整包、公開入口、工作流來源、升級與回復。正式驗收採下方逐項對應的產品證據。原批次紀錄與本輪收據保存在 `dist/rk0/windows-stage4/`。

| 驗收 | Windows 已取得的證據及待補項目 |
| --- | --- |
| A01 整包 | Windows 針對 `s4-r6` 的 5 項測試，驗過公開清單、整包與元件、鎖定資訊、預設對話模式及舊儲存區拒讀。報告 `dist/rk0/stage4-r6-layout.xml`。 |
| A02 冷啟動 | `s4-r6` 實際用空快取回報缺件及重試方式。補齊快取後在 97.995 秒完成離線準備，檢查 39 個套件及 CLI／MCP。重啟沿用同一 Python。收據 `dist/rk0/product-guard-win-r6/receipt.json`。 |
| A03 工作續作 | 最新整包用同一直譯器，實際從 CLI 匯入後由 MCP 重新連線，讀回相同工作識別、狀態及補強預覽。也驗證 Studio 訪談重開後讀回原答覆。 |
| A04 同版放行 | Stage 2 的實際 CLI 定稿、執行及分享複驗通過。 `s4-r2` 整包的 MCP 測試通過草案和定稿的兩輪確認。 |
| A05 無舊儲存區 | Stage 3 正式 ZIP 無工作區根層舊儲存區。原位升級回放已核對舊路徑移入回復備份。 |
| A06 形態相容 | `s3r2/receipt.json` 保存三種舊安裝形態以及原位升級與回復。 |
| A07 資料移轉 | 正式包讀回已定稿 Work，並將未登錄的舊來源 ZIP 轉成待確認工作。預覽回歸涵蓋內容衝突及未知資料。 |
| A08 舊執行可回放 | 同一正式包已執行舊 Adapter，保留原流程識別、原 Run 和產物。見 `s3r2/receipt.json`。 |
| A09 中斷與回復 | 正式包回放實際回復與升級後新增資料。`s4-r6` 實測未完成升級時會攔截底座與 Studio 入口，接續後讀回原草案及 Run，保留成果，並完成重送與回復。交易回歸另覆蓋啟用指標前後中斷和互斥。 |
| A10 檔案與授權 | 已驗證未知檔案、同 ID 異內容及活躍工作會擋下套用。Windows `s4-r8` 另實測損毀 ZIP、改動產品鎖、過期升級確認與錯誤回復確認，對應收據見本節。 |
| A11 公開相依 | Stage 2 已回放舊 CLI／MCP 工作 ID。Stage 4 更新整合版安裝指引，並通過 Studio 訪談提示的相容測試。 |
| A12 使用體驗 | 最新整包已驗證 Studio 即時增量、串流順序、串流中斷、內建宿主契約與 MCP 重連。封裝測試 20 項通過，收據 `windows-stage4/sealed-s4r2/receipt.xml`。 |

Stage 2 與 Stage 3 的產品候選已比對 wheel 內部程式及資源。底座 175 個成員、Studio 105 個成員與契約 27 個成員的內容一致，共用依賴鎖亦一致。Stage 3 新增的升級程式和啟動流程另有正式包回放證據。對照收據 `dist/rk0/windows-stage4/runtime-parity.json`。

| 檢查 | 結果與證據 |
| --- | --- |
| Studio 訪談下一步 | 舊提示仍指向藍圖操作。已將建議的動作換成工作流草案、來源交付與查看匯出，並可在相同專案重新讀回待定稿狀態。8 項源碼測試通過，涵蓋 CLI 串流、真實 MCP 重連、兩輪校閱及已確認舊來源的讀回。收據 `dist/rk0/windows-stage4/actions.xml`。 |
| Stage 4 新候選 | `rk-consolidation-s4-r1` SHA-256 為 `9d08bd1cb0000f9bd978e0f576b871d52acd0551a4494d518fab0462d1cd9cf5`。已逐層比對 ZIP，產品程式變更只在 Studio 的 `design_review.py` 與 `facade.py`。底座、升級程式、共用鎖及兩個範例包內部檔案一致。收據 `dist/rk0/s4r1/nested-delta.json`。 |
| 全庫批次的時間觀察 | Documa／Wasm 首輪測試分別在 153.6／173.8 秒完成安裝，超過測試等待上限。Documa 首次重跑觸發觀測清冊過期，保留了重新綁定工作。對應證據在 `runtime.log`、`documa-retry.xml`、`construction-retry.xml`。 |
| 封裝串流 | Stage 3 第二候選已驗證不完整串流、用量或授權阻擋與 CLI 即時輸出。生成流程的正向案例首輪超過 60 秒。依本次驗收範圍，Stage 4 用封裝環境直接複驗串流解碼、順序與 CLI 增量輸出。原始收據 `dist/rk0/windows-stage4/sealed/receipt.xml`。 |
| 啟動失敗收據 | 新候選空快取實際回報可機讀的缺件與重試方式，工作區保持未啟用。啟動、升級與回復的 12 項測試通過，收據 `dist/rk0/windows-stage4/recovery.xml`。 |
| 試跑中斷接續 | Wasm 重跑先通過工具資格，試跑第二案逾時後沿原工作和建置接續時，已留下的 wheel 引發 `FileExistsError`。底座改為在暫存處生成完整 wheel 再原子寫入，候選 ZIP 也在寫入前生成完畢。原本的中斷情境與留下不完整套件的情境皆通過，續用原建置編號。2 項收據 `dist/rk0/windows-stage4/restart.xml`。 |
| 字幕工作流 | 115 項通過，8 項依既有測試條件略過，原因是指定的 CPU 測試環境缺少選配 `torch`。總耗時 595.15 秒，收據 `dist/rk0/windows-stage4/asr.xml`。 |

2026-12-01，Windows 本機的異動範圍驗收通過。實機候選為 `rk-consolidation-s4-r2`，整包 SHA-256 為 `d59474d642240d08dc03787f8ec69cae264e7edf790db086ce682d5e0537427f`。與完成七種升級／回復回放的候選相比，逐層比對確認遷移程式、共用鎖及參考流程內容一致，程式差異集中於離線缺件收據、試跑中斷恢復及 Studio 訪談指引。見 `dist/rk0/s4r2/nested-delta.json`。

| 後續檢查 | 結果與證據 |
| --- | --- |
| 三平台共用的產品驗收命令 | `tools/verify_product_release.py` 已在 Windows 用實際啟動器跑過空快取、冷啟動及重啟，耗時 3.519、73.255 及 1.291 秒。修正測具的多行 JSON 讀取後，在同一已安裝環境驗證預覽、套用、重送與回復。升級後讀回同一草案與版次，回復後原資料庫指紋仍一致。原生紀錄在 `dist/rk0/product-acceptance-win/`，回復收據在其 `recovery/receipt.json`。 |
| 整包操作指引 | 兩份元件 README 改用根目錄啟動器，與共用 Python 環境一致。新候選 `rk-consolidation-s4-r4` 的 SHA-256 為 `3b5b22470fea9204524db77735ff280ceeda6d11a3b75ebb70fc78ce17461384`。對照實機候選，差異限於隨附文件及原始碼封存，執行 wheel、啟動器、共用鎖、升級程式與參考流程皆逐檔一致。封裝、公開清單及 manifest 共 3 項檢查通過，見 `dist/rk0/s4r4-layout.xml` 與候選目錄的 `archive-delta.json`。 |
| GitHub 整包驗收設定 | `product_only` 模式在三個原生 runner 使用同一次建置的 ZIP，執行整包驗收腳本並留存各平台收據。發布流程也等待此項驗收。已在本機解析 YAML、查核成品來源，並模擬 6 種事件及參數組合，包括只驗產品同時勾選發布時仍不會發布。靜態檢查紀錄 `dist/rk0/ci-product-mode-audit.json`，原生執行待實測。 |
| Run／Artifact 遷移覆核 | 共用命令用 Runtime 寫入測試 Run、事件及交付索引，依舊工作區的路徑存放，再透過新產品入口遷移。Windows 實測確認草案版次、Run ID、狀態、原事件以及交付成果 SHA-256 全數一致。回復後目標移除遷入資料，來源 SQLite 與成果檔維持原指紋。見 `dist/rk0/product-history-win-r2/receipt.json`。 |
| 隨包 Studio 指引 | 宿主連線明列共用 Python 與 `result.python`。產品升級及回復以根目錄啟動器操作，單一工作流沿原套件更新收據回退。重跑 Windows 的 `--prepare-only --offline` 及 `workflow-design host_contract` 通過。新版候選 `rk-consolidation-s4-r5` 的 SHA-256 為 `9a74d71570f8b9398d22ba328632f6287bd91caee897677b0e9747393c5d5c02`。相比 `s4-r4`，ZIP 內容只更新 Studio 四份文件及原始碼封存。包內指引連結已逐一核對，封裝、公開清單及 manifest 3 項通過。見 `dist/rk0/s4r5-layout.xml` 及候選目錄的 `archive-delta.json`。 |
| 中斷時的公開入口 | 用先前封裝的底座直接查詢待續升級的測試工作區，證實原 CLI 仍可讀取。現在 CLI、已連線的 MCP 及 Studio 收到 `PRODUCT_UPGRADE_PENDING` 後會停在工作區資料存取前。Windows 入口與原範圍測試 3 項通過，啟用指標前後中斷、備份改名中斷與跨程序互斥 5 項通過。見 `dist/rk0/stage4-upgrade-guard.xml` 和 `dist/rk0/stage4-upgrade-pointer.xml`。 |
| 修正後的 Windows 整包 | `rk-consolidation-s4-r6` SHA-256 為 `a1fd11b9fda78ca22627f9b3e073428b57881f88a73838c0ed20e3c0c2bd522c`。以整包啟用的 Python 實測底座及 Studio 的直接入口遇到待續升級會回傳同一錯誤。空快取、共用環境、實際升級、草案與 Run／Artifact 讀回、重送及回復皆通過。收據 `dist/rk0/product-guard-win-r6/receipt.json`。 |
| 公開工作流入口 | 共用驗收命令另查 CLI 說明、真實 MCP 清單及四個退場 CLI 命令的接續提示，並在驗收完成後確認工作區無舊儲存目錄。以 `s4-r6` 安裝的 Python 在 Windows 實測，現行工作流入口與四組替代提示相符，53 個 MCP 工具沒有列出已退場的入口。收據 `dist/rk0/product-public-routes-r6/receipt.json`。 |
| 單元件開發打包 | 底座及 Studio 的單元件打包要求具名候選，ZIP、雜湊與清單寫入該候選的 `components/`。路由及候選防覆蓋測試共 3 項通過。實際 Studio 開發包校驗成功，預設公開發行清單保持原雜湊。見 `dist/rk0/stage4-private-component.xml` 及 `dist/rk0/stage4-private-studio.json`。 |
| 隔離後的公開整包 | 以一般完整打包命令建立 `rk-consolidation-s4-r7`，SHA-256 為 `16969fe7a5abb9fc547ee22814ac5ed35c8ad7b953b3e30792125adb90b4764f`。公開清單只有整包及工作流 ZIP，兩份元件 ZIP 均存於 `components/`。封裝、清單與產品 manifest 共 3 項通過。12 個執行檔案，包括四個 wheel、啟動器、共用鎖及升級程式，皆與 Windows 實機候選 `s4-r6` 逐檔一致。見 `dist/rk0/stage4-r7-layout.xml` 及 `dist/rk0/stage4-r7-release-audit.json`。 |
| 草案確認及 Studio 串流 | 三平台共用腳本新增當版確認、改版後舊確認失效及串流檢查。Windows 使用 `s4-r6` 安裝的 Python 實測，未確認的初稿無法預檢工具，改版後舊確認回傳 `REVISION_CONFLICT`，本版確認可沿同一 `work_id` 保存。Studio 在輸入關閉前送出兩段依序的增量；截斷輸入則先送出已完成的增量，再回報 `INPUT_INVALID`。收據 `dist/rk0/product-review-win-r6/receipt.json` 及其 `stream-interruption/receipt.json`。 |
| 整包授權及完整性 | `s4-r8` SHA-256 為 `7e1fc697344ae7a8808b31ee527e6c4e5709544448d94698449cefd672fbbc0e`。Windows 實際傳入過期升級範圍、錯誤回復範圍，均回報 `PRODUCT_UPGRADE_SCOPE_MISMATCH` 並指向重新預覽或查詢狀態。資料庫、成果及啟用指標在拒絕後保持原狀，正確範圍仍可完成升級、重送及回復。改動外層 ZIP 或包內產品鎖的兩份副本也實測被拒絕且維持未啟用。5 項啟動／升級及 3 項封裝測試通過。見 `dist/rk0/product-scope-win-r8/receipt.json`、`dist/rk0/product-integrity-win-r8/receipt.json`、`dist/rk0/stage4-r8-upgrade-scope.xml` 及 `dist/rk0/stage4-r8-layout.xml`。 |

依 2026-12-01 使用者安排，Linux、macOS 的原生驗收交由後續系統測試。[共用驗收命令](../../maintenance.md#整合產品驗收)

## Stage 5｜本機文件與候選包交付

**本機交付驗證通過（2026-12-01）。** 候選 `rk-consolidation-s5-r1` 位於 `dist/candidate-rk-consolidation-s5-r1/release/`。同目錄提供 `versions.json` 與 `SHA256SUMS`。

| 交付資產 | 型態 | SHA-256 |
| --- | --- | --- |
| `RoutineKeel-workspace-0.4.6.zip` | 完整產品 | `7f51e7263ad579a5f586d0f507677901d3e85c5d77deec8e973c01e8472c8536` |
| `flow_copy-0.2.4.zip` | 參考工作流 | `2f6a02ce406aaed3d23457b561ee5395157074933137b976b8d9f1f159d07984` |
| `flow_subtitles-0.5.2.zip` | 參考工作流 | `0150511201107136114fea981df4a2c10edb3bbcd473e746a1dbd9dd7f82e8f2` |

| 項目 | 結果與證據 |
| --- | --- |
| 操作文件 | 根 README、底座 README、目錄及移轉頁改用整包啟動、共用 Python、升級預覽及回復收據。底座 README 保留可展開的早期版本紀錄。兩份 README 與移轉指南通過文件品質檢查；6 份文件的 37 個本機連結可解析。 |
| 候選內容 | 四項封裝、公開清單、manifest、文件連結與雜湊測試通過。兩個參考工作流的 ZIP 內部檔案與 `s4-r8` 一致。執行 wheel 的變更限於底座 README 相關 metadata 與 RECORD，依賴宣告、Python 程式、共用鎖及兩個產品 bootstrap／upgrade 腳本一致。見 `dist/rk0/stage5-r1-delivery.xml` 與 `dist/rk0/stage5-r1-package-audit.json`。 |
| Windows 文件命令 | 最新候選在隔離工作區通過空快取、離線冷啟動、重啟、CLI 與 MCP 宿主入口、同版確認、串流、升級及回復。冷啟動 118.557 秒，PowerShell 7 重啟 1.870 秒。Windows PowerShell 也能用 `--prepare-only --offline` 讀回同一個啟用世代與共用 Python。見 `dist/rk0/product-s5-win-r1/receipt.json` 與同目錄的 `restart-windows-powershell.out`。 |

Linux、macOS 後續透過系統的 `product_only` 整合驗收取得原生收據；正式發布仍須通過三平台檢查並取得發布授權。[發行與驗收方式](../../maintenance.md#github-發行)
