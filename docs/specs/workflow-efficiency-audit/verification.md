# 規格查核紀錄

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
