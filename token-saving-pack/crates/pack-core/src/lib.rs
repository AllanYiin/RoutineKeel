use std::path::PathBuf;

use serde::{Deserialize, Serialize};

pub mod transaction;
pub mod usage;

#[derive(Clone, Copy, Debug, Deserialize, Eq, Hash, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum HostId {
    Codex,
    ClaudeCode,
}

impl HostId {
    pub const ALL: [Self; 2] = [Self::Codex, Self::ClaudeCode];

    pub const fn display_name(self) -> &'static str {
        match self {
            Self::Codex => "Codex",
            Self::ClaudeCode => "Claude Code",
        }
    }

    pub const fn executable_name(self) -> &'static str {
        match self {
            Self::Codex => "codex",
            Self::ClaudeCode => "claude",
        }
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum HostState {
    Detected,
    Missing,
    Unknown,
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct HostStatus {
    pub host_id: HostId,
    pub state: HostState,
    pub version: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub executable: Option<PathBuf>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub candidates: Vec<PathBuf>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub python_candidates: Vec<PythonBinding>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub features: Vec<FeatureStatus>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PythonBinding {
    pub root: PathBuf,
    pub interpreter: PathBuf,
    pub source: String,
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, Hash, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FeatureId {
    OutputBudget,
    CompactionBudget,
    ProjectIntake,
    LocalEvidence,
    WebEvidence,
    WebFetch,
    ConversationHandoff,
    DocumaEvidence,
    DocumaCodegraph,
    DocumaSkillLoader,
    DevnoteHandoff,
    DevnoteFormat,
    CodeMode,
    PromptCacheControl,
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FeatureState {
    Enabled,
    NotConfigured,
    Unknown,
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FeatureStatus {
    pub id: FeatureId,
    pub state: FeatureState,
    pub amount: Option<i64>,
    pub source: Option<PathBuf>,
    pub managed: bool,
    pub reason: Option<String>,
    pub python_binding: Option<PythonBinding>,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SetupSnapshot {
    pub snapshot_id: String,
    pub hosts: Vec<HostStatus>,
}

#[derive(Clone, Copy, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct FeatureChoice {
    pub host_id: HostId,
    pub feature_id: FeatureId,
    pub enabled: bool,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ChangePreview {
    pub host_id: HostId,
    pub feature_id: FeatureId,
    pub path: PathBuf,
    pub key: String,
    pub previous: Option<i64>,
    pub next: Option<i64>,
    pub new_file: bool,
    pub create_directories: Vec<PathBuf>,
    pub python_binding: Option<PythonBinding>,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ChangePlan {
    pub plan_id: String,
    pub snapshot_id: String,
    pub changes: Vec<ChangePreview>,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn host_fixture_matches_the_public_report_contract() {
        let input = include_str!("../../../tests/fixtures/setup/host-probe.json");
        let hosts: Vec<HostStatus> = serde_json::from_str(input).unwrap();
        assert_eq!(hosts.len(), HostId::ALL.len());
        assert_eq!(hosts[0].host_id, HostId::Codex);
        assert_eq!(hosts[1].host_id, HostId::ClaudeCode);
        assert_eq!(hosts[0].state, HostState::Detected);
        assert_eq!(hosts[1].state, HostState::Missing);
        assert_eq!(
            serde_json::to_value(hosts).unwrap(),
            serde_json::from_str::<serde_json::Value>(input).unwrap()
        );
    }
}
