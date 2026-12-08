# 整合與擴充

[回技術文件目錄](Technical-Home.md) · [功能總覽](Features.md) · [版本與限制](Versions-and-Limitations.md)

本頁提供宿主連線與擴充能力的入口。它描述 RoutineKeel 的現有實作範圍；第三方服務是否可用，仍須依目標環境的工具清冊、實際版本、資格與授權確認。

## Codex 與 Claude Code

前置條件：完整包已完成準備，已取得就緒收據的 `result.python`。將下列兩個示意絕對路徑替換為自己的 Python 與 `RoutineKeel/` 工作區；Windows JSON 路徑可用 `/`，或依格式轉義反斜線。

Codex 的 MCP 設定項目：

```toml
[mcp_servers.routinekeel]
command = "/absolute/path/to/python"
args = ["-X", "utf8", "-I", "-B", "-m", "flow_base", "--workspace", "/absolute/path/to/RoutineKeel", "mcp-stdio", "--workflow-tools"]
```

Claude Code 的 `.mcp.json` 設定項目：

```json
{
  "mcpServers": {
    "routinekeel": {
      "type": "stdio",
      "command": "/absolute/path/to/python",
      "args": ["-X", "utf8", "-I", "-B", "-m", "flow_base", "--workspace", "/absolute/path/to/RoutineKeel", "mcp-stdio", "--workflow-tools"]
    }
  }
}
```

連線後先取得 `workflow_design` 的 `host_contract`。以佇列執行時另行啟動 Worker。**驗證：** 可以讀取工作區與工作流狀態，並以同一 `execution_id` 查回已提交的工作。

一般 MCP 連線保留既有操作能力。受管正式案件則需擁有 Codex App Server 連線的整合端注入 `user_turn_source`；單純加上上述設定不會自動取得原生使用者事件來源。

## 將已安裝工作流提供為工具

動態工具功能讓管理者選擇曝光已安裝的精確工作流版本。先由 CLI 預覽，再依預覽中的契約指紋與紀錄版次啟用。使用者可在同一對話搜尋新啟用的流程。

| 模式 | 行為與用途 |
| --- | --- |
| `mcp-stdio --workflow-tools` | 固定探索入口；搜尋、描述、預檢及提交。適合長對話 |
| `mcp-stdio --named-workflow-tools` | 具名清單模式；曝光異動後刷新，仍包含共用探索工具 |
| 受管原生追加 | 由能驗證會話、原始請求與供應商回執的整合端使用；保存前綴與追加順序 |

固定入口順序為 `search_workflow_tools`、`describe_workflow_tool`、`plan_workflow_tool`、`submit_workflow_tool`。換版或停用後須依目前契約重新預檢；原執行成果仍以原 ID 查詢。

原生追加的真實快取效益尚未完成正式量測，不能把模擬測例當成實際成本改善。關閉具名模式可改回固定探索並重連；移除模式參數則回原 MCP 清單。

## n8n → RoutineKeel

目前提供單向、有限範圍的匯入。流程是靜態解析來源、遮蔽預覽、開啟 Studio 草案，再經正常定稿與資格驗證。預覽及草案均為不可執行狀態，系統不直接啟動原 n8n JSON。

### 支援範圍

| n8n 來源 | 首版可轉換行為 |
| --- | --- |
| 參考版本 | n8n 2.49.9 的已驗證子集 |
| Manual Trigger v1 | 單一入口，產生一筆空物件 |
| Edit Fields v3.5 | 單筆手動映射，最多 64 個已知型別常值、直接 `$json.field` 引用或欄位更名 |
| IF v2.4 | 最多一個嚴格等值條件，字串區分大小寫，真假各一路 |
| Code、HTTP、憑證、任意表達式、多筆處理、迴圈 | 保留遮蔽位置與受阻原因，需在草案重新設計 |

來源解析器另限制 8 MiB、JSON 深度 64、節點 1,000、連線 4,000。這些是解析上限，不表示上限內的任意圖都可轉成可執行工作流。

### 匯入步驟

1. 把來源 JSON 放在工作區，例如 `imports/manual.json`。
2. 在本機工作台選「匯入 n8n」，或請宿主執行 `preview_import_source`，核對遮蔽後的圖、分支出口及診斷。
3. 以原 `import_id`、版次與報告指紋開啟草案，保存 `work_id`。
4. 可對映來源沿原工作準備初稿與案例；確認流程後再規劃工具、送交定稿、試做及安裝。

**驗證：** 同一匯入紀錄能查回 Studio 草案；實際執行的是通過驗證的 RoutineKeel 版本。來源換檔時重新預覽。不支援的部分可以在同一草案人工修訂，不能略過受阻診斷。

## Pack、Pattern 與 Adapter SDK

Pack 發行可重用設計與案例；Pattern 提供可展開到 Blueprint 的子圖。採用後仍通過原 Builder、資格與安裝流程。現有參考包含文字改寫、資料勾稽、翻譯批評／修訂及最多兩輪的翻譯回審。這些參考資產與領域能力依需要另行準備。

獨立 Adapter 的公開入口是 `routinekeel_contracts.adapter_sdk`，由 Contracts 1.1.0 提供 SDK 1.0.0。

| 契約項目 | 作用 |
| --- | --- |
| `ImplementationAdapter` | 能力與版本、Provider、具名埠及允許副作用 |
| `CapabilityRequirement` | 工作流需要的能力及版本 |
| `BindingReview` | 綁定已展示的資格請求及實際回覆 |
| `EnvironmentBinding`／`EnvironmentLock` | 保存通過資格的環境與收據 |
| `routinekeel.portable_adapters` | wheel 的公開 entry point 群組 |
| `.adapters.json` | 與模組一起交付的宣告，對應實際工具及套件版本 |

Handler 以 `handler(inputs, parameters)` 接收具名 JSON，回傳符合輸出埠的字典；需要已授權本機素材時可透過 `AssetStore`。完整可建置範例見[獨立文字 Adapter](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/examples/adapter-sdk/README.md)。

本機自動發現的 wheel 需宣告離線、零費用、無額外權限，並只允許純運算或受控本機寫入。更換 wheel、能力、Provider 或目標環境後重新驗證。雜湊檢查確認內容完整性，不構成第三方程式沙箱。

## Documa 文件與技能

文件經本機 Documa 處理成可搜尋索引，再依來源版本查詢證據。工作流可宣告 `document_indexes`，供下游使用底座生成的索引。Studio 的文件查詢與技能載入也沿來源與版本保存指紋。

技能附件保存於工作流來源，依定稿範圍載入。遇到 `needs_narrowing` 時按候選及原因縮小選擇；技能文字本身不授權付費、外傳或發布。

0.5.7 的打包程式已改用共用 CPython 3.12，並包含 Windows ARM64 的 Documa 與 tiktoken 資產。部分舊操作文件仍描述獨立 CPython 3.10，應以當版打包來源和準備收據核對。缺解析器、不支援格式或平台資產未就緒時會形成實際功能缺口。

## ToolAnything 選用整合

ToolAnything 在獨立工具環境中準備，透過受信 stdio 清冊供 RoutineKeel 呼叫。已有 CSV 檢查範例的已安裝工作流驗證：輸出列數、欄數和欄名。範例與鎖版工具環境位於原始碼儲存庫，不等於完整產品包已預裝。

一般逐項派送是預設。已實作的單批連線重用限同一工作、同一來源、2–16 個已就緒的本機免費純工具待辦，逐項重驗並保留各自回執。某項已送出但結果不明時，後續項目保留，先查原紀錄。

Windows 候選已有功能、復原及正式效能證據；完整批次採用仍待相應 WSL 正式效能證據，不能將局部測試視為預設啟用依據。

## 來源

[MCP 設定與工具模式](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/docs/mcp-local.md) · [宿主操作](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/workflow_studio/docs/host-conversation.md) · [n8n 靜態解析器](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/workflow_studio/src/workflow_studio/imports/n8n.py) · [SDK 契約](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/flow_base/components/workflow_contracts/src/routinekeel_contracts/adapter_sdk.py) · [Pack 說明](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/domain-packs.md) · [ToolAnything 驗證](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/docs/specs/toolanything-integration/verification.md) · [Documa 打包](https://github.com/AllanYiin/RoutineKeel/blob/5b04618bf71dedc5dc13ec0a6e78443b48177f34/tools/documa_runtime.py)
