use super::{CadelaServer, output, tool_result};
use crate::rpc::{Command, part::*};
use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

#[tool_router(router = part_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create an independent Part box, cylinder, cone, sphere, or finite plane.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_part_primitive(
        &self,
        Parameters(args): Parameters<CreatePartPrimitive>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreatePartPrimitive(args)).await)
    }

    #[tool(
        description = "Create a standalone editable sketch on an origin plane with a signed normal offset.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_part_sketch(
        &self,
        Parameters(args): Parameters<CreatePartSketch>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreatePartSketch(args)).await)
    }

    #[tool(
        description = "Group top-level objects in a native FreeCAD Part container. Their placements are retained.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_part_group(
        &self,
        Parameters(args): Parameters<CreatePartGroup>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreatePartGroup(args)).await)
    }

    #[tool(
        description = "Create a linked Part compound from existing FreeCAD shapes.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn make_compound(
        &self,
        Parameters(args): Parameters<MakeCompound>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::MakeCompound(args)).await)
    }

    #[tool(
        description = "Extrude an independent sketch, wire, or face along a custom direction with a length in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn extrude_shape(
        &self,
        Parameters(args): Parameters<ExtrudeShape>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::ExtrudeShape(args)).await)
    }

    #[tool(
        description = "Revolve an independent sketch, wire, or face around an axis with an origin and direction.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn revolve_shape(
        &self,
        Parameters(args): Parameters<RevolveShape>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::RevolveShape(args)).await)
    }

    #[tool(
        description = "Combine two independent solids with a native Part union, cut, or intersection. The result retains both source links.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn boolean_shapes(
        &self,
        Parameters(args): Parameters<BooleanShapes>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::BooleanShapes(args)).await)
    }

    #[tool(
        description = "Create linked intersection curves between two shapes, such as a solid and a finite plane.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn section_shapes(
        &self,
        Parameters(args): Parameters<SectionShapes>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::SectionShapes(args)).await)
    }

    #[tool(
        description = "Split a Part shape using another shape. The linked result contains the resulting pieces.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn slice_shape(
        &self,
        Parameters(args): Parameters<SliceShape>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::SliceShape(args)).await)
    }

    #[tool(
        description = "Create a native linked refinement that removes redundant coincident edges and faces where FreeCAD supports it.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn refine_shape(
        &self,
        Parameters(args): Parameters<RefineShape>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::RefineShape(args)).await)
    }

    #[tool(
        description = "Import a STEP file as native FreeCAD objects and assemblies, preserving the product structure represented in the file.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn import_step_objects(
        &self,
        Parameters(args): Parameters<ImportStepObjects>,
    ) -> Result<Json<output::ImportedParts>, CallToolResult> {
        tool_result(self.options.model(Command::ImportStepObjects(args)).await)
    }

    #[tool(
        description = "Export selected FreeCAD objects or Part containers to a new STEP file. Show group members to include their geometry. Retains names and assembly structure supported by STEP.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_step_objects(
        &self,
        Parameters(args): Parameters<ExportStepObjects>,
    ) -> Result<Json<output::PartExport>, CallToolResult> {
        tool_result(self.options.model(Command::ExportStepObjects(args)).await)
    }

    #[tool(
        description = "Import IGES geometry into one independent Part feature. The result can contain faces, shells, or solids.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn import_iges(
        &self,
        Parameters(args): Parameters<ImportIges>,
    ) -> Result<Json<output::ImportedParts>, CallToolResult> {
        tool_result(self.options.model(Command::ImportIges(args)).await)
    }

    #[tool(
        description = "Export one object's document-coordinate geometry to a new IGES file.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_iges(
        &self,
        Parameters(args): Parameters<ExportIges>,
    ) -> Result<Json<output::PartExport>, CallToolResult> {
        tool_result(self.options.model(Command::ExportIges(args)).await)
    }

    #[tool(
        description = "Remove selected faces from an independent solid and heal the resulting geometry. Creates a new independent Part shape.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn defeature_shape(
        &self,
        Parameters(args): Parameters<DefeatureShape>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::DefeatureShape(args)).await)
    }

    #[tool(
        description = "Create a linked Part fillet or equal-distance chamfer on numbered edges of a standalone solid.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn finish_shape_edges(
        &self,
        Parameters(args): Parameters<FinishShapeEdges>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::FinishShapeEdges(args)).await)
    }

    #[tool(
        description = "Create a linked 2D planar or 3D surface offset. Use a negative distance for an inward offset.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn offset_shape(
        &self,
        Parameters(args): Parameters<OffsetShape>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::OffsetShape(args)).await)
    }

    #[tool(
        description = "Create a linked standalone Part loft through ordered profiles, with optional ruled, closed, and solid output.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn loft_part(
        &self,
        Parameters(args): Parameters<LoftPart>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::LoftPart(args)).await)
    }

    #[tool(
        description = "Create a linked standalone Part sweep along an object's full wire or selected numbered path edges.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn sweep_part(
        &self,
        Parameters(args): Parameters<SweepPart>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::SweepPart(args)).await)
    }

    #[tool(
        description = "Split two or more shapes with FreeCAD's linked Boolean Fragments operation.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn boolean_fragments(
        &self,
        Parameters(args): Parameters<BooleanFragments>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::BooleanFragments(args)).await)
    }

    #[tool(
        description = "Extract specific direct children of a compound by zero-based index as a linked Part feature.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn filter_compound(
        &self,
        Parameters(args): Parameters<FilterCompound>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::FilterCompound(args)).await)
    }

    #[tool(
        description = "Import a native OCCT BREP geometry file into a standalone FreeCAD Part object.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn import_brep(
        &self,
        Parameters(args): Parameters<ImportBrep>,
    ) -> Result<Json<output::ImportedParts>, CallToolResult> {
        tool_result(self.options.model(Command::ImportBrep(args)).await)
    }

    #[tool(
        description = "Export one object's document-coordinate geometry to a new OCCT BREP file.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_brep(
        &self,
        Parameters(args): Parameters<ExportBrep>,
    ) -> Result<Json<output::PartExport>, CallToolResult> {
        tool_result(self.options.model(Command::ExportBrep(args)).await)
    }
}
