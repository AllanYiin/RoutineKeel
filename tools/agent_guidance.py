"""Ship host-agent instructions separately from runtime and domain implementations."""
from pathlib import Path

WORKSPACE_GUIDE = '''# flow_base 工作區的 Agent 入口

新建、續編或改版時，從 `workflow_design` 取得本機宿主契約。初稿及每次流程修改都須在對話展示當版完整 Mermaid，先取得使用者對流程的確認，再查找、選擇和試測工具。定稿另展示 Mermaid、工具與能力綁定、詞彙表、底座步驟、錯誤處理與驗收，再取得送交確認。底座沿原工作完成綁定和驗證，交付可執行版本。正式安裝依原請求接續，分享 ZIP 按需匯出。

已安裝流程位於 `workflows/`，範例套件位於 `examples/workflows/`。使用者要求執行已安裝流程時，先讀 `flow_base/AGENTS.md` 及目標流程的 `AGENTS.md`、`flow.json` 和 `README.md`，再使用底座 CLI 執行。

收到轉換藍圖的請求時，先走 flow_base 的 blueprint_completion。初檢出現缺口就用同一 work_id 接續補強。底座和宿主先查本機、可重用技能和已配置模型，彙整可勾選的解法與建議預設。技術接線及案例由宿主準備，依 flow_base/AGENTS.md 處理取捨、必要素材和授權。

預設每個流程各自建立 Codex 專案，這個父資料夾只作為共用執行工作區。只有使用者明確要跨流程管理時，才以此處作為對話專案。選擇流程不等於重新選擇技術棧；不要另寫替代流程或掃描其他磁碟找現成結果。沒有指定流程時，先呼叫底座 catalog，按宣告能力選擇；缺必要資訊才詢問。

一般操作不修改 wheel、安裝器或封裝程式；開發需求才閱讀 source.zip。依據本次 report 與 run 紀錄回報結果，不以檔名推定工作已完成。
'''


def write_workspace_guide(workspace):
    (Path(workspace) / 'AGENTS.md').write_text(WORKSPACE_GUIDE, encoding='utf-8')


def write_package_guide(destination, project):
    destination, project = Path(destination), Path(project)
    if project.name == 'flow_base':
        content = Path(__file__).with_name('agent_guidance.md').read_text(encoding='utf-8')
    elif (project / 'AGENTS.md').is_file():
        content = (project / 'AGENTS.md').read_text(encoding='utf-8')
    else:
        content = '''# 流程包 Agent 入口

先讀 ../../flow_base/AGENTS.md 的通用執行契約，以及本目錄 flow.json、README.md 與 settings.json（若存在）。用根層底座 catalog → plan → run 執行本流程，不重新發明實作。工作區為上兩層的 RoutineKeel 根目錄；流程能力、參數及驗收由本包宣告，不把規則寫入底座。
'''
    (destination / 'AGENTS.md').write_text(content, encoding='utf-8')
