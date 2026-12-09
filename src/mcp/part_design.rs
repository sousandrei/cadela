use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};

use serde::{Deserialize, Serialize};

use crate::rpc::{
    Command, CreateBody, CreatePad, PocketThroughAll,
    part_design::{
        BodyAxis, ChamferEdges, FilletEdges, HelicalProfile, InspectBody, LinearPattern,
        PocketSketch, PolarPattern, RotateProfile,
    },
};

use super::{CadelaServer, output, tool_result};

#[derive(Deserialize, Serialize, JsonSchema)]
struct ProfileFeature {
    #[serde(flatten)]
    identity: output::ObjectIdentity,
    body_id: String,
    sketch_id: String,
    axis: BodyAxis,
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct RotationalFeature {
    #[serde(flatten)]
    feature: ProfileFeature,
    angle_deg: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct HelicalFeature {
    #[serde(flatten)]
    feature: ProfileFeature,
    pitch_mm: f64,
    height_mm: f64,
    left_handed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct PolarFeature {
    #[serde(flatten)]
    identity: output::ObjectIdentity,
    body_id: String,
    feature_id: String,
    axis: BodyAxis,
    angle_deg: f64,
    occurrences: u32,
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct BodyState {
    #[serde(flatten)]
    body: output::ObjectIdentity,
    tip_id: Option<String>,
    feature_count: u32,
    features: Vec<output::ObjectIdentity>,
    next_offset: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DepthPocket {
    #[serde(flatten)]
    pocket: output::Pocket,
    depth_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Pattern {
    #[serde(flatten)]
    object: output::ObjectIdentity,
    body_id: String,
    feature_id: String,
    axis: String,
    spacing_mm: f64,
    spacing_property: String,
    occurrences: u32,
    reversed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Chamfer {
    #[serde(flatten)]
    object: output::ObjectIdentity,
    body_id: String,
    base_id: String,
    edges: Vec<String>,
    size_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Fillet {
    #[serde(flatten)]
    object: output::ObjectIdentity,
    body_id: String,
    base_id: String,
    edges: Vec<String>,
    radius_mm: f64,
}

#[tool_router(router = part_design_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Create a Part Design body in an open document and return its object ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_body(
        &self,
        Parameters(args): Parameters<CreateBody>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBody(args)).await)
    }

    #[tool(
        description = "Pad a closed sketch in its Part Design body along the sketch normal in one Undo step. The new Pad's Length property controls thickness.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn pad_sketch(
        &self,
        Parameters(args): Parameters<CreatePad>,
    ) -> Result<Json<output::Pad>, CallToolResult> {
        tool_result(self.options.model(Command::CreatePad(args)).await)
    }

    #[tool(
        description = "Cut a Pocket through all material in one undoable step using a closed sketch in the same Part Design body.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn pocket_through_all(
        &self,
        Parameters(args): Parameters<PocketThroughAll>,
    ) -> Result<Json<output::Pocket>, CallToolResult> {
        tool_result(self.options.model(Command::PocketThroughAll(args)).await)
    }

    #[tool(
        description = "Read a Part Design Body's tip and a page of its members in feature order, including sketches.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_body(
        &self,
        Parameters(args): Parameters<InspectBody>,
    ) -> Result<Json<BodyState>, CallToolResult> {
        tool_result(self.options.model(Command::InspectBody(args)).await)
    }

    #[tool(
        description = "Cut a depth-limited Pocket from a closed sketch in the same Body. By default the cut runs opposite the sketch normal. Set reversed to cut along the normal.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn pocket_sketch(
        &self,
        Parameters(args): Parameters<PocketSketch>,
    ) -> Result<Json<DepthPocket>, CallToolResult> {
        tool_result(self.options.model(Command::PocketSketch(args)).await)
    }

    #[tool(
        description = "Repeat the feature at the Body tip along a Body origin axis. Specify the distance between adjacent instances and the total count including the source.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn linear_pattern(
        &self,
        Parameters(args): Parameters<LinearPattern>,
    ) -> Result<Json<Pattern>, CallToolResult> {
        tool_result(self.options.model(Command::LinearPattern(args)).await)
    }

    #[tool(
        description = "Revolve a closed sketch about a Body origin axis to add material or start a solid. Use a profile on a plane containing the axis.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn revolve_sketch(
        &self,
        Parameters(args): Parameters<RotateProfile>,
    ) -> Result<Json<RotationalFeature>, CallToolResult> {
        tool_result(self.options.model(Command::RevolveSketch(args)).await)
    }

    #[tool(
        description = "Revolve a closed sketch about a Body origin axis and subtract it from the solid. Use a profile on a plane containing the axis.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn groove_sketch(
        &self,
        Parameters(args): Parameters<RotateProfile>,
    ) -> Result<Json<RotationalFeature>, CallToolResult> {
        tool_result(self.options.model(Command::GrooveSketch(args)).await)
    }

    #[tool(
        description = "Sweep a closed sketch along a helix around a Body origin axis to add material, for example to form an external thread.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn additive_helix(
        &self,
        Parameters(args): Parameters<HelicalProfile>,
    ) -> Result<Json<HelicalFeature>, CallToolResult> {
        tool_result(self.options.model(Command::AdditiveHelix(args)).await)
    }

    #[tool(
        description = "Sweep a closed sketch along a helix around a Body origin axis to remove material, for example to cut an internal thread.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn subtractive_helix(
        &self,
        Parameters(args): Parameters<HelicalProfile>,
    ) -> Result<Json<HelicalFeature>, CallToolResult> {
        tool_result(self.options.model(Command::SubtractiveHelix(args)).await)
    }

    #[tool(
        description = "Repeat the feature at the Body tip around a Body origin axis. Specify the total angle and number of occurrences including the source.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn polar_pattern(
        &self,
        Parameters(args): Parameters<PolarPattern>,
    ) -> Result<Json<PolarFeature>, CallToolResult> {
        tool_result(self.options.model(Command::PolarPattern(args)).await)
    }

    #[tool(
        description = "Apply an equal-distance chamfer to named edges on the current solid Body tip in one Undo step.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn chamfer_edges(
        &self,
        Parameters(args): Parameters<ChamferEdges>,
    ) -> Result<Json<Chamfer>, CallToolResult> {
        tool_result(self.options.model(Command::ChamferEdges(args)).await)
    }

    #[tool(
        description = "Apply a constant-radius fillet to named edges on the current solid Body tip in one Undo step.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn fillet_edges(
        &self,
        Parameters(args): Parameters<FilletEdges>,
    ) -> Result<Json<Fillet>, CallToolResult> {
        tool_result(self.options.model(Command::FilletEdges(args)).await)
    }
}
