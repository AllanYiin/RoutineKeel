# Stage 4D　工具、圖形工作量與成本

Stage 3 已有原版與候選的隔離比較；Stage 4C 的模型路由報告也保存同批案例、合格分母及失敗請求收據。依使用者指示，前一階段已失敗的字幕與視覺驗收分別保留並暫置。這些結果沿用原品質門檻，詳見 [Stage 4C](stage4c.md)。

## 開發基線

| 規則群 | 已有基礎與待驗範圍 |
| --- | --- |
| TOOL-02、04、06、07、10、11 | 已能分離 Graph 領取、工具提交與供應商請求，且有本機批次試做、工具鏈合約及綁定資格可沿用。按原生集合查詢、固定資料映射、無依賴散發、重複讀取、固定腳本與小輸入交叉點逐項驗收，保留順序、權限及外部副作用邊界。 |
| GRAPH-02、03、04、05、06、07、08 | 既有 Graph 可觀測停止原因、已選分支及宣告迴圈上界。擬從已執行節點與實際資料依賴核對重算、未消費輸出、相依分支與工作量放大，分開驗證規劃試做上限。 |
| COST-07、08、09 | `registered_workflow_api` 已分開正規化 token 與依設定費率估算的 USD，宿主對話用量分開列示。Graph 可保留部分供應商請求的結算狀態。LLM-03 已能在同一批本機案例中按合格數統計所有模型請求。進一步核對不同服務、幣別與非 token 原始單位，以及正式交付的合格分母和缺證。 |

先核對用量資料的正式來源。依現有請求識別碼去重，分開估算、實收、未知與本機運算，同一工作若含多種計費，按服務、單位與幣別保存分項。保留無合格交付時的總用量，分母為零的單位成本顯示不可計。

已執行三組基線測具。直接 API 的一筆請求經預留、結算和重送後，仍只計一筆，回報 50 個輸入和 10 個輸出 tokens，並保留 3 個推理 tokens。金額為設定費率推算的 32 微美元，供應商實收未知。混合工具測具含一筆圖片和一筆音訊請求，兩筆請求皆可定位，按張、秒及兩種貨幣的金額目前缺少正規化欄位。Graph 測具的四次迴圈宣告超過一筆模型呼叫限制，既有靜態投影已顯示差異。見 `dist/workflow-efficiency-audit/stage4d/baseline-receipts.json`。

正式規則與各項驗收依 [規則矩陣](rule-matrix.md) 和 [階段計畫](implementation-plan.md)。

## 供應商計量與合格交付

`routinekeel/usage` 的既有回執可附 `metering`，包含服務、原始計量單位、幣別、金額、實收或估算來源及價格版本。金額和小數數量保留精確的十進位值。模型 token 繼續使用原對帳方式，現行費率推算與供應商回報金額各自保留。價格指紋也會保留在新版直接 API 收據，舊收據仍可讀取。

`efficiency_inspect` 的 `cost_accounting` 以服務和原始單位列用量，金額再按幣別、來源和價格指紋分項。同一請求的重送只計一次，更正採最新可核對的結算，衝突的收據保留缺證狀態。未結算及未回報金額的請求均有計數。本機模型 token 與 Worker 的裝置、處理項目及耗時各自保留。

合格交付數來自正式發布記錄。Graph 從宿主回填續跑後，以同一 session 的交付證據回查。預覽和已終止未交付的 Run 顯示零個合格交付，實收仍在總額，單位成本顯示不可計。只查節點或 Step Attempt 時，報告保留該範圍用量，合格分母留空。

受控 MCP 案例回傳 2 張圖片與 8.25 秒音訊，以及 TWD 12.50 和 USD 0.25 的兩筆供應商回報金額。重送圖片收據後仍只計兩筆供應商請求。正式發布的案例取得一個合格交付；只存預覽與 Graph 失敗的案例均保留兩組金額及零分母。直接 API 另以兩組設定費率產生 20 與 25 微美元的估算，兩組價格指紋分列。見 `cost-metering-final.xml`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4d-cost-metering-final` 建置並通過 APSM strict。先前兩次封裝在原始碼仍更新時被位元組一致性檢查拒絕；最終封裝由固定的原始碼重新建置。五份 ZIP 的 CRC 與 SHA-256、40 項 wheel 來源檔副本及兩份 MCP 指南相符。88 項候選回歸通過、零跳過。直接載入候選 wheel 重算本機測具時，保留兩種幣別與失敗請求的已回報金額，零分母的單位成本留空。見 `cost-metering-package.xml`、`cost-metering-observed.json`、`cost-metering-package-audit.json` 與 `cost-metering-wheel-smoke.json`。

## 迴圈止損與純計算共用

GRAPH-02 可讀取一般 `repeat_until` 的完成輪次、已核定的無進展上限及實際停止原因。受控執行在寫入迭代檢查點後中斷，重啟時仍在第一個重複狀態送交既有的人審路徑。也驗證條件已達成時優先交付，以及沒有宣告進展門檻、實際重複後達到最大輪次的情況。

GRAPH-03 對照同一父迴圈、同一子步驟與同一輸入結果指紋。可由藍圖宣告 `cache_iteration_pure_tasks`，再用已核准的設定檔讓同一迴圈的 `text.copy`、`text.upper` 和 `json.identity` 共用同一份純計算成果。鍵包含父 session、迴圈執行輪次、計畫與工具契約。重啟從相同 scope 查核結果，另開工作時各自計算。重複項目保留自己的 ID、順序和輸出，即使兩個不同的輸入剛好得到相同輸出，也各自執行。

GRAPH-04 在同一 Graph session 核對重複執行及可回查來源的共用。以原有 `cache_pure_tasks` 設定做菱形圖比較，兩條路徑的相同純計算由兩次執行變為一次執行、一次已核對的重用，交付仍為相同的具名輸出。見 `graph-work-targeted-final.xml`，其中亦核對只設定 `cache_pure_tasks` 的設定檔依原範圍處理跨迴圈項目。

五組交錯配對各有四個項目。兩種配置的完整輸出、項目數與順序一致，實際純計算合計由 20 次降為 14 次，另外六筆是可回查來源的重用。測具的候選組五組都更慢，配對中位差約增加 11.88 秒。這批測具是小型字串運算，時間包含檢查點、程序實際 I/O 與當次機器負載。依使用者指示，暫置這批候選的效能採用，保留原來的品質門檻與實測結果。另有較重的純工作時，應以相同輸出及總耗時重新比較。見 `dist/workflow-efficiency-audit/stage4d/graph-work-paired.py` 與 `graph-work-paired.json`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4d-graph-work` 建置並通過 APSM strict。五份 ZIP 的 CRC 與 SHA-256、28 份 wheel 來源檔副本相符。78 項候選回歸通過、零跳過。直接從候選 wheel 驗證重啟後停止、跨迭代共用與同 Graph 分支共用三種情況。見 `graph-work-package.xml`、`graph-work-package-audit.json` 與 `graph-work-wheel-smoke.json`。

## 分支、資料依賴、基數與規劃

- **GRAPH-05** 以實際選路及節點事件核對未選分支。重新選路時，舊分支之前做過的工作仍可追查，當前跳過狀態依這一次的選擇計算。對已完成的 Graph，核對具名交付、當前加入的分支、校閱輸入、Pattern 驗收與節點檢查等消費者。受控模型派送中，未被當次流程使用的模型輸出埠會出現在報告。將該結果納入具名交付後，對應警告解除。
- **GRAPH-06** 在沒有分支的 Graph 中辨識內建純工作之間的顯式順序依賴。節點仍需使用資料來源，或可沿其他依賴找到同一前置時，不列為可比較的單純順序邊。移除測具中的單純順序邊後，具名交付逐欄相同；這份證據只證明測具可比較，正式排程與延遲另依故障、取消、審查和資源條件驗證。
- **GRAPH-07** 按實際選路或宣告的備援核對 Join 的指紋及陣列埠筆數。三筆及兩筆的輸入各自回傳，來源內的重複項目仍存在。巢狀 `foreach` 的外層實際完成兩筆，內層分別完成兩筆與一筆。報告保留各層實績與宣告上限，Graph 的原生 Join 契約是具名資料轉送。其他工具做鍵值合併或多對多配對時，仍須核對其專屬基數和計量。
- **GRAPH-08** 工作報告以搜尋檢查點指紋核對已評估數及切片上限。另以已通過資格的內建 Adapter 測試重新開啟補強工作，沿用既有綁定且搜尋評估數為零。變更工具觀測時，原搜尋檢查點失效並建立新範圍，保留其他可行替代的資訊。

分支、Join 與資料依賴案例見 `graph-routes-targeted.xml`，規劃、巢狀展開與實際消費者案例見 `graph-planning-fanout-final.xml`、`graph-unused-model.xml`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4d-graph-routes` 建置並通過 APSM strict。五份 ZIP 的 CRC、SHA-256 及 20 份 wheel 來源副本均核對一致。78 項候選回歸全數通過、零跳過。從候選 wheel 實際執行陣列 Join、巢狀展開及資料依賴對照，輸出一致。見 `graph-routes-package.xml`、`graph-routes-package-audit.json` 與 `graph-routes-wheel-smoke.json`。

## 工具派送、集合查詢與接續

| 規則 | 已核對範圍 |
| --- | --- |
| TOOL-02 | 一次 MCP 工具提交各走逐筆與原生集合查詢。實際 HTTP 服務記錄 4 對 1、100 對 1 次請求，結果逐值及順序一致。反轉四筆結果會標出順序未核對。0 筆逐次路徑送出 0 次，1 筆兩條路徑各送出 1 次。 |
| TOOL-04 | 已安裝流程的具名 `text.copy` 取代固定模型轉送，三個獨立執行案例的呼叫從 3 次降到 0 次。需語義判斷的留出案例會使比較失敗，舊版仍可執行。通過的候選實測採用及回復原版。 |
| TOOL-06 | 真正重疊的派送視窗與每個請求 ID 都可查。兩個已知輸入在同一輪送出，結果和原順序一致，受控宿主從 3 個模型回合降到 2 個。依賴上一個工具結果的案例仍保留分輪。 |
| TOOL-07 | 原配置逐次執行。核准 `reuse_verified_pure_calls` 後，內建純工具的兩個相同請求只派送一次，兩個邏輯 ID、回覆及額度仍分開。也驗證跨工具輪同一領取、外部唯讀工具各自執行，以及失敗或結果不明時沿用原收據狀態。 |
| TOOL-10 | 固定版本本機 Adapter 有已執行的兩筆資格案例、鎖定及隔離安裝證據。執行沿用已鎖定的 Adapter，檢查工具清冊時沿用已資格綁定，搜尋評估數為 0。改動鎖定資料會被拒絕。 |
| TOOL-11 | 兩輪 Windows 測具均顯示，單筆派送兩路接近，100 筆的集合查詢約 0.65 秒，逐次約 1.98–2.00 秒。量測包含一次 MCP 啟動、往返與結果對帳。每個尺寸每輪只有一組配對，部署的通用交叉點待觀測。 |

`tool_submissions` 保留實際派送與供應商請求，`tool_reuses` 可查回同一領取中的來源。集合輸入和輸出只在效率報告留筆數、順序指紋及回傳位元組。這組資料來自本機受控工具與供應商測具，正式外部服務的限制及實收依各服務實際收據判斷。回復時重選原綁定或移除純工具重用的選項並重新確認綁定。

`tool-dispatch-targeted-v3.xml` 有 19 項通過。`tool-dispatch-regression.xml` 有 134 項通過、15 項原生模型測具略過、6 項未選。以 `tools/release.py --candidate workflow-efficiency-audit-stage4d-tool-dispatch` 建置並通過 APSM strict。`tool-dispatch-candidate.xml` 有 72 項通過，封裝稽核檔 `workflow-efficiency-audit-stage4d-tool-dispatch-audit.json` 核對五個 ZIP、20 個 wheel 來源副本及兩個說明檔。這些證據均位於 `dist/workflow-efficiency-audit/stage4d/`。
