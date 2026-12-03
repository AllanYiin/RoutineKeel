<p align="center">
  <img src="assets/routinekeel-logo.png" alt="RoutineKeel Logo" width="720">
</p>

# RoutineKeel

**在熟悉的桌面對話裡，把經常做的事整理成可以重複執行、驗收與改善的本機工作流。**

## 從一句話開始

| 想做的事 | 可以這樣說 | 接下來會看到什麼 |
| --- | --- | --- |
| 建立工作流 | 「每次交付都需要原文和大寫版本，最後讓我看一次。」 | Studio 問清必要條件並展示流程、工具選擇及驗收例子。你確認送交後，底座完成綁定與試做，通過後交付可執行版本。 |
| 執行工作流 | 「用剛定稿的流程處理這份檔案。」 | 宿主顯示輸入、可用工具與交付項目。在關鍵節點需要你決定時，直接在原對話回覆。 |
| 改善工作流 | 「這次交付的大小寫不對，請根據這個成果修正流程。」 | 先記錄這次的回饋，再比較新版和舊版。看過比較結果後，可以採用新版或保留原版。 |

在宿主對話完成設計、確認和執行。收到工作流版本後，可直接指定版本執行。如果原先請求包含安裝，底座會接續安裝，完成後列在正式工作流清單。設計整併目前隨本機開發候選驗證。[對話操作](flow_base/docs/user-guide.md) · [宿主驗證紀錄](docs/specs/workflow-design-finalization/verification.md)

同一組勾稽或文字校閱步驟，可用具版本的 Pattern 帶進新的工作流。換一個宿主或工具時，先查看可用 Adapter 與試做證據，再確認採用。[Pack、Pattern 與跨環境綁定](docs/specs/domain-packs.md)

## RoutineKeel 概覽

一位老師把課程影片轉成字幕，可能已經整理好一整套方法：準備工具、抽取音訊、辨識語音、檢查時間軸，再交給人校對。真正難的往往是把這套方法交給別人重複使用。換一台電腦，安裝方式可能不同；處理到一半失敗，使用者不知道卡在哪一步；檔案產生了，也不確定是不是可以直接交付的版本。

RoutineKeel 想解決的是這段「從作者的方法到他人能穩定使用」的距離。作者把任務做成獨立流程；使用者下載需要的流程，在自己的電腦上執行，查看進度、紀錄與成果。共用底座處理啟動、環境準備、執行紀錄和結果管理，讓作者能專注在自己的內容與判斷規則。

這個方向對教師與學員、研究者與協作者，以及需要把固定工作交給非技術同事的小團隊都有價值。RoutineKeel 尤其適合處理本機檔案、需要較長時間或大型模型、成果還要經人確認的任務。所需工具與資源準備好後，流程可在本機執行；首次安裝或下載模型通常仍需要網路。

名字中的 **Routine** 是日常反覆發生的任務，**Keel** 是讓船身穩定的龍骨。我們希望它像船底的支撐，讓每次執行都有清楚的步驟與可追查的紀錄。

## 使用方式

以字幕工作為例，可以先在 Studio 設計語音辨識、時間軸整理與真人校閱，再依使用環境為各步選擇工具。

| 你在意的事情 | RoutineKeel 的做法 |
| --- | --- |
| 換電腦就得重新摸索安裝 | 提供 Windows、macOS、Linux 啟動入口，檢查環境並準備流程所需工具；實際可用性仍受電腦與系統政策影響 |
| 不知道工作進行到哪裡 | 顯示流程與步驟事件；有可計算總量時才顯示進度百分比 |
| 失敗後只看到難懂的錯誤 | 保存每次執行的識別碼、事件與診斷資訊，方便查出停在哪一步並尋求協助 |
| 重跑會不會浪費時間或弄亂成果 | 符合條件時重用已驗證的步驟結果；已完成的正式成果與本次執行紀錄分開管理 |
| 找不到輸出，或不清楚能否交付 | 每個流程有自己的 `outputs/`；例如字幕流程會標示仍需人工確認的結果 |
| 不清楚 AI 用量 | 分開顯示流程直接呼叫 API 的用量與可取得的 Codex Session 用量；無法取得時明確標示 |

這個專案仍在完善底座的可靠性。現有流程已具備執行紀錄、診斷、快取和部分恢復能力；**不保證任何中斷都能自動接續、任何錯誤都能判定根因，或任何電腦都能免設定執行**。目前的驗證範圍與待解問題見下方的版本說明。

對外專案與根資料夾名稱為 **RoutineKeel**；內部共用底座叫 **flow_base**。一般使用者可從下方的「第一次使用」開始，不需要閱讀原始碼。

## 第一次使用

### 安裝前置條件（Prerequisites）

完整候選包提供 Studio 與底座。第一次解壓時，`workflows/` 為空。接好本機工作區後，在桌面對話說明任務即可建立可續編的訪談。宿主可用專案、工作或執行編號接回上次進度。[對話操作說明](workflow_studio/docs/host-conversation.md)

工作流的設計、改版與工具補強都使用應用程式隨附的交付技能。宿主先取得入口指引，再依目前階段讀取所需規則，無須另行安裝技能。[宿主載入方式](workflow_studio/docs/host-conversation.md#內建交付指引)

整合版使用 `RoutineKeel-workspace-*.zip`。從對應版本的 **Assets** 下載完整 ZIP，用 `SHA256SUMS` 核對後解壓，即可取得 `RoutineKeel/` 工作區。正式發行以 Releases 為準，整包內的 README 和啟動收據可核對安裝版本。[前往 Releases](https://github.com/AllanYiin/RoutineKeel/releases)

整包啟動器依包內的 `product-requirements.txt` 準備鎖定相依。首次下載需要連線，已有齊備快取的工作區可以離線準備。

候選包的驗收結果以對應版本的收據為準。要升級舊工作區，先用啟動器取得預覽及當次範圍。 [支援範圍](flow_base/docs/known-issues.md) · [升級與回復](flow_base/docs/user-guide.md#升級舊工作區)

### 快速開始

1. 在 `RoutineKeel/` 根目錄開啟下表入口，準備 Studio 與底座共用的 Python 環境。
2. 在宿主對話建立工作流，或開啟已安裝的流程。流程所需的設定、工具及模型依該包指引準備。
3. 建立流程或匯入另行取得的流程圖分享包，再依提示確認工具、輸入與執行計畫。

| 電腦 | 啟動方式 |
| --- | --- |
| Windows | 雙擊根目錄的 `run_app.bat` |
| macOS | 開啟根目錄的 `run_app.command`，依系統提示允許執行 |
| Linux | 在根目錄執行 `sh start.sh` |

入口會在必要時準備 uv 與 Python，不需要先手動建立 `.venv`。macOS／Linux 在尚無 uv 時需要系統提供 curl 或 wget，以及 unzip；組織管理政策仍可能限制安裝。

本機候選版的日常入口是桌面宿主對話。初次連線、查看品質結果和最後操作走查見[對話使用指南](flow_base/docs/user-guide.md)。

也可以開啟 `flow_base` 內的入口，從共用入口選擇不同流程。自然語言入口支援已宣告的常用說法，不保證能理解任何自由描述；在 Codex 中使用時，Agent 應先讀取目標流程的 `AGENTS.md`，再透過底座執行。

若要由 Codex 的本機 MCP 提交工作，先另外開啟 `flow_base/queue_worker.bat`（Windows）、`queue_worker.command`（macOS）或 `queue_worker.sh`（Linux），再依 [MCP 本機設定](flow_base/docs/mcp-local.md) 連線。MCP 提交會立即回 `execution_id`，關閉 Codex 後仍可用同一 ID 查進度與成果。Worker 啟動前，工作會維持排隊。

若要在 Codex 或 Claude Code 探索管理者已啟用的工作流，使用 `mcp-stdio --workflow-tools`。此模式可在同一對話查找新啟用的流程，預檢後再提交。可選的具名模式、宿主設定及關閉方式見 [工作流工具探索](flow_base/docs/mcp-local.md#探索已啟用的工作流工具)。

若畫面停在等待輸入，可依序輸入：

```text
/input input.txt
/run
```

執行前先核對計畫中的來源、工具與輸出位置。

## 資料夾怎麼看？

原始碼中的底座與 Studio 在整合版保留相同的相對位置。解壓 `RoutineKeel-workspace-*.zip` 建立工作區。

| GitHub 路徑 | 放什麼 |
| --- | --- |
| `workflow_studio/` | 保存訪談、設計與校閱的底座設計模組 |
| `flow_base/` | 共用底座原始碼與安裝工具 |
| `capability_packs/` | 可重用的工具與能力元件 |
| `tests/`、`tools/` | 跨套件測試與共用打包工具 |
| `assets/`、`docs/` | Logo 與專案文件 |
| `.github/workflows/` | PR 驗證與發行自動化 |

完整產品 ZIP 的最外層為 `RoutineKeel/`。根目錄啟動器準備底座與 Studio 的共用環境，並保存狀態與啟動紀錄於 `flow_base/share_states/` 和 `flow_base/share_logs/`。工作成果放在各流程自己的 `outputs/`，其中 `docs/` 保存該次工作的文件，`artifacts/` 保存實際成果。

## 怎麼知道真的走了工作流？

畫面會依序出現 **WORKFLOW START、STEP START、STEP DONE、WORKFLOW END**；失敗或中斷則會顯示停止訊息。每次執行都有自己的 `run_id`，可以對照本次輸出與日誌。

長任務的進度只使用程式回報的實際數量；未知總量時會顯示活動與耗時，不捏造百分比。若在 Codex 內操作，工具輸出可能被折疊，因此 Agent 指引也要求將主要狀態轉述到對話正文。終端訊息另保存為 `console.log`，最新階段保存為 `live_status.md`。

## Token 統計代表什麼？

結束時分開顯示「流程直接呼叫 API 的用量」與「Codex 對話用量」。Codex 用量需要明確綁定目前 Session 的本機紀錄，或由宿主轉送用量通知；沒有可讀來源時就顯示無法取得。

同一段對話的累計值不等於這次工作新增的量，因此也會顯示起訖收據差值。已快取輸入包含在輸入總量中，推理輸出包含在輸出中，不重複加總。結束後才產生的回覆尚未計入；「目前沒收到新收據」也不等於整輪對話免費。

綁定方式與限制見 [底座完整說明](flow_base/README.md)。

## 更新、搬移與分享

要從 n8n 移入流程，可在本機工作台點選「匯入 n8n」，或請宿主預覽工作區內的 n8n JSON。先看遮蔽的 TD 流程圖與診斷，再開啟同一筆 Studio 草案。已驗證的單筆對映沿原工作完成初稿、定稿、試做與安裝。[n8n 匯入步驟](workflow_studio/docs/host-conversation.md#匯入-n8n-json) · [圖義及驗收](docs/specs/workflow-efficiency-and-import/verification.md)

要交給別人使用時，請宿主「匯出分享」特定已定稿工作流。檢視分享內容與存放位置，確認後會得到 `workflow.zip`。接收端在自己的工作區匯入，重新核對當地工具和權限。手上已有舊版工作流來源 ZIP 時，可透過同一工作流入口匯入及校閱。[分享操作](flow_base/docs/user-guide.md#分享工作流) · [工作流來源匯入](workflow_studio/docs/host-conversation.md#匯入已保存的工作流來源)

遇到失敗時先記下畫面上的 `run_id` 或 `error_id`。在桌面對話可查看白話原因與匯出已遮罩診斷；維護者可透過同一個底座啟動入口執行 `doctor`、`diagnose <run_id>`、`explain-error <error_id>`。匯出診斷前會先顯示預覽，只有明確指定新檔案並確認後才寫入，不會自動上傳。詳細命令與退出碼見 [診斷說明](flow_base/docs/error-catalog.md)。

- **升級產品**：先停止舊工作區的執行、Worker 與編輯。將新整包解壓到新的工作區，再以根目錄啟動器預覽舊資料並依確認範圍套用。升級後以原工作 ID 續作。回復時使用升級收據查詢範圍。[升級與回復](flow_base/docs/user-guide.md#升級舊工作區)
- **更新流程**：使用底座 0.2.13 起，可在宿主對話附上新版流程 ZIP 並說「請更新這個流程」。宿主會交給底座檢查、備份及更新，保留設定與 `outputs/`，不需自行刪檔或蓋檔；更新失敗可由底座復原。
- **換電腦**：在新電腦解壓完整產品並準備共用環境。以工作區備份接續原工作及成果。大型資源可透過底座的資源匯出／匯入功能移轉。
- **分享給學員**：提供完整產品 ZIP，另行提供可在接收端重新綁定工具的流程圖分享包。私人素材、Session 紀錄、API 金鑰及個人快取另存。

流程圖分享包由工作區另行匯出，存放與交付於產品原始碼儲存庫之外。可管理已安裝的工作流版本、依更新收據回退，以及在匯入分享包時重新綁定工具。設計初稿先確認 Mermaid 流程圖，再選擇工具。各版本的元件、候選通道及三平台檢查以對應版本的發行清單和驗收收據為準。[產品整合驗收](docs/specs/workflow-product-consolidation/verification.md) · [工作流定稿驗收](docs/specs/workflow-design-finalization/verification.md)

## 想維護或增加流程？

請先看 [目錄與協作方式](docs/structure.md) 和 [維護與打包](docs/maintenance.md)。底座負責共用能力，流程負責自己的領域規則；新增一個流程，不應要求把其模型、處理邏輯或驗收規則塞進底座。

程式碼沿用原套件的 MIT 授權，見 [LICENSE](LICENSE)。Logo 保留使用者提供的原始 PNG，素材說明見 [assets/README.md](assets/README.md)。

完整產品目錄、工作流包放置方式與舊工作區回復見[目錄遷移說明](docs/layout-migration.md)。

Workflow Studio 以宿主對話逐層引導為主，入口為 `workflow_studio/AGENTS.md`；不發行 Tk 桌面版。
