use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    Command, Rotation, Translation, positive_dimension,
    validation::{self, valid_id},
};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AssemblyTarget {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateAssembly {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectAssembly {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[serde(default)]
    #[schemars(range(max = 2147483647))]
    offset: u32,
    #[schemars(range(min = 1, max = 50))]
    #[serde(skip_serializing_if = "Option::is_none")]
    limit: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InsertAssemblyComponent {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    source_object_id: String,
    #[schemars(
        description = "Source document ID. Defaults to the assembly document.",
        length(min = 1)
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    source_document_id: Option<String>,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RelinkAssemblyComponent {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    component_id: String,
    #[schemars(length(min = 1))]
    source_object_id: String,
    #[schemars(
        description = "Source document ID. Defaults to the assembly document.",
        length(min = 1)
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    source_document_id: Option<String>,
    #[schemars(
        length(max = 16),
        description = "Replacement references for every joint that targets geometry on this component. Omit a replacement subelement to use the component origin."
    )]
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub(super) repairs: Vec<ConnectorRepair>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct ConnectorRepair {
    #[schemars(length(min = 1))]
    joint_id: String,
    #[schemars(pattern("^(Face|Edge|Vertex)[1-9][0-9]{0,8}$"))]
    #[serde(skip_serializing_if = "Option::is_none")]
    subelement: Option<String>,
    #[schemars(pattern("^[0-9a-f]{64}$"))]
    #[serde(skip_serializing_if = "Option::is_none")]
    signature: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetComponentGrounded {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    component_id: String,
    grounded: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum JointKind {
    Fixed,
    Revolute,
    Slider,
    Cylindrical,
    Ball,
    Distance,
    Parallel,
    Perpendicular,
    Angle,
    RackPinion,
    Screw,
    Gears,
    Belt,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Coupling {
    Screw {
        #[schemars(
            description = "Signed native FreeCAD screw lead in millimeters per turn. Its sign reverses the coupling direction."
        )]
        lead_mm_per_turn: f64,
    },
    Gears {
        #[schemars(transform = positive_dimension)]
        #[serde(deserialize_with = "validation::positive")]
        first_radius_mm: f64,
        #[schemars(transform = positive_dimension)]
        #[serde(deserialize_with = "validation::positive")]
        second_radius_mm: f64,
        #[schemars(description = "Drive parallel-axis gears in the same angular direction.")]
        #[serde(default)]
        same_direction: bool,
    },
    RackPinion {
        #[schemars(transform = positive_dimension)]
        #[serde(deserialize_with = "validation::positive")]
        pitch_radius_mm: f64,
    },
    Belt {
        #[schemars(transform = positive_dimension)]
        #[serde(deserialize_with = "validation::positive")]
        first_radius_mm: f64,
        #[schemars(transform = positive_dimension)]
        #[serde(deserialize_with = "validation::positive")]
        second_radius_mm: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct JointLimits {
    #[serde(skip_serializing_if = "Option::is_none")]
    minimum_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    maximum_mm: Option<f64>,
    #[schemars(range(min = -180, max = 180))]
    #[serde(skip_serializing_if = "Option::is_none")]
    minimum_deg: Option<f64>,
    #[schemars(range(min = -180, max = 180))]
    #[serde(skip_serializing_if = "Option::is_none")]
    maximum_deg: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Connector {
    #[schemars(description = "Direct component ID in the assembly.", length(min = 1))]
    component_id: String,
    #[schemars(
        description = "Face, edge or vertex on the component. Omit for its local origin.",
        pattern("^(Face|Edge|Vertex)[1-9][0-9]{0,8}$")
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    subelement: Option<String>,
    #[schemars(
        description = "Optional geometric signature from list_subelements for a face or edge.",
        pattern("^[0-9a-f]{64}$")
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    signature: Option<String>,
    #[schemars(description = "Translation in the resolved joint frame, in millimeters.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    translation_mm: Option<Translation>,
    #[schemars(
        description = "Yaw, pitch and roll offsets in the resolved joint frame, in degrees."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    rotation_deg: Option<Rotation>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct JointDefinition {
    kind: JointKind,
    first: Connector,
    second: Connector,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
    #[schemars(
        description = "Required for screw, gears, rack-pinion and belt joints. Rack-pinion and screw use slider then revolute guides. Gears and belt use two revolute guides."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    coupling: Option<Coupling>,
    #[schemars(description = "Signed separation in millimeters for a distance joint.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    distance_mm: Option<f64>,
    #[schemars(
        range(min = 0, max = 180),
        description = "Angle in degrees between the connector Z axes for an angle joint."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    angle_deg: Option<f64>,
    #[schemars(
        description = "Native limits for axial travel or angle. Use an empty object to clear limits, or omit to preserve compatible limits when editing."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    limits: Option<JointLimits>,
}

impl JointDefinition {
    pub(super) fn uses_mechanism_settings(&self) -> bool {
        self.coupling.is_some() || self.limits.is_some()
    }

    pub(super) fn uses_extended_joint(&self) -> bool {
        matches!(
            self.kind,
            JointKind::Ball
                | JointKind::Distance
                | JointKind::Parallel
                | JointKind::Perpendicular
                | JointKind::Angle
                | JointKind::RackPinion
                | JointKind::Belt
        )
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateAssemblyJoint {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    pub(super) joint: JointDefinition,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct EditAssemblyJoint {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    joint_id: String,
    pub(super) joint: JointDefinition,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AssemblyJointTarget {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    joint_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetAssemblyJointPosition {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    joint_id: String,
    #[schemars(description = "Absolute displacement along the first connector's Z axis.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    position_mm: Option<f64>,
    #[schemars(description = "Absolute rotation around the first connector's Z axis.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    angle_deg: Option<f64>,
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let joint = match command {
        Command::InspectAssembly(args) => {
            ensure!(
                args.limit.is_none_or(|limit| (1..=50).contains(&limit)),
                "limit must be an integer from 1 to 50"
            );
            ensure!(
                args.offset <= i32::MAX as u32,
                "offset must fit a nonnegative signed 32-bit index"
            );
            return Ok(());
        }
        Command::CreateAssemblyJoint(args) => &args.joint,
        Command::EditAssemblyJoint(args) => &args.joint,
        Command::RelinkAssemblyComponent(args) => {
            ensure!(
                [
                    &args.document_id,
                    &args.assembly_id,
                    &args.component_id,
                    &args.source_object_id
                ]
                .into_iter()
                .all(|id| valid_id(id))
                    && args.source_document_id.as_deref().is_none_or(valid_id),
                "use nonempty assembly and source IDs"
            );
            let mut ids = HashSet::new();
            ensure!(
                args.repairs.len() <= 16,
                "supply at most 16 connector repairs"
            );
            for repair in &args.repairs {
                ensure!(
                    valid_id(&repair.joint_id) && ids.insert(&repair.joint_id),
                    "use distinct joint IDs in connector repairs"
                );
                validate_reference(repair.subelement.as_deref(), repair.signature.as_deref())?;
            }
            return Ok(());
        }
        Command::SetAssemblyJointPosition(args) => {
            ensure!(
                args.position_mm.is_some() || args.angle_deg.is_some(),
                "supply position_mm, angle_deg, or both"
            );
            return Ok(());
        }
        _ => return Ok(()),
    };
    ensure!(
        valid_id(&joint.first.component_id)
            && valid_id(&joint.second.component_id)
            && joint.first.component_id != joint.second.component_id,
        "a joint requires two different component IDs"
    );
    if let Some(limits) = &joint.limits {
        ensure!(
            limits
                .minimum_mm
                .zip(limits.maximum_mm)
                .is_none_or(|(min, max)| min <= max)
                && limits
                    .minimum_deg
                    .zip(limits.maximum_deg)
                    .is_none_or(|(min, max)| min <= max),
            "joint minimum limits must not exceed the corresponding maximum"
        );
        ensure!(
            [limits.minimum_deg, limits.maximum_deg]
                .into_iter()
                .flatten()
                .all(|value| (-180.0..=180.0).contains(&value)),
            "angular limits must be between -180 and 180 degrees"
        );
        ensure!(
            (limits.minimum_mm.is_none() && limits.maximum_mm.is_none()
                || matches!(joint.kind, JointKind::Slider | JointKind::Cylindrical))
                && (limits.minimum_deg.is_none() && limits.maximum_deg.is_none()
                    || matches!(joint.kind, JointKind::Revolute | JointKind::Cylindrical)),
            "supply travel and angle limits only for supported joint axes"
        );
    }
    let coupling_matches = match (&joint.kind, &joint.coupling) {
        (JointKind::Screw, Some(Coupling::Screw { lead_mm_per_turn })) => {
            lead_mm_per_turn.is_finite() && *lead_mm_per_turn != 0.0
        }
        (JointKind::RackPinion, Some(Coupling::RackPinion { .. })) => true,
        (
            JointKind::Gears,
            Some(Coupling::Gears {
                first_radius_mm,
                second_radius_mm,
                ..
            }),
        )
        | (
            JointKind::Belt,
            Some(Coupling::Belt {
                first_radius_mm,
                second_radius_mm,
            }),
        ) => (first_radius_mm / second_radius_mm).is_normal(),
        (
            JointKind::Fixed
            | JointKind::Revolute
            | JointKind::Slider
            | JointKind::Cylindrical
            | JointKind::Ball
            | JointKind::Distance
            | JointKind::Parallel
            | JointKind::Perpendicular
            | JointKind::Angle,
            None,
        ) => true,
        _ => false,
    };
    ensure!(
        coupling_matches,
        "supply coupling settings matching the selected joint kind"
    );
    ensure!(
        match joint.kind {
            JointKind::Distance => joint.distance_mm.is_some_and(f64::is_finite),
            _ => joint.distance_mm.is_none(),
        },
        "supply distance_mm only for a distance joint"
    );
    ensure!(
        match joint.kind {
            JointKind::Angle => joint
                .angle_deg
                .is_some_and(|angle| (0.0..=180.0).contains(&angle)),
            _ => joint.angle_deg.is_none(),
        },
        "supply angle_deg between 0 and 180 only for an angle joint"
    );
    validate_reference(
        joint.first.subelement.as_deref(),
        joint.first.signature.as_deref(),
    )?;
    validate_reference(
        joint.second.subelement.as_deref(),
        joint.second.signature.as_deref(),
    )
}

fn validate_reference(subelement: Option<&str>, signature: Option<&str>) -> Result<()> {
    if let Some(name) = subelement {
        let digits = ["Face", "Edge", "Vertex"]
            .into_iter()
            .find_map(|prefix| name.strip_prefix(prefix));
        ensure!(
            digits.is_some_and(|digits| {
                (1..=9).contains(&digits.len())
                    && !digits.starts_with('0')
                    && digits.bytes().all(|byte| byte.is_ascii_digit())
            }),
            "use a numbered FreeCAD face, edge, or vertex name"
        );
    }
    if let Some(signature) = signature {
        ensure!(
            subelement.is_some_and(|name| name.starts_with("Face") || name.starts_with("Edge")),
            "a signature requires a face or edge"
        );
        ensure!(
            signature.len() == 64
                && signature
                    .bytes()
                    .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)),
            "use a signature returned by list_subelements"
        );
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use serde_json::{from_value, json};

    use super::*;

    #[test]
    fn validates_assembly_request_fields_in_rust() {
        let page =
            from_value(json!({"document_id": "Doc", "assembly_id": "Assembly", "limit": 51}))
                .unwrap();
        assert!(validate(&Command::InspectAssembly(page)).is_err());
        let pose = from_value(
            json!({"document_id": "Doc", "assembly_id": "Assembly", "joint_id": "Joint"}),
        )
        .unwrap();
        assert!(validate(&Command::SetAssemblyJointPosition(pose)).is_err());
        let mut joint = json!({
            "document_id": "Doc", "assembly_id": "Assembly", "joint": {
                "kind": "slider",
                "first": { "component_id": "Base", "subelement": "Face2", "signature": "a".repeat(64) },
                "second": { "component_id": "Jaw" }
            }
        });
        assert!(
            validate(&Command::CreateAssemblyJoint(
                from_value(joint.clone()).unwrap()
            ))
            .is_ok()
        );
        joint["joint"]["first"]["subelement"] = json!("Face0");
        assert!(
            validate(&Command::CreateAssemblyJoint(
                from_value(joint.clone()).unwrap()
            ))
            .is_err()
        );
        joint["joint"]["first"]["subelement"] = json!("Vertex5");
        assert!(validate(&Command::CreateAssemblyJoint(from_value(joint).unwrap())).is_err());
    }

    #[test]
    fn validates_settings_for_the_selected_native_joint() {
        let mut joint = json!({
            "document_id": "Doc", "assembly_id": "Assembly", "joint": {
                "kind": "distance", "first": { "component_id": "Base" },
                "second": { "component_id": "Follower" }
            }
        });
        let check = |data| validate(&Command::CreateAssemblyJoint(from_value(data).unwrap()));
        assert!(check(joint.clone()).is_err());
        joint["joint"]["distance_mm"] = json!(-4.0);
        assert!(check(joint.clone()).is_ok());
        joint["joint"]["kind"] = json!("rack_pinion");
        joint["joint"]["coupling"] = json!({"kind": "rack_pinion", "pitch_radius_mm": 4.0});
        assert!(check(joint.clone()).is_err());
        joint["joint"]
            .as_object_mut()
            .unwrap()
            .remove("distance_mm");
        assert!(check(joint).is_ok());
    }
}
