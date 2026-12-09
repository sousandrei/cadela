use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateLinkedComponent {
    #[schemars(
        description = "Open document that will own the new component.",
        length(min = 1)
    )]
    document_id: String,
    #[schemars(
        description = "Open document containing the source. Omit for a source in the destination document.",
        length(min = 1)
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    source_document_id: Option<String>,
    #[schemars(length(min = 1))]
    source_object_id: String,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MeasureClearance {
    #[schemars(
        description = "Open document containing both objects in a shared coordinate frame.",
        length(min = 1)
    )]
    document_id: String,
    #[schemars(length(min = 1))]
    first_object_id: String,
    #[schemars(length(min = 1))]
    second_object_id: String,
}
