pub(crate) mod advanced_design;
pub(crate) mod assembly;
pub(crate) mod assembly_workflows;
pub(crate) mod cam;
pub(crate) mod cam_dressup;
pub(crate) mod cam_machine;
mod cam_motion;
pub(crate) mod cam_review;
pub(crate) mod components;
pub(crate) mod fem;
pub(crate) mod fem_mesh;
pub(crate) mod fem_post;
pub(crate) mod material;
pub(crate) mod mechanical;
pub(crate) mod operations;
pub(crate) mod part;
pub(crate) mod part_design;
pub(crate) mod part_design_specialty;
pub(crate) mod sketcher;
pub(crate) mod spreadsheet;
pub(crate) mod techdraw;
mod validation;

use self::sketcher::{
    AddSketchConstraints, AddSketchGeometry, CreateSketch, SetSketchConstraint, SketchTarget,
};
use std::{fs, path::Path, time::Duration};

use anyhow::{Context, Result, bail, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use tokio::{
    io::{AsyncBufReadExt, AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt, BufReader},
    time::timeout,
};

const PROTOCOL: u8 = 1;
const MAX_REQUEST: usize = 32 * 1024;
const MAX_REPLY: u64 = 256 * 1024;
const MAX_CAPTURE_REPLY: u64 = 1536 * 1024;

#[derive(Serialize)]
#[serde(tag = "command", content = "params", rename_all = "snake_case")]
pub(crate) enum Command {
    RunPython(RunPython),
    CreateCamJob(cam::CreateCamJob),
    ConfigureCamSetup(cam::ConfigureCamSetup),
    SetCamMachine(cam_machine::SetCamMachine),
    SelectCamMachine(cam_machine::SelectCamMachine),
    ListCamMachines(cam_machine::ListCamMachines),
    ExportCamMachine(cam_machine::ExportCamMachine),
    ImportCamMachine(cam_machine::ImportCamMachine),
    ListCamPostprocessors,
    SimulateCamStock(cam::SimulateCamStock),
    StartCamStockSimulation(cam::SimulateCamStock),
    InspectCamStockSimulation(cam::CamJobTarget),
    CancelCamStockSimulation(cam::CamJobTarget),
    InspectCamJob(cam::CamJobTarget),
    AddCamTool(cam::AddCamTool),
    ListCamToolAssets(cam::ListCamToolAssets),
    ExportCamToolBit(cam::ExportCamToolBit),
    SetCamOperation(cam::SetCamOperation),
    CopyCamOperation(cam::CopyCamOperation),
    SetCamDressups(cam_dressup::SetCamDressups),
    ReviewCamJob(cam_review::ReviewCamJob),
    OrderCamOperations(cam::OrderCamOperations),
    GenerateCamPaths(cam::CamJobTarget),
    InspectCamPath(cam::InspectCamPath),
    PostprocessCamJob(cam::PostprocessCamJob),
    CreateFemAnalysis(fem::CreateFemAnalysis),
    CreateMultipartFemAnalysis(fem::CreateMultipartFemAnalysis),
    InspectFemAnalysis(fem::FemAnalysisTarget),
    ConfigureFemMesh(fem::ConfigureFemMesh),
    InspectFemMesh(fem_mesh::InspectFemMesh),
    StartFemMesh(fem_mesh::StartFemMesh),
    ReadFemMeshGroup(fem_mesh::ReadFemMeshGroup),
    ImportFemMesh(fem_mesh::ImportFemMesh),
    ExportFemMesh(fem_mesh::ExportFemMesh),
    SetFemMeshGroup(fem_mesh::SetFemMeshGroup),
    AddFemMeshSet(fem_mesh::AddFemMeshSet),
    SetFemMeshRegion(fem::SetFemMeshRegion),
    SaveFemResult(fem::SaveFemResult),
    InspectSavedFemResult(fem::SavedFemResultTarget),
    ReadSavedFemResult(fem::ReadSavedFemResult),
    RepairFemMaterialRegions(fem::RepairFemMaterialRegions),
    StartFemAnalysis(fem::StartFemAnalysis),
    InspectFemRun(fem::FemRunTarget),
    CancelFemRun(fem::FemRunTarget),
    ListFemResultFrames(fem::ListFemResultFrames),
    ReadFemResults(fem::ReadFemResults),
    ExportFemResults(fem::ExportFemResults),
    ExportFemSolverFiles(fem::ExportFemSolverFiles),
    CreateFemResultPipeline(fem_post::Create),
    InspectFemResultPipeline(fem_post::Target),
    SetFemResultFrame(fem_post::SetFrame),
    QueryFemResultPipeline(fem_post::Query),
    ExportFemResultPipeline(fem_post::Export),
    SampleAssemblyMotion(assembly_workflows::SampleAssemblyMotion),
    CreateAssemblySimulation(assembly_workflows::CreateAssemblySimulation),
    InspectAssemblySimulation(assembly_workflows::InspectAssemblySimulation),
    RunAssemblySimulation(assembly_workflows::RunAssemblySimulation),
    CreateAssemblySnapshot(assembly_workflows::CreateAssemblySnapshot),
    RestoreAssemblySnapshot(assembly_workflows::AssemblyArtifactTarget),
    CreateAssemblyExplodedView(assembly_workflows::CreateAssemblyExplodedView),
    MaterializeAssemblyExplodedView(assembly_workflows::AssemblyArtifactTarget),
    InspectAssemblyBom(assembly_workflows::InspectAssemblyBom),
    ExportAssemblyBom(assembly_workflows::ExportAssemblyBom),
    CreateDrawingPage(techdraw::CreateDrawingPage),
    InspectDrawingPage(techdraw::DrawingPageTarget),
    SetDrawingTitleBlock(techdraw::SetDrawingTitleBlock),
    CreateDrawingView(techdraw::CreateDrawingView),
    InspectDrawingView(techdraw::InspectDrawingView),
    AddDrawingDimension(techdraw::AddDrawingDimension),
    AddDrawingAnnotation(techdraw::AddDrawingAnnotation),
    ExportDrawing(techdraw::ExportDrawing),
    ListMaterials(material::ListMaterials),
    AssignMaterial(material::AssignMaterial),
    InspectMaterial(ObjectTarget),
    CreateSpreadsheet(spreadsheet::CreateSpreadsheet),
    ReadSpreadsheetCells(spreadsheet::ReadSpreadsheetCells),
    SetSpreadsheetCells(spreadsheet::SetSpreadsheetCells),
    ImportSpreadsheetCsv(spreadsheet::ImportSpreadsheetCsv),
    ExportSpreadsheetCsv(spreadsheet::ExportSpreadsheetCsv),
    CopyParameterTable(spreadsheet::CopyParameterTable),
    CreateAssembly(assembly::CreateAssembly),
    InspectAssembly(assembly::InspectAssembly),
    InsertAssemblyComponent(assembly::InsertAssemblyComponent),
    RelinkAssemblyComponent(assembly::RelinkAssemblyComponent),
    SetComponentGrounded(assembly::SetComponentGrounded),
    CreateAssemblyJoint(assembly::CreateAssemblyJoint),
    EditAssemblyJoint(assembly::EditAssemblyJoint),
    InspectAssemblyJoint(assembly::AssemblyJointTarget),
    SolveAssembly(assembly::AssemblyTarget),
    SetAssemblyJointPosition(assembly::SetAssemblyJointPosition),
    Ping,
    Close,
    ListDocuments,
    CreateDocument(CreateDocument),
    GetDocument(GetDocument),
    ActivateDocument(DocumentTarget),
    CloseDocument(DocumentTarget),
    DiscardDocument(DocumentTarget),
    UndoDocument(DocumentTarget),
    RedoDocument(DocumentTarget),
    CreateBox(CreateBox),
    InspectObject(InspectObject),
    ListObjects(ListObjects),
    InspectDocumentDependencies(ListObjects),
    SetProperty(SetProperty),
    GetObjectDependencies(ObjectTarget),
    SetObjectPlacement(SetObjectPlacement),
    SetObjectVisibility(SetObjectVisibility),
    SetSelection(SetSelection),
    ClearSelection(DocumentTarget),
    FitView(DocumentTarget),
    SetViewOrientation(SetViewOrientation),
    MeasureSubelement(MeasureSubelement),
    ListSubelements(ListSubelements),
    ResolveSubelement(ResolveSubelement),
    InspectShape(InspectShape),
    InspectCapabilities,
    CreateDatumPlane(mechanical::CreateDatumPlane),
    CreateDatumAxis(mechanical::CreateDatumAxis),
    AttachSketch(mechanical::AttachSketch),
    CreateShapeBinder(mechanical::CreateShapeBinder),
    CreateHole(mechanical::CreateHole),
    SetProfileExtent(mechanical::SetProfileExtent),
    MirrorFeature(mechanical::MirrorFeature),
    SetNamedParameter(mechanical::SetNamedParameter),
    BindParameter(mechanical::BindParameter),
    MoveSketchPoint(mechanical::MoveSketchPoint),
    CreatePartPrimitive(part::CreatePartPrimitive),
    CreatePartSketch(part::CreatePartSketch),
    CreatePartGroup(part::CreatePartGroup),
    MakeCompound(part::MakeCompound),
    ExtrudeShape(part::ExtrudeShape),
    RevolveShape(part::RevolveShape),
    BooleanShapes(part::BooleanShapes),
    SectionShapes(part::SectionShapes),
    SliceShape(part::SliceShape),
    RefineShape(part::RefineShape),
    ImportStepObjects(part::ImportStepObjects),
    ExportStepObjects(part::ExportStepObjects),
    ImportIges(part::ImportIges),
    ExportIges(part::ExportIges),
    DefeatureShape(part::DefeatureShape),
    FinishShapeEdges(part::FinishShapeEdges),
    OffsetShape(part::OffsetShape),
    LoftPart(part::LoftPart),
    SweepPart(part::SweepPart),
    BooleanFragments(part::BooleanFragments),
    FilterCompound(part::FilterCompound),
    ImportBrep(part::ImportBrep),
    ExportBrep(part::ExportBrep),
    SetSketchElementMode(mechanical::SetSketchElementMode),
    ImportStep(ImportStep),
    ExportStep(ExportStep),
    ExportStl(ExportStl),
    OpenDocument(OpenDocument),
    SaveDocument(SaveDocument),
    SaveDocumentAs(SaveDocumentAs),
    CaptureView(CaptureView),
    MeasureObject(MeasureObject),
    GetSelection(GetSelection),
    CreateBody(CreateBody),
    CreateRectangleSketch(CreateRectangleSketch),
    CreatePad(CreatePad),
    CreateCircleSketch(CreateCircleSketch),
    CreateSketch(CreateSketch),
    InspectSketch(SketchTarget),
    AddSketchGeometry(AddSketchGeometry),
    NameSketchConstraint(sketcher::NameSketchConstraint),
    LoftProfiles(advanced_design::LoftProfiles),
    SweepProfile(advanced_design::SweepProfile),
    ShellThickness(advanced_design::ShellThickness),
    DraftFaces(advanced_design::DraftFaces),
    MultiTransform(advanced_design::MultiTransform),
    AddSketchConstraints(AddSketchConstraints),
    SetSketchConstraint(SetSketchConstraint),
    RemoveSketchGeometry(sketcher::SketchRemoval),
    RemoveSketchConstraints(sketcher::SketchRemoval),
    PocketThroughAll(PocketThroughAll),
    InspectBody(part_design::InspectBody),
    SetBodyTip(part_design::SetBodyTip),
    SetFeatureSuppressed(part_design::SetFeatureSuppressed),
    ReorderBodyFeature(part_design::ReorderBodyFeature),
    CreateBodyDatum(part_design::CreateBodyDatum),
    MoveBodyFeature(part_design::MoveBodyFeature),
    CloneBody(part_design::CloneBody),
    BodyBoolean(part_design::BodyBoolean),
    CreateBodyPrimitive(part_design::CreateBodyPrimitive),
    DefeatureBody(part_design::DefeatureBody),
    SetBodyFeatureOption(part_design::SetBodyFeatureOption),
    CreateBodyPattern(part_design::CreateBodyPattern),
    CreateInvoluteGear(part_design_specialty::CreateInvoluteGear),
    CreateSprocket(part_design_specialty::CreateSprocket),
    CreateSteppedShaft(part_design_specialty::CreateSteppedShaft),
    AnalyzeSteppedShaft(part_design_specialty::AnalyzeSteppedShaft),
    PocketSketch(part_design::PocketSketch),
    LinearPattern(part_design::LinearPattern),
    RevolveSketch(part_design::RotateProfile),
    GrooveSketch(part_design::RotateProfile),
    AdditiveHelix(part_design::HelicalProfile),
    SubtractiveHelix(part_design::HelicalProfile),
    PolarPattern(part_design::PolarPattern),
    ChamferEdges(part_design::ChamferEdges),
    FilletEdges(part_design::FilletEdges),
    RecomputeDocument(DocumentTarget),
    DeleteObject(ObjectTarget),
    AddSketchExternalGeometry(sketcher::ExternalProjection),
    CreateLinkedComponent(components::CreateLinkedComponent),
    InspectLinkedComponent(ObjectTarget),
    MeasureClearance(components::MeasureClearance),
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RunPython {
    #[schemars(
        length(min = 1, max = 16384),
        description = "Python source for FreeCAD's embedded interpreter. Set result to a JSON-compatible value to return it."
    )]
    pub(crate) source: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "FreeCAD document ID to expose as doc. Defaults to the active document, or None if no document is open."
    )]
    pub(crate) document_id: Option<String>,
    #[serde(skip_serializing)]
    #[schemars(
        range(min = 0, max = 30000),
        description = "How long to wait for the result. Use 0 to return an operation ID immediately. Defaults to 15 seconds."
    )]
    pub(crate) wait_ms: Option<u64>,
}

impl RunPython {
    fn validate(&self) -> Result<()> {
        ensure!(
            !self.source.trim().is_empty()
                && !self.source.contains('\0')
                && self.source.len() <= 16 * 1024,
            "Supply nonempty Python source of at most 16 KiB."
        );
        ensure!(
            self.document_id.as_deref().is_none_or(validation::valid_id),
            "Supply a valid FreeCAD document ID."
        );
        ensure!(
            self.wait_ms.is_none_or(|value| value <= 30_000),
            "Wait up to 30,000 milliseconds."
        );
        Ok(())
    }
}
#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateDocument {
    #[schemars(
        description = "Display label for the new FreeCAD document.",
        length(min = 1, max = 128)
    )]
    label: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct GetDocument {
    #[schemars(
        description = "Internal document ID from list_documents. Omit for the active document.",
        length(min = 1)
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    document_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct DocumentTarget {
    #[schemars(
        description = "Internal document ID returned by list_documents or create_document.",
        length(min = 1)
    )]
    document_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateBox {
    #[schemars(
        description = "Internal document ID returned by list_documents or create_document.",
        length(min = 1)
    )]
    document_id: String,
    #[schemars(description = "Box length in millimeters.", transform = positive_dimension)]
    length_mm: f64,
    #[schemars(description = "Box width in millimeters.", transform = positive_dimension)]
    width_mm: f64,
    #[schemars(description = "Box height in millimeters.", transform = positive_dimension)]
    height_mm: f64,
}

fn positive_dimension(schema: &mut schemars::Schema) {
    schema.insert("exclusiveMinimum".to_owned(), 0.into());
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectObject {
    #[schemars(description = "Internal document ID.", length(min = 1))]
    document_id: String,
    #[schemars(
        description = "Internal object ID within that document.",
        length(min = 1)
    )]
    object_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Exact property names to inspect. Omit for a preview of up to 24 scalar properties, or pass an empty array for identity and dimensions only.",
        length(max = 24)
    )]
    property_names: Option<Vec<String>>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ListObjects {
    #[schemars(
        description = "Internal document ID returned by list_documents.",
        length(min = 1)
    )]
    document_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Maximum objects to return. Defaults to 50.",
        range(min = 1, max = 100)
    )]
    limit: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Cursor returned by the preceding list call for this document.",
        length(min = 1)
    )]
    cursor: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetProperty {
    #[schemars(
        description = "Internal document ID returned by list_documents.",
        length(min = 1)
    )]
    document_id: String,
    #[schemars(
        description = "Internal object ID returned by list_objects.",
        length(min = 1)
    )]
    object_id: String,
    #[schemars(
        description = "Exact property name returned by inspect_object.",
        length(min = 1)
    )]
    property_name: String,
    #[schemars(description = "New scalar value. Use millimeters for a length.")]
    value: Scalar,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(untagged)]
pub(crate) enum Scalar {
    Boolean(bool),
    Integer(i64),
    Number(f64),
    String(String),
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct OpenDocument {
    #[schemars(
        description = "Absolute path to an existing .FCStd file on the FreeCAD machine.",
        length(min = 1)
    )]
    path: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SaveDocument {
    #[schemars(
        description = "Internal document ID returned by list_documents.",
        length(min = 1)
    )]
    document_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SaveDocumentAs {
    #[schemars(
        description = "Internal document ID returned by list_documents.",
        length(min = 1)
    )]
    document_id: String,
    #[schemars(
        description = "Absolute path for a new .FCStd file on the FreeCAD machine.",
        length(min = 1)
    )]
    path: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub(crate) enum ViewOrientation {
    Isometric,
    Top,
    Bottom,
    Front,
    Rear,
    Left,
    Right,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetViewOrientation {
    #[schemars(description = "Internal document ID.", length(min = 1))]
    document_id: String,
    #[schemars(description = "Named FreeCAD 3D camera orientation.")]
    orientation: ViewOrientation,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CaptureView {
    #[schemars(
        description = "Internal document ID returned by list_documents.",
        length(min = 1)
    )]
    document_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Image width in pixels. Defaults to 640.",
        range(min = 1, max = 1024)
    )]
    width: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Image height in pixels. Defaults to 480.",
        range(min = 1, max = 1024)
    )]
    height: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MeasureObject {
    #[schemars(description = "Internal document ID.", length(min = 1))]
    document_id: String,
    #[schemars(
        description = "Internal object ID returned by list_objects.",
        length(min = 1)
    )]
    object_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct GetSelection {
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Internal document ID. Omit to use the active FreeCAD document.",
        length(min = 1)
    )]
    document_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateBody {
    #[schemars(
        description = "Internal document ID returned by list_documents.",
        length(min = 1)
    )]
    document_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Optional label for the new body.",
        length(min = 1, max = 128)
    )]
    label: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Allow the Body to contain disconnected solids. Defaults to false.")]
    allow_compound: Option<bool>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateRectangleSketch {
    #[schemars(description = "Internal document ID.", length(min = 1))]
    document_id: String,
    #[schemars(
        description = "Object ID of a Part Design body in this document.",
        length(min = 1)
    )]
    body_id: String,
    #[schemars(description = "Rectangle width along the sketch's X axis, in millimeters.", transform = positive_dimension)]
    width_mm: f64,
    #[schemars(description = "Rectangle height along the sketch's Y axis, in millimeters.", transform = positive_dimension)]
    height_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreatePad {
    #[schemars(description = "Internal document ID.", length(min = 1))]
    document_id: String,
    #[schemars(
        description = "Object ID of the Part Design body containing the sketch.",
        length(min = 1)
    )]
    body_id: String,
    #[schemars(
        description = "Object ID of a closed sketch in the body.",
        length(min = 1)
    )]
    sketch_id: String,
    #[schemars(description = "Pad length along the sketch normal, in millimeters.", transform = positive_dimension)]
    thickness_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateCircleSketch {
    #[schemars(description = "Internal document ID.", length(min = 1))]
    document_id: String,
    #[schemars(
        description = "Object ID of a Part Design body in this document.",
        length(min = 1)
    )]
    body_id: String,
    #[schemars(
        description = "Signed X coordinate of the circle center on the body's XY plane, in millimeters."
    )]
    center_x_mm: f64,
    #[schemars(
        description = "Signed Y coordinate of the circle center on the body's XY plane, in millimeters."
    )]
    center_y_mm: f64,
    #[schemars(description = "Circle diameter in millimeters.", transform = positive_dimension)]
    diameter_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct PocketThroughAll {
    #[schemars(description = "Internal document ID.", length(min = 1))]
    document_id: String,
    #[schemars(
        description = "Object ID of the Part Design body containing the sketch and a base solid.",
        length(min = 1)
    )]
    body_id: String,
    #[schemars(
        description = "Object ID of a closed sketch in the body.",
        length(min = 1)
    )]
    sketch_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Cut along the sketch normal when true and against it when false. Defaults to true for XY sketches underneath a positive Pad."
    )]
    reversed: Option<bool>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ObjectTarget {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetObjectPlacement {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(
        description = "Absolute position in the parent coordinate system in millimeters. Omit to keep the current position."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    translation_mm: Option<Translation>,
    #[schemars(
        description = "Absolute yaw (Z), pitch (Y), and roll (X) in degrees in the parent coordinate system. Omit to keep the current rotation."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    rotation_deg: Option<Rotation>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct Translation {
    pub(crate) x: f64,
    pub(crate) y: f64,
    pub(crate) z: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct Rotation {
    pub(crate) yaw: f64,
    pub(crate) pitch: f64,
    pub(crate) roll: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetObjectVisibility {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    visible: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetSelection {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1, max = 16))]
    targets: Vec<SelectionTarget>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct SelectionTarget {
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(
        description = "Current FreeCAD face, edge, or vertex name such as Face1. Omit to select the whole object.",
        pattern("^(Face|Edge|Vertex)[1-9][0-9]{0,8}$")
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    subelement: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MeasureSubelement {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(
        description = "Current FreeCAD face or edge name, such as Face1 or Edge2.",
        pattern("^(Face|Edge)[1-9][0-9]{0,8}$")
    )]
    subelement: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImportStep {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(
        description = "Absolute path to an existing .step or .stp file.",
        length(min = 1)
    )]
    path: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportStep {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(description = "New absolute .step or .stp path.", length(min = 1))]
    path: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportStl {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(description = "New absolute .stl path.", length(min = 1))]
    path: String,
    #[schemars(description = "Maximum chordal deviation in millimeters.", transform = positive_dimension)]
    linear_deflection_mm: f64,
    #[schemars(description = "Angular deflection in degrees.", transform = positive_dimension, range(max = 180))]
    angular_deflection_deg: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ListSubelements {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    kind: SubelementKind,
    #[serde(skip_serializing_if = "Option::is_none")]
    offset: Option<u32>,
    #[schemars(range(min = 1, max = 50))]
    #[serde(skip_serializing_if = "Option::is_none")]
    limit: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SubelementKind {
    Face,
    Edge,
    Vertex,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ResolveSubelement {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    kind: SubelementKind,
    #[schemars(pattern("^[0-9a-f]{64}$"))]
    signature: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectShape {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    object_id: String,
    #[schemars(transform = positive_dimension)]
    #[serde(skip_serializing_if = "Option::is_none")]
    density_kg_m3: Option<f64>,
}

#[derive(Serialize)]
struct Request {
    protocol: u8,
    #[serde(flatten)]
    command: Command,
}

#[derive(Deserialize, Serialize, JsonSchema)]
pub(crate) struct Session {
    protocol: u8,
    pub(crate) pid: u32,
    pub(crate) version: String,
    #[serde(default)]
    pub(crate) native_diagnostics: bool,
    #[serde(default, skip_serializing)]
    #[schemars(skip)]
    pub(crate) freecad_log: Option<std::path::PathBuf>,
    #[serde(default)]
    modeling: bool,
    #[serde(default)]
    property_editing: bool,
    #[serde(default)]
    document_files: bool,
    #[serde(default)]
    bounded_results: bool,
    #[serde(default)]
    viewport_tools: bool,
    #[serde(default)]
    part_design: bool,
    #[serde(default)]
    through_pocket: bool,
    #[serde(default)]
    document_control: bool,
    #[serde(default)]
    object_view_control: bool,
    #[serde(default)]
    interchange: bool,
    #[serde(default)]
    sketch_editing: bool,
    #[serde(default)]
    sketch_refinement: bool,
    #[serde(default)]
    advanced_part_design: bool,
    #[serde(default)]
    part_design_revision: bool,
    #[serde(default)]
    part_design_feature_options: bool,
    #[serde(default)]
    part_design_specialty: bool,
    #[serde(default)]
    model_refinement: bool,
    #[serde(default)]
    linked_components: bool,
    #[serde(default)]
    view_orientation: bool,
    #[serde(default)]
    document_discard: bool,
    #[serde(default)]
    rotational_features: bool,
    #[serde(default)]
    engineering_inspection: bool,
    #[serde(default)]
    mechanical_design: bool,
    #[serde(default)]
    part_modeling: bool,
    #[serde(default)]
    native_assembly: bool,
    #[serde(default)]
    assembly_workflows: bool,
    #[serde(default)]
    assembly_extended_joints: bool,
    #[serde(default)]
    assembly_saved_simulations: bool,
    #[serde(default)]
    parametric_advanced: bool,
    #[serde(default)]
    spreadsheet_editing: bool,
    #[serde(default)]
    spreadsheet_exchange: bool,
    #[serde(default)]
    material_cards: bool,
    #[serde(default)]
    techdraw_pages: bool,
    #[serde(default)]
    fem_static: bool,
    #[serde(default)]
    fem_reference_repair: bool,
    #[serde(default)]
    fem_mesh_results: bool,
    #[serde(default)]
    fem_mesh_exchange: bool,
    #[serde(default)]
    fem_mesh_generation: bool,
    #[serde(default)]
    cam_milling: bool,
    #[serde(default)]
    python_scripting: bool,
}

#[derive(Deserialize)]
struct Reply {
    #[serde(flatten)]
    session: Session,
    result: Option<Value>,
    error: Option<CommandError>,
}

#[derive(Deserialize)]
struct CommandError {
    code: String,
    message: String,
}

#[derive(Deserialize)]
struct Record {
    address: String,
    generation: String,
}

pub(crate) struct Connection {
    pub(crate) session: Session,
    address: String,
}

impl Connection {
    pub(crate) async fn close(&self) -> Result<Session> {
        Ok(request(&self.address, self.session.pid, Command::Close)
            .await?
            .session)
    }

    pub(crate) async fn model(
        &self,
        command: Command,
        operations: &operations::Operations,
    ) -> Result<Value> {
        match &command {
            Command::RunPython(args) => args.validate()?,
            Command::CreateBodyPrimitive(args) => args.validate()?,
            Command::DefeatureBody(args) => args.validate()?,
            Command::CreateBodyPattern(args) => args.validate()?,
            Command::ReorderBodyFeature(args) => args.validate()?,
            Command::SetBodyFeatureOption(args) => args.validate()?,
            Command::SetProfileExtent(args) => args.validate()?,
            Command::CreateInvoluteGear(args) => args.validate()?,
            Command::CreateSprocket(args) => args.validate()?,
            Command::CreateSteppedShaft(args) => args.validate()?,
            Command::AnalyzeSteppedShaft(args) => args.validate()?,
            Command::SweepPart(args) => args.validate()?,
            _ => {}
        }
        ensure!(
            self.session.modeling,
            "The running Cadela add-on does not support modeling. Install the current add-on and restart FreeCAD."
        );
        if matches!(command, Command::RunPython(_)) {
            ensure!(
                self.session.python_scripting,
                "Install the current Cadela add-on and restart FreeCAD to run Python."
            );
        }
        if matches!(command, Command::ListObjects(_) | Command::SetProperty(_)) {
            ensure!(
                self.session.property_editing,
                "The running Cadela add-on does not support object listing and property editing. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(command, Command::ListObjects(_) | Command::InspectObject(_)) {
            ensure!(
                self.session.bounded_results,
                "The running Cadela add-on does not support bounded object results. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::OpenDocument(_) | Command::SaveDocument(_) | Command::SaveDocumentAs(_)
        ) {
            ensure!(
                self.session.document_files,
                "The running Cadela add-on does not support document file operations. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::GetDocument(_)
                | Command::ActivateDocument(_)
                | Command::CloseDocument(_)
                | Command::UndoDocument(_)
                | Command::RedoDocument(_)
        ) {
            ensure!(
                self.session.document_control,
                "The running Cadela add-on does not support document control. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::CaptureView(_) | Command::MeasureObject(_) | Command::GetSelection(_)
        ) {
            ensure!(
                self.session.viewport_tools,
                "The running Cadela add-on does not support viewport tools. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::CreateBody(_) | Command::CreateRectangleSketch(_) | Command::CreatePad(_)
        ) {
            ensure!(
                self.session.part_design,
                "The running Cadela add-on does not support Part Design tools. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::CreateCircleSketch(_) | Command::PocketThroughAll(_)
        ) {
            ensure!(
                self.session.through_pocket,
                "The running Cadela add-on does not support circle sketches and through-pockets. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::GetObjectDependencies(_)
                | Command::SetObjectPlacement(_)
                | Command::SetObjectVisibility(_)
                | Command::SetSelection(_)
                | Command::ClearSelection(_)
                | Command::FitView(_)
                | Command::MeasureSubelement(_)
        ) {
            ensure!(
                self.session.object_view_control,
                "The running Cadela add-on does not support object and viewport control. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::ImportStep(_) | Command::ExportStep(_) | Command::ExportStl(_)
        ) {
            ensure!(
                self.session.interchange,
                "The running Cadela add-on does not support STEP or STL interchange. Install the current add-on and restart FreeCAD."
            );
        }
        if cam::applies(&command) {
            ensure!(
                self.session.cam_milling,
                "The running FreeCAD add-on does not support milling jobs. Check the CAM workbench and add-on installation."
            );
        }
        if matches!(
            &command,
            Command::InspectFemAnalysis(_) | Command::RepairFemMaterialRegions(_)
        ) {
            ensure!(
                self.session.fem_reference_repair,
                "Install the current Cadela add-on and restart FreeCAD to inspect or repair FEM references."
            );
        }
        if matches!(
            &command,
            Command::ConfigureFemMesh(_)
                | Command::SetFemMeshRegion(_)
                | Command::SaveFemResult(_)
                | Command::InspectSavedFemResult(_)
                | Command::ReadSavedFemResult(_)
        ) {
            ensure!(
                self.session.fem_mesh_results,
                "Install the current Cadela add-on and restart FreeCAD to configure meshes or use saved results."
            );
        }
        if fem::is_fem(&command) {
            ensure!(
                self.session.fem_static,
                "The running FreeCAD add-on does not support static FEM. Check the FEM workbench and add-on installation."
            );
        }
        if matches!(&command, Command::StartFemMesh(_)) {
            ensure!(
                self.session.fem_mesh_generation,
                "Install the current Cadela add-on and restart FreeCAD to generate stand-alone FEM meshes."
            );
        }
        if matches!(
            &command,
            Command::InspectFemMesh(_)
                | Command::ReadFemMeshGroup(_)
                | Command::ImportFemMesh(_)
                | Command::ExportFemMesh(_)
                | Command::SetFemMeshGroup(_)
                | Command::AddFemMeshSet(_)
        ) {
            ensure!(
                self.session.fem_mesh_exchange,
                "Install the current Cadela add-on and restart FreeCAD to exchange native FEM meshes."
            );
        }
        if matches!(
            &command,
            Command::CreateDrawingPage(_)
                | Command::InspectDrawingPage(_)
                | Command::SetDrawingTitleBlock(_)
                | Command::CreateDrawingView(_)
                | Command::InspectDrawingView(_)
                | Command::AddDrawingDimension(_)
                | Command::AddDrawingAnnotation(_)
                | Command::ExportDrawing(_)
        ) {
            ensure!(
                self.session.techdraw_pages,
                "The running Cadela add-on does not support TechDraw pages. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            &command,
            Command::ListMaterials(_) | Command::AssignMaterial(_) | Command::InspectMaterial(_)
        ) {
            ensure!(
                self.session.material_cards,
                "The running Cadela add-on does not support material cards. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            &command,
            Command::ImportSpreadsheetCsv(_)
                | Command::ExportSpreadsheetCsv(_)
                | Command::CopyParameterTable(_)
        ) {
            ensure!(
                self.session.spreadsheet_exchange,
                "The running Cadela add-on does not support spreadsheet exchange. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            &command,
            Command::CreateSpreadsheet(_)
                | Command::ReadSpreadsheetCells(_)
                | Command::SetSpreadsheetCells(_)
        ) || matches!(&command, Command::BindParameter(args) if args.sheet_id.is_some())
        {
            ensure!(
                self.session.spreadsheet_editing,
                "The running Cadela add-on does not support spreadsheet editing. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            &command,
            Command::SampleAssemblyMotion(_)
                | Command::CreateAssemblySnapshot(_)
                | Command::RestoreAssemblySnapshot(_)
                | Command::CreateAssemblyExplodedView(_)
                | Command::MaterializeAssemblyExplodedView(_)
                | Command::InspectAssemblyBom(_)
                | Command::ExportAssemblyBom(_)
        ) || matches!(&command, Command::CreateAssemblyJoint(args) if args.joint.uses_mechanism_settings())
            || matches!(&command, Command::EditAssemblyJoint(args) if args.joint.uses_mechanism_settings())
            || matches!(&command, Command::RelinkAssemblyComponent(args) if !args.repairs.is_empty())
        {
            ensure!(
                self.session.assembly_workflows,
                "The running Cadela add-on does not support advanced assembly workflows. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(&command, Command::CreateAssemblyJoint(args) if args.joint.uses_extended_joint())
            || matches!(&command, Command::EditAssemblyJoint(args) if args.joint.uses_extended_joint())
        {
            ensure!(
                self.session.assembly_extended_joints,
                "Install the current Cadela add-on and restart FreeCAD to use extended Assembly joints."
            );
        }
        if matches!(
            &command,
            Command::CreateAssemblySimulation(_)
                | Command::InspectAssemblySimulation(_)
                | Command::RunAssemblySimulation(_)
        ) {
            ensure!(
                self.session.assembly_saved_simulations,
                "Use the current Cadela add-on and a FreeCAD build that exposes native Assembly simulations."
            );
        }
        if matches!(&command, Command::AddSketchGeometry(args) if args.uses_advanced_geometry())
            || matches!(
                command,
                Command::NameSketchConstraint(_)
                    | Command::LoftProfiles(_)
                    | Command::SweepProfile(_)
                    | Command::ShellThickness(_)
                    | Command::DraftFaces(_)
                    | Command::MultiTransform(_)
            )
        {
            ensure!(
                self.session.parametric_advanced,
                "The running Cadela add-on does not support advanced sketch and Part Design tools. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::CreateSketch(_)
                | Command::InspectSketch(_)
                | Command::AddSketchGeometry(_)
                | Command::AddSketchConstraints(_)
                | Command::SetSketchConstraint(_)
        ) {
            ensure!(
                self.session.sketch_editing,
                "The running Cadela add-on does not support editable sketches. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(&command, Command::CreateSketch(args) if args.support.is_some())
            || matches!(
                command,
                Command::ListSubelements(_)
                    | Command::RemoveSketchGeometry(_)
                    | Command::RemoveSketchConstraints(_)
            )
        {
            ensure!(
                self.session.sketch_refinement,
                "The running Cadela add-on does not support face discovery and sketch refinement. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::CreateInvoluteGear(_)
                | Command::CreateSprocket(_)
                | Command::CreateSteppedShaft(_)
                | Command::AnalyzeSteppedShaft(_)
        ) {
            ensure!(
                self.session.part_design_specialty,
                "Install the current Cadela add-on and restart FreeCAD to use gear, sprocket and shaft tools."
            );
        }
        if matches!(&command, Command::CreateBody(args) if args.allow_compound.is_some())
            || matches!(&command, Command::SetBodyFeatureOption(args) if args.requires_feature_options())
            || matches!(&command, Command::SetProfileExtent(args) if args.requires_feature_options())
        {
            ensure!(
                self.session.part_design_feature_options,
                "Install the current Cadela add-on and restart FreeCAD to use these Part Design options."
            );
        }
        if matches!(&command, Command::SetProfileExtent(args) if args.requires_part_design_revision())
            || matches!(&command, Command::MultiTransform(args) if args.requires_part_design_revision())
            || matches!(
                command,
                Command::SetBodyTip(_)
                    | Command::SetFeatureSuppressed(_)
                    | Command::ReorderBodyFeature(_)
                    | Command::CreateBodyDatum(_)
                    | Command::MoveBodyFeature(_)
                    | Command::CloneBody(_)
                    | Command::BodyBoolean(_)
                    | Command::CreateBodyPrimitive(_)
                    | Command::DefeatureBody(_)
                    | Command::SetBodyFeatureOption(_)
                    | Command::CreateBodyPattern(_)
            )
        {
            ensure!(
                self.session.part_design_revision,
                "Install the current Cadela add-on and restart FreeCAD to use Part Design revision tools."
            );
        }
        if matches!(
            command,
            Command::InspectBody(_)
                | Command::PocketSketch(_)
                | Command::LinearPattern(_)
                | Command::ChamferEdges(_)
                | Command::FilletEdges(_)
                | Command::RecomputeDocument(_)
        ) {
            ensure!(
                self.session.advanced_part_design,
                "The running Cadela add-on does not support the expanded Part Design tools. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::DeleteObject(_) | Command::AddSketchExternalGeometry(_)
        ) {
            ensure!(
                self.session.model_refinement,
                "The running Cadela add-on does not support deletion and external projection. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            command,
            Command::CreateLinkedComponent(_)
                | Command::InspectLinkedComponent(_)
                | Command::MeasureClearance(_)
        ) {
            ensure!(
                self.session.linked_components,
                "The running Cadela add-on does not support linked components. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(&command, Command::SetViewOrientation(_)) {
            ensure!(
                self.session.view_orientation,
                "The running Cadela add-on does not support camera orientation. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(&command, Command::DiscardDocument(_)) {
            ensure!(
                self.session.document_discard,
                "The running Cadela add-on does not support discarding documents. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            &command,
            Command::RevolveSketch(_)
                | Command::GrooveSketch(_)
                | Command::AdditiveHelix(_)
                | Command::SubtractiveHelix(_)
                | Command::PolarPattern(_)
        ) {
            ensure!(
                self.session.rotational_features,
                "The running Cadela add-on does not support revolutions, helices, or polar patterns. Install the current add-on and restart FreeCAD."
            );
        }
        if matches!(
            &command,
            Command::ResolveSubelement(_)
                | Command::InspectShape(_)
                | Command::InspectCapabilities
                | Command::InspectDocumentDependencies(_)
        ) || matches!(&command, Command::CreateSketch(args) if args.support.as_ref().is_some_and(|support| support.signature.is_some()))
        {
            ensure!(
                self.session.engineering_inspection,
                "Install the current Cadela add-on and restart FreeCAD to use engineering inspection and signature checks."
            );
        }
        if matches!(
            &command,
            Command::CreateDatumPlane(_)
                | Command::CreateDatumAxis(_)
                | Command::AttachSketch(_)
                | Command::CreateShapeBinder(_)
                | Command::CreateHole(_)
                | Command::SetProfileExtent(_)
                | Command::MirrorFeature(_)
                | Command::SetNamedParameter(_)
                | Command::BindParameter(_)
                | Command::MoveSketchPoint(_)
                | Command::SetSketchElementMode(_)
        ) {
            ensure!(
                self.session.mechanical_design,
                "Install the current Cadela add-on and restart FreeCAD to use mechanical design tools."
            );
        }
        if matches!(
            &command,
            Command::CreatePartPrimitive(_)
                | Command::CreatePartSketch(_)
                | Command::CreatePartGroup(_)
                | Command::MakeCompound(_)
                | Command::ExtrudeShape(_)
                | Command::RevolveShape(_)
                | Command::BooleanShapes(_)
                | Command::SectionShapes(_)
                | Command::SliceShape(_)
                | Command::RefineShape(_)
                | Command::ImportStepObjects(_)
                | Command::ExportStepObjects(_)
                | Command::ImportIges(_)
                | Command::ExportIges(_)
                | Command::DefeatureShape(_)
                | Command::FinishShapeEdges(_)
                | Command::OffsetShape(_)
                | Command::LoftPart(_)
                | Command::SweepPart(_)
                | Command::BooleanFragments(_)
                | Command::FilterCompound(_)
                | Command::ImportBrep(_)
                | Command::ExportBrep(_)
        ) {
            ensure!(
                self.session.part_modeling,
                "Install the current Cadela add-on and restart FreeCAD to use Part modeling tools."
            );
        }
        if matches!(
            &command,
            Command::CreateAssembly(_)
                | Command::InspectAssembly(_)
                | Command::InsertAssemblyComponent(_)
                | Command::RelinkAssemblyComponent(_)
                | Command::SetComponentGrounded(_)
                | Command::CreateAssemblyJoint(_)
                | Command::EditAssemblyJoint(_)
                | Command::InspectAssemblyJoint(_)
                | Command::SolveAssembly(_)
                | Command::SetAssemblyJointPosition(_)
        ) {
            ensure!(
                self.session.native_assembly,
                "The running Cadela add-on does not expose native Assembly. Use the current add-on and a FreeCAD build with the Assembly workbench."
            );
        }
        let wait = match &command {
            Command::RunPython(args) => Duration::from_millis(args.wait_ms.unwrap_or(15_000)),
            _ => wait_for(&command).min(Duration::from_secs(30)),
        };
        let wire = prepare(command)?;
        let name = wire.name.clone();
        let is_script = name == "run_python";
        let address = self.address.clone();
        let pid = self.session.pid;
        operations
            .observe(name, pid, wait, async move {
                match exchange(&address, pid, wire).await {
                    Ok(Reply {
                        error: Some(error), ..
                    }) => operations::Outcome::Failed(format!("{}: {}", error.code, error.message)),
                    Ok(Reply {
                        result: Some(value),
                        ..
                    }) => {
                        if is_script && value["succeeded"].as_bool() == Some(false) {
                            operations::Outcome::ScriptFailed(value)
                        } else {
                            operations::Outcome::Succeeded(value)
                        }
                    }
                    Ok(_) => operations::Outcome::Unknown(
                        "FreeCAD returned neither a result nor an error".into(),
                    ),
                    Err(error) => operations::Outcome::Unknown(format!("{error:#}")),
                }
            })
            .await
    }
}

pub(crate) async fn connections(runtime: &Path, generation: &str) -> Result<Vec<Connection>> {
    let runtime = runtime.to_owned();
    let generation = generation.to_owned();
    let records = tokio::task::spawn_blocking(move || session_records(&runtime, &generation))
        .await
        .context("Could not scan FreeCAD bridge sessions")??;
    let mut connections = Vec::new();
    for (pid, record) in records {
        if let Ok(reply) = request(&record.address, pid, Command::Ping).await {
            connections.push(Connection {
                session: reply.session,
                address: record.address,
            });
        }
    }
    Ok(connections)
}

fn session_records(runtime: &Path, generation: &str) -> Result<Vec<(u32, Record)>> {
    let entries = match fs::read_dir(runtime) {
        Ok(entries) => entries,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(error) => return Err(error.into()),
    };
    let mut records = Vec::new();
    for entry in entries {
        let entry = entry?;
        let name = entry.file_name();
        let Some(pid) = name
            .to_str()
            .and_then(|name| name.strip_prefix("session-")?.strip_suffix(".json"))
            .and_then(|pid| pid.parse().ok())
        else {
            continue;
        };
        let Ok(raw) = fs::read(entry.path()) else {
            continue;
        };
        let Ok(record) = serde_json::from_slice::<Record>(&raw) else {
            continue;
        };
        if record.generation != generation {
            continue;
        }
        records.push((pid, record));
    }
    Ok(records)
}

fn wait_for(command: &Command) -> Duration {
    let seconds = match command {
        Command::Ping | Command::Close => 2,
        Command::OpenDocument(_) | Command::SaveDocument(_) | Command::SaveDocumentAs(_) => 30,
        Command::SolveAssembly(_)
        | Command::SetAssemblyJointPosition(_)
        | Command::PocketSketch(_)
        | Command::LinearPattern(_)
        | Command::RevolveSketch(_)
        | Command::GrooveSketch(_)
        | Command::AdditiveHelix(_)
        | Command::SubtractiveHelix(_)
        | Command::PolarPattern(_)
        | Command::CreateDatumPlane(_)
        | Command::CreateDatumAxis(_)
        | Command::SetBodyTip(_)
        | Command::SetFeatureSuppressed(_)
        | Command::ReorderBodyFeature(_)
        | Command::CreateBodyDatum(_)
        | Command::MoveBodyFeature(_)
        | Command::CloneBody(_)
        | Command::BodyBoolean(_)
        | Command::CreateBodyPrimitive(_)
        | Command::DefeatureBody(_)
        | Command::SetBodyFeatureOption(_)
        | Command::CreateBodyPattern(_)
        | Command::CreateInvoluteGear(_)
        | Command::CreateSprocket(_)
        | Command::CreateSteppedShaft(_)
        | Command::AnalyzeSteppedShaft(_)
        | Command::AttachSketch(_)
        | Command::CreateShapeBinder(_)
        | Command::CreateHole(_)
        | Command::SetProfileExtent(_)
        | Command::MirrorFeature(_)
        | Command::SetNamedParameter(_)
        | Command::BindParameter(_)
        | Command::SetSpreadsheetCells(_)
        | Command::ImportSpreadsheetCsv(_)
        | Command::ExportSpreadsheetCsv(_)
        | Command::CopyParameterTable(_)
        | Command::SampleAssemblyMotion(_)
        | Command::CreateAssemblySimulation(_)
        | Command::RunAssemblySimulation(_)
        | Command::CreateAssemblySnapshot(_)
        | Command::RestoreAssemblySnapshot(_)
        | Command::CreateAssemblyExplodedView(_)
        | Command::MaterializeAssemblyExplodedView(_)
        | Command::ExportAssemblyBom(_)
        | Command::CreateFemAnalysis(_)
        | Command::CreateMultipartFemAnalysis(_)
        | Command::RepairFemMaterialRegions(_)
        | Command::ConfigureFemMesh(_)
        | Command::ImportFemMesh(_)
        | Command::ExportFemMesh(_)
        | Command::SetFemMeshGroup(_)
        | Command::AddFemMeshSet(_)
        | Command::SetFemMeshRegion(_)
        | Command::SaveFemResult(_)
        | Command::CreateFemResultPipeline(_)
        | Command::SetFemResultFrame(_)
        | Command::ExportFemResultPipeline(_)
        | Command::CreateCamJob(_)
        | Command::ConfigureCamSetup(_)
        | Command::SetCamMachine(_)
        | Command::SelectCamMachine(_)
        | Command::ImportCamMachine(_)
        | Command::ExportCamMachine(_)
        | Command::SimulateCamStock(_)
        | Command::StartCamStockSimulation(_)
        | Command::CancelCamStockSimulation(_)
        | Command::AddCamTool(_)
        | Command::SetCamOperation(_)
        | Command::CopyCamOperation(_)
        | Command::SetCamDressups(_)
        | Command::OrderCamOperations(_)
        | Command::GenerateCamPaths(_)
        | Command::PostprocessCamJob(_)
        | Command::StartFemAnalysis(_)
        | Command::StartFemMesh(_)
        | Command::ExportFemResults(_)
        | Command::ExportFemSolverFiles(_)
        | Command::CreateDrawingPage(_)
        | Command::SetDrawingTitleBlock(_)
        | Command::CreateDrawingView(_)
        | Command::AddDrawingDimension(_)
        | Command::AddDrawingAnnotation(_)
        | Command::AssignMaterial(_)
        | Command::MoveSketchPoint(_)
        | Command::CreatePartPrimitive(_)
        | Command::CreatePartSketch(_)
        | Command::CreatePartGroup(_)
        | Command::MakeCompound(_)
        | Command::ExtrudeShape(_)
        | Command::RevolveShape(_)
        | Command::BooleanShapes(_)
        | Command::SectionShapes(_)
        | Command::SliceShape(_)
        | Command::RefineShape(_)
        | Command::ImportStepObjects(_)
        | Command::ExportStepObjects(_)
        | Command::ImportIges(_)
        | Command::ExportIges(_)
        | Command::DefeatureShape(_)
        | Command::FinishShapeEdges(_)
        | Command::OffsetShape(_)
        | Command::LoftPart(_)
        | Command::SweepPart(_)
        | Command::BooleanFragments(_)
        | Command::FilterCompound(_)
        | Command::ImportBrep(_)
        | Command::ExportBrep(_)
        | Command::SetSketchElementMode(_)
        | Command::ChamferEdges(_)
        | Command::FilletEdges(_)
        | Command::NameSketchConstraint(_)
        | Command::LoftProfiles(_)
        | Command::SweepProfile(_)
        | Command::ShellThickness(_)
        | Command::DraftFaces(_)
        | Command::MultiTransform(_)
        | Command::RecomputeDocument(_) => 60,
        Command::MeasureClearance(_) => 60,
        Command::ImportStep(_) => 120,
        Command::ExportStep(_) | Command::ExportStl(_) | Command::ExportDrawing(_) => 120,
        Command::CaptureView(_) => 15,
        Command::CreateDocument(_)
        | Command::ActivateDocument(_)
        | Command::CloseDocument(_)
        | Command::DiscardDocument(_)
        | Command::UndoDocument(_)
        | Command::RedoDocument(_)
        | Command::CreateBox(_)
        | Command::SetProperty(_)
        | Command::SetObjectPlacement(_)
        | Command::SetObjectVisibility(_)
        | Command::SetSelection(_)
        | Command::ClearSelection(_)
        | Command::FitView(_)
        | Command::SetViewOrientation(_)
        | Command::CreateBody(_)
        | Command::CreateRectangleSketch(_)
        | Command::CreatePad(_)
        | Command::CreateCircleSketch(_)
        | Command::CreateSketch(_)
        | Command::AddSketchGeometry(_)
        | Command::AddSketchConstraints(_)
        | Command::SetSketchConstraint(_)
        | Command::RemoveSketchGeometry(_)
        | Command::RemoveSketchConstraints(_)
        | Command::DeleteObject(_)
        | Command::CreateLinkedComponent(_)
        | Command::AddSketchExternalGeometry(_)
        | Command::PocketThroughAll(_) => 10,
        _ => 10,
    };
    Duration::from_secs(seconds)
}

async fn request(address: &str, pid: u32, command: Command) -> Result<Reply> {
    let wait = wait_for(&command);
    let outcome = timeout(wait, exchange(address, pid, prepare(command)?))
        .await
        .context("FreeCAD bridge did not respond")??;
    if let Some(error) = &outcome.error {
        bail!("{}: {}", error.code, error.message);
    }
    Ok(outcome)
}

struct Wire {
    name: String,
    bytes: Vec<u8>,
    reply_limit: u64,
}

fn prepare(command: Command) -> Result<Wire> {
    let reply_limit = if matches!(command, Command::CaptureView(_)) {
        MAX_CAPTURE_REPLY
    } else {
        MAX_REPLY
    };
    let envelope = serde_json::to_value(Request {
        protocol: PROTOCOL,
        command,
    })?;
    let name = envelope["command"]
        .as_str()
        .context("missing bridge command name")?
        .into();
    let mut bytes = serde_json::to_vec(&envelope)?;
    bytes.push(b'\n');
    ensure!(
        bytes.len() < MAX_REQUEST,
        "FreeCAD request exceeds the bridge size limit"
    );
    Ok(Wire {
        name,
        bytes,
        reply_limit,
    })
}

async fn exchange(address: &str, pid: u32, wire: Wire) -> Result<Reply> {
    let mut stream = connect(address)
        .await
        .context("Could not connect to the FreeCAD bridge")?;
    stream.write_all(&wire.bytes).await?;
    let mut line = Vec::new();
    BufReader::new(stream.take(wire.reply_limit))
        .read_until(b'\n', &mut line)
        .await?;
    ensure!(line.ends_with(b"\n"), "Incomplete FreeCAD bridge reply");
    let reply: Reply = serde_json::from_slice(&line)?;
    ensure!(
        reply.session.protocol == PROTOCOL && reply.session.pid == pid,
        "Unexpected FreeCAD bridge identity or protocol version"
    );
    Ok(reply)
}

#[cfg(windows)]
async fn connect(address: &str) -> Result<impl AsyncRead + AsyncWrite + Unpin> {
    let id = address
        .strip_prefix(r"\\.\pipe\cadela-")
        .context("Invalid Cadela named pipe")?;
    ensure!(
        id.len() == 32 && id.bytes().all(|byte| byte.is_ascii_hexdigit()),
        "Invalid Cadela named pipe"
    );
    Ok(tokio::net::windows::named_pipe::ClientOptions::new().open(address)?)
}

#[cfg(unix)]
async fn connect(address: &str) -> Result<impl AsyncRead + AsyncWrite + Unpin> {
    let path = Path::new(address);
    ensure!(
        path.file_name().is_some_and(|name| name == "bridge")
            && path
                .parent()
                .and_then(Path::file_name)
                .is_some_and(|name| name.to_string_lossy().starts_with("cadela-"))
            && path.parent().and_then(Path::parent) == Some(Path::new("/tmp")),
        "Invalid Cadela Unix socket"
    );
    Ok(tokio::net::UnixStream::connect(path).await?)
}
