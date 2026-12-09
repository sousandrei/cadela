use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{Command, CreateBody, CreatePad, PocketThroughAll};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = part_design_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a Part Design body in an open document and return its object ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_body(
        &self,
        Parameters(args): Parameters<CreateBody>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBody(args)).await)
    }

    #[tool(
        description = "Pad a closed sketch in its Part Design body along the sketch normal in one Undo step. The new Pad's Length property controls thickness.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn pad_sketch(
        &self,
        Parameters(args): Parameters<CreatePad>,
    ) -> Result<Json<output::Pad>, CallToolResult> {
        tool_result(self.options.model(Command::CreatePad(args)).await)
    }

    #[tool(
        description = "Cut a Pocket through all material in one undoable step using a closed sketch in the same Part Design body.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn pocket_through_all(
        &self,
        Parameters(args): Parameters<PocketThroughAll>,
    ) -> Result<Json<output::Pocket>, CallToolResult> {
        tool_result(self.options.model(Command::PocketThroughAll(args)).await)
    }
}
