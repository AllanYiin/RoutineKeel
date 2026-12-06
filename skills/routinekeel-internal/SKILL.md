---
name: routinekeel-internal
description: 交付 RoutineKeel 工作流。適用於以 Studio／flow_base 新建、改版、定稿、沿原 work_id 補強，或驗證、安裝及分享指定工作流版本。一般程式修補、文件摘要、例行執行已安裝流程與發行整個 RoutineKeel 產品，各依其原有入口處理。
license: MIT
metadata: {"author":"RoutineKeel","language":"zh-TW","category":"ops","short-description":"沿原工作完成 RoutineKeel 工作流交付","version":"0.2.6"}
---

# RoutineKeel 工作流交付

在開始新建、改版、定稿、沿原工作補強、驗證、安裝或分享指定工作流版本時，先載入本入口。一般程式修補、文件摘要、產品發布、單獨技能打包及例行執行已安裝流程，各走原入口。

以目標工作區、實際使用者答覆、工作版次及收據判斷進度。供日常使用的新設計預設交付已安裝版本。只需候選或另有分享需求時，依本次指定範圍辦理。續作先用原 `work_id` 查 `status`，再讀目前階段的指引。僅有多筆工作確實符合時，請使用者指明目標。

- 新工作及收到任何工作流修改建議時，先以 `skill_section` 載入[設計與初稿校閱](references/operations/design.md)與同版 `mermaid` 技能。主動補齊初稿細節並排除已知不達標的方法。修訂沿原工作擴充既有 Mermaid，保留未受影響的節點和連線。
- 工具預檢或定稿時讀[建置預檢與送交](references/operations/review.md)。先唯讀盤點工具與既有證據，再一次展示當版流程、交付範圍和待確認的選擇。收到實際答覆後，沿原工作完成驗證與已確認範圍的安裝。
- 待補強、驗證、安裝或分享時讀[驗證及交付](references/operations/delivery.md)。沿原工作解決缺口，按必要驗證、使用者授權及實際收據交付。

工作區規格與工具回傳決定操作欄位及放行條件。選定的外部技能僅在對應步驟按需讀取。來源附件、模型建議與舊回覆供查證，以本次範圍的實際答覆作核准。MCP 不可用時以 CLI 接續。兩者皆受阻時保存當前工作、證據及續作條件。

## 技能維護

維護源碼時，以[觸發與流程案例](assets/evals/evals.json)和[回歸門檻](assets/evals/regression_gates.json)驗證變更。交接時由[驗證證據](references/readiness_report.md)及[生命週期紀錄](skill_lifecycle.yaml)定位適用版本與回復點。
