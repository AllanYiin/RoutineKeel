# Mermaid 輸出、平台相容與進階陷阱

只在需要 HTML／React 輸出、主題設定、跨平台排錯或已知 parser 陷阱時載入。

## 導覽

- Markdown 與 Artifact 輸出
- 常見錯誤與主題設定
- edge label、HTML tag、linkStyle、subgraph direction
- 平台版本與新圖型相容性
- Front Matter、init 指令與 Gantt 注意事項
## 輸出格式指引

### 在 Markdown 中
使用 mermaid code block（三個反引號 + mermaid）

### 在 Artifact 中（渲染更穩定，推薦）

HTML artifact 範本：
```html
<!DOCTYPE html>
<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<script type="module">
import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
mermaid.initialize({
  startOnLoad: true,
  theme: 'default',
  themeVariables: {
    fontFamily: '"Noto Sans TC", "Microsoft JhengHei", "PingFang TC", sans-serif'
  }
});
</script>
</head>
<body>
<pre class="mermaid">
<!-- 圖表程式碼放這裡 -->
</pre>
</body>
</html>
```

更多 React artifact 範本見 references/react-template.md

***

## 常見錯誤排除

| 錯誤現象 | 原因 | 解法 |
|---------|------|------|
| 節點不顯示 | 中文含括號 | 用雙引號包裹整個標籤 |
| Parse error | 特殊符號衝突 | 將標籤加雙引號 |
| ER 圖欄位報錯 | 欄位名含中文 | 改用英文欄位名，用 comment 加中文 |
| 序列圖亂碼 | 編碼問題 | 確保檔案為 UTF-8 |
| Class 方法錯誤 | 中文方法名 | 改用英文方法名 |
| Gitgraph branch 錯誤 | 中文 branch 名 | 改用英文 branch 名 |
| 中文顯示方塊 | 缺乏字型 | 設定 themeVariables.fontFamily |

***

## 主題設定

```javascript
mermaid.initialize({
  theme: 'default',  // default | dark | forest | base | neutral
  themeVariables: {
    fontFamily: '"Noto Sans TC", "Microsoft JhengHei", sans-serif'
  }
});
```

***

## 從論壇歸納的進階陷阱（新增）

以下議題來自 GitHub Issues、Obsidian Forum、Stack Overflow、DEV Community 等論壇的實際回報，屬於官方文件未明確說明的隱藏地雷。

***

### 議題 1：`AND` / `OR` 在邊標籤中是保留關鍵字

**論壇來源**：技術部落格 CSMAIR、GitHub mermaid-js（多個 issue）

**現象**：即使用引號包裹，在邊標籤（edge label）中使用 `AND` 或 `OR` 仍可能導致 Parse error。

```
# 危險：AND / OR 在邊標籤會觸發 parser 邏輯運算子解析
flowchart LR
    Tester -->|"q=[cond1, AND, cond2]"| API   ← 可能報錯

# 安全：用底線包裹或換用符號
flowchart LR
    Tester -->|"q=[cond1, _AND_, cond2]"| API  ← 安全
    Tester -->|"q=cond1 + cond2"| API          ← 安全（AND 語義用 +）
    Tester -->|"q=cond1 / cond2"| API          ← 安全（OR 語義用 /）
```

**根本原因**：Mermaid 的內部 parser 把 `AND`/`OR` 當作邏輯運算子 token，在某些 rendering context 下就算有引號也無法完全隔離。

**規則**：邊標籤中避免使用純大寫的 `AND`、`OR`；需要時用 `_AND_`、`+`、或中文「且」「或」替代。

***

### 議題 2：角括號 `<...>` 被 HTML renderer 解析為 HTML tag

**論壇來源**：CSMAIR 技術部落格（Dec 2025）、GitHub mermaid-js #5498

**現象**：在 HTML-based 渲染器（VS Code Markdown PDF、Obsidian、GitHub Pages 等）中，角括號內**純英文**的內容會被解析為 HTML tag，導致 Parse error。

```
# 危險：純英文角括號 → 被誤解為 HTML tag
A -.->|"200(rows=<row>)"| T          ← 誤解為 <row> tag，報錯
A -.->|"200(rows=<unchanged>)"| T    ← 誤解為 <unchanged> tag，報錯

# 特別危險：真正的 HTML tag 名稱（即使加了其他字元仍失敗）
A -.->|"200(rows=<meta값유지>)"| T   ← 仍失敗！<meta 被識別為 HTML meta tag

# 安全：加入非英文字元或數字打破 HTML tag 模式
A -.->|"200(rows=<1row>)"| T         ← 安全（有數字）
A -.->|"200(rows=<資料列>)"| T       ← 安全（有中文）
A -.->|"200(rows=<row_數量>)"| T     ← 安全（有底線+中文）
```

**危險 HTML tag 名稱黑名單**（加中文字元仍失敗）：
`<meta>`, `<div>`, `<span>`, `<a>`, `<p>`, `<br>`, `<script>`, `<style>`, `<input>`, `<form>`, `<head>`, `<body>`, `<html>`

**規則**：邊標籤或節點標籤中若含角括號，要麼改用中文字元取代英文，要麼用 `#60;`（`<`）和 `#62;`（`>`）逸出碼。

```
# 最安全：用逸出碼
A -->|"狀態: #60;active#62;"| B
```

***

### 議題 3：`linkStyle` 中 hex 色碼放最後一個屬性會報錯

**論壇來源**：GitHub mermaid-js #5498（May 2024，狀態：Open）

**現象**：`#` 開頭的 hex 色碼如果是 `linkStyle` 屬性的**最後一個**，會被 parser 當作 Mermaid entity code（如 `#35;`）觸發 Parse error。

```
# 危險：hex 色碼在最後一個屬性位置
linkStyle 0 stroke-width:4px,stroke:#FF69B4    ← Parse error！
linkStyle 0 color:red,stroke:#FF69B4           ← Parse error！

# 安全方法 1：確保 hex 色碼不在最後（後面再接其他屬性）
linkStyle 0 stroke:#FF69B4,stroke-width:4px    ← 安全（hex 不在最後）

# 安全方法 2：用 CSS 具名色取代 hex（適合常用色）
linkStyle 0 stroke-width:4px,stroke:HotPink    ← 安全
linkStyle 0 stroke-width:4px,stroke:deepskyblue ← 安全

# 安全方法 3：在 hex 色碼後加分號結尾
linkStyle 0 stroke-width:4px,stroke:#FF69B4;   ← 某些版本可用
```

**根本原因**：Mermaid parser 的 `#` 符號處理邏輯在行尾位置有 bug，會誤當 entity code 處理。此 bug 在 v10.9.0、v11.x 均存在（截至 2025 仍 Open）。

**最佳實踐**：`linkStyle` 時永遠把 hex 色碼排在第一個屬性，或改用 CSS 具名色。

***

### 議題 4：subgraph 的 `direction` 指令在多數情況下無效

**論壇來源**：GitHub mermaid-js #2509, #3096, #4648, #4738, #6427, #6438（均為 Open/持續回報）

**現象**：在 `subgraph` 內設定 `direction` 指令，實際上**不起作用**或行為不一致，這是一個長期存在的已知 bug。

```
# 以下寫法語法正確但 direction 實際上常被忽略：
flowchart TD
    subgraph 群組A
        direction LR     ← 看起來合法，實際上常無效
        A --> B
    end
    subgraph 群組B
        direction TB     ← 同上，常被忽略
        C --> D
    end
```

**已知觸發條件**：
1. 當 subgraph 內的節點有連線指向 subgraph **外部**節點時，子圖 direction 被外層方向覆蓋
2. 當全域方向是 `TD` 且子圖也設 `direction TD`，某些版本直接報 Parse error（#6427）
3. 巢狀 subgraph 超過 2 層後，direction 繼承行為完全不可預期

**規則與替代方案**：
```
# 替代方案 1：不在 subgraph 內用 direction，接受外層方向
flowchart LR
    subgraph 群組A
        A --> B
    end

# 替代方案 2：改用多個獨立圖表表達不同方向

# 替代方案 3：改用 Architecture 圖（v11+，原生支援混合方向）
architecture-beta
    group groupA(cloud)[群組A]
    service a(server)[A] in groupA
    service b(server)[B] in groupA
```

**警告**：不要在文件中記錄「subgraph direction 可以設定子圖方向」，會誤導讀者。此功能的 Issues 從 2021 到 2025 持續未修復。

***

### 議題 5：各平台/工具的 Mermaid 版本差異導致圖表類型不支援

**論壇來源**：Obsidian Forum 多篇（2023–2025）、GitHub Mermaid-Chart/vscode-mermaid-preview #145

**現象**：在某個平台測試成功的圖表，換到另一個平台出現 "No diagram type detected" 錯誤。

**各平台 Mermaid 版本落後情況（2025 年觀察）**：

| 平台/工具 | 已知問題 | 說明 |
|----------|---------|------|
| Obsidian | 常落後 2–3 個大版本 | `timeline`、`block`、`packet`、`kanban`、`architecture` 等新圖表常不支援 |
| VS Code 原生 Markdown Preview | 版本固定於 VS Code 發布時 | 需安裝第三方 extension 才能使用新語法 |
| GitHub | 更新較及時 | 通常支援到 v10+ |
| GitLab | 中等速度更新 | 偶有落後 |
| Notion | 整合版本較舊 | 只支援基本圖表 |
| Claude.ai Artifacts | 透過 CDN 載入，可指定版本 | 指定 `@11` 可用最新功能 |

**各圖表類型最低版本需求**：

| 圖表類型 | 引入版本 | Obsidian 常見狀態 |
|---------|---------|----------------|
| flowchart / sequenceDiagram | v0.x | 穩定支援 |
| classDiagram | v8.x | 穩定支援 |
| stateDiagram-v2 | v8.x | 穩定支援 |
| mindmap | v9.4+ | 部分版本不支援 |
| timeline | v9.4+ | 常不支援 |
| gitgraph | v9.0+ | 大多支援 |
| xychart-beta | v10.3+ | 較少平台支援 |
| block | v11.0+ | 多數平台不支援 |
| architecture-beta | v11.0+ | 多數平台不支援 |
| kanban | v11.4+ | 極少平台支援 |
| packet-beta | v11.0+ | 多數平台不支援 |
| radar | v11.4+ | 極少平台支援 |

**規則**：
- 為**最廣相容性**（Obsidian、GitHub、GitLab 通用）：只用 v9.x 以前穩定的圖表類型
- 確認目標平台版本後再使用新功能
- Claude.ai Artifacts 可直接指定最新版：`https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs`

***

### 議題 6：Front Matter（`---`）與 `%%{init:...}%%` 指令的版本與平台相容性

**論壇來源**：Obsidian Forum #51541、GitHub mermaid-js 多個 issues

**兩種設定方式的差異**：

| 特性 | Front Matter（`---`） | `%%{init:...}%%` 指令 |
|-----|-------------------|---------------------|
| 引入版本 | v10.0+ | v8.x+ |
| 語法 | YAML 格式 | JSON-like 格式 |
| 平台相容性 | 較差（v10+ 才支援） | 較佳（v8 起廣泛支援） |
| 功能 | title + config | config only |

**Front Matter 正確語法**（v10+）：
```
***
title: 我的流程圖
config:
  theme: base
  flowchart:
    htmlLabels: false
  themeVariables:
    primaryColor: "#e8f4f8"
***
flowchart TD
    A --> B
```

**`%%{init}%%` 指令正確語法**（v8+ 廣泛相容）：
```
%%{init: {'theme': 'base', 'themeVariables': {'primaryColor': '#e8f4f8'}}}%%
flowchart TD
    A --> B
```

**常見錯誤**：
```
# 錯誤：Front Matter 縮排用 Tab（YAML 不允許 Tab）
***
config:
  theme: base    ← 這裡其實是 Tab 縮排，會報錯，必須用空格
***

# 錯誤：Obsidian 舊版不支援 Front Matter，用了等於圖表整個不渲染
***
title: 測試
***
classDiagram    ← Obsidian 舊版報 Parse error on line 1

# 錯誤：%%{init}%% 使用單引號以外的引號格式
%%{init: {"theme": "base"}}%%   ← 某些平台不接受雙引號，用單引號更穩
%%{init: {'theme': 'base'}}%%   ← 建議格式

# 正確：不確定平台版本時，theme 用 %%{init}%%，不用 Front Matter
%%{init: {'theme': 'forest'}}%%
flowchart LR
    A --> B
```

**規則**：
- 需要**最大相容性**時：用 `%%{init:...}%%`，不用 Front Matter
- 只在 Claude.ai Artifacts 或確定 v10+ 的環境才用 Front Matter
- Front Matter 的 YAML 縮排必須用**空格（2格）**，絕對不能用 Tab

***

### 議題 7：Gantt 圖的 `dateFormat` 與 `axisFormat` 差異、以及任務數量上限

**論壇來源**：GitHub mermaid-js-cli #784、GitHub mermaid-live-editor discussion #1386

**`dateFormat` vs `axisFormat` 的常見混淆**：

| 指令 | 作用 | 預設值 |
|-----|------|--------|
| `dateFormat` | **輸入**格式：你在程式碼裡寫的日期格式 | `YYYY-MM-DD` |
| `axisFormat` | **輸出**格式：X 軸顯示的日期格式 | `YYYY-MM-DD` |

```
# 常見誤解：設了 dateFormat 以為軸上顯示也會改 → 不會！
gantt
    dateFormat DD-MM-YYYY         ← 輸入格式改為 DD-MM-YYYY
    title 甘特圖
    section 階段一
        任務A: 01-01-2025, 30d   ← 輸入要符合 dateFormat

# 要改軸上顯示，需要另外設 axisFormat
gantt
    dateFormat YYYY-MM-DD
    axisFormat %m/%d             ← 顯示格式改為月/日
    title 甘特圖
    section 階段一
        任務A: 2025-01-01, 30d
```

**任務數量靜默失敗問題**：

```
# Bug：gantt 任務超過約 15 個時，可能靜默失敗（不報錯但不渲染）
gantt
    dateFormat YYYY-MM-DD
    section 階段
        任務1: 2024-01-01, 7d
        任務2: after 任務1, 7d
        ... （超過 ~15 個任務）
        任務16: after 任務15, 7d  ← 可能完全不顯示，且無錯誤訊息
```

**解法**：超過 10 個任務時，考慮拆分成多個 gantt 圖，或改用 timeline 圖表。

**`axisFormat` 常用格式碼（基於 moment.js）**：

| 格式碼 | 輸出範例 | 說明 |
|-------|---------|------|
| `%Y-%m-%d` | 2025-01-15 | 完整日期 |
| `%m/%d` | 01/15 | 月/日 |
| `%b %d` | Jan 15 | 英文月縮寫 |
| `%Y-Q%q` | 2025-Q1 | 年-季度（v10+） |
| `%W週` | 03週 | 第幾週 |

***

更多細節見 references/ 目錄：
- **references/use-case-guide.md — 需求導向選圖指南（從情境找對圖表）** ← 優先查閱
- references/advanced-examples.md — 進階圖表範例
- references/react-template.md — React artifact 模板
- references/troubleshooting.md — 詳細排錯指引
