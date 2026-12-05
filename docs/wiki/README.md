# Wiki 原稿與維護方式

讀者入口為 [RoutineKeel Wiki 首頁](Home.md)。本目錄提供 10 頁繁體中文 Wiki、側欄與頁尾，以產品定位及已開發功能為主，另提供入門、操作與技術參考。

## 文件範圍

| 頁面 | 主要類型 | 讀者與目的 |
| --- | --- | --- |
| Home | 說明 | 新讀者的導航與產品摘要 |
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

本次使用 GitHub API 確認倉庫、Releases 與版本，並以原始碼檢查功能邊界。環境無可用 Documa MCP／CLI，文件證據改由儲存庫原文讀取。未執行產品回歸、供應商呼叫或跨平台驗收。

## 發布位置

本目錄是可審閱的 Wiki 原稿，不代表 GitHub Wiki 已發布。查核時倉庫 `has_wiki=true`，但 Wiki URL 返回專案首頁、Wiki Git clone 未取得內容，網頁端未登入。完成首次 Wiki 建立及具備對應登入／Git 存取後，可發布以下頁面。

保留 `Home.md`、`_Sidebar.md`、`_Footer.md` 的檔名；其他頁面的檔名也是 Wiki 頁面名稱。此 README 只供原稿維護，不發布為 Wiki 頁面。

### 將原稿轉成 Wiki 連結

原稿使用一般 Markdown 的相對 `.md` 連結，便於在 repository／PR 閱讀；GitHub Wiki 的頁面連結改用不含 `.md` 的名稱。以下完整 Python 程式只匯出到新的本機目錄，不連網、不提交，也不覆寫既有目錄。

將程式另存為 `export_routinekeel_wiki.py`：

```python
import argparse
import re
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Export RoutineKeel Wiki Markdown")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    files = sorted(p for p in source.glob("*.md") if p.name != "README.md")
    if not files or not (source / "Home.md").is_file():
        parser.error("Source must contain Home.md and Wiki Markdown pages")
    pages = {p.stem for p in files}
    converted = {}
    pattern = re.compile(r"\]\(([A-Za-z0-9_-]+)\.md(#[^)]*)?\)")

    def replace_link(match):
        if match[1] not in pages:
            raise ValueError(f"Unknown Wiki page: {match[1]}")
        return f"]({match[1]}{match[2] or ''})"

    for path in files:
        converted[path.name] = pattern.sub(replace_link, path.read_text(encoding="utf-8"))
    args.output.mkdir(parents=True, exist_ok=False)
    for name, content in converted.items():
        (args.output / name).write_text(content, encoding="utf-8")
    print(f"Exported {len(converted)} pages to {args.output.resolve()}")


if __name__ == "__main__":
    main()
```

從儲存庫根目錄執行，`../RoutineKeel-wiki-export` 必須尚未存在：

```text
python export_routinekeel_wiki.py --source docs/wiki --output ../RoutineKeel-wiki-export
```

先在 GitHub Wiki 建立首次 Home 頁，再以有權限的身分 clone `https://github.com/AllanYiin/RoutineKeel.wiki.git`。檢查既有頁面與差異後，將匯出檔放入 Wiki checkout，提交並推送。若已有同名內容，先比較再整合，避免直接蓋掉他人修改。

**發布後驗證：** Home、側欄及所有頁面可開啟；頁間連結導向 Wiki；來源連結仍指向固定提交；程式區塊、表格及繁體中文顯示正常。保留 Wiki commit 以供回復。

## 維護規則

1. 更新前確認 `main`、目標 Release、套件版本與實際驗收紀錄，分開記錄 SHA 與候選範圍。
2. 功能變更同步更新 Features、對應操作頁、Versions-and-Limitations；新公開參數再更新整合頁。
3. 保留「已實作」、「特定候選已驗證」、「未執行／受阻」的證據差異。規格、程式存在及 mock 測例不能取代真實環境驗收。
4. 檢查所有頁間連結、來源路徑、版本值及程式碼區塊，並核對已過時的舊文件。
5. 發布後以實際頁面走查。本次原稿的 GitHub Wiki 畫面驗證尚未執行。

## 建議優先補齊的後續文件

下一份最有價值的文件是 **0.5.7 同版安裝與真人驗收紀錄**：逐一列出平台、CPU、候選雜湊、宿主版本、Documa 就緒、首次設計、接續與正式成果下載。其後再補真實外部供應商資格及 ToolAnything 相應 WSL 正式效能收據。

## 本次文件檢查

- 13 份 Markdown 的程式碼圍欄閉合、占位文字與空白檢查通過。
- 126 個 Markdown 連結已檢查；68 個固定來源連結的檔案／目錄在指定 Git 提交存在，頁間目標也存在。這是路徑檢查，不宣稱所有網址均已逐一 HTTP 開啟。
- JSON 與 TOML 設定範例可解析；Python 匯出範例可編譯並實際輸出 12 份 Wiki 頁面，所有匯出頁間連結均有目標。
- 通用文件品質掃描已執行。其教學英文關鍵字與 API reference 固定欄位規則不完全適用此份繁中產品 Wiki，相關提示保留為人工審查項；已核對前置條件、操作步驟、成功標準、錯誤處理、版本與來源。
- 未執行產品功能回歸、真實供應商呼叫、跨平台驗收或 GitHub Wiki 發布後畫面走查。
