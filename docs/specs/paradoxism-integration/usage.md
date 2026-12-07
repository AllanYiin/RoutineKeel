# Paradoxism 集合操作

以 `preview_import_source` 帶 `format="paradoxism"`、工作區相對的 `.py` 路徑和請求識別碼。預覽保留集合模式、來源行號及需要審查的差異。支援的寫法使用有型別的單一集合輸入及具名的集合呼叫。例如 `return PForEach(str.upper, rows, max_workers=2)`。沿用 `apply_import_source`、`prepare_imported_source` 及當版確認，試做後再安裝。需要暫停新匯入時設 `ROUTINEKEEL_PARADOXISM_IMPORT_DISABLED=1`。

工具預檢可用 `plan_tools` 的 `argument_mapping={"step":"<步驟路徑>"}` 檢視當版可相容的具名輸入。把選定的 `choices` 與 `scope_hash` 交給同一工作的 `prepare`，回讀修改過的草稿再校閱。並行建議以 `collection_advice=true` 讀取，採用仍需同版實驗和確認。

