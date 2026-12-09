use std::collections::BTreeMap;

use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};

use super::{
    CadelaServer,
    output::{ExportedFile, ObjectIdentity},
    tool_result,
};
use crate::rpc::{Command, techdraw::*};

#[derive(Deserialize, Serialize, JsonSchema)]
struct DrawingView {
    #[serde(flatten)]
    identity: ObjectIdentity,
    page_id: String,
    projection_ids: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DrawingDimension {
    #[serde(flatten)]
    identity: ObjectIdentity,
    view_id: Option<String>,
    references: Vec<String>,
    broken_references: Vec<String>,
    valid: bool,
    status: String,
    value_mm: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DrawingPage {
    #[serde(flatten)]
    identity: ObjectIdentity,
    width_mm: f64,
    height_mm: f64,
    title_block: BTreeMap<String, String>,
    views: Vec<ObjectIdentity>,
    dimensions: Vec<DrawingDimension>,
    truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DrawingEdge {
    reference: String,
    length_mm: f64,
    center_mm: [f64; 2],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DrawingEdges {
    #[serde(flatten)]
    identity: ObjectIdentity,
    edges: Vec<DrawingEdge>,
    next_offset: Option<u32>,
}

#[tool_router(router = techdraw_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a native landscape A4 or A3 TechDraw page with an editable title block.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_drawing_page(
        &self,
        Parameters(args): Parameters<CreateDrawingPage>,
    ) -> Result<Json<DrawingPage>, CallToolResult> {
        tool_result(self.options.model(Command::CreateDrawingPage(args)).await)
    }

    #[tool(
        description = "Read a drawing page's size, editable title-block fields, views, and dimension values or broken references.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_drawing_page(
        &self,
        Parameters(args): Parameters<DrawingPageTarget>,
    ) -> Result<Json<DrawingPage>, CallToolResult> {
        tool_result(self.options.model(Command::InspectDrawingPage(args)).await)
    }

    #[tool(
        description = "Set fields from the drawing page's editable title block in one Undo step.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_drawing_title_block(
        &self,
        Parameters(args): Parameters<SetDrawingTitleBlock>,
    ) -> Result<Json<DrawingPage>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::SetDrawingTitleBlock(args))
                .await,
        )
    }

    #[tool(
        description = "Add an associative projection, orthographic projection group, section, or detail to a TechDraw page. Group results include member view IDs for dimensioning.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_drawing_view(
        &self,
        Parameters(args): Parameters<CreateDrawingView>,
    ) -> Result<Json<DrawingView>, CallToolResult> {
        tool_result(self.options.model(Command::CreateDrawingView(args)).await)
    }

    #[tool(
        description = "List projected edge references and geometry for assigning TechDraw dimensions. Edge indices are zero-based and local to the view.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_drawing_view(
        &self,
        Parameters(args): Parameters<InspectDrawingView>,
    ) -> Result<Json<DrawingEdges>, CallToolResult> {
        tool_result(self.options.model(Command::InspectDrawingView(args)).await)
    }

    #[tool(
        description = "Add a native associative extent, linear, radius, or diameter dimension. Use inspect_drawing_view to discover projected edges.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_drawing_dimension(
        &self,
        Parameters(args): Parameters<AddDrawingDimension>,
    ) -> Result<Json<DrawingDimension>, CallToolResult> {
        tool_result(self.options.model(Command::AddDrawingDimension(args)).await)
    }

    #[tool(
        description = "Add a text annotation at a page position in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_drawing_annotation(
        &self,
        Parameters(args): Parameters<AddDrawingAnnotation>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::AddDrawingAnnotation(args))
                .await,
        )
    }

    #[tool(
        description = "Export a TechDraw page to a new absolute SVG or PDF path. Cadela opens the drawing tab in FreeCAD when needed for rendering.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_drawing(
        &self,
        Parameters(args): Parameters<ExportDrawing>,
    ) -> Result<Json<ExportedFile>, CallToolResult> {
        tool_result(self.options.model(Command::ExportDrawing(args)).await)
    }
}
