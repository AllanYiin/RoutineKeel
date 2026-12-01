# 整合產品的目錄與移轉

## 摘要

適用於從 0.4.5 的底座、Studio 單裝或完整分裝工作區，移轉到 0.4.6 整合候選。以完整產品 ZIP 建立新工作區，核對升級預覽後保存原草案、已安裝工作流、執行紀錄與成果。

## 不相容變更

```text
RoutineKeel/
├── start.ps1 和 start.sh
├── flow_base/
│   ├── share_logs/
│   └── share_states/
│       ├── product/active.json
│       ├── product/venvs/
│       ├── workflow_studio/
│       └── workflow_sources/
├── workflows/
├── examples/workflows/
└── workflow_studio/
```

根目錄啟動器準備底座與 Studio 共用的 Python 環境。`product/active.json` 記錄啟用的環境，各受管目錄會在使用時建立。完整包解壓後的 `workflows/` 起初為空。需要參考流程時，把 `examples/workflows/` 中選定的 ZIP 解壓至同一個根目錄。

### 工作區相容性（Compatibility）

整合版沿用工作流、工作和 Run 的識別。舊工作流來源由升級流程匯入，Studio 草案與版本及底座候選由共用狀態目錄管理。只更新一個已安裝工作流時，使用該流程的 ZIP 與[套件更新入口](../flow_base/docs/workflow-updates.md)。

## 升級步驟

1. 停止舊工作區的 Worker、執行及編輯，備份兩個元件的資料庫、已安裝流程與成果。
2. 在新目錄解壓完整產品，從新工作區根目錄執行 `upgrade preview`，核對來源、目標及衝突。
3. 以預覽回傳的 `scope_hash` 執行 `upgrade apply`。中途停止時，保留原來源和確認範圍，以同一命令接續。
4. 準備完成後用就緒收據的 `result.python` 重新連線，讀回原草案及版次，並查詢已安裝流程、Run 與成果。

[升級命令與參數範例](../flow_base/docs/user-guide.md#升級舊工作區)

## 回退

停止新工作區的 Worker、執行及編輯。沿升級收據的 `upgrade_id` 查詢 `upgrade status`，核對變更範圍後，以 `rollback_scope_hash` 執行 `upgrade rollback`。受影響的新資料保留在該次升級的 `after/` 目錄。回到舊工作區後，確認原草案、已安裝版本及既有成果可讀。

## 驗證與已知限制（Known issues）

維護者可用 `tools/verify_product_release.py` 在隔離副本驗證安裝、升級、重送和回復。Windows 已完成整包驗收，Linux、macOS 交由後續系統測試。[驗收指令](maintenance.md#整合產品驗收) · [目前支援範圍](../flow_base/docs/known-issues.md)

## 早期原始碼搬移紀錄

早期 E 槽工作樹的搬移曾以 `dist/layout-source-backup/` 保存搬移前快照與 `moves.json` 對照，原發行資料位在當輪的 `dist/release-backups/`。如果持有該輪備份，先另存目前狀態，再依 `moves.json` 和 `source-before.zip` 在隔離副本核對舊目錄。產品資料回復仍走本頁的工作區回復程序。
