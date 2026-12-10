# DEVNOTE

## SNAPSHOT — 當前狀態

最後更新：2026-12-09T21:25+08:00
交接狀態：verified

### 目標與授權範圍

使用者授權推進 RoutineKeel 0.5.0、三平台發行驗收及發布，並於發布時明確同意沿用既有結果、略過長時間驗證。回歸只抽 Windows 50 個不重複案例，禁止整庫回歸。
依 devloop 完成 RK01–RK17 及 Stage 12 本機交付候選。最新候選的原生 CI 與正式發布各依實際授權。目前另外依 devloop 實作純對話正式交付規格。正式原稿外送與扣點另依實際授權。
工作流效率與 n8n 匯入依 devloop 完成本機候選。
依 devloop 落實動態工作流工具 Stage 0–7。涵蓋 Dynamic MCP、雙宿主、追加工具、快照及快取觀測；付費外部量測維持待授權。
依 devloop 執行已確認的 ToolAnything 整合 Stage 0–5，首版納入選用單批連線重用與雙平台量測。
產品標準發行只交付產品整包。流程圖分享包於儲存庫之外另交付，並由接收端重新綁定工具。
使用者改採 Windows 隨機抽樣 50 案。整庫與其他平台測試須取得當次明確授權。
依 devloop 完成工作流安裝內基礎驗證、執行期核准及實跑補驗。
Paradoxism Windows 首批核准最多 63 案，整合候選最多 79 案。
本次首稿集合自動改寫候選核准 Windows 最多 65 個不重複 pytest node ID。
批次能力綁定依 devloop 進行。首版 A2A 僅合成驗收。本候選核准 Windows 最多 70 個不重複案例。

### 目前進度

首稿集合自動改寫已走通六模式、配對等價、獨立案例及既有流程建議、採用與回退。Windows 65 個不重複案例均通過。A/A 超門檻，採循序。R2 候選整包 275a80e2… 通過 Windows 啟動、升級回退及包內首稿改寫。
Paradoxism Stage 0–11 本機候選通過。封裝 3d9f4124…，六模式在包內 Runtime 發布與拒絕各有回執。
PR #28、#29 已合併。0.5.0 Windows 抽樣 49 通過、1 跳過，三平台候選驗收通過。已發布來源 3846aa24 的 ZIP 2c80f67c8266…，封裝、SHA-256 和證明均已校驗。
純對話正式交付 Stage 0–3 已驗。既有短影音原環境沿用原安裝，待補五項宿主綁定。R4–R6 隔離重播、升級回退、六項本機資格、13 案與四項綁定恢復均有證據。0.4.6 bc2fdf3b… Windows／WSL 整包及遷移回退已驗，效能重測維持 adopt_default=false。詳驗收與 HISTORY。
工作流效率與 n8n 匯入 Stage 0–7 的本機驗收已收件。定稿 TD 圖以藍色實框、琥珀虛框和前綴區分，底座事件供 CLI／桌面查進度。首版 n8n 單筆對映已走通同案校閱、試做、安裝及執行。
PR #22 已合併。後續草稿 PR #23（8f295418）修正 7 檔 Ruff 格式，GitHub 上 Studio 三平台格式檢查已通過。
動態工具 Stage 0–5 完成。r1 Windows 底座 1,325 通過、52 跳過，Studio 615 全過。實測雙宿主固定 MCP、換版、逐段文字與斷線續作。r2 588fc6e4… 修正受管追加前綴與位置，42 項定向、Windows 離線安裝及回退通過。已保存同候選的放行來源快照，WSL 延期。
兩個舊範例及其專屬配套已移出新產品包。0.4.6 本機候選通過封裝掃描與五項候選回歸。
ToolAnything Windows 功能通過，713a3e44… Windows 三項正式效能全過。交接包 e86d5141… 已封裝。PR 抽樣 CI 已本機提交。
工作流安裝與驗證 Stage 0–7 本機完成，R3 Windows 整包及以包內 Python 驗證首次安裝與實跑補驗通過。語義選取維持試行。
R5 Windows 原生整包及原 50 案回歸通過。短影音原案第 13 版已安裝於 E:\RoutineKeel，清冊 1.0.0 及收據相符。Codex 執行入口已隔離直接供應商工具，重開可沿用仍相符的有效清冊。A09 冷暖配對與 A10 原生唯讀派送已驗。R7 隔離候選含付費範圍與 Token 歸屬修正，Windows 50 案及升級回復通過。四組成品待正式執行。
批次能力綁定已完成同輪清冊重用、有界並行、履約收據對帳及 A2A 合成驗收。Windows 整包通過，固定 50 案待重跑。
- 定稿先收件、待補強先安裝及同版啟用已驗。R2 原生 Windows 啟動、串流及回退通過。
- 十分鐘首裝 R2 完成 Windows 原生驗證。四案均在 37 秒內取得安裝回執，固定 50 案含本機模型補驗全過。

### 下一步

批次能力綁定待明確核准 71 案後，重播 windows-50-r2/sample.json 原清單，核對封存測具修正並收尾。
首稿集合 R2 已完成本機交付。正式採用或發布依當次授權。
ToolAnything 批次採用待同候選 WSL 正式量測獲准並通過。
動態工具放行依 r2-final-release-pin.json 與驗證紀錄。整庫及 WSL 重驗待授權。
依實際授權選定正式升級目標、重新預覽 R6，再沿原工作 design_8304d6ba5984dafb859b72e64dd6c9f0 補可信 Akool／ElevenLabs 宿主清冊、具名埠與資格回執。核對供應商工具版本與來源後，依實際範圍取得素材外送及扣點授權，再驗收真實成片。可靠性任務：等候對最新已審查來源 Git tree 66272f5e（對應交付候選 bc2fdf3b…）開立公開草稿並執行原生 Linux／macOS 候選 CI 的實際授權。正式發布需另行授權。
工作流互通候選在 dist/candidate-workflow-interop-final/release。正式環境採用留待明確授權。
PR #23 待完整 CI。macOS 來源回歸逾時仍待追查。
工作流安裝與驗證 R3 已通過本機候選驗收。發布或正式工作區採用另依當次授權。
短影音正式安裝完成。正式製作時由原工作指南 run-short-video-codex.ps1 讀取本次執行設定，依當次使用者授權補驗四組成品。R7 正式採用須確認當次升級範圍。五家實際生成、單筆用量及官方備援授權依正式執行範圍核對。
- R2 候選可交付。課堂品質等授權片段後沿原案補驗。

### DECISIONS

- 0.5.0 本次沿用 Windows 50 案與三平台候選驗收，略過重跑與真人走查。正式 ZIP 重新建置、簽發並下載查驗。
- 0.4.5 公開完整包與 0.4.6 main e7115e4 重建的完整包作效能基準，使用同一個檔案複製工作流測資。
- Windows 在 C 槽隔離路徑量測，WSL 在 Linux 原生暫存檔案系統；依序測，以降低相互資源干擾。
- 佇列首筆進度讀取實際持久化步驟事件，另計入列回執時間。空快取離線路徑也比較缺少依賴的拒絕結果。
- 既有 A12 可重算，19.308% 例外僅綁定原核准 SHA 與 Windows 宿主的文字冷啟動。
- 活庫先在隔離程序唯讀取得一致的主檔與 WAL，使用暫存 SQLite 查詢；無法確認時回 unavailable。Plan 子程序以 -B 避免產品環境新增 bytecode。
- 入列與 Run 關聯以底座 SQLite v010 同交易追加 intent 與 committed；底座安裝使用既有建置目錄的 JSON 收據和正式目錄指紋對帳。
- 相同安裝重送回原收據，公開舊狀態保持 already_installed；已安裝檔案與綁定須可對帳。
- Studio v20 保存交接結果索引，v21 保存權威發行收據。原核准證據先提交才交接，已提交操作重送沿原收據。
- Stage 5 同一查詢游標釘住來源高水位；已釘住的來源暫不可用時回部分證據並保留原游標。
- 三份鎖檔固定 FileLock 4.3.2，與維護者公告及官方 wheel SHA 交叉核對。正式來源證明使用獨立發行提交及固定 packages.yml 簽發者。
- Stage 2–6 公開草稿以 Stage 1 已合併的 main 為基底。候選包使用候選管道，GitHub Actions 的正式發行需另行授權。
- RK11 使用有界資料讀取與現有宿主清冊，不更新清冊或載入 Adapter。收據綁套件與環境，有效時段最長 15 分鐘。
- RK12 匯出以分享預覽綁定實際內容及目的地。預設最小 JSON。接收端將獨立內容指紋、成果指紋及本機可信根驗證分開。
- WorkflowService 保留 facade 與原鎖位置。SDK 1.0.0 從共享契約套件 1.1.0 提供，SDK 版本欄為選用，舊 Adapter 保留原序列化、資格與執行。
- 版本化案例集鎖定原版、候選、保留案例與邊界素材。比較只重放隔離合成案例，採用仍綁定同一次比較及實際答覆。歷史重驗另存收據並保留原正式決策。
- Stage 11 的字幕三個隔離 Profile 與三份產品鎖同定 FileLock 4.3.2。字幕 Provider 發行提升 0.5.3，Adapter 協議版仍 0.5.2。
- PR #21 的 Stage 2–6 公開草稿授權已執行，19 個候選工作成功；新整合候選的原生 CI 各自對應來源、候選 SHA 和授權。
- 純對話正式案預設由受管宿主的原生使用者事件開啟，明示試剪另建案件；已刪除兩次事故原片按使用者確認採原始收據與隔離重現。
- 對話正式下載以同案件的隊列收據、實際品質判定和版本化清單為準。已核准的審看續作可以原執行識別查到新正式 Run。
- 第 9 版確認與第 11 版送交均保存實際答覆和同版指紋。五項供應商選擇沿用相同範圍。
- 正式工作流供應商版本與可信宿主綁定須相符。暫定版號在候選建置與新派送前被拒絕。
- 首個互通方向採 n8n → RoutineKeel。鎖定 n8n 2.49.9 與 Mermaid 11.12.0。
- Windows／WSL 各完成 160 對整合效能比較，維持 adopt_default=false。
- 動態工具預設固定 MCP 探索，具名清單另行啟用。原生追加的真實快取改善未量測，採用仍為 false。
- ToolAnything 獨立環境以受信 stdio 清冊接入。單次是預設，批次限同一工作與來源，逐項重驗後沿原回執對帳。
- 完整產品發行拒絕內嵌流程或另附流程分包。
- RoutineKeel 的 Windows 回歸合併底座與 Studio，隨機不放回抽取 50 個 node ID，保存種子及案例清單。
- 首次安裝屬於可重複使用工作流的設計交付。宿主先唯讀預檢，再集中校閱並沿用相符的既有證據。準備、排入佇列和實際執行依各自回執回報。
- 首稿改寫由設計入口完成，使用者只確認業務取捨。結構等價與並行採用各自使用同案證據。
- 批次綁定的冷組 A/A 雜訊超門檻，暫由環境設定選用，預設循序。緊急關閉優先於選用。

### LANDMINES

- Windows 原始索引 16 的 0.4.5 佇列樣本記錄 step.started 後失敗，原因未確認。空快取離線準備 A/A p95 噪音超標。補測不移除原失敗。
- 真實宿主、正式長片、外部服務與 CUDA 擴大仍待對應證據，保留原品質負例。
- Stage 6 仍缺正式 GitHub 簽發及公開資產核驗；Windows／WSL 舊候選與 CI 的三平台新候選有各自的 SHA 和收據。
- 正式通道 Windows 首次提供的離線快取缺 annotated-types，乾淨目錄依鎖檔下載後已完成驗收。
- 前輪 E 槽逾時與底座首輪五個失敗留存，交付 ZIP 的 Windows C 槽整庫無失敗。底座 49 項跳過與首輪相同。較早的正式效能數值保留對應 76be5e82… 受測候選。
- 桌面唯讀程序可讀目前聊天中繼資料，但無法取得擁有該聊天的工具清冊。目標原生正式回覆和下載仍待測。
- 最新交付包的 Windows A/A 基準有三對佇列失敗，24 次隔離重播皆未重現，原因未確認。
- Windows／WSL 整庫初輪與修正後重驗各保留，高噪音指標及原始失敗收據仍可查。
- Windows Codex App Server 的早期逾時與存取拒絕已留證。隔離設定切斷其他 MCP、插件及鉤子後，stdio 與本機 WebSocket 複驗通過。
- WSL 早期全測缺同版夾具，已終止重複程序並保留 v3 原生整庫。v3 早期套件 CLI 案例出現 40 秒逾時，探查時有 jbd2 日誌等待。
- 本輪 Windows 整包自檢逾時，獨立 CLI 的工作流與工具註冊清冊均為空。現有 Mermaid 技能文件仍引用缺少的 SVG。
- 舊 WSL 比較停在工具清冊過期。歷史整庫證據留存，現行抽樣沒有覆蓋的範圍以及正式效能仍須分開判定。
- E 槽第一次既有流程比較達 300 秒上限。C 槽隔離試行同一測例及回退通過。
- R4 一般 MCP 啟動未注入 Codex 原生工具和原生使用者事件。隔離 App Server 的可用性不代表原桌面聊天已接上。
- 定向選取展開兩個參數化 node ID，與原抽樣合計 71 案，超過當次授權一案。固定 50 案首跑有一項封存測具失敗，已修正待驗。

### 證據索引

- docs/specs/reliability-and-release/implementation-plan.md
- docs/specs/reliability-and-release/implementation-verification.md
- docs/specs/formal-host-delivery/verification.md
- docs/specs/workflow-efficiency-and-import/verification.md
- https://github.com/AllanYiin/RoutineKeel/pull/23
- docs/specs/cache-aware-dynamic-tools/verification.md
- dist/dynamic-workflow-tools/stage7/r2-final-release-pin.json
- docs/specs/toolanything-integration/verification.md
- dist/workflow-free-final-audit.json
- dist/sampled-regression-win-0f10724-r2/sample.json
- https://github.com/AllanYiin/RoutineKeel/releases/tag/build-3846aa24398f925dc2cc4fd76a026632ed490ae5
- dist/rk050-public-release-verification.json
- docs/specs/paradoxism-integration/verification.md
- docs/specs/automatic-collection-design/verification.md
- dist/rkacw/receipt.json
- docs/specs/provider-install-recovery/verification.md
- dist/provider-recovery-design-to-install-timing/result.json
- dist/provider-recovery-host-direct-r2/result.json
- dist/short-video-live-install/local-qualification-receipt.json
- dist/short-video-live-install/owning-app-server-result.json
- dist/short-video-live-install/current-short-video-finalization.json
- dist/short-video-live-install/r5-short-video-install-progress.json
- dist/short-video-live-install/r5-reopen-and-plan-receipt.json
- dist/short-video-live-install/r5-run-entry-isolation-receipt.json
- dist/provider-recovery-r5-windows-regression/sample.json
- dist/short-video-live-install/r5-original-install-timing.json
- 供應商驗收 verification.md 的 A09／A10 與 R7 回歸及回復。
- docs/specs/batched-capability-binding/verification.md 與 dist/batched-capability-binding/stage7/case-accounting.json。

### VALIDATION

- 可靠性 Stage 6–12 本機及雙平台驗收 — PASS：前序確認的鎖檔、候選安裝、相容性、執行回放及可攜證據保留於 HISTORY 與 docs/specs/reliability-and-release/implementation-verification.md。 單一 bc2fdf3b… ZIP 在兩平台離線重啟、CLI／MCP、升級、回退及 TEST_FAILED 公開診斷成功。校驗 1,061 個未變封裝項目及 21 個經審核的差異。
- Stage 11 Windows 與 WSL 正式效能配對 — FAIL：四份完整 40 對有效配對重算相符。Windows 入列與首筆進度、WSL 首筆進度的 p50 超標；14 組的 p95 均在上限，預設不採用。
- 正式交付 Stage 3、本機資格及同版確認 — PASS：兩次回放零正式連結、R2 Windows 整包啟動與回退、已安裝受管案件測試通過。 實際答覆已提交，回讀設計第 12 版及同一來源指紋。 原工作補強第 29 版以合成案例及已安裝本機工具重驗，六項均通過。
- 真實供應商與成片 — BLOCKED：五項缺可核驗的宿主清冊、工具版本與對應回執，素材外送與扣點未授權。
- R4 至 R6 隔離驗收 — PASS：R4 事故重播與技能來源，R5 19 項升級回歸及原案搬移回退，R6 53 項回歸及原案六個 Adapter 的 13 個案例通過。
- Stage 12 交付包正式效能採用門檻 — FAIL：bc2fdf3b… 的 Windows A/A 三對佇列失敗，兩個佇列指標無法判定。WSL 佇列首筆進度 p50 為 627.2 ms，高於 620.6 ms。另 24 次診斷重播未重現 Windows 失敗，採用仍停用。
- R6 Studio 隔離綁定回讀 — PASS：隔離補強第 39 版以原案案例重綁四個 Adapter，六項本機資格通過。原案仍為補強第 29 版，待五項供應商綁定及目標原生桌面交付。
- 工作流效率與 n8n Stage 4–7 — PASS：隔離 n8n 五個案例逐節點對照安裝後 RoutineKeel。Stage 6 兩平台各 615 項 Studio，底座及流程 Windows 1,303 項、WSL 1,293 項通過，環境跳過各 52、61 項。最終候選 2986b4402781 的雙平台安裝、回退及 n8n CLI／MCP 重開通過。
- 動態工具 Stage 0–6 與雙宿主驗收 — PASS：逐階段收據已列於 docs/specs/cache-aware-dynamic-tools/verification.md。Windows 與 WSL 通過相對應的功能及回歸。 Codex App Server 在斷網 WSL 使用真實 MCP，Claude Code 在 Windows 使用本機模型替身，兩者完成複製流程。 21 檔裝包來源相符。候選 6a191823…，250 筆清冊 Windows p95 199.77 ms／WSL 44.35 ms。
- 動態工具 Windows 整包與原生宿主驗收 — PASS：42 項定向、離線安裝及回退，來源與候選指紋預檢通過。 dist/dynamic-workflow-tools/stage7/windows-r1-dual-host-acceptance.json 本機 WebSocket 與 stdio 各實測六個固定 MCP 動作及 3 段文字通知。
- 動態工具 r1 WSL 重驗 — NOT_RUN：依使用者指示延期
- ToolAnything 功能、同版整包與 Windows 效能 — PASS：AC-01 至 AC-07 的 Windows 實機收據見整合驗證。 候選 713a3e44… 的雙平台安裝收據。 713a3e44… 的 A/A、批次與同槽單次全過。見整合驗證。 e86d5141… 的 manifest、包內指引及四個 wheel 內容比對通過。
- ToolAnything WSL 正式效能 — NOT_RUN：較早量測在清冊過期時停止，尚無有效正式配對。依當次授權再測。
- 產品封裝移除舊流程 — PASS：單一產品 ZIP，SHA-256 f7d1e1e58060…，掃描 1534 個內外層項目。實際收據見 dist/workflow-free-final-audit.json。
- Windows 整包啟動檢查 — FAIL：隔離探測的完整啟動逾時。離線補跑已安裝服務套件，產品自檢仍逾時。CLI 回讀清冊為空。
- Windows 隨機抽樣回歸 — PASS：種子 7286890311838112848。抽出 50 案，47 通過、3 跳過、0 失敗。重算抽樣一致。
- ToolAnything Windows 量測失敗收據 — PASS：正常配對、次臂失敗及安裝中斷通過。
- 0.5.0 三平台候選整包 — PASS：RC2 產品 ZIP cdc97e4a… 及封裝清單通過；Documa 目標 wheel 或 Studio 內建技能遺漏均被拒絕。三份鎖檔與 Ruff 檢查通過。 GitHub run 47228810046 三個平台同一 SHA-256，Documa 在 Windows、Linux 為 ready，macOS 為 unsupported_platform。
- 0.5.0 正式 GitHub 發行 — PASS：GitHub run 47232203574。實際公開 ZIP、版本清單與 SHA256SUMS 的建置簽章均通過獨立信任根查驗。
- 工作流安裝與驗證 R3 — PASS：Windows 50 案全過。同 ZIP 整包啟動、CLI／MCP、升級回退及首次安裝與實跑補驗均通過。
- Paradoxism 原生 Windows 整合候選 — PASS：79 案中 77 通過、2 依條件跳過。整包升級回復及六模式通過。並行維持選用。
- 首稿集合自動改寫候選 Windows — PASS：16 個定向及 50 個抽樣，各自全數通過，重疊 1 案。
- 首稿集合並行校準 — FAIL：冷 140 ms 與暖 157 ms 都超過噪音門檻，未進入 A/B。
- 首稿集合 R2 Windows 整包 — PASS：275a80e2…，包內首稿取得具名埠、圖與循序候選收據。
- 供應商候選驗證 — PASS：R4 同批 Windows 50 案、整包啟動與升級回退通過。Codex 原生唯讀兩案及原案隔離 13 案有證據。
- 短影音正式安裝 — PASS：E:/RoutineKeel 清冊 1.0.0，收據 receipt_b2944b63e27e46c89acd3a2d34d80d16。
- R4 單次校閱安裝與 R2／R4 CLI 配對 — PASS：dist/provider-recovery-direct-review-probe/result.json 與 design-to-install-timing 結果。
- R4 隔離 Codex App Server 唯讀派送及回填 — PASS：dist/provider-recovery-host-direct-r2/result.json。兩筆範圍配對。
- R4 一般 MCP 原生 Codex 派送 — BLOCKED：dist/pr4w/mcp-tools.out 未含原生宿主派送。
- 短影音正式 Codex 重開 — PASS：四項綁定均已續期，零執行預檢阻礙，無提交。
- R5 原樣本與正式入口隔離 — PASS：Windows 48 底座＋2 Studio，0 跳過；正式操作對話無直接供應商工具。
- R7 回歸、移轉及原生唯讀派送 — PASS：R7 Windows 50 案通過，實際隔離升級、重送與回復保留兩筆 Run。A09／A10 證據見 verification.md。
- 批次綁定 Windows 0.5.7 候選整包 — PASS：dist/rkbbw/receipt.json，以及 stage7/packaged-batch-proof.json 的預設、選用與等價讀證。
- 批次綁定固定 50 案首跑 — FAIL：48 通過、1 跳過、1 失敗，保留於 dist/batched-capability-binding/windows-50。
- 批次綁定固定組重播 — BLOCKED：已保存原清單，待補足當次 71 案及沿原清單重播的授權。
- R2 Windows 原生產品、固定 50 案及四種首裝情境 — PASS：dist/workflow-finalization-latency-devloop/stage-5/r2-final-audit.json。

# HISTORY


- 2026-11-17：完成 Stage 0–2；Stage 3 開始。
- 2026-11-17：Stage 3 實作與驗證完成，含 Client 退出後獨立 supervisor；準備進入 Stage 4。
- 2026-11-17：Stage 4 實作與驗證完成，準備進入 Stage 5。
- 2026-11-17：Stage 5 實作與驗證完成，準備進入 Stage 6。
- 2026-11-17：Stage 5 提交；Stage 6 完成 Worker env 白名單切片，程序控制仍待完成。
- 2026-11-17：Stage 6 完成 Windows／WSL Linux 程序故障驗證，準備進入 Stage 7。
- 2026-11-17：Stage 6 提交；Stage 7 讀取規格、盤點正式輸出與快取風險。
- 2026-11-17：Stage 7 完成契約、ArtifactSet 與 staging clone 切片；正式 promotion／rollback 尚待實作。
- 2026-11-17：Stage 7 版本交付、rollback、GC 與故障矩陣驗證完成，準備進入 Stage 8。
- 2026-11-17：Stage 7 提交；Stage 8 讀取 Error Catalog 與 CLI 規格。
- 2026-11-17：Stage 8 Error Catalog／診斷 CLI 完成驗證，準備進入 Stage 9。
- 2026-11-17：Stage 8 提交；Stage 9 盤點現有 plan/discovery/load 的持久化與程序副作用。


## [2026-11-17T04:45+08:00] Stage 9 Service 實作與回歸追查

<!-- devnote-review:efe90139af6dfc22315981b5 -->

完成 Service/CLI 主要委派、唯讀計畫與受限重試；安全重試衝突已修正，Stage 9 專項 13 passed，發行包建置成功。完整回歸仍多出失敗，待追查後才能提交 Stage 9。


## [2026-11-17T04:55+08:00] Stage 9 回歸恢復基線

<!-- devnote-review:25b9e9d2f2111cb6a6c5f016 -->

將 CLI/Service 對照測試置於獨立 Service client，並把插件快取修復測試改由 prepare 觸發，符合 plan 無副作用契約。全測 354 passed、15 個既有失敗、10 skipped；發行包含三個新 Core 模組。


## [2026-11-17T05:07+08:00] Stage 9 提交與 Stage 10 Windows Job 限制

<!-- devnote-review:faa46ef2050405cb5a147553 -->

Stage 9 提交 9ead2a4。Stage 10 的新版／legacy MCP 協商、工具列表、路徑拒絕與取消測試通過；Client 關閉／重連失敗，Windows SDK 會清理 Server 子程序樹。可選依賴沒有破壞一般 CLI 與打包。


## [2026-11-17T05:28+08:00] Stage 11 本機工作台完成驗證

<!-- devnote-review:bfc3f7f82aa9902c8f4ba1bf -->

建立 Tk 工作台與發行包 open_ui 入口；測試從 UI 按鈕完成範例並重開／搬移專案查舊成果。完整回歸除 Stage 10 未解測試外沒有新增失敗，POSIX ZIP 權限測試已修正。


## [2026-11-17T06:16+08:00] Stage 11 提交與跨平台整合驗收

<!-- devnote-review:659179117a844035887dbccb -->

Stage 11 提交 ad753e0。Stage 12 100 次混合 Run/Action、20 故障點、秘密遮罩與 5,000 Run 延遲取得證據；Windows 368 passed/1 failed/21 skipped，WSL Linux 378 passed/12 skipped。唯一 Windows 失敗仍是官方 MCP Client 關閉程序樹；Stage 13 文件草稿已標示未通過 gate。


## [2026-11-17T06:27+08:00] 跨平台回歸與 Windows 冷啟動修正

<!-- devnote-review:8d0ba1c753c9e704037e05cf -->

Windows 368 passed/1 MCP fail/21 skipped，WSL Linux 378 passed/12 skipped。乾淨 Windows ZIP 冷啟動揭露並修正 __version__ 與 wheel 不一致；bootstrap 改用 .NET SHA-256，冷啟動 list/run/doctor 通過。Stage12/13 文件與回歸草稿未完成，等待 Windows MCP 架構決定。


## [2026-11-17T06:41+08:00] Windows MCP 保留未完成的決定

<!-- devnote-review:490d43a69e684db2957a7556 -->

使用者明確選擇維持原規格、不新增獨立常駐服務；Stage10 Windows SDK Client 退出後原 Run 無法可靠續跑，MCP 專項 3 passed/1 failed。新增測試證明失聯 Run 在 lease 到期後可標為 interrupted 並保存事件，但不取代續跑需求。Stage12/13 草稿與 Gate 維持未完成。


## [2026-11-17T07:30+08:00] Stage 10 改為持久化佇列並完成本機驗證

<!-- devnote-review:ddadb3a34d453b3b76b4fbc5 -->

依最新使用者規劃修訂 Stage10：MCP 只入列與按 execution_id 查詢，獨立 queue-worker 執行，SQLite v004 建立 Run 前持久化 ID。Windows 全測 379 passed/21 skipped，WSL Linux 387 passed/12 skipped；乾淨發行包的 Client 關閉重連測試成功。Stage12/13 macOS與CI仍待。


## [2026-11-17T07:55+08:00] Stage12 本機整合矩陣通過

<!-- devnote-review:e6cf94e48fa759422a982144 -->

Stage12 新增 Action/Demo 失敗事件、佇列輸入漂移、v004 缺表與 100 次混合 Step 前後事件驗證；Windows 382 passed/21 skipped，WSL Linux 390 passed/13 skipped。C: NVMe 的 5,000 Run p95 9.78ms。正式 GitHub/macOS CI 未執行，Stage12 候選待提交與外部 Gate。


## [2026-11-17T08:01+08:00] Stage12 本機候選提交與發行包走查

<!-- devnote-review:a3cbda4e73ba5a53da111448 -->

Stage12 本機候選 a0495ba 已提交但正式 CI/macOS 仍待；Windows 382 passed/21 skipped，WSL Linux 390 passed/13 skipped。Stage13 文件 link 0 缺失，三 ZIP SHA 正確；乾淨 queue_worker.bat --once 在未裝 MCP 時啟動成功。GitHub 外部 CI 授權待使用者答覆。


## [2026-11-17T08:06+08:00] Stage13 文件候選與外部驗收待授權

<!-- devnote-review:4aaf8eeedfe4317ddd7163d4 -->

Stage13 文件候選 f69402f 已提交；本機三 ZIP SHA、source 文件、連結與 Worker 冷啟動通過。Windows 382 passed/21 skipped、WSL Linux 390 passed/13 skipped。正式 Ubuntu/Windows/macOS CI 與真人走查未完成，等待使用者對可能付費的 CI 推送/執行授權。


## [2026-11-17T08:35+08:00] 三平台 PR CI 通過，Stage13 人工 Gate 待驗

<!-- devnote-review:c76f4a3b22a97acd2afdc5ce -->

PR #3 第三輪 CI Ubuntu401/3skip、macOS402/2skip、Windows383/21skip 均成功；前兩輪揭露並修復 Windows cp1252 和 macOS 程序出生時間。Stage12 整合 Gate 已具三平台證據。Stage13 更新測試報告與真人走查步驟，仍待最後 doc-only CI、Mac GUI真人走查及發布授權。


## [2026-11-17T08:55+08:00] 最後文件 head 三平台 CI 通過

<!-- devnote-review:fbc79e0f03e7d22e5dc5c346 -->

PR #3 最終文件 head 0d2e48d 的 Actions run #11 Ubuntu401/3skip、macOS402/2skip、Windows383/21skip 全部 success，ZIP SHA正確且 publish skipped。使用者同意安排非技術走查，結果仍待回覆；PR保持 draft、未合併未發布。


## [2026-11-17T09:01+08:00] 舊0.2.9 wheel回滾可讀，雙擊入口限制

<!-- devnote-review:501661505046bc928a52a304 -->

找到本機舊發行包0.2.9；以 before-v001 還原後，PowerShell7執行未修改舊 start.ps1 可安裝 wheel 並讀 run_old。舊 run_app.bat 在此主機WinPS5.1因 Get-FileHash 缺失失敗。文件已區分兩者，等真人走查回報後再推最後 doc CI。


## [2026-11-17T09:06+08:00] 走查復原步驟補齊並重建發行包

<!-- devnote-review:d1b62609350f7e54ee1feaa4 -->

核對待整理 checkpoint 與工作樹後，在非技術走查第 5 步補上修正錯誤輸入、重新執行並比對成果的復原驗收；本機 release.py 建置成功，ZIP 中已有更新指引。真人走查未回報，文件仍未推 PR。


## [2026-11-17T09:24+08:00] PR 使用者合併與自動發行後的處置待決

<!-- devnote-review:27d7b4e6a53ec469ead3d997 -->

五份 Stage 13 文件以 264a605 推送，run #12 三平台成功。GitHub 事件顯示使用者帳號合併 PR #3；合併後 run #13 自動公開新 Release。使用者授權取消時 publish 已完成，未能取消；已請其決定是否刪除新 Release。伯東案例不上傳，當前倉庫與可見資產未發現匹配項；真人走查仍待回報。


## [2026-11-17T09:37+08:00] 手動發行 Gate 修正通過三平台 CI

<!-- devnote-review:3e947a741bde08a68fac3bf7 -->

新增 draft PR #5：以手動 main workflow_dispatch 加 publish_release 明確選項取代 PR 合併自動發布，仍以三平台測試為 publish 前置。run #14 三平台全成功、publish skipped；更新 Stage 13 文件的回滾與實際發行紀錄。已發布版本處置與真人走查仍待使用者。


## [2026-11-17T10:03+08:00] 保留已發布版本，修正文件通過三平台 CI

<!-- devnote-review:dc05c6f5bff9899687c4bc9e -->

使用者明確選擇保留 build-00fff1c。PR #5 文件記錄該決定，最新 head 2397ede 的 run #15 Ubuntu/Windows/macOS 全成功且 publish skipped；PR 保持 draft。線上 ZIP 下載逾時未得檔，不宣稱逐包內容檢查完成。Stage 13 真人走查仍待回報。


## [2026-11-17T10:51+08:00] PR #5 合併，main 採用手動發行 Gate

<!-- devnote-review:1c0332c00073837da523edc4 -->

使用者授權後將 PR #5 轉為 ready 並以預期 head SHA 合併；main 21fba443 已採用手動 publish_release 且保留三平台前置測試。合併後核對無新 Release，原 build-00fff1c 按使用者決定保留；Stage 13 真人走查仍待回報。


## 2026-11-17 Studio 新目標

使用者另行提供完整 Studio 規格並啟用 devloop；Stage 0 已提交 5543ebd，Stage 1 進行中。舊底座歷史與發布決定保留如上。

## 2026-11-17 Studio Stage 1–4 通過

持久化、來源安全預覽、IR v1 與工具目錄已各自提交；最新 ecf3e9a。89 項 Studio 測試通過，Stage 5 進行中。

## 2026-11-17 Studio Stage 5–7

串流 Discovery、資料夾證據與 Compiler 已提交 aade591、3621b8a、66427a1。124 tests passed，兩個生成案例經底座實跑，原有發行工具重建成功。Stage 8 進行中。


## [2026-11-18T00:59+08:00] Studio 工作台視覺缺陷修正與進度對齊

<!-- devnote-review:244a5fdd30341a49934540e0 -->

補齊 Stage 8–10 提交與 Stage 11 進行中狀態。使用者指出模糊後，已親自檢視原生 UI 並修復 DPI、字體、版面及操作狀態；最新 UI 針對性測試通過，使用者確認改善。完整規格、模型品質與平台 Gate 仍未完成。


## [2026-11-18T03:09+08:00] Studio Handler、明確驗收規則與累積修復

<!-- devnote-review:1a0b5cfa8df48a50439fbdd8 -->

核對並補齊前輪工作台與生成 Handler 提交；本輪完成 JSON 明確驗收、版本核准失效、案例與候選交易回復，以及第二輪接續前輪 IR 的修復。非桌面全測 230 passed／3 deselected，其後修復專項 4 passed；提交 6eb0ee6。建立完整需求缺口索引，Stage 12/13 與模型／真人／平台 Gate 仍未完成。


## [2026-11-18T03:23+08:00] 業務試做模型修復接線與隔離重播

<!-- devnote-review:c2f75f9beba52024d7f5f885 -->

提交 2a1505a：ModelRepair 具獨立資料授權、固定案例、兩輪串流及累積修復、Runtime 模型範圍限制與 UI 入口。CSV 算法和門檻經兩輪修復後真實重播通過。非桌面全測 246 passed／3 deselected；其後缺規則專項 1 passed。真實模型、平台與新 UI 視覺驗收未完成。


## [2026-11-18T03:35+08:00] 版本續編與案例歷史編輯

<!-- devnote-review:92512e35b6f00eb93767c5eb -->

提交 9331aaa：版本差異、歷史另存新稿、目標還原、草稿捨棄保護，以及案例歷史與版本化修改。非桌面全測 258 passed／3 deselected；後續核准競爭治理專項 15 passed。新視窗未實機驗收，完整編輯能力、模型品質、平台及交付 Gate 仍未完成。


## [2026-11-18T03:46+08:00] 原子流程編輯與連線工作表單

<!-- devnote-review:1c85166a83d19b63ccf22049 -->

提交 6033ded：FlowEditor、GraphDraft、節點新增／重用、來源／依賴／輸入格式／交付物及合併刪除。真實 Runtime 重播文字整理→指紋報告；專項 17 passed／2 deselected，全非桌面回歸 272 passed／3 deselected。新視窗未視覺驗收，完整政策與治理、真實模型、平台及交付仍待。


## [2026-11-18T04:05+08:00] 來源綁定人工證據決策與 v010

<!-- devnote-review:4bea53b17ba9a9ad71ec1f12 -->

提交 4abd425：規則說明與步驟引用、來源內容綁定的人工確認／撤回、跨流程驗證接線及發布前重檢；共用圖片預覽讀取歷史版本。v009 升級備份及還原通過。專項 28 passed，最終非桌面回歸 288 passed／3 deselected。機器證據、完整治理、新 UI 實機、模型品質及交付 Gate 仍待。


## [2026-11-18T04:30+08:00] 手動起案與型別化步驟設定

<!-- devnote-review:84cdb04339c98bad6cac933e -->

提交 e498a40：手動第一個流程、完整步驟設定表單、共同分支輸出型別、Runtime 模型模板及預算總額檢查。手動與兩路分支真實重播；非桌面全測 305 passed／3 deselected。原生表單互動、完整治理、模型品質、平台與交付 Gate 未完成。


## [2026-11-18T05:00+08:00] 工具治理、可用能力篩選與 v011

<!-- devnote-review:17df02b5f37ee378cee15eab -->

提交 ef488e3：工具描述與版本 UI、核准撤回及狀態事件、可編譯 available 與政策 allowed 分離、模型能力資訊與本機測試路徑排除。工具流程真實重播及停用 Gate 通過；非桌面全測 319 passed／3 deselected，後續模型專項 30 passed。v011 備份還原已驗；完整重用、治理、實機、模型品質與交付仍待。


## [2026-11-18T05:55+08:00] 固定 Handler 跨專案工具庫與 v012

<!-- devnote-review:e2678af914360ffaa7b929d6 -->

提交 053d062：已驗收生成步驟可保存為需核准的固定工具版本，同工作區跨專案重用且參數有型別限制。模型介面不攜固定程式／合成測試，實際新專案重播與參數修復通過。非桌面全測 332 passed／3 deselected；後續工具庫專項 14 passed。v012 備份還原已驗，完整治理、實機、模型品質與交付 Gate 仍待。


## [2026-11-18T07:01+08:00] 建置審核、完整案例與發布指標 Gate

<!-- devnote-review:9e1fc9722788e35cbee15618 -->

提交 a82676a：v013 審核與建置瀏覽、同修訂退回／重送、封存保護及明確來源版本更新。補完整案例集合與交付物 Gate、發布停用及理由，相同 manifest 決策指標與重複核准一致性，固定 ZIP 時間。專項 18 passed，最終非桌面回歸 349 passed／3 deselected。prepared 核對 UI、新視窗實機、模型品質、平台與交付 Gate 仍待。


## [2026-11-18T07:40+08:00] 發布中斷核對與 v014

<!-- devnote-review:59920780c23a77b4564ed0da -->

提交 3414be1：發布準備核對及不刪檔結束、已生效紀錄補齊、發布／目前版本共用鎖、停用中斷與過期／損毀／被取代保護。非桌面完整回歸 369 passed／3 deselected，最終鎖修正專項 38 passed；v013 備份／v014 升級／獨立還原與 UI model 重開通過。未對外發布或操作桌面；全目標及實機 Gate 仍未完成。


## [2026-11-18T07:53+08:00] 資料夾關係人工決策與候選採用

<!-- devnote-review:d1f15678ff696ce4f9a10560 -->

提交 c13cdb2：資料夾角色及關係決策、固定來源預覽、版本與理由，採用時重核來源及圖版本並原子保存確認／IR／案例。補已捨棄修訂的候選編號，舊流程不回寫。非桌面回歸 381 passed／3 deselected，最終專項 36 passed；新 UI 尚未實機驗收。全目標、機器證據、手繪、真實模型、三平台及最終交付仍待。


## [2026-11-18T08:08+08:00] 固定 Runtime 試做機器驗證證據

<!-- devnote-review:af8fb3c4c68e4e1f1e46613b -->

提交 b97030d：實際報告與產物可加入 verified 依據，原 ZIP／執行副本／案例／Runtime／實際成果皆重核。處理修改降級、人工機器標籤隔離，修復保留固定說明；新版本仍重測核准。最終非桌面回歸 400 passed／3 deselected；新 UI 未實機驗收。已確認一般 Discovery 不支援圖片，接續手繪與完整 Gate；全目標仍 active。


## [2026-11-18T08:28+08:00] 靜態流程圖片分析與傳送範圍預覽

<!-- devnote-review:613343c3dc8572da1cd7e7ae -->

提交 4c08767：圖片＋文字 Discovery、完整解析度／方向／metadata 處理、固定傳送預覽、圖片預留量、未知草稿與影片隔離。最終非桌面回歸 422 passed／3 deselected；真實辨識品質與新介面未驗。另確認背景完成會覆蓋未保存主目標文字，接續修復並保留 CAS 衝突語意。全目標與最終 Gate 仍 active。


## [2026-11-18T08:47+08:00] 背景目標草稿保護與外部版本比較

<!-- devnote-review:7b85e3a1ead25fc7b11bbf48 -->

提交 b3c207a：背景完成不覆蓋未儲存目標；獨立編輯基準、CAS 衝突與三方比較、跨專案保護、準備分析後重核、舊成功條件保留。非桌面回歸 435 passed／3 deselected，最終相關專項 20 passed／3 deselected。新 UI 未實機驗收；下一步回原規格核對核心 DoD 並推進正式矩陣，不能自創任意 IR 全支援 Gate，也不能用拒絕替代 P0/P1。全目標仍 active。


## [2026-11-18T09:10+08:00] Stage 12 本機基準與百次隔離

<!-- devnote-review:cf1e0f7e3e3700aa40a415aa -->

提交 42ef321：核心 DoD 八檔 37 passed，20 節點 p95 0.8214ms、100 來源零模型、100 建立／更新／重開、已發布包 100 次不同輸入實跑及交付重核通過。輸出槽重用的錯誤測試期待已改正，保留 OUTPUT_EXISTS 負例。硬體 SSD 與原始指紋報告已保存；Stage 12 主要進行中，20 故障／20 範例／三平台／真人與交付仍待。


## [2026-11-18T09:34+08:00] 二十發布故障點與程序中止驗收

<!-- devnote-review:d9f060b16f4a06c32fde5af3 -->

提交 49d1012：20 個唯一故障點 20 passed／91.19s，三個真正 os._exit 中止 3 passed／17.29s。每點保留舊發布快照與成果，核對提交邊界並實際重播舊包；JUnit 無 failure/error/skip。§12.1 五項 Windows 本機基準已具證據，不推論斷電／硬體或其他平台。Stage 12 仍進行中，20 範例／完整 AC／三平台／真人與最終交付待辦。


## [2026-11-18T11:28+08:00] 固定二十案例與來源缺陷修復

<!-- devnote-review:e32c25480dcc54c696d41ca1 -->

提交 ea69748：acceptance-v1 20 件／21 訓練／40 未見，結果維持 not_run；61 組預期與來源隔離核對，五個資料夾真正重播／隔離發布。修復多選只送首項、預覽焦點與空檔預期匯入，157 項相關回歸通過；155 個 Git index 檔案 bytes 與指紋相符。未把工程測試冒充真人或真實模型品質；完整 Stage 12/13 仍未完成。


## [2026-11-18T13:41+08:00] 字幕 CUDA 環境準備序列化修正

<!-- devnote-review:09ef94fa7ec55d39a5c6be0e -->

對照 D 槽安裝版與主線修正，重現 current 名稱遮蔽，恢復位置紀錄寫入並通過 39 個測試。Studio 分支進展依 Git 核對，外部 CI 狀態未於本輪查證。


## [2026-11-18T13:43+08:00] Studio後續開發移交隔離工作樹與PR9

<!-- devnote-review:28ec41496184fe4270a06fb0 -->

整理 checkpoint 1f5e456a45280238ca2039ac：安全與續編測試已提交；保留原 E 使用者變更，在 C 管理工作樹整合main並建立草稿PR9。CI揭露POSIX venv解析與Windows CRLF測試，3924c6d已修；最新run的macOS/Linux Studio成功，Windows待結果。後續以C工作樹交接為準。 與13:41字幕CUDA環境準備更新調和，保留其決策、限制與驗證紀錄。 原本1f5e checkpoint已由並行工作處理；本次不確認其他工作的新checkpoint。


## [2026-11-18T13:48+08:00] 核對字幕底座實機修復紀錄

<!-- devnote-review:a6c9fb020ccde0fc8c49aa61 -->

核對待整理的前輪字幕修復紀錄、發行包雜湊與 D 槽環境位置。實際模型推論未驗；Studio 工作仍沿用獨立工作樹交接。


## [2026-11-19T22:30+08:00] 底座 0.2.13 宿主 ZIP 附件更新

<!-- devnote-review:b07a1ea73c8083c402b5e116 -->

完成已安裝流程的 Service／CLI／MCP ZIP 更新、備份回退與中斷復原；保留設定、成果與歷史。專項 35 passed；非桌面回歸 418 passed／21 skipped／1 deselected，打包缺件補齊後單項 1 passed；乾淨 wheel 安裝 smoke 通過。新增檔 Ruff 通過，6 個既有 lint 未動。產出本機 0.2.13 ZIP，未對外發布、未操作既有使用者安裝；Studio 與原 dirty 修改保留。


## [2026-11-20T00:50+08:00] 底座 0.2.14 訪談藍圖首次安裝

<!-- devnote-review:9bdfde166eb3f5e8d6c051c4 -->

完成目標宿主的草稿、候選程式、驗收、原子首次安裝與跨對話待辦。實際 Reel 藍圖用合成媒體通過平台回執與人工交付兩種試做；正式帳號未驗。Windows 非桌面回歸 432 passed、21 skipped、1 deselected，最終專項 16 passed。


## [2026-11-20T12:27+08:00] D 工作區更新與 Reel 僅安裝

<!-- devnote-review:71d53fd000eeb24e6650b508 -->

更新 D:/RoutineKeel 至基座 0.2.14，保留 15 筆歷史與 21645 個流程檔。將指定人工上傳 Reel 附件轉換為 0.2.2 並安裝，綁定 Akool；本機兩案零 provider calls 通過，未啟動正式流程。使用者只安裝指示前有一筆 1-credit 語音及兩張合成圖，其後停止新增生成。外部能力的唯讀探測與未執行功能驗收分列；舊 Studio 工作保持原交接。


## [2026-11-21T03:20+08:00] 重建本機 Release 更新目錄與校正 Studio GitHub 狀態

<!-- devnote-review:1fe338ff9e3022bc874f237e -->

全元件建置產生底座0.2.14／複製0.2.2／字幕0.3.4與一致校驗清單，舊 release 已備份。封裝測試1 passed，巢狀封裝、SHA256與workspace核對PASS。未發布或呼叫付費流程。GitHub查核修正過期交接：PR9已合併，Studio位於main的routinekeel/workflow_studio/；預設三ZIP不包含Studio。


## [2026-11-21T22:22+08:00] 統一來源與發行結構，採 E 底座、字幕 0.5.0 與對話 Studio

<!-- devnote-review:31c008ec83cdfd64a262168a -->

依使用者選擇整合 E 底座與 GitHub 字幕 0.5.0，將原始碼搬至與安裝相同的根層結構。排除 Studio Tk 並保留無視窗核心，新增 guide 入口及驗證。更新／回退支援巢狀流程與技能附件，五 ZIP 已建置；529／515／90 項測試通過。舊來源、SQLite、Tk 與 E staging 有備份與核對；D 僅唯讀檢查，未執行付費生成或發布。


## [2026-11-21T22:45+08:00] 修正 Windows checkout 的模板換行驗證

<!-- devnote-review:7de286b9c6e1e5f0c6388108 -->

PR #13 首輪 CI 僅 Windows Studio 失敗：模板為 CRLF 時測試再次替換 LF，生成 CRCRLF。固定模板 checkout 為 LF，改以 LF／CRLF 兩種來源做舊套件實際執行測試，並確認異常 CRCRLF 仍拒絕。專項 5 passed、lint／format 通過；未放寬模板信任邏輯，等待新提交三平台 CI。


## [2026-11-21T22:48+08:00] 整合遠端修正並保持模板信任邊界

<!-- devnote-review:4c9eafee521c5fdafd1c116f -->

遠端出現 Copilot 5a9febd，先 fetch 並 merge 保留歷史，不強推。實測其換行正規化會接受改變字串內容的模板，維持原有嚴格規則並用新增反例保護。模板與安全專項 9 passed；等待新 head 三平台 CI。


## [2026-11-22T13:34+08:00] 完成 main 正式 Release 發布與 Latest 附件核對

<!-- devnote-review:47c95b87edb27ae738cb82ad -->

依使用者明確更新 RELEASE 的要求，PR #13 合併至 426ba934，經既有手動 Gate 啟動 run 44917893261。七個工作全部成功；Latest 更新為 build-426ba934...。在 GitHub UI 核對五 ZIP 及校驗檔，資產 SHA 與正式 CI artifact 相同，C/E release/workspace/wheels 同步正式產物。保留舊版、備份及 E staging，未更新 D 或執行付費生成。CLI 憑證轉用被拒後已停止，改用正常登入 UI 完成發行。


## [2026-11-22T15:34+08:00] RK-NEXT Stage 0 可重現基線與回復驗證

<!-- devnote-review:9313b4348683da52ee8ed22e -->

核對指定規格、原發行與工作樹，通過 Windows 全套及平台／音訊補測，建立下一階段依據。


## [2026-11-22T15:43+08:00] RK-NEXT Stage 1 共用必要驗證器

<!-- devnote-review:4080d30cdb512f971657f6fd -->

試做與安裝重新檢查 IR、工具及 wheel RECORD，實測驗證器缺失與例外皆阻擋，舊流程依原入口運作。


## [2026-11-22T15:51+08:00] RK-NEXT Stage 2 圖形契約與來源相容性

<!-- devnote-review:64cb287676a5c0d4c9af967b -->

亂序 DAG 測試發現控制邊曾影響重複依賴判斷，已修正並重跑。Graph 層使用共用契約，正式執行仍待後續 Builder 與 Scheduler。


## [2026-11-22T15:57+08:00] RK-NEXT Stage 3 持久化訪談與復原

<!-- devnote-review:9fbe34961b660837a8e741f4 -->

原專案 API 與訪談共享版本並在同一交易同步目標。測試跨程序重開、同版並發、重送、封存、上游修訂及 v14 回復。


## [2026-11-22T16:21+08:00] RK-NEXT Stage 4 對話介接與終端信任條件

<!-- devnote-review:f12a1f99e1e175637cccb4fc -->

依使用者決定，宿主負責提問與呈現，可信本機文字 CLI 確認。Stage 4 的 CLI、MCP 與候選包專項已過；首次底座全測有診斷碼與監督程序測試失敗，已修復並回歸。


## [2026-11-22T16:41+08:00] RK-NEXT Stage 4 桌面對話與關鍵點校閱

<!-- devnote-review:5a8a7792c1663ed418f1c951 -->

依使用者決定，採信桌面宿主轉交的實際回覆。已修正診斷碼、監督程序測試及舊 v1 最大流程轉換；開發回歸並未改成人工逐步核准。


## [2026-11-22T16:48+08:00] RK-NEXT Stage 5 不可執行藍圖匯出

<!-- devnote-review:6103aaa7e914f5277d283a49 -->

設計預覽綁定專案版本、具名能力與所選技能指紋。拒絕或過期不匯出，重開專案可重取同一不可變藍圖。


## [2026-11-22T16:59+08:00] RK-NEXT Stage 6 能力綁定與宿主工具清冊

<!-- devnote-review:8449d660f5a967c5d74a1cd3 -->

新增能力解析入口，從連接中的 MCP client 實際讀取清單。驗證版本、權限、離線與宿主回執；只有缺口才要求處理。


## [2026-11-22T17:12+08:00] RK-NEXT Stage 7 Graph Builder 與共用核發政策

<!-- devnote-review:224b862db04fb8d0caa4c0dc -->

桌面對話設計匯出、能力解析到真實試做及安裝串接。舊 Studio 相容後端也須經共用收據；已啟用訪談的專案不能從舊發布 API 啟用新版本。


## [2026-11-22T17:25+08:00] RK-NEXT Stage 8 依節點恢復與回修

<!-- devnote-review:5863965e78e04c50c7d1c52c -->

新增分支兄弟保留、程序中斷、具名多待辦與取消重試測試。釐清臨時工作區載入的是候選工作流，並非原始藍圖。


## [2026-11-22T17:34+08:00] RK-NEXT Stage 9 選路、跳過與具名匯合

<!-- devnote-review:7985270fd5e658f763d62548 -->

雙路徑由真正候選工作流重播；補上有型別的條件欄位、明確備援及決策回修。


## [2026-11-22T18:05+08:00] RK-NEXT Stage 10 對話核准及對外回執

<!-- devnote-review:4bc7cb841f9fa0f3987cf464 -->

同一待辦重複領取不重新派送，拒絕、過期版本與 actor 自述不能授權。修正隔離規畫程序無法取得非敏感能力描述的問題。


## [2026-11-22T18:31+08:00] RK-NEXT Stage 11 有界子圖及迭代恢復

<!-- devnote-review:8a3e59894daf1cb07ddcf175 -->

空集合、上限、零次／一次重做、故障後續編、部分重試、取消、模型回執與預算均有實測。未呼叫付費模型。


## [2026-11-22T19:08+08:00] RK-NEXT Stage 12 品質評估、預覽與正式交付

<!-- devnote-review:a23c1e09734a175778ff1370 -->

未驗收成果另存不可變預覽。修正另建版本，重驗後可正式交付。測試實際還原 v4 備份。MCP 重連測試改為先結束提交者，再啟動獨立 Worker，避免空閒逾時先退出。


## [2026-11-22T20:05+08:00] RK-NEXT Stage 13 修訂比較與可恢復升版

<!-- devnote-review:7e558cf8460ddaeaa61bf367 -->

第一輪底座回歸遇到模組搬移時的三例匯入失敗及一例 Worker 冷啟計時失敗。修復後整組 83 項重跑皆通過；另實測切換中斷、重試及回復後執行舊版。


## [2026-11-22T20:25+08:00] RK-NEXT Stage 14 Agent 目錄與對話續接

<!-- devnote-review:37acb3ed919f9b4631c29701 -->

真實 MCP 提交後斷線並重連，區分完成的 Run、仍等待的人工節點與品質驗收。修正取消測例使用已不存在的假 PID；完整 22 項連同既有 Service 回歸通過。


## [2026-11-22T21:05+08:00] RK-NEXT Stage 15 全庫清理與相容性修正

<!-- devnote-review:3fc41c1246c7617ca39c50dd -->

已獲明確授權清理既有診斷。353 個受掃描檔案通過全庫 Ruff，Studio 原規則及 164 個檔案 format 通過。初次全測發現字幕 resource_path 公開轉出遭移除，已明確恢復。清理前的 Windows 兩組測試已停止，會重新完整驗收。


## [2026-11-22T23:56+08:00] RK-NEXT Stage 15 本機技術驗收

<!-- devnote-review:a92a35a5c6dca3791187b513 -->

Windows 及 WSL 實測逐一核對 1,190 個唯一測例，補驗逾時與所有平台／依賴條件。修復冷啟動子程序被過早判定中斷的空窗。實際解壓冷啟動，包內 MCP 列出 32 個工具並續編既有訪談。


## [2026-11-23T00:28+08:00] RK-NEXT Stage 16 最終 0.3.0 本機候選

<!-- devnote-review:b9fd72cda8f0e829edc078bc -->

獨立建立 RC1，未覆蓋既有發行目錄。五 ZIP 與六 wheel 校驗，解壓後建新環境、32 個 MCP 工具、提交／重連／成果及實際 0.2.3 → 0.2.4 → 0.2.3 回復通過。Stage 16 回歸 106+31 全過，完整收集逐案 659/659 與 534/534。文件與打包後本機連結均有效。


## [2026-11-23T01:00+08:00] 按開發時序與主題提交 RK-NEXT 0.3.0 RC1

<!-- devnote-review:149dc347e10aaa25a281f0a0 -->

以 ad8dbcb9f141 為原分支起點，保留 a14b9afd7ab2 的工作區重整歷史，按已保存的階段原始碼、功能依賴與驗收文件分組，共 13 筆整合與實作提交，交接另立一筆。比對入庫原始碼與工作樹、重驗 Ruff 及 3 項候選交付測試。7 個原有暫存 IDE 檔案另留暫存區。


## [2026-11-23T02:10+08:00] Studio 批次訪談與字幕藍圖預檢

<!-- devnote-review:a476a6927c9dd479d6c642cd -->

從既有 E:/RoutineKeel 安裝取得原始 ZIP 與對話證據。修復宿主節點參數支援與批次訪談，補建置預檢及可執行案例檢查。候選可匯入原 ZIP 並清楚診斷剩餘缺口。原設計聊天 7 輪合計約 16 分 53 秒，68 次命令合計約 1 分 37 秒。


## [2026-11-23T07:03+08:00] v1.3.0 資產契約與 Registry

<!-- devnote-review:520898f32a0e4a0da3e30feb -->

核對規格與合併基線，完成 Stage 17 可攜資產契約及 Stage 18 Registry。修復 Windows NUL 的核准入口辨識後重跑，實測停用後的舊工作流與 Studio v15 遷移還原。


## [2026-11-23T08:27+08:00] 完成 v1.3.0 Stage 17–26 本機候選與驗收

<!-- devnote-review:c4db6082762b6ce79029696f -->

依規格完成擷取、資格、推薦、合成、環境鎖與安全演進。Windows、WSL 與音訊選配環境逐案補測。冷啟動最終候選並重播跨環境流程，八個發行資產指紋核對一致。macOS 與正式發行待另行授權。


## [2026-11-23T10:00+08:00] 實作 Studio 初稿、定稿與執行檢核

<!-- devnote-review:4c70ac8d63f32fe574b62142 -->

核對使用者補充規範與前一輪工作指引，接上 Studio、CLI、MCP、改版及底座檢核。定稿綁定全部顯示內容，人審與兩種錯誤處理通過回歸。


## [2026-11-23T11:20+08:00] 修復 Studio 稽核並保留空白底座

<!-- devnote-review:21d4750d4022f9aeaf95990f -->

核對已確認藍圖、成果更正、Pack 停用及 Pattern 改版的執行閘門。依使用者簡化要求，整合包的兩個參考流程收進 examples/workflows 下的現有 ZIP。已確認空白 catalog 與單獨啟用範例。


## [2026-11-23T11:32+08:00] 按主題提交 Studio 稽核與整合包調整

<!-- devnote-review:99b992b521885deced8e3ae1 -->

將已驗證的修正拆為 Studio 稽核與空白底座發行布局兩項提交。保留既有測試紀錄。


## [2026-11-24T21:03+08:00] 藍圖補強 Stage 0 基線

<!-- devnote-review:4a11d23a31bceba307a7783e -->

實測預檢同時有能力與案例缺口，仍可完成定稿、匯出與匯入草稿。關聯回歸 47 項通過。


## [2026-11-24T21:11+08:00] 藍圖補強 Stage 1–2 續做與自動資格驗證

<!-- devnote-review:1be1d7c92615c0a101797eb5 -->

加上可恢復的補強資料與 CLI／MCP 入口，接上安全本機資格驗證及環境鎖定。Stage 1 關聯 24 項、Stage 2 關聯 46 項均通過。


## [2026-11-24T21:46+08:00] 藍圖補強 Stage 3–4 補件、隔離試做與正式交付

<!-- devnote-review:6001ccb198b0f7ab8209d0d3 -->

完成可執行案例、素材、Studio 修訂與底座候選試做接續。驗證首次安裝、工作程序恢復及既有工作流的回歸比較升級。Stage 5 已補 Linux、字幕依賴及媒體實測，固定快照和冷啟動仍在驗收。


## [2026-11-24T21:57+08:00] 底座通用步驟與 Documa 整合

<!-- devnote-review:a4ccaea6bf786beb9e57157e -->

Studio 定稿加入版本化底座步驟和資料埠。底座將輸出品質檢核與交付組裝拆開，加入規則勾稽、文件索引、圖技能載入和批評修訂通路。Windows 專項、MCP、交付及兩環境 wheel 驗證通過。正式模型供應商呼叫保留待宿主驗證。


## [2026-11-24T22:01+08:00] 補記 Studio 全量與定稿重跑

<!-- devnote-review:102d40a679e8d6928bc7f99c -->

全量首輪跨程序使用不同的開發中契約，兩個 Pattern 定稿匯入被擋。固定最終程式後兩項均重跑通過。


## [2026-11-24T22:06+08:00] 藍圖補強 Stage 5–6 回歸與本機候選

<!-- devnote-review:11e633695762acfb5492289e -->

逐案例核對 1,299 個通過證據。從解壓候選實跑 Studio 匯出、MCP 續接、資格鎖定、試做、安裝及正式執行，核對最終候選與兩份操作指南。


## [2026-11-24T22:55+08:00] 底座通用步驟 Stage 0–2

<!-- devnote-review:a6f12fc67399b36c4e68158e -->

完成基線、定稿至正式交付及勾稽驗收。具名成果暫存清理有新測例，既有正式交付保留。


## [2026-11-24T22:58+08:00] 底座通用步驟 Stage 3–4

<!-- devnote-review:0efa6715fd99a3a3bd2bfbe6 -->

核對 Documa 索引重建及缺少執行檔分支，並修復格式錯誤的模型回執無法正常結束的情形。


## [2026-11-24T23:22+08:00] 底座通用步驟 Stage 5–6 結案

<!-- devnote-review:b3a87fd8d0a5213ee74a0e44 -->

補齊中文診斷並重建本機候選。固定快照回歸、平台補測、兩套隔離 wheel 真實交付及文件檢查均通過。


## [2026-11-25T01:13+08:00] 核對通用工具鏈補全範圍

<!-- devnote-review:fe18ffff8c131757d9c2a503 -->

核對已完成的逐節點綁定、缺口續做及跨宿主和翻譯測例。確認由能力需求自行規劃多工具、補部署或建置 Adapter，及 Runtime 自動重綁尚未落地。重跑 29 項通過。


## [2026-11-25T02:08+08:00] 通用工具鏈補全 Stage 0 基線

<!-- devnote-review:2145cfa4a804ac44a5336d92 -->

固定報表案例，重建具名候選並修正封包比對來源。146 項測試通過，兩套隔離環境完成 Studio 匯出至正式交付。


## [2026-11-25T02:22+08:00] 通用工具鏈補全 Stage 1 驗收

<!-- devnote-review:432a430f0e8077470882d582 -->

一般與巢狀節點已可透過 Graph 2.3 使用與 Pattern 共用的能力需求及資格鎖。同一補強工作可查逐候選淘汰、過期觀測與續作，底座和 Studio 共 187 項通過。


## [2026-11-25T02:32+08:00] 通用工具鏈補全 Stage 2 規劃與編譯切片

<!-- devnote-review:421cdcc965e4e60fd633f06c -->

補強預檢新增三工具報表方案，當前觀測編譯為 Graph，在獨立工作區以具名回執實跑並比對預期差異。40 項相容回歸全過，正式候選流程及搜尋檢查點待完成。


## [2026-11-25T03:06+08:00] 通用工具鏈 Stage 2 驗收與 Stage 3 離線配方

<!-- devnote-review:6e3a192bec22364993fbfaa2 -->

完成可重開的搜尋、受控宿主提案、整鏈資格及兩種候選安裝。Stage 3 實測單工具與多工具缺 wheel 時依鎖定配方準備，再資格驗證與交付。宿主配置的授權、待查回執及補償待續。


## [2026-11-25T03:37+08:00] 通用工具鏈 Stage 3–4 驗收及 Stage 5 原位復原

<!-- devnote-review:82de23d3537275d882e7d4b0 -->

實跑宿主配置斷線後的原操作查證與補償，完成 Documa 來源映射及隔離程式 Adapter 驗收。Stage 5 實測發現漂移、建立同一補強工作及原 Run 恢復，替代就緒後的續做 Run 仍待銜接。


## [2026-11-25T04:02+08:00] 等效替換與同工作續做

<!-- devnote-review:4977b4a0db18f73453cb440b -->

Stage 5 以工作範圍套件啟動具原 Run 關聯的續做 Run。三個中斷點重啟後維持唯一派送，佇列查詢與成果交付跟隨續做 Run。


## [2026-11-25T04:25+08:00] 跨平台三工具與續做整合驗收

<!-- devnote-review:b464e905c08efbf3f1235dd4 -->

Windows 與 Linux 的三步隔離安裝和同工作換綁皆已實跑，雙 CSV 讀取指紋跨 Run 相同，精確差額 0.10。Linux 套件驗收含真實 MCP、CLI、Studio、工作區搬移、回滾與資料還原。


## [2026-11-25T04:39+08:00] 通用工具鏈補全本機交付

<!-- devnote-review:d2c8c5172c9ba9f69a84de43 -->

Stage 6 整合查出 Windows 讀取試做進度檔的共用衝突，修正後原失敗及新回歸通過。Stage 7 更新並核對隨附指南，以 Windows 與 Linux 最終具名候選重跑三工具與重綁等驗收。


## [2026-11-25T06:12+08:00] 核對待提交的工具鏈成果

<!-- devnote-review:f734e04b4af3109b83766ad7 -->

對照工具鏈 checkpoint、Stage 0–7 驗證紀錄與兩平台最終候選。提交範圍為工具鏈、規格、指南及相應測試；共用工作樹內另有 Studio 子程序重用改動。


## [2026-11-25T07:28+08:00] 補強流程、完整技能 ZIP 與案例呈現

<!-- devnote-review:375bf0274cce9b19f59b52e0 -->

核對前輪工具鏈本機基線與 12c1307，完成本輪藍圖準備、技能補件及案例呈現。實際課程藍圖在隔離區可讀取完整技能；正式 ASR 與安裝待獨立試做。


## [2026-11-25T07:34+08:00] 先展示文字案例再選驗收策略

<!-- devnote-review:6a028129d8bba36782e78248 -->

新增明確的合成試做或先安裝待實跑選擇。兩種路徑及安裝後待驗收標示實測通過，保留課程流程待選工具與 ASR 資源缺口。


## [2026-11-25T07:41+08:00] 首次安裝預選實跑驗收與綁定稽核

<!-- devnote-review:a53af2e84ed4c5b4adadfea8 -->

依使用者選擇，首次安裝先展示文字案例、預選實跑驗收，再記錄實際回覆。在 E:/RoutineKeel 的新版字幕藍圖記錄選擇與補強提案，8 個能力未綁定。


## [2026-11-25T08:26+08:00] 缺口續作規則與 Adapter 開發入口

<!-- devnote-review:be2b9439e14f83114e1a2f78 -->

將可修復缺口續做至安裝寫入 AGENTS.md。底座主動觀測已配置宿主工具及已安裝本機 Adapter。字幕 VAD 與 Whisper 以同一補強工作取得隔離資格收據，列出剩餘能力。


## [2026-11-25T09:21+08:00] Windows 啟動回復與藍圖工作查找

<!-- devnote-review:1b6b9e84747908cdbe1fb15c -->

補上本機 Python 優先、舊環境回復與啟動錯誤保留。以相同草稿指紋查回工作和驗收策略，避免復原後重開或重問。


## [2026-11-26T01:23+08:00] 同工作補全字幕資格並正式安裝

<!-- devnote-review:a66561bd5ee8ad2851178930 -->

補交宿主與本機案例。修復本機探測工作目錄，以及含連字號 ID 的 Python 套件名稱。八個 Adapter 合格後在隔離副本及正式工作區安裝，九項正式驗收沿用原選擇。


## [2026-11-26T03:49+08:00] 本機素材上限設定為 5 GiB

<!-- devnote-review:892c21dcdc255e4b58135b29 -->

依使用者指定調整底座正式匯入及試做補件，驗證邊界與 520 MiB 合成影片抽音後，更新正式工作區的底座套件並檢查正常啟動。


## [2026-11-26T22:39+08:00] 交付 5 GiB 修正後的本機 0.3.0 版本

<!-- devnote-review:fb6cbc69bdfe4246ac5970fe -->

核對本機完整 ZIP 與四個分包的 SHA-256、Windows 全新解壓啟動紀錄及 18 項封裝測試。真實課程的九項驗收仍依 observe_runtime 排到實際執行。


## [2026-11-26T23:45+08:00] 校稿配額隔離驗收與能力綁定規格

<!-- devnote-review:338bf964e92fb9387e5050c2 -->

修復不一致的模型呼叫上限，完成隔離資格與安裝及本機 Ollama 實測。新增統一 Runtime、六條綁定、三條缺件處理與併行的規格包。正式啟用與真實課程驗收待續。


## [2026-11-26T23:54+08:00] 能力與工具綁定 Stage 0 基線通過

<!-- devnote-review:39d84e7ba171653c8ea95118 -->

核對 CLI、MCP 與 Studio 的 Runtime 選擇、uv 深暫存錯誤、短暫存成功及串行基準。完成 Windows 和 WSL POSIX 共 85 項回歸與備份還原。接續 Stage 1。


## [2026-11-27T00:12+08:00] 能力與工具綁定 Stage 1 Runtime 與初裝驗收通過

<!-- devnote-review:47c689c5e2c69049d8c2398e -->

以 Windows 和 WSL 新解壓環境驗證唯一 Runtime 及 Studio 獨立模式，完成 uv 深路徑故障恢復及同操作收據驗證。接續 Stage 2。


## [2026-11-27T00:30+08:00] 能力與工具綁定 Stage 2 持久併行通過

<!-- devnote-review:ccedecefd0f4452d0795c920 -->

SQLite v8 保存綁定工作，原子認領採用世代與期限，準備和資格併行。完成正式入口測具、SQLite v7 回復與 Windows、Linux 回歸。Stage 3 接續本機工具。


## [2026-11-27T00:45+08:00] Stage 3 本機 CLI 與 Skill 實跑通過，字幕模型待補

<!-- devnote-review:7e58675e979b323927460f1f -->

CLI 與 Skill 完成隔離安裝及執行。字幕接回既有 faster-whisper Worker，核對映射與套件型別；原模型與依賴未快取，等待使用者選擇。


## [2026-11-27T00:55+08:00] Stage 3 純規則 Skill 實跑與字幕驗收入口

<!-- devnote-review:ef307e26e231ecb10db8aee6 -->

已由完整規則 ZIP 編譯到宿主派送，使用本機模型完成串流與結果回填。以實際安裝的字幕 Adapter 確認正確測具和缺件狀態。保留原 Stage 3 放行條件。


## [2026-11-27T01:02+08:00] Stage 3 字幕標準資格驗證保留缺件工作

<!-- devnote-review:0933c520e64229e4c7f730aa -->

用打包底座及實裝字幕 wheel 驗證標準資格入口。缺模型與 profile 記為 NOT_RUN，重新檢查沿同一工作推進；真實推論仍等待依賴。


## [2026-11-27T01:08+08:00] Stage 3 本機輸出資格契約

<!-- devnote-review:3483a395a38f9b4ba91451e1 -->

補上本機具名輸出的 schema 驗證與兩組字幕語音案例。14 項回歸通過，打包底座已用新案例驗證缺件時保留工作並回報 NOT_RUN。實際 large-v3 推論待權重及 CPU Profile。


## [2026-11-27T02:04+08:00] Stage 3 字幕 CUDA 與區段續跑

<!-- devnote-review:baad8f75f70d43daf9f27ce2 -->

依使用者同意下載、驗證模型，並在 RTX 5090 通過實際推論。補上 GPU 確認、Windows 資格子程序的架構辨識與 Graph 區段檢查點。以正式資格入口取得隔離收據與綁定鎖，硬體實測從首區續接至第二區。


## [2026-11-27T02:15+08:00] Stage 4 MCP stdio 宿主派送

<!-- devnote-review:5f3aaea805c103805da069d5 -->

新增可信宿主可使用的 stdio 派送入口，以單次協定請求呼叫已領取工具並保存回執。真實測試伺服器七個案例各接收一次工具呼叫，通過 27 項回歸。


## [2026-11-27T02:27+08:00] Stage 4 宿主模型串流驗收

<!-- devnote-review:bef8c8f55eaf28803b6aeb0d -->

通用派送接通本機 Ollama。實測 CPU 上的 Gemma 4 E2B 串流、結構輸出、token 與單次請求。8 項模型驗收和 42 項 MCP 及 B07 回歸通過，開始 Stage 5。


## [2026-11-27T02:46+08:00] Stage 5 本機工具往返及扣抵

<!-- devnote-review:7c5f694e9fce8c28573a732f -->

限制模型呼叫至已綁定本機工具及本次額度，模型與工具請求送出前寫入扣抵。實際 Gemma CPU 往返以原 ID 回填一次工具結果並產生具名交付。截斷案例保留完成的工具結果及原待辦。


## [2026-11-27T03:05+08:00] Stage 5 完成與 Stage 6 配方選擇

<!-- devnote-review:a5ec1bb93d3d7206b6318504 -->

完成真實 MCP 工具往返與模型呼叫可攜 Python、ffprobe。Stage 6 補上選擇多份核准安裝配方的入口，驗證未核准時保存研究，取得授權後沿原工作只準備選中的版本。


## [2026-11-27T03:40+08:00] Stage 6 原廠 wheel 與 Windows 隔離試做

<!-- devnote-review:f203fe8f937d275e24f88649 -->

核對並下載已授權的 PyAV wheel，原工作沿短路徑完成隔離試做與離線執行。驗證兩分支等待授權、派送前撤權、未知回執及隔離程序重試，接續 Stage 7。


## [2026-11-27T04:08+08:00] 字幕逐段辨識續跑與 Stage 7 整合查核

<!-- devnote-review:a347cbc17d67f78a53532e65 -->

正式原版已有程序內逐段辨識，缺少中斷續跑。字幕候選 0.5.2 接上 ZIP 逐段讀取及持久檢查點。實跑 large-v3 CPU 完成兩段並沿用第一段。正式長片與換綁仍待。Stage 7 補入 Windows ffprobe、WSL 冷啟動、SQLite 回復及 Windows 回歸未過項目。


## [2026-11-27T04:37+08:00] 能力與工具綁定 Stage 7–8 本機交付通過

<!-- devnote-review:9561f1d5dbc0cf1976e16b54 -->

修復 Studio 匯出重驗的 Runtime 選擇，實測 Windows 逾時邊界後重跑原案例。Stage 7 整合、效能、六類工具、補件、回復和字幕 CPU 驗收完成。Stage 8 以最終 ZIP 在 Windows 及 WSL 乾淨環境離線安裝及執行，保存操作指引、SHA 與前版回復證據。


## [2026-11-27T12:38+08:00] 複核字幕續跑交接與效率規格基線

<!-- devnote-review:feef0849cda833236ddb4442 -->

複核 0.5.2 的 CPU 續跑、Windows／WSL 本機候選與 SQLite 回復證據。核對現行 Graph ZIP 路徑及傳統 Worker 的進度寫入差異。已盤點效率附件 117 條規則、16 組案例，使用者確認第一版自動準備及隔離驗證候選，正式採用須確認。


## [2026-11-27T12:46+08:00] 工作流效率檢核與修正規格交付

<!-- devnote-review:fdc8a9e8e89524764df91da6 -->

交付技術版、白話版、Codex／Claude Code 分階段計畫及規則索引。規格機械查核通過。實作、效能與真實裝置驗收列入開發階段。


## [2026-11-28T16:18+08:00] 工作流定稿整併 Stage 0 回歸與回復

<!-- devnote-review:18cff80d12b78cb03bef8f1b -->

固化 1800fc7 的既有測試及可校驗回復點。開始舊流程冷暖量測，尚未變更正式流程。


## [2026-11-28T16:47+08:00] 工作流定稿整併 Stage 0–1 通過

<!-- devnote-review:7170f269c40c90582fc3946d -->

取得 20 次舊流程冷暖基線。接通宿主單次流程確認、既有候選驗證及已定稿版本的正常 CLI 與 MCP Run。Stage 2 回歸仍在執行。


## [2026-11-28T16:58+08:00] 工作流定稿整併 Stage 2 通過

<!-- devnote-review:c22842afb6eafd62939329bf -->

11 項回歸涵蓋流程確認前的工具及驗收方式、三種題型、過期與拒絕答覆，以及工具變更的同工作續作。Stage 3 以實際回執確認版本採用與回退。


## [2026-11-28T17:45+08:00] 跨宿主實測與 Cowork 重送範圍

<!-- devnote-review:2db9060ef680de29055e321b -->

核對封包的兩項 CLI 宿主實跑與個人設定精確還原。Cowork 待使用者用正確 JSON 提交原工作，未將此次拒絕登記成定稿。


## [2026-11-28T18:05+08:00] 分享往返驗證與 Cowork 定稿契約核對

<!-- devnote-review:e53ba2b1650ce2f02763a360 -->

分享往返七項通過並驗證可沿原工作接續。唯讀核對 Cowork 第 3 版的定稿題與章節指紋。設備舊案例首次重播 19/20，草稿分類差異待調查。


## [2026-11-28T18:32+08:00] 定稿與安裝分離、回歸及狀態觀測

<!-- devnote-review:e1ee94a514e67936d41c8321 -->

已驗證安裝位置衝突時仍能執行定稿版本，排除後沿原建置安裝；後續授權安裝在中斷後可續接。觀測未完成工作改用唯讀 SQLite，完成時仍依工作鎖核對再提交。WSL 修訂程式 24 項通過，效能與最終封包續驗。


## [2026-11-28T19:25+08:00] 設備流程同工作定稿與 20 案完整 Runtime 驗證

<!-- devnote-review:3de596a4ffc60d358aebdde0 -->

完成設備合成資料 20 案的 Runtime 運行。整併入口沿一次確認及同一工作完成 13 項資格、定稿安裝和版號執行，沒有實際外部通知。補齊具範圍的環境重驗和本機寫入資格檢查點。最新 ZIP 已核對並通過 WSL 28 項，Windows 與速度閘門續驗。


## [2026-11-28T19:35+08:00] 宿主連線的配對速度與定稿交接重送驗證

<!-- devnote-review:64c8b10140f0beac0b7509a7 -->

40 對 WSL 宿主連線量測全組達標。逐次啟動 Studio 程序的舊量測仍獨立保留。最新裝包驗證附件比例與串流，並確認 Studio 保存確認後中斷仍能重送原請求取得定稿。Windows 固定套件量測及 handoff-replay 候選重驗續做。


## [2026-11-28T20:11+08:00] Windows 實際宿主交接及固定套件配對結果

<!-- devnote-review:b330de11a07beaf80cb94cc1 -->

最新候選在 Windows 真正跑通 Codex、Claude Code 及跨宿主交接。跨宿主續作換程序而沿用原工作和建置，保持一次送交。固定命令程序模式已完成 20 對且速度閘門未通過，另外啟動同候選的宿主連線模式配對。


## [2026-11-28T22:09+08:00] Windows 宿主連線量測與 Cowork 送交契約核對

<!-- devnote-review:1590c74e86824704d1fb0646 -->

Windows 宿主連線四組皆未達縮短 20%，自動處理增幅符合上限。已安裝套件的設備試做重播顯示重複初始化省略無穩定收益。Cowork 原工作已唯讀核對修訂版、四章指紋與唯一的定稿題，送交待使用者操作。


## [2026-11-28T22:22+08:00] 隔離試做寫入調整與 WSL 裝包回歸

<!-- devnote-review:f40e876116c0156331b593d2 -->

只在安裝器建立的隔離 Graph 驗證工作區，延後暫存狀態與日誌的磁碟同步。案例結果、驗收證據、進度與正式執行照常同步。新 ZIP 在 WSL 兩種啟動方式及裝包後 46 項回歸均通過。Windows 整體效率待正式配對驗證。


## [2026-11-28T22:30+08:00] Windows 新候選啟動與設備案例重驗

<!-- devnote-review:ad1ff897776dbc1a5055ff05 -->

Windows 整合包與獨立 Studio 從新候選啟動，離線缺少的依賴使用先前核對過的快取從同一目錄續作。新版設備草稿與首次執行兩案經正常 Runtime、固定素材和模擬 Outlook 回執通過。WSL 新版裝包後的邊界矩陣、附件和串流亦通過。Windows 配對及設備 20 案依序等候前序測試完成。


## [2026-11-28T22:42+08:00] 並行日誌鎖逾時重現與候選完整性注入驗證

<!-- devnote-review:fb4e8498158e820e9d396136 -->

Windows 93 項回歸有一項並行日誌逾時，單獨再現。Windows 原始碼新增同程序執行緒協調及明確逾時代碼，跨程序檔案鎖保留在同一 30 秒限額內。WSL 發行候選實際注入 IR 與 wheel RECORD 錯誤後按原草稿修復通過。


## [2026-11-28T22:58+08:00] Windows 宿主配對結果與定稿登錄精簡

<!-- devnote-review:045ba67537b692a2448da9a0 -->

暫存寫入候選 Windows 宿主連線 20 對功能成功，但皆未達效率閘門。已提交事件指出安裝後的登錄階段額外耗時 1.462 至 2.162 秒。已精簡執行目錄及暫存重驗資料檔，保留完整候選 ZIP 及驗證；Windows 受控寫入與 WSL 舊版、分享與回退回歸通過。Windows 並行事件對照中前版仍失敗，源碼修正通過 3 項。


## [2026-11-28T23:14+08:00] Windows 命令配對結果與版本精簡候選佇列

<!-- devnote-review:faebaeac482799df7be71e3b -->

Windows 命令程序 20 對功能成功，四組時間增加 9.890% 至 18.184%，僅通知冷符合自動處理增幅上限。新候選已核對並鎖定部署來源指紋，排在設備與 Windows SQLite 診斷後開始建置及兩平台裝包驗收。WSL SQLite 對照功能全過，Windows 可見性試驗確認 immutable 讀取可能落後未 checkpoint 的 WAL。


## [2026-11-29T00:00+08:00] 設備完整交付驗證與案例暫存寫入候選

<!-- devnote-review:010efc302a78056b919ee0c3 -->

設備全案確認 20 個 Run、具名結果及 120 個交付檔案。Windows 隔離對照與 WSL 原型驗證使案例暫存和 SQLite NORMAL 安全限定到試做。版本登錄候選的 Windows DNS 和 WSL PyYAML 網路依賴使啟動失敗；新版保留 UV_OFFLINE 與驗證快取，WSL 裝包後 50 項通過。


## [2026-11-29T00:08+08:00] 新版 Windows 裝包通過及同建置中斷續作驗證

<!-- devnote-review:6103182ae147ce478319ac39 -->

Windows 離線啟動及六項裝包後生命週期通過。新版 WSL 工具與隔離矩陣、附件與串流回歸通過；受控試做程序終止後第二條 MCP stdio 原建置續作，驗證執行與 ZIP。新候選兩平台的完整效率配對依序執行。


## [2026-11-29T00:25+08:00] 試做尾段定位與記憶體套件驗證原型

<!-- devnote-review:96528ee73f251c9073bbaaf4 -->

Windows 文字配對實際觀測到最後案例進度至驗證收據的耗時增加，涵蓋比對、程序結束及證據保留。用同一有效候選驗證直接使用套件位元組的檢查，另注入錯誤 RECORD 和修改 Graph，確認仍正確拒絕。保存機器判定與後續計時程序。


## [2026-11-29T00:39+08:00] Windows 宿主配對失敗與就緒工具預覽精簡

<!-- devnote-review:3a59352242b18a314484ff06 -->

正式宿主連線 20 對功能過，四組均未達效率門檻。即使假設整併試做尾段和版本登錄耗時為零仍不足 20%。按確認前提交版次比對，40 個就緒預覽存在重複的缺口選項工作，已省略該支線並保留原能力預檢。


## [2026-11-29T00:47+08:00] 共用已驗證 Graph 與減少就緒預檢重複工作

<!-- devnote-review:3cfffdd3298edcd3437a2205 -->

底座能力解析後回傳原已驗證的 Graph 給補強預檢，公開報告格式維持。無能力缺口的預檢省去宿主準備及缺口選項分支，集中測試確認仍可送試做及呈現驗收選項。Windows 命令程序文字冷／暖資料已產生，完整效率報告待四組結束。


## [2026-11-29T01:11+08:00] 跨平台正式量測與耐久試做證據候選

<!-- devnote-review:64fe1693867cc8b86b8c0ac0 -->

案例暫存候選兩平台正式配對完成，WSL 八組達標，Windows 八組未達。逐檔同步是 Windows 隔離剖析中較大成本；單一耐久封裝縮短 1.358／2.062 秒，同樣保留取證文件並可修復。已在下一候選接入封裝與同請求預檢重用。WSL 新版從 ZIP 啟動並 55 項通過，受控中斷沿同一建置完成。


## [2026-11-29T01:27+08:00] 耐久證據候選裝包通過與 WSL 八組效率達標

<!-- devnote-review:ba9f00d1f31ec056f85aaebd -->

核對 Windows 首輪日誌測試 20 秒觀測逾時後留下 50 筆唯一事件。更新測試期限與子程序回收，原 ZIP 重跑通過，分別保留初驗與重驗。WSL 宿主連線和逐次啟動 Studio 各 20 對均達標。這次亦核對 Cowork 唯一待答題、章節與未使用請求識別碼，保留給使用者在原會話送交。


## [2026-11-29T01:55+08:00] 核對一次定稿與零中間匯出的實測收據

<!-- devnote-review:1fb8fe619febf1bdf31a4344 -->

逐一核對 WSL 官方配對工作區的 Studio 修訂及本機輸出，舊流程兩次確認與一次中間匯出，整併流程一次確認與零中間匯出。兩路 60 組案例的輸出、觀察及 180 個交付檔案吻合，耐久證據封裝 300 個成員皆與檢閱檔一致。Windows 部分樣本通過同法驗證，排定最新候選原設備通知全案例重驗。


## [2026-11-29T02:36+08:00] Windows 宿主連線效率初判與冷啟動改善

<!-- devnote-review:47a9edc9c285ac8f4c466d05 -->

同一候選的 Windows 宿主連線 20 對功能通過，文字冷啟動差 0.692 個百分點，其餘三組通過，四組均符合自動處理增幅上限。逐次啟動模式完成文字 10 對。已合併定稿版本的保留與登錄鎖，並讓新建草稿只初始化所需結構。版本鎖資料模擬的衝突與中斷重試通過，兩項實體回歸與縮時仍排程中。


## [2026-11-29T03:11+08:00] 正式配對、雙宿主重驗與版本鎖候選

<!-- devnote-review:eb1e2c06fe0ece64b28f9123 -->

封存耐久證據候選 80 對正式配對及 Windows 雙宿主重驗收據。原 Codex 沙箱暫存路徑限制與 Claude 覆核路徑問題分開復驗。版本鎖候選已建置並核查三個修改模組，WSL 新包的離線啟動、56+41 項回歸及中斷續作均通過。Windows 配對與後續診斷已按順序排定。


## [2026-11-29T03:20+08:00] 核准 Windows 冷啟動結果與設備全案通過

<!-- devnote-review:366e3de5be76100a4fcd67c3 -->

使用者同意 Windows 宿主連線文字冷啟動 19.308% 計為本次通過，原訂 20% 與原始樣本照錄。設備通知 20/20 通過並核對 120 個實體文件、實際外部通訊零。Windows 單鎖與初建診斷已實測，兩項各自的配對中位數為增 0.067 秒與省 0.009 秒。


## [2026-11-29T03:35+08:00] Codex 與 Claude Code 問答綁定及新版 Windows 裝包

<!-- devnote-review:a16b7d79f3b73becce5bd312 -->

使用實際 Codex App Server 和 Claude Code AskUserQuestion 送回合成選擇、是非、純文字，再用已裝發行包 MCP 核對兩種回覆與兩宿主的題目、範圍及持久答覆一致。版本鎖候選 Windows 離線啟動與 11 項裝包回歸通過，附加計時已停止。


## [2026-11-29T03:53+08:00] Codex 與 Claude Code 原生終端畫面通過

<!-- devnote-review:1a3533545dbcf40f2ddfb63e -->

兩個安裝中的 Windows 宿主在隔離終端實際顯示 RoutineKeel 編製的同版選擇題與是非題，從鍵盤提交後接收純文字。Codex 使用不留存的本機會話，Claude 由隔離會話原始事件補核字串格式回覆。已確認 Cowork 仍第 3 版待答。原生 macOS 無本機環境。


## [2026-11-29T04:31+08:00] 工作流設計整併本機驗收結案

<!-- devnote-review:227ecd0a8c2bd8c390704d9b -->

核對兩份候選與套件收據、效率核准、設備案例、宿主及工具契約。依使用者決定，Cowork 與原生 macOS 保留為後續實機驗收，本階段予以結案。


## [2026-11-29T08:33+08:00] 發布 RoutineKeel 最新 GitHub Release

<!-- devnote-review:c9bd0513c07425e9ce53385d -->

合併 PR #19 的發行修正。Actions #62 在三平台驗證通過後發布 e750e84。從公開 Latest 下載五份 ZIP，校驗 SHA-256 與 CRC。Cowork 與原生 macOS 實機操作仍依原安排另驗。


## [2026-11-29T09:30+08:00] 發布 RoutineKeel 0.4.0

<!-- devnote-review:477f668176394eb96c12e11b -->

同步底座、Workflow Studio 與 workspace 版號。Actions #63 通過三平台，公開 Release 標題與 Latest 連結已核對。五份 ZIP 已重新下載並校驗。字幕流程 0.5.2、複製範例 0.2.4 沿用獨立版號。


## [2026-11-29T09:39+08:00] 工作流效率檢核 Stage 0–2 通過及 Stage 3 隔離候選

<!-- devnote-review:7285b41682c6ffb6d30c9aa1 -->

Stage 0 已核對 117 條規則與 16 個案例，Stage 1–2 已交付收據與止損。Stage 3 完成已配置 CPU 和本機批次的隔離對照，採用與回復由批次測具驗證。最終增補回歸與 GPU 實機仍待驗證。


## [2026-11-29T09:44+08:00] 工作流效率檢核 Stage 3 本機驗收通過

<!-- devnote-review:31a8dea8571b6720ac9bc08a -->

批次候選與已配置 CPU 對照都完成隔離配對。已驗證無副作用比較、兩輪止損、同案指紋、具期限的效率例外，以及批次採用與回復。最終回歸 131 項通過，底座與 Adapter 封裝相符。未取得實際 CUDA 推論證據。


## [2026-11-29T10:04+08:00] 工作流效率檢核 Stage 4A Worker 收據與 CUDA 實跑

<!-- devnote-review:4b5d58f99455a655f5a1a07a -->

增加每 Worker 分階段計量與佇列接手證據，區分 Windows Python 啟動器與實際工作 PID。RTX 5090 的現有 CUDA／FP16 環境重新完成模型驗證及兩段合成語音。框架回歸 141 項通過，字幕 Graph 歸屬補驗 49 項通過。


## [2026-11-29T10:34+08:00] Stage 4A 本機驗收與 Stage 4B 寫入量基線

<!-- devnote-review:38ebfa1de71be4e0489c0c75 -->

27 條規則、案例 13、實際 CUDA 語音與候選裝包已核對。175 項框架與 26 項音訊套件測試均通過。Stage 4B 傳統進度寫入隨 16／32 段增加約 3.78 倍，Graph 約 1.96 倍。兩側在故障後只處理缺少的 9 段，成果指紋一致。


## [2026-11-29T10:58+08:00] Stage 4B 增量 progress 候選與已驗證舊檢查點

<!-- devnote-review:68bab10841f3125105b56830 -->

傳統 16／32 段冷暖配對保持成果，32 段冷態進度寫入 22,205 降至 2,704 bytes。兩條路徑能用新版復原和舊版回讀，CUDA 舊檢查點命中兩段。完整候選 206 項通過，兩項 POSIX 平台條件略過，收集成本低於工程上限。


## [2026-11-29T11:26+08:00] Stage 4B 本機驗收與 Stage 4C 上下文基線

<!-- devnote-review:d00fa7a0d4070d7cb2514bfc -->

Stage 4B 最終回歸 296 項通過，Windows 平台排除兩個 POSIX 啟動測試。冷暖觀測開銷 14.806 與 10.332 ms。最終候選核對 5 份 ZIP、65 個來源檔、21 條規則。Stage 4C 的 4／8 輪序列化控制分別重送 6／28 份工具結果。


## [2026-11-29T11:54+08:00] Stage 4C 宿主上下文候選與實機引用對照

<!-- devnote-review:01388a122d670f9a37e26ccb -->

本機候選 152 項全過。gemma4:e2b 與 MCP 的完整回傳／短引用對照另有 2 項通過，同為 3 次模型呼叫，末輪工具內容 600 降至 350 個 UTF-8 bytes。模型長重複參數抄寫曾偏離，最後以短查詢鍵隔離驗證。檢索輸入側 5 項基線通過。


## [2026-11-29T12:27+08:00] Stage 4C 有界檢索、索引重建與候選對照

<!-- devnote-review:9ad8302f57a126cfc7b4362c -->

Documa 0.9.0 實測保留兩份必要引文，段數 4→2、回傳 1,427→1,059 bytes。五組配對的重複搜尋由 2 次降至 0。核對索引歸屬、版本、搬移後失效、局部更新、來源移除和舊索引相容。Runtime 與 Studio 皆以候選 wheel 取得指定引文。Stage 4C 保持進行中。


## [2026-11-29T12:43+08:00] Stage 4C 模型上下文預算與輸出停止

<!-- devnote-review:695993ee44118357615f32fa -->

補上 CTX-10 的前置估算、超限拒絕與實際 token 校準，以及 CTX-07 和 LLM-04 的輸出停止分支。Ollama 0.40.18／gemma4:e2b 的基線及預算組皆保留兩份必要引文，回報 454／16 input／output tokens。將輸出限制設為 6 時以 length 停止並保存用量。候選 102 項回歸通過，Stage 4C 仍在進行。


## [2026-11-29T12:57+08:00] Stage 4C Graph 零模型工作與確定性品質對照

<!-- devnote-review:e3a343aadc158f2ab718aeab -->

新增 LLM-02 的空集合、原值已達標及免修分支證據，另從候選 wheel 驗證既有 Run 快照讀取前後 SHA-256 一致。確定性複製的實機對照中，模型兩次請求僅一筆符合，text.copy 零次請求且兩筆符合。留下 LLM-01 未等值的品質證據。


## [2026-11-29T13:20+08:00] Stage 4C 工具診斷與必要回填欄位

<!-- devnote-review:c45c8a3be21d2a5b5b357259 -->

新增工具診斷省略、必要引文與終端狀態保留及缺件停止。固定提議後以實際 MCP 和 gemma4:e2b 對照相同輸出，回傳 5,322→146 bytes，後續輸入 1,286→203 tokens。另保留真機自主呼叫與例外只出代碼的未過證據。


## [2026-11-29T13:34+08:00] Stage 4C PDF 原生文字與掃描頁 OCR

<!-- devnote-review:f9c5502cd1cf2acccce9d5b3 -->

新增可選 PDF OCR 檢索並保留原生索引。Documa 0.9.0／RapidOCR 1.4.4 在 Runtime 與 Studio 均取得第 2 頁掃描文字和位置，候選重用及前版原生快取一致性已驗證。空白頁多做一次 OCR，稀疏原生頁替換候選遭拒。64 項回歸全過，Stage 4C 保持進行。


## [2026-11-29T13:55+08:00] Stage 4C 字幕音訊共用解碼與 VAD 工作量

<!-- devnote-review:410c4f425ddfa406f52b8ccf -->

確認相同 PyAV／FFmpeg 後共用來源解碼，保留 16 kHz 單聲道與 44.1 kHz 雙聲道的原時間軸。候選 AAC 五組配對逐位元相同，來源解碼 2→1。實際 Silero 選出的片段皆與原音逐樣本一致，短語音抽查記錄約 23 ms 起點差。重新核對 ASR Worker 簽章與回復，候選 98 項回歸通過。


## [2026-11-29T14:17+08:00] Stage 4C 模型迭代止損與候選用量

<!-- devnote-review:c82125a2ae3c1417a2aa2d39 -->

新增按具名證據停止的模型迭代及相同候選的實際消費判定。gemma4:e2b 實測重複兩輪後止損，保留 178／14 input／output tokens；未消費的一次候選請求保留 59／9 tokens。舊 Graph 指紋與停止行為仍可回讀，新候選回歸 101 項及隔離模型回歸 178 項通過。


## [2026-11-29T14:33+08:00] Stage 4C 確定性替代正式比較與採用

<!-- devnote-review:6f0371c8c85f17abc4a32cd3 -->

接上具名確定性替代，從實際已結算的原版 Run 比對固定、變更與未見的獨立預期。gemma4:e2b 三次請求共 182／32 tokens，本機複製候選零次。已實測品質不等值及回執變動拒絕，並核對隔離套用、回復及 97 項候選回歸。


## [2026-11-29T14:56+08:00] Stage 4C 字幕批次與項目隔離

<!-- devnote-review:c5c79bdcb0fa9378d995319b -->

字幕宿主新增逐批實際計數、項目指紋、保護片語、逾期與取消檢查。110 項合約與 58 項候選回歸均全過、零跳過。隔離實機中 Gemma 合批的請求數由 6 降為 2，逐筆和合批各只通過一案。GPT-OSS 逐筆通過兩案。保留各配置的品質、已結算用量及路由重算證據。


## [2026-11-29T15:21+08:00] Stage 4C 字幕候選資格與選頁 OCR 試做

<!-- devnote-review:4ff5fae07633c7c0088f615d -->

五組字幕對照中兩種 Gemma 配置均只過 4／5，GPT-OSS 逐筆 5／5。正式資格拒絕內容差異、項目錯配及過時觀測。47 項資格、88 項候選與 58 項 Studio 回歸通過。Documa 只辨識兩份 PDF 的原第 2 頁，重建後可從原始來源檢索到該頁文字。


## [2026-11-29T15:33+08:00] Stage 4C Runtime 與 Studio 選頁 OCR

<!-- devnote-review:50f83be3f575863cf5ba259e -->

Runtime 與 Studio 共用經核對的 Documa 0.9.0 選頁路徑。五次對照的全頁 OCR 由 2 降為 1，原頁碼、座標與原生 IR 保留。稀疏混合 PDF 可查回第 2 頁。5 項專項、72 項候選回歸皆通過，五份 ZIP 和隔離執行的候選 wheel 已核對。


## [2026-11-29T15:45+08:00] Stage 4C 宿主長歷史與固定版次校閱

<!-- devnote-review:598cb6f457dc608b146b447a -->

設計工作以唯讀游標帶出有限的版次索引，並可讀指定原始快照及同版校閱章節。五組合成歷史的接續回傳維持約 15.6 KB，保留相同的承接資料。過時章節指紋無法送交當版定稿。66 項封裝與 23 項 Studio 回歸全數通過。


## [2026-11-29T16:03+08:00] Stage 4C Studio 工具範圍與圖片視覺對照

<!-- devnote-review:71d9b6eec212a6235ae7f1bc -->

指定工具範圍和同請求相同圖片共用已經候選驗收。73 項 Studio 及 88 項候選回歸通過。五組實機在片段與工具負載較小時能辨認 5／5 個指定工具，兩種配置仍無完整視覺合格案例。保存兩輪模型結果、逐位元等值及 OCR 對照。


## [2026-11-29T16:25+08:00] Stage 4C 模型路由報告與 Stage 4D 基線

<!-- devnote-review:a2359c8da7b3654a389f5564 -->

CLI 與 MCP 可用已結算的 Graph Run 比較直接、分級、升級路由。三組受控案例核對失敗用量和合格分母。54 項關聯候選回歸及 wheel 重算通過。依使用者指示保留字幕與視覺失敗證據並暫置；Stage 4D 已量測去重、混合服務欄位缺口及靜態圖形上界。


## [2026-11-29T16:46+08:00] Stage 4D 多服務計量與合格交付成本

<!-- devnote-review:78564fc3a7a4ce19f06df1eb -->

MCP 保留原始數量、服務、幣別與結算基礎；直接 API 按費率指紋保留估算。正式發布算合格，預覽和失敗顯示零分母並保留費用。6 項專項及 88 項候選回歸通過、零跳過，候選 wheel 驗證幣別分項。Stage 4C 模型路由候選 wheel 補充驗證完成。


## [2026-11-29T16:59+08:00] Stage 4D Graph 迴圈止損與共用

<!-- devnote-review:631aafa8f55a13526dd39df3 -->

普通迴圈進展、跨迭代與同 Graph 重複工作接入效率報告。核准共用設定在五組配對中減少六次純計算、保留輸出與項目順序；耗時增加的樣本依指示暫置。78 項候選回歸和候選 wheel 三例全過。


## [2026-11-29T17:12+08:00] Stage 4D Graph 分支、依賴與規劃證據

<!-- devnote-review:3996f4293991a19afac1f094 -->

GRAPH-05 至 08 接上未選分支、輸出消費者、純順序依賴、實際 Join／展開及規劃檢查點。78 項候選回歸及候選 wheel 三種情境通過。先前的 Stage 4C 擴大回歸結束，127 項通過。


## [2026-11-29T17:37+08:00] 效率檢核 Windows 與 WSL 本機候選交付

<!-- devnote-review:571d48c8c7d2824883e50277 -->

完成工具同輪、純結果重用及 MCP 集合往返驗收，整合回歸修正公開 Schema，重建 Stage 6 本機候選。Windows 與 WSL 的必要本機範圍通過，候選、操作及回復證據已定位，實機品質與負效能案例依使用者指示暫置。


## [2026-11-29T19:03+08:00] 效率檢核主題提交與 main 上游整合驗證

<!-- devnote-review:2b941acd99578379395ac743 -->

沿階段快照完成 19 筆主題提交。初次推送因上游較新遭拒，合併 0568c9d 並解開五個檔案的衝突。保留 0.4.0 發行修正與效率檢核，重跑 Runtime、Studio 及隔離套件驗證。


## [2026-11-30T10:18+08:00] routinekeel-internal 補齊技能缺件與工具綁定續作

<!-- devnote-review:856e96befbe7f18abb995b1c -->

0.2.1 把技能缺件處理放在初稿校閱，工具查找仍待流程確認。清冊失聯或缺 Adapter 時沿原工作先查本機綁定，再保存必要的一手來源方案。中央修訂、演進、安全與 11 個產品回歸案例通過。


## [2026-12-01T01:59+08:00] 0.4.6 整合候選證據與 P0–P2 規格基線

<!-- devnote-review:14ea45b7164f8e54cebafdf7 -->

核對三筆交接證據、整合候選清單及 Stage 5 Windows 交付。附件以舊版為基準，本輪全庫 Ruff 重跑為 16 項，另以隔離 SQLite 重現已提交 WAL 的可見性差異。規格等研究方向確認，Linux／macOS 整包仍待驗收。


## [2026-12-01T02:21+08:00] 定稿 P0／P1／P2 修改規格

<!-- devnote-review:0ff532d176be0965cfc7a34e -->

使用者確認完整範圍後交付三份規格，涵蓋 17 項、13 個 Codex 階段及對應回復。文件追溯、連結、白話用詞和 SVG 通過。產品實作、原生跨平台、正式宿主與遠端發行由後續候選驗收。


## [2026-12-01T02:54+08:00] devloop Stage 0 通過與 Stage 1 本機驗收

<!-- devnote-review:9903049f672d4cb9b5be4ebd -->

正式和候選資產、兩庫重開及 68 項基線測試通過。Ruff 歸零，版本、一致性正負例與正式通道驗證均過。Windows 原生重跑完成；GitHub CI、對外送交及分支強制待使用者授權。


## [2026-12-01T03:00+08:00] 補齊 Stage 1 資產清單查核與原生回歸

<!-- devnote-review:879deddcb7bff8d3691a97d9 -->

查核器增加對缺少及重複元件、產品 schema 漂移、必要摘要缺漏與 ZIP 重複項目的拒絕。重建候選後 28 項封裝測試及 Windows 安裝與回復通過。GitHub 實際 CI 與分支必須檢查等原授權。


## [2026-12-01T03:09+08:00] Stage 1 補 Windows／WSL 同包驗證

<!-- devnote-review:90c572ddc4a9114b4e15db00 -->

WSL 首輪揭露 POSIX venv 符號連結誤判，修正後以受管理的 generation 路徑及重啟收據認定。新版 0.4.6 同一 ZIP 通過 Windows、WSL 原生安裝與回復及鎖定 Ruff。GitHub 關卡仍待授權。


## [2026-12-01T04:30+08:00] 送出 Stage 1 草稿 PR 並修正移轉測試

<!-- devnote-review:98794aa2ec404052210156e7 -->

公開草稿 PR #20 已送出。首輪 CI 發現舊目錄及舊 CLI 介面兩項測試，更新後 Windows／WSL 定向重跑通過。第二輪 Repository quality 已通過，其餘 GitHub 工作進行中。main 設定待另行授權。


## [2026-12-01T05:15+08:00] Stage 1 草稿 PR 最新 CI 通過

<!-- devnote-review:c04a8ae65e8b599729008ce8 -->

Windows 啟動器測試分開核對線上解壓診斷及離線停點。PR #20 最新 head 的七項 GitHub 工作全過；main 分支條件設定另待授權。


## [2026-12-01T10:21+08:00] Stage 1 必要檢查停在 GitHub 本人驗證

<!-- devnote-review:d4410dfbd67b8ecb661f36f8 -->

依使用者續作，GitHub 表單已選 main 與指定品質檢查，送出後要求 Confirm access。再查規則仍未生效，保留分頁等待本人驗證。


## [2026-12-01T10:34+08:00] 確認 PR #20 已合併與分支驗證停點

<!-- devnote-review:bcc0c89fd6de2821d439a2bc -->

核對 PR #20 已合併至 main e7115e4。使用者回報已驗證，原 GitHub 設定分頁重送仍要求 Confirm access，規則回查仍空白。已保留表單，同步記錄本機 HEAD 尚在 d0d6697。


## [2026-12-01T12:45+08:00] 補填使用者看到的 GitHub 規則表單

<!-- devnote-review:bdaffe5c2c77e66626c1e5a6 -->

對照畫面確認兩個同名分頁，已在目前空白分頁補填指定規則並保留。送出遭自動審查拒絕，待使用者明確確認 Create 操作。


## [2026-12-01T13:08+08:00] Stage 1 規則生效並開始 Stage 2 正式配對

<!-- devnote-review:2907f352aa6d9ad8a70454d8 -->

回讀 main 的唯一必要檢查已生效。實作 RK03 採用判定與測試工具，兩個目標環境完成配對試跑；正式 A/A、A/B 量測開始，採用結果尚待收據。


## [2026-12-01T14:31+08:00] Stage 2 配對完成並保留預設採用停點

<!-- devnote-review:b70de355aec5952b90fac13c -->

雙平台正式配對及 Windows 補測完成。重算核對各情境的最低有效數、原失敗分母及噪音；阻擋預設採用後進入 Stage 3 唯讀診斷。


## [2026-12-01T15:05+08:00] Stage 3 雙平台已安裝驗收通過

<!-- devnote-review:e33ea9b6bffa143e0758afe7 -->

Doctor、Plan、Workspace 與 Run 改用一致的 SQLite 唯讀觀測。已安裝驗收發現 Plan 子程序寫入 bytecode，修復後 Windows／WSL 同一 ZIP 重驗通過。進入 Stage 4。


## [2026-12-01T15:24+08:00] Stage 4 佇列收據與中斷回放完成首輪驗收

<!-- devnote-review:e7ae82615b6ed732d574d3a8 -->

新增 Runtime v010 權威收據，並以已安裝候選驗證入列、Run 關聯的提交前後終止。底座安裝意圖及回放通過本機關聯測試。後續續作設計與 Studio 核准、交付及更新邊界。


## [2026-12-01T16:17+08:00] Stage 4 雙平台中斷矩陣與回歸驗收通過

<!-- devnote-review:b7577d649fc76847df67e828 -->

同一候選雙平台驗證交接、資格、建置、安裝、Worker、Run、交付、更新、回復與未知派送；以原收據回放。進入 Stage 5 唯讀工作時間軸。


## [2026-12-01T16:59+08:00] Stage 5 驗收完成並完成 Stage 6 本機驗收

<!-- devnote-review:faf6b0f0a5409b103e8ab657 -->

雙平台時間軸與回歸通過，核准語句先驗證才保存同鍵意圖。FileLock 全面同步並完成 Windows 三格 wheel 與 Windows／WSL 整包。正式簽發及其餘原生 CI 尚待實際證據。


## [2026-12-01T17:48+08:00] Stage 6 公開草稿候選 CI 通過

<!-- devnote-review:548778f3cd2b024cb90cffa8 -->

PR #21 以經審閱的 78 檔原始碼執行候選 CI。三平台九格 wheel、三份同一候選整包與回歸流程均通過，已下載封存及逐格收據。正式 GitHub 簽發與公開資產核驗待授權。


## [2026-12-01T18:04+08:00] Stage 6 正式通道本機安裝預演通過

<!-- devnote-review:0e1c03e77c2ed93e1857da44 -->

以 PR #21 已審閱來源重建正式通道，校驗 ZIP 與 manifest、缺簽發及資產變更的拒絕結果。Windows 鎖定安裝、離線重啟和回復已完成。正式 GitHub 簽發與後續開發順序等待使用者決定。


## [2026-12-01T20:24+08:00] Stage 7 工作流套件預檢通過

<!-- devnote-review:3e43f073d0960160d3f3dcdf -->

按規格記下 Stage 6 尚缺的正式簽發後，完成 Stage 7 雙入口唯讀預檢、過期與改包重驗，以及產品升級相容性。已安裝 Windows 候選與獨立 Studio 測試均通過。


## [2026-12-01T21:00+08:00] Stage 8 可攜證據驗收與 Stage 9 基線

<!-- devnote-review:3b8c85b24e7826fcd64cd1a2 -->

完成最小 JSON、可縮減 ZIP 和獨立接收端查驗。以同候選 Windows 整包產生合成收據，保留原工作資料。重構前保存公開簽章和四組契約測試結果。


## [2026-12-01T21:48+08:00] Stage 9 服務分責與公開 Adapter SDK 驗收通過

<!-- devnote-review:ccaeeb11caf81eb494b97845 -->

WorkflowService 分片後公開契約及資料保持相容。新舊獨立 wheel 在已安裝 Windows 產品均通過資格與執行，公開 SDK 支援明示版本和具名失敗。Stage 6 既有真實簽發缺項保留。


## [2026-12-02T00:01+08:00] Stage 10 版本化比較、歷史重驗與回退驗收通過

<!-- devnote-review:87c4b79d12dd08b07246b2a3 -->

案例集 1.2.0 的等值比較獲採用後實際回退。1.3.0 重驗保留原比較與回退收據。Windows 原生安裝已實跑同一套件。Stage 11 整合來源及封存指紋已固定。


## [2026-12-02T00:42+08:00] Stage 11 對齊交付鎖並通過 WSL 整合驗收

<!-- devnote-review:3661cfc22d7e871dc764defd -->

隔離字幕依賴對齊，整合候選重新固定來源與封存摘要。WSL 整包、所有終止回放、可攜證據與功能試跑有收據。Windows 整包與黑箱通過，完整本機回歸與原生外部矩陣繼續驗收。


## [2026-12-02T01:01+08:00] Stage 11 實際舊版回退與 WSL 正式配對

<!-- devnote-review:d5b6b983e017c4529a0f0f95 -->

WSL 實際 0.4.5 遷移、回退及 55 個中斷點通過。Windows／WSL 同包的 Doctor、活 WAL、時間軸及 FileLock 通過。WSL 正式配對六項通過，首筆進度超過 p50 門檻。已保存 Stage 12 文件修訂草稿及九項追蹤草稿。


## [2026-12-02T01:13+08:00] Windows 真實遷移回退與三格 wheel 通過

<!-- devnote-review:8f7558012d031e9efa55bdb6 -->

Windows 沿原 0.4.5 預覽範圍重送，保持草案、Run 與成果摘要並回退兩庫。3.11、3.12、3.13 wheel 各七項通過。Windows 安裝套件的設計與發行中斷測試正在重驗。


## [2026-12-02T01:33+08:00] 兩平台 55 個中斷案例完成驗收

<!-- devnote-review:09823e61ed1988a1cb22fc23 -->

Windows C 槽用同一 0.4.6 ZIP、原時間門檻重跑發行交接，10 個案例通過。整合收據逐一對照 Windows 與 WSL 的全部 55 案並保留 E 槽失敗。Windows 7 項效能試跑通過，開始正式配對。


## [2026-12-02T02:03+08:00] 雙平台效能門檻及 Windows Studio 整庫

<!-- devnote-review:b7a3bb18a6f534b4e28ce994 -->

Windows／WSL 的四份正式配對已核對並重算，三個佇列 p50 超標。Windows C 槽 Studio 597 項通過。補足開發限定的 Pillow 和 TEST_FAILED 錯誤目錄的定向測試通過，原底座整庫及交付候選仍在驗。


## [2026-12-02T02:26+08:00] 交付候選重建與雙平台實裝通過

<!-- devnote-review:ec25a2a07e2e2918a7b80cf6 -->

底座首輪保留 5 個失敗，修正開發依賴、診斷、測具隔離及字幕指紋後全數重驗通過。交付候選已和原受測包逐項比較，Windows 與 WSL 實裝均過。最新完整 Windows 底座回歸已啟動。


## [2026-12-02T02:53+08:00] 交付候選兩套 Windows 整庫與精確包回歸通過

<!-- devnote-review:9a902ec3b091fc9aaea6577e -->

交付版 Windows 底座 1,256 例、Studio 597 例通過，49 個原跳過維持。Windows 和 WSL 再以同一交付 SHA 完成所有 55 個中斷案例與真實 0.4.5 回退，Windows 三版本實裝 wheel 通過。最新原生 CI 與正式發布待實際授權。


## [2026-12-02T03:06+08:00] 交付來源重播與乾淨 WSL 安裝驗證

<!-- devnote-review:3d64c32d68f9cc41256704b2 -->

最新候選的 137 條變更路徑已對目前遠端 main 做唯讀範圍核對與本機重播，無 GitHub 寫入。乾淨 WSL 由同一已審查 Git 樹重建候選與實裝均通過；保存檔案內容及換行驗證，正式外部驗收仍待授權。


## [2026-12-02T03:15+08:00] 依原項目對帳的 WSL 平台補驗

<!-- devnote-review:ed23f6858f0eb7cd40f9372d -->

交付版已按 Windows JUnit 跳過案例的 ID 補跑 24 個 POSIX 及 8 個鎖定 PyTorch CPU 音訊測例，均通過。17 個本機模型選用項仍留待配置。最新原生 Linux／macOS CI 與正式發布仍各待實際授權。


## [2026-12-02T03:33+08:00] 審查來源的完整 WSL 回歸及跨環境對帳

<!-- devnote-review:31f9ae13145dc9ecbec627c7 -->

乾淨 WSL 來源樹的底座、Studio 和跨宿主回歸均通過，六項影片測例另行核對及補跑。Windows 與 WSL 底座逐案去重為 1,288 個通過；17 個本機模型選用案未執行。原生 Linux／macOS CI 與正式簽發仍待授權。


## [2026-12-02T04:21+08:00] 純對話正式交付 Stage 0 與 Stage 1

<!-- devnote-review:06af7d9fce7d12beb94eec1d -->

依使用者確認保留試製刪除結果。兩次隔離重現通過舊格式檢查，現已固定收據及正常回歸。開啟與續作案件綁宿主使用者事件，缺少工作安裝或預檢時拒絕派送。Stage 2 待接正式來源與成片驗收。


## [2026-12-02T05:05+08:00] 純對話正式交付候選與 Studio 修訂草稿

<!-- devnote-review:5c53df12859670253049fc62 -->

驗證封面、聲音、對嘴及合成來源收據的運行規則，並測到成片審看後的正式 Run 能由同一次執行追查。兩次隔離回放皆無正式下載。整包 R2 Windows 驗收通過。已依使用者確認沿原工作建立並展示 Studio 第 9 版草稿，等待當版確認。


## [2026-12-02T05:59+08:00] 隔離本機模型補驗與交付版全案例對帳

<!-- devnote-review:f7f3bf87118d761b3f86ebed -->

以封存 Git 來源和原交付 ZIP 補跑 17 項本機模型測試，全部通過。兩次 C 槽整庫覆蓋早輪 E 槽的全部 37 個失敗 ID。底座 1,305 與 Studio 597 個測例皆有本機通過證據；原生 CI 與正式發布待授權。


## [2026-12-02T06:11+08:00] 短影音第 11 版送交及六項本機資格通過

<!-- devnote-review:28a4d9dc11f14fe8f29a7932 -->

保存原工作第 9 版與第 11 版的實際使用者回覆、同版展示指紋和既有五項選擇。補強第 29 版的六項本機資格均通過。五項外部節點待受信宿主來源與實際證據，真實成片尚待驗收。


## [2026-12-02T06:25+08:00] 正式供應商版本檢查與 R4 候選

<!-- devnote-review:35e49c751603abbe53ec1eed -->

正式供應商工具和版本在建置、既有工作核准及首次領取派送前核對。獨立 Windows 候選與兩次隔離重現通過，原 E 槽工作維持待補供應商證據。


## [2026-12-02T06:41+08:00] 交付 ZIP 的正式效能配對完成

<!-- devnote-review:f02166427dbf2e1f7e991bba -->

bc2fdf3b… 的 Windows／WSL 各 40 對 A/A 與 A/B 已驗摘要及重算。WSL 首筆佇列進度超過 p50 上限；Windows 三對基準佇列失敗。保留不穩的試跑與後續五次重播，採用預設維持停用。


## [2026-12-02T06:46+08:00] 兩次原生歷史事件重播與 R4 技能源驗收

<!-- devnote-review:b904e294c51544c76fda4ca9 -->

補齊兩次事故的桌面原生使用者訊息收據，獨立候選逐案隔離重播。技能來源已用 R4 再驗。原工作仍待供應商清冊和目標原生正式交付正例。


## [2026-12-02T07:16+08:00] R5 原案隔離升級與回退

<!-- devnote-review:726593b870b0a375318044d6 -->

R4 原工作區預覽找出舊 Adapter 目錄不受支援。R5 正常入口保存這批檔案並完成隔離套用、讀回及回退。原工作區與原工單仍維持原狀。


## [2026-12-02T07:29+08:00] R6 原案本機資格重驗

<!-- devnote-review:ee09d0322783c9809128cb62 -->

R5 對原案無輸入分支的既有案例要求兩組不同輸入。R6 已修訂為只讓離線、無副作用、無權限的無輸入 Adapter 用確切輸出重驗。隔離候選用同一 wheel 和原案全部六組案例重跑通過。


## [2026-12-03T03:56+08:00] 核對交付包效能與 R6 Studio 資格收據

<!-- devnote-review:da868bdd4759e351dfcbb8ce -->

0.4.6 最新交付包保留效能不採用判定及本機 PR 草稿。R6 隔離副本回讀四項重新綁定及六項本機資格，原案仍缺五項可信供應商綁定。審查分支基準為已提交的 d164605。


## [2026-12-03T06:06+08:00] 工作流效率、圖義與 n8n 匯入開發

<!-- devnote-review:dc41b4c9dfc75e60c397cd80 -->

核對工作流效率與互通開發 Stage 0–3 的隔離收據，已開始 Stage 4。第一版方向採 n8n 匯入。整合及封裝驗收仍待執行。


## [2026-12-03T07:47+08:00] 工作流效率與 n8n 首版候選驗收

<!-- devnote-review:22975d67b6488697d20b4ce9 -->

完成 n8n 初版雙引擎、安裝後 CLI／MCP 及雙平台回退。整合比較 320 對，保留原預設效能設定。


## [2026-12-03T12:41+08:00] 核對 PR #22 候選 CI 與 Studio 驗收結果

<!-- devnote-review:9a615e8011129aca45ed7d74 -->

PR #22 的合併衝突已由 GitHub 上的合併提交 955fa062 解決，來源 Git tree 與本機 fc1f8e8 相同。已依使用者授權核准第 2 次候選 CI。CI 結束為失敗。Studio 三平台在 Ruff 格式檢查停止，macOS 來源回歸達 30 分鐘上限。 PR 保持開啟，等待後續處置。


## [2026-12-03T13:10+08:00] 完成 PR #22 的 Ruff 格式修正

<!-- devnote-review:d42b6cdd0e8d8f17495a5078 -->

PR #22 已合併到 main。從合併提交新增草稿 PR #23，只格式化 7 個檔案。本機 Ruff 全庫與 Studio lint、198 檔格式均通過，7 檔 Python AST 相同。GitHub 三平台的 Studio 格式檢查均通過，完整 CI 另待結果。


## [2026-12-03T18:15+08:00] 動態工作流工具 Stage 0–6 交接

<!-- devnote-review:af5ee505ca5a435541fb5b04 -->

實作動態 MCP、即時授權、追加式快照及快取觀測。Stage 0–5 完成本機驗證，Stage 6 固定最終候選並通過查詢效能目標，完整整庫與安裝驗收續行。


## [2026-12-03T19:14+08:00] 動態工具 Windows r1 重驗與 WSL 延期

<!-- devnote-review:b12e7227248eecf8fffd6ed3 -->

完成 Windows r1 整包升級與回退、250 筆清冊串行量測、領取後撤權及 Claude Code 實機 MCP 重驗。WSL 依指示延期，Windows 整庫及更新指南封裝待收據。


## [2026-12-03T19:56+08:00] Windows 動態工具整庫與本機候選驗收

<!-- devnote-review:4a8adfb71fe9f144813c184f -->

Windows r1 底座與流程 1,325 通過、Studio 615 全過。文件候選 3e9825c5… 核對 117 個相同項目與一份更新指南，完成離線安裝、回退、CLI、MCP 與 Claude Code 冒煙。Windows Codex App Server 初始化與延期的 WSL 重驗待補。


## [2026-12-03T20:14+08:00] Windows 原生 Codex CLI 與 Claude Code 完整回讀

<!-- devnote-review:84876c4005dd063d68a77af5 -->

雙宿主候選 18a047f4… 各做 11 輪模型替身測試，固定工具定義一致。停用拒絕舊預檢，原成果仍可查，重新啟用後找到工具。Windows 獨立 App Server 握手仍逾時，WSL 延期。


## [2026-12-03T20:28+08:00] Windows Codex App Server 兩種傳輸與文字串流通過

<!-- devnote-review:01e8ae860ebca125f3e768e7 -->

Windows Codex App Server 使用隔離模型替身，分別用 stdio 和本機 WebSocket 實跑固定 MCP、Worker、位元相符成果與三段文字通知。保留早輪逾時與測試解析問題，WSL 依指示延期。


## [2026-12-03T22:10+08:00] 受管追加 r2 Windows 驗收與放行輸入

<!-- devnote-review:3b6b83d73dce5bcda2017b5a -->

受管 OpenAI 前綴與 Anthropic 追加位置補強，r2 的 42 項 Windows 定向及實裝測試通過。以產品 ZIP、1,026 個來源檔案快照與字幕測例鎖準備雙平台整庫輸入，Windows 預檢與 Bash 語法已過。WSL 延期。


## [2026-12-04T00:39+08:00] ToolAnything 選用接入與批次初驗

<!-- devnote-review:b2380e48d0b69fa010f5c50e -->

已確認的批次功能、Windows 定向回歸及真實 CSV 路徑通過。Windows／WSL 整庫及候選驗收已接續，正式採用仍待證據。


## [2026-12-04T00:54+08:00] ToolAnything 同候選封包及 WSL 整包驗收

<!-- devnote-review:5884be07ae585455b6c2d343 -->

候選從隔離提交 5d9f972b 封裝。套件清單與 WSL 安裝、離線重啟、CLI／MCP 及回復通過。Windows 安裝、兩平台整庫與 A/A／正式比較仍進行，尚未放行批次採用。


## [2026-12-04T01:03+08:00] 產品候選移除隨附流程

<!-- devnote-review:2b205a4375ddda08dd29628f -->

取消兩個舊範例的產品發行與自動探索建置，保留共用能力。未來流程圖分享包於另行交付後依接收環境重新綁定工具。 0.4.6 本機候選通過封裝範圍與指紋校驗。


## [2026-12-04T03:43+08:00] Windows 回歸改為 50 案隨機抽樣

<!-- devnote-review:529f2197406993a72f6b6ff4 -->

依使用者要求停止舊整庫程序。Windows 以同版候選驗證 50 案抽樣及種子重算，PR 改用共用抽樣入口，整庫只保留當次授權的手動入口。正式效能仍待驗。


## [2026-12-04T04:02+08:00] ToolAnything Windows 正式效能通過

<!-- devnote-review:165871bb0221a2470e7a2eca -->

實測 Windows 正式批次與單次比較，用原始樣本重算通過。修正量測前清冊準備及整包指引的 CSV 範例位置。未執行新的整庫或 WSL 驗證。


## [2026-12-04T04:08+08:00] ToolAnything Windows 交接包與驗收索引

<!-- devnote-review:9786b8745ceebcfc5f752d8f -->

封裝 e86d5141…，核對包內指引及四個 wheel內容。補足 AC-01 至 AC-07 的證據對照，保留分版收據及待補範圍。


## [2026-12-04T04:28+08:00] ToolAnything Windows 驗收證據補齊

<!-- devnote-review:b05014503f361e33e533e4f4 -->

補齊版本／來源／撤權、批次第三項故障、來源邊界與回退收據。跨平台採用仍待 WSL 正式效能。


## [2026-12-04T04:35+08:00] ToolAnything 量測失敗收據與 Windows 驗收對帳

<!-- devnote-review:44b29baabaf0a020e4e14d7a -->

Windows 驗收已按 AC-01 至 AC-07 對帳。量測器新增逐臂收據與失敗位置，三項受控重播通過。證據見 dist/toolanything-devloop/windows-benchmark-receipt-failure-check.json。跨平台採用仍待同候選的 WSL 正式效能。


## [2026-12-04T04:55+08:00] ToolAnything Windows 補測保存清理證據

<!-- devnote-review:3003357234ec051f9d2ae432 -->

同候選完成 70 組配對。340 個供應商程序皆退出。批次及單次門檻通過，A/A p95 超標。見 dist/toolanything-devloop/windows-formal-cleanup-713a3e44-comparison.json。


## [2026-12-04T05:16+08:00] ToolAnything Windows A/A 通過，單次 p95 超標

<!-- devnote-review:9a445917c4e37eadffdc3b9a -->

同候選再完成 70 組配對，無程序殘留。A/A 與批次門檻通過，單次 p95 增加 10.89%，保留失敗收據 dist/toolanything-devloop/windows-formal-diagnosed-713a3e44-comparison.json。


## [2026-12-04T05:31+08:00] ToolAnything Windows 正式效能三項通過

<!-- devnote-review:c55ed12ba71b2f9fa2fa52f3 -->

同槽 30 組單次配對 p95 3.463→3.457 秒，60 個供應商程序均退出。同候選 Windows A/A、批次、單次全數對帳，見 dist/toolanything-devloop/windows-ac06-713a3e44-qualification.json。WSL 正式量測仍待當次授權。


## [2026-12-04T06:09+08:00] 提交 Windows 抽樣與 ToolAnything 驗收

<!-- devnote-review:87c93a45c41cdfd15dac8ce6 -->

依時間與主題提交 Windows 50 案抽樣及 CI（ad9fb11）、ToolAnything 效能驗證工具（f1ff066）、Windows 驗收與候選交付文件（8cd7a31）。WSL、Linux 與 macOS 維持延期。


## [2026-12-04T07:35+08:00] 0.5.0 候選及發行前 CI

<!-- devnote-review:7580d095ce512f010d170137 -->

核對通用說明 PR #28 已合併。0.5.0 候選包含四個產品 wheel、四份內建技能及固定 Documa 資產。PR #29 已開始發行前檢查。正式發行尚待實際驗收。


## [2026-12-04T07:39+08:00] 0.5.0 合併與候選驗收

<!-- devnote-review:a51c53f38bd7d86662e66b5d -->

PR #29 已合併，Windows 50 案抽樣與同 ZIP 三平台整包驗收通過。正式發布待本版真人走查回報。


## [2026-12-04T07:39+08:00] 0.5.0 本機冷啟動補記

<!-- devnote-review:64bfea93c6e9bb1d7949e858 -->

保留 RC1 本機 Windows 冷啟動逾時證據及通過的原生 GitHub 候選收據。


## [2026-12-04T08:01+08:00] 0.5.0 正式發布及公開資產查驗

<!-- devnote-review:486a3c894ab420cc6f9d4303 -->

使用者授權略過長時間驗證。PR #32 將單次發布綁定已通過的來源與收據。0.5.0 已公開為 Latest，實際 ZIP SHA-256 2c80f67c8266d396d75d589ac4c2e54204c3c83a73f5d6a76b82b7a8de99185f，包內校驗與建置簽章通過。


## [2026-12-06T16:56+08:00] 將首次安裝納入工作流交付

<!-- devnote-review:ebec6314f499f97837ca53b2 -->

預設新設計沿同一工作完成首次安裝。加入唯讀工具預檢與合併校閱入口，依實際回執回報準備、排隊及執行狀態。驗證安裝受阻後續裝及首次執行，Windows 抽樣 48 通過、2 跳過。


## [2026-12-06T23:18+08:00] 整理安裝內驗證與實跑補驗規格

<!-- devnote-review:97ae522682a5fa24133c667e -->

整理首次安裝、執行時核准費用、實跑補驗及以能力語義選取回歸。技術規格加入六類能力候選與 MCP 連線證據，執行程式待實作。


## [2026-12-07T00:15+08:00] 完成工作流安裝與能力驗證 R3 候選

<!-- devnote-review:3a5d61bc3243cdff0e3863ae -->

底座在安裝內批次驗證，實際派送前確認費用，正式交付逐項補驗。Windows 同一批 50 案全過，含本機模型。R3 候選 SHA-256 28fc56848ce68289862ef9733193a73e21977aefbb9b1a60d46d3dda461d5995，整包及正式入口驗收通過。語義抽樣保持試行。


## [2026-12-07T04:04+08:00] Paradoxism 六模式候選與 Windows 回歸

<!-- devnote-review:f0e5e092d813ab10eb74d9ed -->

Graph 2.4 完成逐項、轉換、篩選、組合、具名分支及累計。隔離候選已實跑六模式並比對正式成果檔。固定抽樣種子 13097133378269093319。首批定向、抽樣與效能證據分開保存；並行維持選用。


## [2026-12-07T04:14+08:00] Paradoxism 首批品質門檻與效能決策

<!-- devnote-review:2cbd0f99f9ed07ca792f0099 -->

六模式合格時正式交付，失敗時保留預覽。原固定 50 案重播一致。Windows 冷暖各 40 對效能結果等價，兩組 A/A 噪音超標，並行維持選用。Stage 5 已開始進行。


## [2026-12-07T05:02+08:00] Paradoxism 整合候選 Windows 首發驗收

<!-- devnote-review:45c56c42dbc1d36cf1442c0e -->

固定 50 案加 29 個其餘定向案。修復限速內重試提前合流，並在最終 ZIP 3d9f4124… 重驗。短路徑離線準備、重啟及回退通過。六模式在包內 Python 安裝後以品質規則驗證正式交付及拒絕。語意步驟、填參、偽碼匯入、回修範本、文件取證與用量回執各有定向證據。


## [2026-12-07T12:01+08:00] 首稿集合結構自動改寫規格

<!-- devnote-review:854b153e4a56b6b29a71e7bc -->

完成 docs/specs/automatic-collection-design 的技術、白話及 Codex 計畫。優先首稿自動辨識及改寫，接隔離試做、並行採用與既有流程版本建議。已核對文件結構、連結、白話禁語和兩張 SVG；規格待開發。


## [2026-12-07T13:00+08:00] 首稿集合改寫與同版試做

<!-- devnote-review:93e72dd464c6d08b05e08693 -->

接通設計前辨識、六種有界集合模式、配對與獨立試做收據。以已安裝純綁定 Run 提議折疊，原版與候選逐案比對具名成果，採用及回退沿原版收據。Windows 65 個不重複測例均通過。冷暖校準保留未達門檻的數據。


## [2026-12-07T15:32+08:00] 首稿集合候選 R2 原生 Windows 整包驗收

<!-- devnote-review:3f312f37c6160ee76bd5e2c6 -->

原生 Windows 整包通過啟動、Documa、CLI／MCP、升級和回退。由包內 Python 實測正常首稿改寫。候選與所有收據見 docs/specs/automatic-collection-design/verification.md。


## [2026-12-08T00:02+08:00] 供應商續裝 R2 候選及短影音分工

<!-- devnote-review:61664562d988ae313d401002 -->

完成同案安裝意圖、來源診斷、遠端 MCP、集中核准及可對帳的派送。短影音分工以 ChatGPT 出圖、Akool 對嘴、ElevenLabs 配音為準。Windows 50 案與隔離本機資格通過，正式原案尚未安裝。


## [2026-12-08T00:28+08:00] Codex 原生派送驗證及 R3 候選預覽

<!-- devnote-review:ac3a16280cfbd1f6719cf207 -->

以原生 Codex 既有連線實際回填兩筆唯讀待辦。短影音分工確認為 ChatGPT 製圖、Akool 對嘴、ElevenLabs 配音。R2 整包通過，R3 正式升級預覽無相容性問題。R3 回歸與實際採用各依後續收據。


## [2026-12-08T01:04+08:00] R4 首次安裝短路徑與候選預覽

<!-- devnote-review:e777b3fbd1c921fb82a8c67d -->

核准的首次安裝在首輪預檢採實跑補驗，省一次整輪預檢。同批 50 案通過。R4 候選 f2beaf4660a58cee… 清單與正式資料 53 項唯讀預覽已驗。原生整包和雙版本首次安裝量測已啟動，正式原案待授權採用。


## [2026-12-08T01:11+08:00] R4 原生 Windows 整包與升級回退驗收

<!-- devnote-review:02f2f53738b2b56433a9480c -->

R4 候選 f2beaf4660a58cee… 通過 Windows x64 冷啟動、重啟、CLI／MCP、校閱續作、升級和回退。同批 50 案全過。量測核准到安裝回執的雙版本本機案例已啟動，正式原案仍未安裝。


## [2026-12-08T01:54+08:00] 縮短日常設計校閱並驗證隔離的 Codex 原生接線

<!-- devnote-review:c6806fde29e11fe0def4414c -->

量測把起點移到需求明確時。R4 直接進入校閱，一次確認收到文字流程的安裝回執。量測樣本波動大。釐清一般 MCP 啟動目前缺少 Codex 回呼注入，並在使用者核准的 Windows 隔離環境確認短命 App Server 可沿用現有 Codex 插件做唯讀查詢。正式原案仍待接線與安裝。 整包隔離工作流用同一短命 App Server 呼叫 Akool／ElevenLabs，依原待辦回填 14／25 筆並完成。


## [2026-12-08T02:37+08:00] 正式短影音原案續裝與 Codex 原生對話接線

<!-- devnote-review:3cb2dde0defa0876bd79fa26 -->

正式原案已備份，第 12 版確認後送交，原案第 13 版定稿中。七個本機 Adapter 在正式 Runtime 完成綁定，僅剩四個外部工具觀測。開發樹驗證 Codex 原生回合、PNG 匯入與首次安裝預檢。正式工作流仍待外部接線及安裝回執。


## [2026-12-08T03:24+08:00] 短影音正式安裝與 Codex 重開驗證

<!-- devnote-review:ad784af794ee33a41a707319 -->

正式 E 槽沿原案例及已核准範圍切換相容 R5 Runtime、完成同版安裝及收據核對。以同一既有 Codex 登入重開，續期四項工具綁定。空素材預檢通過，沒有提交 Run。


## [2026-12-08T03:55+08:00] 正式短影音執行入口與 R5 抽樣回歸

<!-- devnote-review:2d262c754af5172278ad958a -->

部署短影音的 Codex 執行入口與設定樣板。正式操作對話與供應商連線隔離，實機工具清冊確認無直接供應商工具。驗證過期費率只暫停該付費待辦。R5 原樣本 50 案全部通過。未提交影片工作。


## [2026-12-08T04:01+08:00] 原案安裝階段計時與 Codex 清冊重用

<!-- devnote-review:de3e3e33e3e2306433b558df -->

以正式短影音 88 筆原時間軸事件核對安裝意圖、候選建置及安裝收據。增加 CLI／MCP 可查的分段計時欄位。重開入口在清冊有效且指紋相符時沿用觀測，本機驗證未啟動 Codex。沒有重新安裝或執行製作。


## [2026-12-08T04:14+08:00] Codex 宿主安裝冷暖配對

<!-- devnote-review:46f080a37aa8d7efa66e9a68 -->

R4／R5 在同一 Windows 以相同需求、同一 Codex 具名唯讀能力，各取得冷暖安裝回執。R5 冷快 3.047 秒、暖慢 1.563 秒。冷組各花約 16 至 17 秒查供應商，暖組重用有效清冊。單一配對未證明整體加速。證據在 dist/provider-recovery-codex-install-timing-paired/paired-result.json。


## [2026-12-08T04:22+08:00] R5 日常 Codex 原生唯讀派送

<!-- devnote-review:7d1870b0925009b54fd999be -->

Windows 整包的共用 Codex 對話入口沿同一隔離案件，核對安裝、使用者事件、佇列與 ElevenLabs 唯讀回執，25 筆計數落盤。回合外舊請求被拒，同案重送未新增供應商呼叫。測試 Token 顯示沿用外層 Codex 對話。原案正式媒體與實際用量留待執行。證據在 dist/a10-native/verified-readback.json。


## [2026-12-08T05:47+08:00] 短影音原案與 R7 配套交接

<!-- devnote-review:ad446d00759cfc7408e0d070 -->

原案仍為正式已安裝 1.0.0，收據與輪檔核對一致。R7 ZIP 31e3589e…，配套包含付費帳號與派送範圍及 Codex 用量歸屬修正。Windows 16 定向加 34 抽樣全過；隔離升級、重送及回復保存原兩筆 Run。正式採用及五家供應商的真實生成、單筆用量與四組成品依既定授權補驗。證據見 dist/short-video-paid-dispatch-r7/、dist/provider-recovery-r7-windows-regression/。


## [2026-12-08T21:53+08:00] 批次能力綁定候選與 Windows 回歸交接

<!-- devnote-review:3f1894be420f05aa474e60b3 -->

完成批次清冊重用、同範圍準備去重、依資源限制並行並保存既有續作收據。Windows 候選 SHA-256 為 3f6b3468f561ea0a516718ddc6d3513b922a6595d51f7c8045597a1232f10946。冷態 A/A 雜訊超門檻，保留預設循序。原定向選取把一個測試函式展開為兩個 node ID，實跑較授權多一案。固定清單首跑的一項封存測具失敗源於寫入時改動原 ZipInfo，現以副本寫入，等候原清單重播。


## [2026-12-09T21:06+08:00] 定稿提速 R2 候選與 Windows 原生驗收

<!-- devnote-review:26e78a54f40e23ea0df57146 -->

保留原工作及首次安裝回執，完成能力 foreach、背景啟用、單次校閱與舊案移入待補強安裝。R2 壓縮包 SHA-256 7634d6d23e3cee34… 已核對，Windows 原生啟停、Streaming、升級回退已驗。回歸一致重播與真實課堂品質仍待收件。


## [2026-12-09T21:25+08:00] 十分鐘首次安裝 R2 候選完成驗收

<!-- devnote-review:841c4247ef312f566d10dd18 -->

R2 候選 SHA-256 7634d6d23e3cee34…。Windows 原生啟動、串流、升級回退與固定 50 案驗收通過。固定樣本最後一案以本機模型補驗。四種首次安裝均在 37 秒內提交回執。隔離原案同版裝妥，真實錄影品質待授權素材。最終對帳在 dist/workflow-finalization-latency-devloop/stage-5/r2-final-audit.json。
