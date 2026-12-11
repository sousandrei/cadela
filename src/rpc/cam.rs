use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    Command,
    cam_motion::MotionBlock,
    validation::{absolute_file, valid_id},
};

const MAX_DEPTH_PASSES: f64 = 1_000.0;

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateCamJob {
    document_id: String,
    object_id: String,
    #[schemars(
        description = "Work offset origin in document coordinates, in millimeters, as [X, Y, Z]."
    )]
    origin_mm: [f64; 3],
    #[serde(default)]
    #[schemars(range(min = -180, max = 180), description = "Counterclockwise angle of the setup X axis around document +Z.")]
    rotation_deg: f64,
    #[schemars(description = "Extra rectangular stock on each X/Y side, in millimeters.")]
    stock_side_mm: f64,
    #[schemars(description = "Extra rectangular stock above the model, in millimeters.")]
    stock_top_mm: f64,
    safe_above_stock_mm: f64,
    clearance_above_stock_mm: f64,
    #[serde(default, skip_serializing_if = "WorkOffset::is_default")]
    work_offset: WorkOffset,
    #[serde(default, skip_serializing_if = "is_false")]
    flip_z: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    additional_model_ids: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    fixture_ids: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    stock_object_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    template_job_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    max_spindle_rpm: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    rotary_stock: Option<RotaryStock>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RotaryStock {
    axis: RotaryStockAxis,
    radius_mm: f64,
    length_mm: f64,
    start_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum RotaryStockAxis {
    A,
    B,
}

impl RotaryStock {
    fn validate(&self, external: Option<&str>, side: f64, top: f64) -> Result<()> {
        ensure!(
            external.is_none()
                && side == 0.0
                && top == 0.0
                && (0.01..=10_000.0).contains(&self.radius_mm)
                && (0.01..=10_000.0).contains(&self.length_mm)
                && self.start_mm.abs() <= 10_000.0,
            "use an explicit cylindrical blank without box allowances or external stock"
        );
        Ok(())
    }
}

#[derive(Default, Deserialize, Serialize, JsonSchema)]
enum WorkOffset {
    #[default]
    G54,
    G55,
    G56,
    G57,
    G58,
    G59,
}

impl WorkOffset {
    fn is_default(&self) -> bool {
        matches!(self, Self::G54)
    }
}

fn is_false(value: &bool) -> bool {
    !value
}
fn is_true(value: &bool) -> bool {
    *value
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ConfigureCamSetup {
    document_id: String,
    job_id: String,
    origin_mm: [f64; 3],
    #[serde(default)]
    rotation_deg: f64,
    #[serde(default)]
    flip_z: bool,
    work_offset: WorkOffset,
    stock_side_mm: f64,
    stock_top_mm: f64,
    safe_above_stock_mm: f64,
    clearance_above_stock_mm: f64,
    #[serde(default)]
    fixture_ids: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    stock_object_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    max_spindle_rpm: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    rotary_stock: Option<RotaryStock>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SimulateCamStock {
    document_id: String,
    job_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        range(min = 0.01, max = 2.0),
        description = "Maximum planar arc chord error and maximum vertical increment for sloped stock sweeps, in millimeters."
    )]
    chord_error_mm: Option<f64>,
    #[serde(default, skip_serializing_if = "is_false")]
    #[schemars(
        description = "Measure excess material and gouged target volume against the setup models."
    )]
    compare_model: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[schemars(
        length(max = 64),
        description = "Setup XY points in millimeters for measuring stock-to-model surface height deviation."
    )]
    deviation_samples_xy_mm: Vec<[f64; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Stop after this active operation, including all earlier active operations."
    )]
    through_operation_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Save the simulated solid in FreeCAD. Defaults to true. Use false for volume and deviation queries without creating an object."
    )]
    save_stock: Option<bool>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CamJobTarget {
    document_id: String,
    job_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ToolKind {
    EndMill,
    BallEndMill,
    Drill,
    Tap,
    ThreadMill,
    VBit,
    Chamfer,
    Probe,
    DragKnife,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AddCamTool {
    document_id: String,
    job_id: String,
    kind: ToolKind,
    #[schemars(range(min = 1, max = 999))]
    tool_number: u16,
    diameter_mm: f64,
    cut_length_mm: f64,
    length_mm: f64,
    feed_mm_min: f64,
    plunge_mm_min: f64,
    rapid_mm_min: f64,
    #[schemars(
        description = "Spindle speed in RPM. Use zero for a probe and a positive speed for cutting tools."
    )]
    spindle_rpm: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Optional absolute .fctb file from the FreeCAD tool library. The request supplies the dimensions and feeds for this setup."
    )]
    tool_bit_path: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Tool bit asset ID from list_cam_tool_assets.")]
    tool_asset_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum AssetKind {
    Toolbit,
    Shape,
    Library,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum AssetStore {
    Local,
    Builtin,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ListCamToolAssets {
    kind: AssetKind,
    store: AssetStore,
    #[serde(default)]
    offset: u32,
    #[serde(default = "limit_default")]
    #[schemars(range(min = 1, max = 100))]
    limit: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportCamToolBit {
    document_id: String,
    job_id: String,
    tool_id: String,
    #[schemars(description = "Absolute path for a new native FreeCAD .fctb tool bit.")]
    path: String,
}

#[derive(Clone, Copy, Deserialize, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum OperationKind {
    Face,
    Drill,
    Tapping,
    ThreadMill,
    HelicalBore,
    Pocket,
    PocketShape,
    Profile,
    Adaptive,
    Slot,
    Engrave,
    Deburr,
    VCarve,
    Flute,
    PlanarSurface,
    Probe,
    KnifeProfile,
    CustomMotion,
    FromShape,
    #[serde(rename = "rough_3d")]
    Rough3d,
    #[serde(rename = "pocket_3d")]
    Pocket3d,
    #[serde(rename = "surface_3d")]
    Surface3d,
    Waterline,
    RotarySurface,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum RotaryPattern {
    Spiral,
    Parallel,
    Rings,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RotarySurface {
    pattern: RotaryPattern,
    axial_range_mm: [f64; 2],
    #[schemars(
        description = "Start and end angles in unwound degrees. Rings require one full revolution. For a spiral, end equals start plus 360 times the axial span divided by axial stepover."
    )]
    angular_range_deg: [f64; 2],
    axial_stepover_mm: f64,
    angular_step_deg: f64,
    #[serde(default)]
    radial_stock_mm: f64,
}

impl RotarySurface {
    fn validate(&self) -> Result<()> {
        let [a, b] = self.axial_range_mm;
        let [first, last] = self.angular_range_deg;
        ensure!(
            a.abs() <= 10_000.0
                && b.abs() <= 10_000.0
                && a < b
                && first.abs() <= 360_000.0
                && last.abs() <= 360_000.0
                && first < last
                && last - first <= 36_000.0
                && (0.05..=100.0).contains(&self.axial_stepover_mm)
                && (0.25..=45.0).contains(&self.angular_step_deg)
                && (0.0..=100.0).contains(&self.radial_stock_mm)
                && ((b - a) * 4.0 / self.axial_stepover_mm + 9.0)
                    * (360.0 / self.angular_step_deg + 1.0)
                    <= 1_000_000.0,
            "use a bounded rotary surface sampling grid and increasing axial and angular ranges"
        );
        if matches!(self.pattern, RotaryPattern::Spiral) {
            let end = first + 360.0 * (b - a) / self.axial_stepover_mm;
            ensure!(
                (last - end).abs() <= 1e-5,
                "a spiral's angular span is determined by axial span and stepover"
            );
        }
        if matches!(self.pattern, RotaryPattern::Rings) {
            ensure!(
                (last - first - 360.0).abs() <= 1e-5,
                "rotary rings require a full 360-degree sweep"
            );
        }
        Ok(())
    }

    fn validate_passes(&self, start_radius: Option<f64>, radial_step: Option<f64>) -> Result<()> {
        let (Some(radius), Some(step)) = (start_radius, radial_step) else {
            return Ok(());
        };
        let axial = self.axial_range_mm[1] - self.axial_range_mm[0];
        let turns = self.angular_range_deg[1] - self.angular_range_deg[0];
        let intervals = (turns / self.angular_step_deg).ceil() + 1.0;
        let layer_moves = match self.pattern {
            RotaryPattern::Spiral => intervals + 8.0,
            RotaryPattern::Rings => (axial / self.axial_stepover_mm + 2.0) * (intervals + 1.0),
            RotaryPattern::Parallel => intervals * (4.0 * axial / self.axial_stepover_mm + 10.0),
        };
        ensure!(
            radius > 0.0 && step > 0.0 && (radius / step).ceil() * layer_moves <= 100_000.0,
            "use a coarser rotary toolpath to stay within the motion command budget"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SurfacePattern {
    Line,
    Zigzag,
    Circular,
    CircularZigzag,
    Offset,
    Spiral,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum WaterlineAlgorithm {
    DropCutter,
    Adaptive,
    Experimental,
}

#[derive(Deserialize, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum PlanarStrategy {
    SurfaceScan,
    Waterline,
    ZLevelHybrid,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ZLevelPattern {
    None,
    Line,
    Zigzag,
    Offset,
    Adaptive,
    Grid,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ThreeAxisOptions {
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 0, max = 10))]
    radial_stock_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 0, max = 10))]
    axial_stock_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Use cleared regions from preceding active milling operations in this setup."
    )]
    rest_machining: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    surface_pattern: Option<SurfacePattern>,
    #[serde(skip_serializing_if = "Option::is_none")]
    waterline_algorithm: Option<WaterlineAlgorithm>,
    #[serde(skip_serializing_if = "Option::is_none")]
    planar_strategy: Option<PlanarStrategy>,
    #[serde(skip_serializing_if = "Option::is_none")]
    z_level_pattern: Option<ZLevelPattern>,
    #[serde(skip_serializing_if = "Option::is_none")]
    adaptive_sampling: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 0.05, max = 5))]
    sample_interval_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Distance of the finishing tool tip above the calculated surface, in millimeters."
    )]
    finishing_offset_mm: Option<f64>,
}

impl ThreeAxisOptions {
    fn validate(&self, kind: OperationKind) -> Result<()> {
        let roughing = matches!(kind, OperationKind::Rough3d | OperationKind::Pocket3d);
        let planar = kind == OperationKind::PlanarSurface;
        let finishing =
            planar || matches!(kind, OperationKind::Surface3d | OperationKind::Waterline);
        let planar_scan = planar
            && self
                .planar_strategy
                .as_ref()
                .is_none_or(|value| *value == PlanarStrategy::SurfaceScan);
        ensure!(
            self.radial_stock_mm.is_none_or(|value| {
                (0.0..=10.0).contains(&value) && (roughing || kind == OperationKind::Adaptive)
            }) && self
                .axial_stock_mm
                .is_none_or(|value| { (0.0..=10.0).contains(&value) && roughing }),
            "use stock allowances from 0 to 10 mm on a supported roughing operation"
        );
        ensure!(
            self.rest_machining.is_none_or(|_| roughing
                || matches!(
                    kind,
                    OperationKind::Pocket | OperationKind::PocketShape | OperationKind::Adaptive
                )),
            "use rest machining for pocketing or adaptive clearing"
        );
        ensure!(
            (self.surface_pattern.is_none() || kind == OperationKind::Surface3d || planar_scan)
                && (self.waterline_algorithm.is_none() || kind == OperationKind::Waterline)
                && (self.planar_strategy.is_none() || planar)
                && (self.z_level_pattern.is_none()
                    || (planar && self.planar_strategy == Some(PlanarStrategy::ZLevelHybrid)))
                && (self.adaptive_sampling.is_none()
                    || (planar && self.planar_strategy != Some(PlanarStrategy::ZLevelHybrid)))
                && self
                    .sample_interval_mm
                    .is_none_or(|value| finishing && (0.05..=5.0).contains(&value))
                && self
                    .finishing_offset_mm
                    .is_none_or(|value| finishing && (0.0..=10.0).contains(&value)),
            "use a finishing pattern, algorithm, sample interval or offset on the matching finishing operation"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ProbeGrid {
    #[schemars(range(min = 2, max = 32))]
    columns: u8,
    #[schemars(range(min = 2, max = 32))]
    rows: u8,
    #[schemars(
        description = "Controller-local .txt log filename, without directories. Posting creates only the offline CNC program."
    )]
    log_name: String,
}

#[derive(Clone, Copy, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum FacingPattern {
    Zigzag,
    Bidirectional,
    Directional,
    SpiralCircular,
    SpiralRectangular,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ProfileSide {
    Inside,
    Outside,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ThreadSettings {
    major_diameter_mm: f64,
    pitch_mm: f64,
    #[schemars(range(min = 1, max = 16))]
    passes: u8,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetCamOperation {
    document_id: String,
    job_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Supply an existing operation ID to replace its settings.")]
    operation_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Source solid for face selections in a multi-model job.")]
    object_id: Option<String>,
    #[serde(default = "enabled", skip_serializing_if = "is_true")]
    active: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Optional start point [X, Y] in setup coordinates, in millimeters, for pocket or profile."
    )]
    start_xy_mm: Option<[f64; 2]>,
    tool_id: String,
    kind: OperationKind,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Set the tool axis in setup XYZ coordinates. Operation depths are measured along that axis from the job origin."
    )]
    indexed_tool_axis: Option<[f64; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    rotary_surface: Option<RotarySurface>,
    #[serde(skip_serializing_if = "Option::is_none")]
    three_axis: Option<ThreeAxisOptions>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        with = "Option<String>",
        length(max = 8192),
        description = "Required for custom_motion. Up to 128 absolute G0/G1 lines in setup millimeters, with space-separated XYZ words and explicit F in mm/min on every G1. Begin and end with vertical G0 at clearance. Set X and Y using G0 before feeding."
    )]
    motion_nc: Option<MotionBlock>,
    #[serde(default)]
    #[schemars(
        length(max = 64),
        description = "Source face names from list_subelements. Use cylindrical hole faces for drilling, one cylindrical bore wall for helical boring, planar floors for pockets, one planar face for profiling, and omit for stock facing."
    )]
    faces: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[schemars(
        length(max = 64),
        description = "Numbered edges for engraving, deburring, or fluting, or closed horizontal outlines for profile, pocket_shape, or adaptive clearing."
    )]
    edges: Vec<String>,
    #[serde(default, skip_serializing_if = "is_false")]
    #[schemars(
        description = "Profile a model's full outline, or pocket the selected model's upward planar floors at the requested final Z."
    )]
    whole_model: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Two distinct [X,Y] points defining a slot centerline in setup coordinates, in millimeters."
    )]
    slot_points_mm: Option<[[f64; 2]; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Native clearing pattern for stock facing.")]
    facing_pattern: Option<FacingPattern>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Cut on the inside or outside of the selected profile outline. Defaults to outside."
    )]
    profile_side: Option<ProfileSide>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        range(min = 1, max = 100),
        description = "Cutter stepover percentage for facing, pocketing, adaptive clearing, or planar surfacing."
    )]
    step_over_percent: Option<u8>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Starting Z in the operation frame in millimeters, or the cylindrical stock radius for rotary surfacing. Supply except for deburring."
    )]
    start_z_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Final Z below the start in the operation frame in millimeters, or the minimum permitted radius for rotary surfacing. Deburring computes its own depth."
    )]
    final_z_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Finished chamfer width in millimeters for deburring.")]
    chamfer_width_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    probe_grid: Option<ProbeGrid>,
    #[schemars(
        description = "Depth per pass in millimeters. Supply for facing, pocketing, profiling, and helical boring."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    step_down_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Depth per peck in millimeters for a full-retract drilling cycle.")]
    peck_depth_mm: Option<f64>,
    #[serde(default, skip_serializing_if = "is_false")]
    #[schemars(description = "Use the G73 chip-breaking cycle with the specified peck depth.")]
    chip_break: bool,
    #[serde(default, skip_serializing_if = "is_false")]
    #[schemars(
        description = "Use G85 feed retract for a drill operation, without pecking or dwell."
    )]
    feed_retract: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Dwell in seconds for G82 drilling or floating-chuck tapping.")]
    dwell_s: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Internal right-hand thread settings for thread milling. The selected bore defines the minor diameter."
    )]
    thread: Option<ThreadSettings>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Maximum descent per revolution in millimeters, required for helical boring and at most the step down."
    )]
    helix_pitch_mm: Option<f64>,
}

fn enabled() -> bool {
    true
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct OrderCamOperations {
    document_id: String,
    job_id: String,
    #[schemars(
        length(min = 1, max = 64),
        description = "Every operation ID in the order to machine it."
    )]
    operation_ids: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CopyCamOperation {
    document_id: String,
    job_id: String,
    operation_id: String,
}

fn limit_default() -> u32 {
    40
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectCamPath {
    document_id: String,
    job_id: String,
    operation_id: String,
    #[serde(default)]
    offset: u32,
    #[serde(default = "limit_default")]
    #[schemars(range(min = 1, max = 100))]
    limit: u32,
}

#[derive(Clone, Copy, Deserialize, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Post {
    Linuxcnc,
    Grbl,
    Fanuc,
    Haas,
    Centroid,
    Mach3Mach4,
    MassoG3,
    Dynapath,
    Smoothie,
    Marlin,
    Generic,
    Dxf,
    Svg,
}

impl Post {
    pub(super) fn is_drawing(self) -> bool {
        matches!(self, Self::Dxf | Self::Svg)
    }

    fn extensions(self) -> &'static [&'static str] {
        match self {
            Self::Dxf => &["dxf"],
            Self::Svg => &["svg"],
            _ => &["ngc", "nc", "gcode", "tap"],
        }
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Units {
    Mm,
    Inch,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct PostprocessCamJob {
    document_id: String,
    job_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Default is the job's machine controller, or LinuxCNC for a job without a profile."
    )]
    postprocessor: Option<Post>,
    units: Units,
    #[schemars(
        description = "Absolute output path with a suffix matching the controller or drawing format."
    )]
    path: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[schemars(
        length(max = 64),
        description = "Optional selection of active operations. The job order is preserved."
    )]
    operation_ids: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(length(max = 160), description = "Single-line CNC program comment.")]
    program_comment: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Queue an optional or mandatory pause after the last operation has retracted."
    )]
    pause_after: Option<ProgramPause>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        length(max = 160),
        description = "Up to eight standalone non-motion NC lines placed before program end. Supports M0, M1, M5, M9, and G4 P with 0 to 60 seconds."
    )]
    tail_nc: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ProgramPause {
    Optional,
    Mandatory,
}

fn valid_tail_nc(text: &str) -> bool {
    let mut lines = text.lines();
    !text.is_empty()
        && text.len() <= 160
        && lines.clone().count() <= 8
        && lines.all(|line| {
            if matches!(line, "M0" | "M1" | "M5" | "M9") {
                return true;
            }
            line.strip_prefix("G4 P").is_some_and(|seconds| {
                seconds
                    .bytes()
                    .all(|byte| byte.is_ascii_digit() || byte == b'.')
                    && seconds
                        .parse::<f64>()
                        .is_ok_and(|value| (0.0..=60.0).contains(&value))
            })
        })
}

fn positive(v: f64) -> bool {
    v.is_finite() && v > 0.0
}

fn element_name(v: &str, prefix: &str) -> bool {
    v.strip_prefix(prefix).is_some_and(|number| {
        !number.starts_with('0')
            && !number.is_empty()
            && number.len() <= 9
            && number.bytes().all(|c| c.is_ascii_digit())
    })
}

pub(crate) fn applies(command: &Command) -> bool {
    matches!(
        command,
        Command::CreateCamJob(_)
            | Command::ConfigureCamSetup(_)
            | Command::SetCamMachine(_)
            | Command::SelectCamMachine(_)
            | Command::ListCamMachines(_)
            | Command::ExportCamMachine(_)
            | Command::ImportCamMachine(_)
            | Command::ListCamPostprocessors
            | Command::SimulateCamStock(_)
            | Command::StartCamStockSimulation(_)
            | Command::InspectCamStockSimulation(_)
            | Command::CancelCamStockSimulation(_)
            | Command::InspectCamJob(_)
            | Command::AddCamTool(_)
            | Command::ListCamToolAssets(_)
            | Command::ExportCamToolBit(_)
            | Command::SetCamOperation(_)
            | Command::SetCamDressups(_)
            | Command::ReviewCamJob(_)
            | Command::OrderCamOperations(_)
            | Command::CopyCamOperation(_)
            | Command::GenerateCamPaths(_)
            | Command::InspectCamPath(_)
            | Command::PostprocessCamJob(_)
    )
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let (doc, target) = match command {
        Command::SetCamMachine(args) => return args.validate(),
        Command::ExportCamMachine(args) => return args.validate(),
        Command::ImportCamMachine(args) => return args.validate(),
        Command::SelectCamMachine(args) => return args.validate(),
        Command::ListCamMachines(args) => {
            ensure!(valid_id(&args.document_id), "use a valid CAM document ID");
            return Ok(());
        }
        Command::CreateCamJob(args) => {
            if let Some(stock) = &args.rotary_stock {
                stock.validate(
                    args.stock_object_id.as_deref(),
                    args.stock_side_mm,
                    args.stock_top_mm,
                )?;
            }
            validate_setup(
                args.origin_mm,
                args.rotation_deg,
                [args.stock_side_mm, args.stock_top_mm],
                [args.safe_above_stock_mm, args.clearance_above_stock_mm],
            )?;
            validate_setup_links(
                &args.fixture_ids,
                args.stock_object_id.as_deref(),
                args.max_spindle_rpm,
            )?;
            let mut ids = HashSet::from([args.object_id.as_str()]);
            ensure!(
                args.additional_model_ids.len() <= 15
                    && args
                        .additional_model_ids
                        .iter()
                        .all(|id| valid_id(id) && ids.insert(id)),
                "use up to 16 distinct source models"
            );
            ensure!(
                args.template_job_id.as_deref().is_none_or(valid_id),
                "use a valid template job ID"
            );
            (&args.document_id, &args.object_id)
        }
        Command::ConfigureCamSetup(args) => {
            if let Some(stock) = &args.rotary_stock {
                stock.validate(
                    args.stock_object_id.as_deref(),
                    args.stock_side_mm,
                    args.stock_top_mm,
                )?;
            }
            validate_setup(
                args.origin_mm,
                args.rotation_deg,
                [args.stock_side_mm, args.stock_top_mm],
                [args.safe_above_stock_mm, args.clearance_above_stock_mm],
            )?;
            validate_setup_links(
                &args.fixture_ids,
                args.stock_object_id.as_deref(),
                args.max_spindle_rpm,
            )?;
            (&args.document_id, &args.job_id)
        }
        Command::SimulateCamStock(args) | Command::StartCamStockSimulation(args) => {
            ensure!(
                args.through_operation_id.as_deref().is_none_or(valid_id),
                "use a valid CAM operation ID"
            );
            ensure!(
                args.chord_error_mm
                    .is_none_or(|value| (0.01..=2.0).contains(&value)),
                "use a chord error of 0.01 to 2 mm"
            );
            ensure!(
                args.deviation_samples_xy_mm.len() <= 64
                    && args
                        .deviation_samples_xy_mm
                        .iter()
                        .flatten()
                        .all(|value| value.abs() <= 1e6),
                "use up to 64 finite setup XY samples within ±1,000,000 mm"
            );
            (&args.document_id, &args.job_id)
        }
        Command::InspectCamStockSimulation(args) | Command::CancelCamStockSimulation(args) => {
            (&args.document_id, &args.job_id)
        }
        Command::AddCamTool(args) => {
            ensure!(
                args.tool_bit_path
                    .as_deref()
                    .is_none_or(|path| absolute_file(path, &["fctb"])),
                "use an absolute .fctb path"
            );
            ensure!(
                args.tool_asset_id.as_deref().is_none_or(|id| valid_id(id)
                    && id.len() <= 128
                    && id.bytes().all(
                        |c| c.is_ascii_alphanumeric() || matches!(c, b' ' | b'.' | b'-' | b'_')
                    ))
                    && !(args.tool_asset_id.is_some() && args.tool_bit_path.is_some()),
                "use one local tool bit asset ID or file path"
            );
            ensure!(
                (1..=999).contains(&args.tool_number)
                    && (args.spindle_rpm == 0)
                        == matches!(args.kind, ToolKind::Probe | ToolKind::DragKnife)
                    && [
                        args.diameter_mm,
                        args.cut_length_mm,
                        args.length_mm,
                        args.feed_mm_min,
                        args.plunge_mm_min,
                        args.rapid_mm_min
                    ]
                    .into_iter()
                    .all(positive)
                    && args.cut_length_mm <= args.length_mm
                    && (!matches!(args.kind, ToolKind::BallEndMill)
                        || args.cut_length_mm >= args.diameter_mm / 2.0),
                "use valid tool dimensions and feeds, zero RPM for non-rotating tools, and a ball end mill cutting length at least its radius"
            );
            (&args.document_id, &args.job_id)
        }
        Command::ListCamToolAssets(args) => {
            ensure!(
                (1..=100).contains(&args.limit) && args.offset < i32::MAX as u32,
                "use a valid asset page"
            );
            return Ok(());
        }
        Command::ExportCamToolBit(args) => {
            ensure!(
                valid_id(&args.tool_id) && absolute_file(&args.path, &["fctb"]),
                "use a valid tool ID and absolute .fctb path"
            );
            (&args.document_id, &args.job_id)
        }
        Command::SetCamOperation(args) => {
            ensure!(
                args.rotary_surface.is_some() == (args.kind == OperationKind::RotarySurface),
                "supply rotary_surface only for a rotary surface operation"
            );
            if let Some(surface) = &args.rotary_surface {
                surface.validate()?;
                surface.validate_passes(args.start_z_mm, args.step_down_mm)?;
                ensure!(
                    !matches!(
                        surface.pattern,
                        RotaryPattern::Spiral | RotaryPattern::Rings
                    ) || args.faces.is_empty(),
                    "use explicit axial and angular bounds for rotary spirals and rings"
                );
            }
            ensure!(
                args.indexed_tool_axis.is_none_or(|axis| {
                    axis.iter().all(|value| value.abs() <= 1.0)
                        && (axis.iter().map(|value| value * value).sum::<f64>() - 1.0).abs() <= 1e-5
                        && matches!(
                            args.kind,
                            OperationKind::Drill
                                | OperationKind::Face
                                | OperationKind::Pocket
                                | OperationKind::PocketShape
                                | OperationKind::Profile
                                | OperationKind::Adaptive
                                | OperationKind::Engrave
                                | OperationKind::Deburr
                                | OperationKind::VCarve
                                | OperationKind::PlanarSurface
                                | OperationKind::HelicalBore
                        )
                }),
                "use a unit indexed tool axis on a supported machining operation"
            );
            if let Some(options) = &args.three_axis {
                options.validate(args.kind)?;
            }
            ensure!(
                valid_id(&args.tool_id) && args.operation_id.as_deref().is_none_or(valid_id),
                "use valid tool and operation IDs"
            );
            ensure!(
                args.object_id.as_deref().is_none_or(valid_id),
                "use a valid CAM source object ID"
            );
            ensure!(
                args.start_xy_mm.is_none_or(|point| {
                    matches!(
                        args.kind,
                        OperationKind::Pocket | OperationKind::PocketShape | OperationKind::Profile
                    ) && point.iter().all(|value| value.is_finite())
                }),
                "use finite start coordinates for a pocket or profile"
            );
            let depth = match (args.start_z_mm, args.final_z_mm) {
                (None, None) if args.kind == OperationKind::Deburr => 0.0,
                (Some(start), Some(final_z))
                    if args.kind != OperationKind::Deburr && positive(start - final_z) =>
                {
                    start - final_z
                }
                _ => anyhow::bail!(
                    "use finite depths with start Z above final Z, or omit both for deburring"
                ),
            };
            let mut seen = HashSet::new();
            ensure!(
                args.faces.len() <= 64
                    && args
                        .faces
                        .iter()
                        .all(|f| element_name(f, "Face") && seen.insert(f)),
                "use up to 64 distinct numbered faces"
            );
            ensure!(
                args.edges.len() <= 64
                    && args
                        .edges
                        .iter()
                        .all(|edge| element_name(edge, "Edge") && seen.insert(edge))
                    && i32::from(!args.faces.is_empty())
                        + i32::from(!args.edges.is_empty())
                        + i32::from(args.whole_model)
                        <= 1,
                "choose one geometry source using distinct faces or edges, or the whole model"
            );
            let outline = !args.edges.is_empty();
            let count = args.faces.len();
            ensure!(
                args.motion_nc.is_some() == (args.kind == OperationKind::CustomMotion),
                "supply motion_nc only for a custom motion operation"
            );
            match args.kind {
                OperationKind::RotarySurface => ensure!(
                    !outline && !args.whole_model && args.object_id.is_none(),
                    "use the single setup model, optionally restricted to its selected faces"
                ),
                OperationKind::Rough3d => ensure!(
                    count == 0 && !outline && args.object_id.is_none(),
                    "3D roughing uses the complete setup model without a selection"
                ),
                OperationKind::Pocket3d => ensure!(
                    (count > 0 || outline) && !args.whole_model,
                    "select 3D pocket faces or a closed outline"
                ),
                OperationKind::Surface3d => ensure!(
                    !outline && (count > 0 || args.object_id.is_none()),
                    "finish selected faces or the complete setup model"
                ),
                OperationKind::Waterline => ensure!(
                    !outline
                        && (count > 0 || args.object_id.is_none())
                        && (count == 0
                            || args.three_axis.as_ref().is_some_and(|options| {
                                matches!(
                                    options.waterline_algorithm,
                                    Some(WaterlineAlgorithm::Adaptive)
                                )
                            })),
                    "use the complete setup for waterline, or select faces with the adaptive waterline algorithm"
                ),
                OperationKind::CustomMotion => ensure!(
                    count == 0 && !outline && !args.whole_model && args.object_id.is_none(),
                    "custom motion uses setup coordinates without a geometry selection"
                ),
                OperationKind::Face | OperationKind::Probe => ensure!(
                    count == 0 && !outline && !args.whole_model,
                    "facing and probing use the stock geometry without selected faces"
                ),
                OperationKind::Drill | OperationKind::Tapping => {
                    ensure!(count > 0, "select at least one cylindrical hole face")
                }
                OperationKind::ThreadMill => {
                    ensure!(count == 1, "select one internal cylindrical pilot wall")
                }
                OperationKind::Profile | OperationKind::KnifeProfile => {
                    ensure!(
                        count == 1 || outline || args.whole_model,
                        "select one outline face, outline edges, or the whole model"
                    )
                }
                OperationKind::HelicalBore => {
                    ensure!(count == 1, "select a single cylindrical bore wall")
                }
                OperationKind::Pocket => ensure!(
                    count > 0 || args.whole_model,
                    "select a pocket floor or the whole model, or use pocket_shape for edges"
                ),
                OperationKind::PocketShape => {
                    ensure!(count > 0 || outline, "select pocket faces or outline edges")
                }
                OperationKind::Adaptive => ensure!(
                    count > 0 || outline,
                    "select pocket floors or outline edges for adaptive clearing"
                ),
                OperationKind::Slot => ensure!(
                    count <= 2 && args.edges.len() <= 2 && !args.whole_model,
                    "choose one or two faces or edges, or two slot centerline points"
                ),
                OperationKind::Engrave | OperationKind::Deburr | OperationKind::Flute => ensure!(
                    count > 0 || outline,
                    "select faces or edges for this finishing operation"
                ),
                OperationKind::FromShape => ensure!(
                    count > 0 || outline,
                    "select planar faces or edges for the uncompensated shape path"
                ),
                OperationKind::PlanarSurface => ensure!(
                    !outline
                        && (count > 0 || args.object_id.is_none())
                        && args.three_axis.as_ref().is_none_or(|options| {
                            options.planar_strategy.as_ref().is_none_or(|strategy| {
                                *strategy == PlanarStrategy::SurfaceScan || count == 0
                            })
                        }),
                    "use selected faces for a planar surface scan or the complete setup for waterline and Z-level finishing"
                ),
                OperationKind::VCarve => {
                    ensure!(count > 0, "select planar source faces")
                }
            }
            ensure!(
                if args.kind == OperationKind::Slot {
                    if count > 0 || outline {
                        args.slot_points_mm.is_none()
                    } else {
                        args.slot_points_mm.is_some_and(|[a, b]| {
                            a.into_iter().chain(b).all(f64::is_finite)
                                && (a[0] - b[0]).hypot(a[1] - b[1]) > 1e-5
                        })
                    }
                } else {
                    args.slot_points_mm.is_none()
                },
                "use selected slot geometry or two distinct finite centerline points for slotting"
            );
            ensure!(
                args.facing_pattern.is_none() || args.kind == OperationKind::Face,
                "only facing takes a facing pattern"
            );
            ensure!(
                args.profile_side.is_none() || args.kind == OperationKind::Profile,
                "only profiling takes an outline side"
            );
            ensure!(
                args.step_over_percent
                    .is_none_or(|value| (1..=100).contains(&value)
                        && matches!(
                            args.kind,
                            OperationKind::Face
                                | OperationKind::Pocket
                                | OperationKind::PocketShape
                                | OperationKind::Adaptive
                                | OperationKind::PlanarSurface
                                | OperationKind::Rough3d
                                | OperationKind::Pocket3d
                                | OperationKind::Surface3d
                                | OperationKind::Waterline
                        )),
                "use 1 to 100 percent stepover for facing, pocketing, adaptive clearing, or planar surfacing"
            );
            ensure!(
                if matches!(
                    args.kind,
                    OperationKind::Drill
                        | OperationKind::Tapping
                        | OperationKind::ThreadMill
                        | OperationKind::Deburr
                        | OperationKind::Probe
                        | OperationKind::CustomMotion
                ) {
                    args.step_down_mm.is_none()
                } else {
                    args.step_down_mm
                        .is_some_and(|step| positive(step) && depth / step <= MAX_DEPTH_PASSES)
                },
                "use a positive step down with at most {MAX_DEPTH_PASSES} depth passes when supported by the operation"
            );
            ensure!(
                args.peck_depth_mm.is_none_or(|peck| {
                    args.kind == OperationKind::Drill && positive(peck) && peck < depth
                }),
                "use a positive drill peck depth smaller than the drilling depth"
            );
            ensure!(
                !args.chip_break || args.peck_depth_mm.is_some(),
                "chip breaking requires a drill peck depth"
            );
            ensure!(
                !args.feed_retract
                    || (args.kind == OperationKind::Drill
                        && args.peck_depth_mm.is_none()
                        && args.dwell_s.is_none()),
                "feed retract requires a drill without dwell or pecking"
            );
            ensure!(
                args.dwell_s.is_none_or(|seconds| matches!(
                    args.kind,
                    OperationKind::Drill | OperationKind::Tapping
                ) && seconds > 0.0
                    && seconds <= 60.0
                    && args.peck_depth_mm.is_none()),
                "use a positive dwell up to 60 seconds without pecking"
            );
            ensure!(
                args.kind != OperationKind::Tapping || args.dwell_s.is_some(),
                "floating-chuck tapping requires a dwell in seconds"
            );
            ensure!(
                if args.kind == OperationKind::ThreadMill {
                    args.thread.as_ref().is_some_and(|thread| {
                        positive(thread.major_diameter_mm)
                            && positive(thread.pitch_mm)
                            && (1..=16).contains(&thread.passes)
                            && depth / thread.pitch_mm <= MAX_DEPTH_PASSES
                    })
                } else {
                    args.thread.is_none()
                },
                "thread milling requires a positive diameter and pitch, up to 16 passes, and at most 1000 pitches of depth"
            );
            ensure!(
                if args.kind == OperationKind::HelicalBore {
                    args.helix_pitch_mm.is_some_and(|pitch| {
                        positive(pitch)
                            && args.step_down_mm.is_some_and(|step| pitch <= step)
                            && depth / pitch <= MAX_DEPTH_PASSES
                    })
                } else {
                    args.helix_pitch_mm.is_none()
                },
                "helical boring requires a positive pitch no greater than the step down and a cut depth no greater than 1000 pitches"
            );
            ensure!(
                if args.kind == OperationKind::Deburr {
                    args.chamfer_width_mm.is_some_and(positive)
                } else {
                    args.chamfer_width_mm.is_none()
                },
                "only deburring requires a positive chamfer width"
            );
            ensure!(
                if args.kind == OperationKind::Probe {
                    args.probe_grid.as_ref().is_some_and(|grid| {
                        (2..=32).contains(&grid.columns)
                            && (2..=32).contains(&grid.rows)
                            && grid.log_name.len() <= 64
                            && grid.log_name.strip_suffix(".txt").is_some_and(|stem| {
                                !stem.is_empty()
                                    && stem.bytes().all(|byte| {
                                        byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_')
                                    })
                            })
                    })
                } else {
                    args.probe_grid.is_none()
                },
                "probe grids require 2 to 32 rows and columns and a simple .txt log filename"
            );
            (&args.document_id, &args.job_id)
        }
        Command::SetCamDressups(args) => {
            args.validate()?;
            (&args.document_id, &args.job_id)
        }
        Command::ReviewCamJob(args) => {
            args.validate()?;
            (&args.document_id, &args.job_id)
        }
        Command::CopyCamOperation(args) => {
            ensure!(valid_id(&args.operation_id), "use a valid CAM operation ID");
            (&args.document_id, &args.job_id)
        }
        Command::OrderCamOperations(args) => {
            let mut seen = HashSet::new();
            ensure!(
                (1..=64).contains(&args.operation_ids.len())
                    && args
                        .operation_ids
                        .iter()
                        .all(|id| valid_id(id) && seen.insert(id)),
                "use 1 to 64 distinct operation IDs"
            );
            (&args.document_id, &args.job_id)
        }
        Command::InspectCamPath(args) => {
            ensure!(
                valid_id(&args.operation_id)
                    && (1..=100).contains(&args.limit)
                    && args.offset < i32::MAX as u32,
                "use a valid operation ID and page"
            );
            (&args.document_id, &args.job_id)
        }
        Command::PostprocessCamJob(args) => {
            ensure!(
                absolute_file(
                    &args.path,
                    args.postprocessor.unwrap_or(Post::Linuxcnc).extensions()
                ),
                "use an absolute path with a suffix matching the postprocessor"
            );
            if args.postprocessor.is_some_and(Post::is_drawing) {
                ensure!(
                    matches!(args.units, Units::Mm)
                        && args.tail_nc.is_none()
                        && args.program_comment.is_none()
                        && args.pause_after.is_none(),
                    "use metric drawing output without NC program options"
                );
            }
            ensure!(
                args.tail_nc.as_deref().is_none_or(valid_tail_nc),
                "use up to eight standalone non-motion NC lines from the supported tail commands"
            );
            ensure!(
                args.program_comment.as_ref().is_none_or(|comment| {
                    !comment.trim().is_empty()
                        && comment.len() <= 160
                        && comment.bytes().all(|byte| {
                            (b' '..=b'~').contains(&byte) && !matches!(byte, b'(' | b')' | b';')
                        })
                }),
                "use 1 to 160 printable ASCII characters without CNC comment delimiters"
            );
            let mut ids = HashSet::new();
            ensure!(
                args.operation_ids.len() <= 64
                    && args
                        .operation_ids
                        .iter()
                        .all(|id| valid_id(id) && ids.insert(id)),
                "select distinct operation IDs"
            );
            (&args.document_id, &args.job_id)
        }
        Command::InspectCamJob(args) | Command::GenerateCamPaths(args) => {
            (&args.document_id, &args.job_id)
        }
        _ => return Ok(()),
    };
    ensure!(
        valid_id(doc) && valid_id(target),
        "use nonempty document and target IDs"
    );
    Ok(())
}

fn validate_setup(
    origin: [f64; 3],
    rotation_deg: f64,
    allowances: [f64; 2],
    heights: [f64; 2],
) -> Result<()> {
    ensure!(
        origin.iter().all(|value| value.is_finite())
            && (-180.0..=180.0).contains(&rotation_deg)
            && allowances
                .iter()
                .all(|value| value.is_finite() && *value >= 0.0),
        "use finite setup coordinates and nonnegative stock allowances"
    );
    ensure!(
        positive(heights[0]) && heights[1].is_finite() && heights[1] > heights[0],
        "place clearance above the safe plane and the safe plane above the stock"
    );
    Ok(())
}

fn validate_setup_links(fixtures: &[String], stock: Option<&str>, rpm: Option<u32>) -> Result<()> {
    let mut ids = HashSet::new();
    ensure!(
        fixtures.len() <= 16 && fixtures.iter().all(|id| valid_id(id) && ids.insert(id)),
        "use up to 16 distinct fixture object IDs"
    );
    ensure!(
        stock.is_none_or(valid_id) && rpm.is_none_or(|value| value > 0),
        "use a valid stock object ID and positive spindle limit"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use serde_json::{from_value, json, to_value};

    use super::{Command, CreateCamJob, validate};

    #[test]
    fn legacy_cam_job_serializes_without_new_setup_defaults() {
        let parameters = json!({
            "document_id": "Doc", "object_id": "Box", "origin_mm": [0, 0, 10],
            "stock_side_mm": 1, "stock_top_mm": 1, "safe_above_stock_mm": 3,
            "clearance_above_stock_mm": 6
        });
        let args: CreateCamJob = from_value(parameters).unwrap();
        let command = Command::CreateCamJob(args);
        assert!(validate(&command).is_ok());
        let wire = to_value(command).unwrap();
        for field in [
            "work_offset",
            "flip_z",
            "fixture_ids",
            "additional_model_ids",
            "stock_object_id",
        ] {
            assert!(wire["params"].get(field).is_none());
        }
    }
}
