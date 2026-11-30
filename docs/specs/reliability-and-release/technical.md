# 規格整理 v 1.2.0

## 技術規格文件

### 背景、目標與假設

2026-12-01 已確認附件 P0、P1、P2 的完整範圍。以 `rk-consolidation-s5-r1` 的 0.4.6 本機候選為實作基準，0.4.5 公開資產為升級回歸基準。Studio 與底座隨完整產品安裝，共用 CPython 3.12 啟動環境。工作流及能力包可獨立交付。沿用 SQLite、FileLock、本機 Worker、CLI／MCP 和既有工作識別。Studio 保存工作設計及核准，底座保存安裝、執行和產物。現有工作流交付仍依同版流程確認、同版定稿確認及實際收據往下走。[產品整合規格](../workflow-product-consolidation/technical.md) · [候選驗證](../workflow-product-consolidation/verification.md#stage-5本機文件與候選包交付)

研究階段以 Ruff 0.17.5 重跑全庫，得到 16 項錯誤。現有 Studio CI 已跑全庫檢查，遠端合併規則仍須核對。三份本機候選 ZIP 與 manifest 的大小及 SHA-256 一致。已用合成 SQLite 3.39.4 資料庫重現已提交 WAL 的讀取差異。候選已有 Windows 本機交付證據，Linux／macOS 原生整包、正式宿主、長片及外部實收依各自環境驗收。[現有 CI](../../../.github/workflows/studio-acceptance.yml) · [既有定稿驗收](../workflow-design-finalization/verification.md) · [效率檢核紀錄](../workflow-efficiency-audit/verification.md)

維護者需要確認版本、打包和放行證據。工作流作者需要從原工作看到卡點、確認事項與續作入口。執行者需要分辨排隊、執行、成果已交付和等待復原。接收者需要先查相容性與權限，再查驗成果及來源。範圍為本機產品、候選與發行流程和公開擴充契約。P3 的雲端排程、任意工具執行及市集維持附件所列暫緩狀態。

### 附件追溯與優先級

附件名稱 `deep-research-report (29).md`。下表合併重複建議並保留各自驗收。Doctor 先在 P0 做基本診斷，再於 P1 納入完整復原事件。正式收據放在 P1，服務內部分責放在 P2。相容性 manifest 納入 RK11。報告中的歷史數字與新候選實測分別保留。

| 編號 | 級別 | 規格項目 | 附件行 |
| --- | --- | --- | --- |
| RK01 | P0 | 發行、版本及文件來源 | 55、132、158、168 |
| RK02 | P0 | 全庫 Ruff 歸零和合併門檻 | 56、159、169 |
| RK03 | P0 | 配對效能基準及採用門檻 | 57、134、160、170 |
| RK04 | P0 | Doctor 基本診斷 | 61、133、161、171 |
| RK05 | P1 | 活動 SQLite 唯讀資料新鮮度 | 60、133、171 |
| RK06 | P1 | 工作時間軸與完整復原診斷 | 61、81–89、135、161、172 |
| RK07 | P1 | 跨庫收據、關聯與續作 | 59、135、181 |
| RK08 | P1 | 跨庫及檔案提交中斷重播 | 59、173 |
| RK09 | P1 | FileLock 更新與依賴稽核 | 62、162、174 |
| RK10 | P1 | 發行建置來源驗證 | 63、132、162、175 |
| RK11 | P1 | 工作流相容性與權限預檢 | 91–95、136、162、176 |
| RK12 | P2 | 可攜的執行證據包 | 137、177 |
| RK13 | P2 | Python 支援矩陣 | 64、178 |
| RK14 | P2 | 未完成驗證與負例追蹤 | 65、179 |
| RK15 | P2 | WorkflowService 內部分責 | 58、180 |
| RK16 | P2 | 穩定的能力包與 Adapter SDK | 138 |
| RK17 | P2 | 工作流演進回歸案例集 | 139 |

### 系統與核心流程

維護者從乾淨來源建候選，核對版本、鎖定依賴及封裝證據，再跑正確性、相容性、品質及適用的採用檢查。正式發布沿既有授權及 `packages.yml` 放行。作者或執行者以已授權工作區查 Doctor 或原工作，依阻礙提示走原有修復／續作入口。分享前先對指定包做唯讀預檢。已完成工作可匯出最小證據，接收者以預期的發行來源與摘要查驗。

底座共用服務提供報告和唯讀投影。CLI 和 MCP 僅轉譯參數與結果，圖形介面或宿主沿用可用入口。Studio/Runtime 各讀各自權威資料，跨庫關聯僅採收據中的識別與指紋。發行門檻由 `tools/` 和 CI 負責。對照 Prefect 的排隊、Worker 派送及執行狀態語意，RoutineKeel 採既有本機狀態和事件作來源。[Prefect 狀態](https://www.prefect.io/docs/v3/concepts/states) · [Prefect 儲存庫](https://github.com/PrefectHQ/prefect)

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 308" role="img" aria-labelledby="arch-title">
  <title id="arch-title">RoutineKeel 模組和證據資料流</title>
  <defs><marker id="tip" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0L8 4L0 8Z" fill="#475569"/></marker></defs>
  <rect width="900" height="308" fill="#f8fafc"/>
  <g fill="#fff" stroke="#94a3b8" stroke-width="1.5">
    <rect x="25" y="110" width="150" height="78" rx="9"/><rect x="230" y="110" width="215" height="78" rx="9"/>
    <rect x="502" y="29" width="176" height="76" rx="9"/><rect x="502" y="110" width="176" height="78" rx="9"/>
    <rect x="502" y="204" width="176" height="76" rx="9"/><rect x="730" y="204" width="146" height="76" rx="9"/>
  </g>
  <g fill="none" stroke="#475569" stroke-width="2" marker-end="url(#tip)">
    <path d="M175 148H230"/><path d="M445 129H472V67H502"/><path d="M445 149H502"/>
    <path d="M445 170H472V242H502"/><path d="M730 242H678"/>
  </g>
  <g fill="#0f172a" font-family="'Microsoft JhengHei', sans-serif" font-size="15" text-anchor="middle">
    <text x="100" y="143">宿主／CLI／MCP<tspan x="100" dy="23">查工作、查包、匯出</tspan></text>
    <text x="337" y="143">底座共用服務<tspan x="337" dy="23">診斷、關聯、預檢、證據</tspan></text>
    <text x="590" y="60">Studio SQLite<tspan x="590" dy="23">版次與核准</tspan></text>
    <text x="590" y="143">Runtime SQLite<tspan x="590" dy="23">安裝、排隊與執行</tspan></text>
    <text x="590" y="236">本機檔案<tspan x="590" dy="23">套件、成果與收據</tspan></text>
    <text x="803" y="236">打包與 CI<tspan x="803" dy="23">發行清單與證明</tspan></text>
  </g>
</svg>
```

### P0 發行一致性、品質門檻與基本診斷

**RK01 版本。** 產品版由底座建置 metadata 提供，Studio 產品版須與之相符。契約 wheel、內建技能、工作流和能力包保留自身版本。發行組合由現行打包器讀取這些來源，輸出既有 `versions.json`、`SHA256SUMS` 及產品 manifest。`versions.json` 現有欄位及檔名規則保留。每個候選在實際 ZIP、wheel `METADATA`、啟動時版本、發行清單、README 現版區塊和 ZIP 相對檔名間比對。根、底座及 Studio README 的現版文字由相同建置資訊產生或以同源片段校驗，歷史段落明確標示。來源樹的下載入口指向官方 Release，包內顯示自己的版本與通道，候選一律標候選。移除產品手冊中硬編碼的 repository 可見性敘述。空清單、重複、缺件、額外公開資產或任一版號／SHA 不符均退出非零。使用現有 `tools/release.py` 與發行驗證入口。[打包程式](../../../tools/release.py)

**RK02 全庫 Ruff。** 以 Studio 鎖定 Ruff 版本、根目錄 `ruff check .` 及既有 Studio 較嚴範圍重跑。Stage 0 固定掃描檔案清單，包含送交的 Python 來源、工具、流程及測試，排除生成品與環境。現行 16 項分類按實際行為修正。若確有例外，在最窄目錄或規則留下理由與對應測試。使用穩定名稱的單一全庫檢查結果接入 PR 與發布檢查。以無效 candidate 或 CI 測試分支證明違規退出非零，並另外核對遠端 required check/ruleset。與行為有關的警告修正應有原測試或專項驗收。[現有 Ruff 入口](../../../.github/workflows/studio-acceptance.yml)

**RK03 配對效能。** 固定 Windows、WSL 各自的硬體、磁碟、CPython、SQLite、套件雜湊、測試資料指紋、宿主／固定回覆版本和快取狀態。基準與候選在同主機交錯 AB／BA，每一情境每平台保留至少 40 組有效配對。空快取離線安裝、宿主服務首筆有效回應（冷／暖）、故意斷線至同工作接回、已有草案到可操作的續作狀態、佇列 `submit` 至持久化首筆實際進度各獨立計時。冷／暖操作照實分組。佇列測試固定 Worker 就緒條件，入列回覆與第一筆 Worker 進度分別計時。人工等待、公共下載和真實供應商波動另列，結果須保留輸出等值、品質、核准及費用前提。失敗／逾時必列入分母與證據，整組判不合格。合格組輸出兩版 p50／p95、逐對差值、原始樣本和有效／總樣本。超過規定環境噪音、樣本不足或任一必要證據缺漏則記 `NOT_EVALUABLE`。

對改預設路徑的候選採下列初始回歸門檻。各必要組候選 p50 ≤ `baseline_p50 + max(5% × baseline_p50, 50 ms)`，p95 ≤ `baseline_p95 + max(10% × baseline_p95, 100 ms)`。以排序後 `ceil(q × n)` 個樣本取 p50／p95，並另外保存配對差值的中位數。任一必要組不合格即不得啟用該候選的預設路徑。環境噪音以同版 A/A 配對量測，若同一情境的兩組 A/A 時間差超過該門檻則先排除量測環境問題。原 A12 的逐對業務縮時 20%、自動耗時增幅 10% 上限與使用者核准的 19.308% 單候選例外照原驗收紀錄。效能改善宣告另須通過該功能原定成效門檻。五組變慢的跨迭代共用保留原採用停點。[定稿配對與例外](../workflow-design-finalization/verification.md) · [跨迭代負例](../workflow-efficiency-audit/verification.md)

**RK04 基本 Doctor。** 擴充現行 `doctor`、保留原 JSON 入口與欄位，並提供同語意的 MCP 查詢。第一批顯示 Worker 租約或缺少觀測、最舊排隊年齡、底座與 Studio 可讀版本、WAL 可見性、使用中產品包摘要與 manifest 是否一致。排隊年齡取仍為 `queued` 的最早提交時間，達 300 秒即提示，閾值與觀測時間一併回傳。有執行權威記錄時依既有租約到期規則判斷，缺 Worker 觀測則明示。每個問題給定 `code`、受影響範圍、觀測時間、下一步文字，以及可安全引用的既有查詢入口。租約／新鮮度資料缺失時顯示未知。此查詢不啟動 Worker、不建立資料庫、不執行修復或安裝。`DB_BUSY` 等受阻檢查保留其他健康結果。[現行 Doctor](../../../flow_base/src/flow_base/observability/commands.py)

### P1 可靠的讀取、跨庫生命週期及發行信任

**RK05 唯讀來源。** 盤點 `Workspace.discover`、Run 身分檢查、Plan 及診斷的 `immutable=1`。活動資料庫使用可見已提交 WAL 的唯讀路徑，且不得建立或改寫產品狀態及 SQLite 旁檔。如果旁檔可安全使用，讀者使用 `mode=ro` 和有界讀交易。須驗證旁檔在連線前消失、目錄唯讀與最後一個 Writer 退出的競態。實作在底層無法保證無副作用時依既有可信快照提供 `snapshot` 與時間戳，或明確回 `unavailable`。只有可驗證靜態快照可用 `immutable=1`。無資料庫的首次掃描可保留既有 provisional 行為，活動資料讀取失敗不可把 provisional 當正式 `flow_id`／`run_id`。新鮮度逐來源回報 `live`、`snapshot` 或 `unavailable`。非空 WAL 僅表示可能有待收整資料，讀取路徑與實際觀測決定新鮮度。[SQLite WAL 文件](https://www.sqlite.org/wal.html) · [目前發現入口](../../../flow_base/src/flow_base/workspace.py)

**RK06 時間軸與復原診斷。** 依 `work_id` 串起設計、版本、核准、資格、建置、安裝、`execution_id`、`run_id`、交付及 Artifact。獨立安裝的舊流程可由 `run_id`／`execution_id` 查看已知片段。整合 Worker／Queue、Studio、更新、交付與復原事實。事件依可取得的各來源序號排序，使用 `(occurred_at, source, source_event_id)` 穩定分頁。跨來源有父子關係時回明確 `parent_refs`，同一時刻的顯示順序不可當成因果。游標綁查詢 selector 和每來源高水位。來源權限／連線不足時回局部結果和來源錯誤，保留原 ID。安裝、執行、品質驗收和正式交付各自顯示。`recovery_pending` 必須有 reason code、觀測依據及修復入口，結果不明的外部工作顯示先查原回執。[Run 資料來源](../../../flow_base/src/flow_base/core/lifecycle.py) · [Studio 復原](../../../workflow_studio/src/workflow_studio/governance/recovery.py)

**RK07 跨庫收據。** 在既有工作、安裝及執行權威儲存位置擴充版本化唯讀證據。邊界由當事寫入方在同交易中保存狀態與收據，檔案副作用依已存在的 staging、完成證據查詢及復原語意銜接。每個邊界都有 `intent` 或既有等價持久記錄，再發生副作用，完成時保存 `committed` 與授權、摘要及引用。具體欄位見資料模型。相同 `operation_key` 及相同 `input_sha256` 回原結果。相同鍵及異指紋回衝突，維持已保存資料。若邊界收據缺失，先以精確身分與檔案摘要對帳。已確認的步驟可繼續，結果未知時保存原因並等原收據。舊紀錄可根據明確持久證據生成唯讀 `legacy_link`，保留來源，缺項標 `unknown`。舊資料的核准不可補造。[現有設計接續](../../../flow_base/src/flow_base/blueprints/workflow_design.py) · [安裝器](../../../flow_base/src/flow_base/blueprints/installer.py)

**RK08 中斷重播。** 測試程序使用已安裝候選、隔離 SQLite 和暫存工作區，在每個已識別 durable write 前後終止子程序並重啟。最少覆蓋定稿前提保存、資格結果與建置關聯、Studio／底座交接、安裝意圖／staging／落地／收據、入列／領取／Run 建立關聯、交付 staging／發布／入帳，以及更新／復原。每個點保存 PID 終止與重啟證據、首次／重送回應、作品指紋、寫入計數、終態或復原代碼。回放同鍵 2 次與兩客戶同時重送。相同採用只發生一次、相同入列回原 `execution_id`、相同交付只發布一次。另用無外部交易的測試替身模擬結果未知，重播不得重複送出。

**RK09 FileLock。** 檢查底座、Studio 及完整產品 `uv.lock` 的解算、安裝輪檔與直接／間接引用。落在受影響版本範圍已確認，已查看的直接生產碼使用 `FileLock` 或 `Timeout`。選版時核對官方各相關公告，對已查核的 `ReadWriteLock` 公告修補線為 4.2.1，實際固定版本須同時未落入其他適用通報，且接受目標 Python 與平台。各鎖檔及候選環境一次同步。測試跨程序互斥、期限、Worker 結束、更新與續作、正常可讀工作區、Windows／WSL 鎖文件語意及原生 macOS 核心 smoke。依賴稽核保存時間、政策來源、鎖摘要、公開通報 ID、直接／間接使用與狀態 `affected`、`not_applicable` 或 `unresolved`。稽核失敗或適用通報未結案阻擋該依賴候選。驗收使用正常並行與失敗回復樣本。[維護者公告](https://github.com/tox-dev/filelock/security/advisories/GHSA-cwqr-hh33-gh44)

**RK10 建置來源。** 對真正放行的 bytes 建 GitHub Artifact Attestation。固定發行 repository、簽發 workflow 身分、release tag 所解析的 commit SHA 與 ZIP digest。驗證端獨立取得預期 repository、workflow 和 commit，保存驗證結果。候選與正式資產有通道標記。驗證者可使用 GitHub 官方驗證入口，並依接收條件提供可攜證明與可信根。CI 在驗證每個實際上傳公開 ZIP 及 release manifest 雜湊後才可放行，維持 `SHA256SUMS`。舊包給歷史狀態 `provenance_unavailable`。錯 digest、不同 signer／commit、缺證明和無法驗證均有獨立代碼。現有啟動環境可使用驗證能力時在安裝前驗證。無網路／無驗證器時實際狀態須明示，正式可信模式以已驗的離線證明或稍後驗證繼續。現有舊包依其明列相容政策運作。[GitHub 官方文件](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations)

**RK11 非執行式預檢。** 重用現行 manifest、能力資格與路徑規則的資料部分。在載入、解壓或安裝之前，以有界讀取驗證 ZIP、版本與已授權路徑。禁止 import、子程序、執行工作流、下載清冊、網路探測、寫入或讀取 credential 值。報告 `supported`、`blocked` 或 `unknown`，項目含 OS／架構、Python、工具與版本、模型與可用性、網路目的地、讀寫路徑與憑證需求。憑證只顯示名稱與存在提示，目標路徑使用工作區內相對參照或已授權範圍表示。舊包缺欄位顯示未知，安裝時仍須走原權限、包摘要與資格重驗。機器可讀相容資訊由產品 manifest 和現有 Runtime／Studio schema 常數衍生，至少含 `runtime_schema`、`studio_schema`、`contract_version`、`workflow_package_format`、`min_reader_version`。升級入口先查相容，再決定是否走原有備份與遷移；舊閱讀器對新版以既有相容拒絕或回復指引處理。預檢結果綁包摘要與本機環境觀測，過期或改包要求重查。[產品升級與回復規格](../workflow-product-consolidation/technical.md) · [既有環境契約](../../../flow_base/components/workflow_contracts/src/routinekeel_contracts/runtime_environment.py)

### P2 可攜證據、相容性與維護

**RK12 證據包。** 預設匯出最小 JSON，可另選含證明的 ZIP，預覽後交由有授權的本機寫入。包內含 `bundle_version`、可核對的 workflow／spec／package 摘要、輸入指紋、產物指紋、工具／模型版本、核准狀態、經最小化的收據引用、已知證明與缺項。指紋及工作識別也可能揭露資訊，預覽須列出實際欄位和分享範圍；使用者選擇省略部分項時標為 `withheld`。預設無原始檔、絕對路徑、對話、設定、憑證或原始日誌。符合終態與明確交付證據的 Run 可標 `complete`，舊版或部分可用報告以 `partial` 呈現。相同資料以規範化序列化產生穩定內容清單，禁止覆寫未授權路徑。離線查驗區分摘要比對、可信根下的證明驗證、以及缺檔或缺證明。外部成果若另提供，只在明確選定本機檔案時核對。收到證據直接查驗即可，避免重跑工作或自動傳送。

**RK13 Python 矩陣。** 保留底座、Studio 及共享契約的 `>=3.11,<3.14`。CI 在原生 Windows、Linux、macOS 分別測試 3.11／3.12／3.13 的實際 wheel 安裝、匯入、CLI／MCP、核心 SQLite／FileLock 及相容舊資料 smoke。完整 3.12 產品 ZIP 繼續跑原三平台整包；WSL 保留為效能及鎖回歸環境。工作流自己的 Python、模型和硬體要求分開驗證。矩陣任一格缺失、跳過必要案例或解不開鎖即保留待驗，不能宣告該矩陣放行。[底座 metadata](../../../flow_base/pyproject.toml) · [Studio metadata](../../../workflow_studio/pyproject.toml) · [整包環境](../../../tools/product_environment/pyproject.toml)

**RK14 追蹤。** 在本機準備每個題目的可發布 issue 內容，含專案內責任角色、重現環境、證據指標、關閉條件、需取得的授權或實機以及相依工作。對 Linux／macOS 原生整包、原生 Cowork／Codex、正式長片、外部服務實收、CUDA 範圍、效能暫置及既有品質負例先和遠端去重。依授權新增或連結可公開內容，`DEVNOTE.md` 僅保留摘要與 ID／待建立條目。無遠端授權時保留本機草稿與指派角色，追蹤狀態可查 `draft`。實際接受與關閉需由對應可重跑證據支撐。

**RK15 服務內部分責。** 先以常用呼叫的回應、錯誤、轉換順序、權限與有無副作用建立 characterization。設計、套件、執行及生命週期查詢逐片移入內部模組，由現有 `WorkflowService` facade 委派。以既有 Store 和 service 實作為主，僅在責任清楚時新增模組。既有 import、CLI／MCP tool、公開回應欄位和錯誤碼保持相容。每片可單獨回退，不依資料庫遷移才可執行。[現有公開 facade](../../../flow_base/src/flow_base/core/service.py)

**RK16 Adapter SDK。** 在現有共享契約內界定公開匯入位置、能力與版本描述、輸入／輸出、失敗型別、執行授權、綁定／資格步驟及 SemVer 相容承諾。Capability pack 保留既有 manifest 與安裝輪檔規則。第三方範例以隔離環境安裝且僅依公開入口完成資格、執行及錯誤轉譯。舊 Adapter 沿既有接點運作。新版公開契約採可協商版本，遇不支援版本回對應原因；棄用須先公布相容期和回退入口，舊讀者保留舊契約。

**RK17 演進案例集。** 重用既有 evolution proposal、compare、promote、rollback；加入具版本與摘要的案例集，含原始案例、保留案例、失敗邊界、期望輸出／容差、人工品質及原授權。從相同輸入／設定／模型版本比較舊版和候選，顯示逐案差異、保留樣本缺失、未知用量與品質判定。具範圍的真實核准和回退收據才可採用。必要案例未過或未跑時保留原版，允許補證後重查。舊案件可選擇新案例集重驗，保留原結果與比較指紋。[現有版本演進](../../../flow_base/docs/workflow-evolution.md)

### 專案目錄規劃

```text
.github/workflows/                CI 與發布驗收
flow_base/src/flow_base/          既有共用服務與本機資料權威
  core/                           service.py、lifecycle.py、queue.py
  observability/                  commands.py、recovery.py、診斷及共用報告
  adapters/                       mcp_stdio.py，CLI 由同層 cli.py 進入
  blueprints/                     workflow_design.py、installer.py 的既有交接責任
  evolution/                      候選比較、採用與回退
flow_base/components/workflow_contracts/  共用公開契約與版本政策
workflow_studio/src/workflow_studio/       設計、版次與治理收據
tools/                            release.py、verify_product_release.py、鎖定環境
tests/、tests/studio/、workflows/   底座、Studio 與參考工作流的既有測試
docs/specs/reliability-and-release/ 本次規格包
dist/<isolated-candidate>/         支援矩陣、候選與可重跑驗證證據
```

維持現有 Python 模組命名與公開 CLI／MCP 命名，`test_*.py` 依現有責任增測。新資料庫版本按現有 migration 編號遞增。測試使用合成小檔與隔離資料副本，留足以重跑的種子及指紋。私有來源、個人環境、完整測試素材和真實產物放在版本庫外。[維護命令](../../maintenance.md)

### 核心資料模型、狀態與生命週期

| 對象 | 身分與欄位 | 建立、讀取、更新、刪除與持久化 |
| --- | --- | --- |
| Handoff receipt v1 | `receipt_id`、`operation_key`、`input_sha256`、`work_id`、`stage`、`status`、`created_at`、`issuer`、`parent_receipt_ids[]`、`studio_revision_id`／`studio_revision_sha256`、`build_id`、`qualification_sha256`、`package_sha256`、`install_receipt_id`、`execution_id`／`run_id`／`delivery_id`（有證據才填） | 階段權威以 `(issuer, stage, operation_key)` 唯一。啟始、完成、被替代各追加收據，透過父引用追溯。讀用 scope 與 ID。收據正文不可變；保留沿原物件政策，引用中的收據不可獨立清除。 |
| Lifecycle event v1 | `source`、`source_event_id`、`kind`、`occurred_at`、`entity_refs`、`parent_refs`、`status`、`code`、`evidence_ref`、`observed_at` | 既有事件／收據的唯讀投影，唯一 `(source, source_event_id)`。查詢按識別及游標重建。觀看不產生新持久狀態；原來源更正以新事件呈現。 |
| Health check v1 | `name`、`status`、`code`、`message`、`next_action`、`scope_ref`、`observed_at`、`freshness`、`evidence_ref`、`retryable` | 每次查詢建記憶體快照。重新檢查產生新結果；來源暫不可用時保留以前可信證據的時間。關閉後可由原工作或 Run 重查。 |
| Compatibility report v1 | `package_sha256`、`target_fingerprint`、`checks[]`、`observed_at`、整體 `verdict` | 讀靜態宣告與授權範圍生成。包或環境改變須重新檢查。預檢不建立持久工作或安裝目錄。 |
| Evidence bundle v1 | `bundle_version`、`run_id`、`workflow_id`／`workflow_version`、`completeness`、`digests[]`、`approvals[]`、`receipt_refs[]`、`provenance[]`、`redactions[]`、`content_sha256` | 預覽後匯出原子完成，暫存失敗清理自身產物。使用者管理匯出副本；同一位置寫入需明示選擇，已完成副本可離線查驗。 |
| Acceptance corpus v1 | `corpus_id`、`revision`、`content_sha256`、`case_id`、`expected`、`tolerance`、`required`、`approval_refs` | 編輯草案、提交不可變版次、讀歷史。新版本透過獨立比較建立，退場依原演進與引用保留規則。 |

公開識別維持既有格式與命名。時間戳用 UTC，摘要用小寫十六進位 SHA-256，規範化 JSON 固定 UTF-8、鍵排序並包含契約版本。有關聯而缺少觀測時填 `unknown` 或 `null`，伴隨原因，不按檔名或鄰近時間補關聯。CLI、MCP 和圖形介面用同一服務模型轉譯。讀取來源發生寫入時，以每來源一致的短交易和高水位完成一次查詢；跨來源新舊程度以 `observed_at` 與 `freshness` 呈現。

狀態可視序列為設計草案 → 待確認 → 已確認 → 待／已驗證 → 已建置 → 待／已安裝 → 已排隊 → 執行 → 待品質確認／交付中 → 已交付，間含失敗、取消、中斷與復原待處理。每個已排隊或已完成狀態須具 Queue／Run 或交付來源。交付、成果品質和執行終態各保留原值，單一工作可有多個版次與 Run。讀取可按指定版次或 Run 收窄，回上層仍保留其他分支。崩潰後使用原 `work_id`、再檢查最後持久化的收據及授權。原流程刪除、保留與回退政策仍透過原入口操作。

### CLI／MCP 契約與介面映射

以下是新增契約，命令以既有 `python -m flow_base` 或產品進入方式執行。JSON 共同格式以 `report_version=1`、`observed_at`、`status`、`issues[]` 和各報告資料表達。各問題保留機器碼、受影響來源及 `retryable`。現有診斷及工具的 `checks`、status、錯誤 envelope 和退出碼維持相容。新增 MCP 查詢宣告為 read-only，寫入使用既有授權與確認。

| 操作／介面元件 | 建議 CLI、MCP 及主要請求 | 回傳與安全界線 |
| --- | --- | --- |
| 查看診斷、重新查看 | `doctor` 沿既有 CLI。新增 `get_workspace_health()` | `checks[]`、摘要、`observed_at`。部分失敗保留可用項。只有診斷和查看既有下一步。 |
| 查看原工作／進度 | `lifecycle --work-id ID` 或 `--execution-id ID`／`--run-id ID`。`get_lifecycle_timeline(selector, cursor?, limit?)` | `events[]`、`sources[]`、`next_cursor`、`completeness`。selector 三者恰一，分頁預設 25、上限 100，游標不相符回明確代碼。 |
| 查看分享包需求 | `preflight --package PATH`。`preview_workflow_compatibility(package_ref)` | `checks[]`、`verdict`、`package_sha256`。使用工作區或已精確授權檔案，資料只讀。 |
| 預覽／存出證據 | `evidence export --run-id ID [--format json|zip] [--output PATH]`。`export_run_evidence(run_id, format?, destination?, expected_preview_sha256?)` | 未指定目的地回 `preview` 和 `preview_sha256`。有目的地須明示匯出授權，CLI 使用 `--expected-preview-sha256`，MCP 以同欄位綁定，使用者實際授權另循既有機制。成功回內容摘要與本機目的地參照。 |
| 查驗證據 | `evidence verify PATH`。`verify_run_evidence(bundle_ref, artifact_refs?)` | 分列 `bundle_integrity`、`artifact_match`、`provenance_status`。唯讀，不自動補抓資料。 |

查詢範例 `get_lifecycle_timeline({"selector":{"work_id":"work_123"},"limit":25})` 呼叫的 `selector` 欄位僅指已存在的工作區工作。部分回應形狀為 `{"report_version":1,"status":"partial","events":[],"sources":[{"source":"studio","freshness":"unavailable","code":"DB_BUSY"}],"next_cursor":null}`。事件能被存取時以結果回傳相應原始參照。擴充格式新增欄位用 additive 方式，舊 MCP 客戶端忽略未用工具。既有的 `get_workflow_status`、`diagnose_run`、`workflow-design`、更新／回復、安裝和 Run 入口仍可獨立使用。

### 任務模型

| 優先度 | 使用者任務 | 完成標誌 |
| --- | --- | --- |
| 唯一主目標 | 判斷原工作目前需要自己採取哪個動作 | 首屏可看出工作身分、目前結果和最多一個主要動作 |
| 次目標 | 核對可交付成果，按需要再看卡點依據 | 可開已授權成果或展開具名收據 |
| 低頻 | 分享之前預檢套件或匯出執行證據 | 先看需求與內容，再選擇授權寫出 |
| 罕見 | 追查跨版故障、復原衝突與來源證明 | 可讀取診斷代碼、觀測時間及對應原工作 |

### 介面狀態模型

| 狀態／觸發 | 必顯 | 先收合 | 主動作 | 離開條件 |
| --- | --- | --- | --- | --- |
| 未選工作 | 選擇已授權的工作／執行 | 歷程、收據 | 查看此工作 | 已選定原工作 |
| 查詢中 | 工作身分、查詢進度 | 舊詳細資料 | 取消查看 | 資料就緒、使用者取消或逾時 |
| 排隊／執行或等待確認 | 當前階段、最近一筆進度、等待人／程序 | 歷史和內部 ID | 查看進度或開啟當版確認，僅顯示適用者 | 刷新或完成原授權確認 |
| 資料不足／卡住 | 原工作、真實原因、下一步 | 其他模組細節 | 重新查看或開啟復原指引，僅顯示適用者 | 取得新觀測或依原程序處理 |
| 有交付 | 交付狀態、品質標記、具名結果 | 指紋、診斷 | 查看成果 | 切換任務或選擇證據預覽 |
| 查包或證據預覽 | 選定項目、缺件或將包含的資料 | 工具完整版本、各摘要 | 有權限時儲存證據，或查看缺項 | 查驗、儲存完成或回到原工作 |

### 資訊分類及架構

| 項目 | 資訊角色 | 頻率／首屏 | 容器與收合 |
| --- | --- | --- | --- |
| 工作及主要動作 | `action-critical` | 每次／是 | 頂端一行，主要動作至多一個 |
| 階段及成果摘要 | `status-feedback` | 每次／是 | 狀態區一行，保留觀測時間 |
| 權限要求或待確認範圍 | `decision-supporting` | 指定步驟／依條件 | 動作前同一畫面的小段說明 |
| 卡點與回復措辭 | `exception-handling` | 失敗或中斷／該狀態首屏 | 狀態區內嵌一行，可展開依據 |
| 收據、指紋、各來源觀測 | `audit-history` | 低頻／否 | 詳細紀錄，按頁載入 |
| 版本規則與環境說明 | `reference` | 罕見／否 | 原指引連結或收合區 |

### 內容審核

`must-see-now` 為工作、當前階段、主動作。`next-step-only` 為同版確認或證據範圍。`error-only` 為卡點代碼與可執行下一步。`on-demand-reference` 為權威指引和各項版本證據。`keep-off-first-viewport` 為全部時間軸、長日誌及原始收據。直接給狀態文字及觀測時間，移除同義標題和重複敘述。匯出資訊含敏感欄位摘要時，提交前完整可見。

### 揭露策略、介面與元件

| 收合項 | `hidden_now_because` | `reveal_trigger` | `container` |
| --- | --- | --- | --- |
| 歷史與每項時序 | 主工作先顯示最新狀態 | 選查看詳細或要求下一頁 | 收合紀錄／對話回覆 |
| 卡點細節 | 只與例外狀態相關 | 超時、受阻或選查看原因 | 狀態旁行內提示，細節可收合 |
| 指紋與證明 | 在查驗或分享前才需要 | 選預檢、證據預覽或驗證結果 | 二級頁面或獨立文字回合 |
| 環境及權限規則 | 低頻且可能很長 | 選查看要求或進入安裝 | 既有操作指引 |

樣式沿用宿主的簡潔工具風格，支援淺底 `#F8FAFC`、深字 `#0F172A`、輔助文字 `#475569`、操作強調 `#1D4ED8`。文字與圖示同時表示狀態。首屏最多三個視覺群組，狀態摘要為視覺焦點。工作、預檢及證據預覽各自為獨立文字回合或可展開的小區段，保留鍵盤及非彩色終端操作。控制項有工作選擇、狀態列、主動作、詳細紀錄、下一頁及進入證據預覽。關掉介面後以原工作識別讀回狀態；「查看其他工作」只清除目前檢視。此切片沿用現有宿主與 CLI 的顯示能力。

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 286" role="img" aria-labelledby="screen-title">
  <title id="screen-title">查看原工作狀態與下一步</title>
  <rect width="680" height="286" rx="14" fill="#f8fafc"/><rect x="18" y="18" width="644" height="250" rx="12" fill="#fff" stroke="#cbd5e1"/>
  <g font-family="'Microsoft JhengHei', sans-serif" fill="#0f172a">
    <text x="42" y="59" font-size="20" font-weight="bold">課程字幕｜目前進度</text>
    <text x="42" y="107" font-size="23" font-weight="bold">等待本機執行程序</text>
    <text x="42" y="138" font-size="16" fill="#475569">工作已排隊。上次檢查時尚未看到執行程序。</text>
    <rect x="42" y="161" width="130" height="42" rx="8" fill="#1d4ed8"/>
    <text x="107" y="188" font-size="16" fill="#fff" text-anchor="middle">查看啟動方式</text>
    <text x="42" y="240" font-size="15" fill="#475569">▸ 詳細紀錄</text>
  </g>
</svg>
```

### 錯誤、觀測與背景工作

| 情境 | 代碼與呈現 | 回復及證據 |
| --- | --- | --- |
| Worker 缺席或排隊太久 | `WORKER_OFFLINE`／`QUEUE_STALE`。狀態保留排隊及觀測時間 | 查現有 Worker 租約和最舊提交。只有佇列有工作且無有效 Worker 證據時報等待，未能讀取則標未知。引導從既有啟動入口接續。 |
| DB 鎖定、版本不同或 WAL 不可見 | `DB_BUSY`、`SCHEMA_MISMATCH`、`WAL_FRESHNESS_UNKNOWN` | 保留其他檢查，提示重查、授權套用備份／升級或開對應回復版本。查詢逾時不跳回活動資料的 immutable 模式。 |
| 交付、更新或外部副作用未結算 | `DELIVERY_PENDING`、`UPDATE_RECOVERY_PENDING`、`RECOVERY_DEFERRED` | 顯示最近可信收據、缺項及原操作，保留 pending 與原因，不盲目重送。 |
| 版本、發行資產或簽發者不符 | `PACKAGE_MISMATCH`、`PROVENANCE_MISMATCH`、`PROVENANCE_UNAVAILABLE` | 保留驗證結果和預期摘要，停止適用的寫入／放行，使用已驗的產品版本或另取得證明。 |
| 重送範圍改變／游標不合 | `HANDOFF_CONFLICT`、`CURSOR_MISMATCH` | 比對原指紋或從相同識別重開，維持原文件、索引與收據。 |
| 套件未宣告、部分證據或路徑風險 | `COMPATIBILITY_UNKNOWN`、`EVIDENCE_PARTIAL`、`PATH_NOT_AUTHORIZED`、`PACKAGE_INVALID` | 留明確缺項及檢視入口。控制過大、損毀、重複名稱、越界路徑、可疑連結或資料改變，禁止安裝或匯出至未授權位置。 |

查詢有界及可取消。一般本機查詢預設 2 秒總時間預算，初始 SQLite busy timeout 不超過 250 ms，重試限於執行預算內。較重的完整性檢查由既有明確入口按需執行。並行讀取不得阻塞 Worker 續租或取得寫鎖。預檢只掃指定包中所需的有界 metadata，路徑正規化後重核授權。證據匯出使用同檔案系統的 staging 及原子提交，取消前後可區分未寫出或已完成，清理自身暫存。Worker 的通知、輪詢、取消及重試維持原工作與佇列契約。宿主生成的使用者可見文字以 Streaming 呈現，結案與斷線以原持久證據和實際答覆判斷。此切片使用既有附件選取及預覽。新證據／套件預覽先顯示檔案摘要及限制，既有圖像保持等比縮放。

只記本機操作需要的查詢類型、遮罩後相關識別、每來源狀態、耗時、佇列年齡、錯誤碼及收據參照。UI 事件採 `health_viewed`、`lifecycle_page_viewed`、`preflight_viewed`、`evidence_previewed`、`evidence_exported`。可用現行診斷與測試走查觀察，既有清除與保留策略附著在來源資料。一般查詢可查資料新鮮度但無須寫入使用紀錄。診斷和證據輸出不得包含本機私人路徑、密鑰值或原始模型輸入，例外需使用者選定與授權。

### G3M、可測條件與相容回復

目標為降低發行判斷歧義，以及讓卡住的工作能從同身分找出下一步。行為成果以三個實體場景核對：乾淨安裝者能取得正確版本，執行者能查出排隊或復原原因，成果接收者能離線看見證據是否齊備。技術門檻為下表逐項通過，所有既有工作身分及核准可查，查詢和候選生成的副作用符合原有授權。分為正確性、相容性、品質和適用的採用放行。開發計畫記錄各階段命令、收據與回復點。擴充項以附件內的 RK12–RK17 各自驗收。未能取得官方遠端規則或真實環境的檢查標 `NOT_RUN`／`BLOCKED`，本機證據照錄。

| 驗收 | Given／When | Then |
| --- | --- | --- |
| RK01 | 比對 0.4.6 候選，逐一替換測試用 README／package 版本、ZIP 名、manifest 摘要 | 正確資料通過；每項不一致使驗證失敗且指出來源；0.4.5 升級資料可讀。 |
| RK02 | 固定 Ruff 和檔案範圍，加入一筆無害測試違規，再於乾淨版本走 CI | 全庫及 Studio 加嚴檢查均 0；違規非零；遠端合併規則證據指向該固定檢查。 |
| RK03 | Windows／WSL 對同負載做各組 40 對；帶一組逾時及一組超門檻樣本 | 可重算 p50／p95 與逐對差異；保留失敗分母；受阻組擋預設採用，原 A12 活動不變更。 |
| RK04 | 含初次工作區、Worker 離線、排隊老化、DB 鎖定、schema 及包錯配 | 每例固定代碼、下一步及觀測時間，CLI／MCP 語意一致，工作區檔案／DB 不因診斷建立或改寫。 |
| RK05 | Writer 未 checkpoint、讀權限不足、旁檔缺失／競態、活庫及靜態快照 | 活庫符合安全條件時讀到正式 flow／run；無法讀到時有受限標記。比較目錄檔案及 DB／旁檔摘要，既有資料未改寫。 |
| RK06 | 同工作歷經設計至產物，含多版／多 Run、交付待復原和來源暫缺 | 可按原三種選擇查詢分支；分頁與重啟可驗；未知來源可見，既有 ID、狀態與授權維持。 |
| RK07 | 相同鍵相同／異摘要重送，舊工作缺證據 | 同摘要得到原收據；異摘要回衝突；舊資料顯示可證與缺項。備份還原後同工作可讀。 |
| RK08 | 每個已識別 durable write 前／後終止後復啟，二次並行重送 | 安裝、入列、交付各僅一次；不明外部結果待核無重送；故障證據與最終狀態可對帳。 |
| RK09 | 重解所有交付鎖與檢查正常並行、超時、崩潰後再取鎖 | wheel、依賴 pin 及鎖一致；相關安全通報結案；Windows／WSL 回歸和原生 macOS smoke 通過。 |
| RK10 | 正確與錯誤 ZIP、未知／錯 signer、錯 commit、缺證明、舊包 | 正式每一公開 ZIP 可核驗 digest、repository、workflow、commit；測試負例不被認可；既有 SHA 與舊包歷史可查。 |
| RK11 | 支援、缺項、未知、惡意樣式壓縮檔，以及舊／新元資料；監測檔案、網路、程序 | 只產出靜態檢查清單；零工作流執行、外送和工作區變更；安裝重新比對摘要與授權。 |
| RK12 | 成功 Run 有／無可信證明、舊紀錄、取消、改檔及缺外部成果 | 可預覽、可離線驗證；改檔失敗、缺件標有原因；內容通過最小化檢查與資料選擇。 |
| RK13 | 三個原生 OS × Python 3.11／3.12／3.13；另三平台以 3.12 實裝 ZIP | 九格 wheel 核心和三平台完整產品均有收據；不把不同支援層的條件互相代替。 |
| RK14 | 依各平台／真實宿主／外部收據／暫置負例核對 backlog | 每項有 ID 或本機草稿、負責角色、證據及明確關閉條件；GitHub 寫入僅在取得授權時。 |
| RK15 | 以 CLI／MCP／Service 行為基準按領域對照拆分 | 公開行為、錯誤、讀寫順序與資料識別一致。每片可獨立回退。 |
| RK16 | 安裝舊 Adapter 與公開契約的外部範例，另跑超出相容版本案例 | 舊包與範例行為有收據；範例對私有模組零依賴；不相容版本有行動提示。 |
| RK17 | 以同一案例集比較舊／新，插入一個未過品質的保留案例 | 顯示逐案差異；既有採用門檻、人工核准與回退收據可核；不足門檻保留舊版。 |

```gherkin
Scenario: 相同安裝請求在檔案已落地後重啟
  Given 原工作已定稿且確認安裝，同版套件的安裝意圖已保存
  And 程序在檔案落地後、完成收據寫入前終止
  When 宿主以相同操作鍵及內容摘要接續原工作
  Then 以原套件摘要核對落地檔案並補齊同一安裝收據
  And 查詢只看到一筆安裝結果且未重做檔案副作用

Scenario: 讀取既有 Run 時 WAL 來源不明
  Given 工作原本有正式 Run 識別且 WAL 旁檔目前無法安全讀取
  When 使用者查看進度
  Then 保留已查得的原識別及最後觀測時間
  And 報告來源可見性受限與重新查看方式
```

資料庫變更先在已核對的兩庫及檔案副本試升級、備份、完整性檢查和隔離還原。向前版本能讀舊工作；舊版遇新格式須拒絕或從支援的已驗備份建立另一工作區。發行與服務變更依功能切片回退候選；已寫入新版格式時用原備份與還原路徑。若已對外側發生動作，回退只作用於可回退的本機登錄與版本指標，處理外部結果須查原收據。必要測試包括權限拒絕、路徑異動、ZIP 大小上限、雜湊不符、同鍵衝突、多來源不同步、舊工作無收據、取消中斷和用量未知。可見功能上下游一致性、既有來源預覽與等比縮放，以及實際宿主同版確認納入整合檢查。
