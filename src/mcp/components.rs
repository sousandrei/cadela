use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{Command, ObjectTarget, components::CreateLinkedComponent};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = component_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a FreeCAD App Link to an existing component in an open document. Use set_object_placement to place the linked instance independently.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_linked_component(
        &self,
        Parameters(args): Parameters<CreateLinkedComponent>,
    ) -> Result<Json<output::LinkedComponent>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateLinkedComponent(args))
                .await,
        )
    }

    #[tool(
        description = "Read a linked component's source document and object IDs, its placement, and whether it inherits the source placement.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_linked_component(
        &self,
        Parameters(args): Parameters<ObjectTarget>,
    ) -> Result<Json<output::LinkedComponent>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::InspectLinkedComponent(args))
                .await,
        )
    }
}
