# 一鍵啟動工作清單

## 工作流設計與定稿整併

- [x] 支援指定工作流永久清除、正式版本更新與多段回退，以及可攜分享與接收端工具確認。驗證見 `../workflow_studio/docs/test-report.md`。

- [x] Stage 0 固化舊流程回歸、資料回復及冷暖量測基線。
- [x] Stage 1 由同一筆工作交付首個可執行版本。
- [x] Stage 2 在宿主對話中先確認工具取捨。
- [x] Stage 3 續作、版本比較、採用及回退。
- [x] Stage 4 驗證本階段的 Codex 與 Claude Code 宿主路徑。
- [x] Stage 5 從已定稿版本匯出分享並驗證移轉。
- [x] Stage 6 整合、回歸、邊界和效率驗證。
- [x] Stage 7 操作文件及本機交付。
- [ ] 後續實機驗收 Cowork 定稿與執行、原生 macOS 裝包與執行。

[分階段計畫](../docs/specs/workflow-design-finalization/implementation-plan.md) · [驗證紀錄](../docs/specs/workflow-design-finalization/verification.md)

## 通用工具鏈補全

- [x] Stage 0 固定底座、Studio、封包與資料復原基線。
- [x] Stage 1 接上通用需求、工具清冊、候選診斷與資格鎖定。
- [x] Stage 2 完成多工具搜尋續行、正式候選與相容性驗收。
- [x] Stage 3 依受信配方準備套件和宿主配置，保存操作回執。
- [x] Stage 4 建立與登錄 Adapter，驗收整鏈行為與獨立預期成果。
- [x] Stage 5 在執行失效後重綁，沿同一工作建立續做 Run。
- [x] Stage 6 驗收跨平台、既有流程與隔離發行候選。
- [x] Stage 7 完成操作與回退文件及本機交付。

[技術規格](../docs/specs/toolchain-completion/technical.md) · [驗證紀錄](../docs/specs/toolchain-completion/verification.md)

## 藍圖補強與接續建置

- [x] Stage 0：固定 Studio 匯出與底座匯入基線；47 項關聯測試通過。
- [x] Stage 1：保存可續做的補強工作、缺口與跨 CLI／MCP 入口；24 項專項與回歸通過。
- [x] Stage 2：依實際證據發現、驗證與鎖定相容工具；46 項專項及回歸通過。
- [x] Stage 3：補足可執行案例、素材與經確認的衍生藍圖；27 項專項及回歸通過。
- [x] Stage 4：補強完成後接續建置、隔離試做與交付；48 項專項及回歸通過。
- [x] Stage 5：執行跨入口、既有流程、復原及隔離發行驗收；1,299 個不同測例有通過紀錄。
- [x] Stage 6：交付操作文件、本機候選、最終 wheel 實跑及回滾證據。

契約與實測紀錄見 [藍圖補強](../docs/specs/blueprint-completion.md)。

- [x] RK-NEXT Stage 0 基線、資料庫還原與發行布局；證據見根目錄 `docs/specs/rk-next-baseline.md`。
- [x] RK-NEXT Stage 1 共享驗證器、版本化驗證收據、安裝前重驗、獨立環境封裝驗收。
- [x] RK-NEXT Stage 2 Graph v2 靜態契約、具名輸出及 v1 相容匯入。
- [x] RK-NEXT Stage 3 同一 Studio 專案跨程序續編、版本衝突及 v14 備份還原。
- [x] RK-NEXT Stage 4 桌面對話直接提交實際使用者回覆，保留引用、問題與版本；已驗收 MCP 重連、純文字與串流。
- [x] RK-NEXT Stage 5 對話摘要確認、不可執行藍圖匯出、真實 importer 往返及歷史版本重取。
- [x] RK-NEXT Stage 6 本機與宿主能力解析、工具清冊實際觀測、版本與權限變更阻擋。
- [x] RK-NEXT Stage 7 對話藍圖的候選建置、臨時工作區驗收、同一 Builder 收據與正式安裝。
- [x] RK-NEXT Stage 8 節點檢查點、並存待辦、取消、重試與只重做受影響後代。
- [x] RK-NEXT Stage 9 真正分支與匯合、錯誤備援、未選路徑跳過。
- [x] RK-NEXT Stage 10–11 關鍵節點校閱、對外操作回執恢復、有界迭代。
- [x] RK-NEXT Stage 12 品質評估、正式交付、回饋與版本化設定。
- [x] RK-NEXT Stage 13 依執行證據修訂與比較版本、核准升級及回退。
- [x] RK-NEXT Stage 14 Agent 目錄、具名待辦與跨 CLI／MCP 重連。
- [x] RK-NEXT Stage 15 本機技術驗收。656 個底座／流程及 534 個 Studio 測例逐項通過；真人、macOS 與遠端 CI 另列最後驗收。
- [x] RK-NEXT Stage 16 本機候選 0.3.0、對話指南、乾淨工作區、實際安裝／更新／回退與交付文件。正式發布及最後人工驗收另行辦理。

- [x] 原始碼、Release 與本機採根層元件結構；流程位於 workflows/FLOW_*，狀態與日誌位於 flow_base。保留舊平面配置，ZIP 更新支援兩種路徑；驗證與回復見 docs/layout-migration.md（儲存庫根目錄）。

- [x] 0.2.14：訪談藍圖首次安裝、隔離試做、可續跑的宿主與人審待辦，驗證 Reel 音軌、字幕、直式成片與人工交付。

- [x] 0.2.13：宿主 ZIP 附件更新既有流程；Service／CLI／MCP 共用預覽、雜湊綁定、備份、回復與使用中阻擋，保留設定及成果。

- [x] 通用 action／宣告政策，底座無字幕依賴，移除字幕包不影響其他流程。
- [x] 字幕 VAD／逐區續跑、零 API、疑義原音與真人核准移植及測試。

- [x] 0.2.5：固定 large-v3 資源、正式預設與輸出追蹤資訊。
- [x] 0.2.5：Windows pkg_resources 相容依賴鎖、下載前匯入驗證、非空 worker 錯誤回報。
- [x] 0.2.5：資源與記憶體檢查、測試及完整性稽核文件，打包交付。

- [x] 0.2.4：解耦流程資料夾、名稱、識別碼與 Python module，驗證改名後歷史及快取。
- [x] 0.2.4：生成流程薄啟動器，由底座準備資源及開啟指定流程；驗證路徑、離線與失敗重試。
- [x] 0.2.4：交付底座、字幕流程、複製範例的獨立壓縮包與完整原始碼。

- [x] 固定工作區、任務包、自然語言及無 uv/Python 的需求。
- [x] 修正 PowerShell 多 uv 路徑，完成實際 PowerShell 回歸測試。
- [x] 由 project_launcher.py 生成三平台雙擊入口。
- [x] 加入安裝狀態、日誌、繁體中文錯誤及重試。
- [x] 專案 CLI profile 結構驗證通過。
- [x] Linux 乾淨解壓、PATH 無 uv/Python、再次啟動、失敗保留測試。
- [x] 打包底座與完整原始碼，保留任務相容性。
- [ ] Windows CMD 雙擊與 macOS Finder 真機驗收（本環境不提供）。

- [x] 發行外層加入工作區／底座／流程 AGENTS.md，修正 Codex 未走既有 CLI 的指引缺口。
- [x] 驗證包裝指引與非互動 catalog／plan／run 入口；交付不改 wheel 的補丁。

- [x] 0.2.6 通用硬體快照與流程選擇鉤子；0.3.1 auto 裝置／profile 決策。
- [x] 偵測與顯式覆寫、未知／失敗、快取隔離測試；封裝及說明更新。

- [x] 醒目生命週期、真實長任務進度、用量收據與宿主未知狀態；自動測試與 Linux 實跑。

- [x] 0.2.7 固定 outputs 預設、分類契約及路徑保護。
- [x] 字幕 0.3.2 支援分類產物、人審操作與舊格式相容。
- [x] 驗證命令列／自然語言一致、搬移／續跑、防覆寫及封裝排除；更新說明與完整原始碼交付。

- [x] 0.3.3 保守處理字級時間異常，保留原資料與疑義聽審。
- [x] 0.2.8 通用 action context／失敗狀態，流程 recover-run 與一鍵恢復入口。
- [x] 驗證 checkpoint 完整性、禁止重辨識、人工保護、QA／SRT 匯出及完整打包。

- [x] 0.2.9 PowerShell 非互動命令 transcript、退出碼與 launch_id 關聯。
- [x] 結構化例外、validation row id、堆疊／因果鏈、敏感輸入排除；run/action/CLI/chat 共用。
- [x] 測試詳細錯誤持久化、各日誌一致、成功／失敗／密鑰遮罩及原流程相容，交付更新底座。

- [x] 0.2.10 統一 run/action/demo 的顯眼生命週期、可讀日誌及正文轉述契約。
- [x] 綁定 Codex Session、新舊累計格式、轉送 App Server 通知與起訖增量。
- [x] 0.2.10 完整回歸（221 passed）、封裝 wheel smoke 與完整原始碼交付。
