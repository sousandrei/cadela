use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{Command, ExportStep, ExportStl, ImportStep};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = interchange_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Import the geometry from an absolute .step or .stp path into an open document as one shape in one Undo step. A file with multiple shapes becomes a compound.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn import_step(
        &self,
        Parameters(args): Parameters<ImportStep>,
    ) -> Result<Json<output::StepImport>, CallToolResult> {
        tool_result(self.options.model(Command::ImportStep(args)).await)
    }

    #[tool(
        description = "Export one object's current geometry in document coordinates to a new absolute .step or .stp path. Use the Body or final feature for a parametric part.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_step(
        &self,
        Parameters(args): Parameters<ExportStep>,
    ) -> Result<Json<output::ExportedFile>, CallToolResult> {
        tool_result(self.options.model(Command::ExportStep(args)).await)
    }

    #[tool(
        description = "Tessellate one object's current geometry in document coordinates and write a binary STL to a new absolute .stl path. Supply linear deflection in millimeters and angular deflection in degrees. Returns triangle count and whether the mesh is closed.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_stl(
        &self,
        Parameters(args): Parameters<ExportStl>,
    ) -> Result<Json<output::StlExport>, CallToolResult> {
        tool_result(self.options.model(Command::ExportStl(args)).await)
    }
}
