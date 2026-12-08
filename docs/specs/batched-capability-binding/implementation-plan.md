# 規格整理 v 1.2.0

## Codex 分階段開發計畫

目前宿主為 Codex。下列每個階段的 instructions 可直接貼用。依序推進，先查前階段的實際驗證與工作區狀態。主契約與驗收編號見 [技術規格](technical.md)，各階段重用已有結果，補足本階段需證明的部分。

開發條件沿各子樹 `AGENTS.md`。原生 Windows 回歸使用既有隨機抽樣器及保存的 50 案清單。每次變更最多 50 個不重複 pytest node ID。若定向案與抽樣去重後仍超額，先列出案例與影響，依當次授權處理。整庫或跨平台驗證須有當次授權；歷史候選額度沿原案。階段所列測例路徑用來定位覆蓋面，實跑以核對後的具名案例為準。

### Stage 0　封存基線與驗收範圍

前置為可對帳的 0.6.0 發行及可讀的開發工作區。保留已有改動和收據。

```text
Codex instructions — Stage 0
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、受影響子樹指引和 docs/specs/batched-capability-binding/technical.md。
核對 Git、0.6.0 發行提交、目前清冊及六種接線、公開補綁操作、紀錄和 SQLite 欄位。建立固定的 1、8、32 缺口資料、跨來源與授權變更案例，封存來源、結果和 Windows 量測設定。定義 A/A 噪音、冷暖條件、耗時邊界及 50 案額度對帳。
測試以持久狀態、案例收集及可重放基線驗證。驗收 BB-01 至 BB-09 對應的基線與目標都有證據定位。
回退時保留原基線、案例清單與既有回執。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `flow_base/src/flow_base/blueprints/completion.py`、`graph/capabilities.py`、`graph/locking.py`、`tools/run_sampled_regression.py` | 鎖定基線、樣本、權限與效能門檻；可判定哪些延遲屬於盤點、資格或等待。 | 本機工作樹與發行提交不相同時保存差異。 |

### Stage 1　同來源盤點與候選比對

前置為已釘住的清冊範圍與原結果。先接正常唯讀初檢。

```text
Codex instructions — Stage 1
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
從正常預檢入口一次列出缺口。重用現有宿主觀測，將本機 Adapter 枚舉及 MCP 清冊對同輪共用。以來源、身分、授權和世代隔離，支援分頁、過期與部分結果。把清冊傳給各節點契約比對。
測試同來源多缺口、同名不同來源、分頁及裝置變更。完成 BB-01、BB-02 盤點和 BB-03 排序／缺口等價。
回退相應的觀測重用點，沿既有候選解析讀回原資料。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `graph/capabilities.py`、`graph/portable.py`、`graph/toolchain_plan.py`、`tests/test_capability_binding.py` | 八個缺口一輪清冊。三頁恰三次分頁。1、8、32 項同輪各掃一次。排序與契約等價。 | 共享工作只沿有效來源範圍，局部錯誤保留未觀測範圍。 |

### Stage 2　共用準備與有界派送

前置為候選已有分組及逐項範圍。讓兩組獨立本機能力走通預檢至資格回填。

```text
Codex instructions — Stage 2
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
重用準備 ID、BindingOperations、既有容量、資源鍵、租約、待辦和資格收據。先登記再領取。把可共用準備與逐項資格工作接到同一工作。待核准釋放執行槽；已就緒的另一組繼續。保持工作鎖內才合併及提交。
測試屏障交疊、重啟、取消、重送、過期租約及共用寫入。完成 BB-02 準備、BB-04、BB-05 版本及 BB-09 在途回退。
回退新工作至既有循序路徑，舊工作沿原租約與回執對帳。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `blueprints/binding_operations.py`、`blueprints/completion_preparation.py`、`graph/preparation.py`、`graph/qualification.py`、`tests/test_binding_operations.py` | 同配方只準備一次，兩個獨立組別可重疊，共用寫入按鍵排隊。另一組等授權不占槽。 | 避免雙重領取與未知結果重送。 |

### Stage 3　同版校閱與一次回填

前置為逐項狀態、作用域與可用收據。保留現有對話及純文字宿主。

```text
Codex instructions — Stage 3
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
沿 plan_tools、preview_import_bindings、select_bindings、advance 和 status，投影同版摘要、具名受影響範圍和原收據。利用現有公開容器。首屏放一個主操作、狀態與摘要，維持純文字與 LLM Streaming，逐項證據供展開。
測試批次回答、相同識別重送、作用域局部變更、宿主重連和取消。完成 BB-05 與 BB-07。
回退呈現及選用欄位到既有校閱，保留原工作和核准證據。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `blueprints/workflow_design.py`、`blueprints/completion.py`、`workflow_studio/src/workflow_studio/conversation/`、`tests/test_workflow_design.py` | 合併業務決定後一次回填。單一來源變更只重開受影響的選擇，CLI 與 MCP 回讀同版。 | 畫面更新競態、過期核准、把檢查中呈現成就緒。 |

### Stage 4　既有類型接線與個別優化

前置為至少 Git 證據可對照的共同流程。採現有 Adapter、工具與宿主契約的組合資料。

```text
Codex instructions — Stage 4
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
按 13 類矩陣逐項核對。先讓現有來源使用前述共用流程，涵蓋獨立的 CLI、MCP、本機程式及 Skill，再核對模型、工具往返、宿主、工作流、組合工具鏈及子代理。API 依具名 Adapter 和授權試做，既有 ASR Worker 維持檢查點與成果契約。
以用量、連線、準備次數及指紋證明各類適用範圍。完成 BB-03、BB-06 既有路徑。無法觸發的真實情境用合成資料或既有待辦留下證據和限制。
回退時各類恢復原觀測及驗收路徑。原工具及版本依既有契約讀回。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `graph/portable.py`、`graph/toolchain_plan.py`、`adapters/host_dispatch.py`、`tests/test_cli_binding.py`、`tests/test_skill_script_binding.py`、`tests/test_host_mcp_dispatch_batch.py` | 對應規格每一類的最小案例、失效條件和節省的工作。用舊能力契約及收據驗相容。 | 共享資料勿混合不同帳戶、環境、模型及計費範圍。 |

### Stage 5　A2A 合成驗收與後續實接條件

前置為共享委派來源及既有待查／取消。鎖定合成 fixture 的協定版本。

```text
Codex instructions — Stage 5
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
建立隔離合成 Agent Card、身份、版本、技能和工作回執映射。以同一來源支援多缺口，映射待補輸入、進行中、已完成、取消和結果未知。續查已知任務保留同一 ID。
使用合成資料驗 BB-06。另記後續真實接線的信任根、端點、授權和驗收前置。
回退合成委派映射，同一補綁入口可讀既有狀態及證據。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `blueprints/binding_operations.py`、`adapters/` 既有回執映射、`tests/fixtures/` 合成委派測具 | 卡片世代變更、錯誤回執、工作 ID 衝突、未知結果、取消及續查均有可重播證據。 | 實際來源接線保留在後續驗收。 |

### Stage 6　端到端量測與開關

前置為同場景具名輸出等價。Stage 0 已固定效能門檻。

```text
Codex instructions — Stage 6
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
接現有事件與量測方法，記錄盤點、比對、準備、資格、提交、授權等待及各輪呼叫量。建立切換循序與批次的隔離候選。以 Windows 實作 A/A，原負載冷暖各至少 40 對有效配對。
依 BB-08 門檻及 BB-03 語義判定採用。噪音過大、證據不足或其他門檻失敗時沿循序路徑，留原始觀測。
回退新請求的批次切換，持續使用既有回執與在途對帳。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `tools/benchmark_workflow_finalization.py`、`tools/compare_workflow_finalization.py` 所用方法、底座既有可觀測性與獨立候選目錄 | 提供可重算 p50／p95、呼叫數和狀態等價證據；一項門檻失敗時系統維持適用基線。 | 避免把單輪解析改善推算為整體交付改善。 |

### Stage 7　原生 Windows 整合、回歸與邊界驗收

前置為新舊入口、配對與回退證據可重播。從儲存庫根使用當次授權。

```text
Codex instructions — Stage 7
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
從正常設計及重綁入口驗 13 類覆蓋、MCP 分頁、A2A 合成例、故障與純文字呈現。驗證 CLI 與 MCP 同一版次、現有收據、升級及回退。用抽樣器固定原生 Windows 50 案和種子，對帳當次累計的具名案例與核准範圍。
完成 BB-01 至 BB-09 的證據對帳，分開實際通過、環境跳過及未驗。檢查必需候選的任何失敗或缺證。
回退新候選，使用原版本、備份與既有檢查點接續。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `tests/`、`tests/studio/`、`tools/run_sampled_regression.py`、隔離候選包 | 保存種子、清單、測試及相容結果。特別核對授權撤回、來源混淆、過期收據、未知結果。 | 多批次重複採樣影響授權與可對帳性。 |

### Stage 8　規格索引、操作指引與候選交接

前置為前述驗收與未驗清單已核對。

```text
Codex instructions — Stage 8
在 E:/PycharmProjects/RoutineKeel 從根目錄開始。依 AGENTS.md 讀 DEVNOTE、子樹指引及 docs/specs/batched-capability-binding/technical.md。
把用法、支援邊界、回退點、公開欄位及資料留存更新到既有文件與 DEVNOTE。驗收索引附實際候選指紋、測試清單、量測和回退回執，標示 A2A 合成與實接狀態。
驗證本機連結、追溯實際結果和回退命令。完成時交付可定位的候選及需求驗收紀錄。
文件按已驗收的對應版本復原，保留原證據及歷史。
```

| 檔案／測具 | 測試與 DoD | 主要風險 |
| --- | --- | --- |
| `docs/specs/batched-capability-binding/`、`flow_base/docs/blueprint-install.md`、`docs/specs/README.md`、`DEVNOTE.md` | 版本與實際證據可追溯、回退可重跑，各類及後續階段可讀。 | 規格、實作、候選和正式發布須依各自實際收據寫明。 |

[技術規格](technical.md) · [白話規格](user.md)

### 規格交付驗證

2026-12-08 已核對三份文件的標題與本機連結、13 類能力、BB-01～09、Stage 0～8 與唯一 Codex 版 instructions。白話禁語檢查通過，Documa 已解析三份 Markdown。兩張 SVG 已以中文字型渲染並逐張檢查。實作、效能量測與產品驗收依各階段取得證據。
