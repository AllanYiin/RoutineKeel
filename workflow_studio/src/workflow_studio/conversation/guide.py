"""Describe the host-led interview without opening a window or calling a model."""

LAYERS = [
    (0, "一句任務", "請用一句話描述想完成的任務。"),
    (
        1,
        "主動草擬",
        "首次校閱前預填各步目的、前置條件、具名輸入輸出、分支、失敗復原及品質驗收。"
        "先排除已知無法達成交付品質的做法。缺少可行方法時列出能力缺口。",
    ),
    (
        2,
        "工作流初稿",
        "首次及每次收到修改建議，以 skill_section 的 mermaid 載入同版內建技能，"
        "沿原工作及上一版 Mermaid 更新受影響的節點與連線，僅改驗收門檻時沿用圖。"
        "收到修改建議時用 prepare 的 reopen_draft 重新校閱。"
        "用 diagram_labels 提供符合對話語言的名稱，檢查業務分支與失敗去向。"
        "沿原工作展示當版圖與各章節後再轉交真人確認。",
    ),
    (3, "輸入輸出", "確認整體及每一步的輸入輸出，包含本次製作重點與方向提醒。"),
    (4, "技能、工具與詞彙", "詢問內嵌技能與對應步驟、工具配置，整理專業詞彙表。"),
    (5, "檢核清冊", "逐項確認機器檢核、人類審核或不檢查。"),
    (6, "審核方式", "確認審核者、審核位置及可接受的完成條件。"),
    (7, "流程變數與研究", "區分固定值、可調設定、每次輸入與派生值；上網核對超參數及門檻的建議。"),
    (
        8,
        "定稿與藍圖包",
        "在已確認的 Mermaid 上加入底座檢核、交付及適用的失敗出口。收到定稿的另一次真人確認才匯出。",
    ),
]


def guide():
    return {
        "mode": "host_conversation",
        "workflow_delivery": {
            "mcp": {"tool": "workflow_design", "operation": "host_contract"},
            "cli": "workflow-design host_contract",
            "instruction": "先確認 host_contract 的內建技能，再用 skill_section 經 Documa 載入當前階段與所需技能。",
        },
        "next_question": LAYERS[0][2],
        "layers": [{"layer": i, "title": title, "instruction": text} for i, title, text in LAYERS],
        "model_calls": 0,
        "native_window": False,
        "confirmation": "初稿及定稿各用綁定當前版本的實際使用者回覆。既有案例與 DEVNOTE 可供規劃。",
        "interview": "把所有預填項分組展示並請使用者校閱。沿用已答覆的內容，可各組一起確認或指出刪改。",
        "persistence": "宿主可用 next_batch 與 reply_batch 在一次對話回覆保存多項決策。",
    }
