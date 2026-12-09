use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{Command, Rotation, Translation};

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
struct JointDefinition {
    kind: JointKind,
    first: Connector,
    second: Connector,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateAssemblyJoint {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    joint: JointDefinition,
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
    joint: JointDefinition,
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
        joint.first.component_id != joint.second.component_id,
        "a joint requires two different component IDs"
    );
    validate_connector(&joint.first)?;
    validate_connector(&joint.second)
}

fn validate_connector(connector: &Connector) -> Result<()> {
    if let Some(name) = connector.subelement.as_deref() {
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
    if let Some(signature) = &connector.signature {
        ensure!(
            connector
                .subelement
                .as_deref()
                .is_some_and(|name| name.starts_with("Face") || name.starts_with("Edge")),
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
}
