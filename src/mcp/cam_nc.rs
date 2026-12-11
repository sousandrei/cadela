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
    findings: Vec<Finding>,
}

#[derive(Serialize, JsonSchema)]
struct Finding {
    line: usize,
    message: String,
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
        findings: Vec::new(),
    };
    for (index, line) in args.program.lines().enumerate() {
        match parse_block(line) {
            Ok(Some(codes)) => {
                report.blocks += 1;
                report.codes.extend(codes);
            }
            Ok(None) => (),
            Err(message) => {
                report.unsupported_blocks += 1;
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

fn parse_block(line: &str) -> Result<Option<Vec<String>>, String> {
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
            codes.push(code);
        } else if !values.insert(letter) {
            return Err(format!("repeated {} word", char::from(letter)));
        }
        words = value[end..].trim_start();
    }
    Ok(Some(codes))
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
    }
}
