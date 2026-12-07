# 首稿集合改寫候選驗收

候選以原生 Windows 驗證。首稿具型別且能力可核對時，系統依業務條件決定六種集合模式。固定展開版首批適用 2 至 64 個已排序、互不相依且保留具名結果的本機文字大寫步驟。既有流程的建議以同版完成的 Run、純綁定及目前安裝版為準。

| 驗收 | 已核對的行為 | 證據 |
| --- | --- | --- |
| AC-01、AC-02 | 一般設計入口展示改寫後首稿、保留原稿及具名埠。六種模式按具名業務條件選擇。條件衝突、跨項相依、效果及版本變更維持原圖。 | `dist/automatic-collection-design/stage7/directed.xml` |
| AC-03 | 核准後在隔離工作區比對原圖與循序圖。具名輸出指紋不符時拒絕通過。由需求直接生成的圖以獨立案例驗收。子工作中斷後核對已完成成果，取消時停止開新項目。 | `dist/automatic-collection-design/stage7/directed.xml`、`recovery.xml` |
| AC-04 | 採用政策驗過相符收據、噪音、取消、用量改變、並行度及 p95 超限。原生 Windows 量測保存於 Stage 5。 | `dist/automatic-collection-design/stage7/directed.xml` |
| AC-05～07 | 真實 Run 提供具名建議，拒絕不相符版本，重送沿原提案。兩版隔離重播同一本地案例組合。經明確確認後換版並回退，原 Run 仍指向原來源。更新在寫入版本描述後中斷時，由既有更新日誌復原。 | `dist/automatic-collection-design/stage6/installed-r2.xml`、`dist/automatic-collection-design/stage7/update-recovery-r2.xml` |

原生 Windows 冷、暖 A/A 各取得 5 對成功執行。冷組的配對差值 p95 為 140 ms，門檻 42.95 ms。暖組為 157 ms，門檻 76.55 ms。依政策停在校準，A/B 尚無有效樣本，`preselect=false`。原始樣本及決策見 `dist/automatic-collection-design/stage5/measurements-c-r2.json`。

## 操作與回復

- 設計現況使用 `workflow_design status` 的 `finalization.collection_rewrite`。等價收據保存比對的原圖指紋、候選計畫、案例、綁定和實際輸出指紋。
- 並行比較可由維護端在有同案隔離收據的 Windows 工作區執行 `tools/measure_collection_parallel.py`。由安裝候選延伸的並行圖限隔離試做，通過量測後由同版收據預選供正式校閱。未達門檻時使用循序圖。
- 已安裝流程從 `inspect_efficiency` 的 `GRAPH-09` 開啟提案。宿主使用發現證據內的 `action`、`node_path`、`finding_ref` 及版本呼叫 `prepare_efficiency`。沿原提案的 `compare`、`activate`、`rollback` 留存同版比較、實際答覆與更新收據。
- 維護端可分別使用 `ROUTINEKEEL_COLLECTION_REWRITE_DISABLED=1`、`ROUTINEKEEL_COLLECTION_PARALLEL_ADVICE_DISABLED=1`、`ROUTINEKEEL_COLLECTION_SUGGESTIONS_DISABLED=1` 停用新首稿改寫、並行預選及安裝版本建議。已安裝版本的回退沿原更新收據。

## Windows 回歸

原生 Windows 定向案例 16 案全部通過。固定種子 `16011888011470081311` 從 1,894 案不放回抽取 50 案，底座 30 案與 Studio 20 案全部通過。定向和抽樣重疊 1 案，合計 65 個不重複案例，符合本候選核准的上限。固定清單、XML 與重播結果見 `dist/automatic-collection-design/stage7/regression-r3/`。第一次正式重播遇到開發環境 Studio 模組搜尋路徑缺漏，補上當版來源路徑後重放原清單。

## 本機候選

`candidate-rk-automatic-collection-design-r2` 交付 Windows 已驗收的 RoutineKeel 0.5.7 候選整包。SHA-256 為 `275a80e27d02b3659459680c20758f3164cf06300165e966b23587c8a03ce190`。三個 wheel 中的 15 個關鍵來源與 schema 逐位元吻合。整包通過離線依賴拒絕、備妥重啟、Documa、CLI／MCP、初稿校閱、升級和回退。整包 Python 另從正常設計入口產生循序集合首稿，保存原／新圖及首稿指紋。

- [候選 ZIP](../../../dist/candidate-rk-automatic-collection-design-r2/release/RoutineKeel-workspace-0.5.7.zip) · [整包收據](../../../dist/rkacw/receipt.json) · [包內首稿](../../../dist/automatic-collection-design/stage7/packaged-draft.json)
- [原圖配對試做](../../../dist/automatic-collection-design/stage7/paired_cases_equal.json) · [獨立業務案例](../../../dist/automatic-collection-design/stage7/business_cases_passed.json) · [既有 Run 採用及回退](../../../dist/automatic-collection-design/stage6/installed-run-receipt.json)
- [65 案對帳](../../../dist/automatic-collection-design/stage7/test-accounting.json) · [並行校準與決策](../../../dist/automatic-collection-design/stage5/measurements-c-r2.json) · [包內來源對帳](../../../dist/automatic-collection-design/stage7/packaged-source.json)
