# RoutineKeel 可靠度與發行實作驗證

本紀錄對照 RK01–RK17。整合驗收使用產品候選 0.4.6，ZIP SHA-256 為 `76be5e82a6161fb8b7ccf01551fb75dbee3ad705a3e7f7d3566506164ff2478b`。候選內含底座 0.4.6、Studio 與兩份參考流程。字幕工作流為 0.5.3。各本機收據位於 `dist/rk-reliability/`，應以該次收據與摘要確認驗收範圍。

## 逐項結果

| 項目 | 狀態 | 驗證與完成條件 |
| --- | --- | --- |
| RK01 發行版本 | PASS | 交付版的三個 ZIP 已校驗版號、封裝與摘要。Windows 與 WSL 都用實際公開 0.4.5 產生草案及 Run，遷移至交付版後核對成果和兩庫，再驗證原資料未變並完成回退。 |
| RK02 品質門檻 | PASS | Ruff 0.17.6 全庫、Studio 加嚴與格式驗證通過。植入 F821 後可拒絕。公開 main 規則集要求 Repository quality。 |
| RK03 效能採用 | FAIL | Windows 與 WSL 的 A/A、A/B 各 40 對，所有情境等值且 A/A 皆達噪音門檻。Windows 入列及首筆進度、WSL 首筆進度超過 p50 上限。四份樣本與重算在 `formal-performance-evidence.json`，`adopt_default=false`。 |
| RK04 Doctor | PASS | Windows 與 WSL 裝入同一交付 ZIP，核對 CLI／MCP、空庫、資料庫忙碌、權限、包錯配與停止 writer 的探針。 |
| RK05 活 WAL | PASS | 交付 ZIP 在 Windows 與 WSL 讀到活庫已提交內容。主檔及旁檔摘要不變，缺檔或無權讀取時有有界失敗紀錄。 |
| RK06 生命週期 | PASS | Windows 與 WSL 的交付版核對工作、執行及 Run、固定分頁、來源暫缺及待復原交付。CLI 與 MCP 結果一致。 |
| RK07 跨庫收據 | PASS | Windows 與 WSL 的交付版核對原鍵重送、相同收據、單次副作用及回退，並保留前一受測候選的原始失敗和重驗紀錄。 |
| RK08 中斷重播 | PASS | 原整合候選及交付候選皆在 Windows 與 WSL 通過各 55 個案例。`delivery-matrix-reconciled.json` 核對交付包摘要與逐案名稱，並確認 Doctor、事件時間軸及 FileLock 同時通過。 |
| RK09 FileLock | NOT_RUN | 六份交付鎖固定 4.3.2。交付 ZIP 的 Windows／WSL 實裝互斥、有界等候和終止後續取皆通過。Windows 三種 Python 版本的實裝鎖定也通過，仍待原生 macOS smoke。 |
| RK10 正式來源 | BLOCKED | 交付候選拒絕錯通道與改檔，歷史包可核對原 SHA，簽發驗證器的錯身分、摘要與缺證明負例已有紀錄。正式 ZIP 的簽發證明仍待發布授權後取證。 |
| RK11 套件預檢 | PASS | Windows 與 WSL 的交付版以舊資料回 `unknown`，維持靜態預檢。原專項亦核對 CLI／MCP 一致、過新或被改動的包與已失效收據。 |
| RK12 可攜證據 | PASS | Windows 與 WSL 用交付版實跑派工及成果交付，於另一工作區離線核對獨立摘要、指定成果、缺件和被省略的識別欄位。公開資產證明追蹤於 RK10。 |
| RK13 Python／平台 | NOT_RUN | 交付 ZIP 在 Windows 與 WSL 均安裝成功。用 ZIP 內原始 wheel 逐別安裝於 Windows 3.11.13、3.12.11、3.13.18，每個環境的七項檢查均通過。最新候選仍待原生 Linux、macOS 驗收。 |
| RK14 追蹤 | PASS | 已查遠端既有項目，九份精簡 issue 草稿保存在本機。各草稿列負責角色、問題、完成條件和證據。 |
| RK15 服務分責 | PASS | 保留 47 個公開簽章，對照四部分的契約及副作用。整合候選已跑 Windows 與 WSL 的公開 CLI／MCP 入口。 |
| RK16 Adapter SDK | PASS | Stage 9 已把新版 SDK 範例及舊 Adapter 的獨立 wheel 裝入 Windows 整包，實跑資格、執行與錯誤轉譯。共享契約為 1.1.0。 |
| RK17 演進 | PASS | Stage 10 已實跑四類案例、等值比較、拒絕、回退和歷史重驗。新收據保留並可追蹤原採用與回退收據。 |

## 收據與重跑

- 封裝內容、三個資產 SHA 與來源清單見 `dist/rk-reliability/stage11/aligned-input.json`。兩平台安裝結果及原始失敗日誌分別位於同目錄的 `installed-windows-aligned/` 和 `installed-wsl-aligned/`。
- 舊版遷移及還原見 `dist/rk-reliability/stage11/migration-045-windows/receipt.json` 及 `dist/rk-reliability/stage11/migration-045-wsl-r2/receipt.json`。Windows 原始失敗保留於同資料夾的 `target-apply.err`。
- 本機效能、整庫回歸和各平台證據的進度見 `dist/rk-reliability/stage11/verification.md`。九份議題草稿及文件走查見 `dist/rk-reliability/stage12/`。
- PR #21 對 Stage 2–6 的九格 wheel、三平台整包及合計 19 個工作成功。它使用較早的來源及候選。整合候選的原生 CI 與正式簽發依各自收據補驗。 [Stage 2–6 草稿](https://github.com/AllanYiin/RoutineKeel/pull/21) · [候選 CI](https://github.com/AllanYiin/RoutineKeel/actions/runs/46614395521) · [main 分支規則](https://github.com/AllanYiin/RoutineKeel/rules/28448960)
- 請由儲存庫根目錄在隔離目錄重跑，並保存各階段的實際命令及收據。 [維護與打包](../../maintenance.md) · [工作階段與驗收](implementation-plan.md)

## Windows 回歸與交付修訂

- 整合受測候選的 C 槽 Studio 整庫為 597 項通過，底座首輪為 1,251 項通過、5 項失敗、49 項跳過。底座首輪涉及 Documa OCR 測具依賴、`TEST_FAILED` 錯誤目錄、主機工具清冊測具及字幕舊 checkpoint 的相容指紋。
- 目前工作區已套用上述修訂。裝上依鎖取得的開發用 Pillow 後，按底座原 JUnit 收據選出的五項全部重驗通過。固定 Ruff 全庫與 Studio 加嚴無違規。字幕的 LF 與 CRLF 都能使用原核准 producer，改動工作程式後則只接受自身指紋。
- `windows-studio-c.xml`、`windows-runtime.xml`、`windows-runtime-original-failures-retest.xml` 及 `dist/rk-reliability/stage12/asr-recovery-proof/results.json` 保存原整庫及具名重驗證據。交付版 `bc2fdf3b217029afafa47e1e8614a84290d5a7ff76e8622728c16af3b38d30aa` 已建置。`dist/rk-reliability/stage12/delivery-final-build.json` 記錄三個 ZIP、封裝檔案差異及文件核對。同一 ZIP 已完成 Windows 與 WSL 的離線重啟、CLI／MCP、升級與回退，公開 CLI 的 `TEST_FAILED` 說明通過。交付候選的 Windows 整庫已完成。底座 1,256 項通過、零失敗、49 項既有跳過（24 項 POSIX 專用、17 項需啟用本機模型整合、8 項需 PyTorch），Studio 597 項通過、零跳過。原五個失敗項在交付版整庫全部通過，測試名稱及跳過範圍未縮減，詳見 `delivery-windows-regressions-reconciled.json`。原生 Linux／macOS 候選 CI 與正式發布待授權。

- 交付 ZIP 的中斷及唯讀驗收見 `dist/rk-reliability/stage12/delivery-matrix-reconciled.json`。Windows 與 WSL 再用原公開 0.4.5 完成遷移及回退，共兩組收據綁定同一交付 SHA，見 `delivery-migration-reconciled.json`。

- `dist/rk-reliability/stage12/delivery-reviewed-source.json` 記錄 958 個受核對的建置與測試來源檔，標出與前一整合候選之間的 11 個已審查變更。`delivery-windows-wheels-reconciled.json` 對照交付 ZIP 內的原始 wheel 與三個 Windows Python 環境。

- Windows 與 WSL 的交付版派工及離線收件證據見 `dist/rk-reliability/stage12/delivery-blackbox-reconciled.json`，候選通道及資產改檔的拒絕紀錄見 `delivery-negative-release-gates.json`。

## 回復與發布

從舊工作區升級前停止寫入，備份 Runtime 與 Studio 的 SQLite 資料庫、已安裝流程、工作流來源及成果。先取得預覽及範圍雜湊，再用同一範圍升級。回復時以該次升級識別碼取回狀態和回復範圍。應在隔離副本核對兩庫可讀、原工作和 Run 可追、成果摘要相同。 [使用指南](../../../flow_base/docs/user-guide.md#升級舊工作區)

正式公開版以 Releases 為準。整合候選的打包、安裝或候選 CI 收據不能當作正式發布證明。真人桌面操作、外部工具及環境限制見已知問題。 [已知問題](../../../flow_base/docs/known-issues.md) · [公開發行](https://github.com/AllanYiin/RoutineKeel/releases)
