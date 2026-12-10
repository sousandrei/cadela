use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};

use serde::{Deserialize, Serialize};

use crate::rpc::{
    Command, CreateBody, CreatePad, PocketThroughAll,
    advanced_design::{DraftFaces, LoftProfiles, MultiTransform, ShellThickness, SweepProfile},
    part_design::{
        BodyAxis, BodyBoolean, ChamferEdges, CloneBody, CreateBodyDatum, CreateBodyPattern,
        CreateBodyPrimitive, DefeatureBody, FilletEdges, HelicalProfile, InspectBody,
        LinearPattern, MoveBodyFeature, PocketSketch, PolarPattern, ReorderBodyFeature,
        RotateProfile, SetBodyFeatureOption, SetBodyTip, SetFeatureSuppressed,
    },
    part_design_specialty::{
        AnalyzeSteppedShaft, CreateInvoluteGear, CreateSprocket, CreateSteppedShaft,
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
    #[serde(skip_serializing_if = "Option::is_none")]
    allow_compound: Option<bool>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SteppedShaft {
    #[serde(flatten)]
    identity: output::ObjectIdentity,
    body_id: String,
    profile_id: String,
    length_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ShaftSample {
    position_mm: f64,
    #[schemars(description = "Section forces in shaft-local x, y and z, in newtons.")]
    force_n: [f64; 3],
    #[schemars(description = "Section moments about shaft-local x, y and z, in newton-meters.")]
    moment_nm: [f64; 3],
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ShaftAnalysis {
    #[serde(flatten)]
    identity: output::ObjectIdentity,
    length_mm: f64,
    samples: Vec<ShaftSample>,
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

#[derive(Deserialize, Serialize, JsonSchema)]
struct SolidFeature {
    #[serde(flatten)]
    object: output::ObjectIdentity,
    body_id: String,
    volume_mm3: f64,
    updated: bool,
}

#[tool_router(router = part_design_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Set which solid feature a Part Design Body exposes as its tip. Returns the Body and its updated feature history.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_body_tip(
        &self,
        Parameters(args): Parameters<SetBodyTip>,
    ) -> Result<Json<BodyState>, CallToolResult> {
        tool_result(self.options.model(Command::SetBodyTip(args)).await)
    }

    #[tool(
        description = "Suppress or restore a Part Design feature and recompute its dependents. Returns the updated Body.",
        annotations(
            destructive_hint = true,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn set_feature_suppressed(
        &self,
        Parameters(args): Parameters<SetFeatureSuppressed>,
    ) -> Result<Json<BodyState>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::SetFeatureSuppressed(args))
                .await,
        )
    }

    #[tool(
        description = "Move a feature after another member of the same Body, or to the start when after_id is omitted. Returns the updated Body.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn reorder_body_feature(
        &self,
        Parameters(args): Parameters<ReorderBodyFeature>,
    ) -> Result<Json<BodyState>, CallToolResult> {
        tool_result(self.options.model(Command::ReorderBodyFeature(args)).await)
    }

    #[tool(
        description = "Create a native datum point or coordinate system in a Body, with a Body-local position in millimeters and optional yaw, pitch and roll in degrees.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_body_datum(
        &self,
        Parameters(args): Parameters<CreateBodyDatum>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBodyDatum(args)).await)
    }

    #[tool(
        description = "Move a transferable sketch, datum, or solid feature to another Body in the same document. Returns its identity in the destination Body.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn move_body_feature(
        &self,
        Parameters(args): Parameters<MoveBodyFeature>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::MoveBodyFeature(args)).await)
    }

    #[tool(
        description = "Create a Part Design Body whose native base feature parametrically clones an existing solid or Body.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn clone_body(
        &self,
        Parameters(args): Parameters<CloneBody>,
    ) -> Result<Json<BodyState>, CallToolResult> {
        tool_result(self.options.model(Command::CloneBody(args)).await)
    }

    #[tool(
        description = "Fuse, cut, or intersect a Part Design Body with other Bodies using a native history feature.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn boolean_body(
        &self,
        Parameters(args): Parameters<BodyBoolean>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::BodyBoolean(args)).await)
    }

    #[tool(
        description = "Add, subtract, or intersect a native Part Design primitive in a Body. Placement is relative to the Body.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn create_body_primitive(
        &self,
        Parameters(args): Parameters<CreateBodyPrimitive>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBodyPrimitive(args)).await)
    }

    #[tool(
        description = "Remove selected faces from the current Body tip with native parametric Defeaturing and heal the surrounding faces.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn defeature_body(
        &self,
        Parameters(args): Parameters<DefeatureBody>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::DefeatureBody(args)).await)
    }

    #[tool(
        description = "Edit native Part Design feature options, including hole threads and drill points, chamfer variants, pattern spacing and suppression, datum attachment, and profile start offsets.",
        annotations(
            destructive_hint = true,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn set_body_feature_option(
        &self,
        Parameters(args): Parameters<SetBodyFeatureOption>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::SetBodyFeatureOption(args))
                .await,
        )
    }

    #[tool(
        description = "Repeat a Part Design feature on selected points, along a path, or in a circular arrangement. Returns the native pattern feature.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn create_body_pattern(
        &self,
        Parameters(args): Parameters<CreateBodyPattern>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBodyPattern(args)).await)
    }

    #[tool(
        description = "Create an editable native FreeCAD involute gear profile in a Part Design Body. Pad an external profile or use an internal profile to cut a blank.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_involute_gear(
        &self,
        Parameters(args): Parameters<CreateInvoluteGear>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateInvoluteGear(args)).await)
    }

    #[tool(
        description = "Create an editable native FreeCAD roller-chain sprocket profile in a Part Design Body. Use pad_sketch to make the solid.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_sprocket(
        &self,
        Parameters(args): Parameters<CreateSprocket>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateSprocket(args)).await)
    }

    #[tool(
        description = "Create an editable stepped shaft from axial lengths, diameters and an optional through bore. Returns the new Body, constrained sketch and Revolution.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_stepped_shaft(
        &self,
        Parameters(args): Parameters<CreateSteppedShaft>,
    ) -> Result<Json<SteppedShaft>, CallToolResult> {
        tool_result(self.options.model(Command::CreateSteppedShaft(args)).await)
    }

    #[tool(
        description = "Use FreeCAD's native shaft solver to sample section forces and moments for a stepped shaft with a fixed end and midpoint loads. Positions and loads use shaft-local coordinates.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn analyze_stepped_shaft(
        &self,
        Parameters(args): Parameters<AnalyzeSteppedShaft>,
    ) -> Result<Json<ShaftAnalysis>, CallToolResult> {
        tool_result(self.options.model(Command::AnalyzeSteppedShaft(args)).await)
    }

    #[tool(
        description = "Create a native additive or subtractive loft through ordered closed sketches in a Part Design Body. Pass feature_id to update or repair an existing loft in one Undo step.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn loft_profiles(
        &self,
        Parameters(args): Parameters<LoftProfiles>,
    ) -> Result<Json<SolidFeature>, CallToolResult> {
        tool_result(self.options.model(Command::LoftProfiles(args)).await)
    }

    #[tool(
        description = "Sweep a closed sketch along a single-wire path sketch to add or remove material. Optional section sketches change the profile and a guide sketch controls orientation. Pass feature_id to update an existing pipe.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn sweep_profile(
        &self,
        Parameters(args): Parameters<SweepProfile>,
    ) -> Result<Json<SolidFeature>, CallToolResult> {
        tool_result(self.options.model(Command::SweepProfile(args)).await)
    }

    #[tool(
        description = "Remove selected faces from the solid Body tip and offset the retained faces to make an open shell with a specified wall thickness. Pass feature_id and its original base_id to update an existing Thickness.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn shell_thickness(
        &self,
        Parameters(args): Parameters<ShellThickness>,
    ) -> Result<Json<SolidFeature>, CallToolResult> {
        tool_result(self.options.model(Command::ShellThickness(args)).await)
    }

    #[tool(
        description = "Taper selected faces of the solid Body tip about a planar neutral face on that base. Pass feature_id and its original base_id to update an existing Draft.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn draft_faces(
        &self,
        Parameters(args): Parameters<DraftFaces>,
    ) -> Result<Json<SolidFeature>, CallToolResult> {
        tool_result(self.options.model(Command::DraftFaces(args)).await)
    }

    #[tool(
        description = "Repeat the Body's tip feature with ordered linear, polar, mirror, or scale transformations. Each occurrence count includes its source instance.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn multi_transform(
        &self,
        Parameters(args): Parameters<MultiTransform>,
    ) -> Result<Json<SolidFeature>, CallToolResult> {
        tool_result(self.options.model(Command::MultiTransform(args)).await)
    }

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
        description = "Pad a closed sketch or planar profile in its Part Design Body. The new Pad's Length property controls thickness.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn pad_sketch(
        &self,
        Parameters(args): Parameters<CreatePad>,
    ) -> Result<Json<output::Pad>, CallToolResult> {
        tool_result(self.options.model(Command::CreatePad(args)).await)
    }

    #[tool(
        description = "Cut a Pocket through all material using a closed sketch or planar profile in the same Part Design Body.",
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
        description = "Cut a depth-limited Pocket from a closed sketch or planar profile in the same Body. Set reversed to cut along the profile normal.",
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
