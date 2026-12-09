use std::collections::BTreeMap;

use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};

use super::{CadelaServer, tool_result};
use crate::rpc::{
    Command,
    cam::{
        AddCamTool, CamJobTarget, CreateCamJob, InspectCamPath, OrderCamOperations,
        PostprocessCamJob, SetCamOperation,
    },
};

#[derive(Deserialize, Serialize, JsonSchema)]
struct Bounds {
    minimum: [f64; 3],
    maximum: [f64; 3],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Tool {
    tool_id: String,
    tool_number: u16,
    kind: String,
    diameter_mm: f64,
    cut_length_mm: f64,
    length_mm: f64,
    feed_mm_min: f64,
    plunge_mm_min: f64,
    rapid_mm_min: f64,
    spindle_rpm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Operation {
    operation_id: String,
    kind: String,
    tool_id: String,
    faces: Vec<String>,
    command_count: usize,
    stale: bool,
    start_z_mm: f64,
    final_z_mm: f64,
    safe_z_mm: f64,
    clearance_z_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Job {
    document_id: String,
    job_id: String,
    object_id: String,
    origin_mm: [f64; 3],
    rotation_deg: f64,
    stock_bounds_mm: Bounds,
    stale: bool,
    operations: Vec<Operation>,
    tools: Vec<Tool>,
    postprocessors: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Move {
    code: String,
    coordinates_mm: BTreeMap<String, f64>,
    feed_mm_min: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Path {
    operation: Operation,
    bounds_mm: Option<Bounds>,
    total: usize,
    next_offset: Option<usize>,
    moves: Vec<Move>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Program {
    path: String,
    size_bytes: u64,
    postprocessor: String,
    units: String,
    operation_count: usize,
}

#[tool_router(router = cam_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a native three-axis milling job with one solid, an explicit G54 origin and XY orientation, rectangular stock, and safe and clearance planes.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_cam_job(
        &self,
        Parameters(args): Parameters<CreateCamJob>,
    ) -> Result<Json<Job>, CallToolResult> {
        tool_result(self.options.model(Command::CreateCamJob(args)).await)
    }

    #[tool(
        description = "Inspect the CAM job setup, stock bounds in job coordinates, configured tools, ordered operations, and generation status.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_cam_job(
        &self,
        Parameters(args): Parameters<CamJobTarget>,
    ) -> Result<Json<Job>, CallToolResult> {
        tool_result(self.options.model(Command::InspectCamJob(args)).await)
    }

    #[tool(
        description = "Add a native end mill or drill with explicit tool number, geometry, feeds, rapid speed, and spindle speed.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_cam_tool(
        &self,
        Parameters(args): Parameters<AddCamTool>,
    ) -> Result<Json<Tool>, CallToolResult> {
        tool_result(self.options.model(Command::AddCamTool(args)).await)
    }

    #[tool(
        description = "Create or update a facing, drilling, pocketing, or profiling operation. Use list_subelements on the original solid to select any required faces.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_cam_operation(
        &self,
        Parameters(args): Parameters<SetCamOperation>,
    ) -> Result<Json<Operation>, CallToolResult> {
        tool_result(self.options.model(Command::SetCamOperation(args)).await)
    }

    #[tool(
        description = "Set machining order using every operation ID from inspect_cam_job.",
        annotations(
            idempotent_hint = true,
            destructive_hint = true,
            open_world_hint = false
        )
    )]
    async fn order_cam_operations(
        &self,
        Parameters(args): Parameters<OrderCamOperations>,
    ) -> Result<Json<Job>, CallToolResult> {
        tool_result(self.options.model(Command::OrderCamOperations(args)).await)
    }

    #[tool(
        description = "Regenerate and check FreeCAD toolpaths. After a geometry change, review operation face selections with set_cam_operation before generating again.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn generate_cam_paths(
        &self,
        Parameters(args): Parameters<CamJobTarget>,
    ) -> Result<Json<Job>, CallToolResult> {
        tool_result(self.options.model(Command::GenerateCamPaths(args)).await)
    }

    #[tool(
        description = "Preview one generated toolpath as paginated native motion commands and job-coordinate bounds. Inspect drilling positions and clearance or retract moves before postprocessing.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_cam_path(
        &self,
        Parameters(args): Parameters<InspectCamPath>,
    ) -> Result<Json<Path>, CallToolResult> {
        tool_result(self.options.model(Command::InspectCamPath(args)).await)
    }

    #[tool(
        description = "Write a new offline G-code file from current toolpaths using the explicitly selected built-in LinuxCNC profile and units. Review or dry run the program for the actual machine setup.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn postprocess_cam_job(
        &self,
        Parameters(args): Parameters<PostprocessCamJob>,
    ) -> Result<Json<Program>, CallToolResult> {
        tool_result(self.options.model(Command::PostprocessCamJob(args)).await)
    }
}
