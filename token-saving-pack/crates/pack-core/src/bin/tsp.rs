use std::{
    env,
    ffi::{OsStr, OsString},
    fs::File,
    io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write},
    path::Path,
    process::{Command, ExitCode, Stdio},
};

use pack_core::usage::{UsageSource, read_usage};
use tempfile::NamedTempFile;

#[path = "runtime/devnote.rs"]
mod devnote;
#[path = "runtime/web_fetch.rs"]
mod web_fetch;

const STDOUT_LIMIT: u64 = 8192;
const STDERR_LIMIT: u64 = 4096;
const READ_LIMIT: u64 = 16 * 1024 * 1024;

fn main() -> ExitCode {
    let arguments: Vec<_> = env::args_os().skip(1).collect();
    match dispatch(&arguments) {
        Ok(code) => ExitCode::from(code),
        Err(error) => {
            eprintln!("tsp: {error}");
            ExitCode::from(2)
        }
    }
}

fn dispatch(arguments: &[OsString]) -> io::Result<u8> {
    match arguments {
        [flag] if flag == "--version" => {
            println!("tsp {}", env!("CARGO_PKG_VERSION"));
            Ok(0)
        }
        [run, tool, remaining @ ..] if run == "run" && tool == "git" => run_git(remaining),
        [command] if command == "web-fetch" => web_fetch::run(),
        [command, action, root] if command == "devnote" && action == "prepare" => {
            devnote::prepare(Path::new(root))?;
            Ok(0)
        }
        [command, action, root, candidate] if command == "devnote" && action == "apply" => {
            devnote::apply(Path::new(root), Path::new(candidate))?;
            Ok(0)
        }
        [read, path, first, last] if read == "read" => {
            read_lines(Path::new(path), parse_line(first)?, parse_line(last)?)?;
            Ok(0)
        }
        [usage, source, path] if usage == "usage" => {
            let source = match source.to_str() {
                Some("codex") => UsageSource::Codex,
                Some("claude") => UsageSource::Claude,
                _ => return Err(invalid("usage source must be codex or claude")),
            };
            let report = read_usage(Path::new(path), source)?;
            let mut output = io::stdout().lock();
            serde_json::to_writer_pretty(&mut output, &report)?;
            writeln!(output)?;
            Ok(0)
        }
        _ => Err(invalid(
            "usage: tsp run git {status|diff} ... | tsp read FILE FIRST LAST | tsp usage {codex|claude} FILE | tsp web-fetch < TOPIC | tsp devnote {prepare ROOT|apply ROOT CANDIDATE}",
        )),
    }
}

fn git_arguments(arguments: &[OsString]) -> io::Result<Vec<&OsStr>> {
    const STATUS: &[&str] = &[
        "--short",
        "--branch",
        "-sb",
        "--porcelain",
        "--porcelain=v1",
        "--porcelain=v2",
    ];
    const DIFF: &[&str] = &[
        "--stat",
        "--name-only",
        "--name-status",
        "--check",
        "--cached",
        "--staged",
    ];
    let Some((command, rest)) = arguments.split_first() else {
        return Err(invalid("a Git command is required"));
    };
    let (allowed, disable_external) = match command.to_str() {
        Some("status") => (STATUS, false),
        Some("diff") => (DIFF, true),
        _ => return Err(invalid("use Git directly for this subcommand")),
    };
    let mut result = vec![OsStr::new("--no-pager"), command.as_os_str()];
    if disable_external {
        result.push(OsStr::new("--no-ext-diff"));
    }
    if !rest
        .iter()
        .all(|arg| arg.to_str().is_some_and(|arg| allowed.contains(&arg)))
    {
        return Err(invalid(
            "use Git directly for unsupported options or path arguments",
        ));
    }
    result.extend(rest.iter().map(OsString::as_os_str));
    Ok(result)
}

fn run_git(arguments: &[OsString]) -> io::Result<u8> {
    let arguments = git_arguments(arguments)?;
    let out = NamedTempFile::new()?;
    let err = NamedTempFile::new()?;
    let status = Command::new("git")
        .args(arguments)
        .stdin(Stdio::inherit())
        .stdout(out.reopen()?)
        .stderr(err.reopen()?)
        .status()?;
    emit_capture(out, &mut io::stdout().lock(), STDOUT_LIMIT, false)?;
    emit_capture(err, &mut io::stderr().lock(), STDERR_LIMIT, true)?;
    Ok(exit_code(status))
}

fn exit_code(status: std::process::ExitStatus) -> u8 {
    if let Some(code) = status.code() {
        return code as u8;
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        if let Some(signal) = status.signal() {
            return (128 + signal) as u8;
        }
    }
    1
}

fn emit_capture(
    capture: NamedTempFile,
    output: &mut impl Write,
    limit: u64,
    diagnostics: bool,
) -> io::Result<()> {
    let length = capture.as_file().metadata()?.len();
    let mut reader = capture.reopen()?;
    if length <= limit {
        io::copy(&mut reader, output)?;
        return Ok(());
    }
    let half = limit / 4;
    let (_, raw) = capture.keep().map_err(|error| error.error)?;
    emit_excerpt(&mut reader, output, half, 0, true)?;
    writeln!(
        output,
        "\n[tsp] Output shortened from {length} bytes. Full output: {}",
        raw.display()
    )?;
    if diagnostics {
        emit_diagnostics(File::open(&raw)?, output, limit / 4)?;
    }
    emit_excerpt(&mut reader, output, half, length - half, false)
}

fn emit_excerpt(
    file: &mut File,
    output: &mut impl Write,
    length: u64,
    start: u64,
    head: bool,
) -> io::Result<()> {
    file.seek(SeekFrom::Start(start))?;
    let mut bytes = Vec::new();
    file.take(length).read_to_end(&mut bytes)?;
    let text = if head {
        bytes
            .iter()
            .rposition(|byte| *byte == b'\n')
            .map_or(bytes.as_slice(), |end| &bytes[..=end])
    } else {
        bytes
            .iter()
            .position(|byte| *byte == b'\n')
            .map_or(bytes.as_slice(), |begin| &bytes[begin + 1..])
    };
    output.write_all(String::from_utf8_lossy(text).as_bytes())
}

fn emit_diagnostics(file: File, output: &mut impl Write, mut remaining: u64) -> io::Result<()> {
    let mut reader = BufReader::new(file.take(READ_LIMIT));
    let mut candidate = Vec::new();
    while remaining > 0 {
        candidate.clear();
        let bytes = (&mut reader).take(1024).read_until(b'\n', &mut candidate)?;
        if bytes == 0 {
            break;
        }
        let complete_line = candidate.last() == Some(&b'\n');
        let line = String::from_utf8_lossy(&candidate);
        let lower = line.trim_start().to_ascii_lowercase();
        if lower.starts_with("error") || lower.starts_with("fatal") || lower.starts_with("warning")
        {
            let mut selected = line.trim_end().len().min(remaining as usize);
            while !line.is_char_boundary(selected) {
                selected -= 1;
            }
            if selected == 0 {
                break;
            }
            writeln!(output, "{}", &line[..selected])?;
            remaining = remaining.saturating_sub(selected as u64 + 1);
        }
        if !complete_line {
            reader.skip_until(b'\n')?;
        }
    }
    Ok(())
}

fn parse_line(argument: &OsStr) -> io::Result<usize> {
    argument
        .to_str()
        .and_then(|argument| argument.parse().ok())
        .filter(|line| *line > 0)
        .ok_or_else(|| invalid("line numbers are positive integers"))
}

fn read_lines(path: &Path, first: usize, last: usize) -> io::Result<()> {
    if last < first || last - first >= 240 {
        return Err(invalid("select an ascending range of at most 240 lines"));
    }
    let file = File::open(path)?;
    if !file.metadata()?.is_file() {
        return Err(invalid("select a regular text file"));
    }
    let mut reader = BufReader::new(file.take(READ_LIMIT));
    let mut line = Vec::new();
    let mut remaining = STDOUT_LIMIT;
    let mut output = io::stdout().lock();
    for number in 1..=last {
        line.clear();
        let read = (&mut reader).take(2049).read_until(b'\n', &mut line)?;
        if read == 0 {
            break;
        }
        let clipped = !line.ends_with(b"\n") && line.len() == 2049;
        if number >= first {
            let value = String::from_utf8_lossy(&line);
            let value = value.trim_end_matches(['\r', '\n']);
            let size = value.len() as u64 + 30;
            if size > remaining {
                writeln!(
                    output,
                    "[tsp] Output limit reached. Continue at line {number}."
                )?;
                break;
            }
            writeln!(
                output,
                "{number}: {value}{}",
                if clipped { " [line clipped]" } else { "" }
            )?;
            remaining -= size;
        }
        if clipped {
            reader.skip_until(b'\n')?;
        }
    }
    Ok(())
}

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(words: &[&str]) -> Vec<OsString> {
        words.iter().map(OsString::from).collect()
    }

    #[test]
    fn only_wraps_allowlisted_git_invocations() {
        assert!(git_arguments(&args(&["status", "--short"])).is_ok());
        assert!(git_arguments(&args(&["diff", "--cached", "--check"])).is_ok());
        for words in [
            &["status", "--short", "--", "file"][..],
            &["diff", "--ext-diff"],
            &["-c", "core.fsmonitor=/tmp/command", "status"],
            &["reset", "--hard"],
        ] {
            assert!(git_arguments(&args(words)).is_err());
        }
    }

    #[test]
    fn excerpts_leave_small_output_byte_exact_and_keep_full_large_log() {
        let mut small = NamedTempFile::new().unwrap();
        let original = b"text\r\nwith \xff\n";
        small.write_all(original).unwrap();
        let mut actual = vec![];
        emit_capture(small, &mut actual, 100, false).unwrap();
        assert_eq!(actual, original);

        let mut large = NamedTempFile::new().unwrap();
        let path = large.path().to_owned();
        let bytes = b"first\n"
            .repeat(2048)
            .into_iter()
            .chain(b"fatal: useful diagnostic\n".iter().copied())
            .chain(b"text\n".repeat(2048))
            .chain(b"last\n".iter().copied())
            .collect::<Vec<_>>();
        large.write_all(&bytes).unwrap();
        let mut actual = vec![];
        emit_capture(large, &mut actual, STDERR_LIMIT, true).unwrap();
        let actual = String::from_utf8(actual).unwrap();
        assert!(actual.len() < STDERR_LIMIT as usize);
        assert!(actual.contains("fatal: useful diagnostic"));
        assert!(actual.ends_with("last\n"));
        assert_eq!(std::fs::read(&path).unwrap(), bytes);
        std::fs::remove_file(path).unwrap();
    }
}
