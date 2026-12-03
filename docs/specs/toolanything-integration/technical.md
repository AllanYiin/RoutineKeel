# 規格整理 v 1.2.0

## 技術規格文件

### 假設與前提

| 項目 | 決策與依據 |
|---|---|
| 首版範圍 | 本次已確認首版包括 ToolAnything 接入、可辨識的契約重驗提示，以及選用的單批連線重用。 |
| 產品邊界 | ToolAnything 定義並提供開放的工具介面。RoutineKeel 維持工作流、工具綁定、領取、授權、Run、Artifact 與回執的權威。兩庫獨立發行，ToolAnything 使用獨立、預先安裝且鎖版的 Python 環境。 |
| 基準 | 已實測 RoutineKeel 0.4.6 候選 588fc6e435f43acd3c873c9e2fe94accff1f47d2803f89a6f119ab064ecd9cb7、ToolAnything 0.1.0 提交 16b9f0f9eb6947540a54594a148f1cd32860e287、MCP SDK 2.3.0 與 Windows CPython 3.12.11。實作時另存最新候選來源與相依清單。 |
| 首個合格工具 | 供應商名稱 standard.data.csv_inspect，以宿主路由 toolanything.csv_inspect 綁定，只使用合成 CSV 字串。Windows 與 WSL 的實裝單次執行已驗證。Windows 批次功能與程序清理已驗證。批次採用依同一候選的雙平台正式效能門檻判定。見[驗證紀錄](verification.md)。 |
| 執行條件 | 批次是操作者明確列出的 2–16 個當前可派送待辦，限同一工作區、宿主身分、Graph session、已安裝版本、MCP stdio 來源與來源設定世代。首版不跨 session、不自動等候下游或即時湊批。 |

### 背景、目標與範圍

現行 RoutineKeel 可以透過已設定的 MCP stdio 清冊發現及派送 ToolAnything。端到端試點已確認探索、授權清冊、安裝、Run、具名輸出及回執。重新派送完成的同一待辦沒有額外工具呼叫。派送前 Schema 改變確實被攔下，CLI 卻顯示泛用連線中斷。

首版優先讓同一功能可由 ToolAnything CLI 和 RoutineKeel 工作流重用，並讓維護者可定位綁定問題。批次模式的效能目標是減少程序啟動與握手。它是獨立選項，既有單次入口是預設。遠端 HTTP、OAuth、付費服務、模型工具、外送、常駐程序、全域連線池與自動切換皆屬後續範圍。

### 使用者與 G3M

| 使用者 | 目標 | 驗收度量 |
|---|---|---|
| 工作流作者 | 借用既有工具並預覽具名對映 | 同一工具可在 CLI 與已安裝 RoutineKeel 工作流得到相符輸出。 |
| 本機宿主管理者 | 指定工具版本和授權範圍，按需派送 | 清冊只採納獲准項目，單次呼叫維持既有收據，新批次逐項保留回執。 |
| 維護與 QA | 量化是否值得開啟批次 | 五項批次啟動 1 次、呼叫 5 次，正式配對 p50 至少改善 25%。效能與功能各有獨立採用證據。 |

### 系統說明與模組架構

![工具接入、批次連線與既有回執的邊界](architecture.svg)

| 位置 | 責任 |
|---|---|
| ToolAnything 獨立環境 | 提供已鎖版的 stdio 工具和 CLI，使用隔離的 TOOLANYTHING_HOME。工具來源受宿主管理。 |
| flow_base/src/flow_base/adapters/host_inventory.py | 沿用工作區外的受信來源設定、授權清冊和工具觀測。清冊快照可供探索，派送逐項查看當前工具。 |
| flow_base/src/flow_base/adapters/host_dispatch.py | 共用單次與批次工具核對、領取、線上呼叫及回執處理。只在批次入口持有有界的連線。 |
| flow_base/src/flow_base/cli.py、observability/errors.py | 維持原 CLI，加入選用批次入口和可行動的診斷。穩定 JSON 仍只從 stdout 輸出。 |
| flow_base/src/flow_base/graph/ | 供既有 session、待辦、重綁、Run 與回執查詢。沿用既有資料權威和鎖。 |
| examples/toolanything/（預定） | 放最小工具註冊、合成 CSV、授權樣板與鎖版重跑指引。樣板的私有路徑由操作者填入。 |
| tests/ 與 docs/specs/toolanything-integration/ | 定向回歸、合成整合、候選驗收與測試證據索引。預設環境的相依與產品發布流程沿用專案現行設計。 |

命名採小寫 snake_case 的 Python 模組和工具路由，CLI 子命令採 kebab-case。先在現有模組找到穩定共用點。只有批次責任已無法清楚留在現有派送邊界時，才拆獨立模組。Studio 與既有對話呈現沿用同一份資料契約。

### 核心流程與功能

| 編號 | 功能 | 具體規則 |
|---|---|---|
| TA-01 | 設定、預覽和資格 | 管理者在工作區外設定絕對 command、args、grants、routes；設定 ToolAnything 專用資料夾。開發候選保留來源提交、鎖檔及實際安裝清單。用既有清冊工具觀測和資格入口，預覽工具名稱、服務版本、輸入、具名輸出、資料去向及權限。探索不執行工具。用合成案例驗證建置，已安裝 Run 再實際派送。 |
| TA-02 | 單次派送 | 維持 host-dispatch 和目前預設。派送前實際取得工具清單、驗證來源與工具合約，經既有 claim → tools/call → observation → reconcile 路徑。讀取 ToolAnything 回傳的 structuredContent，按 output_mapping 轉成具名輸出並逐埠驗證。實測的 CSV ToolAnything 工具只公布通用物件輸出，RoutineKeel 仍用自己的具名埠把列數、欄數及標頭限制在所需型別。 |
| TA-03 | 辨識變更 | 派送前來源、服務版本、授權或合約與現行綁定不符時停止。保留真正的具名錯誤及查核動作，分辨連線故障、撤權、工具結果錯誤及待對帳。提供原 session 識別。 |
| TA-04 | 批次建議與執行 | 預覽由操作者已選定的待辦順序、筆數、來源與阻擋原因，不呼叫工具、不領取。執行時按同一順序逐項處理。僅接受本機、零費用、無額外權限、無副作用且受信來源已明示允許的工具。 |
| TA-05 | 批次退出與回復 | 每一項完成就保存原回執，後項停止時前項仍可查。已領取且結果不明時走原待辦對帳，後項保留待處理。關閉連線後可使用既有單次入口接續尚未領取的項目。 |

### 介面與版本

| 入口 | 請求 | 回傳與限制 |
|---|---|---|
| 既有 host-dispatch | session_id、task_id、既有選項 | 單次回覆與回執。維持現有自動化輸出形狀，僅修正真正的錯誤分類。 |
| 提案 host-dispatch-batch SESSION_ID --tasks FILE [--execute --scope-sha256 HEX] | FILE 是 UTF-8 JSON，含 schema_version=1 和有序 task_ids。上限 16 KiB、2–16 個不重複有效識別；Batch 僅准在受信 grants 增加選用設定 batch_reuse: true，預設 false。 | 預設預覽。必要回傳 batch_status、session_id、ordered_items、scope_sha256（可執行預覽時）、blocker、next_action。執行要帶同一預覽雜湊。可執行的預覽或全批成功／已完成回 0。驗證失敗、一般停止或部分完成回 2。能由命令捕獲的中斷沿現行 CLI 取消慣例，保留可讀的逐項狀態。遇強制終止時由原待辦與回執查詢回復。 |
| 既有 workflow-task | session_id、status / reconcile / preview_rebind 等既有操作 | 查詢實際待辦及原回執。若既有狀態允許，沿原識別重驗綁定或對帳。 |

預覽是讀取既有工作階段和已配置授權的唯讀操作。缺可用的清冊證據時回 blocked 與既有更新步驟。雜湊使用既有 canonical JSON 與 SHA-256，包含工作區、可信主體及 session 參照、已安裝流程版本與綁定鎖、來源設定指紋及有序 task_id、task scope 和授權指紋。雜湊只偵測範圍變更。執行入口仍當場驗證授權。批次入口由 CLI 驅動，首版不增加 MCP 工具曝光或新桌面入口。

CLI 外框使用既有 ok、result、error 慣例。對合法可讀的批次請求，result 具備 schema_version=1、session_id、batch_status、ordered_items、scope_sha256、blocker、next_action。blocker 在有阻擋原因時保存遮罩理由，其他情況為 null。ordered_items 逐項包含 task_id、status、sent、已知時的 run_id 和 receipt_ref，以及一個遮罩的錯誤代碼。批次狀態為 ready、blocked、completed、partial 或 cancelled。逐項狀態為 ready、completed、already_settled、blocked、reconcile_required 或 not_sent。當未確認送出結果時，sent 為 null，並保留 reconcile_required。預覽 blocked 或語法錯誤不提供可執行雜湊。

### 核心資料、狀態與持久化

| 實體 | 主要資料 | 新增、讀取、變更、移除 |
|---|---|---|
| 宿主來源與工具授權 | source_id、command、args、grants、routes、選用 batch_reuse、設定指紋 | 管理者編輯工作區外設定。修改、撤回或移除使新呼叫重新驗證。歷史回執仍可查。 |
| 觀測與綁定 | 服務名／版本、工具名、輸入與輸出 schema、資料埠、權限、receipt_id、有效期限 | 沿既有清冊刷新、資格與 Bind Lock。契約變更走原重綁程序。快照過期依本來清冊策略更新。 |
| 批次請求 | 有序 task_ids、scope_sha256、有效 scope、結果摘要 | 預覽與執行各自重算。編輯清單或重排後重新預覽。此資料僅在處理程序及可保存的 CLI 回覆存在。取消丟棄記憶體狀態，未領取項目留在原工作。 |
| 操作與回執 | 既有 operation key、scope hash、provider receipt、Run、結果指紋 | 繼續由既有 claim 和 receipt 服務建立、查閱與對帳。有未知結果的操作不得改成新請求以掩蓋原狀態。歷史保留沿專案政策。 |

每次提交批次請求時，先重新驗證合法 session 與有序輸入範圍，任一待辦在新一次提交前已從待辦移除時，使用者應查原狀態再選取剩餘項。批次執行中遇競態則依已有回執處理，最終摘要保留各項實際狀態。

批次使用同一個連線持有者，不建立新 SQLite 表、常駐程序或可長期保存的連線識別。批次最多 120 秒，個別項目沿用現有、套用批次剩餘時間的連線、讀取與操作期限。每批同時最多一個 tools/call。工作區重新開啟可沿原 session 找回待辦及成果。批次終止後重新選取尚可派送項目並重新預覽。

### 安全、併發、錯誤與回退

1. 預覽逐項檢查屬於同一工作區、宿主身分、Graph session、已安裝版本與受信 stdio 來源，且項目已待命、未領取、符合批次資格。沒有工作區外授權者不得引入命令、路徑或新工具。
2. 執行前重新核對整批 scope。逐項讀取目前授權、來源設定、待辦及已安裝綁定，透過同一連線以 bypass 重新列工具並對照版本、schema 和 receipt。已完成項目按原回執處理，競態領取依既有 revision 與原操作鍵裁決。
3. 每次領取只對應一個既有 operation key。呼叫關閉 SDK 自動重試。結果或回執不明時保留 RECONCILE_REQUIRED，後續標示未送出。回執已存但回覆遺失時只核對原紀錄。已知尚未派送的取消或逾時走既有狀態路徑。
4. 授權撤銷、來源變更、版本漂移、供應商錯誤、連線失敗、取消或到期，立即停止給該連線新的待辦。已領取項目依既有對帳與取消契約處理。清理在 finally 完成，涵蓋取消、逾時及例外。若仍無法確認子程序結束，輸出明確診斷。
5. 遇批次限制時回報原因及可用入口。系統不自動改走單次，不改用別的來源。關閉批次設定只停止新批次。既有 Run、授權、完成回執和待辦可讀，無資料遷移。

| 情況 | 代碼／顯示 |
|---|---|
| 工具合約或來源在派送前改變 | 建議用 HOST_TOOL_CONTRACT_CHANGED 表達原因，沿既有 REBIND_REQUIRED 路線提供可做的下一步。兼容已依賴原錯誤外框的呼叫端，新增診斷原因欄位。 |
| 來源不可達且尚未領取 | CAPABILITY_UNAVAILABLE，提示檢查本機工具準備及連線。 |
| 資格、權限與清單不符 | 現有 PERMISSION_DENIED 或驗證錯誤。逐項點明拒絕原因，整批零領取。 |
| 已領取且執行結果不明 | RECONCILE_REQUIRED，保留原識別、只可查原回執。 |
| ToolAnything 具名輸出不符 | 沿用現有工具結果失敗路徑，記錄遮罩後的輸出埠名稱及結果分類，後項未送出。 |

### 任務模型、資訊分類與內容審核

| 目標層級 | 使用者行為 | 何時顯示或延後 |
|---|---|---|
| 唯一主目標／action-critical | 確認本批有哪些已就緒待辦，明示執行 | 必顯。預覽中的主操作只指向目前這一批。 |
| 次目標／status-feedback | 查進度及結果摘要 | 必顯本批狀態和已完成筆數。逐項回執附在穩定 JSON 及既有查詢。 |
| 低頻／reference、audit/history | 查來源版本、雜湊、計時及原回執 | 預設省去細節。遇版本審查或需要對帳時走診斷及原狀態入口。 |
| 罕見／exception-handling | 版本漂移、授權撤銷、斷線與重綁 | 只在對應錯誤顯示原因與下一步。預設摘要省略完整參數、私人路徑及堆疊。 |

首屏 must-see-now 為來源顯示名、筆數、狀態及唯一下一步。next-step-only 為預覽完成後的執行方式，避免提早呈現不可用操作。error-only 在需處置時呈現阻擋。on-demand-reference 可用既有 status 與診斷索引查看端點細節、收據及時間。keep-off-first-viewport 的秘密與原始參數也排除在預設紀錄外。

### 狀態、介面與事件

| 狀態 | 觸發與顯示 | 下一步與退出 |
|---|---|---|
| empty / editing | 清單未提供或正在選取。顯示「選擇同一工作的待辦」；略過回執與效能資訊。 | 送預覽後 validating。 |
| validating / ready | 檢查清單。通過時顯示筆數、來源及唯一執行指示。 | 以同版雜湊執行，或編輯後重新預覽。 |
| running | 顯示「處理中 X/Y」。每筆狀態以遮罩事件輸出。 | 批次關閉後 completed / partial / blocked。 |
| blocked / partial | 顯示第一個阻擋、已完成及未送出數。 | 提示查原回執、重驗或選擇剩餘待辦。 |
| completed | 顯示已完成筆數，既有入口讀取 Run 與成果。 | 查結果或為新一批重新預覽。 |

![批次預覽、執行與停止後的文字介面](dispatch-flow.svg)

介面採現有終端與對話工具的專業文字交互，一次顯示一個主操作、狀態與次要摘要。示意用深藍文字、淡藍資訊區、白底及琥珀阻擋提示，文字本身也能區別狀態。正式機器輸出維持純 JSON，不依賴色彩呈現。採同一流程三步顯示，讀取清單 → 預覽 → 執行與查結果。檔案清單僅由本機讀取，預覽只列待辦與可見來源。本期無圖像上傳或縮放操作。沒有新增 LLM 生成，既有模型輸出繼續逐段串流。

| 呈現動作 | 對應入口 | 事件與欄位 |
|---|---|---|
| 選取及預覽 | host-dispatch-batch 預覽 | batch.previewed，工作區不透明參照、筆數、狀態。 |
| 執行與顯示進度 | host-dispatch-batch 執行 | batch.started、batch.item_settled，批次參照、項目序號、狀態、耗時、送出與否。 |
| 停止或完成 | CLI 最終摘要，原 workflow-task 查詢 | batch.closed，開啟程序數、完成／阻擋／未送出筆數、耗時、遮罩錯誤與原回執參照。 |

批次由本機前景命令觸發。進度事件走 stderr 或既有事件管道，stdout 最終只留一個結果。資料以本機紀錄為限，無新遙測外送。運行中視窗關閉後，從原 session 的待辦及回執恢復。重開一批只建立新預覽，既有成果與回執仍可查。

### 非功能需求與效能驗證

- 鎖定組合依現有 uv／CPython 管理，安裝與工具呼叫分開。工作流派送不能觸發相依下載。基準與候選使用同一版 ToolAnything、同一組已安裝工作流、相同權限與相同本機資料。
- 安全負例在隔離工作區觸發。每項輸出驗證結果、領取狀態及可回查回執是性能樣本的必要條件。有效樣本須一致通過正確性驗證。
- Windows 與 WSL 原生檔案系統各做至少 30 組正式配對，另外各做 10 組 A/A。每組五個同一 session 且已就緒的獨立工具待辦。A 在同一程序逐項走現有單次派送，B 走新批次。兩組每個項目都現場驗證契約，領取並保存同形狀的逐項回執。
- 每組記錄 monotonic wall time、實際子程序 starts、成功工具呼叫數、收據數及清理狀態，從首項派送前到最後回執和子程序關閉。每組五項的正向樣本要求 A 啟動五次，B 啟動一次，各五次呼叫、五份回執。兩個順序交替執行，暖機兩組另存，A/A 若同型兩臂 p50 或 p95 比值落在 0.9–1.1 之外視為噪音超標。保留全數樣本與失敗事件。p50 使用中位數，p95 用 nearest-rank。
- 建議首版效能門檻。兩平台分別要求 B 的 p50 ≤ A 的 75%，p95 ≤ A 的 110%。另以同平台舊版與候選單次入口各至少 30 次配對確認 p95 ≤ 舊版的 110%。任何正向完整性失敗或證據不足，批次功能停在未放行狀態；基礎接入可按其獨立證據驗收。批次設定仍由操作者明示開啟。
- 已觀察值只當作基線線索。Windows 10 組隔離 MCP 探針每批五次，重開中位數 8,342 ms、重用 1,597 ms，逐對改善中位數 80.2%，由 50 次啟動降到 10 次且各 50 次呼叫。既有正式入口另實派送五次，觀察到五次啟動，派送中位數 3,096 ms。兩組量測範圍不同。沒有產品批次、外部網路或費用改善的實測宣稱。

### 驗收條件及測試矩陣

| 識別 | 機械驗收條件 | 測例與證據 |
|---|---|---|
| AC-01 | 明示授權項目可經清冊、資格、安裝、已安裝 Run 實際呼叫 | 合成 CSV 回傳 2 列、2 欄、標頭 name 和 qty。CLI 與 Run 結果對帳。其他工具未納入既有清冊。 |
| AC-02 | 單次現場核對與具名輸出一致 | 改 schema、版本、來源或撤權皆截斷。診斷能分開變更與連線故障，零 tools/call。正常輸出回執與重送可查。 |
| AC-03 | 只接受符合資格的預覽與執行 | 測同一來源的 2、5、16 項，另測 0、1、17 項、重複、16 KiB 超量、混來源、跨工作、變更順序或過時雜湊。拒絕時無領取與呼叫。 |
| AC-04 | 並行領取維持原操作至多一次發送 | 同時使用單次及批次選同一 task。驗證競態下只發送一次，重送讀回執。測撤權後下一項與中途 schema 漂移。 |
| AC-05 | 失敗時保有已完成、待對帳與未送出狀態 | 第三項前斷線、第 3 項送出後斷線、回執落地後中斷、取消與子程序退出。檢查第三至第五項的狀態、孤兒程序數與回執。 |
| AC-06 | 正式效能門檻與單次回歸達標 | 同候選 Windows／WSL 配對、A/A、原始樣本、規定統計與放行決定可重算。 |
| AC-07 | 關閉與相容策略有效 | 關閉批次後原入口仍可完成新的與未領取的待辦。原 Run 與回執在候選回退後可讀。驗證既有動態工具、資料契約與發行整包回歸。 |

### Gherkin

~~~gherkin
Scenario: 同一來源的五個待辦完成
  Given 五個待辦都已就緒、屬同一工作且允許批次
  When 操作者依同版預覽執行
  Then 一個 stdio 子程序會逐項重新驗證
  And 產生五項具名結果與五份既有回執
  And 批次返回前關閉該子程序

Scenario: 第三項送出後連線中斷
  Given 第一與第二項的結果已保存
  When 第三項送出後連線中斷且作業結果不明
  Then 第三項保留原待辦識別進入待對帳
  And 第四與第五項保持未送出
  And 同一批次不重送第三項
~~~

### 風險、極端情況與延伸

等候人工核准或因流程相依尚未就緒的節點不進本批，使用既有權限流程後再選取。任何命令路徑、授權對映、版本或私人成品都只能從信任設定或實際結果取得。工具自述不能提升權限。多路由同名、未結束的列舉、巢狀超限資料、輸出中斷和非 ASCII 路徑列入負例，保留最小遮罩證據。工具版本若要求更重相依，放在獨立環境驗證。待首版數據確認，後續才評估跨依賴步驟的有界重用及更大型負載；其接線方式與資格另提。

### 來源與證據

外部來源查證日期為 2026-12-03。

- [MCP 傳輸規格](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)
- [OpenAI Agents SDK stdio 生命週期](https://openai.github.io/openai-agents-python/mcp/#4-stdio-mcp-servers)
- [MCP Python SDK 範例](https://github.com/modelcontextprotocol/python-sdk/blob/main/examples/clients/simple-chatbot/mcp_simple_chatbot/main.py#L1127)
- [ToolAnything 固定原始碼](https://github.com/AllanYiin/ToolAnything/tree/16b9f0f9eb6947540a54594a148f1cd32860e287)
- [現有派送契約](../../../flow_base/docs/blueprint-install.md#六種綁定的驗證與執行)、[既有派送實作](../../../flow_base/src/flow_base/adapters/host_dispatch.py)、[動態工作流工具規格](../cache-aware-dynamic-tools/technical.md)
- Windows 本機收據索引為 toolanything-poc/r-10b457c4/summary.json 與 toolanything-poc/b-cebf441f/summary.json。實作階段重跑並保存不含私人路徑的正式證據。
