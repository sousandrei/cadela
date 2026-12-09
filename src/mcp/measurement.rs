use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{
    Command, InspectShape, ListSubelements, MeasureObject, MeasureSubelement, ResolveSubelement,
    components::MeasureClearance,
};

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

    #[tool(
        description = "List a page of numbered faces or edges in document coordinates. Faces report area, center, and a normal when planar. Edges report length and center. Use next_offset for the next page.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_subelements(
        &self,
        Parameters(args): Parameters<ListSubelements>,
    ) -> Result<Json<output::SubelementPage>, CallToolResult> {
        tool_result(self.options.model(Command::ListSubelements(args)).await)
    }

    #[tool(
        description = "Resolve an unchanged face or edge on the same object by its document-coordinate signature from list_subelements. Returns candidate names if the result is ambiguous.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn resolve_subelement(
        &self,
        Parameters(args): Parameters<ResolveSubelement>,
    ) -> Result<Json<output::ResolvedSubelement>, CallToolResult> {
        tool_result(self.options.model(Command::ResolveSubelement(args)).await)
    }

    #[tool(
        description = "Validate an object's shape and count solids, shells, wires, and faces. Optionally estimate solid mass using an explicit uniform density.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_shape(
        &self,
        Parameters(args): Parameters<InspectShape>,
    ) -> Result<Json<output::ShapeInspection>, CallToolResult> {
        tool_result(self.options.model(Command::InspectShape(args)).await)
    }

    #[tool(
        description = "Measure the minimum clearance between two solids in the same document. Reports separation, touching, or overlapping solid volume with distances in millimeters.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn measure_clearance(
        &self,
        Parameters(args): Parameters<MeasureClearance>,
    ) -> Result<Json<output::Clearance>, CallToolResult> {
        tool_result(self.options.model(Command::MeasureClearance(args)).await)
    }
}
