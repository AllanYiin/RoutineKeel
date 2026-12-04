# routinekeel-internal 驗證證據

## 0.2.5 延續既有 Mermaid

- 2026-12-05。案例涵蓋只改驗收門檻時沿用 Mermaid、修訂保留仍適用的節點與連線，以及定稿沿任務輸入與輸出增加底座步驟。前版來源可由提交 `1ffc2c5` 取回。
- 本機驗證證據保存在 `dist/diagram-continuity-check/`，包含 SkillOps 修訂閘門、原生 Windows 回歸與三階段離線渲染。驗證範圍為合成流程及 CLI／Studio 契約，實際宿主模型採用與已安裝環境更新另行驗收。

## 0.2.4 初稿品質、當版校閱及執行回饋

- 2026-12-03，工作單 `routinekeel-internal-v024`，證據層級 E2。新增首稿品質、細節修訂重畫、單次預覽反例及正式來源核對案例。可從目前提交取回 0.2.3 來源。
- Windows 隔離工作區的設計與受管交付 28 項、進度與本機桌面 19 項、Studio 與分包 25 項通過。紀錄分別為 `dist/wsp-design-final.xml`、`dist/wsp-progress-final.xml` 與 `dist/wsp-studio-final.xml`。實際 MCP stdio 回讀了 TD、初稿邊界、定稿雙色與使用者層技能路徑。
- 用合成資料驗證原生答覆比對、拒絕舊回覆、排除同名替代工具、必要綁定批次預檢及直接顯示執行事件。目標 Codex 桌面的原生畫面及真實供應商仍待驗收。

## 0.2.3 內建載入與按階段讀取

- 2026-11-30，工作單 `routinekeel-internal-v023`，證據層級 E2。沿用 0.2.2 的交付範圍與 27 筆案例，增加新工作與既有藍圖的載入案例。入口從 86 行精簡到 22 行，設計、送交及交付細節移入三份章節。
- 底座服務與實際 MCP stdio 測試證實，`host_contract` 只讀入口，`skill_section` 只讀選取章節，無效章節會被拒絕，例行清冊不讀技能。SkillOps `revise` 與 `evolve` 含安全檢查均通過。報告見 `dist/routinekeel-internal-v023-revise.json` 與 `dist/routinekeel-internal-v023-evolve.json`。
- 由底座 sdist 重建 wheel 後，隔離 CLI 能載入同版入口。完整候選包與回歸結果見專案 `docs/specs/workflow-design-finalization/verification.md`。本輪未重播 Codex 實際模型觸發；版本回復保留 0.2.2 來源於 `dist/internal-skill-023-rollback/skills/routinekeel-internal/`。

## 0.2.2 工具選定與原工作重驗

- 2026-11-30，工作單 `routinekeel-internal-v0.2.2`，計畫版次 1，證據層級 E2。以 0.2.1 的操作缺口、案例 26 和底座契約為基線，補上自動補強、方案選擇、授權與重驗。觸發條件沿用 0.2.1，操作欄位和放行條件依目標工作區的底座及 Studio 契約。
- 靜態對照確認五個補強欄位或操作由 0／5 增為 5／5，27 筆案例中只擴充案例 26，保留原有 5 筆反觸發。案例包含沿用有效本機資格、等待選擇時推進獨立接線、保存使用者選擇及沿原工作重驗。對照結果在 `dist/routinekeel-internal-v022-static.json`。
- SkillOps `revise` 與 `evolve` 均含安全檢查，報告在 `dist/routinekeel-internal-v022-revise.json` 與 `dist/routinekeel-internal-v022-evolve.json`。底座專項 9 項通過，涵蓋本機方案、資格併行、失效版次與範圍、原工作重驗及選項變動。測試名稱與結果見 `dist/routinekeel-internal-v022-project-regression.xml`。
- Codex 實際技能觸發、使用者答覆後的宿主操作軌跡與原事故重播尚未執行。回復點為 `dist/routinekeel-internal-v022-rollback/routinekeel-internal` 的 0.2.1 副本，已核對五份檔案雜湊。

## 0.2.1 技能缺件與工具綁定續作

- 工作單 `routinekeel-internal-v0.2.1`，計畫版次 1，證據層級 E1。使用根 `AGENTS.md` 的 RK-NEXT 順序、`workflow_studio/docs/host-conversation.md` 的技能附件契約，以及 `flow_base/docs/blueprint-install.md` 的 `propose_bindings` 欄位和驗收策略。產品規格與底座持有正式操作及放行條件。
- 宿主在初稿確認技能來源與缺口，並在流程確認後才查找及試測工具。清冊失聯或缺 Adapter 時，先查可重用的本機綁定，對尚無方案的缺口查一手來源並沿原 `work_id` 提出具名方案。單獨技能打包增加一個反觸發案例。
- 靜態規則比對由 0.2.0 的 0／3 變為 0.2.1 的 3／3。原有 24 筆案例保留，現有 27 筆含 5 筆反觸發。以工作區根目錄的 Python 執行 `dist/routinekeel-internal-v021-check.py candidate` 可重跑靜態對照，前後結果在 `dist/routinekeel-internal-v021-baseline.json` 及 `dist/routinekeel-internal-v021-candidate.json`。實際宿主觸發、原工作行為軌跡與模型對照尚未執行。
- 對本技能執行 SkillOps Studio 中央閘門，參數分別為 `--stage revise --require-security` 和 `--stage evolve --require-security`。兩個中央閘門均通過，包含案例資產、內部引用及安全。證據為工作區 `dist/routinekeel-internal-v021-revise.json` 和 `dist/routinekeel-internal-v021-evolve.json`。
- 11 項產品回歸全數通過，零跳過，涵蓋當版流程確認、原工作提案、補技能、清冊失聯及下載授權。首輪 10 項通過，模擬 wheel 準備在預設 Windows 暫存環境回 `DEPENDENCY_NOT_INSTALLED`。該項在工作區短暫存路徑以離線 uv 單獨重跑通過，同組 11 項再以工作區短路徑全數通過。最終證據見 `dist/routinekeel-internal-v021-project-regression-short-path.xml`，另存首輪及單項的 `dist/routinekeel-internal-v021-project-regression.xml` 和 `dist/routinekeel-internal-v021-wheel-check.xml`。
- 回復點為 `dist/routinekeel-internal-v021-rollback/routinekeel-internal`。已核對其中五份原始檔案的雜湊。技能適用於已載入技能的宿主，發行包依隨包指南處理同版契約。

## 0.2.0 原工作交接與交付驗收

### 範圍與來源

- 計畫 `routinekeel-internal-v0.2.0` 第 1 版，證據層級 E2。依本輪使用者提供的故障摘要及工作區程式碼和規格，先建立回歸案例，再擴充既有一般技能的確認、預檢、校閱、修復及交付規則。
- 核對來源為 `workflow_studio/src/workflow_studio/conversation/blueprints.py` 的送交檢查、`flow_base/src/flow_base/graph/builder.py` 的預檢、`flow_base/src/flow_base/blueprints/workflow_design.py` 的版本交接、`flow_base/src/flow_base/blueprints/completion.py` 的來源關聯採用檢查，以及定稿技術規格的案例策略。原事故以使用者提供的紀錄為證據。本輪使用合成技能案例與既有專案回歸測試。

### 實際驗證

| 檢查 | 結果與證據 |
|---|---|
| 技能規則回歸 | 新增 9 筆案例。對照指令的靜態回歸斷言由 0.1.0 的 0／9 變成 0.2.0 的 9／9。舊版及本版結果見 `dist/routinekeel-internal-v020-baseline.json` 和 `dist/routinekeel-internal-v020-candidate.json`。 |
| RoutineKeel 產品契約 | 13 項專項通過，零跳過。涵蓋初稿確認、同版分頁、方案與送交、原案修訂、環境重驗、封存續作與首次安裝的品質待驗。測試記錄見 `dist/routinekeel-internal-v020-project-regression.xml`。 |
| 技能修訂與演進 | `revise --require-security` 與 `evolve --require-security` 均通過。24 筆案例全部納入結構與覆蓋檢查，原有 4 筆負例保留。報告見 `dist/routinekeel-internal-v020-revise.json`、`dist/routinekeel-internal-v020-evolve.json`。 |

實際模型觸發與原事故工作重播屬於待驗範圍。現行 `intent=build` 仍依底座契約完成必要合成試做，完整品質待驗候選須有產品明確提供的交付狀態。

### 回復

0.1.0 來源可從 `dist/routinekeel-internal-v020-rollback/routinekeel-internal` 取回。已核對前版 `SKILL.md` 的 SHA-256 與變更前證據一致。

## 0.1.0 首次建立

### 範圍與來源

- 工作單 `routinekeel-internal-v0.1.0`，計畫版次 1，證據層級 E1。執行順序為一般技能建構 → 案例與專案契約檢查 → 中央建立與安全檢查。驗證日期為 2026-11-30。
- 改動歸技能原始碼所有者管理。來源為當時工作樹的根 `AGENTS.md`、`workflow_studio/docs/host-conversation.md`、`flow_base/docs/blueprint-install.md` 與 `docs/specs/workflow-design-finalization/technical.md`。產品的正式契約仍由專案規格及底座持有。
- 本版的交付要求是沿同一工作推進，以實際狀態與收據作結。要防止的常見錯誤包含先試工具再確認流程、沿用舊版答覆送交、重送回執不明的動作，以及把候選或安裝結果視作品質驗收。這些是案例檢查的失敗模式。

### 實際驗證

| 檢查 | 結果與證據 |
|---|---|
| 建立格式、結構、引用、共同基線檔案預算與安全 | 中央 `create --require-security` 通過。完整輸出在工作區 `dist/routinekeel-internal-create.json`，含檢查器版本與判定。 |
| Metadata、生命週期與文件路徑 | 依 SkillOps 的 metadata 與 lifecycle JSON Schema 查驗通過。核對 5 個所引用的文件路徑，包含 0.4.6-rc1 安裝包的底座指南。 |
| 語意與案例覆蓋 | 逐案對照 15 筆案例與指令，含 11 筆工作流交付、4 筆同領域不同任務的負例，涵蓋中、英及混合提示。案例 1–2、6 核對兩次確認與版次。3、7、15 核對續作及宿主缺口。4–5、8 核對案例策略與放行。9、14 核對授權與分享。10–13 核對適用邊界。這是靜態案例審查。 |
| RoutineKeel 現有契約回歸 | 14 項通過。執行 `tests/test_agent_guidance.py` 及 `tests/test_workflow_design.py`、`tests/test_blueprint_completion.py` 的確認、續作、安裝、例外與分享專項。案例與耗時見工作區 `dist/routinekeel-internal-project-regression.xml`。 |
| Codex 0.147.0 候選清冊 | `BLOCKED`。隔離複本已備好。App Server 無法完成現有使用者狀態資料庫初始化，改用唯讀的 `debug prompt-input` 仍收到 Windows 存取拒絕。 |
| 模型觸發與跨宿主執行 | `NOT_RUN`。本版證據涵蓋原始碼、靜態案例和底座契約。 |

### 回復

來源目錄可獨立回復。採用後若需回退，從對應宿主的技能載入範圍退出此版，再查原 RoutineKeel 工作的 `work_id` 和收據。現有工作與版本依其原有 Runtime 與套件的回復入口處理。
