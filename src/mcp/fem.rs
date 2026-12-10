use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;

use super::{CadelaServer, tool_result};
use crate::rpc::{
    Command,
    fem::{
        ConfigureFemMesh, CreateFemAnalysis, CreateMultipartFemAnalysis, ExportFemResults,
        ExportFemSolverFiles, FemAnalysisTarget, FemRunTarget, ListFemResultFrames, ReadFemResults,
        ReadSavedFemResult, RepairFemMaterialRegions, SaveFemResult, SavedFemResultTarget,
        SetFemMeshRegion, StartFemAnalysis,
    },
    fem_post,
};

#[derive(Deserialize, Serialize, JsonSchema)]
struct Analysis {
    document_id: String,
    analysis_id: String,
    mesh_id: String,
    solver_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct AnalysisReference {
    member_id: String,
    member_label: String,
    property_name: String,
    object_id: Option<String>,
    element: Option<String>,
    valid: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct AnalysisInspection {
    #[serde(flatten)]
    analysis: Analysis,
    source_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    analysis_type: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    solver: Option<String>,
    region_object_ids: Vec<String>,
    references: Vec<AnalysisReference>,
    missing_reference_count: u32,
    truncated: bool,
    mesh_settings: Option<MeshSettings>,
    #[serde(default)]
    saved_result_ids: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshRegion {
    region_id: String,
    element_size_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshSettings {
    min_element_size_mm: f64,
    max_element_size_mm: f64,
    element_order: u8,
    #[serde(skip_serializing_if = "Option::is_none")]
    hex_divisions: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    element_dimension: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    model_space: Option<String>,
    regions: Vec<MeshRegion>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum State {
    Running,
    Completed,
    Failed,
    Canceled,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Phase {
    Meshing,
    Converting,
    Solving,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshSummary {
    nodes: u32,
    volume_elements: u32,
    #[schemars(description = "Minimum corner-node mean ratio across tetrahedra, from 0 to 1.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    min_tetra_mean_ratio: Option<f64>,
    #[schemars(description = "Minimum scaled corner Jacobian across hexahedra, from 0 to 1.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    min_hexa_scaled_jacobian: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    surface_elements: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    line_elements: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Minimum triangle corner-node mean ratio on a surface mesh, from 0 to 1."
    )]
    min_triangle_mean_ratio: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Reaction {
    node_set: String,
    force_n: [f64; 3],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SectionResult {
    surface_set: String,
    force_n: [f64; 3],
    moment_about_origin_n_mm: [f64; 3],
    area_mm2: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Summary {
    max_displacement_mm: f64,
    max_von_mises_mpa: f64,
    reactions: Vec<Reaction>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    sections: Vec<SectionResult>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ModalFrequency {
    mode: u32,
    frequency_hz: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct BucklingFactor {
    mode: u32,
    load_factor: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct EigenSolution {
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    frequencies: Vec<ModalFrequency>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    buckling_factors: Vec<BucklingFactor>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ThermalSolution {
    time_s: f64,
    min_temperature_k: f64,
    max_temperature_k: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct IncrementProgress {
    step: u32,
    increment: u32,
    attempt: u32,
    iterations: u32,
    total_time_s: f64,
    increment_size_s: f64,
    accepted: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Run {
    document_id: String,
    analysis_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    source_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    mesher: Option<String>,
    run_id: String,
    input_revision: String,
    max_element_size_mm: f64,
    element_order: Option<u8>,
    mesh_revision: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    hex_divisions: Option<u32>,
    state: State,
    phase: Phase,
    stale: bool,
    gmsh_version: Option<String>,
    calculix_version: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    solver: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    solver_version: Option<String>,
    mesh: Option<MeshSummary>,
    result: Option<Summary>,
    #[serde(skip_serializing_if = "Option::is_none")]
    analysis_type: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    eigen_solution: Option<EigenSolution>,
    #[serde(skip_serializing_if = "Option::is_none")]
    thermal_solution: Option<ThermalSolution>,
    #[serde(skip_serializing_if = "Option::is_none")]
    increment_progress: Option<IncrementProgress>,
    diagnostic: Option<String>,
    log_tail: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct NodeResult {
    node_id: u32,
    position_mm: [f64; 3],
    #[serde(skip_serializing_if = "Option::is_none")]
    displacement_mm: Option<[f64; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    mode_shape: Option<[f64; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    von_mises_mpa: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    temperature_k: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ResultFrameKind {
    Static,
    Increment,
    Modal,
    Buckling,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ResultFrame {
    index: u32,
    kind: ResultFrameKind,
    fields: Vec<String>,
    time_s: Option<f64>,
    mode: Option<u32>,
    frequency_hz: Option<f64>,
    load_factor: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ResultFrames {
    stale: bool,
    total: u32,
    next_offset: Option<u32>,
    frames: Vec<ResultFrame>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Results {
    stale: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    frame: Option<ResultFrame>,
    total: u32,
    next_offset: Option<u32>,
    nodes: Vec<NodeResult>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ResultsFile {
    path: String,
    size_bytes: u64,
    stale: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SavedResult {
    document_id: String,
    result_id: String,
    analysis_id: String,
    mesh_id: String,
    run_id: String,
    input_revision: String,
    mesh_revision: String,
    max_element_size_mm: f64,
    element_order: u8,
    gmsh_version: String,
    calculix_version: String,
    mesh: MeshSummary,
    result: Option<Summary>,
    #[serde(skip_serializing_if = "Option::is_none")]
    frame: Option<ResultFrame>,
    stale: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ResultPipeline {
    document_id: String,
    pipeline_id: String,
    output_id: String,
    result_ids: Vec<String>,
    filter_ids: Vec<String>,
    run_id: String,
    input_revision: String,
    mesh_revision: String,
    gmsh_version: String,
    calculix_version: String,
    element_order: u8,
    field: fem_post::Field,
    unit: String,
    displayed_field: String,
    visible: bool,
    frame: Option<ResultFrame>,
    frame_index: u32,
    frame_count: u32,
    point_count: u32,
    cell_count: u32,
    #[schemars(description = "Minimum and maximum for X, Y, and Z, in that order.")]
    bounds_mm: Option<[f64; 6]>,
    playing: bool,
    stale: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct FieldExtremum {
    position_mm: [f64; 3],
    value: Vec<f64>,
    #[schemars(description = "Vector norm for vector fields, or the signed scalar value.")]
    magnitude: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct FieldSample {
    position_mm: [f64; 3],
    #[schemars(description = "Null if the point is outside the evaluated mesh.")]
    value: Option<Vec<f64>>,
    reference_value: Option<Vec<f64>>,
    difference_magnitude: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct FieldIntegral {
    #[schemars(
        description = "Length, area, or volume unit. Multiply it by the field unit for the integral."
    )]
    measure: String,
    size: f64,
    value: Vec<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ResultPipelineQuery {
    pipeline: ResultPipeline,
    reference: Option<ResultPipeline>,
    minimum: Option<FieldExtremum>,
    maximum: Option<FieldExtremum>,
    samples: Vec<FieldSample>,
    rms_difference: Option<f64>,
    integral: Option<FieldIntegral>,
    #[schemars(description = "Unfiltered source reactions and section resultants when available.")]
    source_summary: Option<Summary>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ResultPipelineFile {
    path: String,
    size_bytes: u64,
    #[schemars(
        description = "Unit of the selected field in the exported VTU. Coordinates are in millimeters."
    )]
    field_unit: String,
    #[schemars(
        description = "Multiply exported field values by this number to get pipeline.unit."
    )]
    scale_to_query_unit: f64,
    pipeline: ResultPipeline,
}

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct CompareFemRuns {
    document_id: String,
    #[schemars(length(min = 2, max = 4))]
    run_ids: Vec<String>,
}

#[derive(Serialize, JsonSchema)]
struct RefinementStep {
    run_id: String,
    max_element_size_mm: f64,
    mesh_revision: Option<String>,
    mesh: MeshSummary,
    result: Summary,
    displacement_change_percent: Option<f64>,
    stress_change_percent: Option<f64>,
}

#[derive(Serialize, JsonSchema)]
struct FemConvergence {
    document_id: String,
    analysis_id: String,
    input_revision: String,
    element_order: Option<u8>,
    gmsh_version: String,
    solver: String,
    solver_version: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    calculix_version: Option<String>,
    steps: Vec<RefinementStep>,
}

fn percent_change(previous: f64, current: f64) -> Option<f64> {
    let change = (current - previous) / previous.abs() * 100.0;
    change.is_finite().then_some(change)
}

fn solver_identity(run: &Run) -> Option<(&str, &str)> {
    let version = run
        .solver_version
        .as_deref()
        .or(run.calculix_version.as_deref())?;
    let solver = run
        .solver
        .as_deref()
        .or_else(|| run.calculix_version.as_ref().map(|_| "calculix"))?;
    Some((solver, version))
}

async fn convergence(
    server: &CadelaServer,
    args: CompareFemRuns,
) -> anyhow::Result<FemConvergence> {
    use anyhow::{Context, ensure};

    let distinct = args
        .run_ids
        .iter()
        .map(|id| id.to_ascii_lowercase())
        .collect::<HashSet<_>>();
    ensure!(
        (2..=4).contains(&args.run_ids.len()) && distinct.len() == args.run_ids.len(),
        "select 2 to 4 distinct retained runs"
    );
    let mut runs = Vec::with_capacity(args.run_ids.len());
    for run_id in args.run_ids {
        let run: Run = serde_json::from_value(
            server
                .options
                .model(Command::InspectFemRun(FemRunTarget {
                    document_id: args.document_id.clone(),
                    run_id,
                }))
                .await?,
        )?;
        ensure!(
            matches!(run.state, State::Completed) && !run.stale && run.analysis_id.is_some(),
            "compare completed runs from the current analysis revision"
        );
        runs.push(run);
    }
    runs.sort_by(|first, second| {
        second
            .max_element_size_mm
            .total_cmp(&first.max_element_size_mm)
    });
    let base = &runs[0];
    let (solver, solver_version) = solver_identity(base).context("missing FEM solver identity")?;
    ensure!(
        runs.iter().all(|run| {
            run.analysis_id == base.analysis_id
                && run.input_revision == base.input_revision
                && run.element_order == base.element_order
                && run.gmsh_version == base.gmsh_version
                && solver_identity(run) == Some((solver, solver_version))
        }),
        "compare refinements of the same analysis revision with the same element order and solver versions"
    );
    ensure!(
        runs.windows(2)
            .all(|pair| pair[0].max_element_size_mm > pair[1].max_element_size_mm),
        "compare runs with distinct maximum mesh sizes"
    );
    let mut response = FemConvergence {
        document_id: args.document_id,
        analysis_id: base.analysis_id.clone().context("missing analysis ID")?,
        input_revision: base.input_revision.clone(),
        element_order: base.element_order,
        gmsh_version: base.gmsh_version.clone().context("missing Gmsh version")?,
        solver: solver.to_owned(),
        solver_version: solver_version.to_owned(),
        calculix_version: base.calculix_version.clone(),
        steps: Vec::with_capacity(runs.len()),
    };
    for run in runs {
        let result = run
            .result
            .context("FreeCAD did not report completed FEM fields")?;
        let previous = response.steps.last();
        response.steps.push(RefinementStep {
            run_id: run.run_id,
            max_element_size_mm: run.max_element_size_mm,
            mesh_revision: run.mesh_revision,
            mesh: run
                .mesh
                .context("FreeCAD did not report a completed FEM mesh")?,
            displacement_change_percent: previous.and_then(|step| {
                percent_change(step.result.max_displacement_mm, result.max_displacement_mm)
            }),
            stress_change_percent: previous.and_then(|step| {
                percent_change(step.result.max_von_mises_mpa, result.max_von_mises_mpa)
            }),
            result,
        });
    }
    Ok(response)
}

#[tool_router(router = fem_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a saveable native FreeCAD result pipeline from saved results of one run, with field coloring and optional warp, scalar clip, or plane filter.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_fem_result_pipeline(
        &self,
        Parameters(args): Parameters<fem_post::Create>,
    ) -> Result<Json<ResultPipeline>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateFemResultPipeline(args))
                .await,
        )
    }

    #[tool(
        description = "Inspect the current output, filter IDs, active frame and provenance of a saved FEM result pipeline.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_fem_result_pipeline(
        &self,
        Parameters(args): Parameters<fem_post::Target>,
    ) -> Result<Json<ResultPipeline>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::InspectFemResultPipeline(args))
                .await,
        )
    }

    #[tool(
        description = "Select a zero-based pipeline frame, play the remaining frames at an interval, or animate one oscillation of a warped mode shape.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn set_fem_result_frame(
        &self,
        Parameters(args): Parameters<fem_post::SetFrame>,
    ) -> Result<Json<ResultPipeline>, CallToolResult> {
        tool_result(self.options.model(Command::SetFemResultFrame(args)).await)
    }

    #[tool(
        description = "Find extrema on the evaluated FEM output, interpolate at points, optionally integrate over the output mesh, and compare the same field on another pipeline at shared coordinates.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn query_fem_result_pipeline(
        &self,
        Parameters(args): Parameters<fem_post::Query>,
    ) -> Result<Json<ResultPipelineQuery>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::QueryFemResultPipeline(args))
                .await,
        )
    }

    #[tool(
        description = "Export the current FEM pipeline frame, including filtered geometry and fields, to a new VTU file. Return the run, mesh, frame and model provenance.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_fem_result_pipeline(
        &self,
        Parameters(args): Parameters<fem_post::Export>,
    ) -> Result<Json<ResultPipelineFile>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::ExportFemResultPipeline(args))
                .await,
        )
    }

    #[tool(
        description = "Compare completed runs from one current analysis revision, ordered from coarsest to finest maximum element size. Reports mesh quality, reactions, and signed changes in peak displacement and stress.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn compare_fem_runs(
        &self,
        Parameters(args): Parameters<CompareFemRuns>,
    ) -> Result<Json<FemConvergence>, CallToolResult> {
        convergence(self, args)
            .await
            .map(Json)
            .map_err(super::tool_error)
    }

    #[tool(
        description = "Set Gmsh global size limits and element order. Trusses require first order. Solid analyses can also use first-order transfinite hexahedra.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn configure_fem_mesh(
        &self,
        Parameters(args): Parameters<ConfigureFemMesh>,
    ) -> Result<Json<AnalysisInspection>, CallToolResult> {
        tool_result(self.options.model(Command::ConfigureFemMesh(args)).await)
    }

    #[tool(
        description = "Add or edit a local Gmsh size region. Select a face or edge on the source returned by inspect_fem_analysis.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_fem_mesh_region(
        &self,
        Parameters(args): Parameters<SetFemMeshRegion>,
    ) -> Result<Json<AnalysisInspection>, CallToolResult> {
        tool_result(self.options.model(Command::SetFemMeshRegion(args)).await)
    }

    #[tool(
        description = "Attach a completed CalculiX frame's native result and mesh to its original open FreeCAD document. Save the document to keep both artifacts.",
        annotations(
            idempotent_hint = true,
            destructive_hint = false,
            open_world_hint = false
        )
    )]
    async fn save_fem_result(
        &self,
        Parameters(args): Parameters<SaveFemResult>,
    ) -> Result<Json<SavedResult>, CallToolResult> {
        tool_result(self.options.model(Command::SaveFemResult(args)).await)
    }

    #[tool(
        description = "Read a saved FEM result's solver and mesh provenance, summary, reactions, and whether the analysis has changed.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_saved_fem_result(
        &self,
        Parameters(args): Parameters<SavedFemResultTarget>,
    ) -> Result<Json<SavedResult>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::InspectSavedFemResult(args))
                .await,
        )
    }

    #[tool(
        description = "Read paged displacement, stress, and position values from a saved native FEM result mesh.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn read_saved_fem_result(
        &self,
        Parameters(args): Parameters<ReadSavedFemResult>,
    ) -> Result<Json<Results>, CallToolResult> {
        tool_result(self.options.model(Command::ReadSavedFemResult(args)).await)
    }

    #[tool(
        description = "Inspect native FEM source solids and material, load, restraint, interface, and local mesh references. Reports unresolved geometry before solving.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_fem_analysis(
        &self,
        Parameters(args): Parameters<FemAnalysisTarget>,
    ) -> Result<Json<AnalysisInspection>, CallToolResult> {
        tool_result(self.options.model(Command::InspectFemAnalysis(args)).await)
    }

    #[tool(
        description = "Reassign all existing multipart FEM materials to their linked solids in one Undo step. Use material and source IDs from inspect_fem_analysis.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn repair_fem_material_regions(
        &self,
        Parameters(args): Parameters<RepairFemMaterialRegions>,
    ) -> Result<Json<AnalysisInspection>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::RepairFemMaterialRegions(args))
                .await,
        )
    }

    #[tool(
        description = "Create a native static FEM analysis across multiple solids. Supply an elastic material for each solid, component-scoped restraints and loads, bonded or contact interfaces, and optional face mesh sizing. Use list_subelements on individual solids.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_multipart_fem_analysis(
        &self,
        Parameters(args): Parameters<CreateMultipartFemAnalysis>,
    ) -> Result<Json<Analysis>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateMultipartFemAnalysis(args))
                .await,
        )
    }

    #[tool(
        description = "Create an editable FreeCAD static, modal, buckling, thermal, thermoelastic, or nonlinear study. Supply a material, mesh size, and boundary conditions. Discover vertex, edge, or face IDs with list_subelements.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_fem_analysis(
        &self,
        Parameters(args): Parameters<CreateFemAnalysis>,
    ) -> Result<Json<Analysis>, CallToolResult> {
        tool_result(self.options.model(Command::CreateFemAnalysis(args)).await)
    }

    #[tool(
        description = "Start a FEM run on a snapshot of a native analysis. Optionally override the maximum mesh size for a convergence check. Poll inspect_fem_run with the returned run ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn start_fem_analysis(
        &self,
        Parameters(args): Parameters<StartFemAnalysis>,
    ) -> Result<Json<Run>, CallToolResult> {
        tool_result(self.options.model(Command::StartFemAnalysis(args)).await)
    }

    #[tool(
        description = "Poll a FEM run for its current phase, mesh counts, solver diagnostics, bounded logs, displacement and stress extrema, and available reaction forces. Stale results belong to an older model revision.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_fem_run(
        &self,
        Parameters(args): Parameters<FemRunTarget>,
    ) -> Result<Json<Run>, CallToolResult> {
        tool_result(self.options.model(Command::InspectFemRun(args)).await)
    }

    #[tool(
        description = "Stop the owned mesher or solver for a running FEM job and return its final state.",
        annotations(
            idempotent_hint = true,
            destructive_hint = true,
            open_world_hint = false
        )
    )]
    async fn cancel_fem_run(
        &self,
        Parameters(args): Parameters<FemRunTarget>,
    ) -> Result<Json<Run>, CallToolResult> {
        tool_result(self.options.model(Command::CancelFemRun(args)).await)
    }

    #[tool(
        description = "List a bounded page of result frames from a completed FEM run, including available nodal fields, time increments, frequencies, and buckling factors.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_fem_result_frames(
        &self,
        Parameters(args): Parameters<ListFemResultFrames>,
    ) -> Result<Json<ResultFrames>, CallToolResult> {
        tool_result(self.options.model(Command::ListFemResultFrames(args)).await)
    }

    #[tool(
        description = "Read a page of nodal values from a completed FEM frame. Mode shape amplitudes describe a solver-normalized eigenvector.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn read_fem_results(
        &self,
        Parameters(args): Parameters<ReadFemResults>,
    ) -> Result<Json<Results>, CallToolResult> {
        tool_result(self.options.model(Command::ReadFemResults(args)).await)
    }

    #[tool(
        description = "Export the selected FEM frame's nodal positions and fields to a new CSV file.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_fem_results(
        &self,
        Parameters(args): Parameters<ExportFemResults>,
    ) -> Result<Json<ResultsFile>, CallToolResult> {
        tool_result(self.options.model(Command::ExportFemResults(args)).await)
    }

    #[tool(
        description = "Export a completed FEM run's native solver input or result files to a new ZIP archive. Elmer input includes its SIF and named mesh. CalculiX input includes its INP deck.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_fem_solver_files(
        &self,
        Parameters(args): Parameters<ExportFemSolverFiles>,
    ) -> Result<Json<ResultsFile>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::ExportFemSolverFiles(args))
                .await,
        )
    }
}
