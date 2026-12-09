use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{Command, validation::valid_id};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ListMaterials {
    #[schemars(length(min = 1, max = 80))]
    #[serde(skip_serializing_if = "Option::is_none")]
    query: Option<String>,
    #[serde(default)]
    offset: u32,
    #[schemars(range(min = 1, max = 30))]
    #[serde(skip_serializing_if = "Option::is_none")]
    limit: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AssignMaterial {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(
        description = "Material UUID returned by list_materials.",
        pattern("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")
    )]
    material_uuid: String,
    #[schemars(description = "Apply the catalog appearance as well as the physical material.")]
    #[serde(default)]
    apply_appearance: bool,
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    match command {
        Command::ListMaterials(args) => {
            ensure!(
                args.offset <= i32::MAX as u32
                    && args.limit.is_none_or(|limit| (1..=30).contains(&limit)),
                "use a valid material page offset and a limit of 1 to 30"
            );
            ensure!(
                args.query
                    .as_deref()
                    .is_none_or(|query| valid_id(query) && query.chars().count() <= 80),
                "use a nonempty material search of at most 80 characters"
            );
        }
        Command::AssignMaterial(args) => {
            ensure!(
                valid_id(&args.document_id) && valid_id(&args.object_id),
                "use nonempty document and object IDs"
            );
            ensure!(
                uuid::Uuid::parse_str(&args.material_uuid).is_ok_and(|id| id
                    .hyphenated()
                    .to_string()
                    .eq_ignore_ascii_case(&args.material_uuid)),
                "use a hyphenated material UUID"
            );
        }
        Command::InspectMaterial(args) => {
            ensure!(
                valid_id(&args.document_id) && valid_id(&args.object_id),
                "use nonempty document and object IDs"
            );
        }
        _ => {}
    }
    Ok(())
}
