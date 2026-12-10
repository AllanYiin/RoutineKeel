use std::{
    fs::File,
    io::Read,
    path::{Path, PathBuf},
    time::SystemTime,
};

use pack_core::{
    HostId, PythonBinding,
    transaction::{Fingerprint, fingerprint},
};
use serde_json::Value;
use toml_edit::DocumentMut;

use crate::{
    environment::{Environment, paths_equal},
    modules::native_documa_plugin,
};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Origin {
    RegisteredDocuma,
    Devnote,
    Host,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub(crate) struct Candidate {
    pub binding: PythonBinding,
    origin: Origin,
    documa_cli: bool,
    marker: Fingerprint,
    executable_size: u64,
    executable_modified: Option<SystemTime>,
    interpreter_target: PathBuf,
}

#[derive(Clone, Copy)]
pub(crate) enum Consumer {
    Documa,
    Devnote,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub(crate) enum BindingChoice {
    Bound(Candidate),
    Ambiguous,
    Incompatible,
    Unneeded,
}

impl BindingChoice {
    pub fn binding(&self) -> Option<&PythonBinding> {
        if let Self::Bound(value) = self {
            Some(&value.binding)
        } else {
            None
        }
    }

    pub fn issue(&self) -> Option<&'static str> {
        match self {
            Self::Ambiguous => Some("找到多個相容的宿主 venv，請先選擇要綁定的環境。"),
            Self::Incompatible => Some("選取的宿主 venv 不適用於這個模組。"),
            _ => None,
        }
    }
}

pub(crate) fn discover(env: &Environment, host: HostId, project: Option<&Path>) -> Vec<Candidate> {
    let root = match host {
        HostId::Codex => &env.codex_home,
        HostId::ClaudeCode => &env.claude_home,
    };
    let mut found = Vec::new();
    let mut documented = vec![];
    match host {
        HostId::Codex => {
            documented.push(read_codex_command(&root.join("config.toml")));
            if let Some(project) = project {
                documented.push(read_codex_command(&project.join(".codex/config.toml")));
            }
            if let Some(asset) = native_documa_plugin(env, Path::new("documa-evidence/SKILL.md"))
                && let Some(plugin) = asset.ancestors().nth(3)
            {
                documented.push(read_json_command(&plugin.join(".mcp.json")));
            }
        }
        HostId::ClaudeCode => {
            documented.push(read_json_command(&env.home.join(".claude.json")));
            documented.push(read_json_command(&root.join(".claude.json")));
            documented.push(read_json_command(&root.join(".mcp.json")));
            if let Some(project) = project {
                documented.push(read_json_command(&project.join(".mcp.json")));
            }
        }
    }
    for command in documented.into_iter().flatten() {
        if !command.is_file()
            || !command
                .file_name()
                .and_then(|name| name.to_str())
                .is_some_and(|name| {
                    let name = name.to_ascii_lowercase();
                    name.starts_with("python") || name == "documa" || name == "documa.exe"
                })
        {
            continue;
        }
        let Some(candidate_root) = command
            .parent()
            .filter(|bin| {
                bin.file_name()
                    .is_some_and(|name| name == "Scripts" || name == "bin")
            })
            .and_then(Path::parent)
        else {
            continue;
        };
        add(
            &mut found,
            candidate_root,
            Origin::RegisteredDocuma,
            Some(&command),
        );
    }
    let devnote = root.join("skills/devnote");
    for name in [".venv", "venv", "scripts/.venv", "scripts/venv"] {
        add(&mut found, &devnote.join(name), Origin::Devnote, None);
    }
    for name in [".venv", "venv", "runtime/.venv", "runtime/venv"] {
        add(&mut found, &root.join(name), Origin::Host, None);
    }
    found
}

pub(crate) fn choose(
    candidates: &[Candidate],
    preferred: Option<&Path>,
    consumer: Consumer,
    native_documa: bool,
) -> BindingChoice {
    let is_compatible = |candidate: &Candidate| match consumer {
        Consumer::Documa => {
            candidate.documa_cli || (native_documa && candidate.origin == Origin::RegisteredDocuma)
        }
        Consumer::Devnote => true,
    };
    if let Some(root) = preferred {
        if let Some(candidate) = candidates
            .iter()
            .find(|candidate| paths_equal(&candidate.binding.root, root))
        {
            return if is_compatible(candidate) {
                BindingChoice::Bound(candidate.clone())
            } else {
                BindingChoice::Incompatible
            };
        }
        return BindingChoice::Incompatible;
    }
    let order = match consumer {
        Consumer::Documa => [Origin::RegisteredDocuma, Origin::Host, Origin::Devnote],
        Consumer::Devnote => [Origin::Devnote, Origin::Host, Origin::RegisteredDocuma],
    };
    for origin in order {
        let mut group = candidates.iter().filter(|candidate| {
            candidate.origin == origin
                && is_compatible(candidate)
                && (origin != Origin::RegisteredDocuma || matches!(consumer, Consumer::Documa))
        });
        if let Some(candidate) = group.next() {
            return if group.next().is_some() {
                BindingChoice::Ambiguous
            } else {
                BindingChoice::Bound(candidate.clone())
            };
        }
    }
    BindingChoice::Unneeded
}

fn add(found: &mut Vec<Candidate>, root: &Path, origin: Origin, command: Option<&Path>) {
    if !root.is_absolute()
        || root
            .components()
            .any(|part| part == std::path::Component::ParentDir)
        || found
            .iter()
            .any(|known| paths_equal(&known.binding.root, root))
    {
        return;
    }
    let Some(marker) = small_text(&root.join("pyvenv.cfg"), 16 * 1024) else {
        return;
    };
    if !marker.lines().any(|line| {
        line.split_once('=')
            .is_some_and(|(key, _)| key.trim() == "home")
    }) {
        return;
    }
    let configured = command
        .filter(|path| {
            path.file_name()
                .and_then(|name| name.to_str())
                .is_some_and(|name| {
                    let name = name.to_ascii_lowercase();
                    name == "python.exe"
                        || name == "python"
                        || name == "python3"
                        || name
                            .strip_prefix("python3.")
                            .is_some_and(|digits| digits.bytes().all(|byte| byte.is_ascii_digit()))
                })
                && path.is_file()
        })
        .map(Path::to_path_buf);
    let interpreter = configured.or_else(|| {
        let paths = if cfg!(windows) {
            ["Scripts/python.exe", "Scripts/python3.exe"]
        } else {
            ["bin/python", "bin/python3"]
        };
        paths
            .into_iter()
            .map(|path| root.join(path))
            .find(|path| path.is_file())
    });
    let Some(interpreter) = interpreter else {
        return;
    };
    let Ok(meta) = interpreter.metadata() else {
        return;
    };
    let Ok(interpreter_target) = interpreter.canonicalize() else {
        return;
    };
    let source = match origin {
        Origin::RegisteredDocuma => "既有 Documa MCP",
        Origin::Devnote => "DEVNOTE 內部 venv",
        Origin::Host => "宿主內部 venv",
    };
    found.push(Candidate {
        binding: PythonBinding {
            root: root.into(),
            interpreter,
            source: source.into(),
        },
        origin,
        documa_cli: contains_documa(root),
        marker: fingerprint(marker.as_bytes()),
        executable_size: meta.len(),
        executable_modified: meta.modified().ok(),
        interpreter_target,
    });
}

fn contains_documa(root: &Path) -> bool {
    fn cli_exists(path: &Path) -> bool {
        path.join("documa/cli.py").is_file() || path.join("documa/cli/__init__.py").is_file()
    }
    if cfg!(windows) {
        cli_exists(&root.join("Lib/site-packages"))
    } else {
        root.join("lib").read_dir().ok().is_some_and(|entries| {
            entries
                .take(24)
                .filter_map(Result::ok)
                .filter(|entry| entry.file_name().to_string_lossy().starts_with("python3."))
                .any(|entry| cli_exists(&entry.path().join("site-packages")))
        })
    }
}

fn read_codex_command(path: &Path) -> Option<PathBuf> {
    let text = small_text(path, 512 * 1024)?;
    let doc = text.parse::<DocumentMut>().ok()?;
    let server = doc.get("mcp_servers")?.get("documa")?;
    if server.get("enabled").and_then(|value| value.as_bool()) == Some(false) {
        return None;
    }
    let command = PathBuf::from(server.get("command")?.as_str()?);
    command.is_absolute().then_some(command)
}

fn read_json_command(path: &Path) -> Option<PathBuf> {
    let value = serde_json::from_str::<Value>(&small_text(path, 512 * 1024)?).ok()?;
    let server = value.get("mcpServers")?.get("documa")?;
    if server.get("disabled").and_then(Value::as_bool) == Some(true) {
        return None;
    }
    let command = PathBuf::from(server.get("command")?.as_str()?);
    command.is_absolute().then_some(command)
}

fn small_text(path: &Path, limit: u64) -> Option<String> {
    let metadata = std::fs::symlink_metadata(path).ok()?;
    if !metadata.is_file() || metadata.len() > limit {
        return None;
    }
    let mut bytes = Vec::new();
    File::open(path)
        .ok()?
        .take(limit + 1)
        .read_to_end(&mut bytes)
        .ok()?;
    if bytes.len() as u64 > limit {
        return None;
    }
    String::from_utf8(bytes)
        .ok()
        .map(|value| value.trim_start_matches('\u{feff}').to_owned())
}
