use std::{
    fs, io,
    path::{Path, PathBuf},
};

use pack_core::{FeatureId, FeatureState, FeatureStatus, HostId};
use serde_json::Value;
use sha2::{Digest, Sha256};
use toml_edit::DocumentMut;

use crate::{edit::edit_budget, environment::Environment};

const MAX_SETTING_BYTES: u64 = 1024 * 1024;

pub(crate) fn experimental_status(env: &Environment, host: HostId) -> FeatureStatus {
    let (id, path, note) = match host {
        HostId::Codex => (
            FeatureId::CodeMode,
            env.codex_home.join("config.toml"),
            "Code Mode 仍屬實驗功能。此處只顯示使用者設定中已明訂的狀態。",
        ),
        HostId::ClaudeCode => (
            FeatureId::PromptCacheControl,
            env.claude_home.join("settings.json"),
            "只顯示已明訂的快取存續時間；供應商、工作階段及其他層級仍可覆寫。",
        ),
    };
    let observed = match read_bytes(&path) {
        Ok(None) => Ok((FeatureState::NotConfigured, None)),
        Ok(Some(bytes)) => inspect_experiment(&bytes, host),
        Err(_) => Err(invalid_config()),
    };
    let (state, amount) = observed.unwrap_or((FeatureState::Unknown, None));
    FeatureStatus {
        id,
        state,
        amount,
        source: path.is_file().then_some(path),
        managed: true,
        reason: Some(note.into()),
        python_binding: None,
    }
}

fn inspect_experiment(bytes: &[u8], host: HostId) -> io::Result<(FeatureState, Option<i64>)> {
    let text = std::str::from_utf8(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes))
        .map_err(|_| invalid_config())?;
    match host {
        HostId::Codex => {
            let doc = text.parse::<DocumentMut>().map_err(|_| invalid_config())?;
            let enabled = doc.get("features").and_then(|entry| entry.get("code_mode"));
            match enabled.map(|value| value.as_bool()) {
                Some(Some(true)) => Ok((FeatureState::Enabled, None)),
                Some(Some(false)) | None => Ok((FeatureState::NotConfigured, None)),
                Some(None) => Err(invalid_config()),
            }
        }
        HostId::ClaudeCode => {
            let doc: Value = serde_json::from_str(text).map_err(|_| invalid_config())?;
            match doc
                .get("env")
                .and_then(|env| env.get("CLAUDE_CODE_PROMPT_CACHE_TTL"))
            {
                None => Ok((FeatureState::NotConfigured, None)),
                Some(value) => match value.as_str() {
                    Some("5m") => Ok((FeatureState::Enabled, Some(5))),
                    Some("1h") => Ok((FeatureState::Enabled, Some(60))),
                    _ => Err(invalid_config()),
                },
            }
        }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum NativeLimit {
    Output,
    Compaction,
}

impl NativeLimit {
    pub fn for_feature(feature: FeatureId) -> Option<Self> {
        match feature {
            FeatureId::OutputBudget => Some(Self::Output),
            FeatureId::CompactionBudget => Some(Self::Compaction),
            _ => None,
        }
    }

    pub fn feature(self) -> FeatureId {
        match self {
            Self::Output => FeatureId::OutputBudget,
            Self::Compaction => FeatureId::CompactionBudget,
        }
    }

    pub fn key(self, host: HostId) -> &'static str {
        match (self, host) {
            (Self::Output, HostId::Codex) => "tool_output_token_limit",
            (Self::Output, HostId::ClaudeCode) => "MAX_MCP_OUTPUT_TOKENS",
            (Self::Compaction, HostId::Codex) => "model_auto_compact_token_limit",
            (Self::Compaction, HostId::ClaudeCode) => "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
        }
    }

    pub fn baseline(self, host: HostId) -> i64 {
        match (self, host) {
            (Self::Output, HostId::Codex) => 2048,
            (Self::Output, HostId::ClaudeCode) => 6000,
            (Self::Compaction, HostId::Codex) => 90_000,
            (Self::Compaction, HostId::ClaudeCode) => 100_000,
        }
    }
}

#[derive(Clone, Debug)]
pub(crate) struct BudgetRead {
    pub state: FeatureState,
    pub amount: Option<i64>,
    pub source: Option<PathBuf>,
    pub target: PathBuf,
    pub fingerprint: Option<[u8; 32]>,
    pub managed: bool,
    pub reason: Option<String>,
}

pub(crate) fn read_budget(
    env: &Environment,
    host: HostId,
    limit: NativeLimit,
    project: Option<&Path>,
) -> BudgetRead {
    let key = limit.key(host);
    let target = match host {
        HostId::Codex => env.codex_home.join("config.toml"),
        HostId::ClaudeCode => env.claude_home.join("settings.json"),
    };
    let result = |state, amount, source, fingerprint, managed, reason: Option<&str>| BudgetRead {
        state,
        amount,
        source,
        target: target.clone(),
        fingerprint,
        managed,
        reason: reason.map(str::to_owned),
    };
    let user_document = match read_document(&target, host, key) {
        Ok(document) => document,
        Err(_) => {
            return result(
                FeatureState::Unknown,
                None,
                Some(target.clone()),
                None,
                false,
                Some("無法安全解析使用者設定。請先檢查檔案。"),
            );
        }
    };
    let fingerprint = user_document.fingerprint;

    if host == HostId::ClaudeCode {
        for managed in &env.managed_claude {
            match read_document(managed, host, key) {
                Ok(document) if document.amount.is_some() => {
                    return result(
                        FeatureState::Enabled,
                        document.amount,
                        Some(managed.clone()),
                        fingerprint,
                        true,
                        Some("這個值由管理員設定。"),
                    );
                }
                Err(_) => {
                    return result(
                        FeatureState::Unknown,
                        None,
                        Some(managed.clone()),
                        fingerprint,
                        true,
                        Some("無法核對管理員設定。"),
                    );
                }
                _ => {}
            }
        }
    }

    if let Some(project) = project {
        let overrides = match host {
            HostId::Codex => vec![project.join(".codex/config.toml")],
            HostId::ClaudeCode => vec![
                project.join(".claude/settings.local.json"),
                project.join(".claude/settings.json"),
            ],
        };
        for source in overrides {
            match read_document(&source, host, key) {
                Ok(document) if document.amount.is_some() => {
                    let state = if host == HostId::Codex {
                        FeatureState::Unknown
                    } else {
                        FeatureState::Enabled
                    };
                    return result(
                        state,
                        document.amount,
                        Some(source),
                        fingerprint,
                        true,
                        Some("此專案有自己的上限。保留專案層設定。"),
                    );
                }
                Err(_) => {
                    return result(
                        FeatureState::Unknown,
                        None,
                        Some(source),
                        fingerprint,
                        true,
                        Some("專案設定無法解析，無法推定有效狀態。"),
                    );
                }
                _ => {}
            }
        }
    }

    if host == HostId::ClaudeCode && user_document.amount.is_none() {
        let inherited = match limit {
            NativeLimit::Output => &env.claude_budget_env,
            NativeLimit::Compaction => &env.claude_compact_env,
        };
        if let Some(value) = inherited {
            let amount = positive_budget(value.parse().ok());
            let state = if amount.is_some() {
                FeatureState::Enabled
            } else {
                FeatureState::Unknown
            };
            return result(
                state,
                amount,
                None,
                fingerprint,
                true,
                Some("上限來自已啟動流程的環境變數。"),
            );
        }
    }

    let state = if user_document.amount.is_some() {
        FeatureState::Enabled
    } else {
        FeatureState::NotConfigured
    };
    let source = user_document.exists.then(|| target.clone());
    result(
        state,
        user_document.amount,
        source,
        fingerprint,
        false,
        None,
    )
}

struct Document {
    exists: bool,
    amount: Option<i64>,
    fingerprint: Option<[u8; 32]>,
}

fn read_document(path: &Path, host: HostId, key: &str) -> io::Result<Document> {
    let Some(bytes) = read_bytes(path)? else {
        return Ok(Document {
            exists: false,
            amount: None,
            fingerprint: None,
        });
    };
    let fingerprint = fingerprint(&bytes);
    let text = std::str::from_utf8(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&bytes))
        .map_err(|_| invalid_config())?;
    let amount = match host {
        HostId::Codex => {
            let doc = text.parse::<DocumentMut>().map_err(|_| invalid_config())?;
            doc.as_table()
                .get(key)
                .map(|node| positive_budget(node.as_integer()).ok_or_else(invalid_config))
                .transpose()?
        }
        HostId::ClaudeCode => {
            let root: Value = serde_json::from_str(text).map_err(|_| invalid_config())?;
            let root = root.as_object().ok_or_else(invalid_config)?;
            let env = root
                .get("env")
                .map(|env| env.as_object().ok_or_else(invalid_config))
                .transpose()?;
            env.and_then(|values| values.get(key))
                .map(|node| {
                    positive_budget(
                        node.as_str()
                            .and_then(|value| value.parse().ok())
                            .or_else(|| node.as_i64()),
                    )
                    .ok_or_else(invalid_config)
                })
                .transpose()?
        }
    };
    Ok(Document {
        exists: true,
        amount,
        fingerprint: Some(fingerprint),
    })
}

pub(crate) fn planned_budget_bytes(
    current: &BudgetRead,
    host: HostId,
    key: &str,
    amount: Option<i64>,
    staged: Option<&[u8]>,
) -> Result<Vec<u8>, &'static str> {
    let source = read_bytes(&current.target).map_err(|_| "無法重新核對設定檔。請重新掃描。")?;
    if source.as_deref().map(fingerprint) != current.fingerprint {
        return Err("設定已變更，請重新掃描後再確認。");
    }
    edit_budget(host, key, staged.or(source.as_deref()), amount)
        .map_err(|_| "這份設定無法安全合併。")
}

fn fingerprint(bytes: &[u8]) -> [u8; 32] {
    let mut value = [0; 32];
    value.copy_from_slice(&Sha256::digest(bytes));
    value
}

fn read_bytes(path: &Path) -> io::Result<Option<Vec<u8>>> {
    use io::Read;

    let Some(mut file) = open_regular(path)? else {
        return Ok(None);
    };
    let mut bytes = Vec::new();
    (&mut file)
        .take(MAX_SETTING_BYTES + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_SETTING_BYTES {
        return Err(invalid_config());
    }
    Ok(Some(bytes))
}

fn open_regular(path: &Path) -> io::Result<Option<fs::File>> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.is_file() && !metadata.file_type().is_symlink() => {
            fs::File::open(path).map(Some)
        }
        Ok(_) => Err(invalid_config()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(error) => Err(error),
    }
}

fn invalid_config() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "unsupported configuration shape",
    )
}

fn positive_budget(value: Option<i64>) -> Option<i64> {
    value.filter(|value| *value > 0)
}
