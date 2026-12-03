# 課程影片產生字幕準則

- 先讀 [共用執行指引](../../flow_base/AGENTS.md)、本包 [README.md](README.md)及實際 manifest。安裝版本讀 `flow.json`，開發樹讀 `flow.template.json`。本流程維持獨立的宿主專案，並透過上兩層工作區的底座執行。
- 用於解析或驗證字幕時，將本流程隨附的 [video-subtitle-creator.skill](skills/video-subtitle-creator.skill) 解至隔離技能根目錄，以本機 Documa 的 `skills root-add`、`skills sync` 及 `skills load` 具名載入 `video-subtitle-creator`，再按需用 `validate_subtitles.py` 或 `srt_to_cues.py`。缺技能時停在解析步驟並回報缺件。
- 設定採使用者指定值及本版已宣告預設。正式預設 faster-whisper／large-v3，由底座環境與本包選擇實際裝置。新錄音先核對語言、主題及有依據的詞彙，把實際 `initial_prompt` 帶入計畫與執行並以本次快照查驗。
- 五步執行與區段快照由本包管理，流程 LLM API 呼叫與用量為 0。使用者要求 AI 協助疑義時，僅取授權範圍內的 `review-packet`。字級時間驗證失敗先用宣告的 `recover-run`，保留原辨識與人工成果。
- 有硬性 QA 問題維持 `FAIL`，其餘在真人聽審及明確核准前維持 `REVIEW_REQUIRED`。由真人答覆及最新 QA 決定是否提交 `review-approve`。用受支援的審閱匯入或重建入口保存填答、時間修訂與既有輸出。
- 依本次報告與實際檔案核對模型、五步、執行識別碼、QA 和用量。向使用者轉述生命週期，交付先連到 `artifacts/review.html`，再附整包、確認表、校對稿及 SRT。只讀必要摘要，遵循本次報告的輸出版型和實際進度。

操作、設定與交付細節見 [README.md](README.md)。
