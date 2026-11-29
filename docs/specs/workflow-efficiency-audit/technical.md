# 規格整理 v 1.2.0

## 技術規格文件

| 項目 | 決策 |
| --- | --- |
| 產品 | RoutineKeel 工作流效率與修正 |
| 狀態 | 可供開發審閱的規格。第一版修正深度已於 2026-11-27 確認 |
| 已確認行為 | 底座自動準備可安全試做的候選並完成隔離驗證。正式採用須由使用者確認 |
| 基準 | 本機原始碼 1800fc7。附件以 fc69b83 為原始盤點基準 |
| 對照 | [117 條規則與首交階段](rule-matrix.md) · [白話規格](user.md) · [分階段開發計畫](implementation-plan.md) · [規格查核](verification.md) |

### 背景、目標與開發範圍

維護者能從藍圖或已安裝版本開始，查出可疑工作量與可驗證的浪費，看到具體步驟、用量涵蓋範圍及可採取的修正。在同一工作中準備候選並重跑固定案例。候選通過必要品質、資料與授權條件後，使用者可查看差異、採用或保留原版。

第一版交付傳統 Python Adapter 與 Graph 的共同收據、檢核、止損和兩條候選修正路徑。GPU 路徑在已配置環境嘗試合法綁定，100 筆路徑將已知同權限項目交給本機批次 Adapter。Stage 0–3 先啟用 27 條規則。Stage 4 的四個切片交付其餘 90 條，依目標環境可取得的證據判定。規則索引可列出尚未啟用或資料不足的規則。每條規則只有一個首交階段，可在之後階段補候選與覆蓋。

支援現有本機 Python、uv、SQLite、FileLock、CLI、MCP stdio 和可另啟的既有 Worker。工程邊界維持底座通用、流程包持有業務規格與演算法、Studio 設計資料獨立。介面為 Studio／宿主對話及 CLI，仍可使用工作流既有預覽。外部資料送出、付費操作、新元件安裝、正式採用和工作流業務規則變更依既有授權處理。工具回應、附件與模型文字只提供資料。候選輸入與處置必須由現有結構化契約驗證。

### 使用者與任務模型

| 角色 | 任務 | 完成條件 |
| --- | --- | --- |
| 工作流維護者 | 查明瓶頸、準備及檢視修正 | 可從發現定位到原版本、Run、步驟與證據 |
| 工作流操作者 | 確認要續作、採用、保留或回復 | 看得到品質、成本、資料去向、剩餘限制與回復點 |
| QA／發行維護者 | 重播案例、比對可重現證據 | 可重跑的平台矩陣、固定輸入、規則版本、差異及回滾證據齊備 |

| 層級 | 使用者目標 | 起始回覆 |
| --- | --- | --- |
| 唯一主目標 | 確定目前這項發現的下一步 | 顯示主操作及其依據 |
| 次目標 | 查看同一 Run 其他發現及涵蓋範圍 | 一行摘要 |
| 低頻目標 | 查來源、用量欄位或調整例外 | 展開證據、要求變更 |
| 罕見目標 | 處理不明外部副作用、回復採用 | 對應狀態提供 |

### 系統說明與模組架構

[模組與資料流 SVG](architecture.svg)

| 現有接點 | 現況 | 本規格補強 |
| --- | --- | --- |
| [WorkflowService](../../../flow_base/src/flow_base/core/service.py)、[傳統引擎](../../../flow_base/src/flow_base/engine.py) | CLI／MCP 共用服務與執行狀態。傳統引擎有 Step 紀錄和快取 | 共用收據收集與檢核查詢。傳統路徑保留原事件和輸出 |
| [Flight Recorder](../../../flow_base/docs/event-trace.md)、[UsageMeter](../../../flow_base/src/flow_base/usage.py)、[Codex 用量](../../../flow_base/src/flow_base/codex_tokens.py) | 保持白名單、遮罩及既有摘要。Codex Session 差值有歸屬限制 | 用量收據保存涵蓋、請求層級、正規化版本和事件去重 |
| [直接呼叫 Ledger](../../../flow_base/src/flow_base/llm.py)、[Graph 模型額度](../../../flow_base/src/flow_base/graph/model_budget.py)、[Graph 工具回合](../../../flow_base/src/flow_base/graph/tool_calls.py) | 各自已有額度或工具派送資料，接管範圍不同 | 受控的請求接同一跨程序預留介面，覆蓋逐層重試及不明回執 |
| [Graph 迭代](../../../flow_base/src/flow_base/graph/iterations.py)、[資格驗證](../../../flow_base/src/flow_base/graph/qualification.py) | 工作量限制、實裝綁定及環境指紋 | 將宣告、資格探測及正式執行裝置分開保存。檢查放大界線 |
| [藍圖初檢與試做](../../../flow_base/docs/blueprint-install.md)、[版本演進](../../../flow_base/docs/workflow-evolution.md) | 新流程有同一 work_id 續補，既有流程有 compare、activate、rollback | 將效率發現連至既有提案與驗證。效能比較補上配對條件與量測收據 |
| [字幕 Worker](../../../workflows/FLOW_課程影片產生字幕/src/ai_flow01/worker.py) | Graph ZIP 路徑按段更新定長進度摘要。傳統路徑仍序列化累積區段進度 | 分別量測。只有符合實測與資料相容的候選可進入比較 |

建議新增 flow_base/src/flow_base/efficiency/，內含 evidence.py、rules.py、assessment.py、comparison.py。evidence 接收已遮罩且具型別的收據。rules 與 assessment 依政策與證據產生可重跑判定。comparison 組合現有試做和測量；採用及回復交由原服務。具 Adapter 或 IR 相容影響才增加 flow_base/components/workflow_contracts/src/routinekeel_contracts/efficiency.py，採選用欄位。底座的 storage/migrations 只存需要交易或查詢的狀態。workflow_studio/src/workflow_studio/conversation/ 透過公開服務展示狀態及確認。領域適配與測具留在 workflows/ 或 capability_packs/。專項測試置 tests/test_efficiency_*.py、tests/studio/，流程測試置各套件 tests/。發行仍使用 tools/release.py。新增檔名及介面都屬開發提案，由 Stage 0 核對相近實作後最小化。

### 從檢核到採用

1. 初檢使用目前藍圖、manifest、Graph 或 Adapter 宣告取得工作量上界、裝置與工具位置。未知動態展開保存待觀測。檢核讀取操作無網路、試做、安裝和外部執行副作用。必要契約仍走原本的驗證。
2. 目標 Worker 的資格測試保存設備與後端、模型與設定指紋、代表輸入、實際完成證據及時間。實際 Run 保存各 Step 或節點當次收據。已完全重用的步驟連到舊收據，當次推論量可歸零，裝置執行檢查為不適用。
3. 檢查派送時已生效的硬額度、裝置需求與資料範圍。可拒絕時先停止受影響操作，保全檢查點與未結算記錄；既有流程繼續遵守其原始錯誤契約。
4. 報告先列阻礙、最有證據的發現與待觀測項。能以具名動作修正時，由底座生成候選、執行安全的隔離試做，再對照目前版本。需要語義或技術取捨時由宿主補提案與獨立案例。模型可見文字採 Streaming，執行候選前核對結構、版本與授權。
5. 顯示原版本與候選的內容指紋、品質結果、適用平台、代價與資料範圍。接既有版本採用預覽，保存使用者實際確認與對應版本。回滾復確認更新紀錄、版本和原成果；成本或外送等既成副作用保留紀錄並循原系統查核。
6. 新安裝依原流程可選 observe_runtime。必要驗證與隔離載入仍須通過；沒有實跑的效率規則列待觀測。改版採用需要此次候選專屬比較，舊試做不提供換綁或修正採用授權。

### 規則、裁決及修正策略

每條規則記錄 rule_id、rule_version、適用路徑、探測時點、所需證據、決策條件、預設處置、測試例與修正權限。每次評估固化政策版本、證據截止點與對象指紋。判定為 pass、warning、needs_evidence、not_applicable、blocked 或 waived。disabled／not_implemented 是規則啟用狀態，與執行判定獨立。證據至少區分 static、synthetic、target_qualification、runtime、reconciled_receipt。欄位可附多種來源，作用域與對象須吻合。單靠設備清單、utilization、靜態迴圈或合成回應只能提出線索。

| 門檻 | 判定及動作 |
| --- | --- |
| 契約 | 使用者與硬性藍圖政策優先。明確違反時回報 affected_scope、錯誤代碼及續作指令。未知硬性前提沿既有 required／fail-closed 路徑 |
| 結構 | 初版對同節點連續 3 次同型已知獨立派工提出批次候選線索。校準前不得以此觸發硬擋或宣稱節省。含人審、語義依賴、不同授權、未知副作用保留關口 |
| 量測 | 比對同一輸入／級距、候選以外的配置、權限、平台、模型與快取狀態。至少 5 組配對樣本是初始工程門檻。以配對中位差大於該切片預先設定的絕對、相對與實測噪音界線為達標，Stage 0 針對場景校準並保存門檻。覆蓋不足不計改善率 |
| 缺證 | 保留缺少欄位、未觀測範圍與下一個取證行動。允許用已知小計。僅在可證明某範圍未發送請求時填零 |

候選生成限具名、已驗證的變更及既有試做流程。第一版具名動作為「重驗已配置綁定」及「採用既有已驗證的本機批次 Adapter」。底座可建置未安裝候選、使用核准範圍內代表輸入、執行必要比較。安裝驅動、修改私有環境、改外部目的地、提額、變更品質或跳過人審均須循原治理。無可行本機工具時，以原 work_id 提供具體缺口與相符候選方案。自動比較每個 repair 最多兩輪，受既有更低成本及時間限制；相同變更指紋拒絕重跑，外部結果不明時查原請求回執。付費或寫入會用核准的替身、唯讀測具，或具備安全重播證據的環境。替身結果只覆蓋所測契約。

### 核心資料模型與生命週期

| 實體 | 必要欄位或引用 | 建立與變更規則 |
| --- | --- | --- |
| EfficiencyEvidence | evidence_id、schema_version、source、scope、run_id／work_id、flow_revision、node_path、attempt_id、event_id、span_id／parent_span_id、execution_fingerprint、recorded_at、coverage | 附加式。重播以來源與事件辨識碼去重。修訂附 supersedes，舊紀錄保留 |
| UsageReceipt | request_key、parent_request_key、source_scope、provider、model_version、units、currency、amount、estimate_bounds、normalizer_version、pricing_version、coverage、settlement_state | 保留原始欄位名稱與計量數值，原始提示或回覆內容不納入。支援增量、累計、最終、晚到、更正並保持修訂軌跡 |
| Assessment／Finding | assessment_id、target_snapshot、policy_version、evidence_watermark、rule_id、subject_ref、severity、verdict、coverage、missing_fields、next_action | 查詢可重建或以不可變報告保存。跑新證據或改政策產生新評估，舊報告可依工作區既有保留機制封存 |
| Reservation | request_key、scope_ids、unit、ceiling、status、external_ref、expires_at、settled_amount、version | SQLite 交易認領及變更。送出前認領；有可核對的釋放或結算證據才釋放。未結清不可清除 |
| Repair／Comparison | repair_id、origin_work_id 或 run_id、finding_ref、proposal_ref、old／new 指紋、case_pack、change_scope、quality_result、usage_deltas、environment、decision_ref、rollback_ref | 沿既有提案建立。以 expected_revision 做版本核對，工作可繼續。採用、拒絕、回復與封存保存事件 |
| Waiver | rule_id／version、node_path、scope、reason、owner、expires_at、invalidating_fingerprints | 限定特定版本、步驟或環境。撤回與到期留痕。契約條件不能用效率例外豁免 |

資料儲存使用現有 work、Run、Artifact 和事件識別及位置。交易預留與決策保留獨立記錄，事件摘要使用 Flight Recorder；較大報告及明細可作本機 Artifact，公開索引只保存白名單欄位。完整性需可由資料重新建報告。新紀錄預設繼承工作區保留政策，原始採樣預設最多 30 日，活躍對帳、採用核准或回復證據例外保留。明細刪除限既有 GC 可清範圍且不破壞保留證據。UI 離開後可依識別碼回到同一工作。重新開始另建評估，先前紀錄可查。遷移有舊包回歸、SQLite 備份、還原檢查與相符 wheel。開始遷移或回復前先核對未清額度及外部目的地狀態。

裝置欄位含 requested、selected、observed、backend、precision、verification_scope、fallback_reason、cache_outcome、historical_evidence_ref。時間分排隊、啟動、首個可用結果、裝置完成、外部等待與端到端，以單調時間計算程序內經過時間。跨程序關聯用 span／父項與時間來源，不加總重疊的牆鐘時間。使用量分工具提交、邏輯操作、推論項目、內部執行批次與供應商請求。Token 各保留輸入、輸出及可取得的推理與快取讀寫子項。正規化器依供應商定義包含關係，禁止把子項再次加總。金額只合計同幣別及同一歸屬範圍；本機運算及按張、秒、頁的服務保留原單位。工作區總額、單 Run 和併發額度未設定時保持原有行為。

預留狀態為 reserved → sent → settled 或 reconcile_required → settled／released。可證明未送出才從 reserved 釋放。Worker 當機、取消、逾時會異步核對原請求；只有在結果明確且具安全重試條件時才能建新 attempt。可走硬上限的介面必須能在送出前界定輸入、輸出上界及報價版本，並原子檢查所有作用域。若能力不透明且無法證明硬額度，該作用域拒絕這次派送，保留其他可做項目。任何已接納的晚到超額收據保留實值並停後續工作，不回寫成估算上限。外部提供者若未保證某欄位上界，報告要顯示硬限制覆蓋範圍。

### 主要介面、事件與背景工作

| 操作 | 入口／輸入 | 結果或狀態 |
| --- | --- | --- |
| 顯示檢核 | 建議 CLI efficiency inspect --run ID 或 --work ID，對應 MCP efficiency_inspect。可指定流程修訂、規則篩選及頁面 | 唯讀，回傳 evidence_watermark、涵蓋、各判定數、finding_ref 與 next_action |
| 開始修正 | 既有 blueprint_completion 或 workflow_evolution，附 finding_ref、預期版本、request_id、案例範圍 | 建立或續讀原提案，回傳工作識別碼、候選指紋和可執行下一步 |
| 查看試做與比較 | 既有 get／compare，案例及輸入指紋、證據版本 | 校驗既有試做及品質結果。回傳同範圍基線、候選、遺漏與是否可採用 |
| 正式採用與回復 | 既有 activate／rollback，準備版本、使用者實際回覆、範圍指紋 | 檢查同版本與授權，保留操作回執和新舊版本關聯 |
| 例外與對帳 | 維護者依具名操作提供規則範圍、原因及期限，或原請求與收據引用 | 例外附加式變更，重驗時核對。對帳可重複提交同一回執而不雙記 |

介面命名為候選，Stage 0 核對既有公開入口後確定。CLI 文字與 JSON、MCP 及宿主對應同一資料。非同步提交回傳既有工作識別碼後可重連查狀態。收集由自然的執行生命週期觸發，重掃、比較及取證沿既有 CLI 或 Worker，底座無常駐服務。實際事件包括 efficiency_evidence_observed、efficiency_assessed、budget_reserved／reconciled、comparison_finished、repair_ready_for_decision。最小內容限受控 ID、來源、規則版本、指紋、狀態與耗時計量。沿原錯誤格式提供錯誤碼、affected_scope、可重試性、來源引用及處置。使用者通知只依真實進度、阻礙或完成事件。宿主串流模型修正說明，結構化評估於接到有效記錄時更新；工具輪詢依既有邊界停止。取消保留已完成證據及待核對欄位。

### 宿主資訊分類與 content audit

[宿主回覆示意 SVG](host-review.svg)。介面沿用專業工具風格，白色背景、深藍文字、灰藍摘要和單一藍色強調。阻礙以文字標籤附原因。純文字呈現維持同順序與可讀標籤。按「檢核 → 試做 → 比較及採用」分步揭露，全程首屏一個主要操作、一個狀態區及一個次要摘要。對話已提供的檔案或 Artifact 可沿原入口預覽，媒體維持比例。新增功能使用既有來源引用。若宿主沒有附件可視能力，提供可開啟本機路徑及限制。

| 資訊或控制 | 分類／content audit | 首屏與頻率 | 延後理由、觸發及容器 |
| --- | --- | --- | --- |
| 本次發現與下一步 | action-critical／must-see-now | 是，高 | 主要操作區，展開後仍保留原範圍 |
| 試做狀態與完成計數 | status-feedback／must-see-now | 有工作時，高 | 以事件更新狀態列 |
| 變更差異與品質 | decision-supporting／next-step-only | 有候選可比時，高 | 細節須等資格結果。比較步驟顯示同範圍數值及核對結果 |
| 無法取得的收據與否決原因 | exception-handling／error-only | 僅阻礙時，中 | 按具體錯誤顯示下一步，細節在狀態區 |
| 逐項收據、分布和全部規則 | reference／on-demand-reference | 否，中 | 使用者指定節點或要求證據時展開本機報告 |
| 版本歷史、原回執、回復 | audit/history／keep-off-first-viewport | 否，低 | 已採用後或明確查詢時顯示歷史面板／文字子節 |

| 狀態及進入條件 | 顯示 | 隱藏 | 主要操作與退出 |
| --- | --- | --- | --- |
| 尚無評估，已收到藍圖／Run 引用 | 作用範圍、可取證欄位 | 候選、採用 | 查看檢核；收到評估 |
| 有發現，已有靜態或執行證據 | 重要發現、來源及涵蓋範圍 | 詳細記錄、採用 | 查看下一步；開始試做或待取證 |
| 試做或比較進行中 | 實際完成數、階段、取消方式 | 採用 | 查看進度；成功、失敗或取消 |
| 比較者可採用，具有效候選 | 變更、品質、實測、代價與回復 | 其他候選原始明細 | 確認採用；已保存實際回覆並執行 |
| 阻礙，硬前提失敗或缺授權 | 受影響範圍與修復／對帳方式 | 採用 | 查核證據或回到原提案；重新驗證 |
| 已採用／已回復 | 活躍版、來源版及既有產物 | 候選派送 | 查看生效回執；可查歷史或另建檢核 |

元件映射為檢核摘要 → inspect，候選追蹤列 → 原工作 get，差異面板 → compare，確認文字 → activate，版本歷史 → get／rollback。留存 scope、repair_id、已展示章節及使用者原文。恢復時核對版本後重新顯示主操作。鍵盤透過既有宿主或 CLI 完成所有路徑，狀態可由純文字與 JSON 還原。

### 驗收標準與量測設計

| 達成項 | 主要指標 | 護欄及完成證據 |
| --- | --- | --- |
| G1 找到問題並可追證 | 117 個 ID 均具階段、證據、驗收及處置，所有已啟用規則可追到原 Run 和版本 | 負例不報錯。缺收據顯示未知。已知零必須有覆蓋證明 |
| G2 修正可重現 | 同樣案例能比較原版與候選，100 筆案例精準保存 ID、原序及逐項結果 | 100 次宿主派工變 1 次時，仍分報外部請求與實際用量。品質、權限與人工關口全通過 |
| G3 可靠採用與回復 | CLI／MCP 決策一致，能驗證憑證缺件、晚到、進程故障、併發與回復 | 已明示的 GPU 失配、超過硬上限的送出、不明外部呼叫重送及過期採用分別有阻擋測試 |
| G4 檢核本身成本可接受 | 初始提案為同樣負載、5 組交錯配對冷暖量測，輕量收集端到端中位額外成本不超過 5% 或 50 ms，取較寬者。各基線環境先校準再凍結 | 監控體積、保留期限、遮罩、分位數樣本數獨立呈現。合成結果不得當正式節省 |

節省率只在基線大於零且比較覆蓋一致時報告，採 (基線 − 候選)／基線。每個合格交付的成本涵蓋失敗、取消、重試、暖機、修正；人工時間另列，分母為零顯示不可計。GPU 量測等裝置完成或使用可信裝置事件。端到端、分段、首個輸出、冷暖及輸入級距分報。樣本不足時報觀測值及數量，不寫尾端延遲結論。品質使用固定、缺陷、獨立案例，確定性輸出核對等值，字幕保持時間、語言、准入標準及真人聽審。品質標準在讀候選結果前固化。

| 附件案例 | 測試配置及預期 | 首次主驗收 |
| --- | --- | --- |
| 01 | 目標 Worker 正式 CPU 路徑違反 GPU 契約，保留失配收據與檢查點，停止後續受影響工作 | 2 |
| 02 | 明選 CPU、純複製、全命中，各回符合或不適用，原入口可用 | 1 |
| 03 | GPU 不可見、後端不相容、裝置未知；允許與禁止 CPU 回落分支都覆蓋 | 2 |
| 04 | ASR／分離各有收據，部分命中能對上歷史出處 | 1 |
| 05 | 0／1／100 項；空輸入、小輸入與 100 筆提交均符合契約，100 個 ID 原序可對應 | 3 |
| 06 | 本機批次內 100 個外部模型請求與第三方不透明版本，核對分項及未知歸屬 | 3 |
| 07 | 逐筆語義、人審、授權差異及外部寫入保留關口 | 3 |
| 08 | 98 成功、2 安全重試僅補兩筆，遠端不明先對帳 | 3 |
| 09 | Session 混入其他 Run、串流重放、遲到與缺件，驗證去重、未知及可歸屬小計 | 1 |
| 10 | 兩 Worker 競爭最後額度，檢查 SDK 與節點重試，對照實際發送數 | 2 |
| 11 | 不影響結果的 run_id／閒置顯存改變仍重用，內容、提示、權限與模型變化正確失效 | 4B |
| 12 | 中途取消、Worker 當機、外部可能執行，恢復時保留進度及原請求 | 5 |
| 13 | 長短輸入、混批、低顯存與慢 I/O，定位 OOM、耗時與資源上界 | 4A |
| 14 | 較快候選漏字幕、錯時間碼、重複 ID 或跳審，候選比較失敗，原版本及交付可用 | 3 |
| 15 | 舊流程缺欄位、環境只有 CPU／合成，必要驗證維持，正式改善留待觀測 | 5 |
| 16 | 兩條字幕路徑分別跑 N／2N、冷暖與故障注入。確認寫入量、恢復成果與檢核開銷 | 4B |

### 邊界、濫用與回退

| 情況 | 系統反應 |
| --- | --- |
| 同請求 ID 不同內容或偽造低用量、裝置證據 | 檢查提供者與範圍、request_key 與請求指紋。衝突留對帳待辦。未受信來源無法改預留或採用權限 |
| Host Session 跨 Run 或 SDK 只給累計 | 世代變動切斷差值；不能歸屬的部分留在 Session 層。相同收據最終值覆蓋增量的推算結果 |
| 候選從本機切雲端、修改案例或繼承舊授權 | 採用前重驗資料、內容、範圍指紋與權限。差異導致候選驗收或確認失效 |
| 維護者反覆建立同一修正 | 以變更與資料指紋重用相符結果，保留每次決策與來源。重試受兩輪、時間、額度及政策作用域限制 |
| 缺原生平台、GPU、供應商實收或私人長片 | 可用無副作用測具驗主要契約。目標平台實跑、實收與真實長片按範圍標示待驗 |
| 遷移中斷、報告缺失、已採用後回復 | 原作業識別可查。交易未完成採原版，已完成依原更新紀錄回復。保留採用後產物及對帳軌跡 |

外部查核日期為 2026-11-27。Claude 的程式化工具呼叫用於比對宿主與工具側處理邊界。Temporal 用於比對重試所有權、永久失敗與冪等處理。RoutineKeel 對應到本機既有機制。 [Claude Platform 文件](https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling) · [Temporal 原始碼](https://github.com/temporalio/temporal) · [Temporal 錯誤處理](https://github.com/temporalio/documentation/blob/main/docs/best-practices/error-handling.mdx)
