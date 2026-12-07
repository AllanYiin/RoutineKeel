# 快速開始

[回技術文件目錄](Technical-Home.md) · [設計與定稿](Workflow-Design.md) · [FAQ](FAQ.md)

目標是從完整產品包建立本機工作區，連接桌面宿主，完成一個可檢查結果的文字工作流。本頁適用 0.5.7 文件基準；實際平台可用性以包內就緒收據及[版本頁](Versions-and-Limitations.md)為準。

## 前置條件

- 可寫入的新工作區資料夾，以及足夠存放相依和成果的磁碟空間。
- 首次下載與準備相依所需的網路。離線使用須事先備妥相依、工具與模型。
- 可連接本機 MCP 的桌面宿主。一般工作流操作與受管正式案件的整合前提不同，詳見[整合頁](Integrations.md)。
- 自己可使用的輸入素材；流程若需要額外模型或工具，依綁定結果準備。

macOS／Linux 尚無 uv 時，啟動器需要系統的 curl 或 wget，以及 unzip。組織的安裝與執行政策仍可能限制準備程序。

## 1. 下載並核對完整包

從 [0.5.7 Release](https://github.com/AllanYiin/RoutineKeel/releases/tag/build-de0f36a1704b897f36129bd42d61b84402515373) 的 Assets 下載 `RoutineKeel-workspace-0.5.7.zip` 與 `SHA256SUMS`。先比對 ZIP 的 SHA-256，再解壓到新資料夾。

Windows PowerShell：

```powershell
Get-FileHash .\RoutineKeel-workspace-0.5.7.zip -Algorithm SHA256
Get-Content .\SHA256SUMS
```

macOS：

```sh
shasum -a 256 RoutineKeel-workspace-0.5.7.zip
cat SHA256SUMS
```

Linux：

```sh
sha256sum RoutineKeel-workspace-0.5.7.zip
cat SHA256SUMS
```

**驗證：** 計算值與 `SHA256SUMS` 中該 ZIP 的值一致。GitHub 自動提供的 Source code ZIP 是原始碼封存，首次操作應選上述完整 workspace ZIP。

## 2. 準備工作區

在解壓後的 `RoutineKeel/` 根目錄執行：

| 系統 | 一般入口 | 只準備環境 |
| --- | --- | --- |
| Windows | 雙擊 `run_app.bat` | PowerShell 執行 `& .\start.ps1 --prepare-only` |
| macOS | 開啟 `run_app.command` | 終端執行 `sh ./start.sh --prepare-only` |
| Linux | 終端執行 `sh start.sh` | 終端執行 `sh ./start.sh --prepare-only` |

啟動器會依鎖定相依準備環境，不需要先手動建立 `.venv`。目前整包設計使用共用 CPython 3.12；確認包內實際版本與準備收據。

**驗證：** 保存就緒收據，找到 `result.python` 的絕對路徑。若工作需要文件功能，也確認 `documa.status`。失敗時保留錯誤及 `flow_base/share_logs/` 中的紀錄，先排除缺件再接宿主。

首次工作區的 `workflows/` 為空是預期行為。

## 3. 連接宿主與啟動 Worker

使用就緒收據中的 Python，將 MCP 啟動參數設為：

```text
-X utf8 -I -B -m flow_base --workspace <工作區根目錄> mcp-stdio
```

`<工作區根目錄>` 要替換為解壓後 `RoutineKeel/` 的絕對路徑。Codex 與 Claude Code 的完整設定範例見[整合與擴充](Integrations.md)。

若使用佇列執行，另行開啟並保留 Worker 程序：

| 系統 | Worker 入口 |
| --- | --- |
| Windows | `flow_base/queue_worker.bat` |
| macOS | `flow_base/queue_worker.command` |
| Linux | `flow_base/queue_worker.sh` |

**驗證：** 請宿主查看本機工作區狀態，確認可讀取版本與工作流清單。清單可以為空。提交後若一直 `queued`，先確認 Worker 是否啟動，不要反覆提交同一工作。

## 4. 建立第一個工作流

可以在已連接的宿主對話說：

> 每次輸入一段非空白文字，交付原文與大寫版本；交付前讓我校閱。請用 Gear 作為驗收例子，預期得到 Gear 和 GEAR。空白輸入請拒絕並說明原因。定稿通過後請安裝到這個工作區。

這是教學需求範例，不是已預裝的工作流。依序完成：

1. 回答必要條件，核對初稿流程圖、輸入、交付與空白輸入的行為。
2. 確認當版流程後，讓宿主查找並驗證相應文字處理能力。
3. 核對定稿中的工具、品質案例、人工校閱及錯誤處理，明確送交定稿。
4. 底座建置並隔離試做；通過後取得 `workflow_id@version`，依原請求接續安裝。

**驗證：** 同一工作有定稿版本及試做結果；若已完成安裝，清單可找到該版本。遇到能力缺口時保留 `work_id`，補齊後沿原工作續作。

## 5. 執行並驗收

在同一對話說「用剛安裝的版本處理 Gear」。核對計畫與輸入後提交，保存 `execution_id`。到人工校閱點時，確認原文為 `Gear`、大寫為 `GEAR`，再依顯示的問題回覆。

**成功標準：** 可以查到實際 Run、兩份具名結果、品質判定與交付狀態。若只看到執行成功但仍待審，需先完成校閱；若宿主未具備正式案件交付整合，不能僅以下載連結的存在判定正式交付。

## 來源與後續

[產品安裝入口](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/README.md) · [MCP 啟動順序](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/mcp-local.md) · [對話使用指南](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/user-guide.md) · [目前 Documa 打包程式](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/tools/documa_runtime.py)

下一步可閱讀[工作流設計與定稿](Workflow-Design.md)，了解如何將實際業務規則、分支及品質條件寫入版本。
