use std::{
    env,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};

use pack_core::HostId;

#[derive(Clone, Debug)]
pub(crate) struct Environment {
    pub home: PathBuf,
    pub codex_home: PathBuf,
    pub claude_home: PathBuf,
    pub path_dirs: Vec<PathBuf>,
    pub trusted_cli_dirs: Vec<PathBuf>,
    pub managed_claude: Vec<PathBuf>,
    pub claude_budget_env: Option<String>,
    pub claude_compact_env: Option<String>,
    pub pack_runtime: Option<PathBuf>,
}

impl Environment {
    #[cfg(all(debug_assertions, feature = "desktop-fixture"))]
    pub fn desktop_fixture(root: &Path) -> Self {
        let bin = root.join("bin");
        Self {
            home: root.into(),
            codex_home: root.join("codex-profile"),
            claude_home: root.join("claude-profile"),
            path_dirs: vec![bin.clone()],
            trusted_cli_dirs: vec![bin],
            managed_claude: vec![],
            claude_budget_env: None,
            claude_compact_env: None,
            pack_runtime: None,
        }
    }

    pub fn from_current_user() -> Option<Self> {
        let home = dirs::home_dir()?;
        let appdata = absolute_env("APPDATA");
        let local_appdata = absolute_env("LOCALAPPDATA");
        let mut common = vec![home.join(".local/bin"), home.join(".cargo/bin")];
        let mut managed_claude = vec![];

        if cfg!(windows) {
            if let Some(appdata) = appdata {
                common.push(appdata.join("npm"));
            }
            if let Some(local) = local_appdata {
                common.push(local.join("Microsoft/WindowsApps"));
                common.push(local.join("Programs/Claude Code"));
            }
            if let Some(programs) = absolute_env("ProgramFiles") {
                managed_claude.push(programs.join("ClaudeCode/managed-settings.json"));
            }
            if let Some(program_data) = absolute_env("ProgramData") {
                managed_claude.push(program_data.join("ClaudeCode/managed-settings.json"));
            }
        } else {
            common.extend(["/usr/local/bin", "/usr/bin", "/opt/homebrew/bin"].map(PathBuf::from));
            managed_claude.push(PathBuf::from(if cfg!(target_os = "macos") {
                "/Library/Application Support/ClaudeCode/managed-settings.json"
            } else {
                "/etc/claude-code/managed-settings.json"
            }));
        }

        let path_dirs = env::var_os("PATH")
            .map(|path| {
                env::split_paths(&path)
                    .filter(|dir| dir.is_absolute())
                    .collect()
            })
            .unwrap_or_default();
        Some(Self {
            codex_home: absolute_env("CODEX_HOME").unwrap_or_else(|| home.join(".codex")),
            claude_home: absolute_env("CLAUDE_CONFIG_DIR").unwrap_or_else(|| home.join(".claude")),
            home,
            path_dirs,
            trusted_cli_dirs: common,
            managed_claude,
            claude_budget_env: env::var("MAX_MCP_OUTPUT_TOKENS").ok(),
            claude_compact_env: env::var("CLAUDE_CODE_AUTO_COMPACT_WINDOW").ok(),
            pack_runtime: None,
        })
    }

    pub fn candidates(&self, host: HostId, chosen: Option<&Path>) -> Vec<PathBuf> {
        let names = executable_names(host);
        if let Some(path) = chosen {
            let expected_name =
                path.file_name()
                    .and_then(|name| name.to_str())
                    .is_some_and(|name| {
                        names
                            .iter()
                            .any(|expected| name.eq_ignore_ascii_case(expected))
                    });
            return (path.is_absolute() && path.is_file() && expected_name)
                .then(|| path.to_path_buf())
                .into_iter()
                .collect();
        }
        let mut found: Vec<PathBuf> = Vec::new();
        for directory in self
            .path_dirs
            .iter()
            .chain(&self.trusted_cli_dirs)
            .take(128)
        {
            let candidate = names
                .iter()
                .map(|name| directory.join(name))
                .find(|path| path.is_file());
            if let Some(candidate) =
                candidate.filter(|p| !found.iter().any(|known| paths_equal(known, p)))
            {
                found.push(candidate);
            }
        }
        found
    }

    pub fn can_probe_version(&self, path: &Path) -> bool {
        path.parent().is_some_and(|directory| {
            self.trusted_cli_dirs
                .iter()
                .any(|trusted| paths_equal(trusted, directory))
        })
    }
}

fn absolute_env(name: &str) -> Option<PathBuf> {
    env::var_os(name)
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
}

fn executable_names(host: HostId) -> Vec<String> {
    let name = host.executable_name();
    if cfg!(windows) {
        vec![format!("{name}.exe"), format!("{name}.cmd")]
    } else {
        vec![name.to_owned()]
    }
}

pub(crate) fn paths_equal(left: &Path, right: &Path) -> bool {
    if cfg!(windows) {
        left.to_string_lossy()
            .eq_ignore_ascii_case(&right.to_string_lossy())
    } else {
        left == right
    }
}

pub(crate) fn probe_version(host: HostId, path: &Path, current_dir: &Path) -> Option<String> {
    let mut command = Command::new(path);
    command
        .arg("--version")
        .current_dir(current_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }

    let mut child = command.spawn().ok()?;
    let stdout = child.stdout.take()?;
    let (sender, receiver) = std::sync::mpsc::sync_channel(1);
    thread::spawn(move || {
        use std::io::Read;

        let mut output = Vec::new();
        let result = stdout.take(1024).read_to_end(&mut output);
        let _ = sender.send(result.ok().map(|_| output));
    });

    let deadline = Instant::now() + Duration::from_millis(1600);
    loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => {
                let output = receiver
                    .recv_timeout(deadline.saturating_duration_since(Instant::now()))
                    .ok()??;
                return parse_version(host, &String::from_utf8_lossy(&output));
            }
            Ok(None) if Instant::now() < deadline => thread::sleep(Duration::from_millis(25)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return None;
            }
        }
    }
}

fn parse_version(host: HostId, output: &str) -> Option<String> {
    let signature = match host {
        HostId::Codex => "codex-cli ",
        HostId::ClaudeCode => "(Claude Code)",
    };
    if !output.contains(signature) {
        return None;
    }
    output
        .split_whitespace()
        .find(|value| {
            let stem = value.split_once('-').map_or(*value, |(stem, _)| stem);
            stem.split('.').count() == 3
                && stem
                    .split('.')
                    .all(|part| !part.is_empty() && part.bytes().all(|byte| byte.is_ascii_digit()))
                && value.len() <= 48
                && value
                    .bytes()
                    .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'-' | b'+'))
        })
        .map(str::to_owned)
}
