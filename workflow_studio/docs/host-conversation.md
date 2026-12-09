# 在對話內設計工作流

## 工作流設計與定稿入口

完整產品提供 `workflow_design` MCP 工具及 `workflow-design` CLI。使用者在同一則宿主對話描述需求、確認流程並送交定稿。新設計預設包含目前工作區的安裝。底座沿同一 `work_id` 完成工具與資料接線、資格、隔離驗證及安裝後，交付可供日常執行的工作流。明確要求只交付候選時，用 `intent=build` 建立工作。

### 宿主如何連線

| 宿主 | 本機入口 |
| --- | --- |
| Codex | 將底座 `mcp-stdio` 配置為 MCP 伺服器。參數指定目標工作區 |
| Claude Code | 使用 stdio MCP。可用 `claude mcp add-json --scope local` 設定所選專案的本機入口 |
| Claude Desktop 上的本機 Cowork | 在 Claude Desktop 設定本機 MCP，從裝置上的工作會話啟用。工作流資料與路徑限定在該 MCP 的工作區 |

在 RoutineKeel 根目錄用整包啟動器準備底座、Studio 與 MCP 的共用環境。以就緒收據的 `result.python` 連線，並指定該工作區根目錄。`workflow-design host_contract` 提供本機伺服器命令、校閱與定稿送交範例。[Claude Code MCP](https://code.claude.com/docs/en/mcp) · [Cowork 本機與遠端 MCP](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)

### 內建交付指引

工作流交付從 `workflow_design` 的 `host_contract` 開始。入口回傳 `host_skill.entry`、技能版本、入口 SHA-256、章節索引和建議起始章節。新案讀 `design`，續案先查原 `work_id` 的 `status`，依目前階段選章節。

`host_contract` 回傳同版的 `host_skill`、`diagram_skill`、`document_skill`、`skill_loader` 及入口 SHA-256。`operation="skill_section"` 透過 Documa Skill Loader 讀取當前階段 `design`、`review` 或 `delivery`，或載入 `mermaid`、`documa`、`skill-loader`。例如 `workflow-design skill_section --section mermaid`。MCP 可傳 `{"section":"mermaid","member":"references/flowchart.md"}` 讀取具名參考，CLI 以 `--payload` 傳入相同 JSON 檔。讀取不需工作識別碼。開發樹的 `skills/` 與完整包的 `flow_base/skills/` 保存四份技能來源。

例行執行已安裝流程仍依該包的指引，由底座計畫及執行。

### 在同一則對話完成

1. 呼叫 `host_contract`，讀 `host_skill.entry` 與當前階段後，用 `start` 建立工作，採 `presentation=conversation`。保存底座回傳的工作 ID 與版次。
2. 需求足以起草時，沿用 `start.task` 與對話中已提供的資訊，直接準備流程。只有尚缺且會改變交付、品質或授權的資訊才用 `questions` 查題，從宿主選擇題、是非題或文字方塊收下實際答覆。宿主缺少對應元件時，接受同一則對話中的選項名稱、是非答覆或文字。
3. 首次 `prepare` 前，主動逐步擬好前置條件、具名輸入輸出、分支、失敗復原與驗收細節。首稿和每次收到工作流修改建議時，載入內建 `mermaid` 技能，在原 `work_id` 上保存當版完整圖。使用者要求重新校閱流程時，用 `reopen_draft: true` 更新受影響的部分。
4. 用 `plan_tools` 搭配 `preview_only=true` 唯讀盤點本機工具、技能及已保存的清冊。只有需要提早決定流程取捨，才先展示當版圖和章節並用 `confirm_draft` 保存實際答覆。補充技能可沿原 `work_id` 使用 `attach`。需要工具派送、安裝相依、付費或資料外送時，依實際授權接續。
5. 一般設計用 `review` 搭配 `combined_confirmation=true`。用 `review_bundle` 一次取回固定版次的完整 Mermaid、摘要、選擇、章節詳情及 `submission` 送交欄位。同一輪展示流程圖、交付範圍、工具權限、費用、復原及驗收，讓使用者可展開各章節。既有 `review_section` 和 `review_diagram` 仍可依版次查細節。首次安裝的可選驗收方式預設於實跑補驗，有明確選擇時才另帶該答案。使用已呈現的同版指紋和實際回覆送交。工具或案例選擇置於 `answers`，肯定用 `decision=approve`，拒絕用 `decision=decline`。
6. 用 `status` 取回實際進度。需要補件時以 `resolve` 沿原工作提交具名證據。補齊 Adapter 或工具環境後，可用 `refresh_environment` 續作。顯示 `next_action=advance` 時，使用目前版次和新請求 ID 繼續原工作。安裝或新版採用完成，且 `design_stage=ready_to_run` 時，回報設計交付完成。使用者交付執行主題與輸入後，用 `plan_workflow` 和 `submit_workflow` 啟動執行。佇列 Worker 沿用底座的 `queue-worker`。
   若原工作以 `build` 送交，使用者現在要求首次安裝，先沿同一 `work_id` 呼叫 `preview_install`。`mode=first_install_intent` 時，將使用者實際安裝指示及該版範圍交給 `install`。底座接續原補強，沿用相符工具決定與證據。當版可採用 `observe_runtime` 時，以安裝後的正式成果補齊品質覆蓋。

   首次安裝看 `finalization_attempt` 的受理收據、`accepted_at` 和 `deadline_at`。已安裝待補強／待驗證時，`finalization.installation` 有安裝回執，`design_stage` 為 `installed_awaiting_binding` 或 `installed_awaiting_verification`。補件沿原 `work_id` 排程，確認 `ready_to_run` 後再開始正式執行。`deadline_missed` 只依原截止及真實安裝回執判定，重送和中斷不重設期限。
   若待辦指定 Codex 宿主，由擁有原聊天與工具連線的整合端提供 `CodexHostTools` 和原生使用者事件。沿工作回傳的 `dispatch_codex_task` 操作使用現有宿主工具，回填符合具名輸出的實際結果。已送出且待查的任務沿同一供應商識別查詢。[受管工具接線](../../flow_base/docs/blueprint-install.md#六種綁定的驗證與執行)
7. 分享時用 `preview_share` 讀取內容、目的位置和範圍指紋，再由 `export_share` 送交實際確認及技能清單。接收端用 `import_share` 匯入可攜工作流版本，沿同一工作完成本機工具校閱與重新驗證。

續編時先用 `status` 取回目前階段。既有待審工作沿原 `work_id` 讀回版次及已確認的決定，視需要更新提案並在同一輪校閱。查歷史時，以 `history` 的 `revision` 讀取指定版次，或以 `limit`、`after_revision` 和 `through_revision` 分頁。

首次安裝的預設是安裝內驗證基礎能力，正式執行再補驗。可在校閱中明確選擇先試做。安裝後查 `finalization.installation.basic_verification` 及 `finalization.capability_acceptance`。費率可在設計時呈現，付費派送依當次執行正式核准。

草擬優先使用目前專案的訪談及使用者指定來源。需要填補具體缺口或比對時才讀其他案例。案例和交接紀錄供規劃，實際採用仍需現版答覆。補 Adapter、封裝宣告或素材時，先檢查是否仍在已確認範圍。流程、交付、驗收意圖或授權出現實質變動時，展示差異並取得新的確認。

### 對話範例

流程圖固定採 TD。初稿只有工作流本身。定稿的工作流節點用藍色實線，底座共用節點用琥珀色虛線，並各自加上文字標籤。

若提案回傳 `diagram_projection.paged_review=true`，使用 `review_diagram` 帶原工作、版次與 `view` 讀取語義分頁。下一頁使用原版次及 `next_cursor`。需要展示完整圖時用同一操作帶 `format=mermaid` 取得當版來源。核准仍提交完整圖雜湊和當版章節證據。

首次展示前，使用 `prepare` 的 `diagram_labels.steps` 和 `diagram_labels.ports` 提供可校閱的顯示名稱。`steps` 使用步驟路徑，例如 `parse_dialogue` 或 `batch/parse_dialogue`，`ports` 使用資料埠或判斷欄位識別碼。依對話語言命名，預設繁體中文，保留 `Akool`、`MP4` 等專有名詞。初稿和定稿共用當版名稱。展示前確認節點與資料連線的名稱能說明實際用途，再對照原圖核對條件分支和失敗出口。

同案重擬時，省略 `diagram_labels` 會沿用仍對應到當版的名稱。傳入新的對照表會取代舊表，空物件可清除。新對照表中的識別碼須存在於當版流程。初稿收合未命名且有後續步驟的底座實作節點，對使用者有意義的底座動作可填業務名稱呈現。底座的共用檢核、文件索引與交付步驟在定稿圖顯示。

同一工作從初稿到定稿延續原 Mermaid。修訂以已存投影保留仍適用的節點、連線識別碼和相對順序，依當版流程更新受影響的內容。定稿從核准的初稿接出底座檢核、文件索引、失敗處理及交付。若定稿展開初稿收合的實作步驟，該段連線會改走展開後的節點。Mermaid 依當版連線自動排版。

#### 集合流程

在 `prepare` 的 Graph 宣告集合及元素型別。宿主可把已確認的業務條件帶入 `collection_requirements`。支援輸入順序預覽 `preview_in_input_order`、組合大小 `group_size`、具名檢查 `named_checks`、從第一筆開始累計 `total_starts_at_first` 及錯項處理 `item_failure`。每個具名檢查含 `name` 及 `text_operation`（`uppercase` 或 `copy`）。錯項值可為 `failed`、`review_required` 或 `collect_errors`，依當版可交付條件映射。

首稿使用系統回傳的圖及 `collection_rewrite` 狀態。隔離試做後從 `finalization.collection_rewrite` 查具名成果的等價或獨立案例收據。並行建議使用 `finalization.collection_parallel`，證據不足時依循序案交付。宿主只收集會改變業務結果的確認。已安裝的合格循序文字流程可從原 Run 的效率檢核讀取具名改寫建議，沿既有版本比較、採用及回退操作辦理。

條件節點以菱形顯示比較欄位、條件及各分支。逐項迴圈畫出還有項目、全部處理完畢及超限出口。依條件重複的迴圈畫出每輪檢查、達標出口、未達標回頭線及次數、逾時或資源上限。選用無新進展判定時也顯示設定輪數。下游連線由迴圈的成功出口接出。

使用者說「把每次輸入存成原文與大寫兩份結果」。宿主先唯讀盤點可用的文字處理能力，再展示從輸入到兩份交付的 Mermaid，列出 `Gear` 應得到原文 `Gear` 和大寫 `GEAR`，並寫明空白輸入的處理。若使用者只改空白輸入的驗收條件，沿用 Mermaid 原文，展示更新後的條件並確認變更範圍。

收到安裝回執後，使用者可以說「用這版執行 `Gear`」。`status=finalized` 記錄候選定稿，宿主依 `design_stage` 判斷交付進度。安裝受阻時在原設計工作回報原因及續作入口。先前只交付候選的工作會顯示 `candidate_verified`，後續決定安裝時，先用 `preview_install` 展示目標工作區、版本及目前安裝狀態，取得明確同意後用 `install` 送交當版範圍指紋和實際答覆。已驗證的版本也可依使用者要求另外匯出分享。

使用者在安裝完成前提出執行需求時，顯示「正在準備工作流」，沿原設計處理可接續的工作。取得提交回執時顯示「已排入執行」，取得開始執行的事件時顯示「執行中」。

遇到試做缺件時，宿主先查原工作的時間軸、製作回執與已交付的產物。核對內容及來源相符後，沿用其已驗證的結果，或將已生成素材作為隔離試做的夾具。續作回報應說清楚已沿用的證據、仍要驗證的步驟，以及目前是否取得安裝回執。

### 新版更新與回退

`versions` 依 `workflow_id` 列出目前正式版本與已驗證候選。`start_update` 以該工作流目前正式版建立修訂工作，並固定原版來源指紋。新版須遞增版本號與工作流修訂序號。定稿和隔離驗證通過後，由同一工作的 `resolve` 依 `finalization.update` 提交回歸、變更與未見案例，比較成功後再取得 `activate_update` 核准。舊式非 Graph 發行 ZIP 沿 `update-workflow` 套用。

以 `preview_rollback` 指定已安裝的 `workflow_id`，可加 `target_version` 選擇更新收據可連續回復的舊版，省略則回到最近一次更新前。展示現版、目標版、經過的收據和受影響套件檔案，收到「回退 `<工作流識別碼>@<目標版本>`」後，以相同選擇及 `scope_hash` 呼叫 `rollback`。核對工作流的套件與備份指紋後才還原，保留設定、執行成果、狀態、日誌及套件快取。若中斷，沿同一預覽和確認範圍接續。從原設計工作回退單次採用仍可用 `rollback_update`。

### 可攜 ZIP 在接收端重新綁定

新版 ZIP 封裝工作流版本定義、相容的已核准技能及內容指紋。`import_share` 可指定 `intent=build` 或 `intent=install`，傳回 `needs_binding_confirmation`。用 `preview_import_bindings` 展示接收端現有綁定、缺口、待選工具、安裝目標及驗收選項，轉交使用者實際回覆「確認接收端工具綁定」，並以 `confirm_import_bindings` 保存該版的 `scope_hash` 與選項回覆。環境變更時重新預覽。確認後才資格驗證、隔離試做及安裝。目標已有同名正式版時，更高版可沿目前正式版接續比較和採用。舊式分享 ZIP 仍可匯入，接收端同樣要確認當地綁定。

### 永久清除指定工作流

以 `preview_purge` 指定 `workflow_id`，或直接指定設計 `work_id`。指定工作流清除會找到對應初稿、定稿、封存設計、補強工作、已安裝版本、受管輸出、分享及更新紀錄。必要時由操作者在 `extra_files` 逐一指定 `fixtures/` 或 `shares/` 下未登錄的本機檔案。展示預覽中的範圍，取得「永久清除 `<識別碼>`」原文，再以相同選擇及 `scope_hash` 呼叫 `purge`。進行中的目標執行或綁定需要先結束。

永久清除保留套件、執行環境與模型快取。預覽會標示使用者自訂的外部交付位置及已變更的分享檔，遠端分享副本由持有者管理。中斷時以相同選擇重讀 `preview_purge` 並接續原範圍。

## 匯入已保存的工作流來源

工作區內的舊版工作流來源 ZIP 可用 `workflow_design import_workflow` 匯入。填寫 `archive`、`intent` 及 `request_id`，可另提供 `archive_sha256` 比對來源。移轉其他工作區的定稿分享包使用 `import_share`。

兩種匯入都會建立可續作的工作流。用原 `work_id` 開啟 `preview_import_bindings`，展示接收端的工具、資料對映及驗收選擇，取得實際確認後以 `confirm_import_bindings` 接續。建立、試跑、安裝和分享上均使用工作流的版次及實際收據。對外授權以本次操作的確認為準。

### 匯入 n8n JSON

將來源 JSON 放在目前工作區內。桌面工作台的「匯入 n8n」可選檔、顯示遮蔽後的 TD 流程圖與文字清單、開啟草案及重查同一匯入識別碼。大型來源可從節點與連線文字清單校閱。對話及 CLI 使用下列操作。

1. 用 `preview_import_source` 傳入 `format="n8n"`、工作區相對 `path` 與 `request_id`。例如 CLI 執行 `flow_base --workspace . workflow-design preview_import_source --payload import-preview.json`，該參數檔可填 `{"format":"n8n","path":"imports/manual.json","request_id":"preview-manual"}`。展示遮蔽圖、分支出口及問題位置。
2. 用 `apply_import_source` 傳入原 `import_id`、`expected_revision`、`report_sha256` 及新 `request_id`，取得原 `work_id` 與 `design_revision`。`import_source_status` 可查原校閱及其設計工作。來源已更換時以新請求重新預覽，可填 `previous_import_id` 保存關聯。
3. 可對映的來源用 `prepare_imported_source` 傳入原 `work_id`，附當版 `expected_revision`、原 `report_sha256`、新 `request_id`。把使用者給的成功條件及試做預期分別帶入 `success_criteria` 和 `golden_cases`。依原工作的交付意圖接續工具預檢、當版校閱與安裝。
4. `blocked` 可以沿原工作索引問題並手動修訂。`cancel_import_source` 接受同一 `import_id`、`expected_revision`、`report_sha256` 與新 `request_id`，用於取消尚未開啟的校閱。

| 可轉換範圍 | 首版行為 |
| --- | --- |
| n8n 2.49.9 手動觸發 v1 | 單一入口，產出一筆空物件作起始資料 |
| Edit Fields v3.5 | 單筆手動映射，最多 64 個已知型別的常值、直接 `$json.field` 引用或具名欄位更名 |
| IF v2.4 | 最多一個嚴格等值條件，字串區分大小寫，真假各一路，保留原出口索引 |
| Code、HTTP、憑證、動態表達式、多筆或迴圈 | 保存遮蔽後的原位置與受阻原因，可在同一草案重設相應步驟 |

預覽及開啟草案的 `executable` 為 `false`。正式導入常值留在本機工作，預覽遮蔽憑證、路徑、設定常值及條件判斷值。原始 JSON 由擁有者保留，預覽後換檔須重新校閱。

### 工作流補強與接續

在 `status` 讀取 `finalization` 下的 `binding_plan`。先核對工作區已有的本機實作、工具與技能，按工作目前缺口使用 `resolve` 的 `propose_bindings`、`select_bindings` 或 `refresh_environment`。各次操作帶上原工作識別碼、目前工作版次、補強版次及作用域指紋。保留接線、試做及品質驗收各自的收據。

收到 Runtime 的 `REBIND_REQUIRED` 時，保留原 `execution_id`、`session_id` 與 `rebind_work_id`。底座以同一工作流來源續查候選。原綁定恢復時用 `workflow_task next` 續跑原 Run。需要核准的新綁定，以 `preview_rebind` 展示作用域，取得實際答覆後再用 `activate_rebind`。已領取的外部操作結果不明時，先查原回執。

### Documa 文件與技能

文件使用本機 Documa 處理、搜尋及讀取證據。Windows x64 與 Linux x64／ARM64（glibc 2.28+）的整包準備會安裝隨附的 Documa 0.9.0 wheel 至獨立 CPython 3.10 環境，首次準備仍依賴 uv 可取得其 Python 相依。就緒收據的 `documa.status` 顯示準備結果。其他平台可透過 `ROUTINEKEEL_DOCUMA` 指定相容的本機 Documa 執行檔。解析器缺失、格式不支援或 Documa 報錯時會回報原階段。新定稿工作流若要讓下游使用索引，在最外層 `inputs` 宣告 `document_indexes` 為 `object`，以 `input://document_indexes` 綁定查詢節點的 `indexes`。此值由底座產生。非文件執行得到空物件。

Studio 匯入特殊文件時保存 Documa 預覽及索引指紋。使用 `studio_search_document` 查詢已匯入的 `source_id`、`relative` 與指定 `version`，也可選擇 `graph-first` 路徑。CLI 對應 `interview search_document`。

常駐技能由同版套件提供，`skill_section` 使用其獨立的 Documa 目錄。若步驟需要額外技能，先將完整版本附到工作流來源 `skills/<id>/`，安裝後隨流程保存在 `skills/<id>.skill`，並依定稿對應交由 Documa 載入。`studio_load_skills`、`interview load_skills` 與 `base.skill.load` 使用同一個 Documa loader。另需使用宿主管理的受信目錄時，可設定 `ROUTINEKEEL_DOCUMA_SKILL_STORE`。遇到 `needs_narrowing` 時依 Documa 的候選與原因處理。技能文字本身無法授權外部動作。

Studio CLI 支援 `interview next_batch|reply_batch` 及既有單題操作，參數透過 `--payload` 傳入。底座 CLI 使用相同操作名。另有 `interview stream` 可逐行接收含 text 的 JSON 文字增量，立即輸出 delta，正常收束時才輸出 completed。此入口不會保存回答。

本機 MCP stdio 連線首次執行可重用的 Studio 操作時，使用產品共用環境的 Python 啟動 Studio 子程序。後續操作可共用該子程序，連線結束時回收。每次操作仍從 Studio 資料庫載入目前狀態。若請求逾時或連線中斷，先重新查詢已保存的版本，再決定是否以同一請求識別碼重送。獨立 CLI、舊版 Studio，以及需單獨傳遞 Runtime 證據的 Pattern 改善操作，沿用逐次啟動。

完整發行包從根目錄啟動器執行 `--prepare-only`，準備底座及 Studio 的共用環境。以就緒收據的 `result.python` 啟動本機 MCP stdio。開發工作樹可執行 `uv sync --locked --project workflow_studio --group dev`。工作區路徑用於資料定位。
