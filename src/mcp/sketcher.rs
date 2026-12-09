use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{Command, CreateCircleSketch, CreateRectangleSketch};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = sketcher_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a fully constrained rectangle on a Part Design body's XY plane, anchored at the origin with named Width and Height dimensions in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_rectangle_sketch(
        &self,
        Parameters(args): Parameters<CreateRectangleSketch>,
    ) -> Result<Json<output::RectangleSketch>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateRectangleSketch(args))
                .await,
        )
    }

    #[tool(
        description = "Create a fully constrained circle on a Part Design body's XY plane with an explicit center and diameter in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_circle_sketch(
        &self,
        Parameters(args): Parameters<CreateCircleSketch>,
    ) -> Result<Json<output::CircleSketch>, CallToolResult> {
        tool_result(self.options.model(Command::CreateCircleSketch(args)).await)
    }
}
