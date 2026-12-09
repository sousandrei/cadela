use rmcp::{
    handler::server::{
        tool::schema_for_output,
        wrapper::{Json, Parameters},
    },
    model::{CallToolResult, ContentBlock},
    tool, tool_router,
};

use crate::rpc::{CaptureView, Command, GetSelection};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = viewport_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Capture a PNG of the document's current 3D view without changing its camera. The image is returned as MCP image content.",
        output_schema = schema_for_output::<output::CaptureMetadata>(),
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn capture_view(&self, Parameters(args): Parameters<CaptureView>) -> CallToolResult {
        let captured = match tool_result::<output::CapturedView>(
            self.options.model(Command::CaptureView(args)).await,
        ) {
            Ok(Json(captured)) => captured,
            Err(error) => return error,
        };
        match serde_json::to_value(captured.metadata) {
            Ok(metadata) => {
                let mut result = CallToolResult::structured(metadata);
                result
                    .content
                    .push(ContentBlock::image(captured.image_base64, "image/png"));
                result
            }
            Err(error) => CallToolResult::error(vec![ContentBlock::text(format!(
                "Could not encode viewport metadata: {error}"
            ))]),
        }
    }

    #[tool(
        description = "Read the current selection in a FreeCAD document, including selected faces, edges, and vertices. Omit the document ID for the active document.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn get_selection(
        &self,
        Parameters(args): Parameters<GetSelection>,
    ) -> Result<Json<output::Selection>, CallToolResult> {
        tool_result(self.options.model(Command::GetSelection(args)).await)
    }
}
