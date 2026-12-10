use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{Command, part_design::BodyAxis, positive_dimension, validation};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct LoftProfiles {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(
        length(min = 2, max = 12),
        description = "Closed sketch IDs in section order, including the first profile."
    )]
    profile_ids: Vec<String>,
    #[serde(default)]
    subtractive: bool,
    #[serde(default)]
    ruled: bool,
    #[schemars(
        length(min = 1),
        description = "Existing loft of the same kind to update or repair in place."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    feature_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SweepProfile {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    profile_id: String,
    #[schemars(
        length(min = 1),
        description = "Sketch containing a single connected path wire."
    )]
    path_id: String,
    #[schemars(
        length(min = 1),
        description = "Optional second path sketch to orient the sections using FreeCAD's auxiliary spine mode."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    guide_id: Option<String>,
    #[serde(default)]
    #[schemars(
        length(max = 11),
        description = "Additional closed section sketches in sweep order."
    )]
    section_ids: Vec<String>,
    #[serde(default)]
    subtractive: bool,
    #[schemars(
        length(min = 1),
        description = "Existing pipe of the same kind to update or repair in place."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    feature_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ShellThickness {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(
        length(min = 1, max = 16),
        description = "Numbered faces to remove to open the shell."
    )]
    faces: Vec<String>,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    thickness_mm: f64,
    #[serde(default)]
    outward: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    feature_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct DraftFaces {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(length(min = 1, max = 16), description = "Numbered faces to taper.")]
    faces: Vec<String>,
    #[schemars(
        pattern("^Face[1-9][0-9]{0,8}$"),
        description = "Planar face on the same base that remains fixed."
    )]
    neutral_face: String,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension, range(max = 90))]
    angle_deg: f64,
    #[serde(default)]
    reversed: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    feature_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum PatternStep {
    Linear {
        axis: BodyAxis,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        spacing_mm: f64,
        #[schemars(range(min = 2, max = 100))]
        occurrences: u32,
        #[serde(default)]
        reversed: bool,
    },
    Polar {
        axis: BodyAxis,
        #[serde(deserialize_with = "validation::sweep_angle")]
        #[schemars(transform = positive_dimension, range(max = 360))]
        angle_deg: f64,
        #[schemars(range(min = 2, max = 100))]
        occurrences: u32,
        #[serde(default)]
        reversed: bool,
    },
    Mirror {
        plane: OriginPlane,
    },
    Scale {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        factor: f64,
        #[schemars(range(min = 2, max = 100))]
        occurrences: u32,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum OriginPlane {
    Xy,
    Xz,
    Yz,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MultiTransform {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    feature_id: String,
    #[schemars(length(min = 2, max = 4))]
    steps: Vec<PatternStep>,
}

impl MultiTransform {
    pub(crate) fn requires_part_design_revision(&self) -> bool {
        self.steps
            .iter()
            .any(|step| matches!(step, PatternStep::Mirror { .. } | PatternStep::Scale { .. }))
    }
}

fn distinct_ids<'a>(ids: impl IntoIterator<Item = &'a str>) -> Result<()> {
    let mut seen = HashSet::new();
    ensure!(
        ids.into_iter()
            .all(|id| validation::valid_id(id) && seen.insert(id)),
        "references must be nonempty and distinct"
    );
    Ok(())
}

fn face_name(name: &str) -> bool {
    name.strip_prefix("Face").is_some_and(|number| {
        (1..=9).contains(&number.len())
            && !number.starts_with('0')
            && number.bytes().all(|byte| byte.is_ascii_digit())
    })
}

pub(super) fn validate_faces(faces: &[String]) -> Result<()> {
    ensure!(
        (1..=16).contains(&faces.len()) && faces.iter().all(|face| face_name(face)),
        "supply 1 to 16 numbered face names"
    );
    distinct_ids(faces.iter().map(String::as_str))
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let (document, body, feature) = match command {
        Command::LoftProfiles(args) => {
            ensure!(
                (2..=12).contains(&args.profile_ids.len()),
                "supply 2 to 12 loft profiles"
            );
            distinct_ids(
                args.profile_ids
                    .iter()
                    .map(String::as_str)
                    .chain(args.feature_id.as_deref()),
            )?;
            (&args.document_id, &args.body_id, args.feature_id.as_deref())
        }
        Command::SweepProfile(args) => {
            ensure!(
                args.section_ids.len() <= 11,
                "supply at most 11 additional sweep sections"
            );
            distinct_ids(
                [args.profile_id.as_str(), &args.path_id]
                    .into_iter()
                    .chain(args.section_ids.iter().map(String::as_str))
                    .chain(args.guide_id.as_deref())
                    .chain(args.feature_id.as_deref()),
            )?;
            (&args.document_id, &args.body_id, args.feature_id.as_deref())
        }
        Command::ShellThickness(args) => {
            validate_faces(&args.faces)?;
            distinct_ids(std::iter::once(args.base_id.as_str()).chain(args.feature_id.as_deref()))?;
            (&args.document_id, &args.body_id, args.feature_id.as_deref())
        }
        Command::DraftFaces(args) => {
            validate_faces(&args.faces)?;
            distinct_ids(std::iter::once(args.base_id.as_str()).chain(args.feature_id.as_deref()))?;
            ensure!(
                face_name(&args.neutral_face) && !args.faces.contains(&args.neutral_face),
                "choose a numbered neutral face outside the drafted faces"
            );
            ensure!(
                args.angle_deg < 90.0,
                "draft angle must be below 90 degrees"
            );
            (&args.document_id, &args.body_id, args.feature_id.as_deref())
        }
        Command::MultiTransform(args) => {
            ensure!(
                (2..=4).contains(&args.steps.len()),
                "supply 2 to 4 pattern steps"
            );
            let mut total = 1;
            for step in &args.steps {
                let count = match step {
                    PatternStep::Linear {
                        occurrences,
                        spacing_mm,
                        ..
                    } => {
                        ensure!(
                            (spacing_mm * f64::from(occurrences.saturating_sub(1))).is_finite(),
                            "pattern span must be finite"
                        );
                        *occurrences
                    }
                    PatternStep::Polar { occurrences, .. }
                    | PatternStep::Scale { occurrences, .. } => *occurrences,
                    PatternStep::Mirror { .. } => 2,
                };
                ensure!(
                    (2..=100).contains(&count),
                    "each pattern needs 2 to 100 occurrences"
                );
                total *= count;
                ensure!(
                    total <= 100,
                    "combined pattern must have at most 100 occurrences"
                );
            }
            (
                &args.document_id,
                &args.body_id,
                Some(args.feature_id.as_str()),
            )
        }
        _ => return Ok(()),
    };
    ensure!(
        [Some(document.as_str()), Some(body.as_str()), feature]
            .into_iter()
            .flatten()
            .all(validation::valid_id),
        "use nonempty document, Body, and feature IDs"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use serde_json::{from_value, json};

    use super::*;

    #[test]
    fn validates_advanced_feature_references_and_pattern_size() {
        let sweep = |path| {
            from_value(json!({
                "document_id": "Doc", "body_id": "Body",
                "profile_id": "Section", "path_id": path, "guide_id": "Guide"
            }))
            .unwrap()
        };
        assert!(validate(&Command::SweepProfile(sweep("Path"))).is_ok());
        assert!(validate(&Command::SweepProfile(sweep("Guide"))).is_err());
        let grid = |occurrences| {
            from_value(json!({
                "document_id": "Doc", "body_id": "Body", "feature_id": "Pocket",
                "steps": [
                    {"kind": "linear", "axis": "x", "spacing_mm": 1.0, "occurrences": 10},
                    {"kind": "polar", "axis": "z", "angle_deg": 180.0, "occurrences": occurrences}
                ]
            }))
            .unwrap()
        };
        assert!(validate(&Command::MultiTransform(grid(10))).is_ok());
        assert!(validate(&Command::MultiTransform(grid(11))).is_err());
    }
}
