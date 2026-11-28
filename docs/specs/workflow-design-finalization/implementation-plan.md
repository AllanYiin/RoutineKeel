# 規格整理 v 1.2.0

## Codex / Claude Code 分階段開發計畫

**RoutineKeel 工作流設計與定稿整併**

依序實施 Stage 0–7。第 6 階段為整合測試，第 7 階段為文件與本機交付。階段對照 [技術規格 A01–A12](technical.md#驗收案例)與[白話規格](user.md)。各階段先核對前一階段的結果，失敗時完成可獨立工作並保存未達條件。所有開發的預設驗證環境為測試或隔離工作區。產品互動在宿主對話完成，由宿主呈現選擇題、是非題和文字方塊。CLI 提供相同決策的純文字入口。

通用開發口徑。從 RoutineKeel 儲存庫根讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md，以及當前 DEVNOTE.md。先以 `uv run --project flow_base --group dev python -m pytest` 依階段選取根層測例，Studio 專屬測例用 `uv run --project workflow_studio --group dev python -m pytest tests/studio`。測試報告寫實際命令、環境、版本、成功、失敗、缺測與回退。資料庫變更需先校驗並試還原。規劃中的流程與 API 名稱可根據既有介面服從最小相容變更。

**驗收推進順序**。Stage 1 先交付一個本機可執行工作流。Stage 2、3 在同一路徑擴充工具取捨、續作與更新。Stage 4 逐一接入宿主，Stage 5 完成分享往返。Stage 6 用發行包核對全部主驗收，Stage 7 再完成文檔和本機交付。

2026-11-29，使用者確認本階段可完成 Windows／WSL 的本機驗收與交付，Cowork 的實際定稿與執行及原生 macOS 改列後續實機驗收。各平台及宿主的支持範圍依實測收據記載。 [本階段驗收結案](verification.md#本階段驗收結案)

### 本次規格驗證紀錄

2026-11-28，Windows 本機。

- **文件檢查通過**。三份規格、12 項驗收、8 階段、16 份分宿主指令、文件內部連結及白話規格禁語檢查通過。兩張 SVG 已在 Chromium 渲染並目視檢查。
- **現況回歸通過**。沿現有 Python 環境執行下列 7 項測試，結果為 `7 passed in 25.13s`。這些測試提供既有預檢、清冊、補件、案例策略和版本接續的證據。
- **新流程待開發驗證**。A01–A12、三宿主端到端、分享往返和效率量測採本計畫各階段的驗收。實際放行以開發後的證據為準。

```powershell
$env:PYTHONPATH = 'flow_base/src;workflow_studio/src;flow_base/components/workflow_contracts/src'
& 'flow_base/.venv/Scripts/python.exe' -m pytest -q `
  tests/test_binding_runtime_stage1.py::test_three_binding_views_use_the_same_runtime_and_gaps `
  tests/test_graph_builder.py::test_preflight_reports_both_unbound_tools_and_description_only_trials `
  tests/test_studio_design_contract.py::test_step_contracts_can_be_confirmed_before_host_tool_binding `
  tests/test_capability_binding.py::test_configured_host_source_discovers_tools_and_rechecks_changed_grants `
  tests/test_blueprint_completion.py::test_described_case_can_be_completed_without_revising_source `
  tests/test_blueprint_completion.py::test_install_after_text_case_review_records_pending_cases_on_actual_run `
  tests/test_blueprint_completion.py::test_completion_adopts_a_confirmed_studio_revision
```

### 階段指令

#### Stage 0　固化基線與回復點

從儲存庫根目錄記錄目前版本、工作區和舊流程的事件順序。用純本機固定樣本與設備通知模擬案例，固化時間、確認輪次、匯入匯出次數、必要品質和授權門檻。為 Windows、WSL／Linux、適用的原生 macOS 與三個宿主保存可用環境。若預計變更持久資料，先在隔離處驗證前版備份還原。

- **主要位置** docs/specs/workflow-design-finalization/、現有交付驗證紀錄與測試報告
- **驗證** 跑現有預檢、CLI／MCP、Studio 匯出、候選安裝、觀察實跑及回退測試。各有效量測場景至少 5 次，冷暖分列。記錄實際命令、樣本、版本、收據與缺測原因。
- **完成條件** 可重建舊流程的通過條件與量測口徑，核對原架構回復點，A01／A02／A06／A10／A12 有基線或具體缺口。
- **回復** 保留原始資料及候選備份。Stage 0 的證據可重新產生。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 0「固化基線與回復點」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。docs/specs/workflow-design-finalization/、現有交付驗證紀錄與測試報告。
工作。從儲存庫根目錄記錄目前版本、工作區和舊流程的事件順序。用純本機固定樣本與設備通知模擬案例，固化時間、確認輪次、匯入匯出次數、必要品質和授權門檻。為 Windows、WSL／Linux、適用的原生 macOS 與三個宿主保存可用環境。若預計變更持久資料，先在隔離處驗證前版備份還原。
以目前 checkout 的文件和測試為準。先確認既有未提交修改，將基線寫入本階段的實測紀錄。若 repo 已有驗證器和測試入口，直接重用。
測試。跑現有預檢、CLI／MCP、Studio 匯出、候選安裝、觀察實跑及回退測試。各有效量測場景至少 5 次，冷暖分列。記錄實際命令、樣本、版本、收據與缺測原因。
完成條件。可重建舊流程的通過條件與量測口徑，核對原架構回復點，A01／A02／A06／A10／A12 有基線或具體缺口。
回復方式。保留原始資料及候選備份。Stage 0 的證據可重新產生。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 0「固化基線與回復點」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。docs/specs/workflow-design-finalization/、現有交付驗證紀錄與測試報告。
工作。從儲存庫根目錄記錄目前版本、工作區和舊流程的事件順序。用純本機固定樣本與設備通知模擬案例，固化時間、確認輪次、匯入匯出次數、必要品質和授權門檻。為 Windows、WSL／Linux、適用的原生 macOS 與三個宿主保存可用環境。若預計變更持久資料，先在隔離處驗證前版備份還原。
在根目錄讀 AGENTS.md 及相關子樹規則。用既有 shell／測試工具取證。記錄 Claude Code 版本和可用 MCP 入口，將裝置上的 Cowork 用戶端證據獨立列出。
測試。跑現有預檢、CLI／MCP、Studio 匯出、候選安裝、觀察實跑及回退測試。各有效量測場景至少 5 次，冷暖分列。記錄實際命令、樣本、版本、收據與缺測原因。
完成條件。可重建舊流程的通過條件與量測口徑，核對原架構回復點，A01／A02／A06／A10／A12 有基線或具體缺口。
回復方式。保留原始資料及候選備份。Stage 0 的證據可重新產生。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

#### Stage 1　交付第一個可執行版本

沿現有 WorkflowService 新增一筆公開設計工作關聯 Studio 專案與底座補強。以具名本機能力跑通從宿主對話草擬、確認流程、送交、同版綁定、隔離建置到可執行交付。直接傳遞已確認資料的內部參照。定稿後可按版本走正常 Runtime，未要求安裝時使用受控的版本載入。已要求首次安裝時重驗同一候選後安裝。

- **主要位置** flow_base/src/flow_base/core/service.py、studio.py、blueprints/、graph/、cli.py、adapters/mcp_stdio.py、workflow_studio/src/workflow_studio/conversation/、對應 tests/
- **驗證** CLI／MCP 結果一致，定稿返回後用正常入口 Run 取得具名結果。對必要驗證逐項注入失敗。重跑使用原始 ZIP 的既有路徑，以及未安裝與已安裝的 catalog 測試。
- **完成條件** A01、A03、A06、A10 的基礎切片通過。中間資料無需使用者匯出和匯入，已定稿標記伴隨可開啟版本的證據。
- **回復** 關閉整併入口，保留舊 CLI／MCP 入口、原工作、已驗證版本及採用紀錄。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 1「交付第一個可執行版本」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/core/service.py、studio.py、blueprints/、graph/、cli.py、adapters/mcp_stdio.py、workflow_studio/src/workflow_studio/conversation/、對應 tests/。
工作。沿現有 WorkflowService 新增一筆公開設計工作關聯 Studio 專案與底座補強。以具名本機能力跑通從宿主對話草擬、確認流程、送交、同版綁定、隔離建置到可執行交付。直接傳遞已確認資料的內部參照。定稿後可按版本走正常 Runtime，未要求安裝時使用受控的版本載入。已要求首次安裝時重驗同一候選後安裝。
優先重用既有 Studio 橋接、補強工作、候選查核和 Runtime 執行入口。回報定稿版本 ID、工作 ID 與實際 Run ID。
測試。CLI／MCP 結果一致，定稿返回後用正常入口 Run 取得具名結果。對必要驗證逐項注入失敗。重跑使用原始 ZIP 的既有路徑，以及未安裝與已安裝的 catalog 測試。
完成條件。A01、A03、A06、A10 的基礎切片通過。中間資料無需使用者匯出和匯入，已定稿標記伴隨可開啟版本的證據。
回復方式。關閉整併入口，保留舊 CLI／MCP 入口、原工作、已驗證版本及採用紀錄。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 1「交付第一個可執行版本」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/core/service.py、studio.py、blueprints/、graph/、cli.py、adapters/mcp_stdio.py、workflow_studio/src/workflow_studio/conversation/、對應 tests/。
工作。沿現有 WorkflowService 新增一筆公開設計工作關聯 Studio 專案與底座補強。以具名本機能力跑通從宿主對話草擬、確認流程、送交、同版綁定、隔離建置到可執行交付。直接傳遞已確認資料的內部參照。定稿後可按版本走正常 Runtime，未要求安裝時使用受控的版本載入。已要求首次安裝時重驗同一候選後安裝。
沿根目錄與元件 AGENTS.md 的 Read、Edit、Bash 工作流檢查底座。用 MCP 或 CLI 執行同一固定樣本，保存內容相符的收據。
測試。CLI／MCP 結果一致，定稿返回後用正常入口 Run 取得具名結果。對必要驗證逐項注入失敗。重跑使用原始 ZIP 的既有路徑，以及未安裝與已安裝的 catalog 測試。
完成條件。A01、A03、A06、A10 的基礎切片通過。中間資料無需使用者匯出和匯入，已定稿標記伴隨可開啟版本的證據。
回復方式。關閉整併入口，保留舊 CLI／MCP 入口、原工作、已驗證版本及採用紀錄。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

#### Stage 2　將工具取捨移到流程確認前

把預檢結果帶進當版流程校閱，重用受信工具觀測、已有模型及等效方案。把格式、權限、資料去向與費用差異集中成一輪。宿主按題意呈現選擇題、是非題或文字方塊，三種題型都能改用對話文字回覆。保存實際回覆、題目版次和決策範圍指紋。底座等效補強自動續作，重大變更只展示差異與改變的驗收預期。附件預覽與文字替代可用。

- **主要位置** flow_base/src/flow_base/studio.py、blueprints/completion*.py、adapters/host_inventory.py、graph/capabilities.py、workflow_studio/src/workflow_studio/conversation/、tests/
- **驗證** 測設備案例的三種題型及純文字回覆，涵蓋 HTML／純文字差異、等效替代、清冊逾期、部分答覆、拒絕、未答、過期題目和合成／真實執行觀察。在測試中隔離所有郵件外部動作。
- **完成條件** A02、A04、A07、A11 通過此切片。既有同範圍決策不重問，未決缺口有具體下一步，模型文字與真實事件可分辨。
- **回復** 關閉新校閱與自動決策的入口。保留同版決策、來源收據與原補強方式。失效觀測可刷新。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 2「將工具取捨移到流程確認前」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/studio.py、blueprints/completion*.py、adapters/host_inventory.py、graph/capabilities.py、workflow_studio/src/workflow_studio/conversation/、tests/。
工作。把預檢結果帶進當版流程校閱，重用受信工具觀測、已有模型及等效方案。把格式、權限、資料去向與費用差異集中成一輪。宿主按題意呈現選擇題、是非題或文字方塊，三種題型都能改用對話文字回覆。保存實際回覆、題目版次和決策範圍指紋。底座等效補強自動續作，重大變更只展示差異與改變的驗收預期。附件預覽與文字替代可用。
從設計預檢、資格收據及案例策略的呼叫點著手。以實際對話事件驗證一次集中確認和必要差異的揭露。
測試。測設備案例的三種題型及純文字回覆，涵蓋 HTML／純文字差異、等效替代、清冊逾期、部分答覆、拒絕、未答、過期題目和合成／真實執行觀察。在測試中隔離所有郵件外部動作。
完成條件。A02、A04、A07、A11 通過此切片。既有同範圍決策不重問，未決缺口有具體下一步，模型文字與真實事件可分辨。
回復方式。關閉新校閱與自動決策的入口。保留同版決策、來源收據與原補強方式。失效觀測可刷新。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 2「將工具取捨移到流程確認前」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/studio.py、blueprints/completion*.py、adapters/host_inventory.py、graph/capabilities.py、workflow_studio/src/workflow_studio/conversation/、tests/。
工作。把預檢結果帶進當版流程校閱，重用受信工具觀測、已有模型及等效方案。把格式、權限、資料去向與費用差異集中成一輪。宿主按題意呈現選擇題、是非題或文字方塊，三種題型都能改用對話文字回覆。保存實際回覆、題目版次和決策範圍指紋。底座等效補強自動續作，重大變更只展示差異與改變的驗收預期。附件預覽與文字替代可用。
用純文字在對話送出多項選擇，並與 CLI 比對持久化結果。核對送交之後的補件範圍能讓下一次會話接手。
測試。測設備案例的三種題型及純文字回覆，涵蓋 HTML／純文字差異、等效替代、清冊逾期、部分答覆、拒絕、未答、過期題目和合成／真實執行觀察。在測試中隔離所有郵件外部動作。
完成條件。A02、A04、A07、A11 通過此切片。既有同範圍決策不重問，未決缺口有具體下一步，模型文字與真實事件可分辨。
回復方式。關閉新校閱與自動決策的入口。保留同版決策、來源收據與原補強方式。失效觀測可刷新。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

#### Stage 3　完成中斷續作、版本差異及採用

落實重送、工作鎖、預期版次、同工作繼續、版本原子提交、執行前重驗與公開狀態。測試送交、寫入完成、試做、安裝各界線的程序中斷。既有版本改版先比較同版候選，再按原契約採用或回退。

- **主要位置** flow_base/src/flow_base/blueprints/completion_store.py、completion_delivery.py、core/、graph/、既有更新與回復模組、tests/
- **驗證** 請求重放、不同內容重用 ID、雙宿主競寫、程序中止、候選被改動、外部已領取回執不明、暫停恢復、安裝中斷與原版本回退。
- **完成條件** A05、A06、A10 通過，已驗證版本和安裝收據一致，外部操作無重派送，原成果仍可查證。
- **回復** 切回舊管理入口，依原收據還原正式版本。若使用新持久格式，以 Stage 0 驗證過的備份與前版套件恢復。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 3「完成中斷續作、版本差異及採用」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/blueprints/completion_store.py、completion_delivery.py、core/、graph/、既有更新與回復模組、tests/。
工作。落實重送、工作鎖、預期版次、同工作繼續、版本原子提交、執行前重驗與公開狀態。測試送交、寫入完成、試做、安裝各界線的程序中斷。既有版本改版先比較同版候選，再按原契約採用或回退。
針對會寫入的邊界保留可重跑故障證據與版本差異。用既有方式注入失敗並核對真實落盤。
測試。請求重放、不同內容重用 ID、雙宿主競寫、程序中止、候選被改動、外部已領取回執不明、暫停恢復、安裝中斷與原版本回退。
完成條件。A05、A06、A10 通過，已驗證版本和安裝收據一致，外部操作無重派送，原成果仍可查證。
回復方式。切回舊管理入口，依原收據還原正式版本。若使用新持久格式，以 Stage 0 驗證過的備份與前版套件恢復。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 3「完成中斷續作、版本差異及採用」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/blueprints/completion_store.py、completion_delivery.py、core/、graph/、既有更新與回復模組、tests/。
工作。落實重送、工作鎖、預期版次、同工作繼續、版本原子提交、執行前重驗與公開狀態。測試送交、寫入完成、試做、安裝各界線的程序中斷。既有版本改版先比較同版候選，再按原契約採用或回退。
從新的宿主會話配合同一工作 ID 查詢及續做。當資料格式需調整，以隔離副本驗證原版還原後提交結果。
測試。請求重放、不同內容重用 ID、雙宿主競寫、程序中止、候選被改動、外部已領取回執不明、暫停恢復、安裝中斷與原版本回退。
完成條件。A05、A06、A10 通過，已驗證版本和安裝收據一致，外部操作無重派送，原成果仍可查證。
回復方式。切回舊管理入口，依原收據還原正式版本。若使用新持久格式，以 Stage 0 驗證過的備份與前版套件恢復。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

#### Stage 4　驗證三個宿主及本機工具來源

讓 Codex、Claude Code 和裝置上的 Cowork 使用同一 MCP stdio 或適用入口。依每個宿主實際可用的問答能力接入原生題型及純文字回覆，建立該宿主的工具觀測、派送與驗證方式。可直連來源用 tools/list，宿主專用工具走受信清冊與派送回執。清冊須表明來源、授權、有效期與支援範圍。

- **主要位置** flow_base/src/flow_base/adapters/、core/、graph/capabilities.py、workflow_studio/docs/、現有宿主測試與發行驗證
- **驗證** 三個宿主各以同一樣本完成對話設計、回覆問題、提交、續作及 Run，以具名本機結果驗證。各宿主都驗純文字回覆，有原生問答元件時另跑原生形式。跨宿主重驗工具選擇。執行同名、未授權、工具只安裝尚未連線、MCP 逾期和可獨立補強的分支。
- **完成條件** A07、A08、A11 有每宿主實機結果及版本證據。純文字入口可完成同樣任務。缺少裝置或權限時保留缺測證據與未達條件。
- **回復** 停用有問題的宿主入口或派送來源，採用既有 CLI 行為並保存原工作狀態。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 4「驗證三個宿主及本機工具來源」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/adapters/、core/、graph/capabilities.py、workflow_studio/docs/、現有宿主測試與發行驗證。
工作。讓 Codex、Claude Code 和裝置上的 Cowork 使用同一 MCP stdio 或適用入口。依每個宿主實際可用的問答能力接入原生題型及純文字回覆，建立該宿主的工具觀測、派送與驗證方式。可直連來源用 tools/list，宿主專用工具走受信清冊與派送回執。清冊須表明來源、授權、有效期與支援範圍。
從 Codex 安裝包驗證同一實際工作並留事件證據。按官方入口檢查 Claude Code 與本機 Cowork 的設定和實跑，記錄缺件。
測試。三個宿主各以同一樣本完成對話設計、回覆問題、提交、續作及 Run，以具名本機結果驗證。各宿主都驗純文字回覆，有原生問答元件時另跑原生形式。跨宿主重驗工具選擇。執行同名、未授權、工具只安裝尚未連線、MCP 逾期和可獨立補強的分支。
完成條件。A07、A08、A11 有每宿主實機結果及版本證據。純文字入口可完成同樣任務。缺少裝置或權限時保留缺測證據與未達條件。
回復方式。停用有問題的宿主入口或派送來源，採用既有 CLI 行為並保存原工作狀態。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 4「驗證三個宿主及本機工具來源」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/adapters/、core/、graph/capabilities.py、workflow_studio/docs/、現有宿主測試與發行驗證。
工作。讓 Codex、Claude Code 和裝置上的 Cowork 使用同一 MCP stdio 或適用入口。依每個宿主實際可用的問答能力接入原生題型及純文字回覆，建立該宿主的工具觀測、派送與驗證方式。可直連來源用 tools/list，宿主專用工具走受信清冊與派送回執。清冊須表明來源、授權、有效期與支援範圍。
在 Claude Code 以受信本機 MCP 連線驗證。Cowork 必須在裝置上的實際會話驗收，再與 Codex 的同一案例比較，勿把不同宿主的連線視為同一份授權。
測試。三個宿主各以同一樣本完成對話設計、回覆問題、提交、續作及 Run，以具名本機結果驗證。各宿主都驗純文字回覆，有原生問答元件時另跑原生形式。跨宿主重驗工具選擇。執行同名、未授權、工具只安裝尚未連線、MCP 逾期和可獨立補強的分支。
完成條件。A07、A08、A11 有每宿主實機結果及版本證據。純文字入口可完成同樣任務。缺少裝置或權限時保留缺測證據與未達條件。
回復方式。停用有問題的宿主入口或派送來源，採用既有 CLI 行為並保存原工作狀態。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

#### Stage 5　交付指定版本的分享與移轉

從已定稿版本預覽可分享內容。由明示動作重組 workflow.zip，核對外層及巢狀資料、允許清單、完整性、目的位置與收據。同一明確版本可於另一空工作區匯入並依當地資格驗證執行。

- **主要位置** flow_base/src/flow_base/blueprints/、core/、adapters/mcp_stdio.py、cli.py、必要共用驗證器與 tests/
- **驗證** 套入偽憑證、私有路徑、ZIP／wheel／技能包越界成員、過期檔案、寫入衝突、匯入端換工具。檢查原版本一致且目的檔可驗。
- **完成條件** A09、A10 通過。一般定稿無分享產物，明示匯出後取得指定版本。能追溯來源版本及接收端重驗結果。
- **回復** 停用新分享入口，既有版本內容與匯入契約保留。半成品清理由原子寫入與重啟恢復處理。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 5「交付指定版本的分享與移轉」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/blueprints/、core/、adapters/mcp_stdio.py、cli.py、必要共用驗證器與 tests/。
工作。從已定稿版本預覽可分享內容。由明示動作重組 workflow.zip，核對外層及巢狀資料、允許清單、完整性、目的位置與收據。同一明確版本可於另一空工作區匯入並依當地資格驗證執行。
用空工作區與受控測試附件完成往返。驗證成功分享檔的內容、簽發收據及接收端 Run。
測試。套入偽憑證、私有路徑、ZIP／wheel／技能包越界成員、過期檔案、寫入衝突、匯入端換工具。檢查原版本一致且目的檔可驗。
完成條件。A09、A10 通過。一般定稿無分享產物，明示匯出後取得指定版本。能追溯來源版本及接收端重驗結果。
回復方式。停用新分享入口，既有版本內容與匯入契約保留。半成品清理由原子寫入與重啟恢復處理。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 5「交付指定版本的分享與移轉」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。flow_base/src/flow_base/blueprints/、core/、adapters/mcp_stdio.py、cli.py、必要共用驗證器與 tests/。
工作。從已定稿版本預覽可分享內容。由明示動作重組 workflow.zip，核對外層及巢狀資料、允許清單、完整性、目的位置與收據。同一明確版本可於另一空工作區匯入並依當地資格驗證執行。
以工作區外的私有資料作負例時使用合成替代內容。在另一隔離工作區驗證匯入權限與工具重綁。
測試。套入偽憑證、私有路徑、ZIP／wheel／技能包越界成員、過期檔案、寫入衝突、匯入端換工具。檢查原版本一致且目的檔可驗。
完成條件。A09、A10 通過。一般定稿無分享產物，明示匯出後取得指定版本。能追溯來源版本及接收端重驗結果。
回復方式。停用新分享入口，既有版本內容與匯入契約保留。半成品清理由原子寫入與重啟恢復處理。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

#### Stage 6　整合、回歸、邊界測試與量測

從發行包裝驗證 A01 至 A12。執行舊版相容、權限、程序中斷、資料保護、分享往返和執行品質。完成 Stage 0 固化的配對量測與宿主矩陣。結果逐案分為 PASS、FAIL、NOT_RUN，並寫出排除範圍和回復證據。

- **主要位置** tests/、tests/studio/、既有打包工具與 docs/specs/workflow-design-finalization/ 實測紀錄
- **驗證** Windows、WSL／Linux、適用的原生 macOS，以及 Codex、Claude Code、本機 Cowork 的支持矩陣。固定案例冷暖各量測至少 5 次。追蹤同一工作 ID、回覆輪次、候選及 Run、正式採用與分享副作用。至少一套用純文字完成端到端，三種題型和宿主支援的原生形式依 A11 驗收。
- **完成條件** 既定品質、授權、速度與相容條件已實測通過。未達或缺必要宿主證據記錄在對應欄，放行依實際證據。
- **回復** 停用整併入口，使用舊版發行包、已核對備份與既有更新收據在隔離環境演練回復。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 6「整合、回歸、邊界測試與量測」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。tests/、tests/studio/、既有打包工具與 docs/specs/workflow-design-finalization/ 實測紀錄。
工作。從發行包裝驗證 A01 至 A12。執行舊版相容、權限、程序中斷、資料保護、分享往返和執行品質。完成 Stage 0 固化的配對量測與宿主矩陣。結果逐案分為 PASS、FAIL、NOT_RUN，並寫出排除範圍和回復證據。
從乾淨測試工作區取得封包交付證據，持續檢查回歸至有可判定結果。輸出量測原樣本位置、版本、Hash 及每個宿主狀態。
測試。Windows、WSL／Linux、適用的原生 macOS，以及 Codex、Claude Code、本機 Cowork 的支持矩陣。固定案例冷暖各量測至少 5 次。追蹤同一工作 ID、回覆輪次、候選及 Run、正式採用與分享副作用。至少一套用純文字完成端到端，三種題型和宿主支援的原生形式依 A11 驗收。
完成條件。既定品質、授權、速度與相容條件已實測通過。未達或缺必要宿主證據記錄在對應欄，放行依實際證據。
回復方式。停用整併入口，使用舊版發行包、已核對備份與既有更新收據在隔離環境演練回復。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 6「整合、回歸、邊界測試與量測」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。tests/、tests/studio/、既有打包工具與 docs/specs/workflow-design-finalization/ 實測紀錄。
工作。從發行包裝驗證 A01 至 A12。執行舊版相容、權限、程序中斷、資料保護、分享往返和執行品質。完成 Stage 0 固化的配對量測與宿主矩陣。結果逐案分為 PASS、FAIL、NOT_RUN，並寫出排除範圍和回復證據。
以 Claude Code 的實際 MCP 入口及本機 Cowork 會話重跑共用樣本，對照 Codex／CLI。分開陳述不能取得實機或待授權的測項。
測試。Windows、WSL／Linux、適用的原生 macOS，以及 Codex、Claude Code、本機 Cowork 的支持矩陣。固定案例冷暖各量測至少 5 次。追蹤同一工作 ID、回覆輪次、候選及 Run、正式採用與分享副作用。至少一套用純文字完成端到端，三種題型和宿主支援的原生形式依 A11 驗收。
完成條件。既定品質、授權、速度與相容條件已實測通過。未達或缺必要宿主證據記錄在對應欄，放行依實際證據。
回復方式。停用整併入口，使用舊版發行包、已核對備份與既有更新收據在隔離環境演練回復。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

#### Stage 7　文件化與本機交付

依實作與驗收修訂操作手冊、宿主指引和開發契約。用宿主對話範例展示三種題型，以及從送交定稿到要求執行、安裝與分享的路徑。保留舊版命令對照、錯誤續作、匯出範圍與回復步驟。交付可重跑驗收命令與本機候選資訊。

- **主要位置** README.md、flow_base/docs/、workflow_studio/docs/、實際涉及的 AGENTS.md、docs/specs/workflow-design-finalization/、DEVNOTE.md
- **驗證** 逐條照文件執行新舊入口，核對命令、連結、發行內容及清單。核對回復點與最終需求矩陣。正式發行或傳送依獨立授權執行。
- **完成條件** 交付文件、樣本、驗證紀錄及相容說明一致。公開支援矩陣以 Stage 6 的實際結果為準。
- **回復** 用已核對版本恢復操作文件與入口預設，保留工作流版本和驗證證據。產品回復走原收據與備份。


**Codex Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 7「文件化與本機交付」。直接貼到 Codex 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。README.md、flow_base/docs/、workflow_studio/docs/、實際涉及的 AGENTS.md、docs/specs/workflow-design-finalization/、DEVNOTE.md。
工作。依實作與驗收修訂操作手冊、宿主指引和開發契約。用宿主對話範例展示三種題型，以及從送交定稿到要求執行、安裝與分享的路徑。保留舊版命令對照、錯誤續作、匯出範圍與回復步驟。交付可重跑驗收命令與本機候選資訊。
對每條文件命令保留實跑證據，更新 DEVNOTE 的現況及回復點。若需正式發布，確認適用的獨立授權。
測試。逐條照文件執行新舊入口，核對命令、連結、發行內容及清單。核對回復點與最終需求矩陣。正式發行或傳送依獨立授權執行。
完成條件。交付文件、樣本、驗證紀錄及相容說明一致。公開支援矩陣以 Stage 6 的實際結果為準。
回復方式。用已核對版本恢復操作文件與入口預設，保留工作流版本和驗證證據。產品回復走原收據與備份。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```

**Claude Code Instructions**

```text
在 RoutineKeel 儲存庫根執行 Stage 7「文件化與本機交付」。直接貼到 Claude Code 工作對話。
讀 AGENTS.md、flow_base/AGENTS.md、workflow_studio/AGENTS.md 和 DEVNOTE.md。對照 docs/specs/workflow-design-finalization/technical.md 的產品範圍及驗收。保留既有 CLI、MCP 和已交付資料，使用本機隔離驗證。
本階段位置。README.md、flow_base/docs/、workflow_studio/docs/、實際涉及的 AGENTS.md、docs/specs/workflow-design-finalization/、DEVNOTE.md。
工作。依實作與驗收修訂操作手冊、宿主指引和開發契約。用宿主對話範例展示三種題型，以及從送交定稿到要求執行、安裝與分享的路徑。保留舊版命令對照、錯誤續作、匯出範圍與回復步驟。交付可重跑驗收命令與本機候選資訊。
以 Claude Code 和本機 Cowork 操作說明對照已測版本。將各宿主差異寫在共用流程旁，另附真正的環境限制。
測試。逐條照文件執行新舊入口，核對命令、連結、發行內容及清單。核對回復點與最終需求矩陣。正式發行或傳送依獨立授權執行。
完成條件。交付文件、樣本、驗證紀錄及相容說明一致。公開支援矩陣以 Stage 6 的實際結果為準。
回復方式。用已核對版本恢復操作文件與入口預設，保留工作流版本和驗證證據。產品回復走原收據與備份。
模型可見輸出一律使用 Streaming。交付實際差異或基線、測試指令、結果與證據位置，逐列標示未測、阻礙及回復方法。
```
