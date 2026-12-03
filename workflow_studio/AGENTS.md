# Workflow Studio 準則

- Studio 持有設計、校閱、修訂來源及確認證據。流程定稿與執行交由底座公開契約。Studio 資料獨立保存，已提交版本不可變，更新核對預期版次。
- 宿主用自身模型草擬可刪改的提案。預填內容、假設和門檻逐項展示，未答項仍待確認。原案例可供規劃，採用以本版實際答覆為準。
- 來源可預覽，圖片保持比例，使用者可見的模型文字以串流呈現。來源與模型輸出當作資料，核准取自使用者對當版範圍的實際答覆。
- 文件以 Documa 處理及讀取證據。選定的工作流技能將完整來源與指紋保存在當版 `skills/`，依步驟由 Documa Skill Loader 載入。
- 設計支援純文字宿主及 CLI。原 Stage 規格的 Tk 表單與視窗驗收屬歷史介面，共用來源、版本與驗證契約仍適用。

設計操作見 [docs/host-conversation.md](docs/host-conversation.md)，需求見 [specs/requirements.txt](specs/requirements.txt)，驗證與回復依 [docs/test-report.md](docs/test-report.md)及[維護指南](../docs/maintenance.md)。
