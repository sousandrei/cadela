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
    fem::{
        CreateFemAnalysis, CreateMultipartFemAnalysis, ExportFemResults, FemAnalysisTarget,
        FemRunTarget, ReadFemResults, RepairFemMaterialRegions, StartFemAnalysis,
    },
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
    region_object_ids: Vec<String>,
    references: Vec<AnalysisReference>,
    missing_reference_count: u32,
    truncated: bool,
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
    Solving,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshSummary {
    nodes: u32,
    volume_elements: u32,
    #[schemars(description = "Minimum corner-node mean ratio across tetrahedra, from 0 to 1.")]
    min_tetra_mean_ratio: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Reaction {
    node_set: String,
    force_n: [f64; 3],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Summary {
    max_displacement_mm: f64,
    max_von_mises_mpa: f64,
    reactions: Vec<Reaction>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Run {
    document_id: String,
    analysis_id: String,
    run_id: String,
    input_revision: String,
    max_element_size_mm: f64,
    state: State,
    phase: Phase,
    stale: bool,
    gmsh_version: String,
    calculix_version: String,
    mesh: Option<MeshSummary>,
    result: Option<Summary>,
    diagnostic: Option<String>,
    log_tail: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct NodeResult {
    node_id: u32,
    position_mm: [f64; 3],
    displacement_mm: [f64; 3],
    von_mises_mpa: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Results {
    stale: bool,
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

#[tool_router(router = fem_tools, vis = "pub(super)")]
impl CadelaServer {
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
        description = "Create an editable native FreeCAD FEM analysis for one solid using Gmsh and CalculiX. Supply a linear elastic material, a maximum tetrahedron size, and face restraints and loads. Discover face IDs with list_subelements first.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_fem_analysis(
        &self,
        Parameters(args): Parameters<CreateFemAnalysis>,
    ) -> Result<Json<Analysis>, CallToolResult> {
        tool_result(self.options.model(Command::CreateFemAnalysis(args)).await)
    }

    #[tool(
        description = "Start a linear static FEM run on a snapshot of a native analysis. Optionally override the maximum mesh size for a convergence check. Poll inspect_fem_run with the returned run ID.",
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
        description = "Read a bounded page of nodal position, displacement, and von Mises stress from a completed FEM run.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn read_fem_results(
        &self,
        Parameters(args): Parameters<ReadFemResults>,
    ) -> Result<Json<Results>, CallToolResult> {
        tool_result(self.options.model(Command::ReadFemResults(args)).await)
    }

    #[tool(
        description = "Export all nodal positions, displacements, and von Mises stresses from a completed FEM run to a new CSV file.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_fem_results(
        &self,
        Parameters(args): Parameters<ExportFemResults>,
    ) -> Result<Json<ResultsFile>, CallToolResult> {
        tool_result(self.options.model(Command::ExportFemResults(args)).await)
    }
}
