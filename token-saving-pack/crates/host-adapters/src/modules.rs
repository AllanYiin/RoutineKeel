use std::{
    fs::File,
    io::{self, Read},
    path::{Path, PathBuf},
};

use pack_core::{
    FeatureId, FeatureState, FeatureStatus, HostId,
    transaction::{Fingerprint, directories_to_create, fingerprint},
};

use crate::{
    environment::Environment,
    venv::{self, BindingChoice, Candidate, Consumer},
};

pub(crate) struct Module {
    pub feature: FeatureId,
    name: &'static str,
    pub content: &'static [u8],
    dependency: Dependency,
}

enum Dependency {
    BuiltIn,
    Documa,
    Devnote,
}

macro_rules! module {
    ($id:ident, $slug:literal, $dependency:ident) => {
        Module {
            feature: FeatureId::$id,
            name: concat!("tsp-", $slug),
            content: include_bytes!(concat!("../../../resources/modules/", $slug, "/SKILL.md")),
            dependency: Dependency::$dependency,
        }
    };
}

pub(crate) const MODULES: &[Module] = &[
    module!(ProjectIntake, "project-intake", BuiltIn),
    module!(LocalEvidence, "local-evidence", BuiltIn),
    module!(WebEvidence, "web-evidence", BuiltIn),
    module!(WebFetch, "web-fetch", BuiltIn),
    module!(ConversationHandoff, "conversation-handoff", BuiltIn),
    module!(DocumaEvidence, "documa-evidence", Documa),
    module!(DocumaCodegraph, "documa-codegraph", Documa),
    module!(DocumaSkillLoader, "documa-skill-loader", Documa),
    module!(DevnoteHandoff, "devnote-handoff", Devnote),
    module!(DevnoteFormat, "devnote-format", BuiltIn),
];

#[derive(Eq, PartialEq)]
pub(crate) struct ModuleRead {
    pub status: FeatureStatus,
    pub target: PathBuf,
    pub fingerprint: Option<Fingerprint>,
    pub payload: Vec<u8>,
    python: BindingChoice,
}

impl ModuleRead {
    pub(crate) fn needs_update(&self) -> bool {
        self.status.state == FeatureState::Enabled
            && !self.status.managed
            && self
                .fingerprint
                .is_some_and(|old| old != fingerprint(&self.payload))
    }
}

impl Module {
    fn relative_path(&self) -> PathBuf {
        Path::new(self.name).join("SKILL.md")
    }

    fn codex_agent(&self, host: HostId) -> bool {
        self.feature == FeatureId::WebFetch && host == HostId::Codex
    }

    fn user_target(&self, env: &Environment, host: HostId) -> PathBuf {
        if self.codex_agent(host) {
            return env.codex_home.join("agents/web_fetch.toml");
        }
        let skills = match host {
            HostId::Codex => env.home.join(".agents/skills"),
            HostId::ClaudeCode => env.claude_home.join("skills"),
        };
        skills.join(self.relative_path())
    }

    fn project_target(&self, root: &Path, host: HostId) -> PathBuf {
        if self.codex_agent(host) {
            return root.join(".codex/agents/web_fetch.toml");
        }
        root.join(match host {
            HostId::Codex => ".agents/skills",
            HostId::ClaudeCode => ".claude/skills",
        })
        .join(self.relative_path())
    }

    fn unmet(&self, env: &Environment, project: Option<&Path>) -> Option<&'static str> {
        match self.dependency {
            Dependency::BuiltIn => None,
            Dependency::Documa => {
                let name = if cfg!(windows) {
                    "documa.exe"
                } else {
                    "documa"
                };
                if env
                    .path_dirs
                    .iter()
                    .take(128)
                    .any(|dir| dir.join(name).is_file())
                {
                    None
                } else {
                    Some("目前工作環境找不到本機 Documa CLI。可先設定其他功能。")
                }
            }
            Dependency::Devnote => {
                let candidates = [
                    env.codex_home.join("skills/devnote/SKILL.md"),
                    env.home.join(".agents/skills/devnote/SKILL.md"),
                    env.claude_home.join("skills/devnote/SKILL.md"),
                ];
                if candidates.iter().any(|path| path.is_file())
                    || project.is_some_and(|path| path.join("DEVNOTE.md").is_file())
                {
                    None
                } else {
                    Some("找不到既有 DEVNOTE 或本機 DEVNOTE skill。")
                }
            }
        }
    }

    fn native_owner(
        &self,
        env: &Environment,
        host: HostId,
        project: Option<&Path>,
    ) -> Option<PathBuf> {
        let name = match self.feature {
            FeatureId::DocumaEvidence => "documa-evidence",
            FeatureId::DocumaCodegraph => "documa-codegraph",
            FeatureId::DocumaSkillLoader => "documa-skill-loader",
            FeatureId::DevnoteHandoff => "devnote",
            _ => return None,
        };
        let relative = Path::new(name).join("SKILL.md");
        let project_skills = project.map(|root| {
            root.join(match host {
                HostId::Codex => ".agents/skills",
                HostId::ClaudeCode => ".claude/skills",
            })
        });
        let user_skills = match host {
            HostId::Codex => vec![
                env.home.join(".agents/skills"),
                env.codex_home.join("skills"),
            ],
            HostId::ClaudeCode => vec![env.claude_home.join("skills")],
        };
        if let Some(path) = project_skills
            .into_iter()
            .chain(user_skills)
            .map(|directory| directory.join(&relative))
            .find(|path| path.is_file())
        {
            return Some(path);
        }
        if host == HostId::Codex && matches!(self.dependency, Dependency::Documa) {
            return native_documa_plugin(env, &relative);
        }
        None
    }

    fn needs_runtime(&self, host: HostId) -> bool {
        self.feature == FeatureId::DevnoteFormat
            || (self.feature == FeatureId::WebFetch && host == HostId::ClaudeCode)
    }

    fn payload(&self, env: &Environment, host: HostId, python: &BindingChoice) -> Vec<u8> {
        if self.codex_agent(host) {
            return include_bytes!("../../../resources/modules/web-fetch/web_fetch.toml").to_vec();
        }
        let mut payload = self.content.to_vec();
        if (self.feature == FeatureId::LocalEvidence || self.needs_runtime(host))
            && let Some(runtime) = env
                .pack_runtime
                .as_ref()
                .filter(|path| path.is_file())
                .and_then(|path| path.to_str())
            && let Ok(encoded) = serde_json::to_string(runtime)
        {
            payload.extend_from_slice(
                format!(
                    "\nInstalled Pack runtime (JSON-escaped literal path): `{}`\n",
                    encoded.replace('`', "\\u0060")
                )
                .as_bytes(),
            );
        }
        if let Some(binding) = python.binding()
            && let Some(interpreter) = binding.interpreter.to_str()
            && let Ok(encoded) = serde_json::to_string(interpreter)
        {
            payload.extend_from_slice(
                format!(
                    "\nBound host Python venv interpreter (JSON-escaped literal path): `{}`\n",
                    encoded.replace('`', "\\u0060")
                )
                .as_bytes(),
            );
            let action = match self.dependency {
                Dependency::Documa => {
                    "For local use, `documa` in the examples means the bound interpreter with `-m documa.cli` followed by those arguments. Keep any existing native MCP entry in place."
                }
                Dependency::Devnote => {
                    "When invoking the existing DEVNOTE Python runtime, use this bound interpreter instead of resolving a separate Python executable."
                }
                Dependency::BuiltIn => "",
            };
            payload.extend_from_slice(
                format!("{action} Pass the interpreter path as one literal executable argument.\n")
                    .as_bytes(),
            );
        }
        payload
    }
}

pub(crate) fn restorable_targets(env: &Environment) -> Vec<PathBuf> {
    let mut paths = vec![
        env.codex_home.join("config.toml"),
        env.claude_home.join("settings.json"),
    ];
    for host in HostId::ALL {
        paths.extend(MODULES.iter().map(|module| module.user_target(env, host)));
    }
    paths
}

pub(crate) fn project_targets(root: &Path) -> Vec<PathBuf> {
    HostId::ALL
        .into_iter()
        .flat_map(|host| {
            MODULES
                .iter()
                .map(move |module| module.project_target(root, host))
        })
        .collect()
}

pub(crate) fn inspect(
    env: &Environment,
    host: HostId,
    module: &Module,
    project: Option<&Path>,
    project_skills: bool,
    python_candidates: &[Candidate],
    preferred_python: Option<&Path>,
) -> ModuleRead {
    let personal = module.user_target(env, host);
    let project_target = project.map(|root| module.project_target(root, host));
    let (target, other) = if project_skills {
        (
            project_target.unwrap_or_else(|| personal.clone()),
            Some(personal),
        )
    } else {
        (personal, project_target)
    };
    let native = module.native_owner(env, host, project);
    let preferred = if native.is_some() {
        None
    } else {
        preferred_python
    };
    let current = read_module(&target);
    let consumer = match module.dependency {
        Dependency::BuiltIn => None,
        Dependency::Documa => Some(Consumer::Documa),
        Dependency::Devnote => Some(Consumer::Devnote),
    };
    let installed_binding = consumer.and_then(|consumer| {
        let Ok(Some(bytes)) = &current else {
            return None;
        };
        python_candidates.iter().find_map(|candidate| {
            let binding = venv::choose(
                python_candidates,
                Some(&candidate.binding.root),
                consumer,
                native.is_some(),
            );
            (binding.binding().is_some() && *bytes == module.payload(env, host, &binding))
                .then_some(binding)
        })
    });
    let python = installed_binding.unwrap_or_else(|| {
        consumer.map_or(BindingChoice::Unneeded, |consumer| {
            venv::choose(python_candidates, preferred, consumer, native.is_some())
        })
    });
    let kept_binding = preferred
        .zip(python.binding())
        .is_some_and(|(selected, bound)| !crate::environment::paths_equal(selected, &bound.root));
    let missing_runtime = (module.needs_runtime(host)
        && !env.pack_runtime.as_ref().is_some_and(|path| path.is_file()))
    .then_some("找不到內附 Pack runtime。請從安裝完成的精靈掃描。");
    let unmet = missing_runtime.or_else(|| python.issue()).or_else(|| {
        if matches!(module.dependency, Dependency::Documa) && python.binding().is_some() {
            None
        } else {
            module.unmet(env, project)
        }
    });
    let payload = module.payload(env, host, &python);
    // Only the byte-for-byte 0.1.2 Claude web worker is eligible for this migration.
    let previous_payload =
        (module.feature == FeatureId::WebFetch && host == HostId::ClaudeCode && unmet.is_none())
            .then(|| {
                String::from_utf8_lossy(&payload)
                    .replacen(
                        "session pinned to Sonnet 5,",
                        "session pinned to Sonnet 4.5,",
                        1,
                    )
                    .into_bytes()
            });
    let result = |state, checksum, source, managed, reason: Option<&str>| ModuleRead {
        target: target.clone(),
        fingerprint: checksum,
        payload: payload.clone(),
        python: python.clone(),
        status: FeatureStatus {
            id: module.feature,
            state,
            amount: None,
            source,
            managed,
            reason: reason.map(str::to_owned),
            python_binding: python.binding().cloned(),
        },
    };

    if let Some(other) = other {
        match read_module(&other) {
            Ok(None) => {}
            Ok(Some(bytes)) if bytes == payload || previous_payload.as_ref() == Some(&bytes) => {
                return result(
                    FeatureState::Enabled,
                    None,
                    Some(other),
                    true,
                    Some("另一個層級已載入同一個 Pack Skill。"),
                );
            }
            _ => {
                return result(
                    FeatureState::Unknown,
                    None,
                    Some(other),
                    true,
                    Some("另一個層級已有同名入口或狀態無法確認，會保留原有設定。"),
                );
            }
        }
    }

    match current {
        Ok(Some(bytes)) if bytes == payload => result(
            FeatureState::Enabled,
            Some(fingerprint(&bytes)),
            Some(target.clone()),
            false,
            native
                .as_ref()
                .map(|_| "同時找到宿主原有入口，可以撤下 Pack 包裝以避免重複載入。")
                .or(kept_binding
                    .then_some("保留已安裝的綁定；可先撤下此 Pack Skill，再選擇新的 venv。"))
                .or(unmet),
        ),
        Ok(Some(bytes)) if previous_payload.as_ref() == Some(&bytes) => result(
            FeatureState::Enabled,
            Some(fingerprint(&bytes)),
            Some(target.clone()),
            false,
            Some("已安裝舊版 Pack Skill，預覽會列出 Sonnet 5 更新。"),
        ),
        Ok(Some(_)) => result(
            FeatureState::Unknown,
            None,
            Some(target.clone()),
            true,
            Some("此檔案已變更或由其他工具建立，將保留現有內容。"),
        ),
        Ok(None) if native.is_some() => result(
            FeatureState::Enabled,
            None,
            native,
            true,
            Some("已找到宿主原有入口，保留該入口。"),
        ),
        Ok(None) if unmet.is_none() => result(FeatureState::NotConfigured, None, None, false, None),
        Ok(None) => result(FeatureState::Unknown, None, None, true, unmet),
        Err(_) => result(
            FeatureState::Unknown,
            None,
            Some(target.clone()),
            true,
            Some("無法安全檢查此 Skills 路徑。"),
        ),
    }
}

pub(crate) fn native_documa_plugin(env: &Environment, relative: &Path) -> Option<PathBuf> {
    use toml_edit::DocumentMut;
    let bytes = read_module(&env.codex_home.join("config.toml")).ok()??;
    let text = std::str::from_utf8(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&bytes)).ok()?;
    let document = text.parse::<DocumentMut>().ok()?;
    let plugins = document.get("plugins")?.as_table_like()?;
    plugins
        .iter()
        .filter_map(|(key, configuration)| {
            let catalogue = key.strip_prefix("codex-documa@")?;
            if catalogue.is_empty()
                || !catalogue
                    .bytes()
                    .all(|byte| byte.is_ascii_alphanumeric() || byte == b'-' || byte == b'_')
            {
                return None;
            }
            if configuration
                .get("enabled")
                .and_then(|value| value.as_bool())
                != Some(true)
            {
                return None;
            }
            env.codex_home
                .join("plugins/cache")
                .join(catalogue)
                .join("codex-documa")
                .read_dir()
                .ok()?
                .take(32)
                .filter_map(Result::ok)
                .map(|entry| entry.path().join("skills").join(relative))
                .find(|entry| entry.is_file())
        })
        .next()
}

fn read_module(path: &Path) -> io::Result<Option<Vec<u8>>> {
    directories_to_create(path)?;
    let file = match File::open(path) {
        Ok(file) => file,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error),
    };
    let mut data = Vec::new();
    file.take(64 * 1024).read_to_end(&mut data)?;
    Ok(Some(data))
}
