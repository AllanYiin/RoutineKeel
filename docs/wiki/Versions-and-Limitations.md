# 版本與限制

[回技術文件目錄](Technical-Home.md) · [功能總覽](Features.md)

**查核日期：2026-12-05（Asia/Taipei）。** 本頁分開記錄原始碼、公開發行、候選驗收及仍缺的證據，避免把開發完成與所有使用環境驗收混為一談。

## 本次文件基準

| 項目 | 查核結果 |
| --- | --- |
| 原始碼分支 | `main` |
| 原始碼提交 | `5b04618bf71dedc5dc13ec0a6e78443b48177f34` |
| 最新查得公開發行 | RoutineKeel 0.5.7 |
| 發行標籤 | `build-de0f36a1704b897f36129bd42d61b84402515373` |
| 發行時間 | 2026-12-05 07:29:06（Asia/Taipei） |
| 主要資產 | `RoutineKeel-workspace-0.5.7.zip`、`SHA256SUMS`、`versions.json`、`provenance.json`、`provenance-trusted-root.jsonl` |

來源：[固定原始碼提交](https://github.com/AllanYiin/RoutineKeel/commit/5b04618bf71dedc5dc13ec0a6e78443b48177f34)、[0.5.7 發行頁](https://github.com/AllanYiin/RoutineKeel/releases/tag/build-de0f36a1704b897f36129bd42d61b84402515373)。本次查核確認發行紀錄與資產清單，沒有下載 0.5.7 整包重做簽章、安裝或執行驗證。

## 元件版本

| 元件 | 目前基準版本 | 依據 |
| --- | --- | --- |
| Flow Base | 0.5.7 | `flow_base/pyproject.toml` |
| Workflow Studio | 0.5.7 | `workflow_studio/pyproject.toml` |
| RoutineKeel Contracts | 1.1.0 | 共用契約 `pyproject.toml` |
| Adapter SDK | 1.0.0 | `adapter_sdk.py` 的 `SDK_VERSION` |
| Blueprint Media | 0.1.1 | 元件 `pyproject.toml` |
| Documa | 0.9.0 | `tools/documa_runtime.py` |

Flow Base／Studio 的套件宣告為 Python `>=3.11,<3.14`；目前整合產品的打包與 Documa 資產以共用 CPython 3.12 為準。套件相容範圍與完整產品的鎖定環境不同。

## 最近版本可觀察的重點

- 0.5.7 發行包包含 Windows ARM64 的原生 Documa 與 tiktoken，與 Flow Base、Studio 共用 CPython 3.12。
- 目前主線已包含流程圖本地化名稱，以及設計修訂時保留既有 Mermaid 節點／連線的實作。
- 完整產品標準發行以單一產品整包為主，初始不內嵌業務工作流；工作流分享包另行提供並在接收端綁定。
- 動態工作流工具與 ToolAnything 選用整合已進入目前主線，採用範圍仍依各自驗證紀錄。

這是本次原始碼盤點摘要，不是完整的逐版變更日誌。

## 驗收證據應如何閱讀

| 範圍 | 已有證據 | 仍須保留的限制 |
| --- | --- | --- |
| 0.5.0 發行 | 開發紀錄保存 Windows 抽樣、Windows／Linux／macOS 候選整包驗收，以及公開資產查驗 | 該次採用既有證據並略過長時間重跑與真人走查；不能轉述為 0.5.7 全面驗收 |
| 0.5.7 公開資產 | 已查得 Release、完整 ZIP、校驗與 provenance 附件 | 本次 Wiki 工作未重驗資產位元、各平台安裝及真人體驗 |
| Windows／WSL 舊候選 | 0.4.6 等具名候選有安裝、離線重啟、CLI／MCP、遷移與回退紀錄 | 綁定候選 SHA；離線需完整快取 |
| 動態工具 | Windows 原生 Codex CLI／Claude Code 的固定 MCP，App Server 的 stdio／WebSocket 及串流驗證 | 部分模型採本機替身；實際供應商追加及費用量測另判定 |
| n8n 互通 | 五個與 n8n 2.49.9 對照的合成案例、安裝後執行及 Mermaid 11.12.0 渲染紀錄 | 只涵蓋已驗證單筆純資料子集 |
| 正式案件 | 案件、提交、品質與成果引用的實作及隔離事故重播 | 目標原生桌面正式回覆／下載、真實外部供應商仍有個別待驗範圍 |
| ToolAnything | 同候選 Windows／WSL 安裝，Windows 功能、回復與正式效能紀錄 | 相應 WSL 正式效能尚待補，完整批次採用未放行 |

## 明確限制

### 平台與啟動

提供 Windows、macOS 與 Linux 入口不代表每種 OS／CPU／政策配置都已驗收。Windows ARM64 資產的存在也不能取代該版實機收據。macOS 互動操作、Documa 可用執行檔與個別模型應各自核對。

首次準備與模型下載可能需要網路；只有相依、工具及模型皆齊備的工作區，才有對應的離線使用前提。主機關閉後不會繼續執行，Worker 未啟動則工作維持排隊。

### 外部服務與正式成果

可信清冊、工具／Provider 版本、輸入輸出、資格與當次授權必須一致。已有 Adapter 或模擬回執不代表已通過外部服務真實品質驗收。短影音等領域仍需依原案取得供應商證據與正式審看。

受管正式案件需要宿主原生使用者事件來源。任意 MCP 連線不能自動等同受管正式入口。

### 工作流互通

n8n 的任意 Code、HTTP、憑證、任意表達式、未驗證多筆資料與迴圈未納入首版轉換。Temporal 與反向匯出未納入目前互通版本。

### 效能與費用

既有部分切片有改善，但 Windows／WSL 共 320 對整合比較未全面達採用門檻，對應紀錄保留 `adopt_default=false`。這項判定與 ToolAnything 批次候選是不同的量測範圍。

原生工具追加的真實快取收益、外部供應商實收費用與整體速度，都不能由合成樣本或單一成功測例推論。缺少收據應呈現未知，不能填零。

### 工具與復原

不保證任何錯誤都能自動定位根因、任何中斷都能接續，或任何電腦都免設定使用。外部副作用不明時先查原回執；必要資格失效時先重綁。第三方 wheel 的 SHA-256 只驗證完整性，不提供惡意程式沙箱。

## 舊文件的差異如何處理

本次基準中的根 README 版本表仍列 0.5.0，部分 Documa 操作說明仍列獨立 CPython 3.10；本 Wiki 以目前元件宣告、打包程式與 0.5.7 Release 核對。`known-issues.md` 和 `DEVNOTE.md` 也保留舊候選狀態，必須依候選日期與 SHA 閱讀，不能直接當成所有最新版本的判定。

未來更新本頁時，先確定來源提交和目標發行，再逐項補入同版安裝、真人操作、供應商與效能證據。保留失敗與未執行紀錄，不以新版版本號抹除舊證據的限制。

## 來源索引

- [Flow Base 版本](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/pyproject.toml)、[Studio 版本](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/workflow_studio/pyproject.toml)、[Contracts 版本](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/components/workflow_contracts/pyproject.toml)、[Blueprint Media 版本](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/components/blueprint_media/pyproject.toml)。
- [SDK 版本與契約](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/components/workflow_contracts/src/routinekeel_contracts/adapter_sdk.py)、[Documa 打包](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/tools/documa_runtime.py)。
- [0.5.0 發行與歷史紀錄](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/DEVNOTE.md)、[已知限制](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/known-issues.md)。
- [正式宿主交付](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/formal-host-delivery/verification.md)、[n8n 與效率](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/workflow-efficiency-and-import/verification.md)。
- [動態工具](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/cache-aware-dynamic-tools/verification.md)、[ToolAnything](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/toolanything-integration/verification.md)、[可靠性與發行](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/reliability-and-release/implementation-verification.md)。
