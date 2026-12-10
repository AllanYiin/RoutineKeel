use std::ops::Range;

use pack_core::HostId;
use serde::de::IgnoredAny;
use serde_json::Value;
use toml_edit::{DocumentMut, Item, value};

#[derive(Debug, Eq, PartialEq)]
pub(crate) enum ConfigEditError {
    InvalidDocument,
    DuplicateProperty,
}

pub(crate) fn edit_budget(
    host: HostId,
    key: &str,
    source: Option<&[u8]>,
    amount: Option<i64>,
) -> Result<Vec<u8>, ConfigEditError> {
    let default = match host {
        HostId::Codex => "",
        HostId::ClaudeCode => "{}\n",
    };
    let bytes = source.unwrap_or(default.as_bytes());
    let bom = bytes.starts_with(b"\xef\xbb\xbf");
    let text = std::str::from_utf8(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes))
        .map_err(|_| ConfigEditError::InvalidDocument)?;
    let edited = match host {
        HostId::Codex => edit_codex(text, key, amount)?,
        HostId::ClaudeCode => edit_claude(text, key, amount)?,
    };

    if bom {
        let mut result = b"\xef\xbb\xbf".to_vec();
        result.extend_from_slice(edited.as_bytes());
        Ok(result)
    } else {
        Ok(edited.into_bytes())
    }
}

fn edit_codex(text: &str, key: &str, amount: Option<i64>) -> Result<String, ConfigEditError> {
    let mut doc = text
        .parse::<DocumentMut>()
        .map_err(|_| ConfigEditError::InvalidDocument)?;
    if let Some(number) = amount {
        if let Some(existing) = doc.as_table_mut().get_mut(key) {
            let mut updated = value(number);
            if let (Some(before), Item::Value(after)) = (existing.as_value(), &mut updated) {
                *after.decor_mut() = before.decor().clone();
            }
            *existing = updated;
        } else {
            doc.as_table_mut().insert(key, value(number));
        }
    } else {
        doc.as_table_mut().remove(key);
    }
    let output = doc.to_string();
    if text.contains("\r\n") && !text.replace("\r\n", "").contains('\n') {
        Ok(output.replace("\r\n", "\n").replace('\n', "\r\n"))
    } else {
        Ok(output)
    }
}

fn edit_claude(text: &str, key: &str, amount: Option<i64>) -> Result<String, ConfigEditError> {
    let root_index = skip_space(text, 0);
    let root = inspect_object(text, root_index, "env")?;
    let Some(env) = root.selected else {
        let Some(amount) = amount else {
            return Ok(text.to_owned());
        };
        return Ok(root.add_property(text, &format!(r#""env": {{"{key}": "{amount}"}}"#)));
    };

    let env = inspect_object(text, env.value.start, key)?;
    match (env.selected.clone(), amount) {
        (Some(property), Some(value)) => {
            Ok(replace(text, property.value, &format!(r#""{value}""#)))
        }
        (Some(property), None) => Ok(replace(text, property.deletion(), "")),
        (None, Some(value)) => Ok(env.add_property(text, &format!(r#""{key}": "{value}""#))),
        (None, None) => Ok(text.to_owned()),
    }
}

#[derive(Clone)]
struct Property {
    key_start: usize,
    value: Range<usize>,
    previous_comma: Option<usize>,
    next_comma: Option<usize>,
}

impl Property {
    fn deletion(&self) -> Range<usize> {
        if let Some(comma) = self.next_comma {
            self.key_start..comma + 1
        } else {
            self.previous_comma.unwrap_or(self.key_start)..self.value.end
        }
    }
}

struct Object {
    open: usize,
    first: usize,
    has_properties: bool,
    selected: Option<Property>,
}

impl Object {
    fn add_property(&self, text: &str, pair: &str) -> String {
        if self.has_properties {
            let original_spacing = &text[self.open + 1..self.first];
            let spacing = if original_spacing.is_empty() {
                " "
            } else {
                original_spacing
            };
            replace(text, self.first..self.first, &format!("{pair},{spacing}"))
        } else {
            replace(text, self.first..self.first, pair)
        }
    }
}

fn inspect_object(text: &str, start: usize, key: &str) -> Result<Object, ConfigEditError> {
    if text.as_bytes().get(start) != Some(&b'{') {
        return Err(ConfigEditError::InvalidDocument);
    }
    if start == skip_space(text, 0) {
        let root: Value =
            serde_json::from_str(text).map_err(|_| ConfigEditError::InvalidDocument)?;
        if !root.is_object() {
            return Err(ConfigEditError::InvalidDocument);
        }
    }
    let first = skip_space(text, start + 1);
    let mut current = first;
    let mut selected = None;
    let mut previous_comma = None;
    while text.as_bytes().get(current) != Some(&b'}') {
        let (name, key_end) = next_json::<String>(text, current)?;
        let colon = skip_space(text, key_end);
        if text.as_bytes().get(colon) != Some(&b':') {
            return Err(ConfigEditError::InvalidDocument);
        }
        let value_start = skip_space(text, colon + 1);
        let (_, value_end) = next_json::<IgnoredAny>(text, value_start)?;
        let delimiter = skip_space(text, value_end);
        let next_comma = match text.as_bytes().get(delimiter) {
            Some(b',') => Some(delimiter),
            Some(b'}') => None,
            _ => return Err(ConfigEditError::InvalidDocument),
        };
        if name == key {
            if selected.is_some() {
                return Err(ConfigEditError::DuplicateProperty);
            }
            selected = Some(Property {
                key_start: current,
                value: value_start..value_end,
                previous_comma,
                next_comma,
            });
        }
        previous_comma = next_comma;
        current = next_comma.map_or(delimiter, |comma| skip_space(text, comma + 1));
    }
    Ok(Object {
        open: start,
        first,
        has_properties: first != current || selected.is_some(),
        selected,
    })
}

fn next_json<T: serde::de::DeserializeOwned>(
    text: &str,
    start: usize,
) -> Result<(T, usize), ConfigEditError> {
    let mut values = serde_json::Deserializer::from_str(&text[start..]).into_iter::<T>();
    let value = values
        .next()
        .ok_or(ConfigEditError::InvalidDocument)?
        .map_err(|_| ConfigEditError::InvalidDocument)?;
    Ok((value, start + values.byte_offset()))
}

fn skip_space(text: &str, start: usize) -> usize {
    text.as_bytes()
        .iter()
        .enumerate()
        .skip(start)
        .find_map(|(i, byte)| (!matches!(byte, b' ' | b'\n' | b'\r' | b'\t')).then_some(i))
        .unwrap_or(text.len())
}

fn replace(text: &str, range: Range<usize>, value: &str) -> String {
    let mut output = text.to_owned();
    output.replace_range(range, value);
    output
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn codex_adds_top_level_budget_and_preserves_hook_table_and_windows_newline() {
        let prior = b"# user comment\r\n[mcp_servers.other]\r\ncommand = 'private-tool'\r\n";
        let edited = edit_budget(
            HostId::Codex,
            "tool_output_token_limit",
            Some(prior),
            Some(2048),
        )
        .unwrap();
        let edited = std::str::from_utf8(&edited).unwrap();
        assert!(edited.contains("tool_output_token_limit = 2048\r\n"));
        assert!(edited.contains("[mcp_servers.other]\r\ncommand = 'private-tool'\r\n"));
        assert!(!edited.replace("\r\n", "").contains('\n'));
        let parsed: DocumentMut = edited.parse().unwrap();
        assert_eq!(parsed["tool_output_token_limit"].as_integer(), Some(2048));
    }

    #[test]
    fn claude_only_replaces_target_value_and_preserves_unknown_bytes() {
        let prior = b"{\r\n  \"env\" : { \"MAX_MCP_OUTPUT_TOKENS\" : \"9000\", \"SECRET\" : \"abc\" },\r\n  \"hooks\": { \"PreToolUse\": [] }\r\n}\r\n";
        let edited = edit_budget(
            HostId::ClaudeCode,
            "MAX_MCP_OUTPUT_TOKENS",
            Some(prior),
            Some(6000),
        )
        .unwrap();
        assert_eq!(
            std::str::from_utf8(&edited).unwrap(),
            std::str::from_utf8(prior)
                .unwrap()
                .replace("\"9000\"", "\"6000\"")
        );
    }

    #[test]
    fn claude_adds_and_removes_with_first_middle_last_and_only_property() {
        for input in [
            r#"{"env":{"MAX_MCP_OUTPUT_TOKENS":"1000","EXISTING":"text"}}"#,
            r#"{"env":{"X":"0","MAX_MCP_OUTPUT_TOKENS":"1000","EXISTING":"text"}}"#,
            r#"{"env":{"EXISTING":"text","MAX_MCP_OUTPUT_TOKENS":"1000"}}"#,
            r#"{"env":{"MAX_MCP_OUTPUT_TOKENS":"1000"}}"#,
            r#"{"env":{},"hooks":{"PreToolUse":[]}}"#,
            r#"{"hooks":{"PreToolUse":[]}}"#,
        ] {
            let before: Value = serde_json::from_str(input).unwrap();
            let added = edit_budget(
                HostId::ClaudeCode,
                "MAX_MCP_OUTPUT_TOKENS",
                Some(input.as_bytes()),
                Some(6000),
            )
            .unwrap();
            let during: Value = serde_json::from_slice(&added).unwrap();
            assert_eq!(during["env"]["MAX_MCP_OUTPUT_TOKENS"], "6000");
            let removed = edit_budget(
                HostId::ClaudeCode,
                "MAX_MCP_OUTPUT_TOKENS",
                Some(&added),
                None,
            )
            .unwrap();
            let actual: Value = serde_json::from_slice(&removed).unwrap();
            assert_eq!(actual["env"]["EXISTING"], before["env"]["EXISTING"]);
            assert_eq!(actual["hooks"], before["hooks"]);
            assert_eq!(actual["env"]["MAX_MCP_OUTPUT_TOKENS"], Value::Null);
        }
    }

    #[test]
    fn refuses_ambiguous_json_object_members() {
        let duplicate = br#"{"env":{"MAX_MCP_OUTPUT_TOKENS":"10","MAX_MCP_OUTPUT_TOKENS":"20"}}"#;
        assert_eq!(
            edit_budget(
                HostId::ClaudeCode,
                "MAX_MCP_OUTPUT_TOKENS",
                Some(duplicate),
                Some(6000)
            ),
            Err(ConfigEditError::DuplicateProperty)
        );
    }
}
