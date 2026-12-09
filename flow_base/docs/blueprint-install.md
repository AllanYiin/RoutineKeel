# 建置、驗證與安裝工作流版本

底座依使用者已確認的工作流版本建置 `workflow.zip`，在臨時工作區驗證套件。Studio 首次安裝可先提交含待補強能力的版本，之後沿同案補齊綁定及驗收。明確選擇先合成試做時沿該策略處理。安裝前核對同一份候選包和對應收據。

## 匯入前的唯讀預檢

使用 `flow_base --workspace . workflow-preflight --archive shares/workflow.zip`，或呼叫 MCP 的 `workflow_preflight` 並傳入工作區內的 `archive`。報告列出套件指紋、已觀測的本機條件，以及每項的 `supported`、`blocked` 或 `unknown`。網路目的地與寫入路徑會標記需確認。憑證只回報宣告的名稱是否存在，未宣告的舊包欄位顯示 `unknown`。

套件可在工作流目錄的 `flow.json` 或 `blueprint.json` 旁提供 `workflow.preflight.json`。內容包含 `os`、`architecture`、`python` 的 `minimum` 和 `below`，以及 `tools` 的 Python 套件名稱 `distribution` 或宿主清冊名稱 `host_tool`，兩者都可指定 `version`。`models` 可提供 `name` 和工作區相對 `file`，`paths` 提供 `access` 和工作區相對 `path`，`network` 提供主機名稱及選用連接埠，`credentials` 提供環境變數名稱。空清單表示該類無需求。Python 以目前 Runtime 的解譯器作觀測。宿主工具與模型只引用現有有效清冊，模型也可核對已指定的本機檔案。

CLI 的 `install-workflow` 可帶上 `--preflight-sha256`，MCP 的 `install_workflow` 可帶上 `preflight_sha256`，將匯入綁到這次預檢。收據列出 UTC Unix 秒的 `expires_at_epoch_seconds`，每個有效時段最長 15 分鐘。套件、本機觀測或有效時段變更時，需重跑預檢。正式安裝仍會依原流程核對權限、候選包指紋及資格。

## 沿工作流接續

n8n JSON 從本機工作台或 `workflow-design preview_import_source` 先做遮蔽校閱。`apply_import_source` 把原校閱連到可編輯的 `work_id`。受支援的單筆流程經 `prepare_imported_source` 產生初稿後，依同一工作完成初稿確認、定稿、候選驗收與安裝。來源受阻時，沿原草案修訂缺口。

先用 `workflow_design host_contract` 取得內建交付指引，再用 `skill_section` 讀取 `delivery`。既有工作使用原 `work_id` 查 `status`。收到舊版工作流來源 ZIP 時，使用 `import_workflow` 建立工作，展示 `preview_import_bindings`，再以 `confirm_import_bindings` 保存實際確認。接收定稿工作流分享包時使用 `import_share`。

```powershell
flow_base --workspace . workflow-design import_workflow --payload request.json
flow_base --workspace . workflow-design status --work-id <工作識別碼>
```

`request.json` 範例為 `{"archive":"shares/older-workflow.zip","request_id":"import-from-chat-01","intent":"install"}`。使用工作區內的來源路徑，保存回傳的工作識別碼。以下底座狀態在 `finalization` 中顯示，既有補強工作也可以原識別碼直接查詢。

| 目前狀態 | 宿主接續動作 |
| --- | --- |
| `preparing`、`qualifying`、`trial_queued`、`trialing`、`installing` | 用 `status` 查證實際進度。`trial_progress.progress_available=false` 時，仍可讀取持久化狀態和 `worker_alive`。試做程序中斷時，帶上當前修訂與新請求 ID 呼叫 `advance`。 |
| `needs_source` | 以同一工作接收可讀附件。 |
| `needs_input` | 先讀 `binding_plan`，準備本機方案、模型接線及案例。等使用者選方案或授權時，保存在同一工作。 |
| `needs_update` | 依 `update.action` 接續既有演進提案。提交獨立比較案例，展示比較結果並取得具體核准後再 `activate_update`。 |
| `verified`、`installed` | 回報已驗證候選或安裝位置、版本與逐案例證據。 |

提交補件用 `resolve`，附上當前工作版次 `expected_revision`、補強版次 `finalization_revision`、請求識別碼及目前缺口的證據。遺失工作識別碼時可從 `find` 查工作流，再以 `status` 或 `history` 核對進度。各次寫入以同一請求識別碼安全重送。

- 工具待辦會提供候選、權限與資格收據。底座可以自動驗證純本機候選。需要使用者選擇或拒絕時用 `select_adapter` 或 `decline_adapter` 提交實際答覆。宿主資格驗證仍依具體範圍另取得授權，並透過受信清冊提交實際證據。清冊更新後用 `recheck` 接續。
- 選定仍缺實作的方案後，`adapter_development` 會列出節點、已選工具、資料埠語意、權限、版本、執行介面及補強範圍。宿主依此重用或編寫實作，準備獨立預期及案例。本機套件就緒後，用同一 `work_id` 提交 `complete_local_adapter`、`node`、`scope_hash`、`adapter`，以及尚未隨工作流來源提供的 `cases`。底座重新核對已安裝入口，執行資格測試並保存結果。仍缺其他工具時，已通過的項目可沿用。
- 可用 `complete_case` 補上缺少的輸入與獨立預期輸出。案例對應原工作流來源的驗收意圖。若工作流來源在 `quality_contract.case_recipes` 提供同一案例序號的明確斷言，底座可自動產生案例。斷言支援具名輸入的 `identity`、`uppercase`，以及明列的 `value`。已確認案例或業務規則要改時，先由 Studio 匯出帶來源關聯的新修訂，再用 `preview_revision` 與 `adopt_revision` 核對並採用。
- 用 `attach_fixture` 複製工作區內的素材，回傳名稱、大小、內容指紋及可供案例引用的位置。正式執行和驗收試做的本機素材單檔上限均為 5 GiB。若要補進案例指定的位置，一併提供缺口、範圍指紋與 `requested_path`。已存在的同名不同內容會保留，並提示核對原素材。
- 隔離試做失敗會保留案例、檢查階段和錯誤證據。修正輸入、綁定或已確認案例後，底座重驗再接續。必要驗證、實際候選試做及安裝前重驗均須符合正式安裝條件。

### 初檢後準備方案

`binding_plan.automatic_work` 是底座與宿主要接續的接線與驗證。先讀節點的資料契約、技能來源和實際環境。技能包含程式時查原檔、版本與依賴。技能只提供規則時，依需求產生本機程式或宿主模型指令，補入資料映射及獨立測例。模型步驟沿用固定的執行位置、授權、成本與行為資格契約。波形、時間碼或格式等機械證據由適合的本機元件產生。

`binding_plan.optional_review` 列出已宣告為選用且尚未選定方案的能力。底座優先推進必要步驟，選用節點須先選定方案才開始準備或資格驗證。安裝版若仍包含該節點，就須完成它的綁定。要省略時，先使用保留交付及品質契約的修訂版或已核准的替代版。

正式工作流可在 `quality_contract.production_provenance.providers` 為每個供應商節點固定 `tool`、`tool_version`、`source_id` 和 `provider_tool`。後兩個欄位成對使用，將本機 alias 綁定到受信清冊中的實際來源與工具。候選即使有同名 alias、相同版本及相同輸出格式，底座仍會在資格、建置、領取派送與成果查驗核對供應商身份。缺口沿原工作補齊，避免以瀏覽器語音、音量嘴型或靜態圖運鏡代替正式能力。

本機準備與資格驗證會保存子工作的認領和結果。獨立的依賴準備與資格案例可併行，等待工具或授權時，其他就緒分支可繼續。CLI 與 MCP 可用原 `work_id` 查 `binding_progress`，或依最新修訂推進同一工作。若本機資源有限，啟動底座前可將 `ROUTINEKEEL_BINDING_SLOTS` 設為 1 至 4，預設 4，設為 1 時以單槽處理本機子工作。

### 批次能力綁定

在啟動底座的同一環境設 `ROUTINEKEEL_BINDING_BATCH_ENABLED=1`，可選用批次補綁。仍從 `workflow_design plan_tools` 查看當版工具準備情況，依原 `work_id` 推進。底座在同輪共用本機清冊及宿主觀測；同一來源的多頁清冊維持一輪盤點。符合相同配方的準備只執行一次，逐節點的權限、資格與核准仍各自保存。

`binding_plan.summary` 顯示就緒、待確認、可接續與待補數量。當版多個選擇使用既有 `select_bindings` 一次提交，各項包括自己的 `gap_id`、`scope_hash`、`option_id`。若其中一個來源需要查證或核准，其他已就緒的操作仍可繼續。未知外部結果由原待辦查回執。

`ROUTINEKEEL_BINDING_SLOTS` 以 1 至 4 限制同時數，預設 4。同一共用資源的操作遵守原排他規則。切換 `ROUTINEKEEL_BINDING_BATCH_DISABLED=1` 可讓新請求使用循序路徑並覆蓋啟用設定。在途工作依原租約與回執完成或對帳；已安裝版本沿既有更新回復入口。

詳見 [批次能力綁定規格](../../docs/specs/batched-capability-binding/technical.md)。

### 首次安裝診斷

從目標工作區的啟動器進入 Studio 或底座。Studio 的設計環境可獨立維護，預檢、匯出重驗與實際執行則使用同一工作區的底座 Runtime。比對 `binding_environment` 的工作區、Python 路徑及 `runtime_id` 後，再判斷缺件。

| 診斷 | 處理方式 |
| --- | --- |
| `RUNTIME_MISMATCH` | 從正確工作區的啟動器重開，以原 `work_id` 重驗。 |
| `STAGING_PATH_UNUSABLE` | 保留 uv 的原始錯誤與暫存位置。底座會嘗試較短的位置；兩處都失敗時，先修復可寫位置再續做。 |
| `DEPENDENCY_NOT_INSTALLED`、`ENV_MISSING`、`OFFLINE_WHEEL_MISSING` | 盤點原鎖定環境與本機快取，再依缺口選用相容工具或準備缺件。核對版本、來源及 SHA-256。 |
| `PREPARATION_DOWNLOAD_APPROVAL_REQUIRED` | 向使用者說明下載項目、來源及位置。取得同意後由宿主下載、驗證並接續原工作。 |

遇到外部結果不明時，依原識別碼查回執。字幕偵測到可用 CUDA 時，先展示裝置選擇並取得確認。模型與依賴應優先重用已配置及已校驗的本機資源。

Studio 將完整技能 ZIP 隨工作流來源的 `skills/<id>/` 保存。新建置的可執行包在工作流目錄的 `skills/<id>.skill` 保留這份技能封存，供 Documa 按本版步驟載入。宿主用 `install_workflow` 的 `member="skills/<id>/scripts/<name>.py"` 讀取具名程式，並核對技能版本和內容。舊工作流來源可在既有技能目錄補入完整 ZIP 或展開的資料夾，底座匯入時比對已確認檔案、記錄補入成員雜湊，並以新 ZIP 指紋建立草稿。匯入回覆的 `findings` 可查尚缺的引用檔。

`binding_plan.tool_selection` 提供可展示的選項，已有本機 Adapter 或可檢出的元件優先。每項列出範圍指紋、建議、所需準備及來源。已觀測的 Adapter 可以直接進入適用的資格程序。找到執行檔或 Python 套件時，宿主接好實際介面、核對相容版本和行為。若缺元件，先查現有配置及受信配方，再列出隔離安裝或可重用的等效方案。本機工作流參考方案可放在受管狀態下的 `workflow_guides/<workflow_id>.json`，並用能力 ID 索引。方案本身只描述準備步驟與來源。

選項列出 `missing_dependencies` 時，宿主查官方取得或安裝方式，展示相容版本、下載來源、目的位置及驗證／回復方式。經使用者同意後，宿主依受信配方或官方安裝方式準備元件，保存實測結果並用原工作識別碼重驗。依賴未準備期間，其他可驗證步驟繼續。

### 六種綁定的驗證與執行

| 綁定 | 資格與執行依據 |
| --- | --- |
| Code-as-a-tool | 核對已安裝的 Python Adapter、具名輸入輸出和實作指紋，由底座執行資格案例。 |
| Skill | 版本化保存完整技能，鎖定具名腳本與欄位對映，或把純規則帶入已授權的宿主派送。兩條路都要驗證輸出。 |
| MCP Tool | 宿主從實際 MCP 連線觀測工具及契約，以同一操作 ID 派送並回填具名結果。 |
| ToolCalling Tool | 模型提出工具與參數，宿主只執行已鎖定的工具。先核對效果及額度，再依原呼叫 ID 回填與續跑。 |
| CLI Tool | 使用已校驗的本機執行檔與參數陣列，鎖定執行及輸出解析契約，驗證特殊字元與逾時。 |
| 宿主 LLM 執行 | 鎖定本機模型版本、裝置及此次輸出範圍。以 `host-dispatch` 執行，保存串流、用量與輸出驗證。 |

三種補件路徑都沿原 `work_id`。可以重用相容方案、依核准來源取得缺件，或用具名對映與受限 WebAssembly 建置 Adapter。補強完成後重跑資格與候選驗收，再安裝或換綁。

`binding_plan.research_required` 交給宿主查現有工作區、技能與一手資料，搜尋時使用公開工具名與契約需求。以 `submit` 的 `propose_bindings` 批次保存 `proposals`。每筆帶 `gap_id`、`scope_hash` 和 `options`。選項提供 `title`、`approach`、`plan` 及適用的 `sources`、`executables`、`distributions` 或 `skills`。宿主提出備選後才把實際取捨交給使用者。

展示整批選項和預設後，將使用者的勾選或文字答覆交給 `submit` 的 `select_bindings`。每筆 `selections` 提供 `gap_id`、`scope_hash` 和 `option_id`，請求另有 `user_text`、`expected_revision` 和 `request_id`。已觀測的 Adapter 會按原流程資格驗證。選中研究方案時，`selection.next_action` 指明宿主還要準備的項目。完成工具或配方接線後對同一 `work_id` 執行 `recheck`。

先用 `case_review` 在對話逐項顯示文字案例、預期與狀態，新流程預選 `case_review.default_strategy` 的 `observe_runtime`。把使用者實際選擇經 `submit` 的 `choose_case_strategy` 送回，帶入 `case_review.scope_hash`、`user_text`、`expected_revision`、`request_id` 及下列 `mode`。

- `synthetic_trial`。宿主先產生合成素材、具名輸入及獨立預期值。以 `propose_cases` 提交 `proposals`，每筆附 `gap_id`、`scope_hash` 與 `case`。展示實際案例後，用 `confirm_cases` 提交實際回覆及當版案例範圍，再由底座試做。原驗收覆蓋與實測結果須通過才安裝。
- `observe_runtime`。一般 Studio 首次安裝的預設。底座完成 IR、wheel RECORD、隔離載入及執行擋點檢查後，可先安裝含待補強能力的版本，收據保留 `basic_verification` 和 `readiness`。同版能力以有界 `foreach` 在背景準備與驗證。待補強或待驗證的版本無法正式派送。資格通過後保存獨立啟用收據，沿用原安裝回執及套件。`case_acceptance.status="pending_real_runs"` 表示案例待觀察，正式執行通過品質驗收且成功交付後補證。

新案送交時，`finalization_attempt` 保存受理回執、起算與 600 秒期限。用 `status` 核對 `finalization.installation` 及 `design_stage`。`installed_awaiting_binding` 和 `installed_awaiting_verification` 均表示有安裝回執，`ready_to_run` 表示可正式執行。若已送交的舊案已選 `observe_runtime` 且等待能力補強，使用 `advance` 沿同案採用待補強安裝路徑，保留舊核准時間和相符的個別驗證證據。逾期的原案完成後仍記錄逾期及實際安裝時間。

如果尚未安裝的原工作已用 `build` 送交，之後使用者明確要求安裝，沿原 `work_id` 執行 `preview_install`。看到 `mode="first_install_intent"` 時，用同一個 `install` 操作提交預覽範圍、實際回覆與目前版次。底座保存原送交及安裝意圖回執，將正在補強的原工作改走首次安裝。未複驗的文字案例可在 `observe_runtime` 留待正式執行，已失敗的必要試做仍須修復。中斷時使用同一請求重送，或依 `next_action=advance` 接續。

Graph 可在 `provenance.resource_requirements` 宣告容量需求。每筆含 `node`、`resource`（`memory` 或 `disk`）和 `minimum_bytes`。磁碟另附工作區相對 `path`。同時使用資源的條件可指定 `parallel_group`。只對需要的容量做共用盤點，個別門檻及合計門檻各保留判定，實際啟動前重查相關條件。

受信宿主工具可宣告 `payment_required` 與 `pricing`。費率觀測含 `currency`、`unit`、`plan`、`unit_amount_microunits`、`source`、`observed_at` 及 `expires_at`。用 `maximum_charge_microunits` 宣告同一幣別或點數的費用上限。USD 可沿用 `resources.cost_micro_usd`。核准範圍綁定費率證據與實際輸入，派送前重驗有效性，成果回執以 `billing_microunits` 或既有 USD 用量對帳。費率未知或過期時，先在本次工作顯示補查需求。

開發回滾與版本證據見原始碼儲存庫的 `docs/specs/blueprint-completion.md`。遷移到 v7 前底座會建立有指紋的舊資料備份。需要回到只支援 v6 的底座時，先保留現有 v7 資料，再於獨立位置還原並驗證備份。既有工作流升級後的回復走原更新收據。

RK-NEXT 開發版的底座及 Studio 隨附同一份 `routinekeel-contracts` 驗證器。試做成功的收據記錄 `validation.status=PASS` 與 `policy_version`。若缺少驗證器則記錄 `NOT_RUN`，契約或 wheel RECORD 檢查失敗則記錄 `FAIL`，草稿保留。安裝前會從候選 ZIP 重驗 IR、工具簽名與 wheel。舊草稿可以重新試做取得新版收據；已安裝的流程繼續使用原本的 Runtime 入口。

`workflow_design` 的 `plan_tools` 或 `preview_import_bindings` 會回傳各節點需要的能力、版本、埠、權限、指紋及缺口。底座可直接辨識內建操作，以及已安裝套件宣告的離線、本機、零成本 Adapter。本機套件在 `routinekeel.portable_adapters` 登錄具名函式，並隨函式模組交付同名 `.adapters.json`，以入口名稱對應完整 `ImplementationAdapter`。一般函式接收 `inputs`、`parameters`。需要讀寫內容定址素材時，可另外宣告 keyword-only `assets`，以 `resolve` 取回檔案、`store` 保存輸出，依契約回傳 `asset:` 引用。套件入口、版本、檔案與資格會在 Runtime 重驗。

宿主可用 `ROUTINEKEEL_HOST_SOURCES` 指向工作區外已配置的 MCP 來源檔。來源檔的 `version` 為 `1`，`sources` 以宿主來源 ID 索引，每筆包含工具 `grants` 及選用的名稱對應 `routes`。既有 stdio 來源沿用絕對 `command` 與選用 `args`。遠端來源使用 `transport: "streamable_http"`、`url`（HTTPS）、選用 `account_ref`（宿主帳號別名）及 `headers_from_env`（HTTP 標頭對應至啟動器提供的環境變數名稱）。憑證值由宿主注入，來源檔只保存參照。更換帳號時一併更新帳號別名並重驗。

底座用 `tools/list` 取得工具描述，在宿主目錄快取並於有效期滿時更新。同次來源觀測個別回報 `current`、`unauthorized` 或 `unavailable`。來源未設定與有設定但不可用在 `capability_observation.reason_code` 有各自的原因，舊 `status` 欄位仍可讀。嵌入宿主也可將已連接的 client 交給 `flow_base.adapters.host_inventory.observe_tools`，用 `ROUTINEKEEL_HOST_CATALOG` 提供觀測。聊天中的連線或清冊觀測需配合可派送的宿主入口，方可用於正式執行。

已配置的非計費 MCP 工具可用 `host-dispatch <session_id> <task_id>` 從宿主終端派送。先使用工作回傳的核准入口處理需真人核准的待辦。派送器會重新核對伺服器、工具名稱與契約，領取一次並執行 `tools/call`。宿主可在 `grants` 提供 `output_mapping`，把具名流程輸出對應到 MCP `structuredContent` 的欄位。服務未公布輸出 schema 時，宿主須提供 `result_schema`。同一待辦再次執行時查回執，連線中斷且沒有回執時會保留 `RECONCILE_REQUIRED`。

具實際費用證據的已核准 MCP 待辦，也可用同一 `host-dispatch`。受管 `grants` 的 `billing_result` 需將 `receipt_id`、`billing_microunits`、`currency` 映射到經驗證的 `structuredContent` 欄位。單位與核准價格一致，估值及帳戶總額不適用。提供非同步任務的來源可另外設定 `async_result`，含 `job_id`、`status_tool`、`status_argument`、`status_field`、`succeeded`、`failed`。狀態工具必須由同一來源授權且為非計費唯讀。底座收到供應商任務識別就保存，後續對同一待辦呼叫 `host-dispatch` 僅查該任務。若尚無提供商任務識別或實際用量，保留待查及原領取，避免重送生成。

供應商的結果為巢狀物件時，`output_mapping`、`billing_result` 及 `async_result` 的 `job_id`、`status_field` 可用欄位陣列，例如 `["data", "items", 0, "url"]`。若服務以單一 JSON 文字區塊承載結果，可在受管工具宣告 `result_format: "json_text"` 並提供 `result_schema`。兩種回傳都要先通過輸出契約。`file` 輸出若返回 HTTPS 下載網址，僅可在 `asset_downloads` 的具名埠設定 `hosts` 與 `max_bytes` 後匯入本機素材庫。底座只連同意的網域、限制媒體格式與大小、拒絕轉址，回執保存內容指紋。原非同步任務的已核准素材若暫時取不到，沿原任務查詢及重取。

若工具由 Codex 宿主直接持有，擁有原工作連線的整合端可建立 `CodexHostTools`，把原生工具呼叫及原任務唯讀查詢作為回呼，並與 `CodexUserTurns` 一起注入 `create_server` 或 `cli.main`。宿主把實際觀測且可呼叫的工具放入工作區外的清冊，使用 `host_transport: "codex"` 及相符的 `source_id`、`provider_tool`。底座以 `dispatch_codex_task` 認領並派送具名待辦，輸入只接受原執行、待辦與範圍識別。宿主用現有連線完成原生呼叫並回填 `CodexToolObservation`，已提交的非同步任務沿原識別查詢。一般終端看到 `CODEX_HOST_CONNECTION_REQUIRED` 時，從擁有該工作及工具連線的 Codex 宿主續做。

同一執行中有多項已知實際輸入的外部待辦時，先用 `workflow-task <session_id> preview_authorizations` 或 MCP `workflow_task` 讀取本批工具、資料、目的地及各來源點數上限。用 `authorize_batch` 提交原 `revision`、`scope_hash`、`request_id` 與 `user_text`。底座一次驗證並保存這批實際核准，各待辦獨立領取與對帳。這批涵蓋預覽時已有完整範圍的待辦。稍後出現具不同輸入指紋或範圍的待辦時，沿原工作顯示受影響的項目。

本機 Ollama 模型也可使用 `host-dispatch <session_id> <task_id> --stream`。宿主清冊的工具紀錄須提供 `model_profile`（`provider: ollama`、loopback `endpoint`、具名 `model`、已安裝 `digest`、`device`、`max_output_tokens` 及選用的 `instructions`），以及對應具名輸出的 `result_schema`。成本宣告為零，模型呼叫額度至少一次。派送鎖定模型、裝置、輸出契約及資料；GPU 在已核准的待辦領取後才會啟動。`--stream` 將逐次 delta 寫到 stderr，stdout 回傳最終 JSON。完整串流、輸出驗證及實測 token 用量會一起寫入宿主回執。

`model_profile.tool_mode` 可以提供 `tools`（模型工具別名到同一工作流內已綁定節點的對應）、`max_rounds` 和 `max_tool_calls`。例如 `{"tools":{"uppercase":"local_upper"},"max_rounds":2,"max_tool_calls":1}` 表示最多兩次模型請求及一次工具請求。模型額度須涵蓋工具結果回填後的請求。節點可引用無副作用的本機內建工具、已有資格收據的本機 Adapter，或由宿主設定、無網路及額外權限的 MCP stdio 工具。模型的工具提議在串流結束後才整批核對，通過後先保存扣抵紀錄，再依核定清單執行並按原 ID 回填。宿主目錄的 `*.tool-rounds.json` 與模型回執使用相同的外層操作 ID。MCP 子呼叫另有獨立操作 ID，缺少回執時保留在原工作中待查。

Graph v2 可在 Studio 預覽階段先查能力及案例。匯入後，工作流預覽的 `gaps` 列出能力缺口，`build_gaps` 列出案例格式及建置支援缺口。兩者都空時 `build_status` 為 `ready`，候選包仍需實際試做。

Graph 2.3 的一般或巢狀節點可用 `capability_requirement` 宣告相容版本、資料語意、可替換條件與限制。Pattern 及此類一般節點使用共用解析、資格與環境鎖。工作流補強會保存觀測識別、淘汰候選和判定欄位。宿主更新受信清冊後，在同一工作用 `resolve` 接續重驗。未宣告需求的既有節點沿用原指定工具及版本。

宿主觀測多個連線時，可用 `observe_tools` 的 `source_id` 識別連線，為同名工具給 `routes` 派送名稱，再以 `merge_tool_observations` 合併。連線識別、派送名稱與實際工具名稱隨觀測保存。派送回覆提供 `source_id` 和 `provider_tool` 供宿主呼叫對應的連線。每個連線的授權仍由宿主提供。

可替換需求若備有完整的輸入與輸出語意，且當前清冊沒有相符的單一工具，底座會搜尋並編譯多工具方案。`toolchain_planning` 記錄步驟、資料邊、合計費用、編譯圖指紋與搜尋進度。出現 `search_limit_reached` 時，對同一補強工作執行 `advance` 可繼續展開；`recheck` 會先核對觀測是否變動。

宿主可經 `submit` 的 `propose_toolchain` 提供 `proposal.steps` 與 `proposal.outputs`。每個步驟宣告 `id`、清冊中的 `tool` 與具名 `inputs`，資料引用沿用 `input://` 和 `artifact://`。請求帶上目前的 `gap_id`、`scope_hash`、`expected_revision` 與 `request_id`。底座依現行清冊重建步驟，驗證資料語意、權限和整鏈成本，給出受控的候選識別。已有多個候選或需要宿主行為證據時，用 `select_adapter` 提交適用的選擇。

合格的工具鏈會在環境鎖與候選中保存同一份編譯圖。純本機工具鏈以獨立程序比對已確認案例。宿主工具鏈須從受信清冊提供與目前資格範圍相符的 `portable_qualification`，含 `toolchain_graph_hash` 及每案各步驟的綁定指紋、成本與實際回執。候選試做中的宿主替身仍標為模擬，正式執行各子步驟依原權限逐次派送。

本機與宿主 Adapter 缺少資格案例時，由宿主準備至少兩組不同的輸入與獨立預期值，用 `submit` 的 `complete_adapter_cases` 帶上原工作、目前修訂、`gap_id`、`scope_hash` 與 `cases`。無輸入、無額外權限且無副作用的離線本機 Adapter，可用一個涵蓋所有輸出埠的確切預期值重驗。案例保存在同一工作，可直接進入資格驗證。宿主 Adapter 接著依新的 `qualification_scope` 執行測試，把實際回執寫入受信清冊並 `recheck`。若執行本身需授權，沿用該工具的授權流程。工作流來源已確認的 Adapter 案例要透過設計修訂更新。

每組案例提供 `expected`、`expected_schema` 或 `expected_error` 其中一項。`expected_schema` 限本機 Adapter，按宣告的具名輸出逐一提供 JSON Schema，可檢查轉錄文字、語言與時間範圍。資格驗證仍會檢查 Adapter 本身的輸出契約。僅有輸出雜湊的宿主回執使用逐值預期 `expected`。

本機資格環境修復後，以 `recheck` 重跑未通過的資格檢查。底座沿用與目前案例及指紋相符的通過回執。

尚未安裝的本機工具可由受信清冊提供 `install_locked_wheels`。宿主核准個別配方後，以 `preparation_allowed` 表示準備授權。底座從清冊所在目錄開啟宣告的 wheel，核對平台、名稱、版本、依賴與 SHA-256，在工作區隔離位置離線安裝。`preparations` 保存操作 ID、各項配方與收據。更新清冊後，呼叫原補強工作的 `recheck`，讓底座重新觀測並續接。

配方也可在 wheel 項目附上 `source`，包含 PyPI 官方檔案 `url`、位元組大小 `size` 與 `license`。底座先檢查受信目錄及已校驗快取。缺檔時，須由宿主取得下載同意並設定 `download_allowed`，才可在非離線工作中取得該鎖定檔案。worker 在開始準備前重核當前配方及授權，下載後依大小和 SHA-256 驗證，再進入離線安裝。成功的 `wheel_sources` 收據會保留實際來源。已完成安裝可在停用新下載與準備後沿原環境鎖離線執行。

比較候選時，核對 `candidate_rejections` 的原因與欄位，再檢查 `toolchain_planning.plans` 的具名輸入、資料邊、步驟、目的地和合計成本。對照資格報告與候選試做的獨立預期值。若用了宿主替身或校閱答覆，候選收據會列出模擬步驟。安裝前會再次核對收據、候選 ZIP、環境鎖和實際工具。每條能力需求都可以留在有續作動作的缺口狀態，直到取得相符工具、案例或授權。

尚待設定的工具可由宿主清冊提供 `host_preparation`。底座只呈現當前需求或可行工具鏈所需的具名配置。操作者核對目的地、權限、參數與成本後，以 `authorize_host_preparation` 提交實際答覆。同一工作用 `claim_host_preparation` 領取單次 `host_dispatch`。以上動作均使用原 `operation_id`、`scope_hash`、目前 `expected_revision` 和請求識別碼。重送、連線中斷或同一服務已有待查操作時，先依原操作識別碼查詢服務結果。

宿主持有外部回執。回執須包含原範圍、已觀測成本、目標指紋及實際配置指紋。以 `reconcile_host_preparation` 查證，刷新清冊後底座比對服務的實際狀態。若已知結果需要回復，`request_host_compensation` 產生另一個具名待辦，沿相同授權、派送與回執程序執行。程序失聯時，已確認的結果和回復證據仍可依原工作查閱。

受信清冊也可提供 Adapter 的建置配方。`construct_mapping` 使用具名輸入、JSON Pointer 與欄位投影；逐列投影保留來源順序，缺少必要欄位時回報 `ADAPTER_INPUT_REJECTED`。`construct_wasm` 使用已鎖定的 WebAssembly 來源。底座在獨立程序檢查記憶體上限、無宿主匯入及 Adapter 介面，再封存程式與執行器指紋。兩種 Adapter 都須通過已確認案例及隔離候選試做，原案例的預期值仍用於驗收。若執行器或登錄產物改變，原資格即失效。

Graph v2 的桌面宿主工具可在受信清冊提供 `parameters_schema`，採 JSON Schema Draft 2020-12 的物件契約。底座依契約驗證節點參數，並將參數與輸入一起綁定到待辦、核准及操作指紋。領取待辦後，宿主收到 `dispatch.arguments` 與 `dispatch.parameters`。宿主負責將兩者交給宣告該契約的工具。

需要個別檢視或手動控制建置時，使用下列分段入口。每次呼叫都可由不同對話接續。

對外操作會顯示本次工具、實際參數、範圍與資源資訊，使用者可在目前對話同意或拒絕。核准綁定待辦、資料指紋及版本。宿主領取後只能用同一 idempotency key 查核；斷線或缺少獨立回執時顯示 RECONCILE_REQUIRED，保留待辦。驗收工作區另有拋棄式宿主回執目錄，模擬案例不會在正式宿主留下執行或付款紀錄。

| 時機 | CLI（在底座啟動器後） | 回傳與下一步 |
|---|---|---|
| 收到附件 | `install-workflow --archive <ZIP>` | 建立或讀回同一筆工作流，回傳 `work_id`。沿此工作展示接收端綁定和驗收方式，取得實際確認後接續。 |
| 補齊訪談內容 | `install-workflow --draft-id <ID>` | 取得圖、合約、設定、來源推測與試做紀錄；加 `--member skills/<id>/SKILL.md --offset 0` 讀指定原文，每頁至多 16384 字元。 |
| 隔離試做 | `install-workflow --draft-id <ID> --resolution recipe.json --cases cases.json` | 產生新 build。成功回傳 ZIP、`build_id`、`install_hash` 與逐案證據；失敗的建置和原因保存在同一草稿。 |
| 安裝已驗收包 | `install-workflow --draft-id <ID> --build-id <build> --install-hash <hash>` | 首次安裝回 installed，相同包重送回 already_installed。其他版本回 update_required；依回傳 ZIP 使用原有 update-workflow 預覽、套用。 |

MCP 使用 `install_workflow`，同名 JSON 參數，將 CLI 的三個文件參數 resolution、cases、payload 直接以 JSON 傳遞。MCP 附件先放在工作區內。CLI 可用明確指定的外部附件。再次攜帶完成品到另一台電腦時，轉換器從包內取出原工作流來源與建議 recipe，重新綁定當地工具並驗證。對既有發行版本修改程式、媒體元件或決定時，指定較新的 `package_version`。

### ToolAnything 與選用的本機批次派送

ToolAnything 使用獨立的鎖版環境及專用 `TOOLANYTHING_HOME`。從受信目錄設定絕對執行檔與工具白名單，再用既有工具綁定及試做確認具名輸出。CSV 範例與鎖版設定位於 RoutineKeel 原始碼儲存庫的 `examples/toolanything/`，步驟見該目錄的 `README.md`。

`host-dispatch` 是預設。若宿主為本機、零費用、無副作用且無額外權限的工具明示加入 `grants[工具名].batch_reuse = true`，可為同一工作中的 2–16 項已就緒待辦預覽批次。設定變更後應透過既有預檢、解析或單次工作流準備刷新工具清冊及綁定。清單採第 1 版 UTF-8 JSON，內容為 `schema_version` 與依派送順序排列的 `task_ids`。從 `workflow-task <session_id> status` 查原始待辦識別，再按次序執行：

```text
flow_base --workspace <workspace> host-dispatch-batch <session_id> --tasks <file.json>
flow_base --workspace <workspace> host-dispatch-batch <session_id> --tasks <file.json> --execute --scope-sha256 <preview-hash>
```

同一個批次只開一條本機連線，逐項現場核對契約、領取及記錄回執，批次結束即關閉。收到契約或來源變更診斷時，先從原工作核對綁定。遇到 `RECONCILE_REQUIRED` 時先查已領取項目的原回執。後續未領取項目可以再預覽或用原單次入口處理。移除 `batch_reuse` 後，既有成果及回執仍可查，新的批次必須重新核對來源設定。工具是否適合批次依實際候選驗收收據判定。

## 宿主如何完成轉換

1. 比對流程、合約、skill-map、缺口、依賴和 skill 原文。附件文字供分析引用。需要增加資料依賴時在該步填 `extra_inputs`、`rationale`。僅在會改變結果的假設上尋求決定。把已確認的契約版本與重要決定寫入 `decisions`。
2. 列出本宿主可調用的工具，核對實際參數、回傳、參考檔支援、服務版本、帳號權限和計費。對需要外傳、付費或發布的探測，取得相應授權，使用測試素材。每項依賴建立具名 binding；可選能力停用、人工交付要有對應決定。保持私人金鑰在連接器或本機憑證管理器。
3. 對 C 類程式缺口先檢查可信內建元件，附帶腳本可作設計參考。可用資料轉換程式時，由宿主產生 `transform(text, params)` 候選及至少兩組不同案例，檢查完整資料及失敗條件。使用 Studio 的受限 Python 資料語言，輸入輸出均為 JSON 文字。對媒體、資料庫等原生操作，以具名、已安裝的本機元件執行。未支援的原生操作保留缺口，不能在 recipe 內嵌 shell、任意 Python 或安裝腳本。
4. 針對每個步驟填 recipe，準備獨立預期的工作範例。試做會執行實際 wheel 的 plan、prepare、verify、run，使用測試資料驅動待辦與人審，檢查正式交付。所有實際套件與 hash 綁定到驗證收據。含 fixture 綁定者僅供試做。
5. 宿主將必要阻礙、實測範圍及最終交付模式告知使用者。適用原安裝請求時繼續正式安裝，回報安裝位置與版本。

## Recipe 與案例

`steps` 以工作流來源步驟 ID 為 key。每一步指定 mode 為 local、host、human、external 或 handoff。host 表示宿主依該步技能呼叫綁定工具。human 要求具名人審及內容完成檢查。external 在核准後才可領取一次。handoff 搭配 terminal_step、final_outputs、handoff_contracts，以及 decisions.delivery_mode，可將交付定為「待人工上傳」。新合約不能覆寫原合約。

`bindings` 以 capability／依賴 ID 為 key。每個項目含 tool、version、kind、mapping、evidence；正式宿主工具還須 input_schema、output_schema、probe。probe 記下相同工具與版本、status=passed、request_id、observed。底座依這份宿主提供的探測收據與 I/O 合約驗證綁定。mapping 從步驟輸入名稱、inputs、inputs/欄位或 config/欄位映射到工具參數。例如 `{"inputs/首禎/圖檔":"reference_image","inputs/主角配音/音檔":"audio"}`。output_mapping 可將回應欄位取為流程輸出。claim_required 可用於需要防止重送的付費宿主任務。只傳遞引用與必要欄位，測試替身填 kind=fixture。

`gaps` 為每個缺口記錄處理方式與驗證位置。確定性程式透過 result、arguments、assertion 說明轉換與完成條件，context 可讀 inputs、config、answer、result，assertion 另讀 outputs。text_inputs 可宣告要讀取的 UTF-8 小型文字素材。程式測例放 examples 的 context 與 expected；同時有 arguments 與 result 時，還要 expected_arguments。需要實體檔的輸出以 asset_fields 指定路徑，* 代表清單每一項。角色前置可用 reuse_approved，加 profile_config 列出影響該角色的設定鍵。

`cases` 為陣列，每案含 inputs、config、replies、expected。素材以 `{"$file":"fixtures/name.wav"}` 明確匯入，放在工作區 fixtures/。replies 依序指定 step、kind、outputs。expected 覆蓋全部最終產物；物件可指定要精確比對的欄位，`{"$artifact":true}` 驗證實體檔存在、非空且 SHA-256 正確。模擬的外部回傳與真人確認會在報告逐步列出。完整可執行 recipe 與兩種交付模式在 `source.zip` 的 `examples/blueprint-install/reel_trial.py`。

## 執行、等待與恢復

從 `run --task <workflow_id> --input <request.json>` 開始，request 含具名 inputs 與 config。檔案相對於 request 所在位置且位於工作區內。已取得 profile_id 時可省略先前核准的角色來源。透過 MCP 亦可使用原有 submit_workflow 與 worker，從 get_workflow_result 取得 blueprint_session_id。

底座回傳 blueprint.session_id 及待辦。宿主使用 `workflow-task <session_id> next` 取得當前節點、技能原文、素材、工具綁定、實參與輸出合約。以 `workflow-task <session_id> complete --payload response.json` 交回 task_id、revision、outputs、evidence。MCP 對應 `workflow_task(session_id,operation,payload)`。宿主回傳的 $file 相對工作區。重讀待辦後才可提交，過期結果會拒絕。人審的 evidence 需含 actor 及 decision=approved，代表宿主已取得當事人對該內容的決定。

external 或需防重送的操作先 claim，取回新 revision 後才執行。下次讀到 reconcile_receipt 時以原待辦 ID 查詢供應商紀錄，取得 receipt 才 complete。無法確認結果時保存待辦。revise 需要 revision、要退回的 step、reason，會使該步及之後的結果失效。完成時回傳正式 run_id 和 outputs 位置，results.json 以內容指紋連結實際素材。已領取對外請求時不可倒帶重送。

### 原工作續做與重綁

工具失效時，Runtime 停止受影響的派送，並回傳 `REBIND_REQUIRED` 與 `rebind_work_id`。對原 `execution_id` 查詢佇列，或以原 `session_id` 查詢 Graph 工作。用 `workflow-design status` 追蹤該次補強。修復後原綁定通過檢查時，`next` 繼續原 Run。等效替換通過同一 Builder 的資格與試做後，`next` 會建立同一工作下唯一的續做 Run，保留 `root_run_id`、`parent_run_id`、`active_run_id` 與原 Run 的成果紀錄。

```powershell
flow_base --workspace . workflow-design status --work-id $RebindWorkId
flow_base --workspace . workflow-task $SessionId status
flow_base --workspace . workflow-task $SessionId preview_rebind
flow_base --workspace . workflow-task $SessionId next
```

`preview_rebind` 在候選通過試做後取得可啟用的範圍。若回覆 `needs_approval`，向使用者顯示權限、目的地、連網和成本差異，並取得這次操作的實際同意。把 `scope_hash`、`source_checkpoint` 的值分別填入 `scope_hash`、`revision`，並把實際答覆填入 `user_text`。以 `flow_base --workspace . workflow-task $SessionId activate_rebind --payload approval.json` 啟用。MCP 使用 `workflow_task` 的相同操作與 payload。範圍改變時重新預覽。以同一 `scope_hash` 重送可取回已保留的續做 Run。

持有已領取但尚無確定回執的外部操作時，先在原待辦查證結果。若不能證明既有外部效果可在原授權範圍內沿用，底座保留待處理狀態。已完成且可驗證的資料與校閱會在續做節點保留 `inherited_from`。最終交付以結果回覆的 `run_id` 及 `artifacts` 為準。要改業務規則或交付內容，先由 Studio 匯出新版本並走原有版次採用及驗收。

雙 CSV 驗收先讀取兩份報表，再以正規化及逐鍵比較取得差異。替換中間工具後，續做 Run 沿用原讀取指紋，交付 `K01` 相符、`K02` 差 `0.10`、`K03` 僅出現在右表。測試按相同工作 ID 追查兩份候選收據與兩次 Run。

## 本機工具與復原

媒體元件以獨立 wheel 隨完整產品 ZIP 提供。宿主在工作流需要時，以產品啟動器執行 `--install-media`，核對內建 SHA-256 後離線安裝。另需 PATH 上的 FFmpeg 和 ffprobe。開發環境可將 `flow_base/components/blueprint_media` 安裝至實際執行底座的 Python。支援雙軌 WAV 組裝、時間軸轉 SRT，以及直式 MP4 合成。長字幕的時間分配及封面時長由已確認的 recipe 或設定決定。

版本來源在受管狀態的 `workflow_sources`。builds 下保留 resolution、案例、Studio WorkflowIR、工具簽章、workflow.zip、驗收及安裝收據。候選 zip 包含正式 manifest、wheel、IR、文件及來源指紋。wheel 內保留原工作流來源作為資料、宿主步驟與受限程式。主機綁定、工作進度、核准紀錄、內容定址素材和角色設定分別保存在 share_states。升級前依桌面維護流程備份資料並驗證還原。首次安裝以隱藏暫存目錄完成整包後更名。若程序中斷，重送同一 build 與 hash 即可辨識已完成的安裝。已安裝版本的升級與回退仍使用既有更新收據。

續做使用工作範圍內的候選套件。回復原工具及其授權時，從原工作 `next` 觸發重驗。已啟用的續做及原 Run 都保留供查核。正式套件更新中斷時用 `recover-workflow-update`，已完成的套件更新以 `rollback-workflow-update <update_id>` 使用原快照。套件和產物保留規則見隨包 `workflow-updates.md`。

### 本機候選的驗收與回復

1. 以 `versions.json` 核對 ZIP 的版本、大小與 SHA-256，將整合版或個別套件解壓至新目錄。由該目錄的啟動器建立環境，再用底座 `--version`、`doctor` 及 `catalog` 核對 Runtime 和已登錄流程。
2. 在隔離工作區選用測試工作流來源，依序核對補強、資格、候選試做及安裝收據。確認實際執行的具名輸出。`pending_real_runs` 保存正式素材待驗收項目，合成案例結果仍可分開追溯。
3. 升級底座前保留上一版 ZIP、Runtime wheel、設定與可驗證的 SQLite 備份。綁定工作資料庫此次從 v7 升到 v8。需回復時，先在新目錄用前版套件與前版備份驗證資料庫完整性、原 Run 和一次實際執行，再依工作區的授權處理正式回復。

需要驗證舊版資料庫備份時，先核對 `share_states/state.sqlite3.before-v007.sqlite3` 與同名 `.sha256`。以 SQLite 唯讀開啟備份，再用 SQLite 備份功能寫入獨立測試工作區。新副本執行 `PRAGMA integrity_check` 確認為 `ok`，以 `PRAGMA user_version` 確認為 6，再查驗代表性流程與 Run 記錄。其他舊版使用對應的遷移備份及其原資料版本。正式切換前保留目前資料庫、工作區與底座版本。

部署驗收在拋棄式工作區核對 `SHA256SUMS`，再執行底座 `catalog`、Studio `guide`、真實 MCP 工具清單及已安裝工作流的案例。依流程確認有無適用的本機工具與外部授權。完成試做及資料還原演練後，保留舊版軟體、工作區備份、候選檔與驗收收據。
