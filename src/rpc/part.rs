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

fn subelements<'de, D: serde::Deserializer<'de>>(
    input: D,
    kind: &str,
) -> Result<Vec<String>, D::Error> {
    use serde::de::Error;

    let names = validation::object_ids(input)?;
    if names.iter().any(|name| {
        !name.strip_prefix(kind).is_some_and(|suffix| {
            (1..=9).contains(&suffix.len())
                && !suffix.starts_with('0')
                && suffix.bytes().all(|byte| byte.is_ascii_digit())
        })
    }) {
        return Err(D::Error::custom(format!("use numbered {kind} names")));
    }
    Ok(names)
}

fn faces<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Vec<String>, D::Error> {
    subelements(input, "Face")
}

fn edges<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Vec<String>, D::Error> {
    subelements(input, "Edge")
}

fn multiple_objects<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Vec<String>, D::Error> {
    let objects = validation::object_ids(input)?;
    if objects.len() < 2 {
        return Err(serde::de::Error::custom(
            "supply at least two distinct object IDs",
        ));
    }
    Ok(objects)
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct DefeatureShape {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    object_id: String,
    #[serde(deserialize_with = "faces")]
    #[schemars(
        length(min = 1, max = 32),
        description = "Face names such as Face7 from the source shape."
    )]
    faces: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum EdgeFinish {
    Fillet,
    Chamfer,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct FinishShapeEdges {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    object_id: String,
    #[serde(deserialize_with = "edges")]
    #[schemars(
        length(min = 1, max = 32),
        description = "Edge names such as Edge2 from the source shape."
    )]
    edges: Vec<String>,
    operation: EdgeFinish,
    #[serde(deserialize_with = "validation::positive")]
    #[schemars(transform = positive_dimension, description = "Fillet radius or equal chamfer distance in millimeters.")]
    size_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum OffsetKind {
    Planar,
    Spatial,
}

#[derive(Default, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum OffsetJoin {
    #[default]
    Arc,
    Intersection,
}

fn signed_distance<'de, D: serde::Deserializer<'de>>(input: D) -> Result<f64, D::Error> {
    let distance = f64::deserialize(input)?;
    if !distance.is_finite() || distance == 0.0 {
        return Err(serde::de::Error::custom(
            "use a finite nonzero offset distance",
        ));
    }
    Ok(distance)
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct OffsetShape {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    object_id: String,
    kind: OffsetKind,
    #[serde(deserialize_with = "signed_distance")]
    distance_mm: f64,
    #[serde(default)]
    join: OffsetJoin,
    #[serde(default)]
    fill: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct LoftPart {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "multiple_objects")]
    #[schemars(length(min = 2, max = 32))]
    profile_ids: Vec<String>,
    #[serde(default = "default_solid")]
    solid: bool,
    #[serde(default)]
    ruled: bool,
    #[serde(default)]
    closed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SweepPart {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::object_ids")]
    #[schemars(length(min = 1, max = 32), description = "Ordered sweep profiles.")]
    profile_ids: Vec<String>,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    path_id: String,
    #[serde(
        default,
        deserialize_with = "edges",
        skip_serializing_if = "Vec::is_empty"
    )]
    #[schemars(
        length(min = 1, max = 32),
        description = "Selected edges of the spine. Omit to use the whole spine."
    )]
    path_edges: Vec<String>,
    #[serde(default = "default_solid")]
    solid: bool,
    #[serde(default = "default_solid")]
    frenet: bool,
}

impl SweepPart {
    pub(super) fn validate(&self) -> anyhow::Result<()> {
        anyhow::ensure!(
            !self.profile_ids.contains(&self.path_id),
            "select a sweep path distinct from the profiles"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct BooleanFragments {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "multiple_objects")]
    #[schemars(length(min = 2, max = 32))]
    object_ids: Vec<String>,
}

fn child_indices<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Vec<u32>, D::Error> {
    let indices = Vec::<u32>::deserialize(input)?;
    let unique: std::collections::HashSet<_> = indices.iter().copied().collect();
    if !(1..=32).contains(&indices.len())
        || unique.len() != indices.len()
        || indices.iter().any(|&index| i32::try_from(index).is_err())
    {
        return Err(serde::de::Error::custom(
            "supply 1 to 32 distinct compound indices between 0 and 2147483647",
        ));
    }
    Ok(indices)
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct FilterCompound {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    object_id: String,
    #[serde(deserialize_with = "child_indices")]
    #[schemars(
        length(min = 1, max = 32),
        description = "Distinct zero-based indices of direct compound children."
    )]
    child_indices: Vec<u32>,
}

fn brep_path<'de, D: serde::Deserializer<'de>>(input: D) -> Result<PathBuf, D::Error> {
    let path = String::deserialize(input)?;
    if !validation::absolute_file(&path, &["brep", "brp"]) {
        return Err(serde::de::Error::custom(
            "use an absolute .brep or .brp path",
        ));
    }
    Ok(PathBuf::from(path))
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImportBrep {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "brep_path")]
    path: PathBuf,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportBrep {
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "validation::nonblank")]
    #[schemars(length(min = 1))]
    object_id: String,
    #[serde(deserialize_with = "brep_path")]
    path: PathBuf,
}
