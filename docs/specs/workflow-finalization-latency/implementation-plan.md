# Codex 分階段開發計畫

目前宿主是 Codex 桌面，工作區為 RoutineKeel 原生 Windows 開發目錄。以下各階段可直接交給 Codex。開發過程使用同一份 50 個不重複 pytest node ID 的 Windows 隨機回歸清單。故障注入、時限對照與整包走查使用獨立候選環境，避免另啟一批 pytest。涉及候選資料庫遷移時先備份並驗證還原。

## Stage 0｜建立可對帳的基線

- 前置與目標。讀根目錄與受影響子樹 `AGENTS.md`、交接、本規格以及既有安裝與能力綁定契約。確認定稿、補強、候選打包、安裝、正式 Run 的共同入口。
- 檔案。`technical.md`、`flow_base/docs/blueprint-install.md`、`docs/specs/batched-capability-binding/verification.md`、`tools/run_sampled_regression.py`。
- 驗證與 DoD。保存冷暖與缺依賴的基線，列出 T0 到回覆、安裝及就緒各段時間。選定 Windows 候選環境，保存隨機種子及單一樣本清單。核對首版並行度與背景預算，明列需要真實片段授權的範圍。
- 風險與回滾。環境噪音可能影響小型流程，記錄機器狀態及重跑結果。基線僅使用隔離工作區。

### Codex Instructions

```text
在 RoutineKeel 根目錄讀 AGENTS.md、適用子樹及本規格。用原生 Windows 隔離候選重播小型本機案、缺依賴案和課堂案的歷史收據。記錄持久化 T0、回覆、安裝及就緒時間，確認 600 秒定義與操作預算可量測。用專案抽樣器保留一批 50 個不重複 node ID 的清單及種子。本階段交付可重跑路徑與基線證據。
```

## Stage 1｜定稿立即收件與可續作的安裝

- 前置與目標。Stage 0 已定位同一設計的提交、讀取、回復及候選安裝入口。定稿先返回持久化收據，維持原安裝路徑可正常提交。
- 檔案。`flow_base/src/flow_base/blueprints/workflow_design.py`、`completion.py`、`completion_store.py`、`completion_delivery.py`。
- 驗證與 DoD。CLI／MCP 同版重送等價。慢工具不佔用提交或狀態讀取，斷在處理前及安裝切換後都能定位同一嘗試。覆蓋 WF-01 的快速回覆及 WF-02、WF-04 的時限與中斷。
- 風險與回滾。相容舊客戶端、不可重設截止。以可切換候選與備份恢復，舊路徑無法理解的新狀態留給支援的 Runtime 對帳。

### Codex Instructions

```text
在同一 work_id 保存定稿收據與 600 秒絕對截止，讓 submit、resolve 和 status 在慢任務開始或卡住時仍可回覆。沿用短命本機處理程序和現有安裝對帳。實作短鎖、原請求重送及逾期觀測，加入 CLI／MCP 的正常入口驗證。保留相容的回覆欄位及錯誤語義。交付時附故障注入的原案收據。
```

## Stage 2｜能力缺口用 `foreach` 平行補強

- 前置與目標。Stage 1 已有可領取的持久化工作。沿用操作表、租約及收據，把必要能力缺口逐項展開，依賴圖和資源配額只限制有關的項目。
- 檔案。`flow_base/src/flow_base/blueprints/binding_operations.py`、`completion_preparation.py`、`completion.py`、`graph/qualification.py`、`execution/queue_worker.py`。
- 驗證與 DoD。WF-03、WF-04。獨立工作產生重疊時間，分享同一依賴只準備一次，GPU 等有界資源不超額，一項失敗不影響其他獨立項。逾時有可重試或等待條件。
- 風險與回滾。外送、付費、重複寫入及 GPU 爭用透過執行前檢查、獨占及對帳處理。診斷開關可以循序使用同一批收據。

### Codex Instructions

```text
把補強工作做成底座內部 foreach，沿用既有 BindingOperations 的 operation_id、版次、租約和收據。以型別化相依與配額派送獨立項目，每項完成立刻提交，具名失敗只阻住相依項。驗證同一依賴一次準備、合規續作、正式 Run 資源優先、舊世代回執不覆寫現況。保留既有業務流程 foreach 契約。
```

## Stage 3｜先裝可安全封存的版本，再驗能力

- 前置與目標。Stage 1 有定稿與安裝時限。Stage 2 有逐項背景能力。引入真正的待就緒安裝與共用正式執行查驗。
- 檔案。`flow_base/src/flow_base/blueprints/installer.py`、`completion_delivery.py`、`graph/runtime_environment.py`、`core/service_execution.py`、動態工具與本機 run 入口。
- 驗證與 DoD。WF-01、WF-04、WF-05。具名缺口隨真實安裝回執呈現，補強後可啟用同版。破包與錯誤權限仍擋所影響操作。正式入口統一拒絕缺必要資格的版本，正常已就緒流程照原契約執行。
- 風險與回滾。安裝判定可能被誤讀為可執行。舊讀取端須明確不相容或觀測待就緒。若儲存異動，先備份核驗、隔離升降級，回退前讓未完工作可讀回。

### Codex Instructions

```text
依 technical.md 拆分安裝完整性、正式執行資格與成品品質證據。讓可攜、完整的來源即使缺模型或合理待補綁定也能完成原子安裝。安裝後用本版本的證據啟用就緒狀態。讓所有正式執行入口共用必要資格、權限與環境檢查。候選保留舊入口、完整性拒絕測例、可回復安裝與回執比對。
```

## Stage 4｜合併校閱與清楚呈現進度

- 前置與目標。Stage 1–3 已輸出可查狀態。宿主一次取得固定版次摘要與完整流程索引，畫面可查看逐項結果。
- 檔案。`workflow_studio/src/workflow_studio/conversation/`、`flow_base/src/flow_base/blueprints/workflow_design.py`、`workflow_studio/docs/host-conversation.md`、同目錄 SVG。
- 驗證與 DoD。WF-06。在 Codex、CLI／MCP 核對收據、狀態與重新連線。Claude Code 依同一契約驗證可讀投影，實際宿主不在候選環境時保存未覆蓋項。核對鍵盤操作、完整流程可展開及 LLM Streaming。
- 風險與回滾。舊客戶端保留原分頁。保留狀態欄位向後相容，前端可退回原呈現。

### Codex Instructions

```text
實作一次讀取的同版校閱摘要與索引，完整流程依舊可展開。給安裝中、已安裝待補強、已安裝待驗證、可執行及逾期具名提示。畫面與舊宿主共用權威收據。保留 LLM Streaming 及附件等比預覽，使用者關閉重開能回到同一工作。驗證本版可見狀態與 CLI/MCP 結果一致。
```

## Stage 5｜測試與候選驗收

- 前置與目標。Stage 1–4 已各有可回復候選。由專案根完成 Windows 正常入口、故障注入、回歸及隔離包內實測。
- 檔案。`tools/run_sampled_regression.py`、本規格 WF-01–08、候選下的樣本、收據、耗時紀錄和回退證據。
- 驗證與 DoD。逐項對照 WF-01–08。假時鐘驗邊界，原生候選實際計時驗收 600 秒。重送、關閉 Worker、重開舊庫、忙碌資源和損毀套件須有反例。課堂品質驗收使用經授權真實片段，缺片段時將該項留待補驗。隨機 50 案結果可重播，切勿執行整庫或非 Windows 回歸。
- 風險與回滾。將環境障礙與實測逾時原樣保存。未達必要條件時保留候選，不套用正式環境，修正後沿相同測例復驗。

### Codex Instructions

```text
從儲存庫根執行原生 Windows 驗證，沿 Stage 0 固定的 50 個隨機 node ID，保存實際案例與結果。以隔離候選做 WF-01–08 正常入口實測、時限與程序中斷注入、舊版及回復驗證。標記課堂真實片段是否有授權與證據，不以合成品質測例代填。輸出每一項的計時、收據、結果與未覆蓋範圍。
```

## Stage 6｜文件交付與接續

- 前置與目標。Stage 5 有實測報告。把定稿、續作、安裝與就緒提示更新到操作文件，交付可還原候選和原案接續入口。
- 檔案。`workflow_studio/docs/host-conversation.md`、`flow_base/docs/blueprint-install.md`、`docs/maintenance.md` 涉及的操作段落及 `DEVNOTE.md` 的當次驗證摘要。
- 驗證與 DoD。文件連結、狀態提示與收據逐項對齊。交付候選識別、摘要、失敗項與回退方式。正式部署及發布依實際授權。
- 風險與回滾。若落地行為與契約有落差，先修正工程或回到規格確認，文件同步標示實際可用範圍。依候選原生回復路徑處理。

### Codex Instructions

```text
整理實測通過的安裝、補強與就緒行為，把證據對齊操作文件和 DEVNOTE。附候選、收據、逾期與復原證據。交付可重新執行的操作與驗收步驟，明列待補事項。正式部署、發布、外送素材和付費資源依當次實際授權。
```
