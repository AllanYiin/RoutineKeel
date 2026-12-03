# 正式對話交付驗收紀錄

驗收跟隨[技術規格](technical.md)的 AC-01 至 AC-07。Windows 本機候選為 `RoutineKeel-workspace-0.4.6.zip`（R4），SHA-256 為 `38906a22447682e4cceaf51a76ecfe458acf7b491e9399aec298e7ca2279ab10`。此候選已完成獨立環境的開機、重啟、CLI／MCP 入口與升級回退查驗。目標工作區 `E:\RoutineKeel` 仍在原安裝環境。 [Windows 收據](../../../dist/rknative/formal-r4/receipt.json) · [候選清單](../../../dist/candidate-formal-host-delivery-r4/release/SHA256SUMS)

| 驗收 | 已取得的證據 | 仍需證據 |
| --- | --- | --- |
| AC-01 正式意圖 | R4 隔離重播使用兩則聊天的原生使用者訊息，原委託和「要重做」均判為正式。回歸另外驗證明示試剪另建案件，其他聊天、舊回合與助理文字無法替代使用者事件。CLI 與 MCP 注入相同事件時回傳相同案件。 [原生事件重播](../../../dist/formal-host-delivery/stage3-r4-native-history-isolated-replay.json) · [回歸測試](../../../tests/test_conversation_cases.py) | 在目標桌面宿主實測新開、重開及續作。 |
| AC-02 派送前檢查 | 原案本機六項資格通過。Akool 三項與 ElevenLabs 兩項仍缺可信綁定。R4 的 CLI 與 MCP 對兩起事故回傳相同的五項缺口與下一步，零佇列工作。暫定版號、工具或版本不符時，在核准或首次領取派送前停止。 [原案缺口](../../../dist/formal-host-delivery/studio-r11-live-resume-audit.json) · [入口一致性](../../../dist/formal-host-delivery/stage3-r4-native-history-entry-parity.json) · [派送回歸](../../../tests/test_graph_review_external.py) | 在目標工作區使用可核驗宿主清冊與實際合約重驗。 |
| AC-03 拒絕低品質替代 | 兩起事故都有原始收據。隔離影音重現靜態人像及音量驅動的情形，格式檢查仍可能通過。R4 的受管入口對兩案各回傳零個正式下載連結。 [對照基準](../../../dist/formal-host-delivery/stage0-replay.json) · [R4 重播](../../../dist/formal-host-delivery/stage3-r4-incident-replay.json) | 在目標原生對話入口驗證同樣的拒絕與顯示。 |
| AC-04 來源和成果一致 | 來源、混音取用指紋、成品內容、回執範圍或下載引用遭替換時拒絕。過期草稿確認在候選工具入口也被拒絕。 [來源測試](../../../tests/test_production_provenance.py) · [下載測試](../../../tests/test_conversation_delivery.py) · [Windows 收據](../../../dist/rknative/formal-r4/receipt.json) | 以實際供應商回執和正式影音重驗來源消費紀錄。 |
| AC-05 斷線與回復 | 隔離測試涵蓋不重送已領取的外部操作、不接受不同範圍的收據、未審查不交付及正式指標回退。合成本機配接器試做超過預設測試等待期限。補強完成後因測試清冊過期停住，更新同一份清冊後沿原工作完成，繼承的輸入指紋與預期輸出均相符。 [外部操作回歸](../../../tests/test_graph_review_external.py) · [原子交付回歸](../../../tests/test_atomic_delivery.py) · [清冊恢復收據](../../../dist/formal-host-delivery/stage3-toolchain-fresh-catalog-recovery.json) | 預設測試期限內的完成速度仍待改善。在真實供應商宿主驗證對帳與八項成片審看。 |
| AC-06 原對話交付 | 桌面版 Codex App Server 唯讀查回兩則事故的原生使用者事件和第二則的媒體連結事件。R4 隔離重播原生事件、合成的自貼連結及偽造工具結果，兩案各零正式連結，正式指標未建立。CLI、MCP 與受管對話入口判定一致。 [原生歷史收據](../../../dist/formal-host-delivery/stage3-native-desktop-historical-readback.json) · [R4 原生事件隔離重播](../../../dist/formal-host-delivery/stage3-r4-native-history-isolated-replay.json) · [入口一致性](../../../dist/formal-host-delivery/stage3-r4-native-history-entry-parity.json) | 原生宿主仍須接管正式回覆與下載，並在目標對話重驗兩案及合格真實 Run。 |
| AC-07 常駐技能來源 | R4 已從開發庫、安裝包及含同名副本的獨立流程重新呼叫 CLI，實測固定來源、重開、交付章節指紋及缺檔回報。 [R4 技能來源收據](../../../dist/formal-host-delivery/stage3-r4-skill-source-receipt.json) · [R4 合約](../../../dist/rknative/formal-r4/review-host-contract.out) | 在目標桌面宿主按相同作用域查看實際讀取來源，並於宿主升級後重驗。 |

R4 的本機對照流程在四個入口的成果判定一致。執行中零連結，成功產檔但品質尚未通過正式判定時零連結，通過品質判定後發出一個可核對指紋的正式連結。改寫對照檔後，各入口均停止提供正式下載。 [本機交付一致性收據](../../../dist/formal-host-delivery/stage3-r4-delivery-published-entry-parity.json)

## 原案續作

原工作 `design_8304d6ba5984dafb859b72e64dd6c9f0` 在 Studio 第 12 版、補強第 29 版。第 11 版已由使用者確認送交，候選工作流識別為 `script_character_short_video@1.0.0`。先在原工作讀 `status` 和目標底座的 `host_contract`。取得受信宿主清冊後，沿原工作重驗五項供應商、版本、具名輸入輸出與資格。正式素材外送和扣點按本次實際授權辦理。真實短片驗收以同一 Run 的封面、影片、字幕、供應商回執和八項成片審看為準。 [Studio 送交收據](../../../dist/formal-host-delivery/studio-r11-finalization-receipt.json) · [本機資格](../../../dist/formal-host-delivery/studio-r11-media-qualification-receipt.json)

桌面版 App Server 的唯讀程序可查回目前聊天中繼資料。向同一程序查目前聊天的工具清冊時，它回報該聊天未在該連線中載入。實際接線需要擁有該聊天的宿主連線，或由工作區設定獨立、可信的供應商清冊。 [桌面宿主清冊查詢收據](../../../dist/formal-host-delivery/stage3-desktop-app-server-provider-probe.json) · [宿主清冊設定](../../../flow_base/docs/blueprint-install.md)

本聊天已原生記錄兩個 Akool 連結及 ElevenLabs 的三次成功唯讀查詢。獨立工作區未帶憑證連接兩家官方端點時皆收到 HTTP 401。五個節點的實際埠、供應商任務識別及 WAV 傳送資格所需的驗證條件已落在[原案供應商接線條件](provider-binding.md)。

`mermaid-diagram` 固定讀 `~/.agents/skills/mermaid-diagram/SKILL.md`，已查讀版次為 `2026.11.30`。`routinekeel-internal` 在開發庫讀[本庫入口](../../../skills/routinekeel-internal/SKILL.md)，在目標工作區依該底座 `host_contract` 回傳的同版入口讀目前階段。R2 與 R4 的已查驗入口版次為 `0.2.3`。 [專案規則](../../../AGENTS.md#常駐技能)

## 候選驗證與回退

從儲存庫根目錄在獨立輸出目錄驗證候選。`verify_product_release.py` 會重驗候選雜湊、入口以及升級與回退。正式工作區若獲准套用更新，先依既有程序停寫並備份底座、Studio、原工作流及成果。從同一份候選取得升級預覽及範圍雜湊後套用。回退使用該次 `upgrade_id` 和當前狀態回傳的回退範圍雜湊。正式成果指標與歷史由原交付清單核對。 [驗證命令](../../../docs/maintenance.md#整合產品驗收) · [回退操作](../../../flow_base/docs/user-guide.md)

R4 的原工作區唯讀預覽在 `blueprints/adapters/short-video` 回報 `UNRECOGNIZED_SOURCE`。R5 將舊 Adapter 專案保存到 `flow_base/share_states/legacy_adapter_sources/short-video`，保留原始碼和 wheel，後續使用另走底座資格驗證。R5 產品已重新封裝，底座和 Studio 的 wheel 與 R4 逐位元相同。 [R4 受阻收據](../../../dist/formal-host-delivery/stage3-r4-live-workspace-upgrade-preview.json) · [R5 產品指紋](../../../dist/formal-host-delivery/stage3-r5-candidate-identity.json) · [升級回歸](../../../dist/formal-host-delivery/stage3-r5-upgrade-regression.xml)

R5 從實際原工作區唯讀取得資料，在獨立目標完成產品預覽、升級、讀回及回退。11 個 Adapter 檔案逐檔比對相符，升級未安裝 Adapter。原案仍是 Studio 第 12 版、補強第 29 版，來源 ZIP 指紋一致，五項外部供應商綁定仍待補。隔離回退將搬入資料保存於該次紀錄，原工作區未套用升級。正式採用時須針對實際目標重新預覽並取得該目標的範圍雜湊。 [R5 升級與回退演練](../../../dist/formal-host-delivery/stage3-r5-actual-workspace-migration-rehearsal.json)

R5 的底座會拒絕原案「無配角」分支保存的資格案例。該節點沒有輸入，預期固定輸出空音軌，R5 卻要求兩組不同輸入。R6 讓無輸入、無權限、無副作用的離線本機 Adapter 用確切輸出重驗。有輸入的 Adapter 仍須提供兩組不同輸入，宿主計費工具也仍須有自己的資格與授權證據。 [R5 重現收據](../../../dist/formal-host-delivery/stage3-r5-no-input-qualification-reproduction.json) · [R6 資格回歸](../../../dist/formal-host-delivery/stage3-r6-local-qualification-regression.xml)

R6 以已遷移的原案資料建立獨立環境，離線安裝同一份已驗證 wheel，重新執行原案六項本機 Adapter 的 13 個案例。無配角分支產生預期的空音軌，缺聲線與錯字幕兩個反例仍被拒絕。原案與原資格紀錄保持原狀。這份收據只驗證本機 Adapter，五項供應商仍須透過原案重驗。 [R6 產品指紋](../../../dist/formal-host-delivery/stage3-r6-candidate-identity.json) · [R6 原案本機資格重驗](../../../dist/formal-host-delivery/stage3-r6-migrated-local-qualification.json)

在同一 R6 副本透過 Studio `resolve` 更換執行環境時，兩項無寫入的本機 Adapter 保留資格，四項有工作區寫入權限的 Adapter 回報 `BINDING_STALE`。沿原工作以已保存的案例重新綁定後，隔離補強第 39 版的六項本機資格全數通過，只剩五個供應商節點待補。原工作區仍保留補強第 29 版。 [Studio 環境重驗](../../../dist/formal-host-delivery/stage3-r6-original-studio-refresh.json) · [Studio 本機綁定恢復收據](../../../dist/formal-host-delivery/stage3-r6-studio-local-bindings-restored.json)

在真實供應商、原生對話交付及相關驗收收據齊備之前，工程候選仍待正式採用。 [最新回歸與卡點](../../../dist/formal-host-delivery/stage3-candidate-progress.json)
