//! Read explicitly chosen local usage files without emitting prompts or tool content.

use std::{
    collections::{BTreeMap, HashMap},
    fs::File,
    io::{self, BufRead, BufReader, Read},
    path::Path,
};

use serde::{Deserialize, Serialize};
use serde_json::Value;

const FILE_LIMIT: u64 = 64 * 1024 * 1024;
const LINE_LIMIT: u64 = 1024 * 1024;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum UsageSource {
    Codex,
    Claude,
}

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Counts {
    input: Option<u64>,
    cached_input: Option<u64>,
    cache_creation: Option<u64>,
    output: Option<u64>,
    reasoning_output: Option<u64>,
}

impl Counts {
    fn sum(self, other: Self) -> Self {
        let add = |a: Option<u64>, b: Option<u64>| a.zip(b).and_then(|(a, b)| a.checked_add(b));
        Self {
            input: add(self.input, other.input),
            cached_input: add(self.cached_input, other.cached_input),
            cache_creation: add(self.cache_creation, other.cache_creation),
            output: add(self.output, other.output),
            reasoning_output: add(self.reasoning_output, other.reasoning_output),
        }
    }

    fn merge_snapshot(self, other: Self) -> Self {
        Self {
            input: self.input.max(other.input),
            cached_input: self.cached_input.max(other.cached_input),
            cache_creation: self.cache_creation.max(other.cache_creation),
            output: self.output.max(other.output),
            reasoning_output: self.reasoning_output.max(other.reasoning_output),
        }
    }
}

#[derive(Clone, Copy, Eq, Ord, PartialEq, PartialOrd, Serialize)]
#[serde(rename_all = "snake_case")]
enum Scope {
    Main,
    Subagent,
    Unknown,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Group {
    scope: Scope,
    samples: usize,
    counts: Counts,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UsageReport {
    source: UsageSource,
    input_includes_cache: bool,
    ignored_invalid_records: usize,
    groups: Vec<Group>,
}

#[derive(Default)]
struct CodexAccumulator {
    scopes: HashMap<String, Scope>,
    threads: HashMap<String, Counts>,
}

impl CodexAccumulator {
    fn record(&mut self, event: &Value) {
        let name = event["method"].as_str();
        let params = &event["params"];
        if name == Some("thread/started") {
            let thread = &params["thread"];
            if let Some(id) = thread["id"].as_str() {
                self.scopes
                    .insert(id.into(), codex_scope(&thread["source"]));
            }
            return;
        }
        if name != Some("thread/tokenUsage/updated") {
            return;
        }
        let Some(thread) = params["threadId"].as_str() else {
            return;
        };
        let usage = &params["tokenUsage"]["total"];
        if !usage.is_object() {
            return;
        }
        self.threads.insert(
            thread.into(),
            Counts {
                input: usage["inputTokens"].as_u64(),
                cached_input: usage["cachedInputTokens"].as_u64(),
                cache_creation: None,
                output: usage["outputTokens"].as_u64(),
                reasoning_output: usage["reasoningOutputTokens"].as_u64(),
            },
        );
    }

    fn finish(self) -> Vec<Group> {
        let scopes = self.scopes;
        accumulate(
            self.threads
                .into_iter()
                .map(|(id, counts)| (scopes.get(&id).copied().unwrap_or(Scope::Unknown), counts)),
        )
    }
}

fn codex_scope(value: &Value) -> Scope {
    if value.get("subAgent").is_some() || value.get("sub_agent").is_some() {
        Scope::Subagent
    } else {
        match value.as_str() {
            Some("cli" | "vscode" | "exec" | "appServer") => Scope::Main,
            _ => Scope::Unknown,
        }
    }
}

#[derive(Default)]
struct ClaudeAccumulator(HashMap<(String, String), (Scope, Counts)>);

impl ClaudeAccumulator {
    fn record(&mut self, event: &Value) {
        let (session, id, scope, counts) = if event["type"].as_str() == Some("assistant") {
            let message = &event["message"];
            let Some(id) = message["id"].as_str() else {
                return;
            };
            let data = &message["usage"];
            (
                event["sessionId"].as_str().unwrap_or_default(),
                id,
                match event["isSidechain"].as_bool() {
                    Some(true) => Scope::Subagent,
                    Some(false) => Scope::Main,
                    None => Scope::Unknown,
                },
                Counts {
                    input: data["input_tokens"].as_u64(),
                    cached_input: data["cache_read_input_tokens"].as_u64(),
                    cache_creation: data["cache_creation_input_tokens"].as_u64(),
                    output: data["output_tokens"].as_u64(),
                    reasoning_output: None,
                },
            )
        } else if event["event"].as_str() == Some("claude_code.api_request") {
            let attributes = &event["attributes"];
            let Some(id) = attributes["request_id"].as_str() else {
                return;
            };
            let scope = if attributes["agent_id"].as_str().is_some() {
                Scope::Subagent
            } else if attributes["query_source_safe"].as_str() == Some("repl_main_thread") {
                Scope::Main
            } else {
                Scope::Unknown
            };
            (
                attributes["session.id"].as_str().unwrap_or_default(),
                id,
                scope,
                Counts {
                    input: attributes["input_tokens"].as_u64(),
                    cached_input: attributes["cache_read_tokens"].as_u64(),
                    cache_creation: attributes["cache_creation_tokens"].as_u64(),
                    output: attributes["output_tokens"].as_u64(),
                    reasoning_output: None,
                },
            )
        } else {
            return;
        };
        if counts == Counts::default() {
            return;
        }
        self.0
            .entry((session.into(), id.into()))
            .and_modify(|(known_scope, known)| {
                if *known_scope == Scope::Unknown {
                    *known_scope = scope;
                }
                *known = known.merge_snapshot(counts);
            })
            .or_insert((scope, counts));
    }

    fn finish(self) -> Vec<Group> {
        accumulate(self.0.into_values())
    }
}

fn accumulate(readings: impl Iterator<Item = (Scope, Counts)>) -> Vec<Group> {
    let mut totals = BTreeMap::new();
    for (scope, counts) in readings {
        totals
            .entry(scope)
            .and_modify(|group: &mut Group| {
                group.samples += 1;
                group.counts = group.counts.sum(counts);
            })
            .or_insert(Group {
                scope,
                samples: 1,
                counts,
            });
    }
    totals.into_values().collect()
}

pub fn read_usage(path: &Path, source: UsageSource) -> io::Result<UsageReport> {
    if !std::fs::symlink_metadata(path)?.is_file() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Use a regular local JSONL file.",
        ));
    }
    let file = File::open(path)?;
    let metadata = file.metadata()?;
    if !metadata.is_file() || metadata.len() > FILE_LIMIT {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Use a regular local JSONL file within 64 MiB.",
        ));
    }
    parse_usage(BufReader::new(file.take(FILE_LIMIT)), source)
}

fn parse_usage(mut stream: impl BufRead, source: UsageSource) -> io::Result<UsageReport> {
    let mut codex = CodexAccumulator::default();
    let mut claude = ClaudeAccumulator::default();
    let mut line = Vec::new();
    let mut invalid = 0;
    loop {
        line.clear();
        if (&mut stream)
            .take(LINE_LIMIT)
            .read_until(b'\n', &mut line)?
            == 0
        {
            break;
        }
        if line.len() as u64 == LINE_LIMIT && !line.ends_with(b"\n") {
            stream.skip_until(b'\n')?;
            invalid += 1;
            continue;
        }
        if line.iter().all(|byte| byte.is_ascii_whitespace()) {
            continue;
        }
        let Ok(event) = serde_json::from_slice::<Value>(&line) else {
            invalid += 1;
            continue;
        };
        match source {
            UsageSource::Codex => codex.record(&event),
            UsageSource::Claude => claude.record(&event),
        }
    }
    Ok(UsageReport {
        source,
        input_includes_cache: matches!(source, UsageSource::Codex),
        ignored_invalid_records: invalid,
        groups: match source {
            UsageSource::Codex => codex.finish(),
            UsageSource::Claude => claude.finish(),
        },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codex_uses_latest_cumulative_thread_sample_and_partitions_scopes() {
        let data = br#"{"method":"thread/started","params":{"thread":{"id":"a","source":"cli"}}}
{"method":"thread/started","params":{"thread":{"id":"b","source":{"subAgent":{"thread_spawn":{}}}}}}
{"method":"thread/tokenUsage/updated","params":{"threadId":"a","tokenUsage":{"total":{"inputTokens":3,"cachedInputTokens":1,"outputTokens":2}}}}
{"method":"thread/tokenUsage/updated","params":{"threadId":"a","tokenUsage":{"total":{"inputTokens":7,"cachedInputTokens":4,"outputTokens":2}}}}
{"method":"thread/tokenUsage/updated","params":{"threadId":"b","tokenUsage":{"total":{"inputTokens":2,"outputTokens":2}}}}
"#;
        let report = parse_usage(&data[..], UsageSource::Codex).unwrap();
        assert_eq!(report.groups.len(), 2);
        assert_eq!(report.groups[0].samples, 1);
        assert_eq!(report.groups[0].counts.input, Some(7));
        assert_eq!(report.groups[0].counts.cached_input, Some(4));
        assert_eq!(report.groups[1].counts.cached_input, None);
        assert!(report.input_includes_cache);
    }

    #[test]
    fn claude_deduplicates_message_snapshots_without_leaking_content() {
        let data = br#"{"type":"assistant","sessionId":"s","isSidechain":false,"message":{"id":"one","content":"PRIVATE","usage":{"input_tokens":3,"cache_read_input_tokens":22,"output_tokens":1}}}
{"type":"assistant","sessionId":"s","isSidechain":false,"message":{"id":"one","usage":{"input_tokens":3,"cache_read_input_tokens":22,"output_tokens":4}}}
{"type":"assistant","sessionId":"s","isSidechain":true,"message":{"id":"sub","usage":{"input_tokens":2,"cache_creation_input_tokens":6,"output_tokens":3}}}
not json
"#;
        let report = parse_usage(&data[..], UsageSource::Claude).unwrap();
        assert_eq!(report.groups.len(), 2);
        assert_eq!(report.groups[0].counts.output, Some(4));
        assert_eq!(report.groups[1].counts.cache_creation, Some(6));
        assert_eq!(report.ignored_invalid_records, 1);
        assert!(!report.input_includes_cache);
        assert!(!serde_json::to_string(&report).unwrap().contains("PRIVATE"));
    }
}
