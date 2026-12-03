# ToolAnything 整合驗證

## 階段收據

| 階段 | 觀察結果 | 證據與限制 |
|---|---|---|
| 0 基準 | Windows 已有 ToolAnything 0.1.0／MCP SDK 2.3.0 的隔離單次安裝、Run 及回執，18 項既有派送與圖形安裝測試通過。 | 基準 RoutineKeel 來源 6b3583e0447a8677a6cbedf56da76e9a056f65bc。產品既有測試包 SHA-256 588fc6e435f43acd3c873c9e2fe94accff1f47d2803f89a6f119ab064ecd9cb7。 |
| 1 選用接入 | Windows 真實 ToolAnything CSV 範例由已安裝工作流取得 2 列、2 欄及 name、qty 標頭。 | Run run_de3b858ea9234a25847b7437ec37d291。資料與工作區隔離。 |
| 2 診斷 | CLI 以原 CAPABILITY_UNAVAILABLE 信封保留 HOST_TOOL_CONTRACT_CHANGED 與 review_rebinding。和真斷線的兩項測試通過，兩者都尚未領取且零工具呼叫。 | tests/test_host_mcp_dispatch.py 的合約漂移／斷線參數案例，恢復後由原待辦取得結果。 |
| 3 單批重用 | Windows 15 項批次及圖形排程定向通過。五項只啟動一個子程序，逐項有回執。重送不增加實際呼叫。 | tests/test_host_mcp_dispatch_batch.py 與 tests/test_graph_scheduler.py。另通過跨單次競態、取消清理、跨工作拒絕與批次上限四項。 |
| 4 跨平台與效能 | 候選 713a3e445ae6c372db5b299456046cac8d4da001d69d6b998ab05e33f1d68750 已通過 Windows 與 WSL 的安裝、離線重啟、CLI／MCP 與回復。WSL 已安裝候選實接 ToolAnything 的 CSV Run `run_f85d2077675d4eeabb74f2ff91d62797` 通過。Windows A/A、批次及相同磁碟區單次效能全數達標。 | 隔離來源提交 5d9f972b10336955504e18249323b9cca5ef5dc9。Windows 的 10 組 A/A、30 組批次及同磁碟區 30 組單次配對已依原始收據對帳。WSL 正式效能驗證依當次授權辦理。 |
| 5 文件與交付 | 設定、停用、Windows 抽樣與效能指令已寫入使用指南。整包指引明確標示 CSV 範例及鎖版環境位於原始碼儲存庫。 | 已測包與原始碼文件的版本各按收據定位。批次採用等待 AC-06 所列的雙平台效能證據。 |

## 重跑與證據索引

執行 [維護指南](../../maintenance.md#toolanything-整合驗收) 的 Windows 抽樣回歸及已授權的效能命令，並保留同版候選 ZIP、環境版本與逐樣本資訊。ToolAnything 原始碼封存使用提交 16b9f0f9eb6947540a54594a148f1cd32860e287，原始碼 ZIP SHA-256 為 9c40289d6ee602422cd39920f909fb5801ea30a0c346ecd8247030c8dd6a9aff。

本機階段紀錄位於隔離 ToolAnything PoC 目錄的 goal-stage0-tests.xml、goal-stage1-example、goal-stage2-tests.xml、goal-stage3-retest.xml、goal-stage4-edges-r3.xml 與 development-pair-check/comparison.json。新候選來源包與原生整庫證據保存在 dist/toolanything-devloop。量測報告的 sample_only、fail 與數據缺漏沒有正式放行效力。

較早的完整驗證紀錄位於 dist/toolanything-devloop。Windows 冷準備逾時後，同一 ZIP 在 windows-installed-v3-offline 完成安裝、離線重啟與復原驗證。舊 Windows 整庫和量測等待程序依新範圍停止，原始日誌留存。較早 WSL 正式比較在工具清冊過期時停止。

獲得 WSL 當次授權後，沿用 `dist/toolanything-devloop/release-v3/` 的候選 ZIP 與 `dist/candidate-dynamic-workflow-tools-r2/release/` 的基準 ZIP，先將兩個 SHA-256 與該平台的安裝收據核對。使用本版 `tools/verify_toolanything.py`、鎖版的 ToolAnything Python 及新的 WSL 原生檔案系統輸出目錄。這個效能入口可直接執行，無須等待來源整庫測試或舊比較啟動器。

## Windows 隨機抽樣回歸

- 候選來源為 0f10724，ZIP SHA-256 為 2db0629360daaec1461ecb839702bc4ed6030a2a0c2ac54f45f1adab327632df。
- 從 1,857 個 node ID 隨機抽出 50 個。種子為 7286890311838112848。底座 30 個中 27 通過、3 跳過。Studio 20 個全數通過。以原始收集清單和同一種子重算，抽樣結果一致。
- 收據及各案結果位於 dist/sampled-regression-win-0f10724-r2。三個跳過項目皆有 POSIX 環境前提。此收據覆蓋本次 Windows 採樣範圍。正式批次效能及延期平台仍依各自關卡判定。

## Windows 正式效能量測

- 使用已安裝候選 713a3e445ae6c372db5b299456046cac8d4da001d69d6b998ab05e33f1d68750 與已安裝基準 588fc6e435f43acd3c873c9e2fe94accff1f47d2803f89a6f119ab064ecd9cb7。兩個 ZIP SHA-256 均與安裝收據相符。
- 為避免已知的工具清冊過期，各臂都在計時前確認清冊有效期涵蓋派送時限，必要時刷新。清冊準備、已就緒待辦建置、逐案收據驗證及計時邊界依量測器處理。
- 四筆暖機另存。正式樣本中的兩個模式各有五次工具呼叫與五份回執，逐項模式啟動五個子程序，批次模式啟動一個。

| 驗收 | 基準 p50 / p95（秒） | 對照 p50 / p95（秒） | 結果 |
| --- | ---: | ---: | --- |
| A/A，10 組 | 8.474 / 9.111 | 8.575 / 8.985 | 比值 1.012 / 0.986，通過噪音範圍。 |
| 五項逐項派送 vs. 批次，30 組 | 8.548 / 9.551 | 2.882 / 3.314 | p50 減少 66.3%，p95 減少 65.3%，通過。 |
| 舊版 vs. 候選單次派送，30 組 | 3.037 / 4.477 | 3.247 / 4.903 | p95 增加 9.50%，在 10% 上限內。 |

以原始配對資料重算 p50、nearest-rank p95 與三項門檻，結果一致。原始收據為 `dist/toolanything-devloop/windows-formal-713a3e44-comparison.json`，SHA-256 為 3e0fb9f2ab9c2b351869919d21e142a727211d72a97e473205107b1f4e808920。此結果對應上列候選及 Windows 環境。

量測器在每個測量組完成一臂時保存收據。若另一臂失敗，保留前一臂的數值，並記錄失敗的組別、序號、臂別及例外。收到中斷時收據會標記為 `interrupted`。在 Windows 以受控測量函式重播正常配對、第二臂失敗及安裝中斷，三項皆符合預期，證據為 `dist/toolanything-devloop/windows-benchmark-receipt-failure-check.json`。歷史正式效能收據維持原樣。

新版量測器在派送返回後核對該次啟動的供應商程序是否全部退出，再將 PID 與仍存活的 PID 清單寫入樣本。偵測到殘留程序會中止並保存失敗位置。程序核對在計時區間外。Windows 已安裝候選 `713a3e44…` 的逐項、批次和單次派送各驗證一次，七個供應商程序均退出，受控存活 PID 負例也通過。證據為 `dist/toolanything-devloop/windows-benchmark-provider-cleanup-check.json`。既有 Windows 正式收據可重算效能，但未逐樣本記錄程序清理狀態。

使用同一候選與基準 ZIP 補測，70 組配對、140 個正式樣本全部完成。逐筆重算共核對 340 個供應商子程序與 460 次呼叫，零殘留程序。批次 p50 為 8.520 秒降至 3.007 秒，p95 為 9.245 秒降至 3.272 秒。候選單次 p95 為 3.334 秒，比基準 3.088 秒增加 7.98%。兩項均達門檻。

同輪 A/A p95 比值為 1.516，高於 1.10 上限。第六組對照臂的 14.521 秒保留於樣本中，原因未確認。補測總判定為 `fail`。原始收據為 `dist/toolanything-devloop/windows-formal-cleanup-713a3e44-comparison.json`，SHA-256 為 `2a7de9623adea16ce5d2486b230b47f1e857b16815f64aa84846c5837cda4914`。

第六組慢樣本的五筆領取到供應商回執各為 16–19 毫秒。以同主機的稽核時間、下一臂建立 Run 的時間及單調時鐘總耗時估算，慢樣本有約 5.16–5.42 秒落在最終品質判定事件之後。逐項派送會先退出 MCP 連線，再進入最終對帳。現有證據可縮小到該事件後的收尾區段，尚無法定位具體呼叫。見 `dist/toolanything-devloop/windows-formal-aa-pair-6-timing-audit.json`。量測器現在另外記錄派送返回與事件迴圈結束的時間，總耗時仍用原門檻判定。同一 Windows 候選的逐項與批次各試跑一次，兩段時間加總均吻合原總耗時，慢樣本未再出現。見 `dist/toolanything-devloop/windows-benchmark-runner-phases-check.json`。

使用同一候選與基準 ZIP 再重驗一次。A/A p50、p95 比值為 1.050、1.029，皆通過。五項批次 p50 為 8.459 秒降至 2.997 秒，p95 為 8.996 秒降至 3.906 秒。70 組配對的 340 個供應商程序皆退出。單次 p95 從 3.223 秒升至 3.574 秒，增加 10.89%，超過 10% 上限，整輪判定仍為 `fail`。30 筆候選單次樣本中，第七組耗時 3.574 秒，是 nearest-rank p95 所採樣本。原始收據為 `dist/toolanything-devloop/windows-formal-diagnosed-713a3e44-comparison.json`，SHA-256 為 `69977b7a3f1bad702dcdc6552eca64826eb50836fd40b1110f4f11fdd2429a3d`。

對帳這輪 30 組單次派送，候選的總耗時中位數多 243 毫秒。領取到品質判定的中位數為基準 152 毫秒、候選 150 毫秒，差異主要落在該區段之外。Windows 安裝收據顯示基準 Python 位於 C 槽、候選位於 E 槽。只載入 MCP 用戶端的探測中位數分別為 0.694 與 0.835 秒。這些資料定位了需控制的安裝配置差異，尚無法估算整合程式單獨增加的耗時。見 `dist/toolanything-devloop/windows-single-phase-audit.json`、`dist/toolanything-devloop/windows-single-startup-probe.json` 和 `dist/toolanything-devloop/windows-single-importtime-probe.json`。

將相同基準 ZIP `588fc6e4…` 離線安裝於 E 槽，沿用同一候選和測試供應商。以三種配置的六種執行順序各跑一次。基準從 C 槽改到 E 槽時，同版 MCP 載入中位數從 0.665 秒增至 0.836 秒，單次派送從 2.961 秒增至 3.300 秒。E 槽候選的單次中位數為 3.097 秒。這次定向診斷顯示安裝磁碟配置足以改變比較方向。見 `dist/toolanything-devloop/windows-single-same-drive-probe.json`。

兩個環境同在 E 槽後，以 `--single-only` 重驗 30 組單次配對。舊版與候選 p50 為 3.281、3.159 秒，p95 為 3.463、3.457 秒，p95 比值 0.9982，低於 1.10 上限。60 次派送各得一份回執，供應商程序全數退出。原始資料為 `dist/toolanything-devloop/windows-single-same-drive-713a3e44-comparison.json`，SHA-256 為 `80fa0264d8fe69c1277e05dacd4a23f9e61e647cd1aa86fe3032314dbdd547a7`。

同候選的 10 組 A/A 與 30 組批次沿用最新正式收據，兩組均只使用候選環境。重新核對兩份收據的候選與基準 ZIP 指紋、樣本順序、回執、逐筆清理及統計後，Windows 三項門檻全過。彙整收據為 `dist/toolanything-devloop/windows-ac06-713a3e44-qualification.json`，SHA-256 為 `582cd9e89dfd9ff710ba955c474ac5a499803171dfe42df2ada208c3bf89d8a1`。批次採用仍待同候選的 WSL 正式效能。

## 驗收收據對照

| 條件 | 已核對的證據 | 待補範圍 |
| --- | --- | --- |
| AC-01 | Windows 範例收據包含已驗證候選、安裝、唯一授權工具 `toolanything.csv_inspect`、2 列 2 欄及 name、qty 標頭。 | 已收 Windows 功能證據。 |
| AC-02 | Windows 單次派送已驗證 schema、服務版本、來源啟動檔及授權變更皆在領取前截斷。診斷分別提示重驗綁定或授權不足，能和真正斷線區分。正式單次配對保存成功回執。 | Windows 單次派送契約與撤權已驗。 |
| AC-03 | Windows 二項、五項及十六項成功。跨工作、反轉順序沿用舊雜湊、空清單、超量清單及非法檔案均有拒絕收據。已安裝候選也在預覽階段拒絕單項、合法重複 ID 及混合來源，各案零領取、零呼叫。 | Windows 清單與來源邊界已驗。 |
| AC-04 | Windows 批次與單次競態案例通過，重送五項未增加呼叫。已驗中途契約漂移及第一項成功後撤權，兩者均截斷下一項。 | Windows 競態、重送與中途撤權已驗。 |
| AC-05 | 已安裝 Windows 候選完成五項批次的三種故障驗收。第三項送出前斷線時仍可領取，送出後失聯時保留待對帳，回執落地後中斷則沿原回執接續。前兩項回執與後兩項未領取狀態全數保留，供應商子程序均已關閉。 | Windows 第三項邊界及子程序清理已驗。 |
| AC-06 | Windows 正式 A/A、批次與同磁碟區單次均達標，逐樣本回執與程序清理證據齊備。 | 同候選 WSL 正式量測延期。 |
| AC-07 | Windows 實機的批次停用、同案與新案單次派送皆通過。同一筆 ToolAnything Run 已透過實際整包升級介面遷入，回退後仍可在原工作區讀取同一 Run、輸出及供應商回執。 | Windows 專項收據已收齊。 |

上述 Windows 定向證據來自既有 Stage 0–3 及邊界測試。最近一次隨機抽樣依其實際選取案例判定。待補情境與跨平台驗收保留原條件，執行範圍依專案授權規則辦理。

Windows 批次停用實機收據為 `dist/toolanything-devloop/windows-opt-out-713a3e44.json`，SHA-256 為 `6c4387d54766f5d31a5e20f0c48d7061ee852a6b312f28c104d51e340dc6e30f`。候選 ZIP 為 `713a3e44…`。原案先批次派送兩項，再撤回 `batch_reuse` 並刷新清冊。新批次預覽回報 `PERMISSION_DENIED`，當下不增加工具呼叫。原案剩餘三項及新案五項皆由 CLI 單次派送完成，兩案共十次實際呼叫、十份相異回執。

Windows 整包回退專項使用候選 `713a3e44…`，以 `upgrade preview`、`apply`、`status`、`rollback` 操作隔離候選。來源是上列批次停用案例的 `run_b5a447a113b74ba7b5647b8cc68a3245`。遷入後核對同一 Run、工作階段、輸出雜湊及供應商回執。回退後目標恢復原狀，原工作區同一筆資料與供應商回執可讀，沒有重送工具呼叫。收據保存於 `dist/toolanything-devloop/windows-opt-out-rollback-713a3e44/acceptance.json`，SHA-256 為 `01713b7c2a8b7f7d5246ae8c188f324edb723fcdc76ec5b6e77aabdc34425ffb`。

Windows 批次邊界與中途撤權收據為 `dist/toolanything-devloop/windows-boundaries-revocation-713a3e44.json`，SHA-256 為 `c8bb760dea7001b1ace93878ee022e17a0aff06f8fec42843fecde49b25a57fc`。在已安裝候選 `713a3e44…` 的同一工作中配置兩個分開的受信來源。CLI 對單項、重複 ID 及混來源分別回報 `INVALID_CONFIGURATION`，待辦均未領取，且沒有啟動供應商或呼叫工具。三項合格批次在第一項完成並留下回執後撤銷來源授權，第二項以 `HOST_TOOL_CONTRACT_CHANGED` 截斷，第三項仍未送出。整批只啟動一個供應商子程序，只呼叫一次工具。

Windows 五項批次故障收據為 `dist/toolanything-devloop/windows-third-interruptions-713a3e44.json`，SHA-256 為 `48f23e1a1f3afd53f19c8ad10918550c149d34b98a6a8e0f47183d0d7d6949bf`。實作使用已安裝候選 `713a3e44…` 與可控 MCP stdio 測試供應商。三組實際呼叫次數依序為 2、3、3。送出後失聯案例沿原單次入口對帳，第三項保留待對帳。回執已落地案例在宿主程序退出後沿原單次入口讀回第三項回執。兩組續作均未多發工具呼叫，第四、五項均未領取。

Windows 單次派送的版本及來源變更收據為 `dist/toolanything-devloop/windows-version-source-713a3e44.json`，SHA-256 為 `0f1264df66c8150487a0515f2af8c668f86ea0ad0c08da62aaf5a2459d106729`。服務從 0.1.0 改報 0.1.1 時提示 `HOST_TOOL_CONTRACT_CHANGED`。維持版本與來源名稱、替換啟動檔時，CLI 回傳等待重驗的 `REBIND_REQUIRED` 狀態。兩案皆未領取或呼叫工具。另以同一批次中途撤銷授權的待辦走單次入口，得到 `PERMISSION_DENIED` 且工具呼叫數不變。單次撤權收據為 `dist/toolanything-devloop/windows-single-revoked-713a3e44.json`，SHA-256 為 `ace49510f5f73831b19c13a3ecd85c89ec857ce180ea7758b724c8b235a85647`。

## 交接候選

- 交接包位於 `dist/candidate-toolanything-windows-handoff-0f10724/release/`。候選 ZIP SHA-256 為 e86d514157417e6cabc8c75031f3e92327ad78baf69fc5cb771e279db6e850dd。
- 已驗證候選 manifest，從 ZIP 讀出的 `flow_base/blueprint-install.md` 與現行來源一致。包內指引將 CSV 範例定位到原始碼的 `examples/toolanything/`。
- 四個產品 wheel 的實際封裝內容與 Windows 50 案抽樣候選 2db06293… 一致，比對明細保存於交接包目錄的 `handoff-check.json`。Windows 正式效能收據仍以原受測包 713a3e44… 定位。
- 交接包完成封裝及文件校驗。批次採用待上表 AC-06 的兩平台效能證據齊備。
