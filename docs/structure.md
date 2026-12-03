# 目錄與協作方式

RoutineKeel 整合版以完整 ZIP 交付底座與 Studio。在工作區根目錄啟動產品，兩個元件使用同一套 Python。完整結構與遷移方式見[目錄遷移說明](layout-migration.md)。

| 原始碼與安裝路徑 | 發行資產 |
| --- | --- |
| `flow_base/` | `RoutineKeel-workspace-<版本>.zip` |
| `workflow_studio/` | `RoutineKeel-workspace-<版本>.zip` |

全包內的 `workflows/` 初始為空。流程圖分享包在儲存庫之外另行交付。接收端匯入至自己的工作區，核對並重新綁定所需工具。

Studio 訪談、不可變修訂與來源保存於共用狀態目錄。底座以 `workflow_sources/` 管理工作流來源及候選建置。正式工作流由 `workflows/` 探索。備份時一併保存工作流、共用狀態及對應成果。[版本與驗收索引](specs/README.md)

Python 匯入名稱保留在各元件的 `src/`。共用環境、快取、日誌與各流程的 `outputs/` 會在使用時建立。

RK-NEXT 的模組、資料版本、測試命令與還原演練見[開發基線](specs/rk-next-baseline.md)。
