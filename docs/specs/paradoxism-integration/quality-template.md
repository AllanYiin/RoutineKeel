# 審查、修訂與回審範本

初稿由已核准的產生步驟提供。既有 `text.translation_review_loop@1.0.0` Pattern 接收原文、初稿與目標語言，依序審查、修訂、回審，直到通過或到達原設計的上限。每輪保留模型回執、具體問題與修訂成果。已及格的初稿節省後續修訂；用盡輪次的結果等待具名校閱。

開發用來源已在 `tools/reference_packs.py` 的 `iterative_translation_review_reference()`。可用 `write_reference_pack()` 把該範本輸出至隔離資料夾，再依 [Pack／Pattern 流程](../domain-packs.md)註冊、核對資格收據、試做及套用。受管正式模型須在當次授權範圍內執行並以 Streaming 呈現。現有 [替身驗收案例](../../../tests/studio/test_translation_review_loop.py)會檢查先通過、二次審查及到上限仍未獲准的路徑。

集合並行的設計檢查可從 `workflow_design plan_tools` 用 `preview_only=true` 和 `collection_advice=true` 取得。建議包含節點、阻礙、原圖指紋及可驗證的綁定指紋。`trial_available` 表示可在隔離案例試做。只在確認並通過實際驗收後，才把建議中的 `execution` 設定納入下一版。首批 Windows 量測維持並行選用。
