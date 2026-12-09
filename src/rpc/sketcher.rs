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
#[serde(deny_unknown_fields)]
pub(crate) struct CreateSketch {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    body_id: String,
    #[schemars(description = "Body origin plane. Supply exactly one of plane or support.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    plane: Option<Plane>,
    #[schemars(
        description = "Planar face on an earlier feature in the same Body. Supply exactly one of plane or support."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(super) support: Option<FaceSupport>,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct FaceSupport {
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(pattern("^Face[1-9][0-9]{0,8}$"))]
    face: String,
    #[schemars(pattern("^[0-9a-f]{64}$"))]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(super) signature: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SketchRemoval {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(length(min = 1, max = 16))]
    indices: Vec<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExternalProjection {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(length(min = 1))]
    source_id: String,
    #[schemars(pattern("^(Edge|Vertex)[1-9][0-9]{0,8}$"))]
    subelement: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SketchTarget {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Point2 {
    x: f64,
    y: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Geometry {
    Line {
        start: Point2,
        end: Point2,
        #[serde(default)]
        construction: bool,
    },
    Circle {
        center: Point2,
        #[schemars(transform = super::positive_dimension)]
        radius_mm: f64,
        #[serde(default)]
        construction: bool,
    },
    Arc {
        start: Point2,
        through: Point2,
        end: Point2,
        #[serde(default)]
        construction: bool,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AddSketchGeometry {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(length(min = 1, max = 16))]
    geometry: Vec<Geometry>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "point", rename_all = "snake_case", deny_unknown_fields)]
enum PointRef {
    Start { geometry_index: i32 },
    End { geometry_index: i32 },
    Center { geometry_index: i32 },
    Origin,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "point", rename_all = "snake_case", deny_unknown_fields)]
enum EndpointRef {
    Start { geometry_index: u32 },
    End { geometry_index: u32 },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Constraint {
    PointOnObject {
        point: PointRef,
        object_index: i32,
    },
    Symmetric {
        first: PointRef,
        second: PointRef,
        line_index: i32,
    },
    Block {
        geometry_index: u32,
    },
    Coincident {
        first: PointRef,
        second: PointRef,
    },
    Tangent {
        first: EndpointRef,
        second: EndpointRef,
    },
    Horizontal {
        geometry_index: u32,
    },
    Vertical {
        geometry_index: u32,
    },
    Equal {
        first_index: u32,
        second_index: u32,
    },
    Parallel {
        first_index: u32,
        second_index: u32,
    },
    Perpendicular {
        first_index: u32,
        second_index: u32,
    },
    Length {
        geometry_index: u32,
        name: String,
        #[schemars(transform = super::positive_dimension)]
        value_mm: f64,
    },
    Radius {
        geometry_index: u32,
        name: String,
        #[schemars(transform = super::positive_dimension)]
        value_mm: f64,
    },
    Diameter {
        geometry_index: u32,
        name: String,
        #[schemars(transform = super::positive_dimension)]
        value_mm: f64,
    },
    DistanceX {
        first: PointRef,
        second: PointRef,
        name: String,
        value_mm: f64,
    },
    DistanceY {
        first: PointRef,
        second: PointRef,
        name: String,
        value_mm: f64,
    },
    DistanceToLine {
        point: PointRef,
        #[schemars(
            description = "Line geometry index, including a negative index returned for projected external geometry."
        )]
        line_index: i32,
        name: String,
        #[schemars(transform = super::positive_dimension)]
        value_mm: f64,
    },
    Angle {
        geometry_index: u32,
        name: String,
        value_deg: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AddSketchConstraints {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(length(min = 1, max = 16))]
    constraints: Vec<Constraint>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub(crate) enum DimensionUnit {
    Mm,
    Deg,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetSketchConstraint {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(
        description = "Exact name of a driving dimension returned by inspect_sketch.",
        length(min = 1)
    )]
    name: String,
    value: f64,
    unit: DimensionUnit,
}
