use std::collections::BTreeMap;

use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};

use super::cam_nc::{self, InspectCamNc, NcReport};
use super::{CadelaServer, tool_result};
use crate::rpc::{
    Command,
    cam::{
        AddCamTool, CamJobTarget, ConfigureCamSetup, CopyCamOperation, CreateCamJob,
        ExportCamToolBit, InspectCamPath, ListCamToolAssets, OrderCamOperations, PostprocessCamJob,
        RotaryStock, RotarySurface, SetCamOperation, SimulateCamStock, ThreeAxisOptions,
    },
    cam_dressup::SetCamDressups,
    cam_machine::{
        ExportCamMachine, ImportCamMachine, ListCamMachines, MachineProfile, SelectCamMachine,
        SetCamMachine,
    },
    cam_review::ReviewCamJob,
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
    #[serde(skip_serializing_if = "Option::is_none")]
    indexed_tool_axis: Option<[f64; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    rotary_surface: Option<RotarySurface>,
    tool_id: String,
    faces: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    edges: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    whole_model: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    slot_points_mm: Option<[[f64; 2]; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    facing_pattern: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    step_over_percent: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    three_axis: Option<ThreeAxisOptions>,
    command_count: usize,
    stale: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    start_z_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    final_z_mm: Option<f64>,
    safe_z_mm: f64,
    clearance_z_mm: f64,
    #[serde(default = "active_default")]
    active: bool,
    object_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    peck_depth_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    chip_break: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    feed_retract: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    dwell_s: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    chamfer_width_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    profile_side: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    probe_grid: Option<ProbeGrid>,
    #[serde(skip_serializing_if = "Option::is_none")]
    thread: Option<ThreadSettings>,
    #[serde(skip_serializing_if = "Option::is_none")]
    helix_pitch_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    dressups: Option<Dressups>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ThreadSettings {
    major_diameter_mm: f64,
    pitch_mm: f64,
    passes: u8,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ProbeGrid {
    columns: u8,
    rows: u8,
    log_name: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Dressups {
    ramp_angle_deg: Option<f64>,
    lead: Option<Lead>,
    tabs: Option<Tabs>,
    #[serde(skip_serializing_if = "Option::is_none")]
    dogbone: Option<Dogbone>,
    #[serde(skip_serializing_if = "Option::is_none")]
    array: Option<Array>,
    #[serde(skip_serializing_if = "Option::is_none")]
    mirror: Option<Mirror>,
    #[serde(skip_serializing_if = "Option::is_none")]
    boundary_object_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    plunge_step_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    probe_map_size: Option<[u8; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    drag_knife: Option<DragKnife>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DragKnife {
    blade_offset_mm: f64,
    pivot_lift_mm: f64,
    corner_angle_deg: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Mirror {
    axis: String,
    center_mm: f64,
    keep_original: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Dogbone {
    style: String,
    side: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Array {
    count: u8,
    step_xy_mm: [f64; 2],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Lead {
    in_mm: Option<f64>,
    out_mm: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Tabs {
    width_mm: f64,
    height_mm: f64,
    positions_xy_mm: Vec<[f64; 2]>,
}

fn active_default() -> bool {
    true
}

fn work_offset_default() -> String {
    "G54".into()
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
    #[serde(default)]
    object_ids: Vec<String>,
    #[serde(default = "work_offset_default")]
    work_offset: String,
    #[serde(default)]
    flip_z: bool,
    #[serde(default)]
    fixture_ids: Vec<String>,
    stock_object_id: Option<String>,
    max_spindle_rpm: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    machine_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    work_origin_machine_mm: Option<[f64; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    machine_work_offset: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    rotary_stock: Option<RotaryStock>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MachineEntry {
    machine_id: String,
    profile: MachineProfile,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MachineLibrary {
    machines: Vec<MachineEntry>,
    native_machine_names: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct PostInventory {
    postprocessors: Vec<PostEntry>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct PostEntry {
    postprocessor: String,
    process: String,
    interface: String,
    status: String,
    prerequisites: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct StockResult {
    document_id: String,
    job_id: String,
    stock_object_id: Option<String>,
    operation_ids: Vec<String>,
    input_volume_mm3: f64,
    remaining_volume_mm3: f64,
    removed_volume_mm3: f64,
    chord_error_mm: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    excess_volume_mm3: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Lower-bound gouge estimate at the simulation resolution. A zero value cannot rule out a gouge."
    )]
    gouge_volume_mm3: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    gouge_estimate: Option<GougeEstimate>,
    #[serde(skip_serializing_if = "Option::is_none")]
    deviation_samples: Option<Vec<StockSample>>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SimulationRun {
    document_id: String,
    job_id: String,
    state: SimulationState,
    phase: String,
    result: Option<StockResult>,
    error: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SimulationState {
    Running,
    Completed,
    Cancelled,
    Failed,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum GougeEstimate {
    LowerBoundAtSamplingResolution,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct StockSample {
    xy_mm: [f64; 2],
    model_z_mm: Option<f64>,
    stock_z_mm: Option<f64>,
    deviation_mm: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct AssetPage {
    asset_ids: Vec<String>,
    next_offset: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ToolFile {
    path: String,
    size_bytes: u64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Move {
    code: String,
    coordinates_mm: BTreeMap<String, f64>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    rotary_deg: BTreeMap<String, f64>,
    feed_mm_min: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    dwell_s: Option<f64>,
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
    #[serde(skip_serializing_if = "Option::is_none")]
    machine_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ReviewFinding {
    code: String,
    message: String,
    operation_id: Option<String>,
    #[schemars(description = "One-based motion number in inspect_cam_path.")]
    move_index: Option<u32>,
    fixture_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ReviewTravel {
    minimum_mm: [f64; 3],
    maximum_mm: [f64; 3],
    work_origin_machine_mm: [f64; 3],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Review {
    document_id: String,
    job_id: String,
    work_offset: String,
    stock_object_id: Option<String>,
    stock_source_job_id: Option<String>,
    path_current: bool,
    travel: Option<ReviewTravel>,
    travel_checked: bool,
    fixtures_checked: bool,
    #[schemars(
        description = "False when the stored path is stale, a path cannot be evaluated, or the review reaches a limit."
    )]
    review_complete: bool,
    findings: Vec<ReviewFinding>,
}

#[tool_router(router = cam_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "List native and legacy CAM posts in the installed FreeCAD build, with process, prerequisites, and Cadela verification status.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_cam_postprocessors(&self) -> Result<Json<PostInventory>, CallToolResult> {
        tool_result(self.options.model(Command::ListCamPostprocessors).await)
    }

    #[tool(
        description = "List editable CAM machine profiles in a document and the names of installed native FreeCAD machine definitions.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_cam_machines(
        &self,
        Parameters(args): Parameters<ListCamMachines>,
    ) -> Result<Json<MachineLibrary>, CallToolResult> {
        tool_result(self.options.model(Command::ListCamMachines(args)).await)
    }

    #[tool(
        description = "Import a compatible three-axis milling machine from a local FreeCAD .fcm file or an installed library definition. Imports the controlled settings into a new document profile.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn import_cam_machine(
        &self,
        Parameters(args): Parameters<ImportCamMachine>,
    ) -> Result<Json<MachineEntry>, CallToolResult> {
        tool_result(self.options.model(Command::ImportCamMachine(args)).await)
    }

    #[tool(
        description = "Export a document milling machine profile as a native FreeCAD .fcm file. Requires a new absolute destination.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_cam_machine(
        &self,
        Parameters(args): Parameters<ExportCamMachine>,
    ) -> Result<Json<ToolFile>, CallToolResult> {
        tool_result(self.options.model(Command::ExportCamMachine(args)).await)
    }

    #[tool(
        description = "Create or update a reusable three-axis machine profile in the document. Set its controller, toolhead, travel limits, and output options.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_cam_machine(
        &self,
        Parameters(args): Parameters<SetCamMachine>,
    ) -> Result<Json<MachineEntry>, CallToolResult> {
        tool_result(self.options.model(Command::SetCamMachine(args)).await)
    }

    #[tool(
        description = "Assign a document machine profile and the actual machine coordinates of the job's work offset. Omit both to detach the machine.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn select_cam_machine(
        &self,
        Parameters(args): Parameters<SelectCamMachine>,
    ) -> Result<Json<Job>, CallToolResult> {
        tool_result(self.options.model(Command::SelectCamMachine(args)).await)
    }

    #[tool(
        description = "Inspect an NC program or custom block offline. Reports recognized milling and rotary codes and unsupported lines. This checks syntax within a limited subset.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_cam_nc(
        &self,
        Parameters(args): Parameters<InspectCamNc>,
    ) -> Result<Json<NcReport>, CallToolResult> {
        cam_nc::inspect(args).map(Json).map_err(super::tool_error)
    }

    #[tool(
        description = "List native tool bits, tool shapes, or libraries from the local or bundled FreeCAD CAM asset store. Tool bit IDs can be used in add_cam_tool.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_cam_tool_assets(
        &self,
        Parameters(args): Parameters<ListCamToolAssets>,
    ) -> Result<Json<AssetPage>, CallToolResult> {
        tool_result(self.options.model(Command::ListCamToolAssets(args)).await)
    }

    #[tool(
        description = "Save a setup's tool bit geometry and presets to a new FreeCAD .fctb file for reuse.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_cam_tool_bit(
        &self,
        Parameters(args): Parameters<ExportCamToolBit>,
    ) -> Result<Json<ToolFile>, CallToolResult> {
        tool_result(self.options.model(Command::ExportCamToolBit(args)).await)
    }

    #[tool(
        description = "Update an existing milling setup's work offset, orientation, stock allowances or supplied stock solid, fixtures and spindle limit. Generate paths again after changing the setup.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn configure_cam_setup(
        &self,
        Parameters(args): Parameters<ConfigureCamSetup>,
    ) -> Result<Json<Job>, CallToolResult> {
        tool_result(self.options.model(Command::ConfigureCamSetup(args)).await)
    }

    #[tool(
        description = "Simulate remaining stock for flat, indexed, and ball-end rotary paths. Run the entire setup or stop after one operation. Compare excess and gouge estimates against the model and optionally save a solid.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn simulate_cam_stock(
        &self,
        Parameters(args): Parameters<SimulateCamStock>,
    ) -> Result<Json<StockResult>, CallToolResult> {
        tool_result(self.options.model(Command::SimulateCamStock(args)).await)
    }

    #[tool(
        description = "Start a background stock simulation for an existing CAM job. Poll inspect_cam_stock_simulation for the phase and result.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn start_cam_stock_simulation(
        &self,
        Parameters(args): Parameters<SimulateCamStock>,
    ) -> Result<Json<SimulationRun>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::StartCamStockSimulation(args))
                .await,
        )
    }

    #[tool(
        description = "Inspect the phase, result or error of the latest background stock simulation for a CAM job.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_cam_stock_simulation(
        &self,
        Parameters(args): Parameters<CamJobTarget>,
    ) -> Result<Json<SimulationRun>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::InspectCamStockSimulation(args))
                .await,
        )
    }

    #[tool(
        description = "Cancel a background stock simulation between geometry batches. Cancelling leaves the document unchanged.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn cancel_cam_stock_simulation(
        &self,
        Parameters(args): Parameters<CamJobTarget>,
    ) -> Result<Json<SimulationRun>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CancelCamStockSimulation(args))
                .await,
        )
    }

    #[tool(
        description = "Create a FreeCAD CAM job with a work origin, stock and clearance heights. Supply rotary_stock to use a cylinder centered on the A or B axis.",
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
        description = "Add a native CAM tool with explicit tool number, geometry, feeds, rapid speed, and spindle speed. Use a matching tool bit asset for specialty cutter geometry and tap pitch.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_cam_tool(
        &self,
        Parameters(args): Parameters<AddCamTool>,
    ) -> Result<Json<Tool>, CallToolResult> {
        tool_result(self.options.model(Command::AddCamTool(args)).await)
    }

    #[tool(
        description = "Create or update a FreeCAD CAM operation. Use list_subelements to select geometry. Set indexed_tool_axis for tilted operations, or rotary_surface for continuous fourth-axis surfacing. Use three_axis for roughing allowance, rest machining, and finishing strategies. Knife profiles require a drag-knife tool and dress-up.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_cam_operation(
        &self,
        Parameters(args): Parameters<SetCamOperation>,
    ) -> Result<Json<Operation>, CallToolResult> {
        tool_result(self.options.model(Command::SetCamOperation(args)).await)
    }

    #[tool(
        description = "Set CAM dogbones, tangent leads, holding tabs, ramps, plunge milling, mirrors, arrays, solid boundaries, drag-knife swivel compensation, or probe-map Z correction. Omitted dress-ups are removed. Generate the job before posting.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_cam_dressups(
        &self,
        Parameters(args): Parameters<SetCamDressups>,
    ) -> Result<Json<Operation>, CallToolResult> {
        tool_result(self.options.model(Command::SetCamDressups(args)).await)
    }

    #[tool(
        description = "Duplicate the editable base milling operation with its tool and geometry references. The new operation is appended to the job with its own operation ID. Apply any dress-ups separately.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn copy_cam_operation(
        &self,
        Parameters(args): Parameters<CopyCamOperation>,
    ) -> Result<Json<Operation>, CallToolResult> {
        tool_result(self.options.model(Command::CopyCamOperation(args)).await)
    }

    #[tool(
        description = "Review a flat, indexed, or continuous rotary CAM setup offline for stale inputs, invalid motion, travel, and fixture collisions. Optional holder dimensions add clearance checks against fixtures and initial stock. Findings identify operations and moves.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn review_cam_job(
        &self,
        Parameters(args): Parameters<ReviewCamJob>,
    ) -> Result<Json<Review>, CallToolResult> {
        tool_result(self.options.model(Command::ReviewCamJob(args)).await)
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
        description = "Inspect native toolpath commands in pages. Coordinates are in the operation frame and rotary words are unwound degrees. Inspect drilling positions and clearance or retract moves before postprocessing.",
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
