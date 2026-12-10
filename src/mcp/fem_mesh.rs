use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};

use super::fem::Run;
use super::{CadelaServer, tool_result};
use crate::rpc::{Command, fem_mesh::*};

#[derive(Deserialize, Serialize, JsonSchema)]
struct Bounds {
    minimum: [f64; 3],
    maximum: [f64; 3],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ElementCounts {
    edges: u32,
    faces: u32,
    volumes: u32,
    tetrahedra: u32,
    hexahedra: u32,
    prisms: u32,
    pyramids: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshGroup {
    group_id: u32,
    name: String,
    kind: String,
    entity_count: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshInfo {
    document_id: String,
    mesh_id: Option<String>,
    run_id: Option<String>,
    nodes: u32,
    elements: ElementCounts,
    bounds_mm: Bounds,
    group_count: u32,
    groups: Vec<MeshGroup>,
    groups_truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshEntity {
    entity_id: u32,
    node_ids: Vec<u32>,
    positions_mm: Vec<[f64; 3]>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct GroupPage {
    group: MeshGroup,
    members: Vec<MeshEntity>,
    next_offset: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct GeometryGroup {
    document_id: String,
    analysis_id: String,
    group_id: String,
    name: String,
    source_id: String,
    elements: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshImport {
    path: String,
    mesh: MeshInfo,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshExport {
    path: String,
    size_bytes: u64,
    mesh: MeshInfo,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MeshWithSet {
    document_id: String,
    mesh_id: String,
    group: MeshGroup,
}

#[tool_router(router = fem_mesh_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Generate a mesh without a FEM analysis. Choose tetrahedral Gmsh or Netgen, first-order transfinite Gmsh hexahedra, or a Gmsh boundary layer along planar surface edges. Poll inspect_fem_run, then inspect or export the retained mesh by run ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn start_fem_mesh(
        &self,
        Parameters(args): Parameters<StartFemMesh>,
    ) -> Result<Json<Run>, CallToolResult> {
        tool_result(self.options.model(Command::StartFemMesh(args)).await)
    }

    #[tool(
        description = "Inspect a retained FEM run mesh or a native mesh object. Reports millimeter bounds, element types, and group IDs.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_fem_mesh(
        &self,
        Parameters(args): Parameters<InspectFemMesh>,
    ) -> Result<Json<MeshInfo>, CallToolResult> {
        tool_result(self.options.model(Command::InspectFemMesh(args)).await)
    }

    #[tool(
        description = "Page through a FEM mesh group's entities and their node coordinates. IDs are local to the selected mesh.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn read_fem_mesh_group(
        &self,
        Parameters(args): Parameters<ReadFemMeshGroup>,
    ) -> Result<Json<GroupPage>, CallToolResult> {
        tool_result(self.options.model(Command::ReadFemMeshGroup(args)).await)
    }

    #[tool(
        description = "Import a UNV FEM mesh with its native node and element groups into the document.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn import_fem_mesh(
        &self,
        Parameters(args): Parameters<ImportFemMesh>,
    ) -> Result<Json<MeshImport>, CallToolResult> {
        tool_result(self.options.model(Command::ImportFemMesh(args)).await)
    }

    #[tool(
        description = "Write a FEM mesh to a new UNV file and verify dimensions, element counts, and node and element group counts by rereading it.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_fem_mesh(
        &self,
        Parameters(args): Parameters<ExportFemMesh>,
    ) -> Result<Json<MeshExport>, CallToolResult> {
        tool_result(self.options.model(Command::ExportFemMesh(args)).await)
    }

    #[tool(
        description = "Add or edit a named Gmsh group backed by vertices, edges, faces or solids on the FEM analysis source. Generate a new mesh to apply it.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_fem_mesh_group(
        &self,
        Parameters(args): Parameters<SetFemMeshGroup>,
    ) -> Result<Json<GeometryGroup>, CallToolResult> {
        tool_result(self.options.model(Command::SetFemMeshGroup(args)).await)
    }

    #[tool(
        description = "Create a derived native FEM mesh with one named node or element set selected by ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_fem_mesh_set(
        &self,
        Parameters(args): Parameters<AddFemMeshSet>,
    ) -> Result<Json<MeshWithSet>, CallToolResult> {
        tool_result(self.options.model(Command::AddFemMeshSet(args)).await)
    }
}
