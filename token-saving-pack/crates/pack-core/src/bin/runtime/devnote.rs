use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    path::Path,
};

use pack_core::transaction::{
    FileChange, TransactionState, TransactionStore, directories_to_create, fingerprint,
};
use serde::Deserialize;
use serde_json::json;

const SNAPSHOT: &[&str] = &[
    "需求狀態",
    "未解問題",
    "關鍵技術決策（當前有效）",
    "已知地雷（仍需注意）",
    "驗證與下一步",
];
const HISTORY: &[&str] = &[
    "本次做了什麼（增量）",
    "本次重大技術決策",
    "本次失敗經驗與填坑",
];
const LIMIT: u64 = 16 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Candidate {
    base_sha256: Option<String>,
    timestamp: String,
    title: String,
    snapshot: String,
    history: String,
}

struct Note<'a> {
    prefix: &'a str,
    snapshot: &'a str,
    history: &'a str,
}

pub(super) fn prepare(root: &Path) -> io::Result<()> {
    let path = std::path::absolute(root)?.join("DEVNOTE.md");
    let current = read_note(&path)?;
    let snapshot = current
        .as_deref()
        .map(split_note)
        .transpose()?
        .map(|note| note.snapshot);
    println!(
        "{}",
        json!({"path": path, "base_sha256": checksum(current.as_deref()), "snapshot": snapshot})
    );
    Ok(())
}

pub(super) fn apply(root: &Path, input: &Path) -> io::Result<()> {
    let root = std::path::absolute(root)?;
    let path = root.join("DEVNOTE.md");
    let data = read_text(File::open(input)?, 32_768)?;
    let candidate: Candidate = serde_json::from_str(&data).map_err(io::Error::other)?;
    if !valid_timestamp(&candidate.timestamp)
        || candidate.title.trim().is_empty()
        || candidate.title.chars().count() > 120
        || candidate.title.chars().any(char::is_control)
    {
        return Err(io::Error::other(
            "provide a single-line title and a local timestamp YYYY-MM-DD HH:MM",
        ));
    }
    validate_sections(&candidate.snapshot, SNAPSHOT)?;
    validate_sections(&candidate.history, HISTORY)?;
    let current = read_note(&path)?;
    if checksum(current.as_deref()) != candidate.base_sha256 {
        return Err(io::Error::other(
            "DEVNOTE changed since prepare; reconcile the latest snapshot first",
        ));
    }
    let previous = current.as_deref().map(split_note).transpose()?;
    let snapshot_changed = previous
        .as_ref()
        .is_none_or(|note| snapshot_body(note.snapshot) != normalize(candidate.snapshot.trim()));
    if !snapshot_changed
        && candidate.history.lines().all(|line| {
            let line = line.trim().trim_start_matches("- ");
            line.is_empty() || line.starts_with("### ") || line == "（本次無新增）"
        })
    {
        println!(
            "{}",
            json!({"path": path, "snapshot_changed": false, "history_title": null})
        );
        return Ok(());
    }
    let snapshot = format!(
        "## 📌 SNAPSHOT — 當前狀態\n\n**最後更新**：{}\n\n{}\n\n---\n\n",
        candidate.timestamp,
        candidate.snapshot.trim()
    );
    let entry = format!(
        "## [{}] {}\n\n{}\n",
        candidate.timestamp,
        candidate.title.trim(),
        candidate.history.trim()
    );
    let replacement = if let Some(note) = previous {
        let mut output = String::from(note.prefix);
        if snapshot_changed {
            output.push_str(&snapshot);
        } else {
            output.push_str(note.snapshot);
        }
        output.push_str(note.history);
        if !output.ends_with('\n') {
            output.push('\n');
        }
        output.push_str("\n---\n\n");
        output.push_str(&entry);
        output
    } else {
        let project = root
            .file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("專案")
            .replace(['\r', '\n'], " ");
        format!("# DEVNOTE — {project}\n\n{snapshot}# 📜 HISTORY\n\n{entry}")
    };
    if replacement.len() as u64 > LIMIT {
        return Err(io::Error::other("DEVNOTE exceeds the Pack file limit"));
    }

    let state = root.join(".devnote/pack-transactions");
    let ignore = state.join(".gitignore");
    for directory in directories_to_create(&ignore)? {
        match fs::create_dir(directory) {
            Ok(()) => (),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                directories_to_create(&ignore)?;
            }
            Err(error) => return Err(error),
        }
    }
    match OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&ignore)
    {
        Ok(mut file) => file.write_all(b"*\n")?,
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
            directories_to_create(&ignore)?;
            if fs::read(&ignore)? != b"*\n" {
                return Err(io::Error::other(
                    "Pack backup directory has an unexpected ignore file",
                ));
            }
        }
        Err(error) => return Err(error),
    }
    let store = TransactionStore::new(state);
    for pending in store.pending()? {
        if store.recover(pending)?.state != TransactionState::Restored {
            return Err(io::Error::other("a previous DEVNOTE write needs recovery"));
        }
    }
    let receipt = store.apply(&[FileChange {
        path: path.clone(),
        expected: current.as_ref().map(|text| fingerprint(text.as_bytes())),
        create_directories: directories_to_create(&path)?,
        replacement: Some(replacement.into_bytes()),
    }])?;
    if receipt.state != TransactionState::Applied {
        return Err(io::Error::other(
            receipt
                .error
                .unwrap_or_else(|| "DEVNOTE write did not commit".into()),
        ));
    }
    println!(
        "{}",
        json!({"path": path, "snapshot_changed": snapshot_changed, "history_title": candidate.title.trim(), "transaction_id": receipt.transaction_id})
    );
    Ok(())
}

fn valid_timestamp(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.len() != 16
        || !bytes.iter().enumerate().all(|(index, value)| match index {
            4 | 7 => *value == b'-',
            10 => *value == b' ',
            13 => *value == b':',
            _ => value.is_ascii_digit(),
        })
    {
        return false;
    }
    let number = |start, end| {
        value
            .get(start..end)
            .and_then(|part| part.parse::<u32>().ok())
            .unwrap_or(0)
    };
    let (year, month, day) = (number(0, 4), number(5, 7), number(8, 10));
    let last_day = match month {
        2 if year % 4 == 0 && (year % 100 != 0 || year % 400 == 0) => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        _ => 0,
    };
    year > 0 && (1..=last_day).contains(&day) && number(11, 13) < 24 && number(14, 16) < 60
}

fn read_note(path: &Path) -> io::Result<Option<String>> {
    if !directories_to_create(path)?.is_empty() {
        return Err(io::Error::other("project directory must already exist"));
    }
    match File::open(path) {
        Ok(file) => read_text(file, LIMIT).map(Some),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(error) => Err(error),
    }
}

fn read_text(file: File, limit: u64) -> io::Result<String> {
    let mut text = String::new();
    file.take(limit + 1).read_to_string(&mut text)?;
    if text.len() as u64 > limit {
        return Err(io::Error::other("input exceeds the DEVNOTE file limit"));
    }
    Ok(text)
}

fn checksum(note: Option<&str>) -> Option<String> {
    note.map(|text| {
        fingerprint(text.as_bytes())
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect()
    })
}

fn normalize(body: &str) -> String {
    body.replace("\r\n", "\n")
}

fn snapshot_body(snapshot: &str) -> String {
    let body = snapshot
        .split_once('\n')
        .map_or("", |(_, body)| body.trim());
    let body = if body.starts_with("**最後更新**") {
        body.split_once('\n').map_or("", |(_, body)| body.trim())
    } else {
        body
    };
    normalize(body.strip_suffix("\n---").unwrap_or(body).trim())
}

fn headings(text: &str) -> io::Result<Vec<(usize, usize, &str)>> {
    let mut result = Vec::new();
    let mut offset = 0;
    let mut fence: Option<String> = None;
    for line in text.split_inclusive('\n') {
        let title = line.trim_start_matches('\u{feff}').trim();
        let markers = title
            .chars()
            .take_while(|&c| matches!(c, '`' | '~'))
            .collect::<String>();
        if let Some(open) = &fence {
            if markers.starts_with(open) && title == markers {
                fence = None;
            }
        } else if markers.len() >= 3
            && (markers.bytes().all(|c| c == b'`') || markers.bytes().all(|c| c == b'~'))
        {
            fence = Some(markers);
        } else {
            let level = title.bytes().take_while(|&c| c == b'#').count();
            if (1..=6).contains(&level) && title.as_bytes().get(level) == Some(&b' ') {
                result.push((offset, level, title[level..].trim()));
            }
        }
        offset += line.len();
    }
    if fence.is_some() {
        return Err(io::Error::other("DEVNOTE contains an unclosed code fence"));
    }
    Ok(result)
}

fn control(title: &str) -> Option<&str> {
    let word = title
        .trim_start_matches(['📌', '📜', '\u{fe0f}', ' '])
        .split_whitespace()
        .next()?;
    matches!(word, "SNAPSHOT" | "HISTORY").then_some(word)
}

fn split_note(text: &str) -> io::Result<Note<'_>> {
    let markers: Vec<_> = headings(text)?
        .into_iter()
        .filter_map(|(at, _, title)| control(title).map(|name| (at, name)))
        .collect();
    if let [(snap_at, "SNAPSHOT"), (history_at, "HISTORY")] = markers.as_slice() {
        return Ok(Note {
            prefix: &text[..*snap_at],
            snapshot: &text[*snap_at..*history_at],
            history: &text[*history_at..],
        });
    }
    Err(io::Error::other(
        "DEVNOTE needs one SNAPSHOT followed by one HISTORY; the existing file was preserved",
    ))
}

fn validate_sections(text: &str, required: &[&str]) -> io::Result<()> {
    let headings = headings(text)?;
    if headings
        .iter()
        .any(|(_, level, title)| *level < 3 || control(title).is_some())
    {
        return Err(io::Error::other(
            "candidate may not redefine the DEVNOTE outer headings",
        ));
    }
    let sections: Vec<_> = headings
        .iter()
        .filter(|(_, level, _)| *level == 3)
        .map(|(_, _, title)| *title)
        .collect();
    if !sections.starts_with(required)
        || sections.len() > required.len() + 1
        || sections
            .get(required.len())
            .is_some_and(|title| *title != "備註" || required != HISTORY)
    {
        return Err(io::Error::other(
            "candidate sections do not follow the DEVNOTE template",
        ));
    }
    Ok(())
}
