use std::path::{Path, PathBuf};

use pack_core::{
    FeatureChoice, FeatureId, FeatureStatus, HostId, HostState, HostStatus, SetupSnapshot,
};

use crate::{
    environment::{Environment, probe_version},
    modules,
    settings::{BudgetRead, NativeLimit, experimental_status, read_budget},
    venv,
};

#[derive(Debug, Default, serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DetectionRequest {
    pub project: Option<PathBuf>,
    #[serde(default)]
    pub project_skills: bool,
    pub codex_executable: Option<PathBuf>,
    pub claude_executable: Option<PathBuf>,
    pub codex_python_venv: Option<PathBuf>,
    pub claude_python_venv: Option<PathBuf>,
}

impl DetectionRequest {
    fn preferred_python(&self, host: HostId) -> Option<&Path> {
        match host {
            HostId::Codex => self.codex_python_venv.as_deref(),
            HostId::ClaudeCode => self.claude_python_venv.as_deref(),
        }
    }
}

struct HostProbe {
    status: HostStatus,
    budgets: Vec<(NativeLimit, BudgetRead)>,
}

pub struct Inventory {
    pub snapshot: SetupSnapshot,
    env: Environment,
    request: DetectionRequest,
    budgets: Vec<(HostId, NativeLimit, BudgetRead)>,
    modules: Vec<(HostId, modules::ModuleRead)>,
}

impl Inventory {
    pub fn detect(request: DetectionRequest) -> Result<Self, &'static str> {
        Self::detect_with_runtime(request, None)
    }

    pub fn detect_with_runtime(
        request: DetectionRequest,
        runtime: Option<PathBuf>,
    ) -> Result<Self, &'static str> {
        let mut env = Environment::from_current_user().ok_or("找不到目前使用者的家目錄。")?;
        env.pack_runtime = runtime;
        if request.project_skills && request.project.is_none() {
            return Err("部署至專案前，請先指定專案目錄。");
        }
        if request
            .project
            .as_deref()
            .is_some_and(|path| !path.is_absolute() || !path.is_dir())
        {
            return Err("請指定存在的專案目錄。");
        }
        Ok(Self::from_environment(env, request))
    }

    #[cfg(all(debug_assertions, feature = "desktop-fixture"))]
    pub fn detect_desktop_fixture(
        root: &Path,
        request: DetectionRequest,
        runtime: Option<PathBuf>,
    ) -> Result<Self, &'static str> {
        if request.project_skills && request.project.is_none() {
            return Err("部署至專案前，請先指定專案目錄。");
        }
        if let Some(project) = request.project.as_deref() {
            if !project
                .canonicalize()
                .is_ok_and(|path| path.starts_with(root))
            {
                return Err("測試專案須位於測試目錄內。");
            }
        }
        let mut env = Environment::desktop_fixture(root);
        env.pack_runtime = runtime;
        Ok(Self::from_environment(env, request))
    }

    fn from_environment(env: Environment, request: DetectionRequest) -> Self {
        Self::from_probe(env, request, probe_version)
    }

    fn from_probe(
        env: Environment,
        request: DetectionRequest,
        get_version: impl Fn(HostId, &Path, &Path) -> Option<String>,
    ) -> Self {
        let probes = HostId::ALL.map(|host| inspect(&env, &request, host, &get_version));
        let mut budgets = Vec::new();
        let mut modules = Vec::new();
        let hosts = probes
            .into_iter()
            .map(|mut probe| {
                if probe.status.state == HostState::Detected {
                    probe
                        .status
                        .features
                        .push(experimental_status(&env, probe.status.host_id));
                    let python =
                        venv::discover(&env, probe.status.host_id, request.project.as_deref());
                    probe.status.python_candidates = python
                        .iter()
                        .map(|candidate| candidate.binding.clone())
                        .collect();
                    budgets.extend(
                        probe
                            .budgets
                            .into_iter()
                            .map(|(limit, budget)| (probe.status.host_id, limit, budget)),
                    );
                    for module in modules::MODULES {
                        let observed = modules::inspect(
                            &env,
                            probe.status.host_id,
                            module,
                            request.project.as_deref(),
                            request.project_skills,
                            &python,
                            request.preferred_python(probe.status.host_id),
                        );
                        probe.status.features.push(observed.status.clone());
                        modules.push((probe.status.host_id, observed));
                    }
                }
                probe.status
            })
            .collect();
        let snapshot = SetupSnapshot {
            snapshot_id: uuid::Uuid::new_v4().to_string(),
            hosts,
        };
        Self {
            snapshot,
            env,
            request,
            budgets,
            modules,
        }
    }

    pub(crate) fn budget(&self, host: HostId, limit: NativeLimit) -> Option<&BudgetRead> {
        self.budgets
            .iter()
            .find(|entry| entry.0 == host && entry.1 == limit)
            .map(|entry| &entry.2)
    }

    pub(crate) fn recheck_budget(&self, host: HostId, limit: NativeLimit) -> BudgetRead {
        read_budget(&self.env, host, limit, self.request.project.as_deref())
    }

    pub fn approved_project_targets(&self) -> Vec<PathBuf> {
        if !self.request.project_skills {
            return vec![];
        }
        self.request
            .project
            .as_deref()
            .map_or_else(Vec::new, modules::project_targets)
    }

    pub(crate) fn module_upgrades(&self) -> impl Iterator<Item = FeatureChoice> + '_ {
        self.modules
            .iter()
            .filter(|(_, module)| module.needs_update())
            .map(|(host, module)| FeatureChoice {
                host_id: *host,
                feature_id: module.status.id,
                enabled: true,
            })
    }

    pub(crate) fn module(
        &self,
        host: HostId,
        feature: FeatureId,
    ) -> Option<(&modules::ModuleRead, modules::ModuleRead, &modules::Module)> {
        let (_, baseline) = self
            .modules
            .iter()
            .find(|(key, module)| *key == host && module.status.id == feature)?;
        let manifest = modules::MODULES
            .iter()
            .find(|manifest| manifest.feature == feature)?;
        Some((
            baseline,
            modules::inspect(
                &self.env,
                host,
                manifest,
                self.request.project.as_deref(),
                self.request.project_skills,
                &venv::discover(&self.env, host, self.request.project.as_deref()),
                self.request.preferred_python(host),
            ),
            manifest,
        ))
    }
}

fn inspect(
    env: &Environment,
    request: &DetectionRequest,
    host: HostId,
    get_version: &impl Fn(HostId, &Path, &Path) -> Option<String>,
) -> HostProbe {
    let choice = match host {
        HostId::Codex => request.codex_executable.as_deref(),
        HostId::ClaudeCode => request.claude_executable.as_deref(),
    };
    let candidates = env.candidates(host, choice);
    let selected = match candidates.as_slice() {
        [path] => Some(path.as_path()),
        _ => None,
    };
    let version = selected
        .filter(|path| env.can_probe_version(path))
        .and_then(|path| get_version(host, path, &env.home));
    let (state, reason) = match (candidates.as_slice(), choice, &version) {
        ([], Some(_), _) => (HostState::Unknown, Some("找不到指定的執行檔。")),
        ([], None, _) => (HostState::Missing, Some("安裝官方工具後可再掃描。")),
        ([_, _, ..], None, _) => (
            HostState::Unknown,
            Some("找到多個安裝位置，請指定要設定的執行檔。"),
        ),
        (_, _, Some(_)) => (HostState::Detected, None),
        _ => (
            HostState::Unknown,
            Some("已找到執行檔，尚未能安全確認版本。"),
        ),
    };
    let status_without_budget = || HostStatus {
        host_id: host,
        state,
        version: version.clone(),
        executable: selected.map(Path::to_path_buf),
        candidates: candidates.clone(),
        python_candidates: vec![],
        features: vec![],
        reason: reason.map(str::to_owned),
    };

    if state != HostState::Detected {
        return HostProbe {
            status: status_without_budget(),
            budgets: vec![],
        };
    }
    let budgets: Vec<_> = [NativeLimit::Output, NativeLimit::Compaction]
        .into_iter()
        .map(|limit| {
            let mut budget = read_budget(env, host, limit, request.project.as_deref());
            if limit == NativeLimit::Compaction
                && !version
                    .as_deref()
                    .is_some_and(|version| verified_compaction(host, version))
            {
                budget.managed = true;
                budget.reason = Some("此版本的原生壓縮設定尚未驗證。".into());
            }
            (limit, budget)
        })
        .collect();
    let features = budgets
        .iter()
        .map(|(limit, budget)| FeatureStatus {
            id: limit.feature(),
            state: budget.state,
            amount: budget.amount,
            source: budget.source.clone(),
            managed: budget.managed,
            reason: budget.reason.clone(),
            python_binding: None,
        })
        .collect();
    HostProbe {
        status: HostStatus {
            features,
            ..status_without_budget()
        },
        budgets,
    }
}

fn verified_compaction(host: HostId, version: &str) -> bool {
    let parts: Vec<_> = version
        .split('.')
        .filter_map(|part| part.parse::<u64>().ok())
        .collect();
    let baseline: &[u64] = match host {
        HostId::Codex => &[0, 147, 0],
        HostId::ClaudeCode => &[2, 1, 252],
    };
    parts.len() == 3 && parts[0] == baseline[0] && parts.as_slice() >= baseline
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{plan_changes, prepare_changes};
    use pack_core::transaction::{TransactionState, TransactionStore};
    use pack_core::{FeatureChoice, FeatureState};
    use std::fs;
    use tempfile::TempDir;

    fn fake_environment(root: &Path, have_claude: bool) -> Environment {
        let bin = root.join("bin");
        fs::create_dir(&bin).unwrap();
        let name = |host: &str| {
            if cfg!(windows) {
                format!("{host}.exe")
            } else {
                host.to_owned()
            }
        };
        fs::write(bin.join(name("codex")), b"test command").unwrap();
        if have_claude {
            fs::write(bin.join(name("claude")), b"test command").unwrap();
        }
        let codex_home = root.join("custom codex");
        let claude_home = root.join("custom claude");
        fs::create_dir(&codex_home).unwrap();
        fs::create_dir(&claude_home).unwrap();
        Environment {
            home: root.into(),
            codex_home,
            claude_home,
            trusted_cli_dirs: vec![bin.clone()],
            path_dirs: vec![bin],
            managed_claude: vec![root.join("managed-settings.json")],
            claude_budget_env: None,
            claude_compact_env: None,
            pack_runtime: None,
        }
    }

    fn inspect_fixture(env: Environment) -> Inventory {
        Inventory::from_probe(env, DetectionRequest::default(), |host, _, _| {
            Some(
                match host {
                    HostId::Codex => "0.147.0",
                    HostId::ClaudeCode => "2.1.252",
                }
                .into(),
            )
        })
    }

    fn choice(host_id: HostId, enabled: bool) -> FeatureChoice {
        FeatureChoice {
            host_id,
            feature_id: FeatureId::OutputBudget,
            enabled,
        }
    }

    #[test]
    fn reports_existing_enabled_and_missing_host_without_reading_arbitrary_commands() {
        let temp = TempDir::new().unwrap();
        let env = fake_environment(temp.path(), false);
        let config = env.codex_home.join("config.toml");
        let input =
            "tool_output_token_limit = 4096\n[mcp_servers.existing]\ncommand = 'do not run this'\n";
        fs::write(&config, input).unwrap();
        let inventory = inspect_fixture(env);
        let hosts = &inventory.snapshot.hosts;
        assert_eq!(hosts[0].features[0].state, FeatureState::Enabled);
        assert_eq!(hosts[0].features[0].amount, Some(4096));
        assert_eq!(hosts[1].state, HostState::Missing);
        assert_eq!(fs::read_to_string(config).unwrap(), input);
    }

    #[test]
    fn preview_is_read_only_and_contains_only_selected_safe_values() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let config = env.claude_home.join("settings.json");
        let input = r#"{"env":{"EXISTING_SECRET":"do-not-include"},"hooks":{"PreToolUse":[]}}"#;
        fs::write(&config, input).unwrap();
        let inventory = inspect_fixture(env);
        let preview = plan_changes(
            &inventory,
            &inventory.snapshot.snapshot_id,
            &[choice(HostId::ClaudeCode, true)],
        )
        .unwrap();
        assert_eq!(preview.changes.len(), 1);
        assert_eq!(preview.changes[0].previous, None);
        assert_eq!(preview.changes[0].next, Some(6000));
        assert!(
            !serde_json::to_string(&preview)
                .unwrap()
                .contains("do-not-include")
        );
        assert_eq!(fs::read_to_string(&config).unwrap(), input);
        fs::write(&config, "{}").unwrap();
        assert!(
            plan_changes(
                &inventory,
                &inventory.snapshot.snapshot_id,
                &[choice(HostId::ClaudeCode, true)]
            )
            .is_err()
        );
        assert!(plan_changes(&inventory, "previous-scan", &[]).is_err());
    }

    #[test]
    fn managed_settings_are_visible_and_leaving_them_enabled_is_a_noop() {
        let temp = TempDir::new().unwrap();
        let env = fake_environment(temp.path(), true);
        fs::write(
            &env.managed_claude[0],
            r#"{"env":{"MAX_MCP_OUTPUT_TOKENS":"1000"}}"#,
        )
        .unwrap();
        let inventory = inspect_fixture(env);
        let feature = &inventory.snapshot.hosts[1].features[0];
        assert!(feature.managed);
        assert_eq!(feature.amount, Some(1000));
        assert!(
            plan_changes(
                &inventory,
                &inventory.snapshot.snapshot_id,
                &[choice(HostId::ClaudeCode, false)]
            )
            .is_err()
        );
        assert!(
            plan_changes(
                &inventory,
                &inventory.snapshot.snapshot_id,
                &[choice(HostId::ClaudeCode, true)]
            )
            .unwrap()
            .changes
            .is_empty()
        );
    }

    #[test]
    fn invalid_settings_are_unresolved_and_cannot_produce_a_write_plan() {
        let temp = TempDir::new().unwrap();
        let env = fake_environment(temp.path(), true);
        fs::write(env.claude_home.join("settings.json"), "{").unwrap();
        let inventory = inspect_fixture(env);
        assert_eq!(
            inventory.snapshot.hosts[1].features[0].state,
            FeatureState::Unknown
        );
        assert!(
            plan_changes(
                &inventory,
                &inventory.snapshot.snapshot_id,
                &[choice(HostId::ClaudeCode, true)]
            )
            .is_err()
        );
    }

    #[test]
    fn approved_two_host_plan_writes_only_budget_values_in_fixture() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let codex_file = env.codex_home.join("config.toml");
        let claude_file = env.claude_home.join("settings.json");
        fs::write(
            &codex_file,
            "# keep this\n[mcp_servers.original]\ncommand = 'original'\n",
        )
        .unwrap();
        fs::write(
            &claude_file,
            r#"{"env":{"USER_VALUE":"keep"},"hooks":{"PreToolUse":[]}}"#,
        )
        .unwrap();
        let inventory = inspect_fixture(env.clone());
        let selection = [
            choice(HostId::Codex, true),
            choice(HostId::ClaudeCode, true),
        ];
        let prepared =
            prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &selection).unwrap();
        assert_eq!(prepared.preview.changes.len(), 2);
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store.apply(&prepared.files).unwrap();
        assert_eq!(receipt.state, TransactionState::Applied);

        let codex = fs::read_to_string(&codex_file).unwrap();
        assert!(codex.contains("tool_output_token_limit = 2048"));
        assert!(codex.contains("# keep this\n[mcp_servers.original]\ncommand = 'original'"));
        let claude: serde_json::Value =
            serde_json::from_slice(&fs::read(&claude_file).unwrap()).unwrap();
        assert_eq!(claude["env"]["MAX_MCP_OUTPUT_TOKENS"], "6000");
        assert_eq!(claude["env"]["USER_VALUE"], "keep");
        assert_eq!(claude["hooks"]["PreToolUse"], serde_json::json!([]));

        let updated = inspect_fixture(env);
        let repeated =
            prepare_changes(&updated, &updated.snapshot.snapshot_id, &selection).unwrap();
        assert!(repeated.files.is_empty());
    }

    #[test]
    fn skill_install_and_removal_leave_unowned_paths_alone() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let external = env.claude_home.join("skills/tsp-web-evidence/SKILL.md");
        fs::create_dir_all(external.parent().unwrap()).unwrap();
        fs::write(&external, "external edits").unwrap();
        let inventory = inspect_fixture(env.clone());
        let feature = FeatureChoice {
            host_id: HostId::Codex,
            feature_id: FeatureId::ProjectIntake,
            enabled: true,
        };
        let blocked = FeatureChoice {
            host_id: HostId::ClaudeCode,
            feature_id: FeatureId::WebEvidence,
            enabled: true,
        };
        let missing = FeatureChoice {
            host_id: HostId::Codex,
            feature_id: FeatureId::DocumaEvidence,
            enabled: true,
        };
        assert!(prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[blocked]).is_err());
        assert!(prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[missing]).is_err());
        let plan =
            prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[feature]).unwrap();
        let installed = root.join(".agents/skills/tsp-project-intake/SKILL.md");
        assert_eq!(plan.files[0].path, installed);
        assert!(!installed.exists());
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store.apply(&plan.files).unwrap();
        assert_eq!(receipt.state, TransactionState::Applied);
        let updated = inspect_fixture(env.clone());
        assert!(
            prepare_changes(&updated, &updated.snapshot.snapshot_id, &[feature])
                .unwrap()
                .files
                .is_empty()
        );
        let disabled = FeatureChoice {
            enabled: false,
            ..feature
        };
        let remove = prepare_changes(&updated, &updated.snapshot.snapshot_id, &[disabled]).unwrap();
        let removed = store.apply(&remove.files).unwrap();
        assert_eq!(removed.state, TransactionState::Applied);
        assert!(!installed.exists());
        let allowed = modules::restorable_targets(&env);
        let restore = store
            .plan_restore(removed.transaction_id, &allowed)
            .unwrap();
        assert_eq!(
            store.apply_restore(&restore, &allowed).unwrap().state,
            TransactionState::Restored
        );
        assert!(installed.is_file());
        assert_eq!(fs::read_to_string(external).unwrap(), "external edits");
    }

    #[test]
    fn web_fetch_and_devnote_writer_preview_then_restore_without_editing_host_defaults() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let mut env = fake_environment(&root, true);
        let runtime = root.join("tsp");
        fs::write(&runtime, "runtime fixture").unwrap();
        env.pack_runtime = Some(runtime.clone());
        let inventory = inspect_fixture(env.clone());
        let choices: Vec<_> = HostId::ALL
            .into_iter()
            .flat_map(|host_id| {
                [FeatureId::WebFetch, FeatureId::DevnoteFormat]
                    .into_iter()
                    .map(move |feature_id| FeatureChoice {
                        host_id,
                        feature_id,
                        enabled: true,
                    })
            })
            .collect();
        let plan = prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &choices).unwrap();
        let agent = env.codex_home.join("agents/web_fetch.toml");
        assert_eq!(plan.files.len(), 4);
        assert!(
            plan.preview
                .changes
                .iter()
                .any(|change| change.path == agent && change.key == "web_fetch.toml")
        );
        assert!(!agent.exists());
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store.apply(&plan.files).unwrap();
        assert_eq!(receipt.state, TransactionState::Applied);
        let config: toml_edit::DocumentMut = fs::read_to_string(&agent).unwrap().parse().unwrap();
        assert_eq!(config["name"].as_str(), Some("web_fetch"));
        assert_eq!(config["model"].as_str(), Some("gpt-6.1-terra"));
        assert_eq!(config["model_reasoning_effort"].as_str(), Some("medium"));
        assert!(!env.codex_home.join("config.toml").exists());
        assert!(!env.claude_home.join("settings.json").exists());
        for file in plan.files.iter().filter(|file| file.path != agent) {
            let text = fs::read_to_string(&file.path).unwrap();
            assert!(text.contains("Installed Pack runtime"));
            assert!(text.contains(&serde_json::to_string(&runtime).unwrap()));
        }
        let targets = modules::restorable_targets(&env);
        let restore = store
            .plan_restore(receipt.transaction_id, &targets)
            .unwrap();
        assert_eq!(
            store.apply_restore(&restore, &targets).unwrap().state,
            TransactionState::Restored
        );
        assert!(plan.files.iter().all(|file| !file.path.exists()));
    }

    #[test]
    fn claude_web_fetch_updates_only_the_unmodified_previous_pack_skill() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let mut env = fake_environment(&root, true);
        let runtime = root.join("tsp");
        fs::write(&runtime, b"runtime fixture").unwrap();
        env.pack_runtime = Some(runtime.clone());
        let target = env.claude_home.join("skills/tsp-web-fetch/SKILL.md");
        fs::create_dir_all(target.parent().unwrap()).unwrap();
        let original = include_str!("../../../resources/modules/web-fetch/SKILL.md")
            .replace("Sonnet 5", "Sonnet 4.5")
            + &format!(
                "\nInstalled Pack runtime (JSON-escaped literal path): `{}`\n",
                serde_json::to_string(&runtime).unwrap()
            );
        fs::write(&target, &original).unwrap();

        let selection = FeatureChoice {
            host_id: HostId::ClaudeCode,
            feature_id: FeatureId::WebFetch,
            enabled: true,
        };
        let inventory = inspect_fixture(env.clone());
        let disabling = prepare_changes(
            &inventory,
            &inventory.snapshot.snapshot_id,
            &[FeatureChoice {
                enabled: false,
                ..selection
            }],
        )
        .unwrap();
        assert_eq!(disabling.files.len(), 1);
        assert!(disabling.files[0].replacement.is_none());
        let plan = prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[]).unwrap();
        assert_eq!(plan.files.len(), 1);
        assert_eq!(plan.files[0].path, target);
        assert!(plan.files[0].expected.is_some());
        assert_eq!(plan.preview.changes[0].previous, Some(1));
        assert_eq!(plan.preview.changes[0].next, Some(1));
        assert_eq!(fs::read_to_string(&target).unwrap(), original);

        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store.apply(&plan.files).unwrap();
        assert_eq!(receipt.state, TransactionState::Applied);
        assert!(
            fs::read_to_string(&target)
                .unwrap()
                .contains("pinned to Sonnet 5,")
        );
        let updated = inspect_fixture(env.clone());
        assert!(
            prepare_changes(&updated, &updated.snapshot.snapshot_id, &[selection])
                .unwrap()
                .files
                .is_empty()
        );
        let allowed = modules::restorable_targets(&env);
        let rollback = store
            .plan_restore(receipt.transaction_id, &allowed)
            .unwrap();
        assert_eq!(
            store.apply_restore(&rollback, &allowed).unwrap().state,
            TransactionState::Restored
        );
        assert_eq!(fs::read_to_string(&target).unwrap(), original);

        fs::write(&target, format!("{original}\nLocal instructions\n")).unwrap();
        let edited = inspect_fixture(env);
        assert!(prepare_changes(&edited, &edited.snapshot.snapshot_id, &[selection]).is_err());
        assert!(
            fs::read_to_string(&target)
                .unwrap()
                .ends_with("Local instructions\n")
        );
    }

    #[test]
    fn explicit_project_scope_places_skills_without_touching_personal_scope() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let project = root.join("project");
        fs::create_dir(&project).unwrap();
        let request = DetectionRequest {
            project: Some(project.clone()),
            project_skills: true,
            ..DetectionRequest::default()
        };
        let inventory = Inventory::from_probe(env, request, |_, _, _| Some("0.147.0".into()));
        let selection = FeatureChoice {
            host_id: HostId::Codex,
            feature_id: FeatureId::ProjectIntake,
            enabled: true,
        };
        let plan =
            prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[selection]).unwrap();
        let module = project.join(".agents/skills/tsp-project-intake/SKILL.md");
        assert_eq!(plan.files[0].path, module);
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store.apply(&plan.files).unwrap();
        assert!(module.is_file());
        assert!(!root.join(".agents").exists());
        let allowed = inventory.approved_project_targets();
        let undo = store
            .plan_restore(receipt.transaction_id, &allowed)
            .unwrap();
        assert_eq!(
            store.apply_restore(&undo, &allowed).unwrap().state,
            TransactionState::Restored
        );
        assert!(!module.exists());
        assert!(project.is_dir());
    }

    #[test]
    fn active_documa_plugin_and_native_devnote_are_not_deployed_twice() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let config = env.codex_home.join("config.toml");
        fs::write(
            &config,
            "[plugins.\"codex-documa@fixture-catalogue\"]\nenabled = true\n",
        )
        .unwrap();
        let evidence = env
            .codex_home
            .join("plugins/cache/fixture-catalogue/codex-documa/1/skills/documa-evidence/SKILL.md");
        let devnote = env.codex_home.join("skills/devnote/SKILL.md");
        for path in [&evidence, &devnote] {
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, "existing native integration").unwrap();
        }
        let inventory = inspect_fixture(env);
        let existing = &inventory.snapshot.hosts[0].features;
        for (id, path) in [
            (FeatureId::DocumaEvidence, evidence),
            (FeatureId::DevnoteHandoff, devnote),
        ] {
            let feature = existing.iter().find(|entry| entry.id == id).unwrap();
            assert_eq!(feature.state, FeatureState::Enabled);
            assert_eq!(feature.source.as_ref(), Some(&path));
            assert!(feature.managed);
            let keep = FeatureChoice {
                host_id: HostId::Codex,
                feature_id: id,
                enabled: true,
            };
            assert!(
                prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[keep])
                    .unwrap()
                    .files
                    .is_empty()
            );
        }
    }

    fn fixture_documa_venv(root: &Path) -> PathBuf {
        let (bin, site) = if cfg!(windows) {
            ("Scripts/python.exe", "Lib/site-packages/documa/cli.py")
        } else {
            ("bin/python", "lib/python3.12/site-packages/documa/cli.py")
        };
        let interpreter = root.join(bin);
        let entry = root.join(site);
        for path in [&interpreter, &entry] {
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, "fixture only").unwrap();
        }
        fs::write(root.join("pyvenv.cfg"), "home = original-python\n").unwrap();
        interpreter
    }

    #[test]
    fn host_python_venv_is_bound_in_the_preview_and_installed_skill() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let selected = env.claude_home.join(".venv");
        let interpreter = fixture_documa_venv(&selected);
        fixture_documa_venv(&env.codex_home.join(".venv"));
        let inventory = inspect_fixture(env);
        let selection = FeatureChoice {
            host_id: HostId::ClaudeCode,
            feature_id: FeatureId::DocumaEvidence,
            enabled: true,
        };
        let plan =
            prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[selection]).unwrap();
        let binding = plan.preview.changes[0].python_binding.as_ref().unwrap();
        assert_eq!(binding.root, selected);
        assert_eq!(binding.interpreter, interpreter);
        assert!(!plan.files[0].path.exists());
        let store = TransactionStore::new(root.join("transactions"));
        assert_eq!(
            store.apply(&plan.files).unwrap().state,
            TransactionState::Applied
        );
        let payload = fs::read_to_string(&plan.files[0].path).unwrap();
        assert!(payload.contains(&serde_json::to_string(&interpreter).unwrap()));
        assert!(payload.contains("-m documa.cli"));
        assert!(interpreter.is_file());
    }

    #[test]
    fn ambiguous_venvs_require_a_host_specific_choice_and_recheck_the_marker() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let selected = env.claude_home.join(".venv");
        fixture_documa_venv(&selected);
        fixture_documa_venv(&env.claude_home.join("venv"));
        let selection = FeatureChoice {
            host_id: HostId::ClaudeCode,
            feature_id: FeatureId::DocumaEvidence,
            enabled: true,
        };
        let ambiguous = inspect_fixture(env.clone());
        assert!(
            prepare_changes(&ambiguous, &ambiguous.snapshot.snapshot_id, &[selection]).is_err()
        );
        let request = DetectionRequest {
            claude_python_venv: Some(selected.clone()),
            ..Default::default()
        };
        let inventory =
            Inventory::from_probe(env.clone(), request, |_, _, _| Some("2.1.252".into()));
        let plan =
            prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[selection]).unwrap();
        assert_eq!(
            plan.preview.changes[0]
                .python_binding
                .as_ref()
                .unwrap()
                .root,
            selected
        );
        let store = TransactionStore::new(root.join("transactions"));
        assert_eq!(
            store.apply(&plan.files).unwrap().state,
            TransactionState::Applied
        );
        let reopened = inspect_fixture(env);
        let feature = reopened.snapshot.hosts[1]
            .features
            .iter()
            .find(|feature| feature.id == FeatureId::DocumaEvidence)
            .unwrap();
        assert_eq!(feature.state, FeatureState::Enabled);
        assert_eq!(feature.python_binding.as_ref().unwrap().root, selected);
        assert!(
            prepare_changes(&reopened, &reopened.snapshot.snapshot_id, &[selection])
                .unwrap()
                .files
                .is_empty()
        );
        fs::write(
            selected.join("pyvenv.cfg"),
            "home = changed-after-preview\n",
        )
        .unwrap();
        assert!(prepare_changes(&reopened, &reopened.snapshot.snapshot_id, &[selection]).is_err());
    }

    #[test]
    fn configured_documa_interpreter_takes_priority_and_devnote_stays_host_scoped() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let env = fake_environment(&root, true);
        let registered = root.join("existing-documa-module");
        let registered_python = fixture_documa_venv(&registered);
        let claude_python = fixture_documa_venv(&env.claude_home.join(".venv"));
        let codex_python = fixture_documa_venv(&env.codex_home.join(".venv"));
        fs::write(
            env.claude_home.join(".mcp.json"),
            serde_json::json!({
                "mcpServers": { "documa": { "command": &registered_python } }
            })
            .to_string(),
        )
        .unwrap();
        let project = root.join("project");
        fs::create_dir(&project).unwrap();
        fs::write(project.join("DEVNOTE.md"), "# Snapshot").unwrap();
        let request = DetectionRequest {
            project: Some(project),
            ..DetectionRequest::default()
        };
        let inventory = Inventory::from_probe(env, request, |_, _, _| Some("2.1.252".into()));
        for (host_id, feature_id, interpreter) in [
            (
                HostId::ClaudeCode,
                FeatureId::DocumaEvidence,
                registered_python,
            ),
            (HostId::ClaudeCode, FeatureId::DevnoteHandoff, claude_python),
            (HostId::Codex, FeatureId::DevnoteHandoff, codex_python),
        ] {
            let selection = FeatureChoice {
                host_id,
                feature_id,
                enabled: true,
            };
            let plan =
                prepare_changes(&inventory, &inventory.snapshot.snapshot_id, &[selection]).unwrap();
            assert_eq!(
                plan.preview.changes[0]
                    .python_binding
                    .as_ref()
                    .unwrap()
                    .interpreter,
                interpreter
            );
        }
    }
}
