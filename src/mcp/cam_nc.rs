use std::collections::BTreeSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct InspectCamNc {
    #[schemars(
        description = "Inline NC text or a block to inspect. Cadela does not execute this input."
    )]
    program: String,
}

#[derive(Serialize, JsonSchema)]
pub(super) struct NcReport {
    blocks: usize,
    codes: BTreeSet<String>,
    unsupported_blocks: usize,
    motion_blocks: usize,
    rotary_axes: BTreeSet<char>,
    units: BTreeSet<&'static str>,
    work_offsets: BTreeSet<String>,
    findings: Vec<Finding>,
}

#[derive(Serialize, JsonSchema)]
struct Finding {
    line: usize,
    message: String,
}

struct Block {
    codes: Vec<String>,
    words: BTreeSet<u8>,
    feed: Option<f64>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Motion {
    RapidOrCycle,
    Linear,
    Arc,
    Cancel,
}

fn motion_code(code: &str) -> Option<Motion> {
    match code {
        "G0" | "G38.2" | "G73" | "G74" | "G81" | "G82" | "G83" | "G84" | "G85" => {
            Some(Motion::RapidOrCycle)
        }
        "G1" => Some(Motion::Linear),
        "G2" | "G3" => Some(Motion::Arc),
        "G80" => Some(Motion::Cancel),
        _ => None,
    }
}

fn modal_group(code: &str) -> Option<&'static str> {
    match code {
        "G17" | "G18" | "G19" => Some("plane"),
        "G20" | "G21" => Some("units"),
        "G54" | "G55" | "G56" | "G57" | "G58" | "G59" => Some("work offset"),
        "G90" | "G91" => Some("distance mode"),
        "G90.1" | "G91.1" => Some("arc distance mode"),
        "G93" | "G94" => Some("feed mode"),
        "G98" | "G99" => Some("retract mode"),
        _ if motion_code(code).is_some() => Some("motion"),
        _ => None,
    }
}

pub(super) fn inspect(args: InspectCamNc) -> Result<NcReport> {
    ensure!(
        args.program.len() <= 256 * 1024,
        "use at most 256 KiB of NC text"
    );
    ensure!(!args.program.trim().is_empty(), "supply some NC text");
    let mut report = NcReport {
        blocks: 0,
        codes: BTreeSet::new(),
        unsupported_blocks: 0,
        motion_blocks: 0,
        rotary_axes: BTreeSet::new(),
        units: BTreeSet::new(),
        work_offsets: BTreeSet::new(),
        findings: Vec::new(),
    };
    let mut inverse_time = None;
    let mut motion = None;
    for (index, line) in args.program.lines().enumerate() {
        match parse_block(line) {
            Ok(Some(block)) => {
                report.blocks += 1;
                for code in &block.codes {
                    match code.as_str() {
                        "G20" => {
                            report.units.insert("inch");
                        }
                        "G21" => {
                            report.units.insert("mm");
                        }
                        "G54" | "G55" | "G56" | "G57" | "G58" | "G59" => {
                            report.work_offsets.insert(code.clone());
                        }
                        "G93" => inverse_time = Some(true),
                        "G94" => inverse_time = Some(false),
                        _ => {
                            if let Some(mode) = motion_code(code) {
                                motion = (mode != Motion::Cancel).then_some(mode);
                            }
                        }
                    }
                }
                report.rotary_axes.extend(
                    b"ABC"
                        .iter()
                        .filter(|axis| block.words.contains(axis))
                        .map(|&axis| char::from(axis)),
                );
                let movement = motion.is_some()
                    && (b"XYZABC".iter().any(|axis| block.words.contains(axis))
                        || (motion == Some(Motion::Arc)
                            && b"IJKR".iter().any(|axis| block.words.contains(axis))));
                if movement {
                    report.motion_blocks += 1;
                    if inverse_time == Some(true)
                        && matches!(motion, Some(Motion::Linear | Motion::Arc))
                        && block.feed.is_none_or(|value| value <= 0.0)
                        && report.findings.len() < 50
                    {
                        report.findings.push(Finding { line: index + 1,
                            message: "An inverse-time cutting move requires a positive F word in the block.".into() });
                    }
                }
                if block
                    .codes
                    .iter()
                    .any(|code| matches!(code.as_str(), "M2" | "M30"))
                {
                    motion = None;
                    inverse_time = None;
                }
                report.codes.extend(block.codes);
            }
            Ok(None) => (),
            Err(message) => {
                report.unsupported_blocks += 1;
                motion = None;
                inverse_time = None;
                if report.findings.len() < 50 {
                    report.findings.push(Finding {
                        line: index + 1,
                        message,
                    });
                }
            }
        }
    }
    Ok(report)
}

fn parse_block(line: &str) -> Result<Option<Block>, String> {
    let mut block = String::new();
    let mut start_comment = None;
    for (index, ch) in line.char_indices() {
        match ch {
            '(' if start_comment.is_none() => start_comment = Some(index + 1),
            ')' if start_comment.is_some() => {
                if let Some(start) = start_comment.take() {
                    let comment = line[start..index].trim_start().to_ascii_uppercase();
                    let directive = comment
                        .split(|ch: char| !ch.is_ascii_alphanumeric())
                        .next()
                        .unwrap_or_default();
                    if matches!(
                        directive,
                        "PROBEOPEN"
                            | "PROBECLOSE"
                            | "LOG"
                            | "LOGOPEN"
                            | "LOGAPPEND"
                            | "LOGCLOSE"
                            | "MSG"
                            | "DEBUG"
                            | "PRINT"
                    ) {
                        return Err(format!(
                            "active controller comment {directive} requires separate review"
                        ));
                    }
                }
                block.push(' ');
            }
            ';' if start_comment.is_none() => break,
            '(' | ')' => return Err("unbalanced or nested NC comment".into()),
            _ if start_comment.is_none() => block.push(ch),
            _ => (),
        }
    }
    if start_comment.is_some() {
        return Err("unterminated NC comment".into());
    }
    let mut words = block.trim();
    if words.is_empty() || words == "%" {
        return Ok(None);
    }
    let mut codes = Vec::new();
    let mut values = BTreeSet::new();
    let mut groups = BTreeSet::new();
    let mut feed = None;
    while let Some(letter) = words.as_bytes().first().copied() {
        let letter = letter.to_ascii_uppercase();
        if !matches!(
            letter,
            b'G' | b'M'
                | b'N'
                | b'X'
                | b'Y'
                | b'Z'
                | b'A'
                | b'B'
                | b'C'
                | b'I'
                | b'J'
                | b'K'
                | b'R'
                | b'Q'
                | b'P'
                | b'L'
                | b'T'
                | b'H'
                | b'D'
                | b'F'
                | b'S'
        ) {
            return Err("unsupported NC word or executable expression".into());
        }
        let value = words[1..].trim_start();
        let end = value
            .bytes()
            .take_while(|byte| matches!(byte, b'+' | b'-' | b'.' | b'0'..=b'9'))
            .count();
        let number = value[..end]
            .parse::<f64>()
            .map_err(|_| format!("missing or malformed value for {}", char::from(letter)))?;
        if number.abs() > 1e9 {
            return Err("NC word value is outside the supported numeric range".into());
        }
        if matches!(letter, b'G' | b'M') {
            let code = format!("{}{number}", char::from(letter));
            if !matches!(
                code.as_str(),
                "G0" | "G1"
                    | "G2"
                    | "G3"
                    | "G4"
                    | "G17"
                    | "G20"
                    | "G21"
                    | "G38.2"
                    | "G40"
                    | "G43"
                    | "G49"
                    | "G53"
                    | "G54"
                    | "G55"
                    | "G56"
                    | "G57"
                    | "G58"
                    | "G59"
                    | "G61"
                    | "G64"
                    | "G73"
                    | "G74"
                    | "G80"
                    | "G81"
                    | "G82"
                    | "G83"
                    | "G84"
                    | "G85"
                    | "G90"
                    | "G90.1"
                    | "G91"
                    | "G91.1"
                    | "G93"
                    | "G94"
                    | "G98"
                    | "G99"
                    | "M0"
                    | "M1"
                    | "M2"
                    | "M3"
                    | "M4"
                    | "M5"
                    | "M6"
                    | "M7"
                    | "M8"
                    | "M9"
                    | "M30"
            ) {
                return Err(format!("{code} is outside the supported NC subset"));
            }
            if let Some(group) = modal_group(&code)
                && !groups.insert(group)
            {
                return Err(format!("conflicting NC words in the {group} modal group"));
            }
            codes.push(code);
        } else if !values.insert(letter) {
            return Err(format!("repeated {} word", char::from(letter)));
        }
        if letter == b'F' {
            feed = Some(number);
        }
        words = value[end..].trim_start();
    }
    Ok(Some(Block {
        codes,
        words: values,
        feed,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inspects_packed_words_and_rejects_controller_expressions() {
        let report = inspect(InspectCamNc {
            program: "(Mill)\nN10g01x2.5Y-3F50\nM100\nG1 X[#12]\nG0 X1 X2\nM02\n(PROBEOPEN probe.txt)\nG0 U30".into(),
        })
        .unwrap();
        assert_eq!(report.blocks, 2);
        assert_eq!(report.codes, ["G1".into(), "M2".into()].into());
        assert_eq!(
            report
                .findings
                .iter()
                .map(|finding| finding.line)
                .collect::<Vec<_>>(),
            [3, 4, 5, 7, 8]
        );
    }

    #[test]
    fn inspects_indexed_and_continuous_rotary_codes() {
        let report = inspect(InspectCamNc {
            program: "G53 G0 Z60\nG0 A90 B20 C-45\nG93\nG1 X2 A-0 F1.5\nG94 F100\n".into(),
        })
        .unwrap();
        assert_eq!(report.blocks, 5);
        assert_eq!(report.unsupported_blocks, 0);
        assert_eq!(report.rotary_axes, ['A', 'B', 'C'].into());
        assert_eq!(report.motion_blocks, 3);
    }

    #[test]
    fn checks_inverse_time_feed_on_modal_motion_blocks() {
        let report = inspect(InspectCamNc {
            program: "G21 G55 G90\nG93\nG1 A4 F2\nA8\nA12 F0\nG94\nA16 F40".into(),
        })
        .unwrap();
        assert_eq!(report.units, ["mm"].into());
        assert_eq!(report.work_offsets, ["G55".into()].into());
        assert_eq!(
            report
                .findings
                .iter()
                .map(|finding| finding.line)
                .collect::<Vec<_>>(),
            [4, 5]
        );
    }

    #[test]
    fn rejects_modal_conflicts_and_resumes_checks_only_with_known_state() {
        let report = inspect(InspectCamNc {
            program: "G93 G1 X1 F2\nG94 G93 X2\nX3\nG93 G1 X4\nG0 G1 X5".into(),
        })
        .unwrap();
        assert_eq!(report.unsupported_blocks, 2);
        assert_eq!(report.motion_blocks, 2);
        assert_eq!(
            report
                .findings
                .iter()
                .map(|finding| finding.line)
                .collect::<Vec<_>>(),
            [2, 4, 5]
        );
    }
}
