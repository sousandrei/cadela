use rmcp::{
    handler::server::{
        tool::schema_for_output,
        wrapper::{Json, Parameters},
    },
    model::{CallToolResult, ContentBlock},
    tool, tool_router,
};

use crate::rpc::{
    CaptureView, Command, DocumentTarget, GetSelection, SetSelection, SetViewOrientation,
};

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

    #[tool(
        description = "Replace the named document's selection with 1 to 16 whole objects or named faces, edges, or vertices. Other documents keep their selections.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn set_selection(
        &self,
        Parameters(args): Parameters<SetSelection>,
    ) -> Result<Json<output::Selection>, CallToolResult> {
        tool_result(self.options.model(Command::SetSelection(args)).await)
    }

    #[tool(
        description = "Clear the selection in the named FreeCAD document.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn clear_selection(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::Selection>, CallToolResult> {
        tool_result(self.options.model(Command::ClearSelection(args)).await)
    }

    #[tool(
        description = "Fit all visible geometry in the named FreeCAD document's 3D view.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn fit_view(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::FittedView>, CallToolResult> {
        tool_result(self.options.model(Command::FitView(args)).await)
    }

    #[tool(
        description = "Set the named document's 3D camera to an isometric or orthographic view. Use fit_view for framing and capture_view to get a PNG.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn set_view_orientation(
        &self,
        Parameters(args): Parameters<SetViewOrientation>,
    ) -> Result<Json<output::OrientedView>, CallToolResult> {
        tool_result(self.options.model(Command::SetViewOrientation(args)).await)
    }
}
