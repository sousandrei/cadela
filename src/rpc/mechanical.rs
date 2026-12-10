use super::{Translation, positive_dimension, validation};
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
pub(crate) struct Support {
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
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        diameter_mm: f64,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        depth_mm: f64,
    },
    Countersink {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        diameter_mm: f64,
        #[serde(deserialize_with = "validation::countersink_angle")]
        #[schemars(transform = countersink_angle_schema)]
        angle_deg: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(untagged)]
enum Extent {
    Limit(ProfileLimit),
    Special(SpecialExtent),
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum ProfileLimit {
    Length {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
    },
    UpToFace {
        support: Support,
        #[serde(skip_serializing_if = "Option::is_none")]
        offset_mm: Option<f64>,
    },
    UpToShape {
        #[schemars(length(min = 1, max = 16))]
        supports: Vec<Support>,
        #[serde(skip_serializing_if = "Option::is_none")]
        offset_mm: Option<f64>,
    },
    UpToFirst,
    UpToLast,
    ThroughAll,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum SpecialExtent {
    Symmetric {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
    },
    TwoSided {
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        reverse_length_mm: f64,
    },
    TwoLimits {
        forward: ProfileLimit,
        reverse: ProfileLimit,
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
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension)]
    diameter_mm: f64,
    #[schemars(transform = positive_dimension)]
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "validation::optional_positive"
    )]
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

impl SetProfileExtent {
    pub(crate) fn requires_part_design_revision(&self) -> bool {
        matches!(
            self.extent,
            Extent::Limit(
                ProfileLimit::UpToFirst | ProfileLimit::UpToLast | ProfileLimit::ThroughAll
            ) | Extent::Special(SpecialExtent::TwoSided { .. })
        )
    }

    pub(crate) fn requires_feature_options(&self) -> bool {
        matches!(
            self.extent,
            Extent::Limit(
                ProfileLimit::UpToShape { .. }
                    | ProfileLimit::UpToFace {
                        offset_mm: Some(_),
                        ..
                    }
            ) | Extent::Special(SpecialExtent::TwoLimits { .. })
        )
    }

    pub(crate) fn validate(&self) -> anyhow::Result<()> {
        let validate_limit = |limit: &ProfileLimit| {
            if let ProfileLimit::UpToShape { supports, .. } = limit {
                anyhow::ensure!(
                    (1..=16).contains(&supports.len()),
                    "choose 1 to 16 limiting shapes"
                );
            }
            Ok(())
        };
        match &self.extent {
            Extent::Limit(limit) => validate_limit(limit),
            Extent::Special(SpecialExtent::TwoLimits { forward, reverse }) => {
                validate_limit(forward)?;
                validate_limit(reverse)
            }
            _ => Ok(()),
        }
    }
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
    pub(super) document_id: String,
    #[schemars(length(min = 1))]
    pub(super) object_id: String,
    #[schemars(pattern("^(Constraints\\.)?[A-Za-z_][A-Za-z0-9_]{0,63}$"))]
    pub(super) property_name: String,
    #[schemars(pattern("^[A-Za-z_][A-Za-z0-9_]{0,63}$"))]
    pub(super) alias: String,
    #[schemars(
        length(min = 1),
        description = "Spreadsheet object ID. Omit to use the default Cadela parameter sheet."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(super) sheet_id: Option<String>,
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

fn countersink_angle_schema(schema: &mut schemars::Schema) {
    positive_dimension(schema);
    schema.insert("exclusiveMaximum".into(), 180.into());
}
