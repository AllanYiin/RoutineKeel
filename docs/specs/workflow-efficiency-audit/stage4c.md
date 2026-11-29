# Stage 4C　上下文、模型與檢索

## 上下文基線

[序列化測具](stage4c_context_baseline.py) 經現有宿主模型工具迴圈構造實際請求主體，使用固定大小的繁中工具結果及成果引用。

| 回合 | 累計傳入工具結果份數 | 累計請求 bytes |
| --- | ---: | ---: |
| 4 | 6 | 13,682 |
| 8 | 28 | 61,092 |

各輪觀測保留在 `dist/workflow-efficiency-audit/stage4c/context-serialization.json`。此基線量的是請求序列化及舊工具結果重送。模型實際 token、首個輸出時間、引用與業務品質各沿自己的收據與案例驗證。

4 與 8 輪是序列化負載測具，正常宿主工具模式仍依綁定設定執行，最多 3 輪。

## 宿主傳輸基線

以已驗證的 Stage 4B 候選工作區執行 `test_host_model_dispatch.py`、`test_tool_round_journal.py` 和 `test_host_mcp_dispatch.py`。本機 `gemma4:e2b` 的實際 CLI 串流、內建工具及 MCP 工具往返均通過。含受控服務的合計 33 項通過、零跳過，見 `dist/workflow-efficiency-audit/stage4c/model-transport-baseline.xml`。

下一輪以此基線核對各輪保留的工具輸出與權限、減少累積上下文，以及長輸入、跨語言、附件與必要來源的品質回歸。

## 宿主上下文候選

`tool_mode.context` 隨既有模型設定與派送範圍核對，可指定回填欄位、請求 UTF-8 位元組上限，以及同一工具在本次操作中回傳相同可見結果時的引用方式。完整工具結果保存在原工具回執，模型可用的素材引用依實際回填欄位核對。改動已核准的欄位會要求重驗，同一操作的重複結果可指回前一個可見工具回應。

| 三輪序列化測具 | 合計請求 bytes |
| --- | ---: |
| 原傳輸 | 44,017 |
| 精確欄位與緊湊 JSON | 8,144 |
| 精確欄位加相同結果引用 | 6,968 |

[候選比較程式](stage4c_context_candidate.py) 在三種模式中逐欄核對雙語結果與來源引用，保留三輪模型派送及兩份完整工具回執。證據位於 `dist/workflow-efficiency-audit/stage4c/context-candidate/comparison.json`。此處比較實際序列化位元組，供應商 token 與計費各沿模型回執核對。

首輪超出位元組上限時保留未執行回執。後續輪超限時保留已執行的模型與工具記錄。每輪可查請求大小、保留的工具結果數、工具定義大小、系統指令指紋及首段串流時間。含媒體 data URI 和重複系統指令的測具分別核對其觀測欄位。

`response_envelope=json_fence` 經模型設定綁定後，可在本機解開完整 JSON 程式碼圍欄，再以原 schema 和輸出槽驗證。在一次派送中成功的修復另有收據，已驗證可用輸出的時間和原始串流時間各自保留。

本輪接上 CTX-01、CTX-03、CTX-04、CTX-05、CTX-06、CTX-10 的上下文收據與 LLM-07 的受控格式修復。CTX-05 的收據表示系統前綴是否穩定。CTX-10 區分實際位元組拒絕及供應商已提供的 prompt token 計數。

本機候選以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-context` 建置，通過 APSM strict。五份 ZIP 的 CRC／SHA-256 及宿主相關 wheel 來源位元組已核對。`context-candidate-package.xml` 共 152 項全過、零跳過，涵蓋本機 `gemma4:e2b` 投影版與原版內建工具、MCP 往返。見 `context-package-audit.json`。

另以本機 `gemma4:e2b` 實跑完整回傳與短引用的配對，兩組通過。兩組都透過 MCP 以相同短查詢鍵取得兩份相同長結果，各使用 3 次模型呼叫並回傳相同判斷。最後一輪送入的工具內容由 600 個 UTF-8 bytes 降為 350 個。兩組皆使用 256 token 上限。早期測具在 48 token 上限時耗盡首輪輸出額度，另一組長重複參數也曾被模型抄短，因此最終以短查詢鍵隔離工具參數抄寫與結果引用。MCP 測具更新後的 12 項回歸亦全過。見 `context-native-reference-mcp.xml`、`context-candidate-checks.json` 與前兩次難例收據。

Studio 的檢索輸入基線有 5 項通過，涵蓋來源生命週期、重複匯入、大量檔案及跨專案隔離。見 `retrieval-input-baseline.xml`。

## 有界檢索、局部重建與查詢重用

Graph 的 `base.document.search` 可設定證據段數、序列化 UTF-8 位元組上限與所需的獨立來源數，並選擇是否重用相同查詢。選段保留完整引用和既有來源定位，從各來源輪流取段並移除同來源的重複區塊。長段落使結果無法涵蓋必要來源時，先保留能放入預算的各來源完整短段落，再填入其餘證據。來源數或位元組預算確實不足時，回傳 `DOCUMENT_EVIDENCE_LIMIT`。未設定這些選項時沿用原本的逐來源結果形狀與排序。

Runtime 核對來源資產、已發布索引、Documa 版本與執行檔指紋，再查詢。相同查詢重用還要求同一路由和索引版本，查詢僅正規化外側空白。文件改動只重建該文件的索引與查詢結果。跨工作區搬移後，原 ContextIR 記錄的實體定位已失效，須從保留的來源重建。舊索引可從已驗證的 ContextIR 核對原位置。

Studio 在同一專案的活躍來源重用完整內容及索引，供應程式或實體來源位置改變時可由重新匯入保存新版索引。查詢早期或過期版本時可在暫存區重建，已移除來源不能用明確舊版號繼續檢索。原來源快照仍可依原有存取規則回復。

| 規則 | 本輪驗證範圍 |
| --- | --- |
| DATA-01 | 整體 JSON 位元組及段數上限、段落去重、保留兩份獨立文件的必要引用。 |
| DATA-02 | 同路由與索引的相同查詢重用。不同查詢回傳相同證據時留下告警。 |
| DATA-03 | 來源與索引歸屬、供應程式版本、檔案完整性及搬移後原定位。 |
| DATA-07 | 多文件集合只改一份時只重建該文件。 |
| DATA-08 | 明確宣告的獨立來源覆蓋低於門檻時停止交付缺件結果。 |

測試採 Windows 本機安裝的 Documa 0.9.0。`retrieval-coverage.xml` 的 15 項涵蓋實際 PDF／DOCX 檢索、HTML 匯入與搬移、工作區隔離、舊索引相容，以及可容納必要短引用的邊界案例。文件內分頁增量、語意改寫停損、高召回稀有案例、掃描 OCR 和媒體篩選仍待各自驗收。

[本機比較程式](stage4c_retrieval_candidate.py) 以兩份共 51,942 bytes 的合成 HTML 資料查找兩份獨立引用。有界回傳將四段、1,427 bytes 降為兩段、1,059 bytes，兩份指定來源和區塊識別碼皆保留。同樣有界輸出的五組交錯配對中，每次既有查詢由兩次 Documa 呼叫降為零，配對中位耗時縮短 1,144.77 ms，超過該組 89.10 ms 門檻。結果限本機相同查詢、相同來源和索引版本。供應商 token、端到端模型品質與其他資料集的召回率仍待驗證。完整結果見 `dist/workflow-efficiency-audit/stage4c/retrieval-paired-coverage/comparison.json`。

本機候選以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-retrieval` 建置，通過 APSM strict。五份 ZIP 的 CRC 與 SHA-256 均通過，十個內含 wheel 的實例完成 28 次原始檔位元組比對。另在隔離 Python 執行期直接載入候選 wheel，Runtime、共用契約與 Studio 均來自候選，兩個入口各以實際 Documa 查到指定引文。見 `retrieval-package-audit.json` 與 `retrieval-wheel-smoke.json`。

擴大回歸共覆蓋 92 項。首輪 85 項通過，其餘 7 項在派送前因共用 Ollama 已以 GPU 載入 `gemma4:e2b` 而拒絕測具指定的 CPU。測具可用 `ROUTINEKEEL_TEST_OLLAMA_ENDPOINT` 指向隔離的本機 Ollama。使用相同模型及 CPU 約束重跑原七項，全部通過，涵蓋 CLI 串流、內建工具與 MCP 往返。保留首輪及重跑的 `retrieval-package-regression.xml`、`retrieval-native-isolated.xml`。

回復可停用上述查詢選項、以原來源和現行 Documa 重建索引，或使用 Studio 已保留的來源版本重新匯入。保留來源快照及既有資產，設定改動依工作流版本管理核對。

## 送出前的上下文預算與輸出停止原因

已配置的 Ollama 模型可選用 `context_budget`，將視窗、模板保留額及 Ollama 版本納入綁定。送出前以序列化請求的 UTF-8 位元組加模板保留額做保守估算，再預留既有 `max_output_tokens`。Ollama 接受 `num_ctx`、`truncate=false` 與 `shift=false`，可依實際視窗拒絕放不下的上下文。Runtime 保存服務回報的 prompt token、completion token 和停止原因，再核對觀測視窗是否留得下完整輸出額度。估算可能拒絕實際放得下的請求，且僅適用於經核對的端點、模型和流程輸入。 [Ollama 0.40.18 路由](https://github.com/ollama/ollama/blob/v0.40.18/server/routes.go) · [Ollama 0.40.18 的視窗與輸出限制](https://github.com/ollama/ollama/blob/v0.40.18/llm/llama_server.go#L289-L347)

首次超限不送聊天請求。工具回填後超限時保留第一輪模型用量及實際工具收據。成功取得的輸出須依原 schema 與具名輸出槽驗證。服務回報長度截斷，或實際剩餘視窗不足以保留輸出額度時，保留用量與停止證據並將工作標為失敗。受控空字串案例依既有工作流契約正常派送並回傳空字串，空輸入是否能短路仍由流程語義決定。

本輪補上 CTX-10 的估算、送出前拒絕與回報校準，以及 CTX-07、LLM-04 的具名結果和輸出停止分支。`model-budget-controlled-final.xml` 有 12 項通過，涵蓋服務版本改變、必要引文、空字串、前置拒絕、實際空間不足、輸出截斷及工具回填後拒絕。

以隔離的 Ollama 0.40.18 在 CPU 跑 `gemma4:e2b`。含中文、英文與程式碼的測具要求保留首尾兩個來源代碼，基線與預算組皆取得 `ALPHA317/BETA419`，各回報 454 input tokens 及 16 output tokens。預算組採 4,096 token 視窗，預留 256 個模板 token 及 128 個輸出 token，送出前估算輸入為 2,306。輸出級距改為 6 時實際以 `length` 停止，保留 454／6 的用量並將該次執行標為失敗。見 `model-budget-native-counts.json`。完整候選回歸 `model-budget-package.xml` 共 102 項通過、零跳過。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-model-budget` 建置，通過 APSM strict。`model-budget-package-audit.json` 保存五份 ZIP 的 CRC／SHA-256 檢查及 16 次 wheel 來源位元組比對。另直接載入 wheel 確認超限拒絕早於傳輸，見 `model-budget-wheel-smoke.json`。原欄位投影比較仍重現 44,017、8,144 和 6,968 bytes 三組核對結果。回復時沿原版本移除此選用預算並重驗綁定。完整語意短路、媒體輸入與其他模型的模板保留額各需另行驗收。

## Graph 判定無模型工作與確定性對照

LLM-02 從成功完成的 Graph 步驟證據辨識三種由流程契約決定的零工作情況。`foreach` 的輸入是空集合，`repeat_until` 的原始值已符合指定條件，或 `base.model.reviser` 的已驗證批評指出原稿通過。報告核對當次步驟及輸出指紋，前兩種另外核對檢查點、原輸入指紋及模型綁定。相同嘗試存在已結算模型收據時提出告警，有未確認請求時列待取證。已配置具模型能力的節點數與實際呼叫數分開記錄。

已安裝的 Graph 測具以本機 HTTP 介面計算實際送出的請求。空集合輸出 `[]`，已達標的重複流程保留原值，兩者均未建立子工作或送出模型請求。含一筆空字串的集合仍送出一次請求並輸出 `[""]`，尚未達標的輸入仍派送模型。修訂案例核對通過的原稿沿原資料交給下一個審查節點。另以相同的空字串及混合語言輸入，核對流程明確選定的 `text.copy` 與受控模型版本逐筆等值，無法證明複製語義的對照保留模型路徑。14 項專項測試結果見 `model-short-circuit-current.xml`。

LLM-01 的實機對照以隔離 Ollama 0.40.18 與 `gemma4:e2b` 測兩筆逐字複製需求。兩筆在本機 `text.copy` 均符合獨立預期，模型組有一筆遺漏「必要引文」前綴。明確要求保留前綴和所有字元後仍重現差異。模型組使用 2 次請求，服務回報 188 個輸入 token 和 21 個輸出 token。本機複製的模型請求為 0。這組實測屬品質差異的反例，等值成立範圍限於兩個版本都符合獨立預期的案例。見 `model-work-native-copy-mismatch.json` 與 `model-work-native-copy.json`。

首輪封裝回歸共 132 項，131 項通過，唯一失敗是上述原始實機等值斷言。改用既有試做的成果比對規則，分別核對模型與本機輸出，重跑 1 項實機採證測試及 14 項專項測試均通過。兩筆原始輸入及獨立預期保留，實機等值判定仍為未通過。計數與各測試紀錄見 `model-work-checks.json`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-model-work` 建置並通過 APSM strict。五份候選 ZIP 的 CRC／SHA-256 和 12 次 wheel 來源位元組比對均通過，另直接從候選 wheel 執行 LLM-02 判定。用前一階段的 wheel 執行零工作案例，再以新 wheel 讀取，狀態檔 SHA-256 前後一致。見 `model-work-package-audit.json`、`model-work-wheel-smoke.json` 與 `model-work-previous-state.json`。

回復可沿前一候選版本讀取原始 Graph 狀態。流程改選確定性工具時沿版本比較及原有採用程序核對資料、品質與授權。

## 工具診斷與必要回填欄位

`tool_mode.context.required_output_fields` 指定每個工具別名必須原樣回填的欄位。`diagnostic_fields` 指定留在工具原始回執的欄位。兩組欄位都須由工具的輸出合約宣告。指定診斷欄位時，同一工具須有必要回填欄位，現有 `output_fields` 的投影也須保留這些欄位。模型在送出前核對相同的綁定與授權，只有當輪實際可見的資料會帶入素材引用。

必要欄位缺失時停止後續模型派送，保存已執行的工具回執與模型用量。工具本身回報失敗時保存該次終端與回執。已成功回填的結果按當輪可見的工具回應記錄必要欄位數及省略的診斷位元組，效率報告保留計數，完整內容可依權限回查原回執。欄位投影由程式執行，模型輪次由實際請求收據核對。

13 項受控專項測試通過。實際 MCP 往返用含中文、英文及例外條款的資料驗證 `citation`、`exception`、`terminal_status` 原樣回填，並從模型請求移除診斷內容。另驗證缺件、失敗回執、診斷中的隱藏素材，以及未核准工具或欄位的拒絕。變更原核准的必要欄位時，需重驗後才能派送。見 `tool-context-controlled-final.xml`。

透過 `tools/release.py --candidate workflow-efficiency-audit-stage4c-tool-context` 建置，通過 APSM strict。五份 ZIP 的 CRC／SHA-256 與 16 次 wheel 源碼位元組檢查通過。直接載入兩個候選 wheel，既有模型配置正規化雜湊一致，新候選也通過必要欄位保留及診斷移除的檢查。見 `tool-context-package-audit.json` 與 `tool-context-wheel-smoke.json`。

首輪跨套件回歸共 144 項，142 項通過、零跳過。另兩個案例在模型選工具階段即結束，兩組都只有首輪模型請求，沒有工具回填。改寫工具呼叫指示後仍重現，保留為自主提出工具的品質反例。見 `tool-context-package.xml`、`tool-context-native-initial.json`、`tool-context-native-rerun.xml`。

改用相同的固定工具提議、實際 MCP 工具與本機 `gemma4:e2b` 後續作答，原始與保護組產出完全相同的引文、完整例外及審查狀態。每組各有一個固定的工具提議及一次實際後續模型請求。工具內容由 5,322 降至 146 bytes，Ollama 回報的後續輸入由 1,286 降至 203 tokens。兩組均回傳完整例外文字，「只輸出例外代碼」的格式驗收保留為未通過。兩項實機保留證據測試通過，見 `tool-context-native-quality.xml` 與 `tool-context-final-checks.json`。此比較涵蓋一組相同工具結果，延遲仍須另外量測。

CTX-08 與 CTX-09 本輪涵蓋模型工具回填及確定性欄位過濾。其他形式的持續進度、長對話摘要及輸出模型品質各依對應證據驗收。回復沿前一版模型配置及工具合約重驗綁定，既有執行與原始工具回執可回查。

## PDF 原生文字與掃描頁 OCR

Runtime 的文件查詢與 Studio 的來源查詢可選用 `image_ocr`。先從已核對的 Documa 原生 IR 找出有嵌入影像且無可讀文字的候選頁。純原生文字 PDF 直接使用已有索引。混合 PDF 使用本機 Documa OCR 建立獨立候選，確認原生頁的文字一致且未經整頁替換，再採用掃描索引。低信心、未讀到的掃描頁或原生文字遭替換時，回傳 `DOCUMENT_OCR_INCOMPLETE`，原始索引仍可查。Runtime 可按來源、原生 IR 及已核對的 Documa 版本沿用候選。

以實際 Documa 0.9.0 和 RapidOCR 1.4.4 驗證三頁測具。原生索引可找到第 1 頁的 `NATIVE ANCHOR 317`，新增的候選可找到第 2 頁的 `SCAN TOKEN RAVEN 742`。Runtime 和 Studio 均回傳原頁及座標。第 3 頁空白仍被 Documa CLI 做整頁 OCR，回報保留這項額外工作。另一份測具只在第 1 頁印一個字，Documa 將該頁列入整頁 OCR，底座拒絕該候選並保留原生索引。受控判定另外核對低信心、額外整頁、原生保護與缺證分支。見 `pdf-ocr-observed.json` 和 `pdf-ocr-regression.xml`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-pdf-ocr` 建置並通過 APSM strict。候選回歸 `pdf-ocr-package.xml` 有 64 項通過、零跳過。五份 ZIP 的 CRC／SHA-256 與 24 次 wheel 源碼位元組比對通過。直接以候選 wheel 執行 Runtime 和 Studio，兩邊皆能查到原第 2 頁。新 wheel 亦可沿用前一版 wheel 建立的原生索引快取，在原快取 SHA-256 一致的情況下增加獨立 OCR 索引。見 `pdf-ocr-package-audit.json`、`pdf-ocr-wheel-smoke.json` 與 `pdf-ocr-previous-state.json`。

DATA-04 目前涵蓋原生頁優先、掃描候選、原頁引用和原生內容保護。Documa CLI 的文件級 OCR 仍可能處理空白頁，單獨挑選掃描頁的候選待驗。回復時用原查詢設定及原生索引即可，Studio 來源和 Runtime 原始文件資產均可原路查閱。

## 字幕音訊解碼與 VAD 工作量

字幕流程會在已驗證的 ASR 與 Demucs 執行環境回報相同 PyAV 及 FFmpeg 函式庫版本時共用一次來源解碼。原音仍使用獨立的 16 kHz 單聲道重採樣器，分離用音軌使用 44.1 kHz 雙聲道重採樣器；兩條路徑都從同一個原始框架和 PTS 取得資料。版本不同或沿用缺少新欄位的舊驗證收據時，走既有的兩段路徑。合併路徑逐個框架輸出，不在磁碟額外存一整份 44.1 kHz 音軌。注入音量正規化失敗時保留前次檔案、清掉暫存檔，重試可重新產生兩份逐位元一致的 WAV。

用 [配對程式](stage4c_audio_decode_candidate.py) 比較兩份候選 wheel。對同一段約 90 秒、48 kHz AAC 雙聲道音訊執行五組交錯配對，兩條輸出的 PCM SHA-256 和取樣點數均一致。來源解碼由兩次降至一次，CPU 時間和經過時間的觀測中位差分別為 46.875 ms 與 48 ms。比較涵蓋解碼、兩種重採樣及參考 WAV 寫入。完整流程的耗時和 Demucs 真實模型結果需另外量測。見 `audio-decode-wheel-comparison.json`。

以既有的 Silero VAD 和約 24 秒合成語音素材實跑。原音有 383,573 個取樣點，輸出三段合計 86,016 個取樣點，另記錄 297,557 個略過的靜音取樣。插在長靜音後方的 11,200 個短語音取樣點中，選取區間涵蓋 10,837 個，起點比插入位置晚約 23 ms。每段輸出均與原音對應區間逐樣本一致。見 `audio-vad-short-speech-final/comparison.json`。DATA-05 與 DATA-06 目前只涵蓋這些音訊路徑及測具，其他影片、影像與難例仍需獨立驗收。

辨識程式的 AST 與前一候選核對一致。用前版 Worker 寫出的受控檢查點重跑，傳統與封存路徑都保留原 5 段並補算其餘 7 段；原版可讀回新結果，兩條路徑的回復測試均為 0 次辨識。見 `audio-checkpoint-compatibility/comparison.json`。正式模型、VAD 設定及人工聽審政策沿原流程契約，回復可沿用前版及既有檢查點。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-audio-work-verified` 建置並通過 APSM strict。候選的音訊／字幕回歸 77 項，底座效率回歸 21 項，兩組均通過且零跳過。五份 ZIP 的 CRC／SHA-256 與 22 次內含 wheel 來源位元組比對通過。見 `media-audio-package-final.xml`、`media-base-package-final.xml`、`media-audio-package-audit.json`。

## 模型迭代止損與未採用候選

`repeat_until` 可用 `progress.outputs` 指定子圖哪些具名輸出代表進展，並用 `progress.max_no_new_rounds` 指定容許的連續重複輪數。每個完成的子工作以所選輸出的指紋標記進展。回到本次迴圈已見的輸出會累計一次重複，新的輸出會將該計數歸零。只選 `value` 時，初始值也可作為比對基準。每輪先判斷原有成功條件，重複滿額且仍未達標才走原宣告的停止或人工校閱。進度指紋、輪次與已結算請求一起保存，重啟可繼續判斷。未宣告此政策的 Graph 延用既有迭代上限。

LLM-05 核對了同一狀態反覆出現、回到已見狀態、取得新進展、成功條件優先、人工校閱及從最後檢查點重啟。帶止損的工作留下已執行的模型用量。未設定此政策且只有一個狀態輸出的模型迭代，可對連續重複的交付發出告警。相同指紋只證明所選輸出一致，欄位是否足以代表進度由流程契約決定。

LLM-06 在已成功的 Graph 作用域內比對同一模型綁定、輸入、輸出與技能範圍的兄弟節點，核對具名交付、實際選路、審查輸入或品質檢核是否使用候選。只用於等待上一節點完成的控制依賴，仍可區分其資料輸出是否被使用。觀測到未使用的候選時，報告保留其實際模型請求數及已結算成本。18 項專項測試通過，涵蓋同一輸入的本機模型派送、已消費與未消費的候選，見 `model-loop-targeted-final.xml`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-model-loop-verified` 建置並通過 APSM strict。五份 ZIP 的 CRC／SHA-256 與 24 次內含 wheel 來源檔位元組比對通過。直接載入前版與本版 wheel 後，舊 Graph 的正規化雜湊與停止行為一致；啟用新政策的 Graph 在第一次重複時停止。見 `model-loop-package-audit.json` 與 `model-loop-wheel-smoke.json`。

用隔離的 Ollama 0.40.18 與 `gemma4:e2b` 實跑。重複迭代依政策在兩輪後停止，保存兩次請求的回執，共回報 178 個輸入及 14 個輸出 tokens。重複候選測具發出兩次實際請求，其中一個成果只是節點完成相依，資料沒有被工作流使用。該次請求仍保存 59 個輸入及 9 個輸出 tokens。隔離模型回歸 178 項全過；最終候選的 Graph、宿主及效率回歸另有 101 項全過，兩組均為零跳過。見 `model-loop-native-receipts.json`、`model-loop-package.xml` 與 `model-loop-verified-package.xml`。

## 確定性替代的正式比較與採用

LLM-01 可從已完成的本機模型節點提出 `replace_text_copy`、`replace_text_upper` 或 `replace_json_identity`。入口沿用 `workflow_evolution` 的 `prepare_efficiency`，以原 Run、節點、檢核識別碼與版本建立候選。只有單一必要輸入及輸出、型別相容、無副作用的綁定可使用這組候選。候選仍須通過本機內建綁定的資格檢查。

`compare` 使用 `baseline_runs` 對應每一個固定、變更及未見案例。底座核對原執行已完成、工作流與綁定一致、實際輸入存在相符案例，以及模型請求有已結算回執。候選在隔離環境執行相同案例，兩側結果均須符合獨立預期的完整輸出指紋。比較沿用已完成的原版執行，原版模型用量以收據計算。本機候選的模型呼叫須為零。

受控測試使用實際走過宿主派送的三筆模型 Run，驗證等值時可在確認後採用與回復；未見案例有品質差異時保留原版；採用前若原版已結算回執變更，另要求重新比較。候選比較期間的原版模型請求數維持不變。見 `deterministic-repair-controlled.xml`。其他有歧義的步驟可沿用原模型路徑，替代結果依各工作流的獨立案例驗收。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-deterministic` 建置並通過 APSM strict。五份 ZIP 的 CRC／SHA-256 與 24 次 wheel 來源位元組比對通過。直接載入候選 wheel 核對等值時通過、原版結果與預期不符時拒絕。見 `deterministic-repair-package-audit.json` 與 `deterministic-repair-wheel-smoke.json`。

隔離的 Ollama 0.40.18 與 `gemma4:e2b` 實測同一條文字複製替代路徑。短文字的固定、變更與未見案例均等值，原版三次模型請求共回報 182 個輸入及 32 個輸出 tokens。候選在隔離比較及採用後的模型請求均為零。實測包含回執變更拒絕、確認採用、舊版回復。見 `deterministic-repair-native.xml` 與 `deterministic-repair-native-usage.json`。混合語言逐字複製前綴遺漏的原有反例仍保留在前文證據。

本機候選、工作流更新與宿主回歸共 97 項通過、零跳過。隔離實機案例 1 項通過。另確認即使試做判定通過，額外的候選輸出欄位仍會使完整指紋不等值並阻擋採用。見 `deterministic-repair-package.xml` 與 `deterministic-repair-contracts.xml`。

## 字幕模型批次與逐項核對

字幕宿主的預設批次上限是四筆，隔離比較也可選一筆一批。每筆保留原始 ID、順序及逐字原文；宣告的保護片語須原樣出現在改訂結果。明確隔離範圍不同的資料在第一次請求前拒絕合批。隔離鍵留在宿主的操作指紋，模型只取得需處理的字幕欄位。

每次請求分別記下實際模型呼叫、經過時間、項目數及有回報的輸入／輸出 tokens。Graph 以派送的項目 ID 驗證批次回執的指紋，效率報告只採計項目數和檢查結果。舊版只含呼叫和時間的回執仍有效。逾期或收到取消後，宿主在下一批送出前停下。後一批失敗時已驗證的前批保存在本機日誌，結果不明時從同一操作查回執。

LLM-08 與 LLM-09 已用受控服務驗證逐筆與小組、跨範圍拒絕、保護片語缺失、取消、逾期、實際計數及回執重讀。涵蓋效率、綁定和 Graph 的相關回歸共 110 項通過、零跳過。見 `model-batch-contracts.xml`。受控測具覆蓋的是宿主行為，字幕文字品質由固定預期的實機案例核對。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-model-batch` 建置並通過 APSM strict。五份 ZIP 的 CRC 及 SHA-256、12 項 wheel 來源檔、六項字幕宿主檔案副本均核對一致。候選封裝及綁定回歸共 58 項通過、零跳過。另直接由候選 wheel 驗證舊收據可讀、竄改完成數遭拒，以及新報告的批次與項目判定。見 `model-batch-package-audit.json`、`model-batch-package.xml` 與 `model-batch-wheel-smoke.json`。

[實機比較程式](stage4c_model_batch_candidate.py) 使用同一份繁中及英文字幕預期，核對術語、數字、否定、條件和贅詞清理。替代模型只在隔離的本機觀測端點執行。正式派送由原有綁定決定。報告保留未通過案例及其實際用量，並以實測回執重算按案例分級，以及先用小模型、未達獨立預期時升級的總用量。

### 實機品質及模型路由比較

Windows 上由獨立 Ollama 服務使用已安裝的 `gemma4:e2b` 和 `gpt-oss:20b`。啟動命令停用了 CUDA 裝置，Ollama 選用 Vulkan GPU，兩個模型分別記錄 36／36 與 25／25 層由 GPU 處理。兩組案例共六則字幕，各配置執行一輪。下表保留服務報告的 token 數，整體耗時、不同 tokenizer 的計價及正式節省率需要各自的比較條件。

| 試做配置 | 合格案例 | 模型請求 | 輸入 tokens | 輸出 tokens |
| --- | ---: | ---: | ---: | ---: |
| Gemma 逐筆 | 1／2 | 6 | 1,272 | 402 |
| Gemma 最多四筆一組 | 1／2 | 2 | 620 | 391 |
| GPT-OSS 逐筆 | 2／2 | 6 | 1,660 | 699 |
| 依測具複雜度分級，重算回執 | 2／2 | 6 | 1,406 | 536 |
| 依測具品質升級，重算回執 | 2／2 | 8 | 1,860 | 699 |

Gemma 逐筆處理條件句時，第二批未通過逐項核對。Gemma 合批通過條件句案例，但短句案例中移除贅詞後漏寫改訂說明，未達固定品質門檻。GPT-OSS 逐筆兩組均合格。這些結果保留在 `model-batch-native.json`，實際裝置與請求另見 `model-batch-ollama.err.log` 及 `model-batch-ollama.out.log`。

LLM-03 的分級按測具原先區分的短句與條件句選擇模型。品質升級則把 Gemma 失敗的兩次請求與同一案例的 GPT-OSS 成功收據都計入。兩者由獨立品質預期及已觀測回執重算，正式模型路由仍需用範圍相符的工作流和足量樣本資格驗證。LLM-08／09 的採用門檻仍要求同一案例集的完整品質過關。現有四筆配置來自既有綁定，回復時可沿該版本重驗宿主工具。

### 五組配對案例與宿主資格驗證

沿用同一份短句與條件句案例，另加入單段原樣保留、五段雙語單位與否定、三段雙語方向限制。五組共 15 則字幕，三種配置各完成一輪。原兩案例的品質判定、模型呼叫及供應程式回報的 tokens 均重現。每個批次的項目指紋均與輸入原順序一致。實跑使用相同模型指紋和隔離的 Windows Vulkan GPU 服務。見 `model-batch-paired-native.json` 與 `model-batch-paired-checks.json`。

| 試做配置 | 合格案例 | 模型請求 | 輸入 tokens | 輸出 tokens |
| --- | ---: | ---: | ---: | ---: |
| Gemma 逐筆 | 4／5 | 15 | 3,109 | 925 |
| Gemma 最多四筆一組 | 4／5 | 6 | 1,642 | 1,473 |
| GPT-OSS 逐筆 | 5／5 | 15 | 4,090 | 1,598 |
| 按案例複雜度分級，重算回執 | 5／5 | 15 | 3,440 | 1,161 |
| 按案例品質升級，重算回執 | 5／5 | 17 | 3,697 | 1,222 |

Gemma 合批仍漏一筆改訂說明，逐筆仍有一則條件句遭保護檢查拒絕。合批的方向限制案例只送一次請求，輸出 764 tokens；逐筆送三次，輸出共 187 tokens。分級和升級的品質已依測具預期核對，路由數字來自實測收據重算。實跑順序為逐筆、合批、替代模型，首批含模型載入。這些資料可比較這五組的品質、請求及回報用量；正式採用、等暖機延遲和實際費用各依其驗收條件判定。

宿主資格程式對 0.2.1 回執核對每批項目數及原順序的 ID 指紋，舊版 0.2.0 的時間回執仍可驗證原契約。以正式資格程式和底座核對入口重現缺少改訂說明、保護條件失敗、項目順序不同與缺少項目證據，確認各情況均阻擋候選。現行驗證程式的指紋納入宿主觀測，變更規則後須重做觀測才能提交新版資格。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-model-qualification-verified` 建置並通過 APSM strict。五份 ZIP 的 CRC 與 SHA-256、12 項 wheel 來源檔及十項指南來源檔副本一致。47 項資格專項、88 項候選回歸與 58 項 Studio 串流、預覽、媒體、來源和上下文回歸皆通過、零跳過。Studio 初次從底座測試環境啟動時，隔離子程序無法匯入 Studio，改在 Studio 環境重跑同組測試。見 `model-batch-qualification-final.xml`、`model-qualification-verified-package-audit.json`、`model-qualification-verified-package.xml` 及 `paired-review-surface-studio.xml`。

## 只辨識選定 PDF 原頁的試做

以已安裝的 Documa 0.9.0 `OcrStage` 和 RapidOCR 1.4.4 只處理兩份合成 PDF 的第 2 頁。OCR 階段保留原始 PDF 的物理頁號；其餘頁面的原生文字和座標維持可回查，原生 IR 檔的 SHA-256 一致。兩份試做的 OCR 回執均只列第 2 頁，包含原工作流先前因稀疏原生文字會被全頁 OCR 而拒絕的測具。

將辨識結果放回原 IR 後，必須重建 Documa 的文件區塊、區塊樹及分段，再建立可檢索索引。重建前直接建立索引時查不到掃描文字；重建後兩份 PDF 均可找到 `SCAN TOKEN RAVEN 742`，來源定位指向原始 PDF，第 2 頁的辨識範圍為 `36, 82, 327, 102`。見 `pdf-ocr-probe/page-select-probe.py`、`pdf-ocr-probe/page-select-probe.json` 及各輸出的 `search.json`。

### Runtime 與 Studio 的選頁 OCR

Runtime `base.document.search` 與 Studio `search_document` 在開啟 `image_ocr` 時，可透過經核對的 Documa 0.9.0 安裝使用選頁。共用模組以安裝清單核對啟動器與 Python 套件歸屬，再由同一環境處理選定原頁。辨識完成後重建衍生區塊、分段與查詢索引，核對原始來源、保留頁面的區塊 ID、原文及座標。低信心、選頁範圍不符或原生頁座標變動時，沿現有錯誤路徑保留原生索引。

新候選的快取鍵包含選頁程式與安裝指紋。舊索引中的原生 IR 可直接沿用。若只有文件級 OCR 可用，仍使用既有 Documa CLI、驗收規則與相符的快取。回復到先前套件可讀取原生索引和已驗證的文件級候選。純原生 PDF 直接走原有查詢索引。

同一份三頁混合 PDF 以兩種路徑交錯執行五次。每次全頁 OCR 由 2 頁降為 1 頁，五組都得到原始第 2 頁與相同座標，原生 IR 的 SHA-256 維持一致。另一份稀疏原生頁測具的文件級路徑處理 3 頁並因原生頁遭整頁 OCR 被拒絕；選頁路徑只處理第 2 頁，成功交付引文。早期配對在 Windows 因實體路徑解析遭拒，改以呼叫端已核對的絕對來源路徑檢查後重跑。見 `pdf-ocr-probe/page-select-runtime-comparison.py`、`pdf-ocr-probe/page-select-runtime-comparison.json`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-selective-ocr-verified` 建置，通過 APSM strict。五份 ZIP 的 CRC、SHA-256 與十個內含 wheel 的 14 項來源檔均核對一致。72 項候選回歸含低信心拒絕、座標變動拒絕、範圍外頁面拒絕、先前索引沿用及回復，均通過、零跳過。另在隔離 Python 直接由候選 wheel 載入 Runtime、Studio 與共用套件，兩邊實際找回稀疏混合 PDF 的第 2 頁，座標一致。見 `selective-ocr-verified-package.xml`、`selective-ocr-package-audit.json` 及 `selective-ocr-wheel-smoke.json`。

## 長時間設計工作的宿主上下文

在 `workflow_design` 以 `status` 讀目前工作，並以帶有 `limit` 的 `history` 讀版次索引。索引回傳版次、狀態、更新時間和可用的校閱指紋。第一頁固定 `through_revision`，續頁帶入該值與 `next_after_revision`，即使同一工作新增答覆也可完成原範圍的閱讀。以 `history` 的 `revision` 讀指定快照，可核對當版的來源、答覆與待處理事項。無參數的 `history` 回傳完整版本歷史。

`review_section` 可用 `revision` 固定校閱章節，後續 `offset` 都沿用同一版。實際修改驗收範圍後，再讀前版章節會取得原文字與指紋。把前版章節指紋放入當版定稿請求時，Studio 會擋下該請求，保存現行工作版次。測試另核對歷史頁面走 SQLite 唯讀路徑、新版加入時原分頁範圍依然固定，以及 CLI 與 MCP 回傳一致。見 `design-history-final.xml`。

以包含 16、32、64、96、128 版的五組合成工作比較同一個接續需求。讀完整歷史的回傳量介於 203,610 至 1,824,504 bytes；讀目前狀態、四筆版次索引及一份指定快照的合計介於 15,588 至 15,595 bytes。兩條路徑均取得相同的最新待處理問題、授權範圍、來源版次及歷史例外答覆。量測使用實際 Service 回傳的 JSON，原始資料為測具，回傳 bytes 與已計費 tokens 各是獨立指標。整組回查由 SQLite 帶出已保存的資料，摘要模型用量為零。見 `design-history-context-pairs.py` 與 `design-history-context-pairs.json`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-design-history` 建置並通過 APSM strict。五份 ZIP 的 CRC 與 SHA-256、八項 wheel 來源檔與兩份宿主指南副本核對一致。66 項 CLI、MCP、設計與發行回歸及 23 項 Studio 訪談、分析與串流回歸均通過、零跳過。隔離 Python 時直接載入候選 wheel，確認暫停與恢復後仍可讀取先前固定的版次。舊套件可從同一份 SQLite 使用原有歷史入口。見 `design-history-package.xml`、`design-history-studio.xml`、`design-history-package-audit.json` 與 `design-history-wheel-smoke.json`。

## Studio 分析的工具契約與重複圖片

Studio Discovery 可傳入 `tool_refs`，依工具識別碼與版本讀取當次要交給模型的工具契約。宿主可從原有工具清冊查找候選，並用分析揭露核對實際選定的契約。模型回傳的流程須用同一範圍驗證，外部請求的核准也綁定選定版本、來源與目的地。受控測試選取一個較少用的工具並成功產生含該工具的候選。模型若改用清冊外的現有工具，流程不會儲存。停用已選工具時，先前請求的核准無法再觸發模型。

同一請求中，重複的原始圖片只轉碼一次。原檔不同、去除中繼資料並校正方向後的傳輸內容相同時，也共用一個圖片部分。各來源仍有自己的版本、檔名、指紋與引用，模型使用來源的 `image_index` 找到像素。測具覆蓋原檔相同、只差中繼資料、以及只有一個像素不同的情況，四份來源交付兩份全解析度圖片。來源引用可指向別名，圖片預留用量依實際送出的兩份計算。這組改動涵蓋 CTX-03、CTX-04 與圖片轉碼的 DATA-06，解析度仍依工作所需的品質場景獨立驗收。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-discovery-scope` 建置並通過 APSM strict。五份 ZIP 的 CRC 與 SHA-256、六項 wheel 來源檔及兩份用量指南副本均核對一致。73 項 Studio 相關回歸與 88 項候選回歸全過、零跳過。由候選 wheel 直接準備分析時，能讀回兩個來源預覽並只揭露選定的一份工具契約。見 `discovery-scope-regression.xml`、`discovery-scope-package.xml`、`discovery-scope-package-audit.json` 與 `discovery-scope-wheel-smoke.json`。

### 視覺品質與模型用量對照

[對照程式](stage4c_discovery_media_candidate.py) 用上一份候選 wheel 和目前 Discovery 準備相同來源。五組測具包含不同尺寸的兩份相同流程圖，並以獨立答案核對中央代碼、細字角落代碼、指定工具及來源別名。原版送兩份圖片及九份工具契約，候選送一份圖片及一份契約。逐案驗證兩邊傳輸的 PNG 內容、尺寸、來源指紋和指定工具契約完全相同。五組完整 Studio 訊息合計由 175,003 降至 96,514 bytes。見 `discovery-vision-payload-proof.json`。

第一輪兩組使用完整 Studio 資料欄位，隔離的 `gemma4:e2b` 在兩個配置都未達品質預期。第二輪用相同判定條件執行五組，視覺測具的請求只附圖片、來源索引和工具識別，並交錯兩種配置的送出順序。原版與候選完整品質都為 0／5，兩邊都能回傳來源別名。候選答對指定工具 5／5，原版為 3／5。這五組視覺測具的實際輸入 tokens 分別合計 2,802 與 1,296。兩種配置均未通過整體視覺驗收，這些計數保留為測具觀測。見 `discovery-vision-native.json` 與 `discovery-vision-paired.json`。

以同一圖樣交給 RapidOCR 做獨立可讀性檢查。五個中央代碼均讀到，五個角落代碼讀到四個。即使是 OCR 讀到兩欄的案例，本機模型也未交付正確的視覺文字。候選的逐像素等值已驗證，語意辨識仍待合適的視覺模型和工作流案例驗收。見 `discovery-vision-ocr-control.json`。

## LLM-03 已結算 Run 的模型路由報告

`efficiency inspect --model-routing` 與 MCP `efficiency_inspect` 的 `model_routing` 讀取獨立期待值及已存在的 Run。比較核對同一流程合約、實際輸入與設定、完成的原始領取與各次已結算模型回執。直接、分級、升級可共用已觀測的案例證據，同一路由內按請求去重。只將達到獨立期待值及交付狀態的結果列為合格。升級前的失敗請求仍計入用量；合格數為零時，每合格交付成本為空。模型 tokens 與已結算費用各列，這些本機測具的金額皆為零。

受控模型透過兩個隔離測試用已安裝工作流處理三組相同案例。測具中較高用量的直接路由達標 3／3，較低用量的直接路由達標 1／3。分級重算用三次請求達標 3／3，升級重算用五次請求達標 3／3，包含達到輸出上限而失敗的一次請求。CLI、MCP 和 Service 的查詢均讀回同一份比較。改動已保存的用量回執或交換案例對應的 Run 會被拒絕。實際本機模型的字幕比較見前文，這組證據驗證正式入口和收據核對。見 `model-routing-formal-final.xml` 與 `model-routing-observed-report.json`。

以 `tools/release.py --candidate workflow-efficiency-audit-stage4c-model-routing` 建置並通過 APSM strict。五份 ZIP 的 CRC 與 SHA-256、20 項 wheel 來源副本及兩份 MCP 指南一致。54 項關聯候選回歸通過、零跳過。直接載入候選 wheel 後，可用同一回執重算各路由的請求及合格交付。見 `model-routing-related-package.xml`、`model-routing-package-audit.json` 與 `model-routing-wheel-replay.json`。

補充輪由候選 wheel 執行兩個隔離工作流及正式路由查詢，實際派送收據、失敗請求和 CLI／MCP 對照均通過。見 `model-routing-wheel-smoke.json`。

原程序的擴大回歸已完成，127 項通過。此輪選取非原生模型回歸，另有 16 項原生模型測具未納入選取。原生實機結果見各對應案例。見 `model-routing-package.xml`。

### 依使用者指示暫置的驗收

Gemma 運行逐筆與合批字幕各有一組未過，保留五組對照及兩個失敗案例。視覺驗收的兩種配置均為 0／5，保留圖樣、期待答案與已觀測結果。後續重測仍使用相同品質門檻，另記錄可用模型、任務或配置。這兩項保留失敗狀態，其他已有前置證據的 Stage 4D 工作可接續。

實機固定複製的原生模型等值對照，以及工具回填後只允許輸出例外代碼的格式條件，也各保留未通過狀態。見前文的 [Graph 等值對照](#graph-判定無模型工作與確定性對照) 及 [工具診斷與必要回填欄位](#工具診斷與必要回填欄位)。
