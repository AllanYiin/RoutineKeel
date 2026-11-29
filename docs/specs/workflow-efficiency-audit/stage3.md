# Stage 3　自動候選與採用

## 本機批次 Adapter

`routinekeel.text_upper_batch` 是 Data Adapter 候選中的本機唯讀文字操作。每次最多處理 100 筆，逐筆驗證識別碼，保持原順序和原文字操作的輸出。每筆有成功、失敗或取消結果，可安全重試的本機暫時錯誤會附上標記。成功結果使用項目、原輸入及契約指紋保存，可供相同輸入的後續執行重用。

已驗證 0、1、100 筆、Unicode 值、重複 ID、損毀檢查點、取消及個別授權欄位。局部故障對照組的首次呼叫成功 98 筆，重試只重新處理 2 筆，最後維持全部 100 筆的順序及值。8 項測試通過，證據位於 `dist/workflow-efficiency-audit/stage3/local-batch-final.xml`。

已把 Data Adapter wheel 安裝到獨立暫存目錄，以底座的 portable registry、已安裝實作指紋和執行合約處理 100 筆。一個批次呼叫產出 100 筆，第二次沿檢查點重用 100 筆，兩次業務輸出及順序一致，見 `dist/workflow-efficiency-audit/stage3/installed-batch-evidence.json`。Graph 本機執行會把取消訊號傳到批次項目邊界，保留已完成的項目收據。Run 與設計工作的發現引用綁定所觀測的證據版本。以上串接及相關回歸共 58 項通過、零跳過，見 `dist/workflow-efficiency-audit/stage3/batch-and-scope.xml`。

## 從原工作建立候選

透過 CLI `workflow-evolution` 或 MCP `workflow_evolution` 使用 `prepare_efficiency`，附原 Run 或工作識別碼、`finding_ref`、`node_path`、`expected_version`、`request_id` 和具名動作。`batch_uppercase` 將可等價轉換的純本機文字迴圈交給一個批次 Adapter。`requalify_device` 依原訂裝置、固定版本及本機執行位置重新核發資格。缺少必要證據時保留同一候選與缺口。

在同一提案使用 `compare`，提供本次變更案例和獨立案例來源。自動比較只執行可隔離的本機無副作用綁定，最多兩輪，費用上限為 0，同候選與案例指紋不重跑。固定、缺陷和未見案例通過後才做冷暖配對。兩側分開裝入同一 Python 環境下的暫存工作區，完成本機備妥後量測首次 Run，再交錯量測五對暖態 Run。比較保存雙方封裝、綁定、案例內容及執行環境指紋。門檻取 20 ms、基線中位耗時 5% 和基線兩倍中位絕對偏差中最大值。

變更案例、改動候選包或缺少資格收據時，舊比較無法用於採用。已安裝版本須提供綁定此次比較指紋的對話確認，再沿既有版本更新執行 `activate`。初次定稿仍沿原工作安裝。`efficiency_waiver` 可建立、撤回或查詢具期限的效率提醒例外。例外只作用於原規則版本、工作範圍及證據指紋，硬條件保留原判定。

## 隔離驗證

| 路徑 | 結果 | 證據 |
| --- | --- | --- |
| 原 Run 的 100 筆已安裝迴圈 | 錯誤預期的第一輪比較被拒。第二輪通過固定、缺陷與獨立案例。相同案例、第三輪、舊確認指紋及更改後的獨立案例無法採用。以測具確認升版後只執行一次批次 Adapter，輸出相同並可回復原版。 | `repair-stage3-verified.json` |
| 未安裝原工作的已配置 CPU | 新候選沿原 CPU 和固定 Adapter 通過兩個資格案例及配對比較。測具可建立、讀取、撤回同一效率例外，並沿原工作繼續試做。 | `device-stage3-verified.json` |
| 暖態耗時 | Windows 本機文字控制組的 5 對中位縮短 2,296 ms，當次門檻 147.65 ms。CPU 重新資格控制組的中位差 16 ms，低於 188 ms 門檻。 | 同上兩份配對收據 |
| RTX 5090 | Windows 可列舉目標卡。實際 CUDA 字幕推論及後端探測逾時，目標裝置資格、代表字幕品質及加速幅度待驗。 | `stage2.md` 裝置回執 |

Windows 本機驗收通過。證據位於 `dist/workflow-efficiency-audit/stage3/`。由 [批次驗收程式](stage3_repair_control.py) 與 [裝置驗收程式](stage3_device_control.py) 執行。測試使用 CPython 3.12.11 的隔離環境及 Data Adapter 1.0.0 wheel，採用確認只作用於各自的暫存工作區。

最終回歸 131 項全過，零跳過，見 `stage3-verified.xml`。實際本機 `gemma4:e2b` 的三項 CLI 串流與工具往返皆通過。MCP stdio 測具只收一次宿主批次工具派送，回報 100 筆分項模型用量，各自指向原請求。缺少分項收據的對照仍列未知。測具的 token 與耗時只描述各別驗收範圍。

以 `tools/release.py --project flow_base --candidate workflow-efficiency-audit-stage3-base` 離線建置的底座通過 APSM strict。ZIP 的 SHA-256 與 CRC、底座 wheel 內 42 個修改過的來源檔，以及 Data Adapter wheel 內批次程式與清冊均已核對，見 `base-package.json`。

| 規則 | 正例與反例 |
| --- | --- |
| TOOL-08 | 將同權限的獨立本機項目合批。原迴圈有外部副作用、宿主模型、核准、流程內依賴或上界改變時拒絕改寫。 |
| TOOL-09 | 0、1、100 筆保存逐項結果。重複 ID、損毀檢查點和取消皆有專項回歸。98／2 故障注入只重跑兩筆。 |
| RETRY-08 | 同一原工作可重讀既有提案。兩輪上限及同案例去重擋住後續試做。 |
| QA-01 | 固定、缺陷和未見案例全部通過才能採用。錯誤預期使候選留在舊版。 |
| QA-02 | 兩側使用相同輸入、相同環境及交錯冷暖順序。採用前更改獨立案例會使比較失效。 |
| QA-05 | 只有隔離實跑形成配對證據。純 CPU 資格測具維持控制組範圍，GPU 維持待驗。 |
| QA-06 | 比較前阻擋對外綁定及額外授權。採用使用對話確認與同一指紋。 |
| QA-07 | 可保存及撤回具期限的工作例外。到期及證據變更時回到原判定，硬條件不能套用例外。 |
| QA-08 | 外部、模型或擴權綁定在重播前阻擋。拒絕、採用及回復沿原提案，並保存原 Run 成果。 |

## 回復

比較前或待採用的候選可沿原提案 `reject`。已採用的版本透過 `rollback` 使用更新收據復原，在原工作確認版本並讀取既有輸出。候選收據、失敗試做及回復證據可保留供查核。
