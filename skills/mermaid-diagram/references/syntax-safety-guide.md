# Mermaid 語法安全與中文相容

只在需要處理中文、ID／label、保留字、逸出、換行或標點時載入。

## 導覽

- 核心原則與圖表速查
- 中文兼容規則
- 保留字與 ID／label 分離
- 逸出字元與換行
- 標點及 edge label 安全
## 核心原則

1. **先選對圖表類型**，再套用中文兼容規則
2. **中文節點標籤**在大多數圖表均可用，但有若干語法陷阱
3. **渲染環境決定字型**，skill 本身只控制語法正確性
4. **優先使用 Artifacts（React/HTML）**渲染 Mermaid，比 Markdown code block 更可靠

***

## 圖表類型速查

| 需求 | 使用類型 | 中文支援 |
|------|---------|---------|
| 程序/流程 | flowchart | 完整支援 |
| 系統互動/API | sequenceDiagram | 完整支援 |
| 物件導向 | classDiagram | 方法名建議英文 |
| 狀態機 | stateDiagram-v2 | 完整支援 |
| 資料庫設計 | erDiagram | 欄位名需英文 |
| 時程規劃 | gantt | 完整支援 |
| 比例分配 | pie | 完整支援 |
| 概念發散 | mindmap | 完整支援 |
| 時間事件 | timeline | 完整支援 |
| 矩陣分析 | quadrantChart | 完整支援，點名稱含特殊符號需加引號 |
| 系統架構（新版） | architecture-beta | 僅 v11+，標籤支援中文，ID 必須英文 |
| 看板/Sprint 管理 | kanban | 僅 v11.4+，標籤支援中文，ID 必須英文 |
| Git 歷史 | gitgraph | branch 名建議英文 |

***

## 中文兼容規則（必讀）

### 規則 1：含特殊字元的中文節點必須加引號

節點文字含有 ()[]{}:, 等符號時，必須用雙引號包裹整個標籤：

```
# 錯誤
A[用戶(User)] --> B

# 正確
A["用戶(User)"] --> B

# 錯誤
A[前端: React] --> B

# 正確
A["前端: React"] --> B
```

### 規則 2：erDiagram 欄位名只能用英文

```
# 正確
erDiagram
    用戶 {
        int id PK "主鍵"
        string name "姓名"
        string email "電子郵件"
    }

# 錯誤 - 欄位名不能用中文
erDiagram
    用戶 {
        int 編號 PK
    }
```

### 規則 3：classDiagram 避免純中文方法名

class 的方法名（method）建議用英文，屬性類型也用英文，class 名稱可用中文：

```
# 推薦（屬性名英文，class 名中文）
classDiagram
    class 用戶 {
        +String name
        +int age
        +login() bool
    }

# 可能有解析問題（避免中文方法名）
classDiagram
    class 用戶 {
        +登入() bool
    }
```

### 規則 4：sequenceDiagram participant 含空格加 as 別名

```
# 有空格時用 as 別名
sequenceDiagram
    participant FE as 前端系統
    participant BE as 後端 API
    FE->>BE: 發送請求

# 無空格時可直接用中文
sequenceDiagram
    participant 前端
    participant 後端
    前端->>後端: 呼叫API
```

### 規則 5：gitgraph branch 名稱用英文

```
# 正確：commit 訊息可用中文，branch 名用英文
gitgraph
    commit id: "初始化專案"
    branch feature/login
    commit id: "新增登入功能"
    checkout main
    merge feature/login id: "合併登入功能"

# 不建議：中文 branch 名
gitgraph
    branch 登入功能分支
```

### 規則 6：flowchart 連結文字無限制

邊（edge）上的文字完整支援中文，無需引號：

```
flowchart TD
    A -->|成功| B
    A -->|失敗| C
    A -- 驗證中 --> D
```

### 規則 7：gantt 完整支援中文

```
gantt
    title 第一季開發計畫
    dateFormat YYYY-MM-DD
    section 規劃階段
    需求分析   :a1, 2024-01-01, 5d
    UI設計     :a2, after a1, 7d
```

***

## 保留字（Reserved Words）完整清單

這些是 Mermaid 解析器的關鍵字，**若出現在節點 ID 中會直接導致 Parse error**。

### Flowchart / graph 保留字

| 保留字 | 用途 | 衝突情境 | 解法 |
|--------|------|---------|------|
| `end` | 結束 subgraph 區塊 | 節點 ID 為 `end` | 改用 `End`、`END`、或加引號標籤 |
| `subgraph` | 宣告子圖 | 節點 ID 含此字 | 用不同 ID，標籤加引號 |
| `graph` | 圖表宣告 | 節點 ID 為 `graph` | 用不同 ID |
| `direction` | 子圖方向 | 節點 ID 為 `direction` | 用不同 ID |
| `default` | 預設 classDef | 節點 ID 為 `default` | 用不同 ID |
| `style` | 節點樣式 | 節點 ID 為 `style` | 用不同 ID |
| `classDef` | 定義 class | 節點 ID 含此字 | 用不同 ID |
| `class` | 指定 class | 節點 ID 為 `class` | 用不同 ID |
| `click` | 點擊事件 | 節點 ID 為 `click` | 用不同 ID |
| `linkStyle` | 邊樣式 | 節點 ID 含此字 | 用不同 ID |
| `o` (首字) | 圓形邊端點 | 節點 ID 以 `o` 開頭，前面有 `---` | 加空格：`--- oNode` 或改大寫 `O` |
| `x` (首字) | 叉形邊端點 | 節點 ID 以 `x` 開頭，前面有 `---` | 加空格：`--- xNode` 或改大寫 `X` |

```
# 錯誤範例：end 作為節點 ID
flowchart TD
    start --> process --> end

# 正確解法 1：大寫
flowchart TD
    start --> process --> END

# 正確解法 2：不同 ID + 中文標籤
flowchart TD
    s[開始] --> p[處理] --> e[結束]

# 正確解法 3：引號強制為標籤（ID 不同）
flowchart TD
    n_start --> n_process --> n_end["end"]
```

### Sequence Diagram 保留字

sequenceDiagram 的保留字**不能作為 participant 名稱**（無引號時）：

| 保留字 | 作用 |
|--------|------|
| `participant` | 宣告參與者 |
| `actor` | 宣告人形參與者 |
| `activate` | 啟動生命線框 |
| `deactivate` | 結束生命線框 |
| `note` | 加備註 |
| `over` | note 修飾詞 |
| `loop` | 迴圈區塊 |
| `alt` | 條件分支 |
| `else` | alt 的分支 |
| `opt` | 可選區塊 |
| `par` | 並行區塊 |
| `and` | par 的分支 |
| `end` | 結束區塊 |
| `autonumber` | 自動編號 |
| `title` | 圖表標題 |
| `as` | 別名關鍵字 |

```
# 錯誤：participant 名稱使用保留字
sequenceDiagram
    participant loop
    participant end

# 正確：用 as 別名避開保留字
sequenceDiagram
    participant L as 迴圈服務
    participant E as 結束處理器
```

### StateDiagram 保留字

| 保留字 | 作用 |
|--------|------|
| `state` | 宣告複合狀態 |
| `note` | 狀態備註 |
| `as` | 狀態別名 |
| `end note` | 結束備註 |
| `[*]` | 起始/終止偽狀態 |
| `choice` | 條件偽狀態 |
| `fork` / `join` | 並行分叉/合流 |
| `concurrency` | 並行狀態 |

### Gantt 保留字

| 保留字 | 作用 |
|--------|------|
| `title` | 圖表標題 |
| `dateFormat` | 日期格式 |
| `axisFormat` | 軸顯示格式 |
| `tickInterval` | 刻度間距 |
| `excludes` | 排除日期 |
| `includes` | 包含日期 |
| `section` | 區段 |
| `done` | 任務狀態 |
| `active` | 任務狀態 |
| `crit` | 關鍵路徑 |
| `milestone` | 里程碑 |
| `after` | 相對時間關鍵字 |

### 中文與保留字衝突提示

> 中文本身不含保留字，但要注意：
> - **節點 ID**（空白前的識別子）不能是保留字
> - **節點標籤**（括號內或引號內的顯示文字）可以是任意中英文
> - ID 與標籤可以分開：`end_node["結束"]`，ID 用英文，標籤用中文

***

## 逸出字元（Escape Characters）

### 方法 1：雙引號包裹（最推薦）

將含有問題字元的整段標籤用 `"..."` 包起來：

```
flowchart TD
    A["使用者 (User)"] --> B["系統:後端"]
    C["100% 完成"] --> D["A & B 同時"]
```

適用字元：`( ) [ ] { } : , / \ & % < >`

### 方法 2：HTML Entity 逸出碼（`#name;` 或 `#數字;`）

Mermaid 使用**自訂的逸出格式**（非標準 HTML `&name;`）：

```
flowchart LR
    A["引號: #quot;"] --> B["小於: #lt;"]
    C["大於: #gt;"] --> D["& 符號: #amp;"]
    E["愛心: #9829;"] --> F["版權: #169;"]
```

| 字元 | Mermaid 逸出碼 | 說明 |
|------|---------------|------|
| `"` | `#quot;` | 雙引號（在引號內文字用） |
| `<` | `#lt;` | 小於 |
| `>` | `#gt;` | 大於 |
| `&` | `#amp;` | &符號 |
| `#` | `#35;` | 井號（十進位 35） |
| `©` | `#169;` | 版權符號 |
| `♥` | `#9829;` | 愛心（十進位） |
| `;` | `#59;` | 分號 |

> **格式規則**：`#名稱;`（HTML 具名實體）或 `#十進位數字;`（十進位字元碼）
> **注意**：此格式不是 `&name;`（標準 HTML），而是 `#name;`

### 方法 3：換用同義詞避免衝突（最簡單）

| 原字 | 替代方案 |
|------|---------|
| `end` | `END`、`End`、`結束`、`完成` |
| `(內文)` | `["內文"]` 改用方括號 + 引號 |
| `/` | `#47;` 或改述文字 |
| `\` | `#92;` 或改述文字 |
| `"` | `#quot;` |

### 方法 4：節點 ID 與標籤分離（根治法）

永遠使用**短英文/數字作為 ID**，只讓**標籤**呈現中文或特殊文字：

```
# 最安全的寫法：ID 完全避開保留字與特殊字元
flowchart TD
    n1["開始 (Start)"] --> n2{"是否有效? (Valid?)"}
    n2 -->|是 Yes| n3["處理 (Process)"]
    n2 -->|否 No| n4["錯誤 (Error)"]
    n3 --> n5["結束 (End)"]
    n4 --> n5
```

### 方法 5：Markdown 字串模式（v10.2.0+）

用反引號包裹，支援粗體、斜體、換行，且會自動處理部分逸出：

```
flowchart TD
    A["`**開始**
    第一行
    第二行`"] --> B["`*斜體標籤*`"]
```

> 注意：Markdown 字串模式在部分渲染環境（如舊版 GitHub）可能不支援

***

## 換行（Line Break）規則

### 核心規則：節點標籤不能直接寫 `\n`

Mermaid 的節點標籤是單行語法，**直接插入換行字元 `\n` 或 Python/JS 的 `\\n` 字串不會渲染成視覺換行**，會直接破壞 Parse。

```
# 絕對錯誤：\n 不是換行
flowchart TD
    A["第一行\n第二行"] --> B

# 絕對錯誤：literal newline 在標籤內
flowchart TD
    A["第一行
    第二行"] --> B
```

### 方法 1：`<br>` 標籤（最通用，htmlLabels: true 預設）

在雙引號標籤內使用 `<br>` 或 `<br/>` 插入換行：

```
flowchart TD
    A["第一行<br>第二行<br>第三行"] --> B["使用者<br>登入系統"]
    C["錯誤訊息：<br>密碼不正確<br>請重試"] --> D
```

> `<br>` 與 `<br/>` 在 Mermaid 中效果相同，但部分外部 SVG 解析器偏好 `<br/>`

> **重要**：`<br>` 僅在 `htmlLabels: true`（預設值）時有效。若環境設定 `htmlLabels: false`，必須改用方法 2。

### 方法 2：Markdown 字串模式（v10.2.0+，htmlLabels 無關）

用 `"``...``"` 包裹，在字串內直接用**真實換行**（按 Enter）：

````
flowchart TD
    A["`第一行
第二行
第三行`"] --> B
````

語法詳解：
- 外層用雙引號 `"..."` 包裹
- 緊接著用反引號 `` ` `` 開頭
- 字串內直接按 Enter 換行
- 結束時先寫反引號 `` ` `` 再寫閉合引號 `"`

```
flowchart LR
    A["`**系統登入**
    請輸入帳號
    和密碼`"] --> B{"`是否
    已驗證?`"}
    B -- 是 --> C["`進入
    首頁`"]
```

Markdown 字串額外好處：支援 `**粗體**`、`*斜體*`、自動折行

### 方法 3：各圖表類型的換行支援差異

| 圖表類型 | 節點換行方式 | 備註 |
|---------|------------|------|
| flowchart | `<br>` 或 Markdown 字串 | 最常見需求 |
| sequenceDiagram | 訊息文字不支援換行 | 縮短文字或拆多行訊息 |
| classDiagram | 屬性/方法各佔一行（原生） | 無需額外換行 |
| stateDiagram-v2 | 不支援換行 | 縮短狀態名稱 |
| erDiagram | 欄位各佔一行（原生） | 無需額外換行 |
| gantt | section/task 各佔一行（原生） | 無需額外換行 |
| mindmap | 不支援節點內換行 | 縮短節點文字 |
| timeline | 每個事件可多條（各佔行） | 原生支援多事件 |

### 換行的正確與錯誤對照

```
# 正確：<br> 在引號標籤內
flowchart TD
    A["資料驗證失敗<br>請檢查輸入格式"] --> B

# 正確：Markdown 字串換行
flowchart TD
    A["`資料驗證失敗
請檢查輸入格式`"] --> B

# 錯誤：未加引號直接用 <br>（會被解析為節點形狀語法衝突）
flowchart TD
    A[資料驗證失敗<br>請檢查] --> B

# 錯誤：用 \n（不是換行，是字面文字）
flowchart TD
    A["資料驗證\n請檢查"] --> B
```

***

## 標點符號問題

### 英文標點（ASCII）— 完整危險清單

這些是在**無引號**時會直接觸發 Parse error 的字元：

| 字元 | 問題原因 | 引號內安全? | 逸出碼 |
|------|---------|------------|--------|
| `(` `)` | 節點形狀語法（圓角括號） | 是 | `#40;` `#41;` |
| `[` `]` | 節點形狀語法（矩形） | 是（但需引號） | `#91;` `#93;` |
| `{` `}` | 節點形狀語法（菱形） | 是 | `#123;` `#125;` |
| `>` | 節點形狀語法（非對稱形） | 是 | `#gt;` |
| `:` | 邊標籤分隔符 | 是 | `#58;` |
| `"` | 引號本身 | 否（用逸出碼） | `#quot;` |
| `'` | 部分情境衝突 | 是 | `#39;` |
| `@` | v11 新語法 `@{...}` 觸發 | 是 | `#64;` |
| `/` | 斜線節點形狀（平行四邊形） | 是 | `#47;` |
| `\` | 反斜線節點形狀 | 是 | `#92;` |
| `&` | HTML entity 衝突 | 是 | `#amp;` |
| `|` | 邊標籤語法 `-->|文字|` | 是（標籤內） | `#124;` |
| `#` | Mermaid entity 觸發符 | 是 | `#35;` |
| `%` | 註解符 `%%` | 是 | `#37;` |
| `-` | 邊連線符（`-->`） | 通常安全 | `#45;` |
| `;` | 陳述句結束符 | 是 | `#59;` |

**萬用原則：凡含上列任何符號的標籤，一律加雙引號 `"..."` 包裹。**

### 中文標點 — 特殊危險清單

中文標點字元（如 `、：，。`）在舊版 Mermaid 會觸發 Parse error，現代版（v9+）已改善，但仍有風險：

| 中文字元 | 風險等級 | 說明 | 解法 |
|---------|---------|------|------|
| `，` 全形逗號 | 中 | 部分版本誤解析為分隔符 | 加雙引號 |
| `。` 句號 | 低 | 通常安全，但句尾可能影響 | 加雙引號 |
| `：` 全形冒號 | 高 | 被解析為邊標籤分隔符 | 加雙引號或改用 `#65306;` |
| `、` 頓號 | 中 | 部分版本有問題 | 加雙引號 |
| `！` 全形驚嘆號 | 低 | 通常安全 | 加雙引號預防 |
| `？` 全形問號 | 低 | 通常安全 | 加雙引號預防 |
| `「」『』` 書名號/引號 | 中 | 括號類字元有風險 | 一律加雙引號 |
| `【】` 方頭括號 | 高 | 形狀語法衝突 | 一律加雙引號 |
| `《》〈〉` 書名號 | 中 | 部分版本有問題 | 一律加雙引號 |
| `…` 省略號 | 低 | 通常安全 | 加雙引號預防 |
| `—` 破折號 | 低 | 通常安全 | 加雙引號預防 |

**中文標點黃金規則：只要節點標籤含有任何中文標點，一律用雙引號包裹。**

```
# 危險：全形冒號在無引號標籤內
flowchart TD
    A[輸入：帳號密碼] --> B

# 安全：加引號
flowchart TD
    A["輸入：帳號密碼"] --> B

# 危險：全形括號
flowchart TD
    A[確認【重要】訊息] --> B

# 安全：加引號
flowchart TD
    A["確認【重要】訊息"] --> B
```

### 連線標籤（Edge Label）中的標點

連線上的文字（`-->|文字|` 或 `-- 文字 -->`）規則略有不同：

```
# 正確：pipe 語法（文字兩側有 |）
flowchart TD
    A -->|"成功：進入系統"| B
    A -->|"否（失敗）"| C

# 正確：dash 語法（文字兩側有空格）
flowchart TD
    A -- "驗證：通過" --> B

# 錯誤：pipe 語法文字含有 | 符號
flowchart TD
    A -->|A|B 選擇| B

# 正確：改用引號 + 逸出
flowchart TD
    A -->|"A#124;B 選擇"| B
```

### `%%` 註解的標點限制

```
# 正確：純文字註解
flowchart TD
    %% 這是一般中文註解
    A --> B

# 注意：%% 之後的文字不能含有圖表語法衝突字元
%% 若含有 --> 或 [] 可能有問題，建議保持簡單文字
```

### 完整安全範本（含所有標點的正確寫法）

```mermaid
flowchart TD
    A(["開始（Start）"]) --> B{"是否已登入？"}
    B -->|"是：已驗證"| C["進入首頁<br>歡迎使用系統"]
    B -->|"否：未驗證"| D["顯示錯誤訊息<br>請重新登入"]
    D --> E["輸入：帳號/密碼"]
    E --> F{"格式是否正確？<br>（英數字8位以上）"}
    F -->|"正確"| G["送出驗證"]
    F -->|"錯誤【格式不符】"| E
    G --> B
    C --> H(["結束（End）"])
```

***
