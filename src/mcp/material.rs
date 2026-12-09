use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};

use super::{CadelaServer, output::ShapeInspection, tool_result};
use crate::rpc::{
    Command, ObjectTarget,
    material::{AssignMaterial, ListMaterials},
};

#[derive(Deserialize, Serialize, JsonSchema)]
struct MaterialCard {
    material_uuid: String,
    name: String,
    density_kg_m3: Option<f64>,
    youngs_modulus_mpa: Option<f64>,
    poisson_ratio: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MaterialPage {
    materials: Vec<MaterialCard>,
    total: u32,
    next_offset: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Appearance {
    diffuse_rgb: [f64; 3],
    transparency: f64,
    entry_count: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ObjectMaterial {
    material: MaterialCard,
    appearance: Option<Appearance>,
    shape: ShapeInspection,
}

#[tool_router(router = material_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Search installed FreeCAD material cards by name and return UUIDs and physical properties.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_materials(
        &self,
        Parameters(args): Parameters<ListMaterials>,
    ) -> Result<Json<MaterialPage>, CallToolResult> {
        tool_result(self.options.model(Command::ListMaterials(args)).await)
    }

    #[tool(
        description = "Assign a FreeCAD material card to a solid object in one Undo step. Preserve existing viewport appearance unless apply_appearance is true.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn assign_material(
        &self,
        Parameters(args): Parameters<AssignMaterial>,
    ) -> Result<Json<ObjectMaterial>, CallToolResult> {
        tool_result(self.options.model(Command::AssignMaterial(args)).await)
    }

    #[tool(
        description = "Inspect an object's physical material, mass, center of mass, and separately report the first viewport appearance entry and how many entries exist.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_material(
        &self,
        Parameters(args): Parameters<ObjectTarget>,
    ) -> Result<Json<ObjectMaterial>, CallToolResult> {
        tool_result(self.options.model(Command::InspectMaterial(args)).await)
    }
}
