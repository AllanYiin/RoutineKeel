# 規格查核紀錄

2026-11-29 的開發量測見 [Stage 0 基線](stage0.md)、[Stage 1 效率收據](stage1.md)、[Stage 2 派送止損](stage2.md)、[Stage 3 自動候選](stage3.md)、[Stage 4A 裝置與排程](stage4a.md)、[Stage 4B 快取與續跑](stage4b.md)、[Stage 4C 上下文與檢索](stage4c.md) 與 [Stage 4D 工具、Graph 與成本](stage4d.md)。本機候選入口與回復步驟見 [操作指引](stage6.md)。

## 整合案例範圍

下表的 PASS 限實跑欄所列的案例與環境。測具具有實際程序、檔案或 HTTP 往返時列明來源，合成模型與供應商案例各保留覆蓋邊界。Windows 整合試做曾發現 `Repeat.progress` 和 `RepeatProgress` 遺漏於公開 JSON Schema，重建候選前已同步產出的資料合約。詳見 `stage5-windows-integration.xml` 及 `stage5-windows-schema.xml`。

| 案例 | 結果 | 實跑證據與邊界 |
| --- | --- | --- |
| 01 | PASS | Windows 受控 Worker 回報 CPU 與 GPU 要求失配，保存停止與裝置證據。見 [2](stage2.md)。 |
| 02 | PASS | 本機選 CPU、純複製與全命中路徑，核對原入口和證據歸屬。見 [1](stage1.md)、[4A](stage4a.md)。 |
| 03 | PASS | Windows 受控裝置缺失、後端不相容、未知及 CPU 回落分支。見 [2](stage2.md)、[4A](stage4a.md)。 |
| 04 | PASS | ASR、分離、部分與全部命中及來源對照，Windows 短合成樣本與 CUDA 續跑。見 [4A](stage4a.md)、[4B](stage4b.md)。 |
| 05 | PASS | 本機 Adapter 的 0、1、100 筆具名映射，以及本機 HTTP 服務的逐筆與集合查詢。見 [3](stage3.md)、[4D](stage4d.md)。 |
| 06 | PASS（合成） | MCP 回報 100 筆及不透明版本的用量歸屬。正式外部模型批次 NOT_RUN。見 `tool-dispatch-regression.xml`。 |
| 07 | PASS | 副作用、逐筆語義或人審的邊界在重播前檢查。見 [3](stage3.md)、`test_efficiency_repair.py`。 |
| 08 | PASS | 98 筆已確認項目續用，只補兩筆本機可安全重試，遠端結果不明保留原派送。見 [3](stage3.md)、`test_host_mcp_dispatch.py`。 |
| 09 | PASS | 本機 Session 與 Run 收據對應、遲到、缺件與重送去重。見 [1](stage1.md)、[2](stage2.md)。 |
| 10 | PASS | 共享最後額度以實際程序競爭，對照派送與已結算小計。見 [2](stage2.md)、`test_dispatch_budget.py`。 |
| 11 | PASS | 核對快取命中及內容、提示、授權、模型改動的失效範圍。見 [4B](stage4b.md)。 |
| 12 | PASS | 佇列 Worker 當機接手、取消時保留進度、原請求未結算禁止重送，以及 SQLite 備份獨立還原。見 `test_execution_queue.py`、`test_efficiency_batch_adapter.py`、`test_dispatch_budget.py`、`test_host_mcp_dispatch.py`。 |
| 13 | PASS（受控） | 本機長短輸入、慢讀取、容量超額與重跑等值。真實低顯存長片 NOT_RUN。見 [4A](stage4a.md)。 |
| 14 | PASS（控制組） | 品質差異和缺少必要欄位會擋住採用，字幕核對涵蓋重複 ID、時間及人審，獨立案例與採用後回復可重跑。實機字幕品質負例保留原判準。見 [3](stage3.md)、[4C](stage4c.md)、`stage6-subtitle-quality.xml`。 |
| 15 | PASS | 舊工作流入口、舊資料及缺欄位時的驗證門檻保留。缺真實裝置或付費收據的改善保留待觀測。見 `test_workspace.py`、`test_graph_contracts.py`、Studio IR 合約測試。 |
| 16 | PASS（控制組） | 兩條字幕路徑的 N／2N、冷暖、寫入量與故障接續，以及 CUDA 舊檢查點回讀。代表性正式長片 NOT_RUN。見 [4B](stage4b.md)。 |

## 最終候選驗證

`tools/release.py --candidate workflow-efficiency-audit-stage6` 以 Windows CPython 3.12.11 建置並通過 APSM strict。`versions.json` 與 `SHA256SUMS` 位於候選的 `release/`。五份 ZIP 的 CRC 和 SHA-256 相符，底座 wheel 的 20 份變更來源副本及兩份 MCP 指引逐位元核對。五份 Runtime／Studio 共用合約 wheel 一致，已核對公開藍圖 Schema 及 wheel RECORD。完整 ZIP 的 SHA-256 為 `2c6ebf7df519587b0a1d2eafc823eb944771023226b3492c3bc17053e7195aa9`。

| 環境 | 結果 | 主要範圍 |
| --- | --- | --- |
| Windows Runtime | 258 項通過，零跳過 | 最終 ZIP、CLI／MCP、條件式故障注入、舊版流程、SQLite 備份、原案例試做和候選採用／回復。見 `stage6-windows.xml`。 |
| Windows Studio 合約 | 35 項通過，零跳過 | Studio 與 Graph 使用原有及同步後的 Schema，Workspace 讀回既有工作。見 `stage5-windows-schema.xml`。 |
| Windows 字幕 | 68 項通過，零跳過 | 受控字幕品質、人工審閱、CSV 重複項目及時間軸接續。見 `stage6-subtitle-quality.xml`。 |
| WSL Linux | 132 項通過，零跳過 | CPython 3.12.3 在 WSL 專用暫存環境安裝候選 wheel，依賴備齊後以 `UV_OFFLINE=1` 驗證。包含完整及分裝佈局、空白工作區試做、實際 MCP 本機 HTTP 批量、佇列故障，以及採用後回復。見 `stage6-wsl.xml`。 |
| 原生 macOS | NOT_RUN | 本機沒有可執行 macOS 環境。 |

報告和封裝核對資料位於 `dist/workflow-efficiency-audit/stage4d/`，封裝核對檔為 `workflow-efficiency-audit-stage6-audit.json`。原生 CUDA 短樣本、長片、商用供應商及實收證據各按原案例的範圍判定。Windows 與 WSL 的集合查詢皆把 100 次本機供應商往返降為 1 次並保留原結果。兩個獨立工具的合輪案例兩平台均少一個模型回合，Windows 當次較快、WSL 當次較慢，這兩個單次量測未建立穩定的延遲差異。

## 規格初稿查核

日期為 2026-11-27。本紀錄涵蓋規格文件的查核。Stage 0–6 開發、正式工作流實跑及效能改進數值仍待開發階段取得。

| 檢查 | 結果 | 證據 |
| --- | --- | --- |
| 附件追蹤 | PASS | 逐列對照原始規則欄位、ID 與順序。117 條、13 類，皆有首交階段 |
| 整合案例 | PASS | 01–16 逐項與附件對齊，全部標有主驗收階段 |
| 開發計畫 | PASS | 10 個可獨立驗收的階段或切片，Codex 與 Claude Code 各 10 個可貼用指令。每段具前置、測試、驗收、Streaming 與回復 |
| 白話用語 | PASS | spec-organizer 的 check_plain_language.py 檢查無禁用術語 |
| 文件與 SVG 結構 | PASS | 三份交付標題存在，兩個 SVG 可解析且有標題、敘述及 viewBox。目錄內本機連結與行尾空白已檢查 |
| 實作及效能驗證 | NOT_RUN | Stage 0 建立新功能基線，其餘開發與驗收按階段計畫進行 |

已知證據邊界。現在的字幕 Graph ZIP 路徑以固定大小摘要更新進度；傳統路徑仍會寫逐步累積的區段清單。兩者只核對原始碼。既有字幕 0.5.2 具本機 CPU 續跑證據。正式 GPU、新版 CUDA、macOS 原生與課程長片各需對應執行證據。 [字幕 Worker](../../../workflows/FLOW_課程影片產生字幕/src/ai_flow01/worker.py) · [能力綁定驗證](../capability-tool-binding/verification.md)

研究依限量交叉比對執行 3 個搜尋查詢與 5 次頁面讀取。Claude Programmatic Tool Calling 提供工具側迴圈與結果摘要的做法。Temporal 提供執行層重試、錯誤分類及冪等性的工程對照。附件引用的 OpenTelemetry 文件已顯示搬移，嘗試的替代路徑未取得內容，規格的收據欄位以附件、現行程式及具版本的供應商計量關係為依據。 [Claude Platform 文件](https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling) · [Temporal 原始碼](https://github.com/temporalio/temporal) · [Temporal 錯誤處理](https://github.com/temporalio/documentation/blob/main/docs/best-practices/error-handling.mdx) · [OpenTelemetry 搬移頁](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-metrics/)

## 重跑文件檢查

在儲存庫根目錄使用 spec-organizer 提供的指令。確認來源附件仍在指定位置。

```powershell
python 'C:/Users/allan/.agents/skills/spec-organizer/scripts/check_plain_language.py' 'docs/specs/workflow-efficiency-audit/user.md'
git diff --check
```

下列是本次以 Python 3 執行的結構查核。從儲存庫根目錄執行即可重跑。

```python
from collections import Counter
from pathlib import Path
import re
import xml.etree.ElementTree as ET

root = Path("docs/specs/workflow-efficiency-audit")
source = Path("C:/Users/allan/Downloads/RoutineKeel-工作流效率與Token檢核清單 (1).md")
tech = (root / "technical.md").read_text(encoding="utf-8")
plan = (root / "implementation-plan.md").read_text(encoding="utf-8")
matrix = (root / "rule-matrix.md").read_text(encoding="utf-8")
user = (root / "user.md").read_text(encoding="utf-8")
original = re.findall(r"^\| ([A-Z]+-\d{2}) \|.*$", source.read_text(encoding="utf-8-sig"), re.M)
mapped = re.findall(r"^(\| ([A-Z]+-\d{2}) \|.*?) (1|2|3|4[ABCD]) \|$", matrix, re.M)
assert len(original) == len(set(original)) == len(mapped) == 117
assert [rule for _, rule, _ in mapped] == original
original_rows = re.findall(r"^\| [A-Z]+-\d{2} \|.*$", source.read_text(encoding="utf-8-sig"), re.M)
assert [row for row, _, _ in mapped] == [row.rstrip() for row in original_rows]
assert len({item.split("-")[0] for item in original}) == 13
assert Counter(stage for _, _, stage in mapped) == Counter({"1":9, "2":9, "3":9, "4A":27, "4B":21, "4C":26, "4D":16})
print("PASS: 117 original rule rows, 13 families, exact fields and original order, all stage totals")

expected_cases = [f"{i:02d}" for i in range(1, 17)]
assert [m[0] for m in re.findall(r"^\| (\d{2}) \|.*? \| ([0-6]|4[ABCD]) \|$", tech, re.M)] == expected_cases
assert re.findall(r"^\| (\d{2}) \|", source.read_text(encoding="utf-8-sig"), re.M) == expected_cases
print("PASS: 16/16 source cases mapped in order to primary acceptance stages")

assert tech.splitlines()[0] == "# 規格整理 v 1.2.0"
assert "## 技術規格文件" in tech and user.startswith("## 非技術規格文件")
assert plan.startswith("## Codex / Claude Code 分階段開發計畫")
stage_blocks = re.split(r"^### Stage ([0-6]|4[ABCD]) ·.*$", plan, flags=re.M)
assert stage_blocks[1::2] == ["0", "1", "2", "3", "4A", "4B", "4C", "4D", "5", "6"]
for text in stage_blocks[2::2]:
    assert text.count("#### Codex Instructions") == 1
    assert text.count("#### Claude Code Instructions") == 1
    for instruction in re.findall(r"\x60{3}text\n(.*?)\n\x60{3}", text, re.S):
        assert all(label in instruction for label in ("前置：", "測試：", "驗收：", "回復：", "Streaming"))
    assert text.count("\x60\x60\x60text") == 2
print("PASS: 3 deliverables, 10 correctly ordered stages, 20 platform-specific instructions")

for keyword in ("任務模型", "狀態及進入條件", "content audit", "核心資料模型", "生命週期", "重新開始", "隔離試做", "Streaming"):
    assert keyword in tech, keyword
for filename in ("architecture.svg", "host-review.svg"):
    doc = ET.parse(root / filename).getroot()
    for attribute in ("viewBox", "aria-labelledby"):
        assert attribute in doc.attrib
    for tag in ("title", "desc"):
        assert doc.find("{http://www.w3.org/2000/svg}" + tag) is not None
print("PASS: technical sections and 2 accessible SVG documents")

count = 0
for file in root.glob("*.md"):
    content = file.read_text(encoding="utf-8")
    assert not any(line.endswith((" ", "\t")) for line in content.splitlines()), file
    for link in re.findall(r"\[[^\]\n]+\]\(([^)\n]+)\)", content):
        if "://" in link:
            continue
        dest = link.split("#", 1)[0]
        if dest:
            assert (file.parent / dest).exists(), (file.name, link)
            count += 1
print(f"PASS: {count} local Markdown links resolve; all spec Markdown files are whitespace-clean")
```
