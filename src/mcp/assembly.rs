use super::{CadelaServer, output, tool_result};
use crate::rpc::{Command, assembly::*};
use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

#[tool_router(router = assembly_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a native FreeCAD Assembly container and its joint group.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_assembly(
        &self,
        Parameters(args): Parameters<CreateAssembly>,
    ) -> Result<Json<output::AssemblyInfo>, CallToolResult> {
        tool_result(self.options.model(Command::CreateAssembly(args)).await)
    }

    #[tool(
        description = "Read native assembly components, joints, grounding, and connectivity in bounded pages.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_assembly(
        &self,
        Parameters(args): Parameters<InspectAssembly>,
    ) -> Result<Json<output::AssemblyInfo>, CallToolResult> {
        tool_result(self.options.model(Command::InspectAssembly(args)).await)
    }

    #[tool(
        description = "Insert a linked component or rigid native subassembly from this document or another saved FreeCAD document.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn insert_assembly_component(
        &self,
        Parameters(args): Parameters<InsertAssemblyComponent>,
    ) -> Result<Json<output::AssemblyComponent>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::InsertAssemblyComponent(args))
                .await,
        )
    }

    #[tool(
        description = "Replace a linked component source while preserving placement. Supply explicit repairs for each affected geometric joint reference.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn relink_assembly_component(
        &self,
        Parameters(args): Parameters<RelinkAssemblyComponent>,
    ) -> Result<Json<output::AssemblyComponent>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::RelinkAssemblyComponent(args))
                .await,
        )
    }

    #[tool(
        description = "Ground or unground a component using a native grounded joint.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn set_component_grounded(
        &self,
        Parameters(args): Parameters<SetComponentGrounded>,
    ) -> Result<Json<output::AssemblyComponent>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::SetComponentGrounded(args))
                .await,
        )
    }

    #[tool(
        description = "Create a native fixed, revolute, slider, cylindrical, screw, or gear joint. Supply local connectors and optional travel or angle limits for guide joints.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_assembly_joint(
        &self,
        Parameters(args): Parameters<CreateAssemblyJoint>,
    ) -> Result<Json<output::AssemblyJoint>, CallToolResult> {
        tool_result(self.options.model(Command::CreateAssemblyJoint(args)).await)
    }

    #[tool(
        description = "Replace a supported joint's kind, references, and local offsets in one Undo step.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn edit_assembly_joint(
        &self,
        Parameters(args): Parameters<EditAssemblyJoint>,
    ) -> Result<Json<output::AssemblyJoint>, CallToolResult> {
        tool_result(self.options.model(Command::EditAssemblyJoint(args)).await)
    }

    #[tool(
        description = "Read a native joint's type, references, resolved local frames, and offsets.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_assembly_joint(
        &self,
        Parameters(args): Parameters<AssemblyJointTarget>,
    ) -> Result<Json<output::AssemblyJoint>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::InspectAssemblyJoint(args))
                .await,
        )
    }

    #[tool(
        description = "Solve a native assembly and report solver diagnostics, connectivity, and nominal freedom for a grounded joint tree.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn solve_assembly(
        &self,
        Parameters(args): Parameters<AssemblyTarget>,
    ) -> Result<Json<output::AssemblySolve>, CallToolResult> {
        tool_result(self.options.model(Command::SolveAssembly(args)).await)
    }

    #[tool(
        description = "Move the ungrounded side of a joint tree to an absolute axial position or angle, then solve and verify the pose.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn set_assembly_joint_position(
        &self,
        Parameters(args): Parameters<SetAssemblyJointPosition>,
    ) -> Result<Json<output::AssemblyMotion>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::SetAssemblyJointPosition(args))
                .await,
        )
    }
}
