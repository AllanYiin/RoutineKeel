# 規格整理 v 1.2.0

## Codex 分階段開發計畫

目前宿主是 Codex Desktop。本文件提供單一 Codex 版本。每階段先讀本文件、同目錄的 technical.md、儲存庫根 AGENTS.md 及受影響子樹指引。在既有合適 checkout 作業，保留原有修改。下列 instructions 每次貼一段即可，前一階段的來源指紋與測試回執是下一階段的輸入。

### Stage 0 — 固定基準、入口與回復證據

**目標與前置條件**

確認當前 Git 來源、依賴、合適工作區及目標候選。前輪已提供 Windows PoC 證據。以本階段重跑取得的收據作開發基準。

#### Codex Instructions

~~~text
從 RoutineKeel 根目錄執行 Stage 0。讀 AGENTS.md、flow_base/AGENTS.md、DEVNOTE.md 與 docs/specs/toolanything-integration/technical.md。確認工作樹、依賴、正常入口、工具選用環境、資料保留與現有回復程序。
檔案定位請查 flow_base/pyproject.toml、docs/maintenance.md、flow_base/src/flow_base/adapters/host_inventory.py、host_dispatch.py、tests/test_host_mcp_dispatch.py。測試素材與收據放隔離候選目錄，不改原工作區設定。
以鎖版 RoutineKeel 及 ToolAnything 執行原始單次 CSV 資格、安裝和 Run，保存來源與 ZIP 指紋、CPython/MCP 版本、環境清單、PID 啟動數、輸出、既有回執及回退查詢結果。重跑現有宿主派送與圖形安裝定向回歸。
交付基準收據、測試命令及 PASS/FAIL/BLOCKED。DoD 為基準正常、來源可重建、舊 Run 和收據可查。紀錄尚未取得的原生平台證據。
~~~

**風險與回滾**

環境安裝或候選下載應限定隔離位置及固定來源。基準區可以重建。既有流程、設定與成果維持原位。

### Stage 1 — 交付選用 ToolAnything 接入

**目標與前置條件**

Stage 0 有可重跑的既有派送基準。完成首個真實的選用工具接線、安裝與執行切片。

#### Codex Instructions

~~~text
執行 Stage 1。依 technical.md TA-01、TA-02、AC-01，在 examples/toolanything/ 加最小 CSV 範例、合成資料、無私人路徑的受信來源設定樣板及獨立固定版本準備指引。以實際 ToolAnything stdio 實作登錄原有 CSV 檢查工具，使用隔離 TOOLANYTHING_HOME。
沿 flow_base/docs/blueprint-install.md 的 ROUTINEKEEL_HOST_SOURCES 設定、tools/list、具名輸出對映、資格與已安裝 Run。重用 host_inventory.py 與 host_dispatch.py。若發現真實缺口，以同版測試最小修補並保留效果證據。
新增或擴充 tests/test_host_mcp_dispatch.py 的定向案例，ToolAnything 實機測試使用隔離環境。保存工具探索及授權收據、合成資格、安裝、Run、Artifact 與 ToolAnything CLI 結果對照。
輸出範例路徑及可重跑命令。DoD 是未授權工具不可派送、探索與合成資格不執行實際工具，已安裝 Run 的資料埠與原工具一致，產品預設依賴不需要 ToolAnything。
~~~

**風險與回滾**

工具版本或輸出變更時要求重驗。移出該選用來源即可停止新的 ToolAnything 綁定，原定稿、Run 和回執留存。

### Stage 2 — 修正契約變更與中斷診斷

**目標與前置條件**

Stage 1 的真實工具正常。可重現省略原回執或誤將契約變更顯示為連線中斷的案例。

#### Codex Instructions

~~~text
執行 Stage 2。依 technical.md TA-03、AC-02，從 flow_base/src/flow_base/adapters/host_dispatch.py、flow_base/src/flow_base/observability/errors.py 及 tests/test_host_mcp_dispatch.py 定位派送前 FlowError 在 MCP 生命週期的行為。
修正契約變更診斷在子程序關閉後可保留具名原因及原 session。維持原入口外框，區分真正連線失敗、撤權、工具回傳不符與已送出但結果未知。已領取操作須由既有回執決定下一步。
加入合約漂移、真斷線和重送負例。以真實 ToolAnything 變更 Schema 驗證零工具呼叫；確認合法完成與中斷待對帳保持既有狀態。
輸出根因、改動和實際回覆證據。DoD 為 CLI 可依錯誤類別採取正確下一步，誤判可以用測試重現，單次回歸通過。
~~~

**風險與回滾**

避免改變既有機器讀取回覆的必要欄位。若需回退診斷變更，以原候選重驗資料與工具行為，並保留已保存的操作證據。

### Stage 3 — 實作選用的單批連線重用

**目標與前置條件**

Stage 2 診斷及派送回歸通過。沿既有並行就緒、領取和對帳模型實作有界批次。

#### Codex Instructions

~~~text
執行 Stage 3。依 technical.md TA-04、TA-05、AC-03 至 AC-05，在 flow_base/src/flow_base/cli.py 和 adapters/host_dispatch.py 加 host-dispatch-batch 的唯讀預覽及明示執行，重用既有 WorkflowService 及回執。
清單只由受信宿主執行，同一工作區、身分、session、已安裝版本及來源。單批 2–16 項、最多 120 秒、使用一個本機 stdio 程序，每項仍強制重新列工具並驗證當前權限、版本、合約、待辦與領取狀態。每批只一項在送，已有回執的項目用原結果。擋下自動重送結果未知的工具請求。
照既有 error catalog 及 JSON 信封輸出遮罩後摘要。用 tests/test_host_mcp_dispatch.py 或鄰近的 tests/test_host_mcp_dispatch_batch.py 覆蓋權限漂移、重送、同時領取、異常退出、逾時及子程序清理。
提供 CLI 範例、逐項回執和生命週期證據。DoD 為一個合格五項批次只開一個子程序，逐項回執仍可查；不合格批次在領取前停止。功能預設關閉且可獨立關閉。
~~~

**風險與回滾**

子程序提前退出或現場授權改變時停止後項，回到原待辦狀態處置，避免把批次狀態當作工作流權威。把批次設定關閉即可回到單次入口。

### Stage 4 — 驗證整合、失敗邊界與效能

**目標與前置條件**

Stage 1–3 定向通過，Windows 可取得同版候選及鎖版環境。保留原始測試收據。WSL 與其他平台等使用者明確授權再驗收。

#### Codex Instructions

~~~text
執行 Stage 4。依 technical.md AC-01 至 AC-07，核對已安裝端到端、斷線、部分完成、撤權、共用來源、同時領取、回復及關閉具名批次的已有收據。本次功能驗證限 Windows。
從 repo 根用 tools/run_sampled_regression.py 於 Windows 的底座與 Studio 合併測例池隨機不放回抽取 50 案。保存種子、pytest node ID 與結果，標記抽樣沒有覆蓋的行為。整庫及其他平台的回歸須先取得當次明確授權。
正式效能另依規格收集 A/A、30 組以上配對與單次比較。當前執行範圍限 Windows，其他平台等待另行授權。計時包含派送頭到各自回執及程序關閉。保存樣本、失敗、PID 計數、結果／回執指紋、平台、版本與候選 SHA。
輸出逐項及逐平台 PASS/FAIL/BLOCKED。DoD 是功能相容及安全負例達標，批次只有在兩平台的正式效能門檻通過才列為可採用。基礎接入可按獨立證據判定。
~~~

**風險與回滾**

樣本噪音、候選不一致或平台缺證時，保留原結果及補驗條件。全程在隔離目錄試跑，失敗時保留關閉的批次配置。

### Stage 5 — 完成使用文件與候選交付

**目標與前置條件**

取得 Stage 4 的實際收據和分項判定。以驗收結果決定交付範例及哪些模式可用。

#### Codex Instructions

~~~text
執行 Stage 5。對照 docs/specs/toolanything-integration/technical.md 和 Stage 4 收據，更新 flow_base/docs/blueprint-install.md、docs/maintenance.md、examples/toolanything/README.md 及同規格目錄驗證紀錄。
用清理過的環境重跑文件中的準備、工具探索、試做、安裝、選用批次與停用步驟。將來源支持、支援平台、版本、預設值、錯誤、對帳、範圍與回復方式寫清楚，區分隔離量測與產品量測。
輸出候選 SHA、實際支援方式、收據索引及可回跑命令。DoD 為使用文件可實際操作，未完成平台或效能不會被標示已放行，回復方式已在隔離候選驗證。
~~~

**風險與回滾**

文件、範例與候選要對應同一版本。正式採用、發布或私人工作區變更依另行授權辦理。
