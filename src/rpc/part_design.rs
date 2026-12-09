use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::positive_dimension;

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectBody {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    offset: Option<u32>,
    #[schemars(range(min = 1, max = 50))]
    #[serde(skip_serializing_if = "Option::is_none")]
    limit: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct PocketSketch {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(transform = positive_dimension)]
    depth_mm: f64,
    #[serde(default)]
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub(crate) enum BodyAxis {
    X,
    Y,
    Z,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RotateProfile {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(description = "Axis of the Body origin.")]
    axis: BodyAxis,
    #[schemars(transform = positive_dimension, range(max = 360))]
    angle_deg: f64,
    #[serde(default)]
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct HelicalProfile {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(description = "Axis of the Body origin.")]
    axis: BodyAxis,
    #[schemars(transform = positive_dimension)]
    pitch_mm: f64,
    #[schemars(transform = positive_dimension)]
    height_mm: f64,
    #[serde(default)]
    left_handed: bool,
    #[serde(default)]
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct PolarPattern {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(
        description = "ID of the Part Design feature at the Body tip.",
        length(min = 1)
    )]
    feature_id: String,
    #[schemars(description = "Axis of the Body origin.")]
    axis: BodyAxis,
    #[schemars(description = "Total angular span in degrees.", transform = positive_dimension, range(max = 360))]
    angle_deg: f64,
    #[schemars(range(min = 2, max = 100))]
    occurrences: u32,
    #[serde(default)]
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct LinearPattern {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(
        description = "ID of the Part Design feature at the Body tip.",
        length(min = 1)
    )]
    feature_id: String,
    axis: BodyAxis,
    #[schemars(transform = positive_dimension)]
    spacing_mm: f64,
    #[schemars(
        description = "Total number of instances including the source feature.",
        range(min = 2, max = 100)
    )]
    occurrences: u32,
    #[serde(default)]
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ChamferEdges {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(
        description = "Current numbered edges on the Body tip, such as Edge5.",
        length(min = 1, max = 16)
    )]
    edges: Vec<String>,
    #[schemars(transform = positive_dimension)]
    size_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct FilletEdges {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(
        description = "Current numbered edges on the Body tip, such as Edge5.",
        length(min = 1, max = 16)
    )]
    edges: Vec<String>,
    #[schemars(transform = positive_dimension)]
    radius_mm: f64,
}
