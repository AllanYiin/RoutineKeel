# 文件取證與語意步驟觀測

[文件取證藍圖](document-evidence-blueprint.json) 是可重用的設計來源。以 `workflow_design prepare` 建立草稿，選定本機文件及實際查詢，補上確認過的驗收案例。校閱後由 Studio 定稿接入底座文件索引，再試做與安裝。執行時提供 `document`、可選的 `corroboration` 和 `query`；`document_indexes` 由底座從已授權素材派生。

`evidence` 會保留已驗證素材識別、文件識別、Documa 區塊與候選摘錄。取證上限綁在該步驟，重複素材按指紋核對。查無候選時，保留空結果供下一步判斷。這個流程保持本機，網路查詢由另外核准的來源能力提供。

中文語意步驟可用既有 `llm.structured` 保存固定任務指令和具名契約。例如分別交付 `entities`、`sentiment` 和 `intents`。以下是該步驟的角色、版本及輸出欄位部分。模型、目的地及預算按工作區設定與當次授權選定。

```json
{
  "semantic_step": {"id": "zh_analysis", "version": "1.0.0", "role": "整理中文文本中的可查核資訊"},
  "prompt": "依原文識別實體、情緒及意圖。缺少明確依據的項目留空。",
  "output_schema": {
    "type": "object",
    "properties": {
      "entities": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
      "sentiment": {"type": "string"},
      "intents": {"type": "array", "items": {"type": "string"}, "maxItems": 10}
    }
  }
}
```

既有 Run 證據會對已結算的語意步驟提供 `semantic_model_usage`，按步驟、版本及輸出契約指紋核對用量。證據欄位只包含識別、出入量及可用的費用估值。供應商未給的用量保持缺值。可見的模型文字沿用 Streaming。

媒體範本與宿主排程是個別採用切片。需要真實來源、目的端、品質規則與授權後，才能同案開放相應能力。首選走查使用可離線重播的文件資料。
