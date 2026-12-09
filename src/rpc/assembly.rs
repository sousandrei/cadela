use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{Rotation, Translation};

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
