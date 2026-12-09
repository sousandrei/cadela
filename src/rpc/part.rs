use super::{Translation, positive_dimension, validation};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};
use std::path::PathBuf;

fn default_solid() -> bool {
    true
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Plane {
    Xy,
    Xz,
    Yz,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum BooleanKind {
    Fuse,
    Cut,
    Common,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Primitive {
    Box {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        width_mm: f64,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        height_mm: f64,
    },
    Cylinder {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_mm: f64,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        height_mm: f64,
    },
    Cone {
        #[serde(deserialize_with = "validation::nonnegative")]
        #[schemars(range(min = 0))]
        radius1_mm: f64,
        #[serde(deserialize_with = "validation::nonnegative")]
        #[schemars(range(min = 0))]
        radius2_mm: f64,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        height_mm: f64,
    },
    Sphere {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_mm: f64,
    },
    Plane {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        width_mm: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreatePartPrimitive {
    #[schemars(length(min = 1))]
    document_id: String,
    primitive: Primitive,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreatePartSketch {
    #[schemars(length(min = 1))]
    document_id: String,
    plane: Plane,
    #[serde(default)]
    offset_mm: f64,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreatePartGroup {
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::object_ids")]
    #[schemars(length(min = 1, max = 32))]
    object_ids: Vec<String>,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MakeCompound {
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::object_ids")]
    #[schemars(length(min = 1, max = 32))]
    object_ids: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExtrudeShape {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    direction: Translation,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    length_mm: f64,
    #[serde(default = "default_solid")]
    solid: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RevolveShape {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    direction: Translation,
    #[serde(skip_serializing_if = "Option::is_none")]
    center_mm: Option<Translation>,
    #[serde(deserialize_with = "validation::sweep_angle")]
    #[schemars(transform = positive_dimension, range(max = 360))]
    angle_deg: f64,
    #[serde(default = "default_solid")]
    solid: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct BooleanShapes {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(length(min = 1))]
    tool_id: String,
    operation: BooleanKind,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SectionShapes {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(length(min = 1))]
    tool_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SliceShape {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(length(min = 1))]
    tool_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RefineShape {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImportStepObjects {
    #[schemars(length(min = 1))]
    document_id: String,
    path: PathBuf,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportStepObjects {
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::object_ids")]
    #[schemars(length(min = 1, max = 32))]
    object_ids: Vec<String>,
    path: PathBuf,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImportIges {
    #[schemars(length(min = 1))]
    document_id: String,
    path: PathBuf,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportIges {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    path: PathBuf,
}
