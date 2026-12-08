# 供應商接線與續裝驗證紀錄

## Stage 0 — 開發基線

- 原生 Windows，底座開發環境 CPython 3.12.11、MCP 2.3.0。原案例於 `E:\RoutineKeel`，開發來源位於 `E:\PycharmProjects\RoutineKeel`。原案的 `build` 意圖、11 個工具缺口、4 個待補案例與清冊 0 筆以 SQLite 唯讀和底座 `catalog` 核對。目標工作區未因基線查詢變更。
- Codex 宿主實際唯讀查詢成功，涵蓋 Akool 模型、ElevenLabs 音色、Suno 帳號用量、Runway 方案與 Vidu 點數。未傳素材或觸發生成。此證據只涵蓋當前宿主的唯讀入口。保留能力分類，省略帳號細節。
- 原案候選 Graph 2.3、七個本機 Adapter wheel 1.3.0 的既有隔離收據、案例素材及其原案連結保存於已安裝工作區的工作流指南。正式資格仍須由原案針對受影響範圍重驗。
- 官方介面候選與限制見 [技術規格](technical.md)。底座尚須證明受控呼叫、具名結果及收據，才能使這些來源進入正式工作流。

## Stage 1–3 — 連線診斷、傳輸與非同步回執

- Windows 定向 pytest 三案通過，覆蓋未配置、清冊未觀測、不可用、過期、遠端 HTTP 局部授權失敗、遮罩與原 stdio 重驗。HTTP 以 MCP SDK 的本機測試傳輸提供真實協議回覆，沒有呼叫供應商。
- 付費 MCP 非同步整合一案通過。隔離包裝載成功，核准前零派送，依核准範圍提交一次。重開服務後查同一供應商任務，成功回填 1.5 個測試點數及具名結果。使用隔離供應商替身，沒有扣點或送出原案素材。
- 五家原生宿主目前只有唯讀連線證據。官方備援帳號、各家的付費用量資格和跨節點事前授權還須補驗。

- 開發樹與短影音隔離啟動候選已把所選 Akool 連線、ElevenLabs 音色及派送參數的指紋納入費率與派送範圍。改選 Akool 帳號會停止沿用先前費率及核准。離開原設定時，已送出的任務也不會從新設定查詢。替身測試核對過期費率、改用同價帳號、切回原設定對帳及同一操作不重發。四項 Windows 定向案例、啟動入口與費率沿用驗證通過。證據在 `dist/short-video-live-install/paid-profile-scope-junit.xml` 及 `paid-profile-scope-candidate/`。此變更尚待同版 Runtime 與啟動器套用。

- 付費派送修正已封裝為 Windows 隔離用 `flow_base-0.6.0-py3-none-any.whl`。元件 SHA-256 為 `1f00c8c10cae521c5504aeda329daf44c7368ccf580a786739fe95acfc20c96c`。輪檔、隔離安裝內容與十個來源檔的指紋一致。以已驗證 0.6.0 工作區的相依及同版 Windows MCP 相依，執行短影音啟動器設定核對，並由已安裝元件走完本機付費替身流程的安裝、換帳號拒絕及原任務對帳。供應商實際呼叫為 0。證據見 `dist/paid-profile-windows-060/receipt.json`。

## Stage 4 — 同案續裝與事前核准

- Windows 整合測試以原封存 `build`、文字案例及空清冊重現。拒絕錯案名稱、過期範圍和繞過設計入口的直接變更。模擬安裝意圖核准提交後中斷，同一請求重送沿原設計與補強識別接續，再以 `observe_runtime` 安裝，兩項案例保留 `pending_real_runs`。核對安裝回執與清冊版本一致。
- Windows 測試證明同一工作可一次核准兩個已知具名輸入的外部待辦，過期範圍不修改任一待辦，同一請求可重送且不觸發派送。較晚才產生的實際資料仍按有效範圍呈現。
- 原案的一致 SQLite 副本以 0.6.0 疊加候選原始碼重播。設計第 8 版具 11 個能力缺口、4 個案例缺口。轉為設計第 9 版 `observe_runtime` 後，清除了四個案例缺口，保留原補強識別、原送交收據及 11 個工具缺口。清冊仍為 0。依最新分工，同案第 13 版草稿保留原品質規則、具名埠與後製引用。ChatGPT 做封面與首幀，Akool 以會說話照片做對嘴，ElevenLabs 做主角與配角配音。Graph 2.3 通過結構驗證。
- 以原隔離報告核對 wheel 1.3.0 SHA-256，解開至隔離 Python 載入路徑並核對 7 個本機 Adapter entry point。原案第 10 版唯讀工具預檢可執行，仍回 `blocked`。套件可發現與正式綁定資格分別記錄。
- 從第 13 版同案草圖建立獨立資格候選，採原 wheel 1.3.0，七個本機 Adapter 共 13 個合成案例均通過並產生環境鎖。報告位於 `dist/provider-recovery-local-qualification-r2/qualification-report.json`。正式工作區仍須依其封存版次重驗或採用相符證據。
- Vidu 以 Codex 現有的 `vidu-international` HTTPS 設定與同一環境憑證參照，在 RoutineKeel 隔離來源清冊取得 `current`，直接連線列出 43 個工具，`get_credits` 回傳結構化資料。另一個官方文件列出的端點與海外 CLI 查詢未通過。Suno 聊天連接器唯讀成功，但已登錄官方遠端直接探查回未授權。Akool／ElevenLabs／Runway 待驗底座側可執行的受管路徑。這些探查均未生成或扣點。[Vidu 官方遠端 MCP](https://platform.vidu.com/docs/api-reference/other-documentation/mcp/mcp-streamable-http)
- 先前唯讀探查確認 ElevenLabs 清冊有 5 個 TTS 模型。依使用者最新修正，原案對嘴使用 Akool 會說話照片，ElevenLabs 只負責配音。ElevenLabs 影片方案的查詢結果留作歷史探查，原案無須開通該影片能力。未建立 Flow、生成影片、送素材或變更方案。[Akool 會說話照片](https://docs.akool.com/ai-tools-suite/talking-photo/create-video)

## Stage 5 — Windows 回歸

- 底座 48 案與 Studio 2 案全數通過。循既有抽樣器的收集及執行入口，固定重播先前 6 個定向 node ID，從相關測例池隨機不放回抽 44 案。合計 50 個不重複案例。種子 `9261316174311718638`。詳見 `dist/provider-recovery-windows-regression/sample.json` 及兩份 JUnit XML。
- 此輪 Windows 回歸使用開發分支的暖環境。受影響底座原始碼另疊加至 0.6.0 隔離候選及原案副本，以個別收執驗證，保留原始依賴準備失敗紀錄。
- R2 加入巢狀 JSON 及媒體回執後，重播同一種子和 50 個 node ID，仍為底座 48 通過及 Studio 2 通過。測試核對了單次提交、原任務輪詢、巢狀用量、受控 HTTPS 下載和下載內容指紋。檔案見 `dist/provider-recovery-r2-windows-regression/`。

## Stage 6 — 候選包

- 本機 0.6.0 R2 候選使用原生 Windows 建置。ZIP SHA-256 `47bd4324ce9b02fcc85f1ae6705b9cf88ed844bbc15c85893cff96434ab839eb`。從候選同版來源使用 `verify_product_release.py --manifest-only --expect-channel candidate`，資產清單及雜湊通過。正式工作區與正式發行未更動。
- 同一 R2 ZIP 通過原生 Windows x64 整包驗收，涵蓋離線準備、重啟、CLI/MCP、校閱中斷與接續、升級回執及回退。原生收據為 `dist/pr2w/receipt.json`。

## Codex 原生宿主路徑

- 使用者確認正式原案沿 Codex 現有受管能力執行。底座新增同宿主派送、具名結果回填及原供應商任務重查的接點。受管工作保持實際使用者核准、來源、工具版本、範圍和同任務用量關聯。
- Windows 測試以隔離 Codex 執行器證明核准前與錯誤宿主均未派送，並證明同一任務只呼叫一次、重開後輪詢原任務及回填結果。這項測試沿用原已抽中的同一個 node ID。
- 以本對話的 Codex 原生工具跑通隔離實案。RoutineKeel 安裝唯讀測試流程，領取兩個具名待辦，由 Codex 實際呼叫 Akool 模型查詢與 ElevenLabs 音色查詢，再依原操作及範圍指紋回填 10、25 兩項結果。兩筆收據和同一執行成功回讀。證據在 `dist/provider-recovery-native-codex-probe/result.json`。未傳素材、生成或扣點。正式短影音的 ChatGPT 出圖、Akool 對嘴及 ElevenLabs 配音仍須以同一宿主機制綁定到各自正式資料埠。
- 0.6.0 R3 候選 ZIP `f3544c5a93e9bfafe89711bc87753b39b3d106112df0404168d686d2bde29968` 清單及雜湊通過。以正式工作區做兩種唯讀升級預覽。原地相容性預覽包含兩個狀態資料庫。依產品文件採分開工作區的同版升級預覽包含 53 個資料對應，兩者均無異常。證據為 `dist/provider-recovery-r3-live-upgrade-preview.json` 及 `dist/provider-recovery-r3-side-by-side-preview.json`。尚未套用至正式工作區。
- 直接匯入 R3 wheel 檢查 MCP 探索。附帶擁有者的原生事件與工具執行器時，清冊新增 `dispatch_codex_task`，且只接受 `session_id`、`task_id`、`scope_hash`。缺少原生擁有者的設定被拒，普通 MCP 啟動保持原工具清單。
- R3 Windows 首輪 48 通過、2 失敗。既有 stdio 案例的過期刷新回傳不同觀測 ID，候選版入列案例取得缺少 `result` 的 MCP 回覆。前者的單案再驗通過。首輪證據保留於 `dist/provider-recovery-r3-windows-regression/`，原種子 `9261316174311718638` 及同一批 50 個 node ID 用於循序重驗。正式原案另以 SQLite 唯讀核對，仍為第 8 版 `build`，有 11 個工具缺口及 4 個案例缺口。
- 循序重驗 49 通過、1 失敗，MCP 入列案例再現回覆缺欄位。對同一案例攔截實際回覆進行單案檢查時，取得 `ok: true`、入列識別與收據。原失敗保留，並讓回歸測試在服務回報錯誤時顯示完整回覆，以便查明差異。

## 縮短首次安裝的前台流程

- 首次安裝已取得同版定稿核准、案例方式沿用預設時，在第一輪預檢即設定為實跑補驗，省去切換策略所需的整輪預檢。獨立入口驗證確認，候選建置、升級、未核准的輸入及使用者明確指定的試做方式各保留原策略。
- 短路徑版 Windows 原種子 `9261316174311718638` 和原 50 個 node ID 重驗全數通過，底座 48、Studio 2，沒有跳過。一般 CLI 首次安裝、原案同識別續裝、明確選擇裝前試做，以及先前失敗的 stdio 刷新與 MCP 候選版入列都通過。本輪入列未再現錯誤，先前失敗原樣保留。證據在 `dist/provider-recovery-short-path-regression/`。
- 0.6.0 R4 候選 ZIP `f2beaf4660a58cee5ff3b75c81aa9423f6c6890b65f1787a43e5a2d92d161844` 的清單及雜湊通過。以 R4 對正式工作區做分開工作區的唯讀升級預覽，53 個資料對應均無異常。預覽在 `dist/provider-recovery-r4-side-by-side-preview.json`。整包啟動、升級及回退各依 R4 的 Windows 原生收據判定。
- 同一 R4 ZIP 通過 Windows x64 整包驗收，涵蓋冷啟動、重啟、CLI／MCP、校閱續作、升級，以及依原收據回退。`dist/pr4w/receipt.json` 的 SHA-256 與 R4 清單一致。正式工作區未套用更新。
- 以已準備妥的 R2、R4 Windows x64 整包環境，交替跑兩對同一本機文字流程。每次使用一次送交核准及同一首次安裝策略。核准到工具回覆的中位數為 R2 7.578 秒、R4 8.945 秒，到安裝回執為 R2 29.9845 秒、R4 30.344 秒。未觀測到端到端加速。由補強回執拆解，候選建置與隔離驗證耗時 8.48–21.03 秒，安裝約 3.64–4.27 秒。計時資料保存於 `dist/provider-recovery-install-timing-v2/result.json`。
- 另於 R4 原生環境以四對交替試驗比較隔離驗證。共用物件將輪檔載入從兩次降為一次，但該階段的中位數由 3.405 秒增至 5.316 秒，因此保留 R4 已驗證的原路徑。原始量測在 `dist/provider-recovery-isolated-load-compare.json`。
- R4 原生整包另以同一文字需求從 `start.task` 直接進入 `prepare`、`plan_tools` 和 `review`，省掉訪談的 `questions`、`reply` 兩次呼叫。單次送交後取得 `observe_runtime` 安裝回執與對應清冊版次。此單一可行性走查為草稿準備至校閱 98.718 秒、到安裝回執 182.765 秒，不能用於推論加速幅度。證據在 `dist/provider-recovery-direct-review-probe/result.json`。Codex 宿主案的需求至安裝配對量測見本文件末節。
- 兩對 Windows CLI 延伸量測從送出已明確的文字需求開始計時，兩版均使用同一訪談測試序列及一次定稿確認，未計人工撰寫時間。全程耗時分別為 R2 385.594、77.531 秒，R4 120.750、57.656 秒。兩版在本次樣本均有明顯波動，結果與暖環境送交後量測差異很大，不能推算一般短影音案件的時間。逐操作資料見 `dist/provider-recovery-design-to-install-timing/result.json`。

## R4 接線診斷與隔離試作

R4 原生整包的一般 `start.ps1` MCP 清冊沒有 `dispatch_codex_task`，而原始碼中的該工具只有在入口收到 `CodexHostTools` 和原生使用者事件來源時才開放。隔離探查由測試程式注入回呼，不能代替一般 Codex 啟動入口。R4 讀回原案副本仍為第 13 版 `draft_review_required`、`needs_input`。單純切換至 R4 並不會補上原生宿主接線。

本機 Codex 產出的 App Server 協議與官方指南皆列出 `app/installed`、`mcpServerStatus/list` 及 `mcpServer/tool/call`。前者可查 App 的可用狀態，直接呼叫方法作用於該聊天已設定的 MCP 伺服器。本次 Windows 環境沒有預設管理通訊端，`app-server proxy` 回傳 10050，CLI 回報 daemon 管理限 Unix。尚未從 Windows 桌面原聊天證實可用的橋接入口，也尚未證實圖片工具可透過相同 RPC 呼叫。Codex lifecycle hooks 可列為同一聊天接線的候選，需實測使用者事件、工具回覆和對應的媒體傳遞。[Codex App Server](https://learn.chatgpt.com/docs/app-server#rpc-overview) · [Codex Hooks](https://learn.chatgpt.com/docs/hooks#tool-coverage)

使用者核准 Windows 隔離唯讀試作後，以短命 App Server `stdio` 建立隔離連線，沿用現有 Codex 帳號與外掛，不需另外設定供應商金鑰。`app/installed` 對 Akool 及 ElevenLabs 均回 `enabled=true`、`callable=true`。一次完整清冊對到 `codex_apps` 的 `akool.account_models` 及 `elevenlabs.creative_list_voices`，直接 RPC 讀回音色結構化資料以及 Akool 模型清單。另有完整清冊等待 45 秒逾時的樣本，已知具名唯讀操作可從當前 App 狀態及實際呼叫重驗。證據在 `dist/provider-recovery-desktop-bridge/`。這些 RPC 各自完成查詢，日常桌面啟動與原案仍待實測。[Akool 回應狀態碼](https://docs.akool.com/ai-tools-suite/character-swap/create#response-attributes)

再以 R4 包內 Python 安裝隔離唯讀流程，從同一次執行提出兩個待辦。一個短命 Codex App Server 連線沿已觀測的具名入口呼叫兩家服務，回傳 Akool 14 筆模型和 ElevenLabs 25 筆音色。兩筆回填都與底座原操作鍵、範圍及結果指紋核對，工作達到 `complete`。沒有傳素材、生成或扣點。證據在 `dist/provider-recovery-host-direct-r2/result.json` 和 `app-server-relay-result.json`，第一次完整清冊逾時的原始回覆另存 `enumeration-timeout.json`。此試作以外部測試程式串接整包，正式桌面入口、實際使用者核准事件及 ChatGPT 圖片交接仍待整合。

| 來源 | 已取得的證據 | 待驗證 |
|---|---|---|
| ChatGPT 圖片生成 | 原案第 13 版圖已固定 `cover`、`first_frame` 兩個輸出 | 底座所在宿主需要可用的派送與素材回填入口。 |
| Akool | Codex 原生模型查詢與會說話照片工具契約 | 受管來源與帳號、同一工作首幀和主角音軌的媒體交接、任務及用量回執。 |
| ElevenLabs | Codex 原生音色查詢與 5 個可用 TTS 模型 | 受管來源及兩個配音節點的音段、音色映射、結果及用量回執。 |
| Suno | Codex 連接器查詢帳號用量成功 | 底座直連已登錄端點遇授權拒絕，待可用受管入口。 |
| Runway | Codex 連接器查方案成功 | 授權給底座的 Runway 組織、工具版本和生成回執。 |
| Vidu | 受管清冊可用並成功讀取 `get_credits` 結構化結果 | 實際生成及用量與具名成果的同任務對帳。 |

## 五家宿主來源核對

| 供應商 | 已核對的主路徑 | 已核對的備援與待補證據 |
|---|---|---|
| Akool | 已讀取 Codex 授權的模型資料。隔離工作使用原操作識別完成底座回填，正式案已保存會說話照片的具名綁定。 | 已登錄的官方直接入口另需符合該入口的帳號授權。真實影片任務、下載和實收點數留待有範圍的正式執行。 |
| ElevenLabs | 已讀取 Codex 授權的音色。隔離工作使用原操作識別完成底座回填，正式案已保存主配角配音綁定。 | 官方備援仍需該入口的 OAuth 或現有受管來源。實際音檔和每次配音的實收用量留待有範圍的正式執行。 |
| Suno | 原生 Codex 連接器的 `account_usage` 已核對四個資料欄位，並沿原操作識別回填去識別摘要。該工具沒有出現在本機 App Server 的 `codex_apps` 清冊。 | 同一台機器的 `api.suno.com/mcp` 獨立來源已登錄，唯讀查詢仍失敗，證據在 `dist/provider-recovery-source-audit/suno-remote-read.json`。歌曲任務識別、成品及實收用量各自待證。 |
| Runway | 從 Codex App Server 的 `codex_apps` 呼叫 `runway.list_workspaces`，回傳目前工作區識別及組織工具範圍。 | 官方直接來源的組織授權另待核對。工作區與總用量均無法核定單次生成實收。 |
| Vidu | 在同一 Codex App Server 透過已登錄 `vidu-international` 查 `get_credits`，回傳 `ok` 與結構化 `data`。 | 已核對官方遠端 MCP 的唯讀備援。仍須以同一生成任務核對實際扣點及可下載的成果。 |

Runway 與 Vidu 的原生呼叫已按工具簽章和工具回覆保存 SHA-256 指紋，證據在 `dist/provider-recovery-source-audit/source-audit.json`。Suno 用當前 Codex 的原生連接器回填 `allowed_models`、`features`、`metered_features`、`suno_account` 四個欄位的去識別摘要，收據綁定原待辦範圍及操作鍵，隔離工作完成。證據在 `dist/provider-recovery-suno-codex-probe/result.json` 及 `codex-owner/suno-observation.json`。本次只核對唯讀資料，未提交生成、上傳或付費請求。

## 原工作區續裝

首次安裝復原於 Windows 補驗三案。套件切換前及切換後、回執提交前的中斷，各自沿原安裝意圖恢復，接續提交的回執保持相同識別及指紋。MCP 首次安裝在重新連線後成功接續。定向證據在 `dist/a10-native/installation-receipt-recovery-junit.xml`。

- 使用者明確要求完成安裝後，已備份 `E:\RoutineKeel` 的底座與 Studio 資料庫，備份均通過 SQLite 完整性檢查。原工作從第 8 版 `build` 轉為第 9 版 `install`，保留原工作識別及實際使用者回覆。用正式工作區的原生 Python 重驗，四組案例留在 `observe_runtime`，首裝的案例缺口移除。證據在 `dist/short-video-live-install/resumed.json`、`active-runtime-status.json` 及 `before-install-intent/readback.json`。
- 在正式 Runtime 離線安裝原案 `1.3.0` 輪檔，核對七個本機 Adapter 入口。在同一 Runtime 驗證現版具名埠和 13 個既有本機案例，七個 Adapter 全部通過並產出環境鎖。資格收據在 `dist/short-video-live-install/local-qualification-receipt.json`。
- 原案第 12 版已保存四個已確認的工具選擇，並修正工作區指南中舊的出圖和配音建議。使用者確認同版後送交，原案進到第 13 版定稿。安裝後補驗選擇仍為 `observe_runtime`，本機元件已選定並綁到正式定稿。第 8 版補強狀態只列四個外部節點缺少宿主回執，這是切換 Runtime 和接線前的狀態。證據在 `dist/short-video-live-install/approval-receipt.json`、`submitted-short-video.json`、`current-short-video-finalization.json`。
- R5 候選整包 SHA-256 `7ffa5ef50f9cedc8ddbd3a904a71afc64632ed6ea49f69716e89fcdb7684ab06` 通過候選清單核對。相同資料庫契約的 Windows Runtime 在原工作區離線準備並啟用，啟用前備份原產品清單、兩個輪檔和原作用中 Runtime 回執。以真實 Codex 媒體工具清冊接回四個原案節點後，`character_short_video@1.0.0` 已通過載入並安裝於 `E:\RoutineKeel\workflows\FLOW_character_short_video`。安裝回執 `receipt_b2944b63e27e46c89acd3a2d34d80d16` 已提交，正式清冊版本一致。四組成品案例仍為 `pending_real_runs`。證據在 `dist/short-video-live-install/r5-runtime-activation.json`、`r5-short-video-install-progress.json` 及 `media-tool-observation.json`。
- 同一 R5 ZIP 另在獨立 Windows 工作區通過原生整包驗證，涵蓋空快取拒絕、已備快取啟動、重啟、CLI／MCP、校閱續作、資料升級及回退。整包準備 276.658 秒，重啟 1.913 秒。兩項為整包 Runtime 操作時間。證據在 `dist/pr5w/receipt.json`。
- 用相同的 50 個已記錄 node ID、搭配 R5 候選套件路徑重播 Windows 抽樣，底座 48 案與 Studio 2 案全部通過，沒有跳過。清單及 JUnit 結果在 `dist/provider-recovery-r5-windows-regression/`。
- 正式原案在宿主清冊與相容 Runtime 都已就緒後，安裝程序的基礎驗證時間是 `19:13:02.169201 UTC`，正式安裝回執時間是 `19:13:05.144890 UTC`，兩事件間隔 2.976 秒。這兩個時間戳只涵蓋安裝末段。供應商接線修正、候選建置、相容 Runtime 準備與等待確認各自耗時，A09 的受控 Codex 配對量測見本文件末節。
- 正式 `workflow-timeline` 的同案讀回共 88 筆，Runtime、Studio、檔案收據均可用。已記錄的安裝意圖核准到安裝收據為 73 分 6.330 秒。最後一次標記待補資料到排入候選建置為 41 分 28.932 秒，涵蓋宿主接線和相容 Runtime 準備期間。依有父子關聯的收據，候選建置及驗證為 8.194 秒，套件安裝提交為 1.983 秒。原始觀測及分段證據在 `dist/short-video-live-install/r5-original-timeline.json` 與 `r5-original-install-timing.json`。這次只有同案時序，未進行配對加速量測。
- 開發樹的 CLI／MCP 工作時間軸新增 `summary.installation_timing`，從同一版工作與已配對的建置／安裝收據讀取時間，不必掃回各頁事件。已執行同一 Windows 樣本中的三個相關 node ID，覆蓋候選建置、首次安裝和原案改為安裝後續作，皆通過。
- 短影音重開入口可沿用仍有效且符合已安裝能力指紋的清冊，保持原到期時間。以正式安裝包的能力形狀及有效期測資確認沿用約 0.147 秒，當次未開啟 Codex App Server。另確認過期與目的地改變的清冊不會沿用。正式製作入口仍會即時核對本次宿主。
- 從正式原工作區的 `reopen-short-video-codex.ps1` 啟動後，使用既有 Codex 登入刷新四個具名媒體綁定。刷新比對已安裝套件的工具收據，允許內建圖片技能的說明文件指紋更新，維持已安裝的工具介面及原觀測身分。使用正式 Runtime 以空素材預檢，`ready_to_prepare=true`、零綁定阻礙，沒有提交 Run。證據在 `dist/short-video-live-install/r5-reopen-and-plan-receipt.json`。
- 以正式 R5 Runtime 啟動 Codex 原生回合，經 `CodexWorkspaceTools` 呼叫已安裝工作區的 `describe_workflow`，回讀 `character_short_video@1.0.0`。同回合僅開放這個唯讀工具，沒有提交 Run。證據在 `dist/short-video-live-install/r5-installed-codex-entry-receipt.json`。此結果補足正式工作區的原生入口核對，媒體派送和成果驗收仍由後續正式執行證明。
- 正式工作指南另部署 `run-short-video-codex.ps1` 及 `run-profile.example.json`。執行入口核對本次指定的 Akool 帳號、聲線與媒體來源，在同一 Codex 對話刷新綁定。已空白或過期的費率只保留相應付費待辦，仍可讀取或開啟流程。未指定既有 ElevenLabs Flow 時，已核准的配音待辦會先建立原流程並保存供應商識別。以本機替身核對同回合入口、逐步回填範圍、流程只建立一次，以及過期費率和錯誤來源的處置；在正式工作區只驗證命令載入及安裝清冊，沒有執行付費派送。
- 正式執行入口的操作對話和供應商連線分開，兩者使用已登入的本機 Codex 設定。操作對話透過 RoutineKeel 提出與核准待辦。實機查操作對話的外部 MCP 工具清冊為零，確認它只會看見受管理的工作流入口，無直接付費工具。證據在 `dist/short-video-live-install/r5-run-entry-isolation-receipt.json`。
- 開發樹新增可重用的 `CodexAppServer` stdio 連線，將原生事件傳給底座的 `CodexUserTurns`，並依請求識別關聯 MCP 回覆。實際隔離連線取得同一聊天的原生使用者事件，確認回合結束後原事件失效，並從同一條連線確認 ElevenLabs 配音節點。再用乾淨工作區、受信綁定檔和真正的佇列完成同回合驗證，兩個 `dispatch_codex_task` 分別回填 Akool 14 筆模型及 ElevenLabs 25 筆音色。證據在 `dist/short-video-live-install/owning-app-server-dispatch-result.json`。日常入口的原生唯讀派送證據見本文件 A10，原案媒體結果依正式執行補證。
- 開發樹新增 ChatGPT 完成事件的 PNG 匯入，會核對原聊天、回合、圖片項目及產物目錄，再保存內容指紋。以先前本機合成 PNG 驗證正確匯入、重播回同收據、拒絕目錄外檔案與錯誤格式。正式封面和首幀的真實回填仍待實測。
- 工作流預檢把首次安裝的合成案例資料列為使用者選擇合成試做時才需要的資訊。已有安裝版及候選建置仍維持原驗證流程。送交與安裝意圖的 Windows 原回歸案例通過。
- 已在本機驗證 Akool 上傳副本的 WAV → MP3 轉換保持相同取樣數，三個資料檔包含一個有停頓的音軌。短影音專用的 Akool 回覆映射會只跟查原對嘴任務，其狀態與結果欄位已核對官方文件。ElevenLabs 專用映射分別產生主角與配角的逐句請求，回覆保留原 Flow、音訊成果識別及供應商回報的點數。這些轉接用本機資料驗證，均未實際上傳、生成或扣點。[Akool 會說話照片結果](https://docs.akool.com/ai-tools-suite/talking-photo/get-result) · [ElevenCreative MCP](https://elevenlabs.io/docs/eleven-creative/mcp)

- 正式工作區的三份可編輯案例指引已改用 ElevenLabs 聲線，並連到本次設定範例。以安裝版 Documa 解析合成素材後核對 ElevenLabs 的逐句請求，僅主角時只需主角音色，兩名配角按姓名各取得對應音色，缺性別案例仍在派送前拒絕。已安裝流程的六項檔案指紋一致，供應商呼叫為 0。證據在 `dist/short-video-live-install/case-voice-guide-correction/receipt.json`。

## A09 — Codex 宿主配對量測

在同一台原生 Windows，以相同需求、Graph 和既有 Codex 登入比較 R4 與 R5。每次使用已準備的候選 Runtime 及全新隔離 RoutineKeel 工作區。冷組從新的 Codex App Server 取得具名工具並實際唯讀查詢 ElevenLabs 音色。暖組先用同一方式取得有效清冊，計時期間直接重用。計時從需求已足夠開始，到首次讀回已提交的安裝回執為止。

| 測項 | R4 冷 | R5 冷 | R4 暖 | R5 暖 |
|---|---:|---:|---:|---:|
| 需求足夠至安裝回執讀回（秒） | 49.313 | 46.266 | 28.062 | 29.625 |
| 清冊取得（秒） | 2.250 | 2.188 | 0 | 0 |
| 供應商唯讀查詢（秒） | 17.063 | 16.343 | 0 | 0 |
| 需求足夠至校閱就緒（秒） | 33.188 | 30.313 | 12.859 | 13.453 |
| 送交至受理（秒） | 6.093 | 6.078 | 5.656 | 5.906 |
| 候選建置至可安裝（秒） | 4.838 | 4.759 | 4.510 | 4.667 |
| 安裝意圖至提交回執（秒） | 3.816 | 3.370 | 3.487 | 3.572 |

每臂一次預檢、一次測試送交、零補問及零真人等待。CLI 狀態輪詢與底座收據時間另存。四次均從有效的 Codex 綁定接續，在 `observe_runtime` 下安裝，並核對版次、原工作識別、建置與安裝收據的父子關係。兩組配對內的原生工具清冊指紋分別一致。R5 冷組快 3.047 秒、暖組慢 1.563 秒。各一對，數據不足以證明版次整體加速。冷組時間中可觀察到約 16 至 17 秒用於供應商唯讀查詢。測試各臂均為零次媒體生成、零次素材外送和零付費派送。

逐次收據與時間軸在 `dist/provider-recovery-codex-install-timing-paired/`，彙總為 `paired-result.json`。本機文字案另見 `dist/provider-recovery-design-to-install-timing/result.json`，正式短影音原案時序及成品待驗範圍見前節。

## A10 — Codex 原生回合與唯讀派送

使用 R5 Windows 整包的 Python、`open_codex_workspace` 和正式短影音啟動器的操作對話隔離設定。在隔離工作區安裝 `codex_native_entry_readonly@1.0.0`，以原生 Codex 使用者回合讀回同版清冊、開啟案件、預檢並提交底座佇列。提交回執保存的使用者事件識別與 Codex 原生事件相符。

後續兩個原生使用者回合沿用同一案件。測試接線透過現有 Codex 登入直接呼叫 ElevenLabs 的具名唯讀工具，底座核對原操作範圍後保存 25 個音色的計數。於回合外重播請求得到 `HOST_USER_EVENT_REQUIRED`。在新回合重送同一操作時讀回既有結果，供應商新增呼叫 0 次。操作對話可直接呼叫的供應商工具為 0。

安裝回執 `receipt_5fcfe8f5ee5642a7bda6d6c1fd3d88f4`，佇列回執 `receipt_fb6a39f57da74d0ea8a4ab5aba38dc9f`。以同一 R5 Runtime 獨立讀回原供應商回執、工作流 Session 與 Run，儲存成果為 `{"count":25}`，交付狀態為 `succeeded`。證據在 `dist/a10-native/result.json`、`native-tool-calls.json` 與 `verified-readback.json`。

本次媒體產生、素材外送及付費派送均為 0。原案正式媒體路由、個別用量及四組成品留待正式執行。隔離測試的 Run 畫面沿用了外層 Codex 對話的 Token 診斷，原生案件事件與派送回執已按上述識別核對。

開發樹已將 Codex 原生對話識別保存於佇列收執。Run 與續作的 Token 診斷依原始對話查詢，有對應收執則採用，缺少則顯示無法觀測。舊版佇列收執仍可沿原識別重送。Windows 九項定向案例通過，證據在 `dist/a10-native/codex-thread-attribution-junit.xml`。此修正尚未套用至正式 R5 工作區。

### 0.6.0 Windows 候選的會話歸屬驗證

使用正式工作區目前的 0.6.0 版本欄位，在獨立來源快照封裝本次修正。候選 ZIP 的 SHA-256 為 `6ecb65c2497a38c7df3360b9ba1f466a362e21a88060fe016dfbb3fdecc305fb`，套件內八個 Runtime 修正檔與來源快照的指紋一致。Windows x64 離線啟動、重啟沿用同一環境、CLI 與 MCP 相容入口均通過。

兩個隔離案例均完成原生事件、實際佇列與獨立 Run 的檔案處理。有對應用量收執的案例只顯示原始對話資料。缺少對應收執的案例顯示無法觀測，即使執行環境另外指向外層對話。證據在 `dist/p6-accept/receipt.json` 及各案例的佇列回執。修正目前留在 Windows 隔離候選。

### 0.6.0 付費派送與啟動器配套

整包候選的 SHA-256 為 `31e3589e167b962940eb21ad7c45033d396ed8ac7f1ffcbeb1ad7736d20d10a2`，內附底座輪檔與已在 Windows 隔離安裝驗證的輪檔完全相同。與已啟動驗證的上一個 0.6.0 候選比較，18 項原生相依、鎖檔及啟動資產一致，底座啟動腳本僅替換輪檔檢查碼。以隔離的上一版工作區執行標準 `upgrade preview`，回傳零項問題，來源資料庫及作用中設定指紋一致。此階段先完成唯讀預覽。

配套啟動器 ZIP 的 SHA-256 為 `5cf3508b95e80b13dec662863fc3bceef49412ae99d0b4838aeb25ba6d882381`，包括兩個啟動器程式及原安裝回執、目標套件與新舊檔案指紋。舊 Runtime 在連線前會拒絕新版付費啟動器，配套元件則能傳遞相同的派送設定指紋。隔離演練已核對兩個程式的替換和復原指紋。交付索引和回執在 `dist/short-video-paid-dispatch-r7/`；正式工作區的採用及正式製作依當次授權。

以同一配套候選繼續執行隔離升級與回復。原有兩次 Run 的執行識別、規格指紋、交付識別和成果指紋皆相符，重送升級取回原提交回執。回復恢復目標工作區的初始狀態，來源資料庫及作用中環境完整保留。此次正式工作區寫入與供應商呼叫各為 0。完整回執在 `dist/short-video-paid-dispatch-r7/isolated-upgrade-rollback-receipt.json`。

R7 對應的 Windows 回歸依 50 個不重複案例上限執行。沿用已有證據的 16 個定向案例，其餘從底座及 Studio 的相關測例以種子 `9261316174311718638` 隨機不放回抽取 34 個。底座 48 案、Studio 2 案合計 50 案全數通過，跳過與失敗各為 0。回歸走開發樹執行，整包的原生安裝、升級及回復使用同候選的獨立回執。樣本與 JUnit 證據見 `dist/provider-recovery-r7-windows-regression/`。
