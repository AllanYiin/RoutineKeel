# Wiki 原稿與維護方式

讀者入口為 [RoutineKeel 一般使用指南](Home.md)。本目錄另提供 [技術文件目錄](Technical-Home.md)、操作與技術參考，以及共用的側欄與頁尾。

## 文件範圍

| 頁面 | 主要類型 | 讀者與目的 |
| --- | --- | --- |
| Home | 入門指南 | 一般知識工作者理解用途並開始試做 |
| Technical-Home | 說明 | IT 人員與維護者查閱原產品摘要與技術文件目錄 |
| Product-Positioning | 說明 | 評估產品適用性 |
| Features | 參考 | 查已實作能力及條件 |
| Getting-Started | 教學 | 建立工作區並完成第一次使用 |
| Workflow-Design | 操作指南 | 設計、定稿、更新、回退與分享 |
| Execution-and-Delivery | 操作指南 | 執行、校閱、正式交付及用量解讀 |
| Integrations | 參考 | 宿主、n8n、SDK、Documa 與 ToolAnything |
| Architecture | 說明 | 元件、識別碼與資料邊界 |
| Versions-and-Limitations | 參考 | 版本、證據範圍與缺口 |
| FAQ | 疑難排解 | 依症狀定位下一步 |

基準為 2026-12-05 的 `main@5b04618bf71dedc5dc13ec0a6e78443b48177f34` 與公開 0.5.7 發行。來源連結固定到該提交，避免 `main` 改變後無法重現文件依據。外部整合只描述本專案實作；未重新驗收第三方服務。

技術文件初版使用 GitHub API 確認倉庫、Releases 與版本，並以原始碼檢查功能邊界。一般使用指南依技術文件的既有功能與限制編寫。

## 發布位置

本目錄是可審閱的 Wiki 原稿。請透過 PR 修改，合併至 `main` 後由 [Publish Wiki](../../.github/workflows/publish-wiki.yml) 發布到 [GitHub Wiki](https://github.com/AllanYiin/RoutineKeel/wiki)。修改本目錄或發布 workflow 會觸發同步，也可在 Actions 的 **Publish Wiki** 選擇 `main` 手動執行。

首次發布前，請以有 Wiki 編輯權限的 GitHub 帳號開啟 Wiki 分頁並儲存 `Home`，讓 GitHub 建立 `RoutineKeel.wiki.git`。若 workflow 已因缺少首頁而失敗，建立首頁後可手動重跑。

保留 `Home.md`、`_Sidebar.md`、`_Footer.md` 的檔名。其他頁面的檔名也是 Wiki 頁面名稱。此 README 只供原稿維護。

發布時會以 `main` 原稿更新同名頁面，並透過 Wiki Git 裡的 `.routinekeel-wiki-pages` 記錄已同步的頁面。原稿刪除或改名時，Action 只會清理先前同步過的頁面。首次同步前請先將需要保留的同名 Wiki 修改合併回原稿。每次發布都保留 Wiki Git 歷史，內容相同時略過提交。

### 本機預覽

預覽與 Action 共用 [匯出程式](export_wiki.py)。程式會移除頁間連結的 `.md` 副檔名，保留頁內錨點與原有完整網址。Action 另用 `--wiki-url` 產生 Wiki 絕對連結。從儲存庫根目錄執行，輸出路徑須為新目錄。

```text
python docs/wiki/export_wiki.py --source docs/wiki --output ../RoutineKeel-wiki-export
```

發布後從 Actions 摘要取得來源與 Wiki 的 commit，開啟 Wiki 首頁和側欄核對頁面、頁間連結、固定提交的來源連結，以及程式區塊、表格和繁體中文顯示。

## 維護規則

1. 更新前確認 `main`、目標 Release、套件版本與實際驗收紀錄，分開記錄 SHA 與候選範圍。
2. 功能變更同步更新 Features、對應操作頁、Versions-and-Limitations；新公開參數再更新整合頁。
3. 保留「已實作」、「特定候選已驗證」、「未執行／受阻」的證據差異。規格、程式存在及 mock 測例不能取代真實環境驗收。
4. 檢查所有頁間連結、來源路徑、版本值及程式碼區塊，並核對已過時的舊文件。
5. 發布後以實際頁面走查。本次原稿的 GitHub Wiki 畫面驗證尚未執行。

## 建議優先補齊的後續文件

下一份最有價值的文件是 **0.5.7 同版安裝與真人驗收紀錄**：逐一列出平台、CPU、候選雜湊、宿主版本、Documa 就緒、首次設計、接續與正式成果下載。其後再補真實外部供應商資格及 ToolAnything 相應 WSL 正式效能收據。

## 技術文件初版檢查

- 13 份 Markdown 的程式碼圍欄閉合、占位文字與空白檢查通過。
- 126 個 Markdown 連結已檢查；68 個固定來源連結的檔案／目錄在指定 Git 提交存在，頁間目標也存在。這是路徑檢查，不宣稱所有網址均已逐一 HTTP 開啟。
- JSON 與 TOML 設定範例可解析；Python 匯出範例可編譯並實際輸出 12 份 Wiki 頁面，所有匯出頁間連結均有目標。
- 通用文件品質掃描已執行。其教學英文關鍵字與 API reference 固定欄位規則不完全適用此份繁中產品 Wiki，相關提示保留為人工審查項；已核對前置條件、操作步驟、成功標準、錯誤處理、版本與來源。
- 未執行產品功能回歸、真實供應商呼叫、跨平台驗收或 GitHub Wiki 發布後畫面走查。
