use std::collections::BTreeSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{Translation, positive_dimension, validation};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateInvoluteGear {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(range(min = 4, max = 200))]
    teeth: u16,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    module_mm: f64,
    #[serde(default = "standard_pressure_angle")]
    #[schemars(range(min = 0, max = 90))]
    pressure_angle_deg: f64,
    #[serde(default)]
    internal: bool,
    #[serde(default = "high_precision")]
    high_precision: bool,
    #[serde(
        default,
        deserialize_with = "validation::optional_positive",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(transform = positive_dimension)]
    addendum_coefficient: Option<f64>,
    #[serde(
        default,
        deserialize_with = "validation::optional_positive",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(transform = positive_dimension)]
    dedendum_coefficient: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 0))]
    root_fillet_coefficient: Option<f64>,
    #[serde(default)]
    profile_shift_coefficient: f64,
    #[serde(
        default,
        deserialize_with = "validation::optional_label",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(length(min = 1, max = 128))]
    label: Option<String>,
}

fn standard_pressure_angle() -> f64 {
    20.0
}

fn high_precision() -> bool {
    true
}

impl CreateInvoluteGear {
    pub(crate) fn validate(&self) -> Result<()> {
        ensure!((4..=200).contains(&self.teeth), "use 4 to 200 gear teeth");
        ensure!(
            self.pressure_angle_deg > 0.0 && self.pressure_angle_deg < 90.0,
            "pressure angle must be between 0 and 90 degrees"
        );
        ensure!(
            self.root_fillet_coefficient
                .is_none_or(|value| value >= 0.0),
            "root fillet coefficient must be nonnegative"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateSprocket {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(range(min = 4, max = 200))]
    teeth: u16,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    pitch_mm: f64,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    roller_diameter_mm: f64,
    #[serde(
        default,
        deserialize_with = "validation::optional_positive",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(transform = positive_dimension, description = "Optional reference plate thickness. Use pad_sketch to make the solid.")]
    thickness_mm: Option<f64>,
    #[serde(
        default,
        deserialize_with = "validation::optional_label",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(length(min = 1, max = 128))]
    label: Option<String>,
}

impl CreateSprocket {
    pub(crate) fn validate(&self) -> Result<()> {
        ensure!(
            (4..=200).contains(&self.teeth),
            "use 4 to 200 sprocket teeth"
        );
        ensure!(
            self.roller_diameter_mm < self.pitch_mm,
            "roller diameter must be smaller than pitch"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ShaftSegment {
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    length_mm: f64,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    diameter_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateSteppedShaft {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1, max = 24))]
    segments: Vec<ShaftSegment>,
    #[serde(default, deserialize_with = "validation::nonnegative")]
    #[schemars(range(min = 0))]
    bore_mm: f64,
    #[serde(
        default,
        deserialize_with = "validation::optional_label",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(length(min = 1, max = 128))]
    label: Option<String>,
}

impl CreateSteppedShaft {
    pub(crate) fn validate(&self) -> Result<()> {
        ensure!(
            (1..=24).contains(&self.segments.len()),
            "use 1 to 24 shaft segments"
        );
        ensure!(
            self.segments
                .iter()
                .all(|segment| segment.diameter_mm > self.bore_mm),
            "the bore must fit every segment"
        );
        ensure!(
            self.segments
                .windows(2)
                .all(|pair| (pair[0].diameter_mm - pair[1].diameter_mm).abs() > 1e-7),
            "combine adjacent segments with the same diameter"
        );
        ensure!(
            self.segments
                .iter()
                .map(|segment| segment.length_mm)
                .sum::<f64>()
                .is_finite(),
            "total shaft length must be finite"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ShaftEnd {
    Start,
    End,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ShaftLoad {
    #[schemars(
        range(min = 0, max = 23),
        description = "Zero-based segment index. The force acts at its midpoint."
    )]
    segment: u8,
    #[schemars(description = "Force vector in newtons in shaft-local coordinates.")]
    force_n: Translation,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AnalyzeSteppedShaft {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    shaft_id: String,
    fixed_end: ShaftEnd,
    #[schemars(length(min = 1, max = 23))]
    loads: Vec<ShaftLoad>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[schemars(
        length(max = 64),
        description = "Distances along the shaft in millimeters. Defaults to segment midpoints."
    )]
    samples_mm: Vec<f64>,
}

impl AnalyzeSteppedShaft {
    pub(crate) fn validate(&self) -> Result<()> {
        ensure!(
            (1..=23).contains(&self.loads.len()),
            "use 1 to 23 midpoint loads"
        );
        let mut segments = BTreeSet::new();
        for load in &self.loads {
            ensure!(
                load.segment < 24 && segments.insert(load.segment),
                "use a distinct segment for each load"
            );
            let force = &load.force_n;
            ensure!(
                force.x != 0.0 || force.y != 0.0 || force.z != 0.0,
                "load force must not be zero"
            );
        }
        ensure!(
            self.samples_mm.len() <= 64
                && self
                    .samples_mm
                    .iter()
                    .all(|sample| sample.is_finite() && *sample >= 0.0),
            "use up to 64 nonnegative sample positions"
        );
        Ok(())
    }
}
