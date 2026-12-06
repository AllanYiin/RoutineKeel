# 工作流安裝與能力驗證

## Codex 分階段開發計畫

本計畫依目前的 Codex 宿主選版。每階段的指令可從 RoutineKeel 儲存庫根目錄交辦。交付目標是由底座沿同一筆設計完成首次安裝，安裝內批次驗證基礎能力，實際執行再補能力證據及確認付費。

[技術規格](technical.md) · [白話規格](user.md) · [專案驗證規則](../../../AGENTS.md#開發宿主與測試)

### 階段依賴

| 階段 | 可驗收的交付 | 前置 |
| --- | --- | --- |
| 0 | 同一程式版本的基線、案例與驗收對照 | 現有原始碼及已留存收據 |
| 1 | 一次盤點、批次判定及局部重驗 | 0 |
| 2 | Studio 交接後安裝並列出完整待補件 | 1 |
| 3 | 安裝記費率，實際派送前確認費用 | 2 |
| 4 | 正式執行補驗與可攜性證據 | 2、3 |
| 5 | 語義索引及條件式抽樣試行 | 0，可獨立驗收 |
| 6 | 同一工作從設計到首次執行的整合驗證 | 1–5 |
| 7 | 更新使用指引及交付候選證據 | 6 |

每階段記錄來源版本、範圍、實際檢查、結果及回復路徑。從儲存庫根在原生 Windows 驗證。依 `AGENTS.md` 共用同一次變更最多 50 個不重複 pytest node ID 的額度，重跑沿用已選案例。需要 SQLite 變更時，先備份並在隔離副本驗證還原。實際付費、素材外送、發布及正式工作區更新依本次授權處理。

### Stage 0　固定現況與驗收基線

**Codex instructions**

```text
前置｜在 RoutineKeel 根目錄讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md，以及 docs/specs/workflow-installation-evidence/technical.md。
範圍｜盤點交付、能力證據、費用及測例選取的現況。維持現有程式與已安裝環境。
檔案｜讀取 flow_base/src/flow_base/ 下的 runtime.py、graph/runtime_environment.py、blueprints/completion_delivery.py、blueprints/installer.py 和 graph/session.py，以及 tools/run_sampled_regression.py、docs/maintenance.md。
做法｜記錄來源版本、實際套件入口與 observe_runtime 的行為。對照安裝重送、候選載入、Run 收尾、付費派送及回退的既有收據。從保存的 Windows 清單整理 node ID、參數展開、收集和執行時間。將技術規格的每項驗收對到已知程式位置、證據和預計覆蓋階段。
測試｜優先使用已有結果。以唯讀檢查核對案例、收據及路徑。若要重現，先記錄選入案例與本次累計額度。
DoD｜能說明哪些檢查已存在、哪些需要新增、哪一個入口及收據可驗收。已量測和待量測的數值都有來源。
交付｜保存基線、驗收對照、測試額度及回復點於同一隔離證據目錄。
回退｜本階段只新增基線資料，以來源版本及原收據重新對照。
```

### Stage 1　合併環境盤點與條件判定

**Codex instructions**

```text
前置｜Stage 0 已確認可重用探測及環境基線。
範圍｜建立底座共用的安裝內基礎驗證。保留 OS 與執行環境、CLI、Tool Calling、MCP、Code as a Tool、Model as a Tool 六類，按工作流所用能力觸發。
檔案｜從 flow_base/src/flow_base/ 下的 runtime.py、hardware.py、graph/runtime_environment.py、graph/capabilities.py、core/package_preflight.py、adapters/host_inventory.py 選用既有探測。以 tests/test_toolchain_preparation.py 及現有相關測例驗證。
做法｜先把節點需求轉為具名條件，合併同一執行環境、帳戶、磁碟區、目錄、工具或連線的探測，再逐條產生判定。記錄來源、範圍、時間、觀測值和失效條件。收集 OS 版本與 build、架構、執行器、實際可用 RAM 及程序上限，並查安裝、快取、暫存和輸出目標的可用容量。權限以實際執行身份對所需目錄做最小探測。按並行需求和同時留存的中間檔判定資源。執行前快查波動資源，範圍或工具版本改變只重驗受影響部分。涉及 LLM 的使用者可見輸出維持 Streaming。
測試｜分別用單一與多節點、不同磁碟與配額、權限不足、RAM 下降及兩個並行任務驗證。以觀測計數核對共同前提的探測去重。
DoD｜同一適用範圍只探測一次並提供逐項證據。變更磁碟、執行身份或可用資源時，能指出被影響的條件及實際原因。
交付｜輸出探測次數、耗時、逐項判定及受影響條件。
回退｜回到個別探測入口並繼續讀取既有環境與工具收據。
```

### Stage 2　讓首次安裝交付可用工作流

**Codex instructions**

```text
前置｜Stage 1 已能提供安裝內各項判定及適用證據。
範圍｜接上 Studio 定稿、底座驗證、安裝登錄及使用者進度。保留已安裝版本與明確只建置候選的用途。
檔案｜flow_base/src/flow_base/blueprints/ 下的 workflow_design.py、workflow_questions.py、completion.py、completion_delivery.py、installer.py，以及既有的工具資格與安裝收據。驗證從 tests/test_workflow_design.py、tests/test_mcp_stdio.py 選取。
做法｜沿原 work_id 讓底座主導首次安裝，重用 observe_runtime、隔離載入及正常入口探測。按六類採用 Stage 1 的基礎證據。MCP 保存宿主已有有效連線、底座剛驗證或待驗證連線與實際呼叫的各自證據。Code as a Tool 核對入口與隔離執行器。Model as a Tool 核對 schema、版本及所需的下載、量化和裝置資訊。安裝成功以同一收據登錄版本並呈現全部能力驗證待補件，包含位置、影響、原因、處理者和下一步。必要契約確實失敗時，保留同一工作以及已完成項目。安裝進度與排隊、執行狀態依真實收據回報。
測試｜覆蓋可安裝但仍待實跑、真正無法載入、MCP 換宿主、模型待下載、只建置、中斷續裝與重送，以及用正式識別碼啟動。
DoD｜同一筆設計在安裝內完成最小驗證及登錄。工作流已安裝後可由正常入口提交，待補件逐項可查。中斷重送不會重複登錄。
交付｜輸出同工作安裝收據、完整清單、啟動結果及舊路徑相容證據。
回退｜沿原安裝收據與版本回復入口處理。保留已登錄資料及可讀的舊回覆。
```

### Stage 3　將付費確認移到實際派送

**Codex instructions**

```text
前置｜Stage 2 已可安裝含待實跑能力的工作流。
範圍｜設計與安裝保存付費提示及可查得的費率。正式派送依本次執行核准。
檔案｜以 flow_base/src/flow_base/ 下的 graph/session.py、graph/external.py、llm.py、blueprints/workflow_design.py 為起點。核對同目錄 contracts.py 的既有執行期費率要求。
做法｜保存供應商、適用方案、幣別或點數、單位、來源、查詢時間、有效期及費率指紋。設計時已知的付費需求可先登錄。未知費率清楚標示並於派送前查核。沿用 authorize_external 與既有用量回執，按本次素材、輸出規格、用量、地點與金額上限向使用者取得實際同意。資訊或條件變更時只確認受影響的派送。逾時先以原請求識別對帳。涉及 LLM 的使用者可見輸出維持 Streaming。
測試｜以受控替身驗證設計與安裝的付費派送數為零。覆蓋未知或過期費率、同意與拒絕、範圍變更、掛起恢復、逾時後對帳及重送。
DoD｜同一流程可在未決定費用時完成安裝。實際付費只有在取得當次有效授權後發生，且費率、用量與結果可對帳。
交付｜輸出標示費率、派送授權、原請求對帳及未接外部付費服務的測試證據。
回退｜保留既有外部授權與派送防重複關卡，回到舊費率閱讀路徑。
```

### Stage 4　用實際成果補齊能力證據

**Codex instructions**

```text
前置｜Stage 2 有安裝證據，Stage 3 有可核對的正式外部派送邊界。
範圍｜持久化首次與後續正式 Run 的驗收成果，更新同一已安裝版本的能力狀態。
檔案｜flow_base/src/flow_base/ 下的 graph/session.py、graph/production_provenance.py、engine.py、core/lifecycle.py、core/service_queries.py。需要持久化變更時定位同目錄 storage/migrations/ 的擴充點。
做法｜在取得正式 Run 和具名成果時，以版本、環境、綁定、能力條件與可查回執對帳。讓符合範圍的既有成果、隔離重播和正式執行證據逐項生效。實跑項目依符合原驗收條件且來源可查的實際成果補證。第一次執行具備全部必要證據即升為完整驗證。其他路徑及不同環境保留各自的待補項目。狀態由持久化證據計算，與原候選套件可保持各自版本。以穩定唯一鍵處理完成事件重送或中斷恢復。涉及 LLM 的使用者可見輸出維持 Streaming。
測試｜覆蓋同版首跑全通過、部分分支、品質失敗、重送、既有成果只覆蓋部分，以及改動 MCP、模型量化或目標環境時只重驗受影響範圍。
DoD｜安裝、待補件及已驗證項目在重開工作區後可重讀。旗標及逐項證據與實際成果相符。既有版本與 Run 收據仍可查。
交付｜輸出能力升級、部分通過、證據重用、重送及回退收據。
回退｜有範圍地停用新證據投影，保留原安裝及 Run 資料。若需回復資料庫，使用已驗證的備份。
```

### Stage 5　按能力語義選取回歸案例

**Codex instructions**

```text
前置｜Stage 0 有既有 pytest node ID、樣本收據及收集時長基線。
範圍｜新增唯讀預覽及條件式抽樣試行。維持現行 Windows 50 案規則及均勻抽樣預設，待對照驗收與採用確認後才切換。
檔案｜tools/run_sampled_regression.py、.github/workflows/sampled-regression.yml 的既有入口及具代表性的 tests/、tests/studio/ 測例元資料。依實際需要新增語義索引。
做法｜以能力、工具行為、入口、輸入等價類、預期判定、風險、平台及副作用建立語義鍵。以實際變更、測例、夾具和鎖檔影響選取範圍。保留各自的重送、付費拒絕、回退與不同中斷點。於受影響分組內固定種子不放回抽樣，並納入必要的關鍵案例與先前失敗。索引適用時先選 node ID 再局部收集。索引陳舊或範圍未知時局部補收並說明原因。保存已選和未覆蓋條件、原 node ID、種子及索引指紋。
測試｜先用既有清單比較兩條選取路徑，同一資料只做計畫比對。驗證重跑可重現、等價案例合組、不同風險有代表、索引失效只局部更新。實際執行稽核累計最多 50 個不重複案例。
DoD｜窄範圍修正可局部收集，指定關鍵覆蓋未流失。選取、收集、執行分段時間可量測，選取理由可重查。超出額度時明確列出未覆蓋範圍。
交付｜輸出對照收據、樣本索引及尚未採用的條件。
回退｜使用既有均勻抽樣及原 seed／節點收據。
```

### Stage 6　驗證從設計到首次執行的整合旅程

**Codex instructions**

```text
前置｜Stage 1–5 各有驗收證據，使用同一版候選、Windows 隔離環境及已核對的測試額度。
範圍｜驗證同一工作在 Studio、底座、CLI、MCP 及 Run 回讀間的整合。以本機受控替身檢驗付費及外送行為。
檔案｜優先使用 tests/test_workflow_design.py、tests/test_mcp_stdio.py、tests/test_toolchain_preparation.py、tests/test_conversation_delivery.py 的適用案例，並沿 docs/maintenance.md 保存來源及候選證據。
做法｜驗證 Studio 送交到安裝、可直接啟動、待補清單、執行時核准、收尾自證及跨環境重驗。同一代表流程比較逐步和批次探測的次數及耗時。以固定小變更對照語義覆蓋和收集／執行時長，記錄真實量測與只做選取比較的結果。只修整合發現的本次範圍問題。涉及 LLM 時驗證使用者可見輸出維持 Streaming。
測試｜固定種子及 pytest node ID，整次變更累計最多 50 個不重複案例，重跑用同一批。保留既有失敗、跳過及未授權測試的實際狀態。
DoD｜取得可回查的同案安裝、正式識別碼執行及首跑補驗證據。異常能按原工作恢復。換環境時依證據適用範圍重用驗收結果。測試索引對照保留所選關鍵語義。
交付｜輸出整合報告、原始收據、樣本名單、效能對照及未覆蓋項目。
回退｜回到前一個已驗證的本機候選及其回復點，持續保留兩版收據。
```

### Stage 7　更新指引並交付候選

**Codex instructions**

```text
前置｜Stage 6 的實際驗收、來源版本與已知限制可查。
範圍｜整理已驗證的使用方式、開發抽樣方式和回復流程。正式發布及正式工作區更新依當次授權。
檔案｜AGENTS.md、workflow_studio/docs/host-conversation.md、flow_base/docs/blueprint-install.md、docs/maintenance.md、skills/routinekeel-internal/references/operations/、本規格目錄。
做法｜對齊六類能力、安裝內的批次判定、能力驗證待補件、實跑驗收、執行時核准與可攜性。使用者可在同一筆工作分辨準備中、已安裝、已排隊及執行中。抽樣政策依實際試行收據決定可否採用，將回到既有選取方式的操作留在維護文件。
測試｜核對文字和實際狀態回覆、安裝與回復步驟、命令及證據連結。依驗收報告如實列出範圍與限制。
DoD｜每項交付聲明均連到實測收據，操作者可照指引啟動已安裝工作流、看待補件、理解何時會要求付費核准，維護者能重現抽樣與回復。
交付｜保存可重跑操作、驗收索引及有授權時的候選產物。
回退｜用同版來源快照、安裝收據與測試清單回到上一可用版本。
```
