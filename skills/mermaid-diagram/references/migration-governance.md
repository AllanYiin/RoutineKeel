# Migration governance — mermaid-diagram

本文件記錄此 skill 的高風險生命週期事件（rename / deprecate / merge / split / retire）治理規範與證據。
此類變更比一般文字修訂風險高，可能影響 routing、使用者習慣、package 路徑、wrapper metadata 與下游引用。
本檔由 SkillNow 融合流程自動產生並更新。

## Rename

Rename 需提供：舊名與新名、改名原因、舊觸發語的 routing 相容計畫、package 路徑與 registry 影響、
search / README / catalog 更新清單，以及確認無本地引用仍指向舊名（除非為刻意保留的別名）。

## Deprecate

Deprecate 需提供：停用原因、替代 skill 或 fallback workflow、生效日、預定移除日（或明示別名無限期保留）、
對使用者的通知文字、回歸風險與回滾條件。

## Merge event 2026-11-30：融入 mastery-of-mermaid

### 來源與目標
- Source（提供功能）：`mastery-of-mermaid`
- Target（保留身分）：`mermaid-diagram`
- Merge type：內容融合（fusion）。target 維持名稱、description 與 routing 身分，依採納項及明確修訂意見調整。

### 本次處理能力
- 採納能力與意見修訂項目（依指定目標整合）：
  - `擴充 Mermaid 圖型選型與逐型語法`（enhance）— 讓基礎技能能依資料關係選用 C4、Architecture、Block、Packet、Kanban、Radar、Railroad、Sankey、Treemap、User Journey、ZenUML、Cynefin、Event Modeling、Swimlanes、TreeView、Venn、Wardley 等進階圖型，並依各圖型的用途、反例、版本門檻、核心語法與陷阱產生可驗證圖表。
  - `受眾與細節層級校準`（add）— 讓基礎技能在繪圖前先判定 stakeholder 鳥瞰圖或 implementer 技術圖，依讀者問題選擇縮放層級、控制節點數，必要時以兩張不同層級的圖取代一張過度混合的圖。
  - `軟體團隊情境化製圖 playbook`（enhance）— 讓基礎技能針對 runtime 行為、交付與發布、程式碼組織、營運與事故等常見工程溝通目的，選擇能回答讀者問題的圖型、細節層級及可替換元素，而非只按抽象資料關係選圖。
  - `因果分析與 RCA 視覺化`（add）— 讓基礎技能能把事故時間線、候選或有證據支持的促成因素、正式 AND／OR 故障組合與因果關係分開表達，並避免把魚骨圖中的因素誤宣稱為已證實因果。
  - `一致樣式與無障礙圖表交付`（enhance）— 讓基礎技能為共享文件中的圖表加入一致配色、edge ID、明確 subgraph ID、跨 subgraph 連線規則，以及 accTitle／accDescr，並以節點數與單圖單問題原則控制可讀性。
  - `Mermaid CLI 與程式化驗證修復迴圈`（enhance）— 讓基礎技能在既有環境已提供 mmdc 或 JavaScript Mermaid runtime 時，以實際 parse／render 驗證、定位錯誤行、修正後重驗，並支援按需求輸出 SVG、PNG 或 PDF；沒有工具時仍明示只完成人工 source 檢查。
  - `驗證工具的相依取得政策`（conflict，預設保留基礎，以修訂意見為整合規則）— 來源提出透過 global／local npm、npx 或 Docker 取得 Mermaid CLI，會改變基礎技能對下載、安裝與外部副作用的既有限制，因此需要保留為待裁決的執行政策衝突。
    修訂意見：兩者兼容
  - `Mermaid 設定、主題與版面引擎控制`（enhance）— 讓基礎技能能安全使用 per-diagram frontmatter、內建 theme、themeVariables、dagre／elk／tidy-tree、handDrawn look 與數學渲染，並依 renderer 支援度選擇或降級。
  - `即時 Mermaid 嵌入 API`（enhance）— 讓基礎技能除既有 React／HTML 檢視器外，也能規劃 Mermaid initialize、parse、render、run 的 JavaScript 整合、NPM 或固定版本 CDN 載入、互動連結及非瀏覽器渲染選項，供編輯器或文件站的即時預覽功能使用。
- 搬入的支撐檔：
  - `references/architecture-diagram.md`
  - `references/block-diagram.md`
  - `references/c4.md`
  - `references/cynefin.md`
  - `references/event-modeling.md`
  - `references/kanban.md`
  - `references/packet-diagram.md`
  - `references/radar-chart.md`
  - `references/railroad.md`
  - `references/sankey.md`
  - `references/swimlanes.md`
  - `references/tree-view.md`
  - `references/treemap.md`
  - `references/user-journey.md`
  - `references/venn.md`
  - `references/wardley.md`
  - `references/xy-chart.md`
  - `references/zenuml.md`
  - `references/scenario-detail-levels.md`
  - `references/style-standard.md`
  - `references/scenario-runtime.md`
  - `references/scenario-delivery.md`
  - `references/scenario-codebase.md`
  - `references/scenario-operations.md`
  - `references/common-patterns.md`
  - `references/ishikawa.md`
  - `references/timeline.md`
  - `references/flowchart.md`
  - `references/cli-usage.md`
  - `references/configuration.md`
  - `scripts/render-diagrams.py`
  - `scripts/README.md`
  - `references/embedding.md`
  - `references/class-diagram.md`
- 未轉移能力（不計入本次融合的功能範圍）：
  - （無）

### Boundary rationale
- 融合後仍為單一主責；採納內容作為支援主責的細節，不新增第二種交付物。
- 若融合結果擁有多種不相關交付物，應改回 handoff 而非合併。

## Split

Split 需提供：原 skill、新目標 skills、各新 skill 的 routing 邊界、跨目標請求的 handoff 規則、
eval 重新分配計畫、舊觸發語的相容別名。每個新邊界都需有 should-trigger 與 should-not-trigger 案例才算完成。

## Compatibility

相容性檢視涵蓋：package 路徑、skill 名稱與別名、catalog / README / registry、host wrapper metadata、
`SKILL.md` / `references/` / `assets/` 內本地引用。本次融合未改名、未動 package 路徑，無相容性破壞。

## Migration Evidence

- `migration_type`: merge
- `from`: mastery-of-mermaid
- `to`: mermaid-diagram
- `effective_date`: 2026-11-30
- `compatibility_policy`: 無破壞性變更；僅新增採納項與治理產物。
- `release_gate_result`: FAIL
- `preexisting_gaps`（融合前即存在、非本次引入的基準債）：stage_contract、fusion_migration
- `rollback_point`（融合前快照）：`{local-path}`
