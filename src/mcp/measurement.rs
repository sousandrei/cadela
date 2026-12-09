use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{Command, MeasureObject, MeasureSubelement};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = measurement_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Measure an object's axis-aligned bounding box in millimeters and its solid volume in cubic millimeters. The volume is null for shapes without solids.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn measure_object(
        &self,
        Parameters(args): Parameters<MeasureObject>,
    ) -> Result<Json<output::Measurement>, CallToolResult> {
        tool_result(self.options.model(Command::MeasureObject(args)).await)
    }

    #[tool(
        description = "Read a current FreeCAD face's area in square millimeters or an edge's length in millimeters. Use a name such as Face1 or Edge2 from the current topology.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn measure_subelement(
        &self,
        Parameters(args): Parameters<MeasureSubelement>,
    ) -> Result<Json<output::SubelementMeasurement>, CallToolResult> {
        tool_result(self.options.model(Command::MeasureSubelement(args)).await)
    }
}
