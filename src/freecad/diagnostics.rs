use std::{
    collections::VecDeque,
    fs::File,
    io::{Read, Seek, SeekFrom},
    path::{Path, PathBuf},
};

use anyhow::{Context, Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

const SCAN_BYTES: u64 = 128 * 1024;
const MESSAGE_CHARS: usize = 1024;

#[derive(PartialEq, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Level {
    Error,
    Warning,
    Message,
    Log,
}

#[derive(Serialize, JsonSchema)]
struct Diagnostic {
    level: Level,
    message: String,
    occurrences: usize,
}

#[derive(Serialize, JsonSchema)]
pub(crate) struct FreeCadDiagnostics {
    logging_enabled: bool,
    truncated: bool,
    entries: Vec<Diagnostic>,
}

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadDiagnostics {
    #[schemars(
        range(min = 1, max = 100),
        description = "Maximum number of recent entries to return. Defaults to 30."
    )]
    limit: Option<usize>,
    #[serde(default)]
    #[schemars(description = "Include informational messages and native debug log entries.")]
    include_info: bool,
}

pub(super) async fn read(
    path: Option<PathBuf>,
    args: ReadDiagnostics,
) -> Result<FreeCadDiagnostics> {
    let limit = args.limit.unwrap_or(30);
    ensure!(
        (1..=100).contains(&limit),
        "use a diagnostics limit between 1 and 100"
    );
    let Some(path) = path else {
        return Ok(FreeCadDiagnostics {
            logging_enabled: false,
            truncated: false,
            entries: Vec::new(),
        });
    };
    tokio::task::spawn_blocking(move || read_tail(&path, limit, args.include_info))
        .await
        .context("FreeCAD diagnostics reader failed")?
}

fn read_tail(path: &Path, limit: usize, include_info: bool) -> Result<FreeCadDiagnostics> {
    ensure!(
        path.is_absolute(),
        "the native FreeCAD log must use an absolute path"
    );
    let metadata = path.metadata().context("could not stat the FreeCAD log")?;
    ensure!(metadata.is_file(), "the FreeCAD log is not a regular file");
    let mut file = File::open(path).context("could not open the FreeCAD log")?;
    let size = file.metadata()?.len();
    let offset = size.saturating_sub(SCAN_BYTES);
    file.seek(SeekFrom::Start(offset))?;
    let mut bytes = Vec::new();
    file.take(SCAN_BYTES).read_to_end(&mut bytes)?;
    let text = String::from_utf8_lossy(&bytes);
    Ok(parse_tail(&text, offset > 0, limit, include_info))
}

fn parse_tail(text: &str, partial: bool, limit: usize, include_info: bool) -> FreeCadDiagnostics {
    let mut entries = VecDeque::<Diagnostic>::new();
    let mut truncated = partial;
    let mut lines = text.lines();
    if partial {
        lines.next();
    }
    let mut append = false;
    for line in lines {
        let line = line.trim();
        let record = line.split_once(':').and_then(|(prefix, message)| {
            let level = match prefix {
                "Err" => Level::Error,
                "Wrn" | "Warn" | "Warning" => Level::Warning,
                "Msg" => Level::Message,
                "Log" => Level::Log,
                _ => return None,
            };
            Some((level, message.trim()))
        });
        if let Some((level, message)) = record {
            append = include_info || matches!(level, Level::Error | Level::Warning);
            if append {
                if let Some(entry) = entries.back_mut()
                    && entry.level == level
                    && entry.message == message
                {
                    entry.occurrences += 1;
                    continue;
                }
                if entries.len() == limit {
                    entries.pop_front();
                    truncated = true;
                }
                truncated |= message.chars().count() > MESSAGE_CHARS;
                entries.push_back(Diagnostic {
                    level,
                    message: message.chars().take(MESSAGE_CHARS).collect(),
                    occurrences: 1,
                });
            }
        } else if append
            && !line.is_empty()
            && let Some(entry) = entries.back_mut()
        {
            let remaining = MESSAGE_CHARS.saturating_sub(entry.message.chars().count() + 1);
            if remaining > 0 {
                entry.message.push('\n');
                entry.message.extend(line.chars().take(remaining));
            }
            truncated |= line.chars().count() > remaining;
        }
    }
    FreeCadDiagnostics {
        logging_enabled: true,
        truncated,
        entries: entries.into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn excludes_partial_and_informational_lines_and_bounds_diagnostics() {
        let input = "Err: partial record\r\nWrn: old warning\r\nMsg: ignored\r\nErr: latest failure\r\n    native traceback\r\nLog: next operation\r\n";
        let result = parse_tail(input, true, 1, false);
        assert!(result.logging_enabled && result.truncated);
        assert_eq!(result.entries.len(), 1);
        assert_eq!(
            result.entries[0].message,
            "latest failure\nnative traceback"
        );
        assert_eq!(parse_tail(input, false, 10, true).entries.len(), 5);
    }

    #[test]
    fn groups_repeated_warnings_without_displacing_a_preceding_error() {
        let input =
            "Err: lost reference\nWrn: hasher mismatch\nLog: recompute\nWrn: hasher mismatch\n";
        let result = parse_tail(input, false, 2, false);
        assert!(!result.truncated);
        assert_eq!(result.entries[0].message, "lost reference");
        assert_eq!(result.entries[1].occurrences, 2);
    }
}
