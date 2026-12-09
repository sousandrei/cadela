use std::path::PathBuf;

use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use crate::rpc::{Scalar, Session};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum AddonState {
    Missing,
    Disabled,
    Installed,
    UpdateAvailable,
    Unmanaged,
    Unknown,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct AddonChange {
    addon: AddonState,
    path: PathBuf,
    changed: bool,
    restart_required: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Status {
    executable: Option<PathBuf>,
    profile: Option<PathBuf>,
    addon_path: Option<PathBuf>,
    addon: AddonState,
    running: bool,
    sessions: Vec<Session>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct OpenSession {
    launched: bool,
    session: Session,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ConnectedSession {
    connected: bool,
    session: Session,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum CloseState {
    Closed,
    CloseRequested,
    NotRunning,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct CloseSession {
    state: CloseState,
    #[serde(skip_serializing_if = "Option::is_none")]
    pid: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Document {
    document_id: String,
    label: String,
    path: Option<PathBuf>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct DocumentList {
    documents: Vec<Document>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ObjectIdentity {
    document_id: String,
    object_id: String,
    #[schemars(length(max = 256))]
    label: String,
    #[serde(default)]
    label_truncated: bool,
    type_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Dimensions {
    length: f64,
    width: f64,
    height: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Object {
    #[serde(flatten)]
    identity: ObjectIdentity,
    dimensions_mm: Option<Dimensions>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Inspection {
    #[serde(flatten)]
    object: Object,
    #[schemars(length(max = 24))]
    properties: Vec<Property>,
    #[schemars(description = "True if the default preview left out additional scalar properties.")]
    properties_truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ObjectPage {
    #[schemars(length(max = 100))]
    objects: Vec<ObjectIdentity>,
    #[schemars(
        description = "Pass this cursor to freecad_list_objects for the next page, or null at the end."
    )]
    next_cursor: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Property {
    name: String,
    type_id: String,
    value: Option<Scalar>,
    unit: Option<String>,
    editable: bool,
    #[serde(default)]
    value_truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct PropertyChange {
    document_id: String,
    object_id: String,
    property: Property,
    changed: bool,
}
