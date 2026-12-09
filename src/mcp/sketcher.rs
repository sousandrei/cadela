use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{
    Command, CreateCircleSketch, CreateRectangleSketch,
    sketcher::{
        AddSketchConstraints, AddSketchGeometry, CreateSketch, DimensionUnit, ExternalProjection,
        NameSketchConstraint, SetSketchConstraint, SketchRemoval, SketchTarget,
    },
};

use super::{CadelaServer, output, tool_result};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SolverStatus {
    Empty,
    Underconstrained,
    FullyConstrained,
    Invalid,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ProfileStatus {
    Empty,
    Open,
    Invalid,
    Closed,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SketchPoint {
    x: f64,
    y: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SketchGeometry {
    index: i32,
    type_id: String,
    construction: bool,
    start: Option<SketchPoint>,
    through: Option<SketchPoint>,
    end: Option<SketchPoint>,
    center: Option<SketchPoint>,
    radius_mm: Option<f64>,
    major_radius_mm: Option<f64>,
    minor_radius_mm: Option<f64>,
    spline_degree: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SketchConstraint {
    index: u32,
    name: Option<String>,
    kind: String,
    driving: bool,
    editable: bool,
    value: Option<f64>,
    unit: Option<DimensionUnit>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SketchState {
    #[serde(flatten)]
    object: output::ObjectIdentity,
    geometry_count: u32,
    #[serde(default)]
    closed_wire_count: u32,
    #[serde(default)]
    open_wire_count: u32,
    constraint_count: u32,
    degrees_of_freedom: Option<u32>,
    solver_status: SolverStatus,
    profile_status: Option<ProfileStatus>,
    #[schemars(length(max = 40))]
    geometry: Vec<SketchGeometry>,
    #[schemars(length(max = 40))]
    constraints: Vec<SketchConstraint>,
    #[serde(default)]
    external_geometry: Vec<SketchGeometry>,
    #[serde(default)]
    external_geometry_count: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct GeometryAddition {
    geometry_indices: Vec<u32>,
    sketch: SketchState,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ConstraintAddition {
    constraint_indices: Vec<u32>,
    sketch: SketchState,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ConstraintChange {
    constraint: SketchConstraint,
    changed: bool,
    sketch: SketchState,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SketchRemovalResult {
    removed_indices: Vec<u32>,
    sketch: SketchState,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ExternalAddition {
    external_indices: Vec<i32>,
    sketch: SketchState,
}

#[tool_router(router = sketcher_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a fully constrained rectangle on a Part Design body's XY plane, anchored at the origin with named Width and Height dimensions in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_rectangle_sketch(
        &self,
        Parameters(args): Parameters<CreateRectangleSketch>,
    ) -> Result<Json<output::RectangleSketch>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateRectangleSketch(args))
                .await,
        )
    }

    #[tool(
        description = "Create a fully constrained circle on a Part Design body's XY plane with an explicit center and diameter in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_circle_sketch(
        &self,
        Parameters(args): Parameters<CreateCircleSketch>,
    ) -> Result<Json<output::CircleSketch>, CallToolResult> {
        tool_result(self.options.model(Command::CreateCircleSketch(args)).await)
    }

    #[tool(
        description = "Create an empty sketch on a Body origin plane or on a planar face of an earlier feature in that Body. Supply exactly one of plane or support. Sketch coordinates are local to the support in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_sketch(
        &self,
        Parameters(args): Parameters<CreateSketch>,
    ) -> Result<Json<SketchState>, CallToolResult> {
        tool_result(self.options.model(Command::CreateSketch(args)).await)
    }

    #[tool(
        description = "Read a sketch's solver status, degrees of freedom, open or closed profile status, and the first 40 geometry elements and constraints. Geometry and constraint indices are zero-based.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_sketch(
        &self,
        Parameters(args): Parameters<SketchTarget>,
    ) -> Result<Json<SketchState>, CallToolResult> {
        tool_result(self.options.model(Command::InspectSketch(args)).await)
    }

    #[tool(
        description = "Append 1 to 16 lines, circles, three-point circular arcs, ellipses, or interpolated B-splines to a sketch in one Undo step. Points use local sketch coordinates in millimeters. Returns the new zero-based geometry indices.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_sketch_geometry(
        &self,
        Parameters(args): Parameters<AddSketchGeometry>,
    ) -> Result<Json<GeometryAddition>, CallToolResult> {
        tool_result(self.options.model(Command::AddSketchGeometry(args)).await)
    }

    #[tool(
        description = "Name or rename a dimensional constraint by its zero-based index, so it can be addressed by name in expressions and later sketch edits.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn name_sketch_constraint(
        &self,
        Parameters(args): Parameters<NameSketchConstraint>,
    ) -> Result<Json<ConstraintChange>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::NameSketchConstraint(args))
                .await,
        )
    }

    #[tool(
        description = "Add 1 to 16 geometric or named driving dimensional constraints in one Undo step. Endpoint tangency also joins the endpoints. Conflicting or redundant constraints are rolled back.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_sketch_constraints(
        &self,
        Parameters(args): Parameters<AddSketchConstraints>,
    ) -> Result<Json<ConstraintAddition>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::AddSketchConstraints(args))
                .await,
        )
    }

    #[tool(
        description = "Change an editable driving dimension by its exact sketch constraint name in one Undo step. Use the unit reported by inspect_sketch.",
        annotations(
            destructive_hint = true,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn set_sketch_constraint(
        &self,
        Parameters(args): Parameters<SetSketchConstraint>,
    ) -> Result<Json<ConstraintChange>, CallToolResult> {
        tool_result(self.options.model(Command::SetSketchConstraint(args)).await)
    }

    #[tool(
        description = "Remove selected zero-based geometry indices from a sketch in one Undo step. Inspect the returned sketch before reusing indices.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn remove_sketch_geometry(
        &self,
        Parameters(args): Parameters<SketchRemoval>,
    ) -> Result<Json<SketchRemovalResult>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::RemoveSketchGeometry(args))
                .await,
        )
    }

    #[tool(
        description = "Remove selected zero-based constraint indices from a sketch in one Undo step. Inspect the returned sketch before reusing indices.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn remove_sketch_constraints(
        &self,
        Parameters(args): Parameters<SketchRemoval>,
    ) -> Result<Json<SketchRemovalResult>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::RemoveSketchConstraints(args))
                .await,
        )
    }

    #[tool(
        description = "Project an edge or vertex from another object in the same document onto the sketch as linked reference geometry. Returns the negative indices used by sketch constraints.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn add_sketch_external_geometry(
        &self,
        Parameters(args): Parameters<ExternalProjection>,
    ) -> Result<Json<ExternalAddition>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::AddSketchExternalGeometry(args))
                .await,
        )
    }
}
