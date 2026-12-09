use anyhow::{Result, ensure};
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

#[derive(Deserialize, Serialize, JsonSchema, PartialEq)]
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
        #[serde(deserialize_with = "super::validation::positive")]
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
    Ellipse {
        center: Point2,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = super::positive_dimension)]
        major_radius_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = super::positive_dimension)]
        minor_radius_mm: f64,
        #[serde(default)]
        angle_deg: f64,
        #[serde(default)]
        construction: bool,
    },
    Bspline {
        #[schemars(
            length(min = 3, max = 24),
            description = "Points the spline interpolates in sketch coordinates. For a closed spline omit the repeated start point."
        )]
        points: Vec<Point2>,
        #[serde(default)]
        closed: bool,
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

impl AddSketchGeometry {
    pub(super) fn uses_advanced_geometry(&self) -> bool {
        self.geometry
            .iter()
            .any(|entry| matches!(entry, Geometry::Ellipse { .. } | Geometry::Bspline { .. }))
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct NameSketchConstraint {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sketch_id: String,
    #[schemars(range(max = 2147483647))]
    constraint_index: u32,
    #[schemars(pattern("^[A-Za-z_][A-Za-z0-9_]{0,63}$"))]
    name: String,
}

pub(crate) fn validate(command: &super::Command) -> Result<()> {
    match command {
        super::Command::AddSketchGeometry(args) => {
            validate_sketch_target(&args.document_id, &args.sketch_id)?;
            ensure!(
                (1..=16).contains(&args.geometry.len()),
                "supply 1 to 16 geometry entries"
            );
            for geometry in &args.geometry {
                match geometry {
                    Geometry::Line { start, end, .. } => {
                        ensure!(start != end, "line endpoints must be distinct");
                    }
                    Geometry::Arc {
                        start,
                        through,
                        end,
                        ..
                    } => {
                        ensure!(
                            start != through && through != end && start != end,
                            "arc points must be distinct"
                        );
                    }
                    Geometry::Ellipse {
                        major_radius_mm,
                        minor_radius_mm,
                        ..
                    } => {
                        ensure!(
                            major_radius_mm > minor_radius_mm,
                            "ellipse major radius must exceed its minor radius"
                        );
                    }
                    Geometry::Bspline { points, .. } => {
                        ensure!(
                            (3..=24).contains(&points.len()),
                            "supply 3 to 24 spline points"
                        );
                        ensure!(
                            points.windows(2).all(|pair| pair[0] != pair[1])
                                && points.first() != points.last(),
                            "spline points must be distinct from adjacent points and the end must differ from the start"
                        );
                    }
                    Geometry::Circle { .. } => {}
                }
            }
        }
        super::Command::NameSketchConstraint(args) => {
            validate_sketch_target(&args.document_id, &args.sketch_id)?;
            ensure!(
                args.constraint_index <= i32::MAX as u32
                    && super::validation::identifier(&args.name),
                "use a valid constraint index and a name of 1 to 64 ASCII identifier characters"
            );
        }
        _ => {}
    }
    Ok(())
}

fn validate_sketch_target(document_id: &str, sketch_id: &str) -> Result<()> {
    ensure!(
        super::validation::valid_id(document_id) && super::validation::valid_id(sketch_id),
        "use nonempty document and sketch IDs"
    );
    Ok(())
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
