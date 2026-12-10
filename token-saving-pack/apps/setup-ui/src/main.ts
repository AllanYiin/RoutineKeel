import { Channel, invoke, isTauri } from "@tauri-apps/api/core";
import "./styles.css";

type HostId = "codex" | "claude_code";
type HostState = "detected" | "missing" | "unknown";
type FeatureState = "enabled" | "not_configured" | "unknown";
type FeatureId = "output_budget" | "compaction_budget" | "project_intake" | "local_evidence" | "web_evidence"
  | "conversation_handoff" | "documa_evidence" | "documa_codegraph" | "documa_skill_loader" | "devnote_handoff"
  | "web_fetch" | "devnote_format" | "code_mode" | "prompt_cache_control";
type PythonBinding = { root: string; interpreter: string; source: string };
type FeatureStatus = {
  id: FeatureId;
  state: FeatureState;
  amount: number | null;
  source: string | null;
  managed: boolean;
  reason: string | null;
  pythonBinding?: PythonBinding | null;
};
type HostStatus = {
  hostId: HostId;
  state: HostState;
  version: string | null;
  executable?: string;
  candidates?: string[];
  pythonCandidates?: PythonBinding[];
  features?: FeatureStatus[];
  reason?: string;
};
type Snapshot = { snapshotId: string; hosts: HostStatus[] };
type Choice = { hostId: HostId; featureId: FeatureStatus["id"]; enabled: boolean };
type DetectionRequest = { project: string | null; projectSkills: boolean; codexExecutable: string | null; claudeExecutable: string | null; codexPythonVenv: string | null; claudePythonVenv: string | null };
type Change = {
  hostId: HostId;
  featureId: FeatureId;
  path: string;
  key: string;
  previous: number | null;
  next: number | null;
  newFile: boolean;
  createDirectories?: string[];
  pythonBinding?: PythonBinding | null;
};
type Plan = { planId: string; snapshotId: string; changes: Change[] };
type Step = "detect" | "choose" | "preview" | "result" | "history" | "restore" | "usage";
type UsageSource = "codex" | "claude";
type UsageScope = "main" | "subagent" | "unknown";
type UsageReport = {
  inputIncludesCache: boolean;
  ignoredInvalidRecords: number;
  groups: {
    scope: UsageScope;
    samples: number;
    counts: { input: number | null; cachedInput: number | null; cacheCreation: number | null; output: number | null };
  }[];
};
type Receipt = {
  transactionId: string;
  state: "applying" | "applied" | "restored" | "needs_recovery";
  changed: string[];
  outstanding: string[];
  retainedDirectories?: string[];
  error: string | null;
};
type RestoreAction = "restore_file" | "remove_created_file" | "remove_empty_created_directory" | "preserve_directory" | "unchanged" | "conflict";
type RestorePlan = {
  planId: string;
  transactionId: string;
  targets: { path: string; action: RestoreAction }[];
};
const RESTORE_ACTIONS: Record<RestoreAction, string> = {
  restore_file: "還原安裝前的設定",
  remove_created_file: "移除這次新增的設定檔",
  remove_empty_created_directory: "若目錄為空，移除這次建立的目錄",
  preserve_directory: "保留現有目錄",
  unchanged: "已是原始狀態",
  conflict: "保留外部修改，需另外核對",
};
const RECEIPT_STATES: Record<Receipt["state"], string> = {
  applied: "已套用",
  restored: "已復原",
  applying: "上次作業中斷",
  needs_recovery: "需要處理",
};

const NAMES: Record<HostId, string> = { codex: "Codex", claude_code: "Claude Code" };
const STATUS: Record<HostState, string> = { detected: "已偵測", missing: "尚未安裝", unknown: "待確認" };
const LINKS: Record<HostId, string> = {
  codex: "https://developers.openai.com/codex/cli/",
  claude_code: "https://code.claude.com/docs/en/quickstart",
};
const BUDGET_NAMES: Record<HostId, string> = {
  codex: "工具輸出上限",
  claude_code: "MCP 工具輸出上限",
};
const MODULE_NAMES: Record<Exclude<FeatureId, "output_budget">, string> = {
  compaction_budget: "長對話自動壓縮視窗",
  project_intake: "接手專案與按需閱讀",
  local_evidence: "精準讀檔與 Git 輸出摘要",
  web_evidence: "網頁取證",
  web_fetch: "網頁查詢子代理",
  conversation_handoff: "長對話交接",
  documa_evidence: "Documa 文件證據",
  documa_codegraph: "Documa 程式關聯",
  documa_skill_loader: "Documa 按預算載入 Skills",
  devnote_handoff: "DEVNOTE 交接",
  devnote_format: "DEVNOTE 標準寫法",
  code_mode: "Code Mode（實驗）",
  prompt_cache_control: "提示快取存續時間",
};

function featureName(hostId: HostId, id: FeatureId) {
  return id === "output_budget" ? BUDGET_NAMES[hostId] : MODULE_NAMES[id];
}

function choiceKey(hostId: HostId, featureId: FeatureId) {
  return `${hostId}/${featureId}`;
}

function byId<T extends HTMLElement>(id: string): T {
  const node = document.getElementById(id);
  if (!node) throw new Error(`The setup window is missing #${id}.`);
  return node as T;
}

const main = byId<HTMLElement>("main");
const title = byId<HTMLHeadingElement>("heading");
const intro = byId<HTMLParagraphElement>("intro");
const content = byId<HTMLDivElement>("content");
const settings = byId<HTMLDetailsElement>("settings");
const message = byId<HTMLParagraphElement>("message");
const primary = byId<HTMLButtonElement>("scan");
const secondary = byId<HTMLButtonElement>("secondary");
const history = byId<HTMLButtonElement>("history");
const usageButton = byId<HTMLButtonElement>("usage");
const DRAFT_KEY = "tsp.setup-draft.v1";
const REQUEST_INPUTS = [
  ["project", "project"],
  ["codexExecutable", "codex-executable"],
  ["claudeExecutable", "claude-executable"],
  ["codexPythonVenv", "codex-python-venv"],
  ["claudePythonVenv", "claude-python-venv"],
] as const;

let step: Step = "detect";
let snapshot: Snapshot | undefined;
let choices = new Map<string, Choice>();
let plan: Plan | undefined;
let receipt: Receipt | undefined;
let receipts: Receipt[] = [];
let restore: RestorePlan | undefined;
let returningFromRestore = false;
let usageSource: UsageSource = "codex";
let usagePath = "";
let usageReport: UsageReport | undefined;
let busy = false;

function element<K extends keyof HTMLElementTagNameMap>(tag: K, text?: string, className?: string) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function initialHosts(): HostStatus[] {
  return [
    { hostId: "codex", state: "unknown", version: null },
    { hostId: "claude_code", state: "unknown", version: null },
  ];
}

function renderHosts(hosts: HostStatus[]) {
  const list = element("ul", undefined, "hosts");
  list.setAttribute("aria-label", "助理清單");
  for (const host of hosts) {
    const item = element("li", undefined, "host");
    const facts = element("div", undefined, "host-facts");
    facts.append(element("strong", NAMES[host.hostId]));
    if (host.executable) facts.append(element("div", host.executable, "path"));
    if (host.reason) facts.append(element("p", host.reason, "item-note"));
    if (host.state === "missing") {
      const link = element("a", "官方安裝說明");
      link.href = LINKS[host.hostId];
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      facts.append(link);
    }
    if ((host.candidates?.length ?? 0) > 1) {
      const picker = element("select");
      picker.setAttribute("aria-label", `指定 ${NAMES[host.hostId]} 執行檔`);
      picker.append(new Option("選擇執行檔", ""));
      for (const path of host.candidates ?? []) picker.append(new Option(path, path));
      picker.addEventListener("change", () => {
        const id = host.hostId === "codex" ? "codex-executable" : "claude-executable";
        byId<HTMLInputElement>(id).value = picker.value;
        if (picker.value) {
          choices.clear();
          void scan();
        }
      });
      facts.append(picker);
    }
    const badge = element("span", host.version ? `${STATUS[host.state]} · ${host.version}` : STATUS[host.state], "host-status");
    if (host.pythonCandidates?.length) {
      const id = host.hostId === "codex" ? "codex-python-venv" : "claude-python-venv";
      const field = byId<HTMLInputElement>(id);
      const picker = element("select");
      picker.dataset.pythonHost = host.hostId;
      picker.setAttribute("aria-label", `指定 ${NAMES[host.hostId]} Python venv`);
      picker.append(new Option("自動辨識 Python venv", ""));
      for (const binding of host.pythonCandidates) {
        picker.append(new Option(`${binding.source} · ${binding.root}`, binding.root));
      }
      if (field.value && !host.pythonCandidates.some(binding => binding.root === field.value)) {
        picker.append(new Option(`先前選取的 venv 已找不到 · ${field.value}`, field.value));
      }
      picker.value = field.value;
      picker.addEventListener("change", () => {
        field.value = picker.value;
        void scan();
      });
      facts.append(picker);
    }
    badge.dataset.state = host.state;
    item.append(facts, badge);
    list.append(item);
  }
  content.replaceChildren(list);
}

function renderChoices() {
  const list = element("div", undefined, "hosts features");
  for (const host of snapshot?.hosts ?? []) {
    for (const feature of host.features ?? []) {
      const row = element("label", undefined, "host feature");
      const input = element("input");
      input.type = "checkbox";
      input.dataset.feature = feature.id;
      input.dataset.host = host.hostId;
      const key = choiceKey(host.hostId, feature.id);
      input.checked = choices.get(key)?.enabled ?? feature.state === "enabled";
      input.disabled = feature.managed || feature.state === "unknown";
      input.addEventListener("change", () => {
        choices.set(key, { hostId: host.hostId, featureId: feature.id, enabled: input.checked });
        saveDraft();
      });

      const details = element("span", undefined, "host-facts");
      details.append(
        element("strong", `${NAMES[host.hostId]} · ${featureName(host.hostId, feature.id)}`),
        element("span", feature.state === "enabled" ? (feature.amount === null ? "目前已開啟" : `目前已開啟 · ${feature.amount}${feature.id === "prompt_cache_control" ? " 分鐘" : ""}`)
          : feature.state === "unknown" ? "目前狀態待確認" : "尚未設定", "item-note"),
      );
      if (feature.source) details.append(element("span", feature.source, "path"));
      if (feature.pythonBinding) {
        details.append(element("span", `Python venv（${feature.pythonBinding.source}）`, "item-note"),
          element("code", feature.pythonBinding.interpreter, "path"));
      }
      if (feature.reason) details.append(element("span", feature.reason, "item-note"));
      row.append(input, details);
      list.append(row);
    }
  }
  content.replaceChildren(list);
}

function renderPlan() {
  if (!plan?.changes.length) {
    content.replaceChildren(element("p", "已符合目前選擇，無需更新設定。", "plan-empty"));
    return;
  }
  const list = element("ul", undefined, "hosts");
  for (const change of plan.changes) {
    const item = element("li", undefined, "host");
    const detail = element("details", undefined, "plan-item");
    const budget = change.featureId === "output_budget" || change.featureId === "compaction_budget";
    const updatingModule = !budget && change.previous !== null && change.next !== null;
    const verb = budget
      ? (change.newFile ? "新增設定檔" : change.next === null ? "移除專用上限" : "修改設定")
      : (change.next === null ? "移除 Pack 模組" : updatingModule ? "更新 Pack 模組" : "安裝 Pack 模組");
    const directories = change.createDirectories ?? [];
    detail.append(
      element("summary", `${NAMES[change.hostId]} · ${featureName(change.hostId, change.featureId)} · ${verb}`),
      element("code", change.path, "path"),
      element("p", budget
        ? `${change.key}　${change.previous ?? "未設定"} → ${change.next ?? "未設定"}`
        : `${change.key}　${change.next === null ? "已安裝 → 移除" : updatingModule ? "Sonnet 4.5 → Sonnet 5" : "未安裝 → 已安裝"}`, "item-note"),
    );
    for (const directory of directories) {
      detail.append(element("p", `將建立目錄：${directory}`, "item-note"));
    }
    if (change.pythonBinding) {
      detail.append(element("p", `Python venv · ${change.pythonBinding.source}`, "item-note"),
        element("code", change.pythonBinding.interpreter, "path"));
    }
    item.append(detail);
    list.append(item);
  }
  content.replaceChildren(list);
}

function renderReceipt() {
  if (!receipt) return;
  const applied = receipt.state === "applied";
  const paths = applied ? receipt.changed : receipt.outstanding;
  const list = element("ul", undefined, "hosts");
  for (const path of paths) {
    list.append(element("li", path, "host path"));
  }
  for (const path of receipt.retainedDirectories ?? []) {
    list.append(element("li", `已保留目錄：${path}`, "host path"));
  }
  const note = element("p", `安裝紀錄 ${receipt.transactionId}`, "item-note");
  content.replaceChildren(...(list.children.length ? [list, note] : [note]));
}

function renderHistory() {
  if (!receipts.length) {
    content.replaceChildren(element("p", "尚無安裝紀錄。", "plan-empty"));
    return;
  }
  const list = element("ul", undefined, "hosts");
  for (const item of receipts) {
    const row = element("li", undefined, "host receipt-row");
    const facts = element("div", undefined, "host-facts");
    facts.append(element("strong", RECEIPT_STATES[item.state]), element("small", item.transactionId, "path"));
    row.append(facts);
    if (item.state !== "restored") {
      const action = element("button", "預覽復原", "secondary");
      action.type = "button";
      action.addEventListener("click", () => void previewRestore(item.transactionId));
      row.append(action);
    }
    list.append(row);
  }
  content.replaceChildren(list);
}

function renderRestore() {
  const list = element("ul", undefined, "hosts");
  for (const item of restore?.targets ?? []) {
    const row = element("li", undefined, "host");
    const facts = element("div", undefined, "host-facts");
    facts.append(element("strong", RESTORE_ACTIONS[item.action]), element("small", item.path, "path"));
    row.append(facts);
    list.append(row);
  }
  content.replaceChildren(list);
}

function renderUsage() {
  const hostLabel = element("label", "來源", "host-facts");
  const host = element("select");
  host.append(new Option("Codex App Server", "codex"), new Option("Claude Code", "claude"));
  host.value = usageSource;
  host.addEventListener("change", () => {
    usageSource = host.value === "claude" ? "claude" : "codex";
    usageReport = undefined;
  });
  hostLabel.append(host);
  const fileLabel = element("label", "本機 JSONL 路徑", "host-facts");
  const path = element("input");
  path.type = "text";
  path.spellcheck = false;
  path.value = usagePath;
  path.addEventListener("input", () => {
    usagePath = path.value.trim();
    usageReport = undefined;
  });
  fileLabel.append(path);
  const form = element("div", undefined, "usage-form");
  form.append(hostLabel, fileLabel);
  content.replaceChildren(form);
  if (!usageReport) return;
  if (!usageReport.groups.length) {
    content.append(element("p", "這個檔案沒有可辨識的用量記錄。", "plan-empty"));
    return;
  }
  const labels: Record<UsageScope, string> = { main: "主對話", subagent: "子代理", unknown: "來源待確認" };
  const display = (value: number | null) => value === null ? "無資料" : value.toLocaleString("zh-TW");
  const list = element("ul", undefined, "hosts");
  for (const group of usageReport.groups) {
    const row = element("li", undefined, "host");
    const facts = element("div", undefined, "host-facts");
    facts.append(
      element("strong", labels[group.scope]),
      element("span", `輸入 ${display(group.counts.input)} ｜ 快取讀取 ${display(group.counts.cachedInput)} ｜ 快取寫入 ${display(group.counts.cacheCreation)} ｜ 輸出 ${display(group.counts.output)}`, "item-note"),
      element("span", `採樣 ${group.samples} 筆`, "item-note"),
    );
    row.append(facts);
    list.append(row);
  }
  content.append(list, element("p", usageReport.inputIncludesCache
    ? "此來源的輸入欄位已包含快取讀取。"
    : "此來源的輸入欄位與快取讀寫分開統計。", "item-note"));
  if (usageReport.ignoredInvalidRecords) {
    content.append(element("p", `略過 ${usageReport.ignoredInvalidRecords} 筆無法解析的記錄。`, "item-note"));
  }
}

function render(focus = false) {
  document.querySelectorAll(".steps li").forEach((node, index) => {
    if (index === ["detect", "choose", "preview", "result"].indexOf(step)) node.setAttribute("aria-current", "step");
    else node.removeAttribute("aria-current");
  });
  settings.hidden = step !== "detect";
  if (step === "detect") {
    title.textContent = "偵測工作環境";
    intro.textContent = "確認這台電腦上可設定的助理，再預覽要套用的變更。";
    renderHosts(snapshot?.hosts ?? initialHosts());
    const ready = !!snapshot?.hosts.some(host => host.features?.length);
    primary.textContent = ready ? "選擇功能" : "掃描環境";
    secondary.textContent = "重新掃描";
    secondary.hidden = !ready;
  } else if (step === "choose") {
    title.textContent = "選擇功能";
    intro.textContent = "已啟用的選項預先勾選。你可以調整要比較的設定。";
    renderChoices();
    primary.textContent = "預覽變更";
    secondary.textContent = "返回偵測";
    secondary.hidden = false;
  } else if (step === "preview") {
    title.textContent = "預覽變更";
    intro.textContent = "展開項目查看設定位置與前後差異，套用前會先備份。";
    renderPlan();
    primary.textContent = canApply() ? "安裝並套用" : "返回選擇";
    secondary.textContent = canApply() ? "返回調整" : "重新開始";
    secondary.hidden = false;
  } else if (step === "result") {
    title.textContent = "安裝結果";
    intro.textContent = {
      applied: "已寫入並驗證設定。請重開對應助理以載入變更。",
      restored: returningFromRestore ? "復原完成。" : "套用未完成。受影響的設定已復原。",
      needs_recovery: "有項目需要處理。請保留安裝紀錄並檢查這些路徑。",
      applying: "請重新開啟精靈並查閱安裝紀錄。",
    }[receipt?.state ?? "applying"];
    renderReceipt();
    primary.textContent = "完成";
    secondary.hidden = true;
  } else if (step === "history") {
    title.textContent = "安裝紀錄";
    intro.textContent = "檢視先前套用的設定和中斷的作業。";
    renderHistory();
    primary.textContent = "返回偵測";
    secondary.hidden = true;
  } else if (step === "restore") {
    title.textContent = "預覽復原";
    intro.textContent = "精靈會在確認後復原可安全還原的項目，並保留其他改動。";
    renderRestore();
    primary.textContent = "確認復原";
    secondary.textContent = "返回紀錄";
    secondary.hidden = false;
  } else {
    title.textContent = "本機用量";
    intro.textContent = "從指定記錄讀取用量摘要，結果只在本機顯示。";
    renderUsage();
    primary.textContent = "讀取用量";
    secondary.textContent = "返回偵測";
    secondary.hidden = false;
  }
  if (focus) title.focus();
}

function readRequest(): DetectionRequest {
  const value = (id: string) => byId<HTMLInputElement>(id).value.trim() || null;
  return { project: value("project"), projectSkills: byId<HTMLInputElement>("project-skills").checked, codexExecutable: value("codex-executable"), claudeExecutable: value("claude-executable"), codexPythonVenv: value("codex-python-venv"), claudePythonVenv: value("claude-python-venv") };
}

function saveDraft() {
  if (!isTauri()) return;
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({ request: readRequest(), choices: [...choices.values()] }));
  } catch {
    // The current setup session is usable even if its local storage is unavailable.
  }
}

function resumeDraft() {
  if (!isTauri()) return;
  try {
    const stored = localStorage.getItem(DRAFT_KEY);
    if (!stored) return;
    const saved = JSON.parse(stored) as { request?: Partial<DetectionRequest>; choices?: Choice[] };
    byId<HTMLInputElement>("project-skills").checked = saved.request?.projectSkills === true;
    for (const [key, field] of REQUEST_INPUTS) {
      const value = saved.request?.[key];
      if (typeof value === "string" && value.length <= 4096) byId<HTMLInputElement>(field).value = value;
    }
    for (const choice of Array.isArray(saved.choices) ? saved.choices : []) {
      if ((choice?.hostId === "codex" || choice?.hostId === "claude_code") &&
          (choice.featureId === "output_budget" || Object.hasOwn(MODULE_NAMES, choice.featureId)) && typeof choice.enabled === "boolean") {
        choices.set(choiceKey(choice.hostId, choice.featureId), choice);
      }
    }
    if (choices.size || Object.values(readRequest()).some(Boolean)) {
      message.textContent = "已恢復上次選擇。請重新掃描後再預覽。";
    }
  } catch {
    // Start from a fresh scan if the local draft cannot be read.
  }
}

function clearDraft() {
  if (!isTauri()) return;
  try { localStorage.removeItem(DRAFT_KEY); } catch { /* Keep the current session usable. */ }
}

async function withBusy(action: () => Promise<void>) {
  if (busy) return;
  busy = true;
  primary.disabled = true;
  secondary.disabled = true;
  history.disabled = true;
  usageButton.disabled = true;
  main.setAttribute("aria-busy", "true");
  try {
    await action();
  } catch (error) {
    message.textContent = typeof error === "string" ? error : "暫時無法完成，請重試。";
  } finally {
    busy = false;
    primary.disabled = false;
    secondary.disabled = false;
    history.disabled = false;
    usageButton.disabled = false;
    main.removeAttribute("aria-busy");
  }
}

const useFixture = () => import.meta.env.DEV && new URLSearchParams(location.search).has("fixture");

async function scan() {
  await withBusy(async () => {
    message.textContent = "正在偵測助理與設定。";
    if (isTauri()) {
      snapshot = await invoke<Snapshot>("detect_hosts", { request: readRequest() });
    } else if (import.meta.env.DEV && useFixture()) {
      const { default: hosts } = await import("../../../tests/fixtures/setup/host-probe.json");
      const testHosts = hosts as HostStatus[];
      const codex = testHosts.find(host => host.hostId === "codex");
      if (codex) codex.features = [{ id: "output_budget", state: "enabled", amount: 4096, source: null, managed: false, reason: null }];
      snapshot = { snapshotId: "fixture", hosts: testHosts };
    } else {
      message.textContent = "請從桌面應用程式開啟設定精靈。";
      return;
    }
    choices = new Map([...choices].filter(([, choice]) =>
      snapshot?.hosts.some(host => host.hostId === choice.hostId && host.features?.some(feature =>
        feature.id === choice.featureId && !feature.managed && feature.state !== "unknown"
      ))
    ));
    saveDraft();
    plan = undefined;
    message.textContent = useFixture() ? "測試資料。實際工作環境未經掃描。" : "環境掃描完成。";
    render();
  });
}

async function preview() {
  await withBusy(async () => {
    if (!snapshot) return;
    message.textContent = "正在產生唯讀預覽。";
    if (isTauri()) {
      plan = await invoke<Plan>("plan_changes", { snapshotId: snapshot.snapshotId, choices: [...choices.values()] });
    } else if (import.meta.env.DEV && useFixture()) {
      plan = { planId: "fixture", snapshotId: snapshot.snapshotId, changes: choices.get(choiceKey("codex", "output_budget"))?.enabled === false
        ? [{ hostId: "codex", featureId: "output_budget", path: "fixture/.codex/config.toml", key: "tool_output_token_limit", previous: 4096, next: null, newFile: false }]
        : [] };
    } else return;
    step = "preview";
    message.textContent = "";
    render(true);
  });
}

function canApply() {
  return isTauri() && (plan?.changes.length ?? 0) > 0;
}

async function apply() {
  await withBusy(async () => {
    if (!plan || !canApply()) return;
    message.textContent = "正在重新核對預覽。";
    const progress = new Channel<"checking" | "writing" | "verified">();
    progress.onmessage = (state) => {
      message.textContent = {
        checking: "正在重新核對預覽。",
        writing: "正在備份、寫入並檢查設定。",
        verified: "正在整理安裝結果。",
      }[state];
    };
    try {
      receipt = await invoke<Receipt>("apply_plan", { planId: plan.planId, progress });
      returningFromRestore = false;
      if (receipt.state === "applied") clearDraft();
      step = "result";
      message.textContent = "";
      render(true);
    } catch (error) {
      plan = undefined;
      snapshot = undefined;
      step = "detect";
      render(true);
      throw error;
    }
  });
}

async function openHistory() {
  await withBusy(async () => {
    receipts = await invoke<Receipt[]>("list_receipts");
    step = "history";
    message.textContent = "";
    render(true);
  });
}

async function previewRestore(transactionId: string) {
  await withBusy(async () => {
    restore = await invoke<RestorePlan>("plan_restore", { transactionId });
    step = "restore";
    message.textContent = "";
    render(true);
  });
}

async function applyRestore() {
  await withBusy(async () => {
    if (!restore) return;
    const progress = new Channel<"checking" | "writing" | "verified">();
    progress.onmessage = (state) => {
      message.textContent = {
        checking: "正在重新核對復原預覽。",
        writing: "正在還原可安全處理的設定。",
        verified: "正在整理復原結果。",
      }[state];
    };
    try {
      receipt = await invoke<Receipt>("apply_restore", { planId: restore.planId, progress });
      returningFromRestore = true;
      step = "result";
      message.textContent = "";
      render(true);
    } catch (error) {
      restore = undefined;
      receipts = await invoke<Receipt[]>("list_receipts");
      step = "history";
      render(true);
      throw error;
    }
  });
}

function resetSetup() {
  snapshot = undefined;
  choices.clear();
  plan = undefined;
  receipt = undefined;
  restore = undefined;
  clearDraft();
  for (const [, id] of REQUEST_INPUTS) byId<HTMLInputElement>(id).value = "";
  byId<HTMLInputElement>("project-skills").checked = false;
  step = "detect";
  message.textContent = "";
  render(true);
}

primary.addEventListener("click", async () => {
  if (busy) return;
  if (step === "choose") return preview();
  if (step === "history") return resetSetup();
  if (step === "restore") return applyRestore();
  if (step === "usage") {
    return withBusy(async () => {
      if (!usagePath) { message.textContent = "請先輸入本機 JSONL 的路徑。"; return; }
      const source = usageSource;
      const path = usagePath;
      const report = await invoke<UsageReport>("summarize_usage", { source, path });
      if (source !== usageSource || path !== usagePath) return;
      usageReport = report;
      message.textContent = "";
      render();
    });
  }
  if (step === "result") return resetSetup();
  if (step === "preview" && canApply()) return apply();
  if (step === "preview" || snapshot?.hosts.some(host => host.features?.length)) {
    step = "choose";
    message.textContent = "";
    render(true);
    return;
  }
  await scan();
});
secondary.addEventListener("click", async () => {
  if (busy) return;
  if (step === "detect") return scan();
  if (step === "restore") return openHistory();
  if (step === "usage") return resetSetup();
  if (step === "preview") {
    if (!canApply()) return resetSetup();
    step = "choose";
    message.textContent = "";
    render(true);
    return;
  }
  step = "detect";
  message.textContent = "";
  render(true);
});
for (const id of ["project", "project-skills", "codex-executable", "claude-executable"]) {
  byId<HTMLInputElement>(id).addEventListener("input", () => {
    const hadSelection = Boolean(snapshot || choices.size);
    snapshot = undefined;
    plan = undefined;
    choices.clear();
    saveDraft();
    if (hadSelection) {
      message.textContent = "掃描範圍已有變更。請重新掃描。";
      render();
    }
  });
}
if (isTauri()) {
  history.hidden = false;
  usageButton.hidden = false;
  usageButton.addEventListener("click", () => {
    step = "usage";
    message.textContent = "";
    render(true);
  });
  history.addEventListener("click", () => void openHistory());
  void invoke<Receipt[]>("list_receipts").then(items => {
    if (step === "detect" && items.some(item => ["applying", "needs_recovery"].includes(item.state))) {
      message.textContent = "發現未完成的作業，可在「安裝紀錄」預覽復原。";
    }
  }).catch(() => {});
}
resumeDraft();
render();
