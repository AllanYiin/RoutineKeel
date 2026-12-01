# 升級與回復

## 升級完整產品

1. 停止舊工作區的執行、Worker 與編輯，備份 Studio 專案、來源、底座狀態、已安裝工作流及成果。
2. 將新版完整 ZIP 解壓到新的工作區。從新工作區根目錄執行以下兩個命令，先核對預覽的範圍與衝突，再以該次的 `scope_hash` 套用。

```powershell
& .\start.ps1 upgrade preview --source "<舊工作區>"
& .\start.ps1 upgrade apply --source "<舊工作區>" --scope-hash "<預覽的 scope_hash>"
```

macOS／Linux 將命令開頭換成 `sh ./start.sh`。來源可指定舊整合工作區或舊 Studio 資料夾。若套用中斷，以原來源與同一個 `scope_hash` 重送。

完成後，使用新版就緒收據的 `result.python` 重新連線，查詢原 `work_id`，核對專案、來源及版次。操作方式見[宿主對話引導](host-conversation.md)。

## 回復完整產品

```powershell
& .\start.ps1 upgrade status --upgrade-id "<升級識別碼>"
& .\start.ps1 upgrade rollback --upgrade-id "<升級識別碼>" --scope-hash "<狀態中的 rollback_scope_hash>"
```

先停止新版的執行、Worker 與編輯，再核對 `status` 列出的變更範圍。回復會將受影響的新資料保存在該次升級的 `after/` 目錄。從舊工作區重新連線時，核對原草案、已安裝版本及既有成果。

## 回退已安裝的單一工作流

在宿主內以套件更新原收據的 `update_id` 回退，完成後核對流程版本和成果。發布或更新途中斷線時先查詢原紀錄。[工作流交付回復](release-recovery.md)
