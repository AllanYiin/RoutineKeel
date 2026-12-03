# Quality checklist — mermaid-diagram

本檔由 SkillNow 於製作時自動執行 skillops-studio 工具鏈產生，記錄實際檢核與評估結果。

## Final gate
- 整體狀態：**PASS**
- format_check：PASS（0 error / 3 warning）
- 本地引用稽核（audit_skill_references）：PASS
- 未引用檔稽核（audit_unreferenced_files）：PASS
- Code as Tool 稽核：PASS
- description 觸發品質評估：6/6
- 通用交付標準：skillops-delivery-2（靜態檢查，不代表宿主實測）

## Format checks
- [x] format_check 0 error
- 提醒 3 項（warning，不阻擋）

## Requirement and policy checks
- [x] 本地引用路徑都存在（references audit）
  - 證據：{"audit": "skill_references", "status": "PASS", "skill_path": "{local-path}", "source_count": 43, "finding
- [x] 無未被引用的孤兒檔（unreferenced audit）
  - 證據：{"audit": "unreferenced_files", "status": "PASS", "skill_path": "{local-path}", "source_count": 1, "refere
- [x] Python Code as Tool 契約、函數、playbook、digest 與 traces 一致
  - 證據：{"audit": "tool_execution_skill", "status": "SKIPPED", "skill_path": "{local-path}", "reason": "not a tool

## Description 觸發品質評估
- [x] 能力與主要工作對象 — 以動作與工作對象說明實際能力；仍需人工或行為測試確認語意
- [x] 可觀察的適用情境 — 根據使用者意圖觸發，不能只靠主題詞
- [x] 具體相鄰排除情境 — 用容易混淆的相鄰任務界定邊界；無關情境不是有效排除
- [x] 可驗收的成功輸出 — 具體交付物須能在正文流程與輸出契約找到依據
- [x] 沒有泛化或空泛邊界 — 不使用全能宣稱或『不適用於無關任務』填補邊界
- [x] 描述完整且未超限 — 目前 231 字元／上限 1024；不以長度下限評判品質

## Common error checks
- [x] frontmatter 合規、無角括號、name 為 kebab-case
- [x] 由工具鏈自動檢核，無殘留待辦佔位
