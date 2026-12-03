# 規格整理 v 1.2.0

## 技術規格文件

### 假設、目標與範圍

RoutineKeel 將已驗證、已安裝且在本工作區啟用的工作流投影為可探索、可驗證及可呼叫的工具。這項能力先透過 Dynamic MCP 交付，Codex 與 Claude Code 都是必驗收的產品宿主。編譯、登錄、資格判定、入列、執行與正式成果仍由 `flow_base` 持有，繼續使用本機 Python、uv、SQLite、FileLock 與既有 Worker。

| 原則 | 產品契約 |
| --- | --- |
| Dynamic Registry | 安裝、啟用、更新、停用與回退更新本機能力投影。工作項目階段、資格與授權以執行當下的權威狀態判斷。 |
| Stable Prompt Prefix | 共用 MCP 入口的工具與使用說明順序固定。受管宿主固定初始工具、順序、命名空間和自有系統指示，逐請求比對已送的前綴。既有產品宿主只報可觀測的 MCP 定義或主機提供的證據。 |
| Lazy Tool Discovery | 先查摘要，再讀指定版本的完整契約。只有實際需要且符合範圍的工具可追加到模型。 |
| Append-only Context | 受管請求在安全訊息邊界追加新工具定義，保持已送出的前綴及歷史紀錄，並以不同工具名稱識別不相容版本。 |
| Runtime Authorization | 發現、讀取或載入工具皆不授權執行。提交及不可逆派送各自重驗當下的版本、資格與權限。 |

首批測資使用既有的本機檔案複製流程。規格涵蓋穩定 MCP 入口、可選的具名 MCP 工具清單、Session Tool Snapshot、OpenAI／Anthropic 各一個可測的追加式載入配接器、用量證據及 A/B/C 對照。Codex App Server `dynamicTools` 列在延伸項目，首版發行與驗收不依賴此實驗性入口。模式 B（穩定 MCP 入口）為應用範圍內的預設，模式 C（原生追加載入）需逐宿主取得證據後選用。沿用 `workflow_design`／`workflow_task` 的確認、補強與送交規則。工作流安裝不自動啟用舊有工作流的模型工具曝光。此為本規格採用的保守預設。工具管理介面沿用對話及 CLI，本案不新建桌面 UI 或常駐服務。

### 使用者與衡量目標（G3M）

| 對象 | 任務 | 衡量條件 |
| --- | --- | --- |
| 工作流操作者 | 在 Codex 或 Claude Code 查找、確認、啟動及續查工作 | 兩個宿主均完成 AC-02 與 AC-09。未獲授權的提交、重複派送及未驗收的正式連結各為零。 |
| 工作區管理者 | 啟用特定工作流版本，更新、撤回或回退 | 活躍對話在下一次探索可看到目前清冊。撤權提交完成後的新呼叫一律拒絕，無須等待更新通知。 |
| 維護者與 QA | 判定工具曝光與快取成本是否符合目標 | 測量欄位完整標記來源和覆蓋率。能用同一測資重算三組比較並判定採用。 |

### 前後端模組與目錄

![工具清冊、快照與執行界線](architecture.svg)

```text
flow_base/src/flow_base/
  core/service.py, core/service_execution.py    共用服務及入列閘門，均為既有入口
  dynamic_tools/contracts.py                    由已安裝公開輸入契約產生模型工具定義
  dynamic_tools/registry.py                     版本曝光、查詢、序列與作用域
  dynamic_tools/session.py                      快照、追加序列、對帳與恢復
  adapters/mcp_stdio.py                         既有 MCP 及固定的探索入口
  adapters/mcp_workflow_tools.py                 具名工具清單、協定通知與相同服務路徑
  adapters/prompt_tool_loading.py                宿主能力、兩家受管請求投影與降級
  adapters/host_dispatch.py                      既有外部派送與收據邊界
  efficiency/prompt_cache.py                     供應商用量正規化及診斷
  storage/migrations/                            下一個未使用的相容遷移版本
tests/                                          既有 MCP／佇列測試及功能專項測試
docs/specs/cache-aware-dynamic-tools/             本規格、操作示意與驗收證據
```

檔名為預定位置。開發時先重用既有 `core`、用量與 SQLite 服務。只有公開欄位需供獨立套件消費時才擴充 `workflow_contracts`。Studio 保有設計用的 Tool Catalog，底座登錄只投影可執行的已安裝工作流，兩份目錄不互為權威。MCP 傳輸、模型請求配接與機器可讀的回覆信封皆是邊界層。CLI、固定 MCP 工具及具名工作流工具共用服務，保持正規入口的行為一致。

### 核心流程與功能契約

| ID | 功能 | 規則 |
| --- | --- | --- |
| DT-01 | 編譯合約 | 從已驗證安裝收據、固定工作流版本、公開輸入及輸出宣告生成工具定義。來源以可證明的 manifest／公開輸入契約為準。缺少足夠欄位或宿主不支援的構造時，具名投影回 `TOOL_SCHEMA_UNSUPPORTED`。對應工作流維持原有入口。禁止拿任意 Adapter、套件說明或模型生成的欄位補成可執行契約。 |
| DT-02 | 登錄與探索 | 管理者依版本啟用或停用。每次從安裝權威資料重驗投影。更新、安裝回退及資格失效不自動轉授新版本。按穩定鍵查詢、分頁，只回可揭露的摘要。經選定後才取完整定義與目前阻礙。 |
| DT-03 | 快照與追加 | 建立會話初始快照並保存其合約序列。相同 `tool_ref`＋`schema_sha256` 的重送回原追加紀錄。舊定義留在原位置。未知或已撤回的定義禁止新增。會話轉場、斷線與 compaction 各有重驗點。 |
| DT-04 | 呼叫 | 底座依實際呼叫者、工作區、案件與當前狀態計算 `executable`。先產生計畫及範圍指紋，再對指定計畫入列。回 `execution_id` 與 `receipt_id`。狀態、取消、成果及正式下載沿原服務。 |
| DT-05 | MCP 刷新 | 穩定 MCP 模式維持原工具列表，靠 `search_workflow_tools` 即時發現。具名模式是同一工作區工具集合的獨立、明示啟用設定，舊客戶端維持穩定模式。具名清單版本變更時依協定送通知。 |
| DT-06 | 快取觀測 | 區分本機工具內容、宿主實際傳送內容、供應商快取用量及估算費用。提供可重算的診斷、覆蓋率、回退原因與比較結果。 |

1. 管理者啟用一個已安裝版本。編譯器先預覽工具涵蓋的參數、版本、效果及可見範圍，透過既有可信操作者入口保存啟用決定。既有工作流在原入口仍可照常使用。
2. 宿主建立或恢復工具會話。對話開始時送穩定核心定義。隨工作階段、工作區或資格變動，宿主在有需求時查詢當前清冊。找出候選後取得完整契約，依已證實的能力走具名追加或固定入口。
3. 助理呈現所選版本、使用的素材、目的地及必要確認。當使用者補齊資訊與必要授權後，底座重新預檢。收到已入列收據後可以離開對話，回來依原執行識別續查。
4. 正式案件與正常本機 Run 各依既有服務規則。正式案件只有在品質為 `accepted`、交付為 `published`、工作／Run／成果指紋相符時提供正式下載。帶入舊檔案或成功字串都不改變判定。

### 核心資料、狀態與持久化

| 物件 | 主鍵與欄位 | 建立、讀取、更新及刪除 |
| --- | --- | --- |
| `WorkflowToolContract` | `(workspace_id, tool_ref, contract_rev)`。`workflow_id`、`workflow_version`、`install_sha256`、`display_name`、受控 `description`、`input_schema`、`result_kind`、`effect_class`、`schema_sha256`、`contract_sha256`。 | 安裝後純函式產生，按版本讀。不相容欄位、描述或名稱變更均建立新版。舊版可封存，有關聯收據或快照時只留不可執行的歷史資料。 |
| `ToolExposure` | `(workspace_id, tool_ref, contract_rev)`。`state`、`record_version`、不透明 `actor_ref`、所核對的收據、建立及更新時間。工作區可見成員異動使 `registry_revision` 單調增加。 | 啟用、停用、撤回、移除皆由具權操作者或授權的安裝生命週期事件執行，更新以 compare-and-swap 驗證。已移除用 tombstone。查詢篩掉未啟用或超出範圍者。查詢／續接不會隱式啟用。 |
| `SessionToolSnapshot` | `tool_session_id`，綁定 `workspace_id`、已驗證主體或本機啟動器憑據、有證據的宿主會話參照、策略和能力指紋、`epoch`、`canonical_version`、有序的核心定義與 `base_schema_sha256`。 | 第一次使用建立，唯讀查詢。重新規劃、改宿主、無法對帳或受管 compaction 需要換快照時另開 epoch。工具會話終結只關閉路由，既有案件、Run 與收據可依原權限查回。 |
| `SessionToolAppend` | `(tool_session_id, epoch, seq)`。包含 `tool_ref`、`schema_sha256`、`previous_sha256`、渲染器版本、請求冪等參照、`pending/dispatched/confirmed/rejected` 與宿主證據。 | 唯一序列交易式追加。送出與對帳以單調狀態記錄，舊內容不覆寫。關閉後依保留規則清理可重建的定義，保留必要指紋與收據引用。 |
| `PromptCacheEvidence` | `(source_scope, provider_request_ref)`。關聯 epoch、策略、監測時間、遮罩後的宿主／模型、計量單位、觀察來源與狀態。 | 按來源取得可驗證用量。同一請求的暫態數據收斂至唯一最終紀錄。舊工具會話可重算證據。預設保留明細 30 天與摘要 90 天，切換延用既有更嚴的工作區保留政策。不改動產品 Run 或正式交付史。 |

- `discoverable`、`loaded`、`executable` 是三個獨立觀測值。載入狀態是 `not_loaded`、`pending`、`confirmed` 或 `unknown`。只可憑受管請求或宿主載入回執標為 `confirmed`。送出 MCP `tools/list`、通知、由模型讀取工具描述及收到工具呼叫均不足以證明注入位置。`executable` 以實際案件重新計算，可由 `true` 直接變為 `false`。
- `tool_ref` 對應精確已安裝版本。名稱由可用字元的 slug 加固定雜湊建立並檢查碰撞。定義採 UTF-8、排物件鍵、禁止 NaN、重複鍵及外部 `$ref`，保留有語意的陣列順序。`schema_sha256` 覆蓋單一工具的名稱、描述及輸入契約，`contract_sha256` 再納入工作流、安裝和效果身分。`base_schema_sha256` 對有序核心定義取雜湊。`rendered_prefix_sha256` 僅在能觀察實際送出的有序前綴時產生，覆蓋自有系統指示、工具配置及已鎖定的歷史部分。序列化、模型設定或投影版本改變須另開 epoch。
- 讀取、同版配置恢復與回滾走 SQLite／FileLock 相容策略。分頁用綁工作區、條件、revision 及位置的不透明游標。清冊已變回 `TOOL_CATALOG_CHANGED`，再由第一頁查，避免漏項及重複。新表採附加遷移，升級先備份並做還原演練。快照損毀保持證據並禁止沿原快照送出。
- MCP `session_id` 或呼叫人提供的 `thread_id` 不能證明主體。受管宿主以可信的工作階段映射或啟動器持有的續接憑據恢復。無法證實時開新工具會話。新會話只在經既有案件規則查證後接回原執行，舊工具快照不接管授權。

### 介面、版本及錯誤

新工具在啟用功能的 MCP Profile 註冊固定名稱與固定 JSON Schema，同時提供 CLI 管理與診斷，既有命令不變。讀取介面本身無副作用。共用回應採 `ok/result` 或 `ok/error`，新增錯誤細節保持可選、遮罩並沿用既有錯誤目錄。

| 入口 | 輸入、輸出及邊界 |
| --- | --- |
| MCP `search_workflow_tools` | `{query?, cursor?, limit?}` → `{registry_revision, items:[{tool_ref, title, version, availability}], next_cursor?}`。預設 10 筆、上限 25，查詢上限 128 個 Unicode 字元。排序按固定鍵，摘要不送出路徑、完整參數或授權證據。 |
| MCP `describe_workflow_tool` | `{tool_ref}` → `{contract_sha256, schema_sha256, input_schema, effect_class, blockers}`。資格或授權的查詢結果僅代表當下可見訊息。版本未曝光回通用未找到／不可見回應，避免跨工作區探測。 |
| MCP `plan_workflow_tool` | `{tool_ref, contract_sha256, arguments, case_id?}` → `{execution_spec_hash, scope_sha256, ready, blockers}`，沿用 `PlanRequest`。資料域、工作區檔案、輸出與授權用既有規則，模型不能傳任意新的權力。 |
| MCP `submit_workflow_tool` 或具名 `tools/call` | `{tool_ref, contract_sha256, execution_spec_hash, scope_sha256, arguments, case_id?, repeat?}` → `{execution_id, receipt_id, status, poll_after_ms?}`。具名投影由路由綁定 `tool_ref` 及合約雜湊，輸入含其餘欄位。共用服務在提交時依當下資料重算兩個計畫指紋並比對，操作身分由可信脈絡帶入。`repeat` 須綁定明示重做的原生使用者事件。指紋支持變更偵測，授權仍須另查。缺計畫先提示預檢。 |
| MCP 既有 `get_workflow_status`／成果入口 | 使用 `execution_id` 綁定工作區案件續查。取消、審看、正式下載沿既有入口，保留 `submitted/running/blocked/review/published` 的區別。 |
| CLI `workflow-tools` | `preview`、`list`、`enable`、`disable`、`diagnose`。變更帶版本、`expected_record_version`、既有可信操作者脈絡。診斷可查 `tool_session_id` 與時間區間，預設摘要、JSON 選用。曝光變更不修改發行包。 |

`arguments` 須通過確定的 JSON Schema 子集及底座驗證。首批限制 object、封閉欄位、有限巢狀與長度，明確允許來源、輸出、受管參數。完整契約單筆最大 32 KiB，輸入 64 KiB、深度 16。越界或拒絕映射回 `INVALID_CONFIGURATION`／`TOOL_SCHEMA_UNSUPPORTED`。在需要時採用底座既有的 `RUN_SPEC_MISMATCH`、`REBIND_REQUIRED`、`AUTHORIZATION_REQUIRED`、`WORKFLOW_NOT_READY`。另外定義 `TOOL_CONTRACT_STALE`、`TOOL_CATALOG_CHANGED` 與 `TOOL_SESSION_UNVERIFIED` 的重試行為：重查版本、從第一頁重取、或建立新會話後接回原收據。內容效應未知沿待對帳路徑，避免以重新送出試探。

### 執行授權、競態及恢復

- 由可信宿主或本機入口辨識主體，驗證當下曝光、工作流版本／安裝指紋、Binding Lock／Qualification Receipt、案件範圍、使用者事件、實際素材、目的地與費用授權。對外派送重用已具名的 Provider Executor、回執與現有對帳流程。
- 本機 stdio 使用受管啟動器或現有工作區信任範圍所綁定的主體。驗收可依既有本機工作區權限執行同一檔案複製流程。涉及正式案件、外送、費用或另行確認時，須沿相應的可信使用者事件及權限入口。宿主無法提供時回報受阻並接續原案件。
- 以現有工作區寫入鎖順序銜接曝光更新與可執行操作的領取。份內資料同一鎖／交易見證狀態，實際外部 I/O 在鎖外進行。撤權提交早於領取時，尚未領取的排隊工作不能新派送。已領取的依既有取消與對帳規則，只有回執能說明是否已送出，避免宣稱可以收回已送出的動作。
- 同一且已核准的操作以工作區、案件或已綁定工作 scope、可信 `operation_id` 與 canonical 參數摘要去重。傳輸重試、雙宿主或多訂閱者讀原收據，參數不一致回衝突。明示重做分配新的操作身分並重新查證必要範圍。找不到可信對應時停在查收據，不能用模型自填的 ID 把重送變成新工作。
- 排隊後宿主斷線或串流停止仍由既有 Worker 繼續。以 `execution_id` 回復。中途取消串流僅終止顯示。取消已入列工作依既有取消規則。追加請求已送出但回覆不明時先從供應商續接鏈對帳，重送同一未執行的投影時保持 `seq` 與冪等參照。有執行可能時先查原收據。

### Dynamic MCP、Append-only 載入與宿主能力

| 路徑 | 相容與放行 |
| --- | --- |
| 通用 MCP／模式 B | `mcp-stdio` 優先。固定入口、可跨階段即時更新查詢結果。支援不理會通知的客戶端。正式首版須在 Codex、Claude Code 各實測完整工作流。 |
| Dynamic MCP 具名清單 | 明示啟用的工作區 Profile 依版本輸出具名清單。整個 Profile 具有相同、可重現清單順序。工作階段或授權變動只改呼叫政策。新增、停用或更換已曝光版本使 `tools/list` 的實際 fingerprint 改變時才通知。連線協商舊版時走既有通知，協商 `2026-07-28` 時只在已建立的 `subscriptions/listen` 工具訂閱送通知。刷新失敗保留舊清單視圖並在呼叫時重驗。這個 Profile 適於能力驗證及 A 組比較。是否在活躍模型會話啟用須有宿主證據。 |
| Codex Desktop／CLI | 驗收固定 MCP 入口與對話續查。具名刷新、原生追加及用量欄位各配置 `verified/unavailable/unknown`。未能觀察出站模型請求時一律僅證實 RoutineKeel 控制面。Codex App Server `dynamicTools` 為實驗性選配。一個具名註冊演示不足以證明可在既有對話追加。 |
| Claude Code | 驗收固定 MCP、互動模式、通知遺失與刷新失敗。實際紀錄產品版本、client runtime、協商版本與傳輸。Claude Code 刷新工具清單與 Claude API Inline Tools 分別驗證。 |
| 受管 OpenAI／模式 C | 對支援模型使用 Responses `tool_search` 搭配 client/hosted deferred loading，或把 `additional_tools` 作新輸入項追加。固定初始 tools、角色、歷史項目與排序。每次追加前驗證供應商允許的名稱和 JSON Schema。 |
| 受管 Anthropic／模式 C | 確認模型、API 與 `inline-tools-2026-09-15` 能力，保持至少一個非延遲的固定核心工具。將經驗證的定義放在新的 mid-conversation `system` 訊息之 `tool_addition`，保持初始 `tools` 和先前已送歷史。只有受信任的程式碼可產生這類高權重控制訊息。 |

`HostToolCapabilities` 以 `{product, version, protocol, transport, model, owns_request, supports_append, supports_resume, usage_source, evidence_ref}` 記錄能力與證據。`supports_append` 未查證時以模式 B 執行，新工具仍能在對話內透過固定入口查用。支援 C 時只追加當下選中的工具，提供上限 16 個／epoch 與每次最多 4 個。超出預算依原 Session 繼續走 B，或在下一個已完成 turn 的邊界，以明示的 checkpoint 建新 epoch。若供應商拒絕追加且確認尚未開始操作，同 turn 可切至 B。若是否執行不明，先查原收據。

每個受管 append 以 `base_schema_sha256` 和 `previous_sha256` 驗證順序。送出前比較歷史項與固定前綴的實際投影，前綴改變列入 `tool_schema_mutation_count`，擋下宣稱為 append-only 的請求。宿主不透明時 `rendered_prefix_sha256` 與前綴變動狀態均以 `unknown` 表示。撤權可在支援宿主追加停用訊息，但即時權限仍由底座落實。工作流名稱、描述和參數以資料驗證，排除任意指令、內部路徑與敏感資訊。

來源查證日期為 2026-12-03。Python MCP 套件在本庫固定 `2.3.0`，亦有已安裝的通知方法來源。鎖定 SDK 實際協商及各宿主行為留待探針。 [本庫 MCP 依賴](../../../flow_base/pyproject.toml) · [MCP 工具規格](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/server/tools.mdx) · [Claude Code MCP](https://code.claude.com/docs/en/mcp#dynamic-tool-updates) · [OpenAI Tool Search](https://developers.openai.com/api/docs/guides/tools-tool-search#advanced-usage) · [Claude Inline Tools](https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages#define-tools-in-a-message-beta) · [Codex App Server](https://learn.chatgpt.com/docs/app-server#dynamic-tool-calls-experimental)

### 通知、背景執行與 Prompt Cache 可觀測性

工具清單事件在權威狀態提交後發送，以 revision 去重，200 ms 視窗內的變更合併到最新 revision。具名模式在 MCP 連線生命週期內使用有界事件佇列，可用現有檔案訊號或上限一秒的 revision 讀取發現其他本機程序的提交。傳送失敗記原因並等待客戶端重連／重讀，並行查詢取一致的 revision。無新 Worker 或長駐背景程序。正式執行通知、取消、重試與終端失敗沿既有佇列事件，失敗時回原識別及下一步。避免把入列或輸出串流中斷視為工作完成。

| 欄位／事件 | 採集與定義 |
| --- | --- |
| `input_tokens`、`cached_input_tokens`、`uncached_input_tokens`、`cache_creation_tokens` | OpenAI 從 Responses usage 的 input total 與 `input_tokens_details.cached_tokens` 取數，未命中為總量扣掉 read。Anthropic 總量為 `input_tokens + cache_creation_input_tokens + cache_read_input_tokens`，未命中含 cache write。寫入資料缺欄時保留 `null`，不把缺值轉成零。 |
| `cache_hit_ratio`、`usage_coverage` | 每請求 read／total，total 為零或關鍵欄位缺失時為 `null`。集合比率用同批可驗請求的 `sum(read)/sum(total)`。覆蓋率報有效請求數／全請求數，並報被排除、失敗與未知數。 |
| `tool_schema_tokens`、`tool_schema_hash`、`tool_schema_mutation_count`、`deferred_tool_load_count` | 工具用量附註 `provider_reported`、`estimated` 或 `unavailable`，估算附計數器版。mutation 對照同一 epoch 的實際外送前綴。追加數只計經確認的新項。額外記 base hash、策略、`registry_revision`、`epoch`、是否降級與原因。 |
| `time_to_first_token_ms`、`request_count`、任務成功與工具選擇 | 受管請求由單調時鐘量到第一個可見文字 delta。純工具步驟另記首工具事件時間與無文字狀態。實際產品宿主若沒有相應時間戳，維持未知。使用者可見模型文字必須 Streaming，結構化工具回應完整驗證後才送入列。 |
| `estimated_cache_savings` | 僅在有版本與日期的費率及必要明細下計算。同一輸入總量以未快取價格作對照，減去實際拆分的估算輸入成本，包含已知寫入費用。費率或寫入計價未知回 `null`。實際供應商帳單單列，不以節省估算代替。 |
| `tool.catalog.changed`、`tool.plan.blocked`、`tool.snapshot.created`、`tool.append.*`、`tool.invoke.*` | 使用不透明作用域、版本、序列、收據參照、結果與時間關聯。既有 `codex_tokens.py`、`efficiency/evidence.py`、`host_budget.py` 可提供合用來源。一般輸出、跨工作區及公開產物只帶必要摘要。日誌不收原提示、完整工具參數、素材、金鑰或私人網址。 |

用量口徑依供應商公開欄位，另驗證串流末端、重送與未知值。 [OpenAI Prompt Caching](https://developers.openai.com/api/docs/guides/prompt-caching) · [Anthropic 用量計算](https://platform.claude.com/docs/en/build-with-claude/prompt-caching#tracking-cache-performance) · [RoutineKeel 現有用量收據](../../../flow_base/src/flow_base/efficiency/evidence.py)

### 對話任務模型與資訊分類

| 層級 | 任務 | 首屏 |
| --- | --- | --- |
| 唯一主目標 | 啟動或接續本次使用者選定的工作流 | 顯示目前待做的唯一動作 |
| 次目標 | 確認版本、素材、效果與所需授權 | 只在提交前呈現 |
| 低頻 | 查版本對照、收據、快取與宿主支援 | 按需求查詢 |
| 罕見 | 解決停用、撤權、重新綁定與結果不明 | 對應阻擋時顯示 |

| 資訊 | 分類 | 頻率／時點 | 容器與揭露規則 |
| --- | --- | --- | --- |
| 目前選項、下一步 | `action-critical` | 每階段 | 主訊息最後一行一項動作 |
| 當前版本、素材及外送／費用範圍 | `decision-supporting` | 確認階段 | 摘要段落，確認後只保留可查回引用 |
| 已入列、處理、待驗收、完成 | `status-feedback` | 有狀態轉變 | 既有對話狀態訊息 |
| 停用、授權不足、版本異動、待對帳 | `exception-handling` | 受阻時 | 理由與唯一修復動作同段呈現 |
| 完整契約、宿主版本與效率診斷 | `reference` | 低 | 使用者查「詳細資料」時回單獨訊息，工程人員也能從 CLI 查 |
| 歷史收據、快照與模型請求統計 | `audit/history` | 低 | 以授權的診斷出口查詢。工作流送件前不常駐 |

### 狀態模型與揭露策略

| 狀態 | 進入與離開事件 | 顯示內容 | 隱藏及當前動作 |
| --- | --- | --- | --- |
| `discover` | 新請求／選項失效 → 已選擇契約 | 少量可用候選 | 完整定義與效率統計延後。選擇流程 |
| `preflight` | 已選版本 → 確認或受阻 | 輸入要求及檢查狀態 | 歷史收據延後。補齊輸入或等待檢查 |
| `needs_confirmation` | 有需要本人核准的範圍 → 接受或拒絕 | 本次版本、素材、目的地與必要效果 | 隱藏診斷。確認本次範圍 |
| `blocked` | 資格、授權、版本或未知回執 → 解阻再檢查 | 一個最直接的原因及保留的進度 | 成果下載延後。查原收據、重新預檢或處理指明的先決條件 |
| `accepted_for_run` | 已入列 → 執行完成／失敗或待審 | 原執行識別、當前狀態 | 具名工具定義延後。查進度 |
| `review`／`delivered` | 有候選 → 依正式品質結果審看或交付 | 待審標籤或同工作核准的下載 | 其他 Run 的成果及診斷延後。審看或下載 |

Content audit 的 `must-see-now` 為當前動作與狀態。`next-step-only` 是下一步的目的地、費用及確認範圍，避免在探索前占用主訊息，選定流程且需要確認時出現在內嵌摘要。`error-only` 是阻擋原因及修復，正常情況無需讀，受阻才出現在狀態段落。`on-demand-reference` 是完整契約和工具來源，決定操作時只需摘要，明示查詢才回獨立訊息。`keep-off-first-viewport` 是快照、快取、原始證據，操作時只需處理狀態，維護者從授權診斷查細節。

### 畫面、事件及公開入口對照

沿用宿主原生對話風格與聊天呈現。文件示意採工具型淺色底 `#F1F5F9`、深字 `#172B42`、分隔灰藍 `#D5E0EB`，藍色 `#1459A6` 專用於當前操作。實際宿主主題以文字標籤維持可辨識。每則最多「主要動作、當前狀態、必要摘要」三組，確認及說明分段逐步揭露，不需要新分頁或表單。

![對話操作示意](conversation.svg)

| 對話元件／事件 | 對應入口 | 可觀察結果 |
| --- | --- | --- |
| 搜尋與候選／`tool.search.completed` | `search_workflow_tools` | 呈現候選或「此工作區目前沒有可用流程」 |
| 版本摘要與預檢／`tool.plan.completed` | `describe_workflow_tool`、`plan_workflow_tool` | 顯示就緒、缺少輸入或版本變更 |
| 使用者確認／既有可信原生使用者事件 | 既有正式案件及授權入口 | 與本次範圍指紋對應，不由模型補造 |
| 進度、審看與下載／既有執行與交付事件 | `submit_workflow_tool`、`get_workflow_status`、既有成果入口 | 顯示原收據、待審資料或正式下載 |

恢復使用既有工作識別、`execution_id` 和有證據的工具會話映射。明示「開始新工作」先建立新的互動範圍，先前工作仍可在原範圍續查。畫面只接收使用者許可的摘要。此能力本身無新增上傳或圖片縮放控制。若工作流接收檔案，沿用既有素材預覽與等比顯示規則。

### 非功能需求及量測方式

- 主要用例不新增常駐程序。工作區路徑、鎖與交易都沿原邊界，工作區越界、錯誤綁定、過期版本及未授權呼叫必須安全拒絕。既有 CLI／MCP 無參數既有呼叫、歷史 Run、Artifact、manifest、SQLite 資料及正式回覆保持相容。小型 Registry 索引支援精確版本、穩定分頁與按工作區隔離。
- 本機目標以 250 筆登錄／單頁 25 筆，在 Windows 與 WSL 的非網路測資查詢 p95 ≤200 ms，含 CLI 啟動的時間另列。效能目標為開發規格建議值。收據記機器、資料量與原始數值。錯誤、恢復與雙宿主結果一致性優先於延遲優化。
- A＝分階段更新頂層工具清單，僅限受控實驗。B＝固定 MCP＋動態探索。C＝固定核心＋惰性探索＋追加工具。供應商各自用同版本模型、同一任務順序、同最大輪數／預算、同 TTL 與熱身設定。用相同流程固定安裝、停用、拒絕與可用路徑，隔離組別和租戶，分開冷／熱。不可用 C 的宿主標 `unavailable`，不可用真實快取用量的宿主只做功能與時序驗收。禁止以跨供應商差值當同組對照。
- 每家供應商目標至少 30 組完整的 A/B/C 任務配對，跨短及長對話，保留每次失敗、缺值和適用限制。報全部樣本成功率與正確工具選擇率、成對 TTFT／總耗時 p50/p95、每成功任務的請求數與成本、配對不確定性及覆蓋率。C 預設採用的候選門檻為安全負例全過、成功率及工具正確率均不低於 B、熱組有可測用量覆蓋至少 95%、總耗時 p95 ≤B 的 110%，且成本或 TTFT 至少一項的配對差異 95% 信賴區間低於零。成本按相同工作成功與否分層，納入同組失敗嘗試已產生的費用。缺樣本或結果不明維持 B，分宿主報 `adopt_default=false`。實際付費測試先核對授權上限，預演及重算可用合成資料。

### 驗收與測試

| ID | 測試與可觀察結果 |
| --- | --- |
| AC-01 | 同一已驗證安裝在 Windows／WSL 編譯至少 20 次，隨機調換物件鍵順序，合約、名稱與雜湊一致。改欄位、版本、定義描述會導出可追查的新引用。以未驗證安裝與不支援契約驗證拒絕及舊入口相容性。 |
| AC-02 | 參考 MCP Client、Codex、Claude Code 各從新對話或新會話查單一本機流程，走探索、預檢、提交、進度與成果。測相同既有 Scope 的 CLI、穩定 MCP、具名呼叫收據格式及結果等價。固定清單 fingerprint 在流程安裝、切換階段、暫停與撤權後完全一致。 |
| AC-03 | 具名 Profile 用參考 Client 分別協商已支援協定，證明工具曝光的改變可在 `tools/list` 重讀，通知類別與訂閱條件依協定成立。切換工作階段、授權變動、非工具清單事件發送零通知。漏通知、批量更新及重連後重新讀取最新 revision。 |
| AC-04 | 對既有 epoch 追加兩個從未出現在核心的工具，擷取 OpenAI、Anthropic 受管請求，逐筆比較舊工具與歷史保持相同、追加在斷點之後且順序可重播。續接、碰撞、追加超限、重複、拒絕及斷線均有狀態。用測試伺服器固定可重跑證據，另以經授權實機區分協定驗證與快取數值。 |
| AC-05 | 撤權後即使模型仍見舊工具，新增受管提交與未領取外送的派送為零。以競態測試固定撤權先於 claim、claim 先於撤權及外送回執遺失三種結果。跨工作區的工具、快照或執行識別均拒絕。 |
| AC-06 | 兩個程序同一操作、斷線後重送與 SQLite 中斷回放，均只保留一筆底座入列及原收據。不同內容同操作識別回衝突。明示重做可建立新識別。重連後正式下載只引用當前案件。 |
| AC-07 | 使用舊版包、升級作品及回退收據測試，保持資料不刪除、原介面保持可用。切回關閉新工具入口，現有 Run／入列工作可按本次撤權或回滾策略續查、完成或取消。 |
| AC-08 | OpenAI 測例 total=100/read=60 得 0.60。Anthropic 未快取尾端 40、write=10、read=50 得 total 100、ratio 0.50。缺用量、零分母、負數或重複請求按規格。供應商請求、帳單、估算與現成宿主未知分開。用同收據重算三組比較並檢查日誌無敏感字串。 |
| AC-09 | 兩個真實宿主分別驗證串流文字、舊會話、版本失效、無更新通知與恢復。未證實可追加的宿主用 B 完成，診斷標示原因。有受管 API 支援才記 C。正式案件演練未通過品質時正式連結數為零，核准後僅出現本次產物。 |

```gherkin
Scenario: 撤回已被模型載入的工作流
  Given 會話已載入某個已安裝版本並保存快照
  And 管理者的撤權已提交且該操作尚未領取
  When 宿主仍以舊工具發起相同範圍的呼叫
  Then 底座回傳權限或版本已失效
  And 底座沒有新增入列或外部派送
  And 原快照與原收據可依權限查閱
```

### 邊界案例、回滾與延伸

- 舊工具、套件升級途中、淘汰版本與安裝指紋不合：顯示「工作流版本已變更，請重新檢查」，可見原工作進度。升級進行中沿現有 `product_upgrade_error`，不產生半套清冊或快照。
- 來源夾越界、工具名稱碰撞、含控制字元或注入式描述、錯誤 Schema、組合炸彈、偽造人類批准：編譯或呼叫拒絕，記遮罩原因。測試採隔離合成資料，不把惡意描述放入受管模型前綴。
- 宿主看不到通知、供應商不支援追加、Telemetry 缺欄、跨宿主身份無法驗證：使用固定 MCP 探索、恢復既有可查的案件。診斷如實標示視圖或量測限制，登入／連接器存取沿既有授權範圍。
- 功能回滾關閉具名曝光、追加或監測設定，停止新增相關事件，現有原始工作、工具快照、Run 及收據可讀。若須二進位降版，走產品既有完整備份還原流程。可選延伸為 Codex App Server 原生具名轉接、較大型清冊搜尋與宿主評估頁，皆須建立獨立的產品價值與相容性證據。
