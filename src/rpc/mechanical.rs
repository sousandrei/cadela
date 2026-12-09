use super::{Translation, positive_dimension};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Plane {
    Xy,
    Xz,
    Yz,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Axis {
    X,
    Y,
    Z,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum BinderKind {
    Shape,
    Subshape,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Unit {
    Mm,
    Deg,
    Unitless,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SketchPoint {
    Start,
    End,
    Center,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Support {
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(pattern("^(Face|Edge|Vertex)[1-9][0-9]{0,8}$"))]
    #[serde(skip_serializing_if = "Option::is_none")]
    subelement: Option<String>,
    #[schemars(pattern("^[0-9a-f]{64}$"))]
    #[serde(skip_serializing_if = "Option::is_none")]
    signature: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Recess {
    Counterbore {
        #[schemars(transform = positive_dimension)]
        diameter_mm: f64,
        #[schemars(transform = positive_dimension)]
        depth_mm: f64,
    },
    Countersink {
        #[schemars(transform = positive_dimension)]
        diameter_mm: f64,
        #[schemars(transform = positive_dimension, range(max = 179))]
        angle_deg: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Extent {
    Length {
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
    },
    Symmetric {
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
    },
    UpToFace {
        support: Support,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum ElementMode {
    Construction {
        geometry_index: u32,
        enabled: bool,
    },
    Driving {
        constraint_index: u32,
        enabled: bool,
    },
}
#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateDatumPlane {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    plane: Option<Plane>,
    #[serde(skip_serializing_if = "Option::is_none")]
    support: Option<Support>,
    #[serde(default)]
    offset_mm: f64,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateDatumAxis {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    axis: Axis,
    #[serde(skip_serializing_if = "Option::is_none")]
    offset_mm: Option<Translation>,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AttachSketch {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    support: Support,
    #[serde(default)]
    offset_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateShapeBinder {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    support: Support,
    kind: BinderKind,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateHole {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(transform = positive_dimension)]
    diameter_mm: f64,
    #[schemars(transform = positive_dimension)]
    #[serde(skip_serializing_if = "Option::is_none")]
    depth_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    recess: Option<Recess>,
    #[serde(default)]
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetProfileExtent {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    extent: Extent,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MirrorFeature {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(length(min = 1))]
    feature_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    plane: Option<Plane>,
    #[schemars(length(min = 1))]
    #[serde(skip_serializing_if = "Option::is_none")]
    datum_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetNamedParameter {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(pattern("^[A-Za-z_][A-Za-z0-9_]{0,63}$"))]
    alias: String,
    value: f64,
    unit: Unit,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct BindParameter {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(pattern("^(Constraints\\.)?[A-Za-z_][A-Za-z0-9_]{0,63}$"))]
    property_name: String,
    #[schemars(pattern("^[A-Za-z_][A-Za-z0-9_]{0,63}$"))]
    alias: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MoveSketchPoint {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    geometry_index: u32,
    point: SketchPoint,
    x_mm: f64,
    y_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetSketchElementMode {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    mode: ElementMode,
}
