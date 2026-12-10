use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::positive_dimension;
use super::validation::nonblank;

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetBodyTip {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    feature_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetFeatureSuppressed {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    feature_id: String,
    suppressed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReorderBodyFeature {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    feature_id: String,
    #[schemars(description = "Feature to place this member after. Omit to place it first.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    after_id: Option<String>,
}

impl ReorderBodyFeature {
    pub(crate) fn validate(&self) -> anyhow::Result<()> {
        if let Some(after) = &self.after_id {
            anyhow::ensure!(
                super::validation::valid_id(after) && after != &self.feature_id,
                "choose a nonempty anchor ID different from the feature ID"
            );
        }
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub(crate) enum BodyDatumKind {
    Point,
    CoordinateSystem,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateBodyDatum {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    kind: BodyDatumKind,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Optional same-Body attachment. Use a vertex for a point, a planar face for a coordinate system, or omit the subelement to use the object's placement."
    )]
    support: Option<super::mechanical::Support>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Body-local position, or attachment-local offset when support is supplied."
    )]
    position_mm: Option<super::Translation>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    rotation_deg: Option<super::Rotation>,
    #[serde(
        default,
        deserialize_with = "super::validation::optional_label",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(length(min = 1, max = 128))]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MoveBodyFeature {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    feature_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    target_body_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CloneBody {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    source_id: String,
    #[serde(
        default,
        deserialize_with = "super::validation::optional_label",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(length(min = 1, max = 128))]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum BodyBooleanKind {
    Fuse,
    Cut,
    Common,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct BodyBoolean {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "super::validation::object_ids")]
    #[schemars(length(min = 1, max = 32))]
    tool_body_ids: Vec<String>,
    operation: BodyBooleanKind,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum BodyPrimitiveMode {
    Additive,
    Subtractive,
    Common,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum BodyPrimitive {
    Box {
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        length_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        width_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        height_mm: f64,
    },
    Cylinder {
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        height_mm: f64,
    },
    Cone {
        #[serde(deserialize_with = "super::validation::nonnegative")]
        #[schemars(range(min = 0))]
        radius_1_mm: f64,
        #[serde(deserialize_with = "super::validation::nonnegative")]
        #[schemars(range(min = 0))]
        radius_2_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        height_mm: f64,
    },
    Sphere {
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_mm: f64,
    },
    Ellipsoid {
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_1_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_2_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_3_mm: f64,
    },
    Torus {
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        major_radius_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        minor_radius_mm: f64,
    },
    Prism {
        #[schemars(range(min = 3, max = 100))]
        sides: u8,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        height_mm: f64,
    },
    Wedge {
        min_mm: super::Translation,
        max_mm: super::Translation,
        top_x_min_mm: f64,
        top_x_max_mm: f64,
        top_z_min_mm: f64,
        top_z_max_mm: f64,
    },
}

impl BodyPrimitive {
    fn validate(&self) -> anyhow::Result<()> {
        match self {
            Self::Cone {
                radius_1_mm,
                radius_2_mm,
                ..
            } => {
                anyhow::ensure!(
                    *radius_1_mm > 0.0 || *radius_2_mm > 0.0,
                    "a cone needs a positive radius at one end"
                );
            }
            Self::Torus {
                major_radius_mm,
                minor_radius_mm,
            } => {
                anyhow::ensure!(
                    major_radius_mm > minor_radius_mm,
                    "major radius must exceed minor radius"
                );
            }
            Self::Prism { sides, .. } => {
                anyhow::ensure!(
                    (3..=100).contains(sides),
                    "a prism needs between 3 and 100 sides"
                );
            }
            Self::Wedge {
                min_mm,
                max_mm,
                top_x_min_mm,
                top_x_max_mm,
                top_z_min_mm,
                top_z_max_mm,
            } => {
                anyhow::ensure!(
                    min_mm.x < max_mm.x && min_mm.y < max_mm.y && min_mm.z < max_mm.z,
                    "wedge maximum coordinates must exceed minimum coordinates"
                );
                anyhow::ensure!(
                    top_x_min_mm <= top_x_max_mm && top_z_min_mm <= top_z_max_mm,
                    "wedge top bounds must be ordered"
                );
            }
            _ => {}
        }
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateBodyPrimitive {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    mode: BodyPrimitiveMode,
    primitive: BodyPrimitive,
    #[serde(skip_serializing_if = "Option::is_none")]
    position_mm: Option<super::Translation>,
    #[serde(skip_serializing_if = "Option::is_none")]
    rotation_deg: Option<super::Rotation>,
    #[serde(
        default,
        deserialize_with = "super::validation::optional_label",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(length(min = 1, max = 128))]
    label: Option<String>,
}

impl CreateBodyPrimitive {
    pub(crate) fn validate(&self) -> anyhow::Result<()> {
        self.primitive.validate()
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct DefeatureBody {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    base_id: String,
    #[schemars(length(min = 1, max = 16))]
    faces: Vec<String>,
}

impl DefeatureBody {
    pub(crate) fn validate(&self) -> anyhow::Result<()> {
        super::advanced_design::validate_faces(&self.faces)
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum BodyFeatureOption {
    ProfilePlane,
    StartOffsetMm {
        offset_mm: f64,
    },
    StartOffsetDeg {
        offset_deg: f64,
    },
    StartReference {
        support: super::mechanical::Support,
    },
    Common {
        enabled: bool,
    },
    CosmeticThread {
        enabled: bool,
    },
    HoleThread {
        #[serde(deserialize_with = "nonblank")]
        #[schemars(
            length(min = 1, max = 64),
            description = "FreeCAD ThreadType name, such as ISOMetricProfile or UNC."
        )]
        standard: String,
        #[serde(deserialize_with = "nonblank")]
        #[schemars(
            length(min = 1, max = 64),
            description = "FreeCAD ThreadSize name for the standard, such as M6x1.0."
        )]
        size: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(length(min = 1, max = 32))]
        thread_class: Option<String>,
        #[serde(default)]
        left_handed: bool,
        representation: ThreadRepresentation,
        #[serde(
            default,
            deserialize_with = "super::validation::optional_positive",
            skip_serializing_if = "Option::is_none"
        )]
        #[schemars(transform = positive_dimension)]
        depth_mm: Option<f64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        fit: Option<ThreadFit>,
        #[serde(default)]
        tapped: bool,
    },
    HoleDrill {
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(
            range(min = 0, max = 180),
            description = "Included angle in degrees. Omit for a flat bottom."
        )]
        point_angle_deg: Option<f64>,
        #[serde(default)]
        include_tip_in_depth: bool,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(range(min = 0, max = 180))]
        taper_angle_deg: Option<f64>,
    },
    Chamfer {
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        size_mm: f64,
        #[serde(
            default,
            deserialize_with = "super::validation::optional_positive",
            skip_serializing_if = "Option::is_none"
        )]
        #[schemars(transform = positive_dimension)]
        second_size_mm: Option<f64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(range(min = 0, max = 90))]
        angle_deg: Option<f64>,
        #[serde(default)]
        reversed: bool,
    },
    PatternSuppression {
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        #[schemars(
            length(max = 100),
            description = "Zero-based indices. Empty clears suppression."
        )]
        indices: Vec<u32>,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        #[schemars(
            length(max = 100),
            description = "Zero-based pairs for the two directions of a linear pattern."
        )]
        grid_positions: Vec<[u32; 2]>,
    },
    PatternSpacing {
        #[schemars(
            length(min = 1, max = 99),
            description = "Explicit gaps in millimeters for linear patterns or degrees for polar patterns."
        )]
        gaps: Vec<f64>,
        #[serde(default)]
        second_direction: bool,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(
            description = "Optional Body origin axis. Assigning a linear direction also sets the instance count from the gaps."
        )]
        axis: Option<BodyAxis>,
    },
    PathSpacing {
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        spacing_mm: f64,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(range(min = 2, max = 100))]
        count: Option<u32>,
        #[serde(default)]
        start_offset_mm: f64,
        #[serde(default)]
        end_offset_mm: f64,
    },
    DatumAttachment {
        #[serde(deserialize_with = "nonblank")]
        #[schemars(
            length(min = 1, max = 64),
            description = "Native MapMode name, such as TwoPointLine or ThreePointsPlane."
        )]
        mode: String,
        #[schemars(length(min = 1, max = 6))]
        supports: Vec<super::mechanical::Support>,
        #[serde(skip_serializing_if = "Option::is_none")]
        position_mm: Option<super::Translation>,
        #[serde(skip_serializing_if = "Option::is_none")]
        rotation_deg: Option<super::Rotation>,
        #[serde(default)]
        reversed: bool,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ThreadRepresentation {
    Cosmetic,
    Modeled,
    DrillOnly,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ThreadFit {
    Fine,
    Medium,
    Coarse,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetBodyFeatureOption {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    feature_id: String,
    option: BodyFeatureOption,
}

impl SetBodyFeatureOption {
    pub(crate) fn requires_feature_options(&self) -> bool {
        !matches!(
            self.option,
            BodyFeatureOption::ProfilePlane
                | BodyFeatureOption::StartOffsetMm { .. }
                | BodyFeatureOption::StartOffsetDeg { .. }
                | BodyFeatureOption::StartReference { .. }
                | BodyFeatureOption::Common { .. }
                | BodyFeatureOption::CosmeticThread { .. }
        )
    }

    pub(crate) fn validate(&self) -> anyhow::Result<()> {
        use anyhow::ensure;
        use std::collections::BTreeSet;
        let angle = |value: &Option<f64>, max| value.is_none_or(|value| value > 0.0 && value < max);
        match &self.option {
            BodyFeatureOption::HoleThread {
                standard,
                size,
                thread_class,
                tapped,
                depth_mm,
                ..
            } => {
                ensure!(
                    standard != "None" && standard.len() <= 64 && size.len() <= 64,
                    "choose a thread standard and size"
                );
                ensure!(thread_class.as_ref().is_none_or(|value| value.len() <= 32 && super::validation::valid_id(value)), "use a valid thread class");
                ensure!(
                    !tapped || depth_mm.is_none(),
                    "choose tapped depth or an explicit length"
                );
            }
            BodyFeatureOption::HoleDrill {
                point_angle_deg,
                taper_angle_deg,
                include_tip_in_depth,
            } => {
                ensure!(
                    angle(point_angle_deg, 180.0) && angle(taper_angle_deg, 180.0),
                    "drill angles must be between 0 and 180 degrees"
                );
                ensure!(
                    !include_tip_in_depth || point_angle_deg.is_some(),
                    "an angled drill point is needed to include its tip in the depth"
                );
            }
            BodyFeatureOption::Chamfer {
                second_size_mm,
                angle_deg,
                ..
            } => {
                ensure!(
                    angle(angle_deg, 90.0) && (angle_deg.is_none() || second_size_mm.is_none()),
                    "choose a second distance or an angle between 0 and 90 degrees"
                );
            }
            BodyFeatureOption::PatternSuppression {
                indices,
                grid_positions,
            } => {
                ensure!(
                    indices.is_empty() || grid_positions.is_empty(),
                    "choose indices or grid positions"
                );
                ensure!(
                    indices.len() <= 100
                        && indices.iter().all(|index| *index < 100)
                        && indices.iter().collect::<BTreeSet<_>>().len() == indices.len(),
                    "use distinct pattern indices below 100"
                );
                ensure!(
                    grid_positions.len() <= 100
                        && grid_positions.iter().flatten().all(|index| *index < 100)
                        && grid_positions.iter().collect::<BTreeSet<_>>().len()
                            == grid_positions.len(),
                    "use distinct grid positions with indices below 100"
                );
            }
            BodyFeatureOption::PatternSpacing { gaps, .. } => {
                ensure!(
                    (1..=99).contains(&gaps.len())
                        && gaps.iter().all(|gap| gap.is_finite() && *gap > 0.0)
                        && gaps.iter().sum::<f64>().is_finite(),
                    "use 1 to 99 positive gaps with a finite total"
                );
            }
            BodyFeatureOption::PathSpacing {
                count,
                start_offset_mm,
                end_offset_mm,
                ..
            } => {
                ensure!(
                    count.is_none_or(|count| (2..=100).contains(&count))
                        && *start_offset_mm >= 0.0
                        && *end_offset_mm >= 0.0,
                    "use nonnegative offsets and 2 to 100 occurrences"
                );
            }
            BodyFeatureOption::DatumAttachment { mode, supports, .. } => {
                ensure!(
                    super::validation::identifier(mode) && (1..=6).contains(&supports.len()),
                    "choose a native attachment mode and 1 to 6 support references"
                );
            }
            _ => {}
        }
        Ok(())
    }
}
#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum BodyPattern {
    Points {
        #[serde(deserialize_with = "nonblank")]
        #[schemars(length(min = 1))]
        reference_id: String,
        #[schemars(
            length(min = 2, max = 100),
            description = "Distinct VertexN names in pattern order."
        )]
        vertices: Vec<String>,
    },
    Path {
        #[serde(deserialize_with = "nonblank")]
        #[schemars(length(min = 1))]
        reference_id: String,
        #[schemars(description = "Optional edge of the reference. Omit to use its wire.")]
        #[serde(skip_serializing_if = "Option::is_none")]
        edge: Option<String>,
        #[schemars(range(min = 2, max = 100))]
        count: u32,
        #[serde(default)]
        align: bool,
        #[serde(default)]
        reverse: bool,
    },
    Circular {
        axis: BodyAxis,
        #[schemars(range(min = 1, max = 10))]
        circles: u32,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        radial_distance_mm: f64,
        #[serde(deserialize_with = "super::validation::positive")]
        #[schemars(transform = positive_dimension)]
        tangential_distance_mm: f64,
        #[serde(default)]
        start_at_shape: bool,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateBodyPattern {
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    document_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    body_id: String,
    #[serde(deserialize_with = "nonblank")]
    #[schemars(length(min = 1))]
    feature_id: String,
    pattern: BodyPattern,
}

impl CreateBodyPattern {
    pub(crate) fn validate(&self) -> anyhow::Result<()> {
        use anyhow::ensure;
        let numbered = |name: &str, prefix| {
            name.strip_prefix(prefix).is_some_and(|number| {
                (1..=9).contains(&number.len())
                    && !number.starts_with('0')
                    && number.bytes().all(|byte| byte.is_ascii_digit())
            })
        };
        match &self.pattern {
            BodyPattern::Points { vertices, .. } => ensure!(
                (2..=100).contains(&vertices.len())
                    && vertices.iter().all(|name| numbered(name, "Vertex"))
                    && vertices
                        .iter()
                        .collect::<std::collections::HashSet<_>>()
                        .len()
                        == vertices.len(),
                "select 2 to 100 distinct numbered vertices in pattern order"
            ),
            BodyPattern::Path { edge, count, .. } => ensure!(
                (2..=100).contains(count)
                    && edge.as_ref().is_none_or(|name| numbered(name, "Edge")),
                "use 2 to 100 occurrences and a numbered edge or the whole path"
            ),
            BodyPattern::Circular {
                circles,
                radial_distance_mm,
                tangential_distance_mm,
                ..
            } => {
                ensure!((1..=10).contains(circles), "use 1 to 10 circles");
                let circles = f64::from(*circles);
                let copies = std::f64::consts::PI * circles * (circles + 1.0) * radial_distance_mm
                    / tangential_distance_mm;
                ensure!(
                    copies <= 100.0,
                    "increase tangential spacing to keep the circular pattern within 100 instances"
                );
            }
        }
        Ok(())
    }
}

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
