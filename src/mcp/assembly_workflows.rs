use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};

use super::{
    CadelaServer,
    output::{Clearance, ExportedFile, ObjectIdentity},
    tool_result,
};
use crate::rpc::{Command, assembly_workflows::*};

#[derive(Deserialize, Serialize, JsonSchema)]
struct JointPose {
    joint_id: String,
    position_mm: f64,
    angle_deg: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct MotionFrame {
    fraction: f64,
    joints: Vec<JointPose>,
    clearances: Vec<Clearance>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct AssemblyMotionStudy {
    document_id: String,
    assembly_id: String,
    driver_joint_id: String,
    applied: bool,
    frames: Vec<MotionFrame>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct BomRow {
    source: ObjectIdentity,
    quantity: u64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct AssemblyBom {
    document_id: String,
    assembly_id: String,
    total_rows: u32,
    rows: Vec<BomRow>,
    next_offset: Option<u32>,
}

#[tool_router(router = assembly_workflow_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Drive an assembly through native kinematic poses and measure joint travel and interference at sampled poses. Restore the starting pose by default, or apply the final pose explicitly.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn sample_assembly_motion(
        &self,
        Parameters(args): Parameters<SampleAssemblyMotion>,
    ) -> Result<Json<AssemblyMotionStudy>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::SampleAssemblyMotion(args))
                .await,
        )
    }

    #[tool(
        description = "Capture component placements and visibility as a native FreeCAD assembly snapshot.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_assembly_snapshot(
        &self,
        Parameters(args): Parameters<CreateAssemblySnapshot>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateAssemblySnapshot(args))
                .await,
        )
    }

    #[tool(
        description = "Restore a native assembly snapshot's recorded placements and visibility in one Undo step.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn restore_assembly_snapshot(
        &self,
        Parameters(args): Parameters<AssemblyArtifactTarget>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::RestoreAssemblySnapshot(args))
                .await,
        )
    }

    #[tool(
        description = "Create a native exploded view with explicit component offsets relative to the assembled pose.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_assembly_exploded_view(
        &self,
        Parameters(args): Parameters<CreateAssemblyExplodedView>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateAssemblyExplodedView(args))
                .await,
        )
    }

    #[tool(
        description = "Create a standalone shape from a native exploded view for use in TechDraw or export. The result is a snapshot of the exploded geometry.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn materialize_assembly_exploded_view(
        &self,
        Parameters(args): Parameters<AssemblyArtifactTarget>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::MaterializeAssemblyExplodedView(args))
                .await,
        )
    }

    #[tool(
        description = "Read a paged bill of materials with stable source identities and quantities across nested subassemblies.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_assembly_bom(
        &self,
        Parameters(args): Parameters<InspectAssemblyBom>,
    ) -> Result<Json<AssemblyBom>, CallToolResult> {
        tool_result(self.options.model(Command::InspectAssemblyBom(args)).await)
    }

    #[tool(
        description = "Export an assembly's flattened bill of materials, including source identity and quantity, to a new absolute CSV path.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_assembly_bom(
        &self,
        Parameters(args): Parameters<ExportAssemblyBom>,
    ) -> Result<Json<ExportedFile>, CallToolResult> {
        tool_result(self.options.model(Command::ExportAssemblyBom(args)).await)
    }
}
