use super::{CadelaServer, output, tool_result};
use crate::rpc::{Command, mechanical::*};
use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

#[tool_router(router = mechanical_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a datum plane attached to a Body origin plane or planar face, with a signed normal offset.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_datum_plane(
        &self,
        Parameters(args): Parameters<CreateDatumPlane>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateDatumPlane(args)).await)
    }

    #[tool(
        description = "Create a datum axis parallel to a Body origin axis with a local translation.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_datum_axis(
        &self,
        Parameters(args): Parameters<CreateDatumAxis>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateDatumAxis(args)).await)
    }

    #[tool(
        description = "Reattach a sketch to a preceding datum plane or planar face in its Body, with a signed normal offset.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn attach_sketch(
        &self,
        Parameters(args): Parameters<AttachSketch>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::AttachSketch(args)).await)
    }

    #[tool(
        description = "Create a native shape binder or sub-shape binder in a Body from a same-document source.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_shape_binder(
        &self,
        Parameters(args): Parameters<CreateShapeBinder>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateShapeBinder(args)).await)
    }

    #[tool(
        description = "Cut a native Part Design hole from a circular sketch. Omit depth_mm for through all. Supply a counterbore or countersink to recess the mouth.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn create_hole(
        &self,
        Parameters(args): Parameters<CreateHole>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateHole(args)).await)
    }

    #[tool(
        description = "Edit a Pad or Pocket extent in one Undo step. Supports fixed, symmetric and two-sided lengths, face or datum limits, and native first, last or through-all limits where applicable.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_profile_extent(
        &self,
        Parameters(args): Parameters<SetProfileExtent>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::SetProfileExtent(args)).await)
    }

    #[tool(
        description = "Mirror the feature at the Body tip about a Body origin plane or an earlier datum plane.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn mirror_feature(
        &self,
        Parameters(args): Parameters<MirrorFeature>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::MirrorFeature(args)).await)
    }

    #[tool(
        description = "Create or update a unit-aware numeric alias in the document's Cadela Parameters spreadsheet.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn set_named_parameter(
        &self,
        Parameters(args): Parameters<SetNamedParameter>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::SetNamedParameter(args)).await)
    }

    #[tool(
        description = "Drive a scalar property or named dimensional sketch constraint with an alias from a native spreadsheet. Omit sheet_id to use the default Cadela Parameters spreadsheet.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn bind_parameter(
        &self,
        Parameters(args): Parameters<BindParameter>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::BindParameter(args)).await)
    }

    #[tool(
        description = "Move an editable endpoint or center using Sketcher constraints while preserving geometry indices.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn move_sketch_point(
        &self,
        Parameters(args): Parameters<MoveSketchPoint>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::MoveSketchPoint(args)).await)
    }

    #[tool(
        description = "Set geometry to construction mode or toggle a dimensional constraint between driving and reference.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_sketch_element_mode(
        &self,
        Parameters(args): Parameters<SetSketchElementMode>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::SetSketchElementMode(args))
                .await,
        )
    }
}
