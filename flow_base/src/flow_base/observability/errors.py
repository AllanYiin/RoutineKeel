"""Stable, local-only error explanations; legacy codes remain public identities."""
from __future__ import annotations

import errno
import subprocess

from pydantic import ValidationError

STANDARD = {
    'WORKFLOW_CHECK_FAILED': ('configuration', 'error', '關鍵輸出檢核未通過', '步驟輸出超出這版工作流確認的驗收條件。',
                              ['查看失敗步驟及其檢核紀錄。', '檢查輸入後回修該步驟。'], 'manual', ['step', 'check_ids']),
    'TEST_FAILED': ('execution', 'error', '試做驗收未通過', '案例未通過已確認的驗收條件，或目前缺少可核對的品質判定。',
                    ['查看各案例的試做結果與未通過原因。', '保留原收據，修正草稿或驗收條件後重跑該案例集。'],
                    'after_fix', ['case_executed', 'measurements']),
    'DOCUMENT_QUERY': ('input', 'error', '文件查詢條件需要修正', '查詢文字、方式或文件範圍未通過檢查。',
                       ['核對查詢文字及選取的文件。', '修正查詢條件後重試。'], 'after_fix', ['validation_issue']),
    'DOCUMENT_EVIDENCE_LIMIT': ('input', 'error', '查詢證據不足', '現有的來源、查詢或證據上限無法提供必要引用。',
                                ['核對已授權來源及必要引用。', '縮小查詢或調整已確認的證據上限後重試。'],
                                'after_fix', ['validation_issue']),
    'DOCUMENT_INDEX_STALE': ('state', 'error', '文件索引需要重建', '現有索引與原文件、工作區或 Documa 版本不一致。',
                             ['確認原文件和本機解析器版本。', '從原文件重建索引後再查詢。'], 'after_fix', ['step']),
    'DOCUMA_UNAVAILABLE': ('dependency', 'error', 'Documa 尚未就緒', '找不到受信的本機 Documa 執行檔。',
                           ['確認已安裝 Documa。', '核對宿主設定中的本機執行檔路徑後重試。'], 'after_fix', ['dependency_status']),
    'DOCUMA_FAILED': ('execution', 'error', 'Documa 文件操作失敗', '本機 Documa 未能完成本階段的解析或查詢。',
                      ['確認文件格式、可讀性及本機解析器。', '核對 Documa 回報後重試原步驟。'], 'after_fix', ['step']),
    'DOCUMA_SKILL_LOAD': ('environment', 'error', 'Documa 技能載入失敗', 'Documa 未能索引或載入藍圖所用的技能。',
                          ['確認本機 Documa 與技能相依資料。', '修正技能來源或環境後重新建置候選。'], 'after_fix', ['skill', 'reason']),
    'MODEL_OUTPUT_INVALID': ('execution', 'error', '模型回傳格式不符', '已保存回執，模型回傳未符合節點輸出埠或素材契約。',
                             ['核對模型步驟的輸出定義及回執識別。', '確認修正與預算後再提交。'], 'manual', ['step', 'receipt']),
    'MODEL_CONTEXT_REQUIRED_FIELDS': ('execution', 'error', '工具結果缺少必要欄位', '工具回執已保存，缺少模型續作需要的欄位。',
                                      ['核對工具輸出的必要欄位與原回執。', '修正工具或輸出合約後，再沿原工作續作。'],
                                      'after_fix', ['step', 'receipt']),
    'LLM_RATE_LIMITED': ('execution', 'warning', '供應商暫停接收請求', '同一供應商範圍仍在供應商指定的等待期間。',
                         ['查看供應商的重試時間。', '等候期結束後再續作。'], 'after_fix', ['retry_after_seconds']),
    'MODEL_BUDGET_CONTRACT': ('configuration', 'error', '模型批次設定不符', '工具的批次宣告或實際輸入不符合模型額度契約。',
                              ['核對陣列輸入、正整數批次大小與零成本設定。', '修正後重新驗證工具。'], 'after_fix', ['tool', 'input_hash']),
    'MODEL_BUDGET_CONFLICT': ('configuration', 'error', '模型呼叫額度不符', '執行所需或回報的呼叫次數與已確認額度不符。',
                              ['查看輸入規模、已確認的呼叫上限及用量回執。', '沿原工作修正工具或輸入，再重新驗證。'], 'manual', ['tool', 'version', 'input_hash']),
    'MODEL_BUDGET_UNVERIFIED': ('environment', 'error', '模型呼叫額度需要重驗', '這個工具的資格紀錄缺少可核對的模型呼叫次數。',
                                ['用同一工具重新執行具名資格案例。', '核對用量收據後再續作。'], 'after_fix', ['tool', 'version', 'input_hash']),
    'BINDING_STALE': ('environment', 'error', '環境綁定需要重驗', '工具、版本、權限或收據已改變。',
                      ['查看被鎖定的 Adapter 與目前環境。', '重新資格檢查後再建置或更新。'], 'after_fix', ['lock_hash', 'environment_fingerprint']),
    'CONTRACT_MISMATCH': ('configuration', 'error', '來源契約不一致', '目前資料、版本或交付埠與已確認的契約不同。',
                           ['核對已確認的版本與內容指紋。', '修訂候選或恢復原契約後重試。'], 'after_fix', ['expected_hash', 'observed_hash']),
    'TOOL_CATALOG_CHANGED': ('state', 'warning', '工具清冊已變更', '先前的查詢游標需要更新。',
                             ['從第一頁重新查詢。'], 'manual', ['registry_revision']),
    'TOOL_CONTRACT_STALE': ('state', 'error', '工具版本已變更', '目前工具定義與先前的版本或預覽不符。',
                            ['重新查看已安裝版本與工具契約。'], 'manual', ['contract_sha256']),
    'TOOL_SCHEMA_UNSUPPORTED': ('configuration', 'error', '工具契約不受支援', '這個工作流版本暫時無法投影為具名工具。',
                                ['沿既有工作流入口查詢或操作。'], 'after_fix', ['workflow_reference']),
    'TOOL_AUTHORIZATION_REVOKED': ('permission', 'warning', '工作流工具授權已變更', '現有工具登錄已停用或版次不同。',
                                   ['重新查看工作區工具清冊與原操作收據。'], 'manual', ['tool_ref', 'record_version']),
    'TOOL_SESSION_UNVERIFIED': ('state', 'warning', '工作階段無法查證', '缺少可信會話或原始請求證據。',
                                ['開啟新會話後依原收據接續工作。'], 'manual', ['session_id', 'epoch']),
    'TOOL_PREFIX_CHANGED': ('state', 'warning', '模型工具前綴已變更', '原工具或歷史項目無法沿用此快照。',
                            ['使用固定 MCP 入口或建立新快照。'], 'manual', ['base_schema_sha256']),
    'TOOL_APPEND_LIMIT': ('configuration', 'warning', '已達工具追加上限', '此請求或工作階段暫時不能再載入工具。',
                          ['使用固定 MCP 入口探索工作流。'], 'manual', ['epoch', 'append_count']),
    'TOOL_APPEND_POSITION_UNSUPPORTED': ('configuration', 'warning', '目前會話位置不支援工具追加',
                                         '供應商無法在目前的對話項目後新增工具。',
                                         ['使用固定 MCP 入口探索工作流。'], 'manual', ['epoch']),
    'TOOL_APPEND_RECONCILE_REQUIRED': ('state', 'warning', '前次工具載入待查證', '先前請求的結果需要對帳。',
                                       ['查回原模型請求與回執後再接續。'], 'manual', ['request_ref']),
    'OPTIONAL_DECISION_REQUIRED': ('permission', 'warning', '等待替代交付確認', '選用能力的缺口需要獨立的降級版本。',
                                    ['查看省略的能力和替代交付。', '確認新版草稿及案例後再試做。'], 'manual', ['blueprint_hash', 'fallback_contract']),
    'PATTERN_DEPENDENCY_CONFLICT': ('configuration', 'error', 'Pattern 依賴互斥', '版本、權限或依賴的組合無法成立。',
                                    ['查看重複或衝突的 Pattern 和 Adapter 版本。', '修訂草稿後重新解析相依。'], 'after_fix', ['pattern_ref', 'capability_id']),
    'REVISION_CONFLICT': ('state', 'error', '目前版本已變更', '這次操作所對應的草稿或收據不是目前版本。',
                          ['重新讀取草稿或提案版本。', '核對最新差異後再提交。'], 'manual', ['revision']),
    'SECRET_IN_PORTABLE_PACKAGE': ('permission', 'error', '可攜資產含私人資料', '資產、試做證據或鎖定含需要移除的私人資訊。',
                                    ['移除機密欄位與私人路徑。', '保留雜湊或改用本機具名需求後再驗證。'], 'after_fix', ['asset_ref']),
    'CAPABILITY_UNAVAILABLE': ('environment', 'error', '所需工具尚未就緒', '目前的本機或宿主工具與工作流要求不符。',
                               ['查看缺少的能力、版本與回執。', '恢復能力後重新綁定，或在對話中選擇其他交付方式。'], 'after_fix', ['capability_id']),
    'NO_CANDIDATE': ('environment', 'warning', '目前清冊沒有相符工具', '本次觀測的工具未滿足此步驟的能力需求。',
                     ['查看各候選未符合的欄位。', '更新受信清冊後，回到同一補強工作重驗。'], 'after_fix', ['capability_id']),
    'TOOLCHAIN_PREPARATION_BLOCKED': ('environment', 'error', '工具環境未完成準備', '受信配方與目前套件或安裝結果不符。',
                                      ['核對配方來源、平台、版本與 wheel 校驗值。', '修正後在原補強工作重驗。'], 'after_fix', ['operation_id']),
    'RUNTIME_MISMATCH': ('environment', 'error', '工作區 Runtime 不符', '目前執行的 Python 不屬於此工作區的 Runtime。',
                         ['從此工作區啟動底座，再回到原工作重驗。'], 'after_fix', ['expected_python', 'actual_python']),
    'STAGING_PATH_UNUSABLE': ('environment', 'error', '套件暫存位置無法使用', '無法寫入暫存或 uv 快取。',
                              ['核對暫存路徑長度、空間與寫入權限。'], 'after_fix', ['stage', 'staging', 'os_error']),
    'PREPARATION_IO_FAILED': ('environment', 'error', '套件準備程序失敗', '已驗證的安裝配方未完成離線準備。',
                              ['查看 uv 診斷與使用的 Python，修正後重驗。'], 'after_fix', ['stage', 'exit_code', 'os_error']),
    'PREPARATION_AUTHORIZATION_CHANGED': ('permission', 'error', '工具準備需要重新確認', '安裝配方、來源或執行授權已變更。',
                                          ['沿原工作重新檢查配方與來源。', '核對受影響的權限範圍後重新確認。'], 'manual', ['operation_id']),
    'HOST_PREPARATION_PENDING': ('environment', 'warning', '等待宿主配置查證', '配置操作尚未取得範圍相符的回執和最新服務觀測。',
                                 ['依原操作識別碼查詢結果。', '刷新服務觀測，再查證同一配置操作。'], 'after_fix', ['operation_id']),
    'REBIND_REQUIRED': ('environment', 'warning', '原 Run 的工具綁定需重驗', '受影響的步驟已停止派送，已完成成果可查閱。',
                        ['查閱同一工作的補強進度。', '刷新原工具觀測或檢視替代方案。'], 'after_fix', ['rebind_work_id']),
    'TOOL_RESULT_UNKNOWN': ('execution', 'error', '工具執行結果待查', '宿主工具可能已執行，原操作尚無法核對結果。',
                            ['依原操作查核供應方回執。', '確認原操作狀態後再決定如何續作。'], 'manual', ['operation_id', 'provider_receipt']),
    'WORKFLOW_SHARE_BLOCKED': ('permission', 'error', '工作流分享未通過檢查', '這個版本含有無法安全分享的成員。',
                               ['查看分享預覽指出的成員及原因。', '調整來源並重驗新版本後再分享。'], 'after_fix', ['member', 'reason']),
    'WORKFLOW_SHARE_DESTINATION': ('delivery', 'error', '分享檔案無法寫入或核對', '分享路徑已有檔案、無法寫入，或原輸出已變更。',
                                   ['確認原分享檔案的位置與內容。', '需要重新匯出時，指定可寫入的新路徑。'], 'after_fix', ['destination']),
    'WORKFLOW_SHARE_UPDATE_REQUIRED': ('state', 'error', '工作區已有同名流程', '分享版本需經正式更新流程比較與採用。',
                                       ['預覽新版套件並核對工作流版本。', '確認差異後，以工作流更新介面採用。'], 'manual', ['workflow_id', 'version']),
    'ADAPTER_INPUT_REJECTED': ('input', 'error', 'Adapter 拒絕輸入', '案例或執行資料不符合 Adapter 可接受的內容。',
                              ['核對資料埠與欄位格式。', '保留原案例的預期結果並修正輸入或 Adapter。'], 'after_fix', ['capability_id']),
    'ADAPTER_EXECUTION_FAILED': ('execution', 'error', 'Adapter 執行失敗', 'Adapter 回報已宣告的執行失敗。',
                                 ['核對本機運算與相同版本的資格結果。'], 'after_fix', ['capability_id']),
    'ADAPTER_SDK_UNSUPPORTED': ('configuration', 'error', 'Adapter SDK 版本不相容', '此底座不支援套件宣告的 SDK 版本。',
                                ['選擇受支援的 Adapter 版本，或更新底座後重驗。'], 'after_fix', ['capability_id']),
    'ADAPTER_TIMEOUT': ('execution', 'error', 'Adapter 執行逾時', '隔離執行未在已設定的時間內完成。',
                        ['核對案例規模與 Adapter 的執行行為。', '保留逾時證據，修訂方案後重驗。'], 'after_fix', ['capability_id']),
    'TOOLCHAIN_CONSTRUCTION_BLOCKED': ('environment', 'error', 'Adapter 建置未驗收', 'Adapter 來源、資料埠或隔離執行器不符合受信配方。',
                                       ['核對來源指紋、映射或執行器。', '修正後回到原補強工作重驗。'], 'after_fix', ['operation_id']),
    'GRAPH_UNSUPPORTED': ('configuration', 'error', '流程圖使用未支援的功能', '目前底座無法建置這項流程圖宣告。',
                          ['保留藍圖草稿並檢查節點種類。', '使用支援該版本的底座重新驗證。'], 'after_fix', ['blueprint_schema_version']),
    'GRAPH_INVALID': ('configuration', 'error', '流程圖驗證失敗', '流程圖的型別、依賴或路徑無法成立。',
                      ['查看錯誤指出的來源或匯合節點。', '修訂草稿並重新驗證。'], 'after_fix', ['validation_issue']),
    'COLLECTION_UNSAFE_BINDING': ('configuration', 'error', '集合執行的能力未通過預檢', '集合子圖需要可驗證的本機純工具。',
                                  ['核對工具綁定，或校閱循序配置。'], 'after_fix', ['node', 'tool']),
    'COLLECTION_INVALID_KEY': ('input', 'error', '集合成果的來源鍵不合格', '具名成果需要所有項目各有唯一鍵。',
                               ['補齊缺少的鍵或修正重複鍵後重跑。'], 'after_fix', []),
    'COLLECTION_PAUSED': ('state', 'warning', '集合派送已停用', '已保存工作進度及可核對的子工作。',
                          ['需要續跑時重新開放集合派送，再從原執行接續。'], 'after_fix', []),
    'COLLECTION_RECONCILE_REQUIRED': ('state', 'warning', '集合項目須核對原工作', '至少一個既有子工作尚未完成對帳。',
                                      ['沿原執行續做以查核子工作。'], 'after_fix', []),
    'IMPORT_NOT_FOUND': ('input', 'error', '找不到來源匯入校閱', '目前工作區沒有對應的來源匯入紀錄。',
                         ['核對匯入識別碼與工作區。', '如已更換來源，重新選取檔案並保存校閱。'], 'after_fix', ['import_id']),
    'IMPORT_SOURCE_CHANGED': ('state', 'warning', '來源已更新', '目前檔案和已校閱的來源無法對帳。',
                              ['重新選取來源與校閱結構。', '使用新的請求識別碼保留本次變更。'], 'after_fix', ['import_id']),
    'IMPORT_SOURCE_INVALID': ('input', 'error', '來源檔案不符', '匯入需要工作區內可解析的 n8n JSON。',
                              ['選取實際匯出的原始 JSON。', '核對編碼、重複鍵及來源路徑。'], 'after_fix', ['source_path']),
    'IMPORT_SOURCE_LIMIT': ('input', 'error', '來源超過匯入上限', '檔案大小、節點、連線或巢狀深度超過上限。',
                            ['在 n8n 將流程拆成可獨立校閱的段落，再重新匯出。'], 'after_fix', ['source_limit']),
    'IMPORT_SOURCE_UNAVAILABLE': ('input', 'error', '無法讀取來源', '來源檔案無法安全開啟或讀取中途已變更。',
                                  ['確認檔案及所在資料夾可讀，關閉正在覆寫的工具後重新預覽。'], 'after_fix', ['source_path']),
    'IMPORT_UNSUPPORTED_SEMANTIC': ('configuration', 'warning', '來源流程需要修訂', '目前對映缺少此節點、分支或版本的等價證據。',
                                    ['回到原匯入校閱查看受影響位置。', '以受支援的流程修訂草案並重新確認。'], 'after_fix', ['import_id']),
    'IMPORT_DISABLED': ('configuration', 'warning', '來源匯入暫停', '目前設定關閉 n8n 匯入或單筆對映。',
                        ['查看既有校閱與工作，或依維護指南核對匯入設定。'], 'manual', ['import_profile']),
    'STUDIO_UNAVAILABLE': ('environment', 'error', '訪談服務無法啟動', '未收到本機 Studio 的有效回覆。',
                           ['用發行包的 Studio 啟動器準備環境。', '確認本機 Studio Python 路徑及版本。'], 'after_fix', ['studio_environment']),
    'STUDIO_TIMEOUT': ('execution', 'error', '訪談服務回覆逾時', '目前無法確認訪談操作是否已經保存。',
                       ['先重新讀取專案狀態。', '必要時重送相同請求識別碼。'], 'after_fix', ['request_id']),
    'HANDOFF_RESULT_UNAVAILABLE': ('state', 'warning', '設計交接結果待查', '目前無法核對原設計工作與 Studio 版次的收據。',
                                   ['依原工作及請求識別碼查核既有收據，再接續同一請求。'], 'manual', ['work_id']),
    'BLUEPRINT_BLOCKED': ('configuration', 'warning', '藍圖設計需要校閱', '請核對目前版次的設計缺口與校閱回覆。',
                          ['讀取 Studio 的設計階段與下一個操作。'], 'after_fix', ['project_id', 'revision']),
    'USER_CONFIRMATION_REQUIRED': ('permission', 'warning', '等待使用者答覆', '請在目前的桌面對話回答這個問題。',
                                   ['查看問題、草稿與專案版本。', '直接回覆你的決定或修改內容。'], 'after_fix', ['project_id', 'revision']),
    'INPUT_NOT_FOUND': ('input', 'error', '找不到輸入', '指定的檔案、流程或執行紀錄不存在。',
                        ['確認名稱與路徑後重新選取。', '若專案曾搬移，從目前工作區重新開啟。'], 'after_fix', ['requested_identity']),
    'INVALID_CONFIGURATION': ('configuration', 'error', '設定需要修正', '設定或輸入參數未通過檢查。',
                              ['檢查設定檔與預先檢查列出的欄位。', '修正後重新產生計畫再執行。'], 'after_fix', ['validation_issue']),
    'DISK_SPACE_INSUFFICIENT': ('storage', 'error', '可用空間不足', '本機磁碟空間不足以安全完成這次工作。',
                                ['保留既有成果，先釋出目標磁碟空間。', '確認剩餘空間後重新執行。'], 'after_fix', ['required_bytes', 'available_bytes']),
    'RESOURCE_INTEGRITY_FAILED': ('resource', 'error', '資源完整性未通過', '模型、快取或交付檔案缺失或與記錄不符。',
                                  ['檢查檔案是否移動或修改。', '依流程說明重新準備資源或重算受影響步驟。'], 'after_fix', ['expected_hash', 'observed_hash']),
    'DEPENDENCY_UNAVAILABLE': ('dependency', 'error', '所需環境尚未就緒', '執行所需的環境、資源或服務目前不可用。',
                               ['執行 doctor 查看缺項。', '準備所需環境後重試；離線時先確認快取已齊全。'], 'after_fix', ['dependency_status']),
    'PROCESS_START_FAILED': ('process', 'error', '無法啟動工作程序', '本機 Worker 或其執行環境未能啟動。',
                             ['查看 process evidence 的啟動錯誤。', '確認執行檔與權限後重試。'], 'after_fix', ['process_evidence']),
    'WORKER_TIMEOUT': ('process', 'error', '處理超過時間限制', 'Worker 未在設定時間內完成，底座已嘗試停止程序樹。',
                       ['查看最後進度與 process evidence。', '確認輸入大小和資源，必要時調整流程逾時設定。'], 'manual', ['timeout_seconds', 'last_event']),
    'TIME_LIMIT': ('execution', 'error', '工作流已達迭代期限', '本機工作已依迭代時間上限停止，既有檢查點可供查閱。',
                   ['查看迭代最後進度與檢查點。', '確認輸入範圍和時間上限後再續作。'], 'manual', ['step', 'last_event']),
    'WORKER_CRASHED': ('process', 'error', '工作程序異常結束', 'Worker 回報非零退出；目前不能只憑退出碼確定根因。',
                       ['查看 Worker 日誌及 process evidence。', '保留 error_id，將已遮罩的診斷交給維護者。'], 'manual', ['exit_code', 'process_evidence']),
    'STATE_CONFLICT': ('state', 'error', '目前狀態無法執行此操作', '工作可能仍在執行、被取消或已由另一個程序更新。',
                       ['查詢 Run 狀態與最後事件。', '等待進行中的操作結束後重新取得狀態。'], 'manual', ['run_state', 'state_version']),
    'DELIVERY_FAILED': ('delivery', 'error', '成果未能安全交付', '新版本未通過校驗或發布；前一版正式成果應保持可用。',
                        ['查看交付版本與交易診斷。', '確認 staging 和磁碟狀態後重試，不要手動覆寫正式版本。'], 'manual', ['delivery_manifest', 'pointer']),
    'PERMISSION_DENIED': ('permission', 'error', '操作尚未獲准', '此動作需要明確確認，或目前路徑不允許寫入。',
                          ['檢查目標路徑與操作範圍。', '只有在確認影響後才重新執行需要核准的操作。'], 'manual', ['path_policy']),
    'UNEXPECTED_INTERNAL_ERROR': ('internal', 'error', '發生未預期的內部錯誤', '目前沒有足夠證據判定根因。',
                                  ['保留 error_id 與最後事件。', '匯出已遮罩診斷交給維護者查核。'], 'manual', ['exception_chain']),
    'DIAGNOSTIC_PERSIST_FAILED': ('diagnostic', 'error', '問題紀錄未完整保存', '部分日誌或診斷未能寫入；原始錯誤仍保留。',
                                  ['記下 error_id 與終端顯示的最低限度訊息。', '確認日誌磁碟與權限後再重試。'], 'after_fix', ['diagnostic_persistence']),
    'UNKNOWN': ('unknown', 'error', '尚無法判定問題', '目前證據不足，不能猜測故障原因。',
                ['記下 error_id 與最後已確認事件。', '匯出已遮罩診斷供維護者查核。'], 'manual', ['event_timeline']),
}

# Every base FlowError code is explicit here; tests compare this list with source.
GROUPS = {
    'INPUT_NOT_FOUND': '''FLOW_UNKNOWN INPUT_MISSING RUN_UNKNOWN EXECUTION_UNKNOWN TASK_UNKNOWN RESOURCE_MISSING DIAGNOSTIC_UNKNOWN DELIVERY_UNKNOWN
        CONVERSATION_CASE_UNKNOWN TOOL_NOT_FOUND''',
    'INVALID_CONFIGURATION': '''API_KEY_MISSING BUDGET_EXHAUSTED INTENT_CONFIG INTENT_PARAMETER INTENT_TASK INTENT_TRUNCATED
        OUTPUT_CONFLICT OUTPUT_LAYOUT PREFLIGHT_BLOCKED PROCESS_ARGUMENTS PROFILE_COLLISION PROFILE_INVALID
        ROUTER_DISABLED ROUTER_NOT_CONFIGURED RUN_SPEC_INVALID RUN_SPEC_MISMATCH TASK_ACTION_PARAMETERS
        TASK_CONFIG TASK_ACTION_UNKNOWN TASK_CAPABILITY USAGE_REQUEST_ID INPUT_OR_ENVIRONMENT
        CONVERSATION_CASE_REQUIRED CONVERSATION_CASE_SCOPE_INVALID CONVERSATION_PREVIEW_REQUIRED CONVERSATION_QUEUE_REQUIRED
        HOST_USER_EVENT_REQUIRED QUALITY_PENDING PRODUCTION_DESIGN_REVIEW_REQUIRED FORMAL_CASE_RECEIPT_REQUIRED
        PRODUCTION_PROVIDER_BINDING_REQUIRED''',
    'DISK_SPACE_INSUFFICIENT': '''DISK_SPACE''',
    'RESOURCE_INTEGRITY_FAILED': '''ARCHIVE_INVALID ARTIFACT_LINK ARTIFACT_MISSING ARTIFACT_PATH ARTIFACT_SET_INVALID
        RESOURCE_HASH RESOURCE_REDIRECT RESOURCE_SIZE TASK_ARCHIVE TASK_INTEGRITY''',
    'DEPENDENCY_UNAVAILABLE': '''DOWNLOAD_FAILED ENV_INVALID ENV_MISSING OFFLINE_LLM OFFLINE_RESOURCE_MISSING
        PROFILE_MISSING SUPERVISOR_HEARTBEAT TASK_PREPARE UV_MISSING PLAN_NO_STATE WORKFLOW_NOT_READY''',
    'PROCESS_START_FAILED': '''PROCESS_START SUPERVISOR_IDENTITY SUPERVISOR_START''',
    'WORKER_TIMEOUT': '''PROCESS_TIMEOUT TOOLCHAIN_PREPARATION_TIMEOUT''',
    'WORKER_CRASHED': '''PROCESS_FAILED''',
    'MODEL_OUTPUT_INVALID': '''MODEL_REVIEW_INVALID MODEL_REVISION_INVALID''',
    'STATE_CONFLICT': '''BUSY DB_BUSY DELIVERY_CONFLICT HUMAN_REVIEW_PRESENT IDEMPOTENCY_CONFLICT LLM_UNCERTAIN
        OUTPUT_EXISTS PROCESS_CANCELLED RUN_CANCEL_REQUESTED RUN_CONTEXT_MISMATCH RUN_CONTEXT_REQUIRED
        STATE_CONFLICT TASK_AMBIGUOUS TASK_DUPLICATE TASK_RESTART INTERRUPTED
        SCHEMA_BACKUP_INVALID SCHEMA_MISMATCH SCHEMA_TOO_NEW RETRY_UNSAFE PREFLIGHT_STALE
        CONVERSATION_CASE_STATE_INVALID CONVERSATION_CASE_EVENT_CONFLICT''',
    'DELIVERY_FAILED': '''DELIVERY_INCOMPLETE DELIVERY_INVALID DELIVERY_PATH DELIVERY_RECOVERY_REQUIRED
        DELIVERY_REQUIRED DELIVERY_RUN_ID DELIVERY_STAGE_EXISTS DELIVERY_TRANSACTION_EXISTS
        DELIVERY_VERSION_EXISTS''',
    'PERMISSION_DENIED': '''ARCHIVE_UNTRUSTED DB_READ_UNAVAILABLE GC_CONFIRM_REQUIRED GC_PATH LOCAL_LLM_FORBIDDEN PLAN_SIDE_EFFECT
        OUTPUT_LINK OUTPUT_PROTECTED ROLLBACK_CONFIRM_REQUIRED TASK_FOLDER''',
    'UNEXPECTED_INTERNAL_ERROR': '''HANDLER_CONTRACT LLM_RESPONSE_TOO_LARGE UNEXPECTED_ERROR PLAN_PROBE_FAILED''',
    'DIAGNOSTIC_PERSIST_FAILED': '''EVENT_LOCK_TIMEOUT EVENT_PERSIST_FAILED EVENT_TOO_LARGE PROCESS_EVIDENCE PROCESS_LOG_FAILED''',
}

GROUPS['RESOURCE_INTEGRITY_FAILED'] += ' WORKFLOW_UPDATE_INVALID'
GROUPS['STATE_CONFLICT'] += ' WORKFLOW_UPDATE_CONFLICT WORKFLOW_UPDATE_PENDING'

ALIASES = {}
for canonical, names in GROUPS.items():
    for name in names.split():
        if name in ALIASES:
            raise RuntimeError(f'Duplicate Error Catalog alias: {name}')
        ALIASES[name] = canonical

SPECIFIC = {
    'MODEL_REVIEW_INVALID': ('已保存回執，模型審查或批評缺少必要結論、理由或待修項。', ['核對審查規則及回執識別。', '修正模型輸出設定後再送出審查。']),
    'MODEL_REVISION_INVALID': ('已保存回執，修訂成果的資料型別與原候選不同。', ['保留原候選，核對修訂步驟的資料型別。', '確認回執及用量後決定是否重試。']),
    'WORKFLOW_UPDATE_INVALID': ('流程 ZIP、更新紀錄或備份未通過完整性與安全檢查。', ['保留現有資料，取得正確的流程發行 ZIP 後重試；備份損壞請交維護者查核。']),
    'WORKFLOW_UPDATE_CONFLICT': ('附件、目標版本或套件內容已改變，不能直接套用或回復。', ['重新預覽新版 ZIP，核對流程識別碼與版本；不要手動覆蓋設定或成果。']),
    'WORKFLOW_UPDATE_PENDING': ('上次流程更新尚未完成，底座已暫停載入套件。', ['執行 recover-workflow-update 復原，再重新預覽與更新。']),
    'INPUT_MISSING': ('輸入檔案不存在或不是一般檔案。', ['重新選取可讀的輸入檔案。']),
    'TASK_UNKNOWN': ('工作區內找不到指定流程。', ['確認流程包與 flow_base 放在同一工作區後重新列出流程。']),
    'EXECUTION_UNKNOWN': ('找不到指定的待執行工作。', ['核對完整 execution_id 與工作區位置。']),
    'BUSY': ('另一個寫入型 Run 正在使用工作區。', ['用 history 或 diagnose 確認其狀態，完成後再提交。']),
    'HUMAN_REVIEW_PRESENT': ('正式成果含人工修訂或核准，重跑不能覆寫。', ['使用流程宣告的審閱能力，或選擇新的輸出工作。']),
    'OFFLINE_RESOURCE_MISSING': ('離線模式缺少流程需要的資源。', ['連線準備資源並驗證後，再以離線模式執行。']),
    'RESOURCE_HASH': ('下載資源的雜湊與宣告不符。', ['不要使用該檔案；重新準備並驗證資源。']),
    'PROCESS_FAILED': ('Worker 非零退出，根因仍待日誌與 OS 證據查證。', ['用 diagnose 查最後事件，再檢查 Worker 日誌與 process evidence。']),
    'PROCESS_TIMEOUT': ('Worker 超過逾時限制並已進入停止程序。', ['查看最後進度；確認資源後由使用者決定是否重試。']),
    'SCHEMA_TOO_NEW': ('資料庫來自較新版底座。', ['使用相容的新版本開啟，不要以舊版程式寫入。']),
    'SCHEMA_MISMATCH': ('資料庫欄位或遷移紀錄不一致。', ['停止寫入，依已驗證備份與 migration 指引還原。']),
    'SCHEMA_BACKUP_INVALID': ('遷移備份校驗失敗。', ['停止升級，保存原資料庫並重新建立可驗證備份。']),
    'DELIVERY_RECOVERY_REQUIRED': ('前次交付交易尚未安全完成恢復。', ['先重新開啟專案完成 reconcile，保留 transaction journal。']),
    'DELIVERY_INVALID': ('版本清單或其中檔案不完整。', ['保留前一版指標，依錯誤 ID 查出缺少的檔案。']),
    'ROLLBACK_CONFIRM_REQUIRED': ('回復舊成果尚未取得明確確認。', ['檢視目標版本與影響，再以 confirm 重新執行。']),
    'GC_CONFIRM_REQUIRED': ('清理仍在 dry-run 階段。', ['先檢視候選與位元組數，確認後才執行清理。']),
    'API_KEY_MISSING': ('流程啟用了 API，但設定的環境金鑰不存在。', ['只在本機安全設定金鑰，重新執行驗證。']),
    'BUDGET_EXHAUSTED': ('已達流程設定的 API 用量限制。', ['檢查用量收據，調整工作或經核准的預算後重試。']),
    'UV_MISSING': ('找不到 uv。', ['使用隨附啟動器準備 uv，再重新開啟流程。']),
    'TASK_INTEGRITY': ('已安裝流程包與 manifest 指紋不一致。', ['從可信發行包重新安裝該流程；保留既有 outputs。']),
    'OUTPUT_EXISTS': ('輸出資料夾屬於其他工作或含未識別資料。', ['選擇空資料夾或原工作既有輸出位置，不要手動覆寫。']),
    'OUTPUT_PROTECTED': ('輸出路徑指向底座、狀態或其他受保護區域。', ['選擇流程 outputs/<工作> 之下的獨立成果資料夾。']),
    'TASK_ACTION_UNKNOWN': ('流程沒有宣告此操作。', ['執行 catalog 查看可用 actions，使用正確名稱。']),
    'TASK_CAPABILITY': ('已安裝流程未提供要求的能力。', ['查看流程 manifest 的能力清單，改用已宣告的操作。']),
    'TASK_RESTART': ('流程套件在本次工作階段中已更動。', ['關閉底座後重新開啟，以載入一致版本。']),
    'DELIVERY_UNKNOWN': ('找不到指定的交付版本。', ['用 history 或 diagnose 核對 delivery_id。']),
    'RUN_CANCEL_REQUESTED': ('取消已提出或工作正在停止。', ['等待 Worker 真正退出，再查看最終 Run 狀態。']),
    'PROCESS_CANCELLED': ('Worker 已確認停止。', ['查看 Run 狀態與已保存進度；需要時建立新 Run。']),
    'DELIVERY_REQUIRED': ('執行完成但尚無可驗證的正式交付。', ['保留 staging，檢查交付清單後再發布。']),
    'DELIVERY_STAGE_EXISTS': ('同一 Run 的 staging 已存在。', ['先用 diagnose 確認前次交易，再執行恢復。']),
    'DELIVERY_TRANSACTION_EXISTS': ('交付 journal 尚未清理。', ['重新開啟專案執行恢復，不要刪除 transaction 檔。']),
    'OUTPUT_LINK': ('輸出路徑包含符號連結或 junction。', ['改用直接的本機資料夾，避免指向受保護區域。']),
    'ARCHIVE_UNTRUSTED': ('流程封裝來源未通過可信檢查。', ['只使用來源可追溯的正式發行包。']),
    'ROUTER_DISABLED': ('可選 LLM 路由已停用。', ['改用本機路由，或在確認政策後啟用設定。']),
    'ROUTER_NOT_CONFIGURED': ('LLM 路由缺少完整設定。', ['檢查 provider、價格驗證與本機金鑰設定。']),
    'OFFLINE_LLM': ('離線模式不能呼叫外部 LLM。', ['改用本機路由，或明確切換到允許連線的模式。']),
    'LOCAL_LLM_FORBIDDEN': ('目前流程禁止外部 LLM API。', ['沿用本機流程與宿主路由，不要傳送流程輸入。']),
    'LLM_UNCERTAIN': ('上次 API 請求結果不明，不能安全自動重送。', ['檢查用量收據與歷史，再由人決定是否重試。']),
    'TASK_AMBIGUOUS': ('多個流程符合所選名稱。', ['用 catalog 查穩定 flow_id，明確指定目標。']),
    'TASK_DUPLICATE': ('工作區有重複流程身分。', ['移除或修正重複的流程包後重新列出。']),
    'ENV_MISSING': ('流程專用 Python 環境尚未建立。', ['先執行 prepare，再驗證所選 profile。']),
    'ENV_INVALID': ('流程專用環境未通過建立後檢查。', ['保留安裝紀錄，重新準備該 profile。']),
    'PROFILE_MISSING': ('流程宣告的依賴 profile 未登錄。', ['檢查流程包的 profile 設定與 lock 檔。']),
    'PROFILE_INVALID': ('依賴 profile 的 Python 或 uv lock 設定無效。', ['對照流程 README 修正 profile，再執行 prepare。']),
    'SUPERVISOR_HEARTBEAT': ('本機監督程序未能維持執行 lease。', ['重新開啟專案執行 reconcile，查看最後事件與程序證據。']),
    'RUN_CONTEXT_REQUIRED': ('操作缺少本次 Run 的安全脈絡。', ['透過底座執行流程；維護者應檢查 Adapter 的 context 傳遞。']),
    'PROCESS_EVIDENCE': ('Worker 證據檔無法保存。', ['確認 share_logs 的空間與權限，保留已顯示的 error_id。']),
    'PROCESS_LOG_FAILED': ('Worker 輸出未能完整保存。', ['查看 process evidence 的截斷／寫入狀態，確認日誌空間。']),
    'EVENT_PERSIST_FAILED': ('關鍵事件在操作前無法落盤。', ['確認 share_logs 可寫，修復後再重試；操作尚未安全開始。']),
    'EVENT_LOCK_TIMEOUT': ('事件紀錄被另一程序占用過久。', ['確認同一 Run 的其他程序狀態後重試。']),
    'GC_PATH': ('清理候選含不安全連結或越界路徑。', ['保留候選，先檢查目錄與 symlink。']),
    'RETRY_UNSAFE': ('原輸入、流程版本或副作用狀態不足以證明重試安全。', ['重新檢查計畫，由使用者明確提交新 Run。']),
    'PREFLIGHT_STALE': ('工作流套件、環境觀測或預檢有效期限已改變。', ['重新執行工作流套件預檢。']),
    'PLAN_SIDE_EFFECT': ('流程在計畫階段嘗試執行會改動狀態的操作。', ['請維護者修正 Adapter.plan，只保留唯讀檢查。']),
    'PLAN_PROBE_FAILED': ('隔離計畫程序未能完成。', ['保留本次錯誤編號，檢查流程包與本機環境。']),
}


def explain_error(code, *, cause_status='unknown', evidence=None):
    canonical = code if code in STANDARD else ALIASES.get(code, 'UNKNOWN')
    category, severity, title, message, actions, retry, requirements = STANDARD[canonical]
    if code in SPECIFIC:
        message, actions = SPECIFIC[code]
    return {'code': code, 'canonical_code': canonical, 'known': canonical != 'UNKNOWN',
            'category': category, 'severity': severity, 'user_title': title,
            'user_message': message, 'suggested_actions': list(actions),
            'retry_policy': retry, 'help_key': canonical.lower().replace('_', '-'),
            'evidence_requirements': list(requirements),
            'cause_status': cause_status if cause_status in {'confirmed','suspected','unknown'} else 'unknown',
            'evidence': evidence if isinstance(evidence, list) else []}


def explain_exception(exc, diagnostic=None):
    from ..runtime import FlowError
    original_code = exc.code if isinstance(exc, FlowError) else None
    if isinstance(exc, FlowError):
        code = exc.code
        if code == 'PREFLIGHT_BLOCKED':
            blockers = exc.details.get('blockers', [])
            if (isinstance(blockers, list) and len(blockers) == 1 and isinstance(blockers[0], dict)) and (blockers[0].get('code') == 'DISK_SPACE'):
                code = 'DISK_SPACE_INSUFFICIENT'
    elif isinstance(exc, ValidationError):
        code = 'INVALID_CONFIGURATION'
    elif isinstance(exc, FileNotFoundError):
        code = 'INPUT_NOT_FOUND'
    elif isinstance(exc, PermissionError):
        code = 'PERMISSION_DENIED'
    elif isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        code = 'DISK_SPACE_INSUFFICIENT'
    elif isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        code = 'WORKER_TIMEOUT'
    elif isinstance(exc, subprocess.CalledProcessError):
        code = 'WORKER_CRASHED'
    else:
        code = 'UNKNOWN'
    diagnostic = diagnostic or {}
    explanation = explain_error(code, cause_status=diagnostic.get('cause_status', 'unknown'),
                                evidence=diagnostic.get('evidence'))
    if original_code == 'PREFLIGHT_BLOCKED':
        explanation['code'] = original_code
    if original_code == 'BLUEPRINT_BLOCKED':
        from ..diagnostics import redact

        explanation['user_message'] = redact(str(exc))
    return explanation
