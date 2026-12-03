# 動態工作流工具驗證紀錄

## Stage 0　基線

2026-12-03 開始驗證。基線來源為 `fc1f8e8d026a16a659e3910c6d67b9a56b87842b`，測試直接載入目前工作樹的底座來源。工作樹原有 Studio／n8n 修改隨工作樹保留。底座鎖檔 SHA-256 為 `6ea9cef36690bf232bfd3b6e0d662092f2b941c02879967f28a207f8bd95eeec`，`uv lock --check --offline --project flow_base` 通過。

| 範圍 | 已查證結果 | 證據及待驗 |
| --- | --- | --- |
| 參考 MCP Client | Python SDK 2.3.0。stdio `auto` 協商 `2026-07-28`，`legacy` 協商 `2025-11-25`。兩者 57 個工具，定義與順序雜湊均為 `b6e13004b08aeb08b3ae56afc57dc8c47e36cc69e69b720dd23128b326f0b23d`。 | `dist/dynamic-workflow-tools/stage0/reference-receipt.json`。目前工具清單能力未宣告 `listChanged`，故通知留待 Stage 3。 |
| Codex | 本機 CLI `0.147.0`。同版 App Server 的實驗性 schema 含 `dynamicTools`、`item/agentMessage/delta` 與 `thread/tokenUsage/updated`。 | Schema bundle SHA-256 `babfd5c98cd978dd858b4762cdfbc9fba941e1a0e4053de0050e4082ae1f075a`。工具回呼、宿主實際 MCP 協商、原生載入及用量均待實測。 |
| Claude Code | 本機 `2.1.252`，命令說明列有 stdio 設定能力。 | 已查本機 CLI。實際 MCP client runtime、通知及模型可見定義以實機記錄為準。 |
| 檔案複製 | 從既有候選包取同一份公開工作流，在隔離工作區對照 CLI 與 MCP 預檢。以 MCP 入列、CLI Worker 執行，原 MCP 工具連線關閉後由新連線查回同一 Run。成果與輸入 SHA-256 一致。SQLite v010 `quick_check=ok`。 | Stage 0 `baseline_probe.py` 與 `reference-receipt.json`，工作區放在 C 槽授權暫存空間。 |
| 受管正式入口、用量與遷移 | C 槽隔離回歸 85 項通過、零跳過。 | `dist/dynamic-workflow-tools/stage0/c-drive-junit.xml`，涵蓋服務、MCP、CLI、佇列、遷移備份回復、正式案件與 Codex 用量。 |

Stage 0 通過本機回歸。環境使用 `flow_base` 現有 CPython 3.12.11、已安裝 MCP 測試依賴和專案鎖檔。首輪 uv 內建快取目錄拒絕寫入，後續改用隔離的工作區快取。E 槽首輪留存於 `baseline-junit.xml`，包含等待逾時及 Stage 1 寫入期間的混版子程序。C 槽的 85 項基線完成於 Stage 1 寫入起始前。E 槽另外定向重跑正式案件及用量 25 項通過。

預設整合以固定工具清單與動態搜尋為準。具名 MCP 清單、受管追加與外部用量量測在開發期按明示設定驗證。基線保留的兩個協商版本各有獨立探測。實機模型呼叫、費用及快取改善目前皆為未知。

## Stage 1　工具契約與清冊

| 驗收 | 實際結果與證據 |
| --- | --- |
| 既有 MCP 與底座回歸 | Windows 的 `stage1/windows-junit.xml` 100 項通過。`stage1/windows-catalog-final-junit.xml` 27 項通過，補含跨程序 CAS 與錯誤目錄。兩份逐案去重共 121 項，零跳過。 |
| WSL 鎖定環境 | `stage1/wsl-junit.xml` 31 項通過、零跳過。含實際 Graph 建置／安裝、遷移備份、跨程序管控。缺 Studio 的首輪 2 項失敗保留於 `stage1/wsl-first-log.txt`，補齊 Studio 隔離依賴後重驗通過。 |
| 跨平台契約 | `stage1/windows-preview.json` 與 `stage1/wsl-preview.json` 的完整預覽一致。`ai_flow02@0.2.4` 合約 SHA-256 為 `902ff934b8c8de7ee7e8395bad2300be88cb3d5c7c00e5e047226379d0b0058c`。兩個平台的專項測試各執行 20 次 manifest 鍵序變更。 |
| 清冊狀態 | 標準 MCP Client 在同一 stdio 連線讀到 CLI 啟用與停用，固定工具定義不變。損毀套件、舊版、跨工作區及失效游標有拒絕測例。SQLite v011 的 v010 備份已回復到獨立庫並確認完整性。 |
| 格式及診斷 | 本次來源的定向 Ruff 通過。錯誤目錄首輪缺三筆必要證據欄位，失敗收據保留於 `windows-first-errors-junit.xml`，修正後通過。 |

Windows 以 `uv run --locked --no-sync --offline` 使用已有底座虛擬環境。WSL 依兩份鎖檔在新建的候選目錄離線同步，腳本與上述收據均在 `dist/dynamic-workflow-tools/stage1/`。目前已開放 `workflow-tools preview/list/enable/disable/remove` 及 opt-in 的 `mcp-stdio --workflow-tools` 探索入口。會話內預檢、提交、派送與具名清單實機驗收從 Stage 2 接續。

## Stage 2　共用預檢、授權與入列

Windows C 槽 95 項及乾淨 WSL 63 項通過，皆零跳過。收據為 `dist/dynamic-workflow-tools/stage2/windows-junit.xml` 與 `wsl-junit.xml`。Windows 的 16 筆警告均為原宿主派送測試的 `record_property` 與 JUnit `xunit2` 格式相容性。兩份 Windows 早輪結果留存，修正工作區路徑呼叫參數、原始收據查詢及正式正例輸入後重跑。

- CLI、MCP 及共用 Service 路徑的計畫、提交、重送與產物一致。同一案件從不同原生事件續查原收據。明示重做建立新執行識別，偽報重做被拒絕。
- 曝光狀態在入列、佇列領取與 Graph 對外領取前核對。測到撤權與素材異動使尚未派送的工作終止且沒有 Run ID。已完成的驗收成果可沿原收據查回。
- 正式案件的待驗收時點沒有成果連結，通過後只發布同案產物。Graph 請求的內部續作欄位及工作區私人路徑被拒絕。

## Stage 3　Dynamic MCP 與兩個宿主

Windows 與乾淨 WSL 各 30 項通過，零跳過。`dist/dynamic-workflow-tools/stage3/windows-junit.xml`、`wsl-junit.xml` 及主機收據可回查。現有固定入口仍可用。具名清單快照在 `2026-07-28` 訂閱與 `2025-11-25` 連線通知下均會刷新。預檢、提交及狀態變動不產生清單通知。主動重讀會看到停用後的最新清單。

| 宿主 | 實際驗收 |
| --- | --- |
| Claude Code 2.1.252／Windows | 真實 CLI 搭配斷開公網的本機模型替身，四輪執行搜尋、預檢、提交及串流回覆。Worker 確認同一執行收據的複製成果。`claude-loopback-receipt.json` 與 `claude-loopback-events.json`。模型選擇品質與供應商快取數字仍待實測。 |
| Codex App Server 0.147.0／WSL | 官方 npm Linux 套件完整性與 registry SHA-512 一致。斷網、隔離本機狀態，以原生 `mcpServerStatus/list` 和 `mcpServer/tool/call` 完成共用入口的查找、預檢、入列、查回及成果比對。`codex-wsl-probe.log`、`codex-wsl-receipt.json`。沒有模型請求。 |
| Codex App Server／Windows | 首輪私人狀態目錄不可寫，改用獨立 SQLite 目錄後原生握手仍逾時。三次紀錄留存。Windows 的 Python 參考 Client 已驗證兩個 MCP 協定，Windows 原生 App Server 路徑仍待單獨診斷。 |

取得 Windows 與 WSL 的具名工作流 Profile 證據，並在兩個真實宿主各完成一條固定 MCP 路徑。追加式載入與會話快照進入 Stage 4。單獨開啟具名 Profile 的現成 Desktop 顯示與廠商模型提示內容仍需對應證據。

## Stage 4　會話快照與追加式工具定義

最新 Windows 與乾淨 WSL 各 52 項通過、零跳過。收據在 `dist/dynamic-workflow-tools/stage4/`，涵蓋 SQLite v012、完整底座預檢與入列、兩代 MCP 通知及錯誤目錄。

- `WorkflowService.prompt_tool_loader` 對受控的 OpenAI Responses 與 Anthropic Messages 產生追加請求。兩種投影均逐項核對原工具順序、歷史內容、追加順序與串流設定。未知宿主走固定 MCP。
- 同一附加命令重送沿已存序列。觀察到未對帳的原請求會阻擋下一筆追加。快照續接核對工作區、宿主、續接憑據與序列，會話換代保留原紀錄。
- 工具在送出模型請求前停用時，未送出的項目辦理拒絕。修改已送出的歷史內容會產生固定入口的回退結果。正式工作流仍在執行邊界重驗。
- 供應商適配以捕獲請求與合成回執驗證。真實 OpenAI／Anthropic 模型對話與快取收益另等實際量測證據。
- 依官方契約補驗兩種退回條件。OpenAI Responses 的 `text.format` 變更會影響前綴，原快照拒絕追加。Anthropic 的助理答覆、待工具結果及暫停的工具回合均擋下追加。退回前先核對未結清的請求，未寫入待送出的工具定義。Windows 定向回歸 42 項通過，見 `dist/dynamic-workflow-tools/stage7/windows-r2-prefix-focused-source.xml`。 [OpenAI 前綴指引](https://developers.openai.com/api/docs/guides/keep-prefix-unchanged) · [Anthropic 會話中工具變更](https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages)

## Stage 5　Prompt Cache 用量與比較

Windows 與乾淨 WSL 各 82 項通過、零跳過。收據在 `dist/dynamic-workflow-tools/stage5/`，涵蓋兩家供應商用量口徑、遷移、控制面收據、缺值與重複資料。模型請求結束後的用量可沿確定的會話、快照與實際供應商請求參照登錄。診斷不含原提示、工具參數及供應商原始識別。冷／熱與長／短對話樣本分層，失敗樣本保留於總數與費用計算。

以 CLI 重算兩份各 30 組 A/B/C 合成資料。`openai_responses-synthetic-recomputed.json` 與 `anthropic_messages-synthetic-recomputed.json` 都產生 `adopt_default=false`。合成案例已驗證命中率、首字延遲、配對區間、用量覆蓋率及採用門檻的計算，真實供應商快取結果與帳單仍為未知。

## Stage 6　Windows 整庫通過，跨平台驗收待補

- 候選 `dynamic-workflow-tools-stage6-final` 全包 SHA-256 為 `6a191823db9490799c96b888c5843274ecf2198c9417f9b4c0ea3cf165f362c0`，已核對 21 個受影響的 Python 來源與 wheel。Windows 的候選 manifest、安裝、重啟、改版確認、升級及回退已通過，見 `dist/dynamic-workflow-tools/stage6/windows-installed-product.json`。
- 合成 250 筆清冊、每頁 25 筆、5 次熱身後 50 次查詢。Windows p95 從 2122.95 ms 降為 199.77 ms，WSL p95 為 44.35 ms。先以 SQLite 登錄與套件更新世代綁定游標，再查驗本頁要回傳的候選。保留中間版 333.66 ms 及全部原始樣本，Windows 達標餘裕約 0.23 ms。
- Windows 額外的具名工具實裝冒煙在初次清冊讀取遇到 `DB_BUSY`。已修正首次回傳備用清單時的通知基線，使後續清冊恢復仍會通知。針對此修正的測試和新的候選重建正在執行。
- Windows 與 WSL 的完整測試均已啟動。環境特定失敗保留原始紀錄並逐案對帳。WSL 媒體前一輪使用 LGPL build，缺 `libx264`，以已核對 digest 的 GPL build 定向重跑。付費快取實測仍未執行。
- WSL 整庫中途出現連續錯誤。補驗時 `mktemp /tmp/...` 回報唯讀檔案系統，`/usr/bin/awk` 也回報 I/O 錯誤，所示可用磁碟與 inode 仍充足。需待 WSL 檔案系統恢復後再跑完整驗收，原回歸和輸出保留。Windows 原生具名通知追加回歸中，定向三項首輪 2 項通過，現代通知一項在高負載下逾時，仍待對帳。
- WSL 底座首輪已終止。收據記錄 3 項失敗與大量 setup／teardown 錯誤，並有明確的 `Errno 30`。掛載表顯示 `/dev/sdd` 處於 `emergency_ro`，讀取 `/bin/dmesg` 也回報 I/O 錯誤。WSL 的 Studio 測試未能建立暫存區。針對媒體案例改用 GPL FFmpeg 和已驗證可寫的 `/dev/shm`，該程序仍以 `-7` 結束。保留 `wsl-flow-base.xml`、`wsl-studio.log` 及 `wsl-media-recovery.xml`，整庫未放行。
- 修正後重建 `dynamic-workflow-tools-r1`，整包指紋為 `6b0257615262fc6edb1e0a7953770dc453ac30a8a0bd8ee8a39d22c8c9c9081a`。Windows 已確認候選 manifest、準備、重啟、改版確認及升級套用。升級後原 Run 的唯讀查驗未通過，原始日誌為 `rk-installed-548f6950/upgraded-history.err`。同一隔離安裝的具名冒煙另行執行。閱讀本節的效能與前一版收據時，請沿原候選指紋查閱。
- WSL 已從掛載表確認 `emergency_ro`。標準暫存區無法建立目錄，改用可寫的 `/dev/shm` 後，媒體測試的 FFmpeg 仍以 `-7` 結束。發行版復原前，保留原始整庫與媒體日誌，不以重跑次數取代有效驗收。
- Windows r1 隔離安裝的 SQLite 快照診斷連續三次成功，耗時 1.05、0.77、0.98 秒。這三次只核對快照讀取，原 Run 資料與具名工具端到端結果仍需各自重驗。
- Windows r1 同一隔離安裝的具名冒煙重驗通過。協定 `2026-07-28`，預檢第一筆就緒，具名與通用提交取得同一收據，Worker 執行成功並比對複製產物。見 `dist/dynamic-workflow-tools/stage6/windows-r1-installed-dynamic-tool.json` 與 `windows-r1-installed-dynamic-tool-preflight.json`。整包升級後回讀原歷史是另一項驗收，另行重跑。
- 使用者清理磁碟後要求重驗。原 `OpenClawGateway` 仍在 `getpwnam`、`getpwuid` 及 `UtilInitGroups` 回報 I/O 錯誤，WSL 建立程序失敗。另以 E 槽隔離 Ubuntu 發行版準備重驗。
- Windows r1 在磁碟清理後重跑整包驗收通過。`windows-r1-retest-product.json` 記錄原 Run、原草稿版次及成果 SHA-256 在升級後可核對，並驗證失效範圍拒絕及正確範圍回退。和具名冒煙收據綁定的候選均為 `6b0257615262fc6edb1e0a7953770dc453ac30a8a0bd8ee8a39d22c8c9c9081a`。
- 依使用者指示，本輪只做 Windows 驗收。E 槽的隔離 Ubuntu 已匯入，暫存檔建立與 Python 啟動檢查通過；WSL 的產品測試和整庫回歸列為後續待測。

- Windows r1 的 49 項重點回歸全數通過。範圍含新版訂閱、舊版通知、暫用清冊後補通知、登錄與呼叫、快取與快照、執行佇列及遷移。收據為 `windows-r1-retest-focused.xml`。`windows-r1-wheel-source-match.json` 核對 21 個底座修改來源與候選 wheel 一致。整庫重驗另以 r1 收據記錄。
- Windows r1 在前一輪底座與 Studio 整庫同時執行時，250 筆清冊的 p95 為 224.94 ms，未達 200 ms 門檻。原始樣本見 `windows-r1-retest-catalog-performance.json`，待整庫結束後以同一候選重新量測。
- 磁碟清理前啟動的 Studio 首輪為 595 通過、20 失敗，保留 `windows-studio.xml`。部分失敗的子程序走開發庫 `flow_base/.venv`；該環境實讀 FileLock 3.32.7。r1 整庫重跑明確指定獨立的底座與 Studio Python，兩個環境實讀 FileLock 4.3.2。首輪結果保留，最後以同候選重驗收據判定。
- 前一輪底座整庫在磁碟清理前已出現失敗，且使用較早候選。保留 `windows-flow-base-pre-retest-preserved.log` 後結束該批次。舊底座與 Studio 都結束後，Windows r1 以整包安裝的 Python 重新量測，250 筆清冊 p50 為 157.87 ms，p95 為 176.90 ms，通過 200 ms 門檻。原始樣本見 `windows-r1-serial-catalog-performance.json`。同一候選的底座與 Studio 整庫驗收在效能量測後順序啟動。
- Ruff 0.17.6 的全庫 lint 與 Studio lint 通過，198 個 Studio 檔與 17 個動態工具相關 Python 檔通過格式檢查。見 `dist/dynamic-workflow-tools/stage6/windows-r1-ruff.log`。
- Windows Codex 的隔離診斷將 MCP 設定清空，桌面與 npm 版 App Server 的最小 `initialize` 都未取得回覆。npm 版改用本機 WebSocket 亦未開始監聽。stderr 顯示本機暫存別名的存取被拒，仍無足夠證據確認逾時根因。見 `dist/dynamic-workflow-tools/stage7/windows-codex-diagnostic/`。
- Windows npm 原生 Codex CLI 0.147.0 的 `exec` 對照在工作區沙箱內兩次明確回報 App Server Client 初始化遭拒。對同一個隔離測試使用單次執行授權後，原生 CLI 能啟動並列出 MCP 工具。限定六個合成測試工具的同指紋候選完成搜尋、描述、預檢、提交、狀態及成果讀取，執行實際 Worker 並比對成果位元。模型流量僅至本機替身，CLI 回傳完成的文字與工具事件。見 `dist/dynamic-workflow-tools/stage7/windows-codex-diagnostic/exec-allowlisted/`。
- Windows 獨立 Codex App Server 0.147.0 的本機 WebSocket 與 stdio 均通過 `initialize`、`thread/start`、`turn/start`。兩次各在同一會話完成六個 MCP 工具及實際 Worker，檔案位元相符，各收到 3 筆不同時間抵達的 `item/agentMessage/delta` 並重組完整文字。收據在 `dist/dynamic-workflow-tools/stage7/windows-codex-diagnostic/approved-websocket-stream-envelope/receipt.json` 及 `approved-stdio-stream-configured/receipt.json`。隔離設定停用其他 MCP、插件及鉤子，模型採本機替身。較早的逾時及測試工具解析失敗紀錄仍保留。
- Windows r1 底座與流程整庫 1,325 項通過、零失敗、52 項跳過。跳過條件為 POSIX 24 項、需另啟本機模型 17 項、選配 Torch 8 項、選配 Data Adapter 3 項。同一批次的 Studio 615 項全數通過，零跳過。兩套 JUnit 位於 `dist/dynamic-workflow-tools/stage6/`，以 `windows-r1-suite-summary.json` 核對候選指紋、案例數及零退出碼。

### Windows r1 驗收對照

以下收據以 Windows 為本輪範圍。r1 底座與 Studio 整庫均已通過，原生 Codex CLI 與 Claude Code 均完成固定 MCP。獨立 Windows Codex App Server 已以本機 WebSocket 與 stdio 完成固定 MCP 與文字串流。r1 WSL 依使用者指示延期。

| 驗收 | Windows r1 證據 | 判定範圍 |
| --- | --- | --- |
| AC-01 | `windows-r1-retest-focused.xml` 的合約測例對同一已安裝輸入重排行序 20 次，核對契約、來源與曝光。 | r1 Windows 通過。跨平台沿 Stage 1 的相同契約收據，r1 WSL 重驗延期。 |
| AC-02 | `windows-r1-installed-dynamic-tool.json` 核對 MCP 具名與通用提交的同一收據及複製成果。Claude Code 與 Codex CLI 均有 Windows 本機模型替身的原生 MCP 收據，後者亦沿 `execution_id` 查回狀態及產物。 | r1 Windows 參考 Client、CLI、Codex CLI 與 Claude Code 的固定 MCP 具實測證據。 |
| AC-03 | `windows-r1-retest-focused.xml` 涵蓋新版訂閱、舊版通知、暫用清冊後通知、具名異動及漏通知後重新發現。 | r1 Windows 定向回歸通過。 |
| AC-04 | 同一收據驗證 OpenAI 與 Anthropic 受管請求的歷史及固定定義保留、追加順序、接續與回退。 | 受管請求以模擬證據驗證。供應商實機追加與效能採用維持選配。 |
| AC-05 | 定向回歸驗證撤權先於領取時無 Run。`windows-r1-retest-claim-revocation.xml` 驗證領取先於撤權時，原 Worker 重送回原領取收據，替代 Worker 無法重新領取。 | 排隊領取前後兩種順序已重驗。外送回執失聯以宿主派送回歸另查。 |
| AC-06 | `windows-r1-retest-focused.xml` 涵蓋兩程序同一提交及提交與 Run 關聯前後中斷。Windows Codex App Server 另以本機 TCP 中繼在逐段回覆期間強制斷線。Worker 在原連線關閉後領取工作，新會話重送回原收據識別及完成狀態，SQLite 確認僅一筆入列與一筆執行，成果位元相符。 | 見 `dist/dynamic-workflow-tools/stage7/windows-codex-diagnostic/approved-disconnect-replay-final/receipt.json`。正式成果範圍另依案件驗收。 |
| AC-07 | `windows-r1-retest-product.json` 核對舊 Run、草稿版次、產物指紋及失效升級範圍。原範圍套用並回退成功。 | r1 Windows 整包驗收通過。 |
| AC-08 | 定向回歸驗證兩種供應商用量口徑、缺值、觀測重複及遮罩。Stage 5 合成 A/B/C 保留原收據及 `adopt_default=false`。 | r1 Windows 計量回歸通過。實際供應商用量與帳單待授權。 |
| AC-09 | Windows 兩個原生 CLI 各 11 次模型請求，停用時拒絕舊預檢，原成果可查，恢復後重新發現工具。另以相同 SHA-256 的測試流程包從 `0.2.4` 更新至 `0.2.5`。兩宿主在同一會話拒絕舊提交，保留既有成果，待新版明確啟用後重新探索、預檢並成功執行。各宿主的固定工具定義在個別 14 次換版往返中一致。SQLite 各為兩筆合規入列，新舊成果皆和輸入位元相符。定向 Graph 在驗收前無成果，通過後發布同案件產物。 | CLI 換版見 `dist/dynamic-workflow-tools/stage7/windows-r1-live-version-upgrade.json`。Claude Code 取得部分訊息事件。Codex App Server 的本機 WebSocket、stdio 各收到 3 段文字通知，其順序與完整文字均可核對。r1 WSL 驗收延期。 |

## Stage 7　候選文件與操作驗收

README、MCP 操作與維護文件已補上雙宿主連線、啟停、續查、具名通知、受管追加、回退及 Prompt Cache 的觀測限制。已檢查 35 個原始碼文件連結，整包沿用發行入口產生的 README 與導覽。

`dist/dynamic-workflow-tools/stage7/r1-docs-candidate/` 為僅更新操作指南的本機候選，工作區整包 SHA-256 為 `3e9825c5693ef53319965d07b1d69da15fd670d0ef0be434d5d040fa3ef204b1`。和 Windows r1 受測整包逐項比對，117 個封裝項目完全相同，唯一差異是 `RoutineKeel/flow_base/mcp-local.md`。發行清單、兩個內附工作流、指南的五個連結及 TOML／JSON 設定一致性均已核對，見同階段的 `windows-r1-docs-package.json`。

Windows 以同指紋候選完成離線準備、重啟、草稿回讀、Studio 串流、既有 Run 與成果遷移及回退。安裝版核對了 `mcp-stdio` 與 `workflow-tools` 的 CLI 選項，實跑固定探索、具名提交、快取診斷、停用及同一執行識別續查。Claude Code 使用本機模型替身重驗四輪。依序見 `windows-r1-docs-installed-product.json`、`windows-r1-docs-installed-smoke.json`、`windows-r1-docs-cli-examples.json` 與 `windows-claude/claude-loopback-receipt.json`。WSL 整庫及 Windows 原生 Codex 實機仍依 Stage 6 紀錄判定。

納入 Windows 原生 Codex CLI 的驗收資訊後，新候選位於 `dist/dynamic-workflow-tools/stage7/r1-dual-host-docs-candidate/`，整包 SHA-256 為 `18a047f466bc90638af89a929867f0bbc894f1157a0846c743fc57c67cc33665`。相對於受測 r1 仍只有 MCP 指南一項差異。新版已重新驗證發行清單、五個包內連結、兩份宿主設定等價、離線啟用、升級回退及具名 MCP。收據為 `windows-r1-dual-host-docs-package.json`、`windows-r1-dual-host-docs-installed.json` 與 `windows-r1-dual-host-docs-installed-smoke.json`。

`windows-r1-dual-host-acceptance.json` 將兩個原生 CLI 的實測執行識別、11 次往返及各宿主固定工具定義的指紋綁到新版候選。模型以本機替身回應。RoutineKeel 的工具清冊、SQLite 佇列、Worker 與成果回讀均為已安裝的實際程式。

已將 Windows App Server 的兩種串流傳輸寫入安裝指南。最新本機候選位於 `dist/dynamic-workflow-tools/stage7/r1-windows-verified-candidate/`，整包 SHA-256 為 `ebd89b08f72e562019be5c6b1598a46345e33a3a5be18d6827c910629537529c`。相對於兩種傳輸受測整包仍只有 MCP 指南更新。新包重驗了離線安裝、重啟、舊版遷移與回退、具名工具提交和成果比對。見 `windows-r1-streams-package.json`、`windows-r1-streams-installed.json` 與 `windows-r1-streams-installed-smoke.json`。

本機 Windows 候選可供驗收。跨平台矩陣仍需 r1 WSL 複驗。供應商真實快取改善尚未量測，預設沿固定探索，受管追加維持選配。

受管追加修正候選 `dist/candidate-dynamic-workflow-tools-r2/release/` 的工作區 SHA-256 為 `588fc6e435f43acd3c873c9e2fe94accff1f47d2803f89a6f119ab064ecd9cb7`。與前一個完整 Windows 受測候選比對，底座 wheel 內三個模組與 `RECORD` 更新，其他 wheel 內容與產品依賴鎖一致。發行清單、離線安裝、重啟、升級與回退、具名 MCP 及受管追加全通過。42 項相關來源測例通過。見本階段的 `windows-r2-prefix-diff.json`、`windows-r2-prefix-focused-source.xml`、`windows-r2-prefix-installed-product.json`、`windows-r2-prefix-installed-named.json` 及 `windows-r2-prefix-installed-managed.json`。前兩次離線準備的 Windows 路徑或快取錯誤仍有原始日誌。最終候選的 Windows 與 WSL 整庫依放行階段一起重驗。

同一份 r2 安裝版已補驗兩個原生宿主。Windows Codex App Server 經 stdio 完成六次實際 MCP 呼叫、Worker 與成果位元比對，收到三段分開抵達的文字。Windows Claude Code 完成 14 次模型往返，同會話換版後拒絕舊提交並成功執行新版。兩者的模型流量均用本機替身。見 `dist/dynamic-workflow-tools/stage7/windows-r2-dual-host-smoke.json`。

`dist/dynamic-workflow-tools/stage7/r2-final-release-pin.json` 綁定 r2 整包、含 1,026 個檔案的來源快照及字幕測例依賴。Windows 的 `source-windows.ps1 -ReleasePin <檔案> -CheckOnly` 已核對候選雜湊及目前工作樹。`retest-clean-wsl.sh test <檔案>` 會從快照解包測試來源，再核對複製後的候選 ZIP。已在 Git for Windows 做 Bash 語法檢查，並確認不同的來源目錄會被拒絕。

Windows 初輪以 E 槽當測試暫存區，前 5% 耗時超過此前的 C 槽紀錄，並出現一個失敗標記。該程序已結束，保留 `stage6/windows-r2-final-flow-base.log`。初輪未產出 JUnit，該失敗的細節仍待查。之後以同一候選和測試清單啟動 C 槽批次，已依使用者指示停止並確認測試程序均已結束。保留 `stage6/windows-r2-final-c-flow-base.log`。依使用者指示，完整 Windows／WSL 整庫在最終放行時再驗一次。
