# Mermaid 圖型模式與範本

只在已選定圖型、需要具體語法範本或版本替代方案時載入。

## 導覽

- Flowchart、Sequence、State、Class、ER
- Gantt、Pie、Mindmap、Timeline、Quadrant
- Architecture 與 Kanban
- 新圖型最低版本與相容替代
## 各類型最佳實踐範本

### Flowchart（流程圖）

```mermaid
flowchart TD
    A([開始]) --> B{使用者已登入?}
    B -- 是 --> C[顯示首頁]
    B -- 否 --> D[跳轉登入頁]
    D --> E[輸入帳號密碼]
    E --> F{驗證成功?}
    F -- 是 --> C
    F -- 否 --> G[顯示錯誤]
    G --> D
    C --> H([結束])
```

方向選擇：
- TD/TB — 由上而下（適合流程）
- LR — 由左至右（適合管線）
- BT — 由下而上
- RL — 由右至左

節點形狀：
- [矩形] — 一般步驟
- {菱形} — 判斷
- ([圓角]) — 開始/結束
- [(圓柱)] — 資料庫
- [/平行四邊形/] — 輸入/輸出
- [[子流程]] — 子程序

***

### Sequence Diagram（序列圖）

```mermaid
sequenceDiagram
    autonumber
    actor 使用者
    participant 前端
    participant 後端
    participant DB as 資料庫

    使用者->>前端: 送出表單
    前端->>後端: POST /api/login
    後端->>DB: 查詢用戶
    DB-->>後端: 返回資料
    後端-->>前端: 200 OK + JWT
    前端-->>使用者: 登入成功
    Note over 前端,後端: HTTPS 加密傳輸
```

箭頭類型：
- ->> 實線箭頭（請求）
- -->> 虛線箭頭（回應）
- -x 帶X的實線（失敗/非同步）
- --) 開放式箭頭（非同步）

***

### State Diagram（狀態圖）

```mermaid
stateDiagram-v2
    [*] --> 草稿
    草稿 --> 審核中 : 提交審核
    審核中 --> 已發布 : 審核通過
    審核中 --> 草稿 : 退回修改
    已發布 --> 已下架 : 手動下架
    已下架 --> [*]

    note right of 審核中
        等待主管批准
    end note
```

***

### Class Diagram（類別圖）

```mermaid
classDiagram
    class User {
        +int id
        +String name
        +String email
        +login() bool
        +logout()
    }
    class Order {
        +int id
        +float totalAmount
        +cancel()
    }

    User "1" --> "0..*" Order : 建立
```

***

### ER Diagram（實體關係圖）

```mermaid
erDiagram
    USER {
        int id PK "主鍵"
        string name "姓名"
        string email "電子郵件"
    }
    ORDER {
        int id PK "訂單編號"
        int user_id FK "用戶外鍵"
        float total "總金額"
    }

    USER ||--o{ ORDER : "下訂"
```

***

### Gantt（甘特圖）

```mermaid
gantt
    title 2024 年產品開發路線圖
    dateFormat YYYY-MM-DD
    excludes weekends

    section Q1 規劃
    市場研究       :done,    a1, 2024-01-01, 2024-01-15
    需求訪談       :done,    a2, after a1, 10d
    功能規格書     :active,  a3, after a2, 7d

    section Q2 開發
    前端實作       :         b1, 2024-04-01, 30d
    後端 API       :         b2, 2024-04-01, 30d
    整合測試       :crit,    b3, after b1, 14d

    section Q3 上線
    正式上線       :milestone, c2, 2024-07-28, 0d
```

***

### Pie Chart（圓餅圖）

```mermaid
pie showData
    title 各部門人力占比
    "工程部" : 45
    "產品部" : 25
    "設計部" : 15
    "行銷部" : 10
    "其他" : 5
```

***

### Mindmap（心智圖）

```mermaid
mindmap
  root((產品策略))
    市場定位
      目標用戶
        企業客戶
        個人用戶
      競爭優勢
    功能規劃
      核心功能
      進階功能
    營運計畫
      上市時程
      行銷策略
```

***

### Timeline（時間軸）

```mermaid
timeline
    title 公司發展歷程
    2019 : 公司成立
         : 天使輪融資完成
    2020 : MVP 產品上線
    2021 : A 輪融資 5000 萬
    2022 : 海外市場佈局
    2023 : B 輪融資 2 億
```

***

### Quadrant Chart（四象限圖）

**最低版本**：v9.4+　**平台相容性**：中（需要 v9.4+，Obsidian 舊版不支援）

#### 完整語法結構

```
quadrantChart
    title <標題>
    x-axis <左端標籤> --> <右端標籤>
    y-axis <下端標籤> --> <上端標籤>
    quadrant-1 <右上象限標籤>   ← 右上
    quadrant-2 <左上象限標籤>   ← 左上
    quadrant-3 <左下象限標籤>   ← 左下
    quadrant-4 <右下象限標籤>   ← 右下

    <點名稱>: [x值, y值]
```

**象限編號對應位置**（常見搞混點）：
```
quadrant-2 (左上) | quadrant-1 (右上)
─────────────────────────────────────
quadrant-3 (左下) | quadrant-4 (右下)
```

#### 座標規則
- x 和 y 值均為 **0.0 ~ 1.0** 之間的小數
- `[0.5, 0.5]` 恰好在中心
- 避免座標剛好在 0.5（軸線上），點會卡在邊界上難以辨識
- 建議分散在 0.1 ~ 0.4 和 0.6 ~ 0.9，不要全部擠在中間

#### 中文兼容規則
- **點名稱（data point）**：含冒號、括號等符號時要加引號
- **軸標籤**：直接寫中文即可，不需引號
- **象限標籤**：直接寫中文即可

```mermaid
quadrantChart
    title 功能優先級矩陣（業務價值 vs 開發成本）
    x-axis 低開發成本 --> 高開發成本
    y-axis 低業務價值 --> 高業務價值
    quadrant-1 規劃做（大工程高價值）
    quadrant-2 快速做（小工程高價值）
    quadrant-3 重新評估（大工程低價值）
    quadrant-4 暫緩做（小工程低價值）

    "用戶 SSO 登入": [0.3, 0.85]
    深色模式: [0.2, 0.3]
    "AI 推薦引擎": [0.85, 0.8]
    "報表 PDF 匯出": [0.4, 0.7]
    多語系支援: [0.75, 0.5]
    聊天機器人: [0.9, 0.35]
    通知中心: [0.35, 0.65]
```

#### 常見陷阱

| 問題 | 原因 | 解法 |
|------|------|------|
| 點名稱含括號/冒號渲染失敗 | 冒號是座標分隔符 | 用雙引號包裹整個名稱 `"名稱(說明): [x,y]"` |
| 象限標籤方向搞錯 | quadrant-1~4 不是直覺的順序 | 記住：1=右上、2=左上、3=左下、4=右下 |
| x-axis / y-axis 箭頭方向錯 | `-->` 代表增加方向 | 左邊寫「低」，右邊寫「高」 |
| 點全部堆在中間 | 座標分布不均 | 刻意將座標分散到 0.1–0.4 與 0.6–0.9 |

***

### Architecture Diagram（系統架構圖）

**最低版本**：v11.0+　**平台相容性**：低（僅新版環境支援，Obsidian / GitLab 多數不支援）

> **優先考慮**：若需要廣泛相容，請改用 `flowchart LR + subgraph`。architecture-beta 適合在 Claude Artifacts、最新版 mermaid-live-editor 等確定 v11+ 的環境使用。

#### 核心概念

| 元素 | 關鍵字 | 說明 |
|------|--------|------|
| 群組（邊框容器） | `group` | 代表一個部署環境、VPC、網段 |
| 服務（節點） | `service` | 代表一個服務、元件、資源 |
| 連線 | `:方向 --> 方向:` | 用方向符號連接兩個 service |

#### 完整語法結構

```
architecture-beta
    group <groupId>(<icon>)[<標籤>]
    group <groupId>(<icon>)[<標籤>] in <parentGroupId>   ← 巢狀群組

    service <serviceId>(<icon>)[<標籤>]
    service <serviceId>(<icon>)[<標籤>] in <groupId>     ← 放入群組

    <serviceId>:<方向> --> <方向>:<serviceId>
```

#### 連線方向符號
- `L` 左、`R` 右、`T` 上、`B` 下
- `A:R --> L:B` 表示從 A 的右側連到 B 的左側

#### 內建 Icon 清單（常用）

| Icon 名稱 | 代表意義 |
|-----------|---------|
| `cloud` | 雲端服務 |
| `server` | 伺服器 |
| `database` | 資料庫 |
| `disk` | 磁碟/儲存 |
| `internet` | 網際網路/用戶端 |
| `user` | 使用者 |
| `gateway` | 閘道 |

完整 icon 清單：https://mermaid.js.org/syntax/architecture

#### 範例：三層式 Web 架構

```mermaid
architecture-beta
    group internet_zone(internet)[用戶端]
    group app_zone(cloud)[應用層]
    group data_zone(database)[資料層]

    service browser(internet)[瀏覽器] in internet_zone
    service lb(gateway)[負載均衡 Nginx] in app_zone
    service api1(server)[API Server 1] in app_zone
    service api2(server)[API Server 2] in app_zone
    service db(database)[PostgreSQL] in data_zone
    service cache(disk)[Redis 快取] in data_zone

    browser:R --> L:lb
    lb:R --> L:api1
    lb:R --> L:api2
    api1:B --> T:db
    api1:B --> T:cache
    api2:B --> T:db
    api2:B --> T:cache
```

#### 中文兼容規則
- 群組標籤 `[標籤]` 和服務標籤 `[標籤]` 均支援中文，直接寫即可
- **ID 部分（groupId / serviceId）必須用英文**：`group 用戶組(cloud)[用戶端]` 中，`用戶組` 是 ID，不能用中文
- 正確寫法：`group clientZone(cloud)[用戶端]`，標籤才是中文

#### 常見陷阱

| 問題 | 原因 | 解法 |
|------|------|------|
| 環境不支援、圖表空白 | 需要 v11.0+ | 改用 `flowchart LR + subgraph` |
| service ID 用中文報錯 | ID 必須是英文 | `service dbServer(database)[資料庫]`，標籤才用中文 |
| 連線方向箭頭畫錯 | L/R/T/B 不直覺 | 先畫草圖確認方向，`A:R --> L:B` = 從 A 右側出發接到 B 左側 |
| icon 名稱不存在靜默失敗 | icon 拼錯 | 查官方 icon 清單，常見的就 `server`/`database`/`cloud`/`internet` |

***
### Kanban（看板圖）

**最低版本**：v11.4+　**平台相容性**：極低（目前僅 mermaid-live-editor、Claude Artifacts 等最新環境支援）

> ⚠️ **使用前務必確認環境**：Obsidian、GitHub、GitLab、VS Code 多數尚不支援。若需要廣泛相容，請改用 `flowchart TD` 模擬看板版面。

#### 完整語法結構

```
kanban
    column1[<欄位標題>]
        task1[<任務名稱>]
        task2[<任務名稱>]@{ ticket: "ISSUE-123", priority: "高" }
    column2[<欄位標題>]
        task3[<任務名稱>]
```

#### 任務 metadata（`@{ }` 屬性）

| 屬性 | 說明 | 範例 |
|------|------|------|
| `ticket` | Issue/Ticket 編號 | `ticket: "JIRA-42"` |
| `priority` | 優先級（顯示標籤） | `priority: "Very High"` |
| `assigned` | 負責人 | `assigned: "小明"` |

#### 範例：Sprint 看板

```mermaid
kanban
    todo[待辦事項]
        task1["修復登入頁面 CSS"]@{ ticket: "FE-101", priority: "High" }
        task2["撰寫 API 文件"]@{ ticket: "BE-55" }
        task3["評估第三方支付方案"]

    inProgress[進行中]
        task4["重構購物車邏輯"]@{ ticket: "BE-48", assigned: "小王", priority: "Very High" }
        task5["設計通知中心 UI"]@{ ticket: "FE-89", assigned: "小李" }

    review[審查中]
        task6["訂單列表效能優化"]@{ ticket: "BE-61", assigned: "小張" }

    done[已完成]
        task7["用戶頭像上傳功能"]@{ ticket: "FE-77" }
        task8["修復日期格式 Bug"]@{ ticket: "BE-59" }
```

#### 中文兼容規則
- 欄位標題 `[標籤]` 和任務名稱 `[標籤]` 均支援中文
- 含括號、冒號的任務名稱需加雙引號：`task1["修復問題(緊急)"]`
- metadata 屬性值用英文雙引號，**值本身可以是中文**：`assigned: "小明"`
- **task ID（task1 / task2 等）必須用英文或數字**

#### 常見陷阱

| 問題 | 原因 | 解法 |
|------|------|------|
| 整個圖表不顯示 | 環境版本 < v11.4 | 確認環境版本，或改用 `flowchart TD` 模擬 |
| `@{ }` metadata 不顯示 | 環境不支援 / 語法錯誤 | 簡化為無 metadata 版本先測試 |
| 任務名含特殊符號報錯 | 同 flowchart 規則 | 整個名稱加雙引號 |
| ticket 號碼含 `-` 報錯 | 需要加引號 | `ticket: "JIRA-42"`（有引號才安全） |

#### 不支援時的替代方案

```mermaid
flowchart LR
    subgraph 待辦
        T1["修復登入頁面 CSS
(FE-101 高優先)"]
        T2[撰寫 API 文件]
    end
    subgraph 進行中
        T3["重構購物車邏輯
(BE-48 非常高)"]
    end
    subgraph 審查中
        T4[訂單列表效能優化]
    end
    subgraph 已完成
        T5[用戶頭像上傳功能]
    end
```

***
