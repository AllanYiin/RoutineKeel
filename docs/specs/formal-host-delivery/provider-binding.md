# 原短影音案的供應商接線條件

此紀錄對應 `design_8304d6ba5984dafb859b72e64dd6c9f0`、Studio 第 12 版、補強第 29 版及 `script_character_short_video@1.0.0`。五項供應商步驟均以已送交的原案封存為準，來源 ZIP 的 SHA-256 為 `5923f364613ce1099c8f645bdd597d214b5cb8ac4635bba9463bfa099348b871`。五項版號仍為 `pending-qualification`，原案維持受阻。 [送交收據](../../../dist/formal-host-delivery/studio-r11-finalization-receipt.json) · [封存規格核對](../../../dist/formal-host-delivery/studio-provider-binding-readiness.json)

## 兩段連線各自查驗

本 Codex 對話中的兩個 Akool 連結及 ElevenLabs 已各自完成唯讀能力查詢，聊天紀錄留有三個原生工具事件。獨立工作區以沒有憑證的請求向兩家官方 MCP 端點執行 `initialize`，兩邊均回傳 HTTP 401 並要求驗證。Akool 官方的直接連線要求專用憑證，ElevenLabs 的遠端 MCP 使用 OAuth。RoutineKeel 目標環境目前未取得可核驗的連線版本及授權清冊。 [聊天能力收據](../../../dist/formal-host-delivery/studio-provider-chat-metadata.json) · [獨立連線檢查](../../../dist/formal-host-delivery/studio-provider-http-initialize.json) · [Akool 官方 MCP](https://docs.akool.com/mcp-server) · [ElevenLabs 官方 MCP](https://elevenlabs.io/docs/eleven-api/resources/mcp-server)

正式執行採用持有已登入連線的宿主。它須向底座提供帳戶範圍、經觀測的服務版本、工具輸入輸出契約，以及具實際用量回執的執行入口。先用 `tools/list` 做與素材無關的觀測，再依原案的具名埠驗證。一般 `host-dispatch` 的 MCP stdio 路徑會拒絕計費工具，付費工作必須走具實際用量回執的宿主執行器。 [底座宿主清冊契約](../../../flow_base/docs/blueprint-install.md) · [派送實作](../../../flow_base/src/flow_base/adapters/host_dispatch.py)

## 原案五項具名映射

| 原案節點和埠 | 已選供應商的對接方式 | 完成時核對 |
| --- | --- | --- |
| `generate_cover_frame` · `dialogue_plan` → `cover_frame`（PNG） | Akool `image_create`。依核准封面文案、角色、服裝與直式構圖提交封面需求，以 `image_info` 查同一 `_id` | 同一 Akool 帳戶、封面專用任務 ID、實際 PNG 指紋與封面文案審看 |
| `generate_first_frame` · `dialogue_plan` → `first_frame`（PNG） | Akool `image_create`。依正片首幀所核准的角色、服裝與構圖提交獨立請求，以 `image_info` 查同一 `_id` | 首幀專用任務 ID、實際 PNG 指紋與角色確認 |
| `synthesize_protagonist` · `dialogue_plan` → `protagonist_tracks` | ElevenLabs `creative_generate_speech`。逐句使用原稿與已確認聲線，以 `flow_id` 和 `session_ids` 查完成結果，對回原 `line_id` | 每句原文、聲線 ID、實際模型 ID、生成識別、實際音檔指紋與用量 |
| `synthesize_supporting` · `dialogue_plan` → `supporting_tracks` | 有配角才呼叫 ElevenLabs `creative_generate_speech`。按角色使用原案聲線，將生成檔對回 `line_id` | 配角句子與配音完整，缺句不得用空音軌補齊。沒有配角才走已核准的空音軌分支 |
| `akool_talking_photo` · `first_frame`（PNG）、`protagonist_audio`（WAV）→ `talking_video`（MP4） | 將這兩份確切素材交給事先授權、可供 Akool 取用的網址。以 Akool `video_talking_photo_create` 生成，保留 `_id` 並以 `video_result` 查同一筆結果 | 首幀及阿寶獨立音軌的來源指紋、實際任務 ID、影片指紋、用量與對嘴審看。配角語音留到已核准的本機後製 |

現有本機排時依 `line_id` 檢查 `{line_id, audio}` 集合，一句未完成就不能交給下一步。供應商回傳的網址通常有期限，宿主須於有效期內把實際內容存入底座的具名素材，並保留來源與內容指紋。Akool 的 `file_upload` 工具欄位目前未列 WAV。Talking Photo 接受音訊網址，官方範例使用 MP3。須先在已授權的隔離資格案例驗證原工作 WAV 經核准的傳送方式、取用權限、影音時長與對嘴結果，才能使用相同條件派送原案。 [Akool 工具清單](https://docs.akool.com/mcp-server) · [Talking Photo 規格](https://docs.akool.com/ai-tools-suite/talking-photo) · [ElevenLabs 輸出網址契約](https://elevenlabs.io/docs/eleven-api/resources/mcp-server)

## 沿原案續作的放行順序

1. 由擁有已登入連線的宿主提供觀測，指定 Akool 實際使用的帳戶，核對 ElevenLabs 的工作區與原案聲線。憑證留在授權宿主。
2. 依當前工作的缺口在 Studio 重驗五項來源、版本和具名資料轉換。候選資格測試若會外送或扣點，先取得該次素材、目的地與費用範圍的授權。原案的正式外送與扣點依實際範圍獨立核對。
3. 取得可信版本後，若封存流程仍標為 `pending-qualification`，沿同一 `work_id` 以 Studio `revise` 更新來源並提高工作流修訂序號。保留工作流識別及原版本號，將已查驗的工具與版本寫入正式流程，再依該版流程取得實際確認與送交。僅更新環境清冊不會改寫已封存來源。 [原工作修訂入口](../../../flow_base/src/flow_base/blueprints/workflow_design.py) · [正式綁定條件](../../../flow_base/src/flow_base/graph/production_provenance.py)
4. 從已核准的案件領取派送，保存每項供應商任務識別及範圍。未收到結果就用已知任務識別對帳。執行狀態不明時保留待對帳，不另建一筆生成任務。
5. 對同一 Run 查驗五項實際來源、三份具名成果及八項成片審看，通過才由原對話的受管入口提供正式下載。

本輪已完成的是供應商欄位、原案封存及唯讀連線對照。正式版本、實際用量回執、付費派送、真實成片與目標桌面對話的下載仍待驗收。 [正式交付驗收](verification.md)
