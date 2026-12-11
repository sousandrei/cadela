use std::path::PathBuf;

use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use crate::rpc::{Rotation, Scalar, Session, Translation};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum AddonState {
    Missing,
    Disabled,
    Installed,
    UpdateAvailable,
    Unmanaged,
    Unknown,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct AddonChange {
    addon: AddonState,
    path: PathBuf,
    changed: bool,
    restart_required: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Status {
    executable: Option<PathBuf>,
    profile: Option<PathBuf>,
    addon_path: Option<PathBuf>,
    addon: AddonState,
    running: bool,
    sessions: Vec<Session>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Capabilities {
    freecad_build: Vec<String>,
    available_modules: Vec<String>,
    dependency_executables: std::collections::BTreeMap<String, Option<PathBuf>>,
    #[serde(default)]
    static_fem: bool,
    #[serde(default)]
    cam_milling: bool,
    #[serde(default)]
    cam_setups: bool,
    #[serde(default)]
    cam_3d_finishing: Vec<String>,
    #[serde(default)]
    cam_rotary_routes: Vec<String>,
    #[serde(default)]
    cam_operations: std::collections::BTreeMap<String, CamOperation>,
    #[serde(default)]
    cam_simulation: CamSimulation,
    #[serde(default)]
    fem_interfaces: bool,
    #[serde(default)]
    fem_result_pipelines: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct CamOperation {
    available: bool,
    requires: Vec<String>,
    experimental: bool,
}

#[derive(Default, Deserialize, Serialize, JsonSchema)]
struct CamSimulation {
    stock_modes: Vec<String>,
    fixture_review_modes: Vec<String>,
    installed_native_viewers: Vec<String>,
    background_cancellation: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct OpenSession {
    launched: bool,
    session: Session,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ConnectedSession {
    connected: bool,
    session: Session,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum CloseState {
    Closed,
    CloseRequested,
    NotRunning,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct CloseSession {
    state: CloseState,
    #[serde(skip_serializing_if = "Option::is_none")]
    pid: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Document {
    document_id: String,
    label: String,
    path: Option<PathBuf>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct DocumentList {
    documents: Vec<Document>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct DocumentState {
    #[serde(flatten)]
    document: Document,
    active: bool,
    #[schemars(
        description = "True if FreeCAD marks the document as modified. Null when there is no GUI document."
    )]
    modified: Option<bool>,
    undo_count: u32,
    redo_count: u32,
    needs_recompute: Option<bool>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum DocumentCloseState {
    CloseRequested,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct RecomputeFailure {
    #[serde(flatten)]
    object: ObjectIdentity,
    status: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct RecomputeReport {
    document_id: String,
    recomputed_count: u32,
    needs_recompute: bool,
    failure_count: u32,
    failures: Vec<RecomputeFailure>,
    error: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct DocumentClose {
    document_id: String,
    state: DocumentCloseState,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum DiscardedDocumentState {
    Closed,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct DiscardedDocument {
    document_id: String,
    state: DiscardedDocumentState,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ObjectIdentity {
    document_id: String,
    object_id: String,
    #[schemars(length(max = 256))]
    label: String,
    #[serde(default)]
    label_truncated: bool,
    type_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct StepImport {
    #[serde(flatten)]
    object: ObjectIdentity,
    path: PathBuf,
    solid_count: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ImportedParts {
    document_id: String,
    path: PathBuf,
    objects: Vec<ObjectIdentity>,
    object_count: u32,
    truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct PartExport {
    document_id: String,
    path: PathBuf,
    size_bytes: u64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ExportedFile {
    document_id: String,
    object_id: String,
    path: PathBuf,
    size_bytes: u64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct StlExport {
    #[serde(flatten)]
    file: ExportedFile,
    triangle_count: u64,
    closed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Dimensions {
    length: f64,
    width: f64,
    height: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Object {
    #[serde(flatten)]
    identity: ObjectIdentity,
    dimensions_mm: Option<Dimensions>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Inspection {
    #[serde(flatten)]
    object: Object,
    #[schemars(length(max = 24))]
    properties: Vec<Property>,
    #[schemars(description = "True if the default preview left out additional scalar properties.")]
    properties_truncated: bool,
    placement: Option<Placement>,
    visible: Option<bool>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Placement {
    translation_mm: Translation,
    rotation_deg: Rotation,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct LinkedComponent {
    #[serde(flatten)]
    object: ObjectIdentity,
    source: Option<ObjectIdentity>,
    placement: Placement,
    inherits_source_placement: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct AssemblyComponent {
    #[serde(flatten)]
    identity: ObjectIdentity,
    source: Option<ObjectIdentity>,
    placement: Placement,
    grounded: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct JointEndpoint {
    component_id: Option<String>,
    subelement: Option<String>,
    frame: Placement,
    offset: Placement,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct AssemblyJoint {
    #[serde(flatten)]
    identity: ObjectIdentity,
    assembly_id: String,
    kind: String,
    first: JointEndpoint,
    second: JointEndpoint,
    suppressed: bool,
    valid: bool,
    limits: Option<AssemblyJointLimits>,
    coupling: Option<AssemblyCoupling>,
    #[serde(skip_serializing_if = "Option::is_none")]
    distance_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    angle_deg: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct AssemblyJointLimits {
    minimum_mm: Option<f64>,
    maximum_mm: Option<f64>,
    minimum_deg: Option<f64>,
    maximum_deg: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum AssemblyCoupling {
    Screw {
        lead_mm_per_turn: f64,
    },
    Gears {
        first_radius_mm: f64,
        second_radius_mm: f64,
        same_direction: bool,
    },
    RackPinion {
        pitch_radius_mm: f64,
    },
    Belt {
        first_radius_mm: f64,
        second_radius_mm: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct AssemblyInfo {
    #[serde(flatten)]
    identity: ObjectIdentity,
    components: Vec<AssemblyComponent>,
    joints: Vec<ObjectIdentity>,
    #[serde(default)]
    simulations: Vec<ObjectIdentity>,
    component_count: u32,
    joint_count: u32,
    #[serde(default)]
    simulation_count: u32,
    next_offset: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum AssemblySolveStatus {
    Solved,
    Underconstrained,
    SolverError,
    RedundantConstraints,
    ConflictingConstraints,
    Overconstrained,
    MalformedConstraints,
    NoGroundedComponent,
    UnsatisfiedJoints,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum FreedomSource {
    GroundedJointTree,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct AssemblySolve {
    document_id: String,
    assembly_id: String,
    solver_code: i32,
    status: AssemblySolveStatus,
    applied: bool,
    degrees_of_freedom: Option<u32>,
    freedom_source: Option<FreedomSource>,
    unconnected_component_ids: Vec<String>,
    invalid_joint_ids: Vec<String>,
    unsatisfied_joint_ids: Vec<String>,
    diagnostics_truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct AssemblyMotion {
    joint: AssemblyJoint,
    position_mm: f64,
    angle_deg: f64,
    solve: AssemblySolve,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct PlacementChange {
    document_id: String,
    object_id: String,
    placement: Placement,
    changed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct VisibilityChange {
    document_id: String,
    object_id: String,
    visible: bool,
    changed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ObjectDependencies {
    document_id: String,
    object_id: String,
    #[schemars(length(max = 50))]
    dependencies: Vec<ObjectIdentity>,
    dependencies_truncated: bool,
    #[schemars(length(max = 50))]
    dependents: Vec<ObjectIdentity>,
    dependents_truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DependencyTarget {
    document_id: String,
    object_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct DependencyNode {
    object_id: String,
    dependencies: Vec<DependencyTarget>,
    has_more_dependencies: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct DocumentDependencies {
    document_id: String,
    nodes: Vec<DependencyNode>,
    next_cursor: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct FittedView {
    document_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct OrientedView {
    document_id: String,
    orientation: crate::rpc::ViewOrientation,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct SubelementMeasurement {
    document_id: String,
    object_id: String,
    subelement: String,
    #[serde(flatten)]
    measurement: SubelementValue,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum SubelementValue {
    Face { area_mm2: f64 },
    Edge { length_mm: f64 },
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ObjectPage {
    #[schemars(length(max = 100))]
    objects: Vec<ObjectIdentity>,
    #[schemars(
        description = "Pass this cursor to list_objects for the next page, or null at the end."
    )]
    next_cursor: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Property {
    name: String,
    type_id: String,
    value: Option<Scalar>,
    unit: Option<String>,
    editable: bool,
    #[serde(default)]
    value_truncated: bool,
    expression: Option<String>,
    #[serde(default)]
    enum_values: Vec<String>,
    #[serde(default)]
    metadata_truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct PropertyChange {
    document_id: String,
    object_id: String,
    property: Property,
    changed: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct CaptureMetadata {
    document_id: String,
    width: u32,
    height: u32,
}

#[derive(Deserialize)]
pub(super) struct CapturedView {
    #[serde(flatten)]
    pub(super) metadata: CaptureMetadata,
    pub(super) image_base64: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Point {
    x: f64,
    y: f64,
    z: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ClearanceStatus {
    Separated,
    Touching,
    Overlapping,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct ClosestPoints {
    first: Point,
    second: Point,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Clearance {
    document_id: String,
    first_object_id: String,
    second_object_id: String,
    status: ClearanceStatus,
    clearance_mm: f64,
    overlap_volume_mm3: f64,
    closest_points_mm: Option<ClosestPoints>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct Bounds {
    minimum: Point,
    maximum: Point,
    size: Point,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Measurement {
    document_id: String,
    object_id: String,
    bounds_mm: Bounds,
    #[schemars(
        description = "Solid volume in cubic millimeters, or null when the shape contains no solids."
    )]
    volume_mm3: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case")]
enum SubelementDescription {
    Vertex {
        name: String,
        center_mm: Point,
        signature: String,
    },
    Face {
        name: String,
        center_mm: Point,
        area_mm2: f64,
        planar: bool,
        normal: Option<Point>,
        axis: Option<Point>,
        signature: Option<String>,
    },
    Edge {
        name: String,
        center_mm: Point,
        length_mm: f64,
        axis: Option<Point>,
        signature: Option<String>,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct SubelementPage {
    document_id: String,
    object_id: String,
    total: u32,
    next_offset: Option<u32>,
    subelements: Vec<SubelementDescription>,
    coordinate_frame: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum ResolutionStatus {
    Resolved,
    Missing,
    Ambiguous,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ResolvedSubelement {
    document_id: String,
    object_id: String,
    status: ResolutionStatus,
    candidates: Vec<String>,
    truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct ShapeInspection {
    document_id: String,
    object_id: String,
    shape_type: String,
    valid: bool,
    closed: bool,
    solids: u32,
    shells: u32,
    wires: u32,
    faces: u32,
    center_of_mass_mm: Option<Point>,
    density_kg_m3: Option<f64>,
    mass_kg: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SelectionItem {
    document_id: String,
    object_id: String,
    #[schemars(
        description = "Selected FreeCAD subelements. An empty list means the whole object was selected.",
        length(max = 50)
    )]
    subelements: Vec<String>,
    subelements_truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Selection {
    #[schemars(length(max = 50))]
    selection: Vec<SelectionItem>,
    truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct RectangleSketch {
    #[serde(flatten)]
    identity: ObjectIdentity,
    body_id: String,
    width_mm: f64,
    height_mm: f64,
    fully_constrained: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Pad {
    #[serde(flatten)]
    identity: ObjectIdentity,
    body_id: String,
    sketch_id: String,
    thickness_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct CircleSketch {
    #[serde(flatten)]
    identity: ObjectIdentity,
    body_id: String,
    center_x_mm: f64,
    center_y_mm: f64,
    diameter_mm: f64,
    fully_constrained: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(super) struct Pocket {
    #[serde(flatten)]
    identity: ObjectIdentity,
    body_id: String,
    sketch_id: String,
    reversed: bool,
}
