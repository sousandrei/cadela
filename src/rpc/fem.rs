mod structural;
mod studies;

use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use self::structural::{
    MechanicalCondition, StructuralGeometry, SurfaceModel, validate_mechanical_conditions,
    validate_structural_geometry,
};
use self::studies::{Coupling, Study};

use super::{
    Command,
    validation::{absolute_file, valid_id},
};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ElasticMaterial {
    #[schemars(length(min = 1, max = 80))]
    name: String,
    #[schemars(extend("exclusiveMinimum" = 0))]
    density_kg_m3: f64,
    #[schemars(extend("exclusiveMinimum" = 0))]
    youngs_modulus_mpa: f64,
    #[schemars(extend("exclusiveMinimum" = -1, "exclusiveMaximum" = 0.5))]
    poisson_ratio: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Boundary {
    Fixed {
        #[serde(alias = "face")]
        element: String,
    },
    Displacement {
        #[serde(alias = "face")]
        element: String,
        #[schemars(description = "Prescribed X displacement in mm. Omit to leave this axis free.")]
        x_mm: Option<f64>,
        #[schemars(description = "Prescribed Y displacement in mm. Omit to leave this axis free.")]
        y_mm: Option<f64>,
        #[schemars(description = "Prescribed Z displacement in mm. Omit to leave this axis free.")]
        z_mm: Option<f64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(description = "Prescribed X rotation in degrees for beams and shells.")]
        x_deg: Option<f64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(description = "Prescribed Y rotation in degrees for beams and shells.")]
        y_deg: Option<f64>,
        #[serde(skip_serializing_if = "Option::is_none")]
        #[schemars(description = "Prescribed Z rotation in degrees for beams and shells.")]
        z_deg: Option<f64>,
    },
    Force {
        #[serde(alias = "face")]
        element: String,
        #[schemars(
            extend("exclusiveMinimum" = 0),
            description = "Total force in newtons. Distributed over selected edge or face nodes."
        )]
        force_n: f64,
        #[schemars(
            description = "An oriented straight edge or planar face supplying the force direction."
        )]
        direction_element: String,
        #[schemars(
            description = "Optional object in the same document that supplies the direction reference."
        )]
        #[serde(skip_serializing_if = "Option::is_none")]
        direction_object_id: Option<String>,
        #[serde(default)]
        reversed: bool,
    },
    Pressure {
        #[serde(alias = "face")]
        element: String,
        #[schemars(extend("exclusiveMinimum" = 0))]
        pressure_mpa: f64,
        #[serde(default)]
        reversed: bool,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateFemAnalysis {
    document_id: String,
    #[schemars(
        description = "Object ID of a solid, beam or truss centerline, or shell or 2D face."
    )]
    object_id: String,
    #[serde(default)]
    solver: Backend,
    #[serde(skip_serializing_if = "Option::is_none")]
    study: Option<Study>,
    #[schemars(description = "Element section or surface model. Omit for a solid analysis.")]
    #[serde(skip_serializing_if = "Option::is_none")]
    geometry: Option<StructuralGeometry>,
    material: ElasticMaterial,
    #[schemars(extend("exclusiveMinimum" = 0))]
    max_element_size_mm: f64,
    #[schemars(length(max = 32))]
    boundaries: Vec<Boundary>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[schemars(length(max = 32))]
    mechanical_conditions: Vec<MechanicalCondition>,
}

#[derive(Default, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Backend {
    #[default]
    Calculix,
    CalculixNative,
    Elmer,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum RegionMaterial {
    Values { properties: ElasticMaterial },
    Card { material_uuid: String },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct SolidRegion {
    object_id: String,
    material: RegionMaterial,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ScopedBoundary {
    object_id: String,
    boundary: Boundary,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ComponentFace {
    object_id: String,
    face: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Interface {
    Tie {
        dependent: ComponentFace,
        independent: ComponentFace,
        #[schemars(extend("exclusiveMinimum" = 0))]
        tolerance_mm: f64,
    },
    Contact {
        dependent: ComponentFace,
        independent: ComponentFace,
        #[schemars(extend("exclusiveMinimum" = 0))]
        normal_stiffness_mpa_per_mm: f64,
        #[serde(default)]
        #[schemars(
            range(min = 0),
            description = "Initial surface adjustment tolerance in mm."
        )]
        adjust_mm: f64,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        friction_coefficient: Option<f64>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        tangential_stiffness_mpa_per_mm: Option<f64>,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct MeshRegion {
    target: ComponentFace,
    #[schemars(extend("exclusiveMinimum" = 0))]
    element_size_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateMultipartFemAnalysis {
    document_id: String,
    #[schemars(
        length(min = 2, max = 12),
        description = "Distinct solid objects or placed component links in the document."
    )]
    regions: Vec<SolidRegion>,
    #[schemars(extend("exclusiveMinimum" = 0))]
    max_element_size_mm: f64,
    #[schemars(length(min = 2, max = 32))]
    boundaries: Vec<ScopedBoundary>,
    #[schemars(length(min = 1, max = 32))]
    interfaces: Vec<Interface>,
    #[serde(default)]
    #[schemars(length(max = 32))]
    mesh_regions: Vec<MeshRegion>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct StartFemAnalysis {
    document_id: String,
    analysis_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        extend("exclusiveMinimum" = 0),
        description = "Optional finer or coarser maximum element size for this run, in mm."
    )]
    max_element_size_mm: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct FemAnalysisTarget {
    document_id: String,
    analysis_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct MaterialRegionAssignment {
    material_id: String,
    object_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RepairFemMaterialRegions {
    document_id: String,
    analysis_id: String,
    #[schemars(
        length(min = 2, max = 12),
        description = "Assign each existing material to a distinct linked solid in the analysis."
    )]
    assignments: Vec<MaterialRegionAssignment>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ConfigureFemMesh {
    document_id: String,
    analysis_id: String,
    #[schemars(extend("exclusiveMinimum" = 0))]
    max_element_size_mm: f64,
    #[serde(default)]
    #[schemars(
        range(min = 0),
        description = "Zero leaves the global lower bound automatic."
    )]
    min_element_size_mm: f64,
    #[serde(default = "second_order")]
    #[schemars(range(min = 1, max = 2))]
    element_order: u8,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        range(min = 1, max = 32),
        description = "Uniform divisions per edge for transfinite hexahedra. Set element_order to 1 when using this. Omit for tetrahedra."
    )]
    hex_divisions: Option<u32>,
}

fn second_order() -> u8 {
    2
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetFemMeshRegion {
    document_id: String,
    analysis_id: String,
    #[schemars(
        pattern("^(Face|Edge)[1-9][0-9]{0,8}$"),
        description = "Face or edge on the analysis source geometry."
    )]
    element: String,
    #[schemars(extend("exclusiveMinimum" = 0))]
    element_size_mm: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    region_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SavedFemResultTarget {
    document_id: String,
    result_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadSavedFemResult {
    document_id: String,
    result_id: String,
    #[serde(default)]
    offset: u32,
    #[serde(default = "default_limit")]
    #[schemars(range(min = 1, max = 100))]
    limit: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct FemRunTarget {
    pub(crate) document_id: String,
    #[schemars(pattern("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"))]
    pub(crate) run_id: String,
}

fn default_limit() -> u32 {
    25
}

fn validate_frame(frame: Option<u32>) -> Result<()> {
    ensure!(
        frame.is_none_or(|index| index < i32::MAX as u32),
        "use a valid result frame index"
    );
    Ok(())
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SaveFemResult {
    #[serde(flatten)]
    target: FemRunTarget,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Frame index from list_fem_result_frames. Defaults to the final frame."
    )]
    frame: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ListFemResultFrames {
    #[serde(flatten)]
    target: FemRunTarget,
    #[serde(default)]
    offset: u32,
    #[serde(default = "default_limit")]
    #[schemars(range(min = 1, max = 100))]
    limit: u32,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadFemResults {
    document_id: String,
    #[schemars(pattern("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"))]
    run_id: String,
    #[serde(default)]
    offset: u32,
    #[serde(default = "default_limit")]
    #[schemars(range(min = 1, max = 100))]
    limit: u32,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Frame index from list_fem_result_frames. Defaults to the final frame."
    )]
    frame: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportFemResults {
    document_id: String,
    #[schemars(pattern("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"))]
    run_id: String,
    #[schemars(
        description = "Absolute path for a new CSV file with the selected frame's nodal fields."
    )]
    path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Frame index from list_fem_result_frames. Defaults to the final frame."
    )]
    frame: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SolverArtifact {
    Input,
    Result,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportFemSolverFiles {
    #[serde(flatten)]
    target: FemRunTarget,
    kind: SolverArtifact,
    #[schemars(description = "Absolute path for a new ZIP archive.")]
    path: String,
}

fn element(s: &str, prefix: &str) -> bool {
    s.strip_prefix(prefix).is_some_and(|number| {
        !number.starts_with('0')
            && number.parse::<u32>().is_ok_and(|id| id > 0)
            && number.bytes().all(|c| c.is_ascii_digit())
    })
}

pub(crate) fn is_fem(command: &Command) -> bool {
    matches!(
        command,
        Command::CreateFemAnalysis(_)
            | Command::CreateMultipartFemAnalysis(_)
            | Command::StartFemAnalysis(_)
            | Command::InspectFemAnalysis(_)
            | Command::RepairFemMaterialRegions(_)
            | Command::ConfigureFemMesh(_)
            | Command::SetFemMeshRegion(_)
            | Command::SaveFemResult(_)
            | Command::InspectSavedFemResult(_)
            | Command::ReadSavedFemResult(_)
            | Command::InspectFemRun(_)
            | Command::CancelFemRun(_)
            | Command::ListFemResultFrames(_)
            | Command::ReadFemResults(_)
            | Command::ExportFemResults(_)
            | Command::ExportFemSolverFiles(_)
            | Command::CreateFemResultPipeline(_)
            | Command::InspectFemResultPipeline(_)
            | Command::SetFemResultFrame(_)
            | Command::QueryFemResultPipeline(_)
            | Command::ExportFemResultPipeline(_)
    )
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let document_id = match command {
        Command::CreateFemAnalysis(args) => {
            ensure!(valid_id(&args.object_id), "use a valid analysis source ID");
            if matches!(args.solver, Backend::Elmer) {
                ensure!(
                    args.geometry.is_none()
                        && args.study.is_none()
                        && args.mechanical_conditions.iter().all(|condition| matches!(
                            condition,
                            MechanicalCondition::Spring { .. }
                        )),
                    "use a single solid and supported face conditions for Elmer elasticity"
                );
                ensure!(
                    args.boundaries.iter().all(|boundary| {
                        let target = match boundary {
                            Boundary::Fixed { element }
                            | Boundary::Displacement { element, .. }
                            | Boundary::Force { element, .. }
                            | Boundary::Pressure { element, .. } => element,
                        };
                        element(target, "Face")
                    }),
                    "use numbered face boundaries for Elmer elasticity"
                );
            }
            validate_material(&args.material)?;
            ensure!(
                positive(args.max_element_size_mm),
                "use a positive mesh element size"
            );
            if let Some(geometry) = &args.geometry {
                validate_structural_geometry(geometry)?;
            }
            let has_load = validate_mechanical_conditions(
                &args.mechanical_conditions,
                args.geometry.as_ref(),
                matches!(args.solver, Backend::Elmer),
            )?;
            if let Some(study) = &args.study {
                study.validate()?;
            }
            let modal = matches!(args.study, Some(Study::Modal { .. }));
            if modal {
                ensure!(
                    args.mechanical_conditions.is_empty(),
                    "use only zero restraints for an unloaded modal study"
                );
            }
            let thermal = matches!(args.study, Some(Study::Thermal { .. }));
            let pure_heat = matches!(
                args.study,
                Some(Study::Thermal {
                    coupling: Coupling::HeatTransfer,
                    ..
                })
            );
            if thermal {
                ensure!(
                    args.geometry.is_none(),
                    "choose a solid for thermal studies"
                );
            }
            if pure_heat {
                ensure!(
                    args.boundaries.is_empty() && args.mechanical_conditions.is_empty(),
                    "use only thermal conditions for pure heat transfer"
                );
            } else {
                validate_boundaries(
                    args.boundaries.iter().map(|boundary| ("", boundary)),
                    args.geometry.as_ref(),
                    false,
                    has_load || thermal,
                    modal,
                )?;
            }
            &args.document_id
        }
        Command::CreateMultipartFemAnalysis(args) => {
            validate_multipart(args)?;
            &args.document_id
        }
        Command::StartFemAnalysis(args) => {
            ensure!(valid_id(&args.analysis_id), "use a valid analysis ID");
            ensure!(
                args.max_element_size_mm.is_none_or(positive),
                "use a positive mesh element size"
            );
            &args.document_id
        }
        Command::InspectFemAnalysis(args) => {
            ensure!(valid_id(&args.analysis_id), "use a valid analysis ID");
            &args.document_id
        }
        Command::ConfigureFemMesh(args) => {
            ensure!(valid_id(&args.analysis_id), "use a valid analysis ID");
            ensure!(
                positive(args.max_element_size_mm)
                    && (0.0..=args.max_element_size_mm).contains(&args.min_element_size_mm)
                    && matches!(args.element_order, 1 | 2),
                "use mesh order 1 or 2 and a nonnegative minimum size no greater than the positive maximum"
            );
            ensure!(
                args.hex_divisions
                    .is_none_or(|count| (1..=32).contains(&count) && args.element_order == 1),
                "use 1 to 32 divisions for first-order transfinite hexahedra"
            );
            &args.document_id
        }
        Command::SetFemMeshRegion(args) => {
            ensure!(
                valid_id(&args.analysis_id)
                    && args.region_id.as_deref().is_none_or(valid_id)
                    && args.element.len() <= 13
                    && (element(&args.element, "Face") || element(&args.element, "Edge"))
                    && positive(args.element_size_mm),
                "use valid analysis and region IDs, a numbered face or edge, and a positive mesh size"
            );
            &args.document_id
        }
        Command::InspectSavedFemResult(args) => {
            ensure!(valid_id(&args.result_id), "use a valid saved FEM result ID");
            &args.document_id
        }
        Command::ReadSavedFemResult(args) => {
            ensure!(
                valid_id(&args.result_id)
                    && (1..=100).contains(&args.limit)
                    && args.offset < i32::MAX as u32,
                "use a valid saved FEM result ID and page"
            );
            &args.document_id
        }
        Command::RepairFemMaterialRegions(args) => {
            ensure!(valid_id(&args.analysis_id), "use a valid analysis ID");
            let mut materials = HashSet::new();
            let mut regions = HashSet::new();
            ensure!(
                (2..=12).contains(&args.assignments.len())
                    && args.assignments.iter().all(|item| {
                        valid_id(&item.material_id)
                            && valid_id(&item.object_id)
                            && materials.insert(&item.material_id)
                            && regions.insert(&item.object_id)
                    }),
                "use 2 to 12 assignments with distinct material and solid IDs"
            );
            &args.document_id
        }
        Command::InspectFemRun(args) | Command::CancelFemRun(args) => {
            validate_run_id(&args.run_id)?;
            &args.document_id
        }
        Command::SaveFemResult(args) => {
            validate_run_id(&args.target.run_id)?;
            validate_frame(args.frame)?;
            &args.target.document_id
        }
        Command::ListFemResultFrames(args) => {
            validate_run_id(&args.target.run_id)?;
            ensure!(
                (1..=100).contains(&args.limit) && args.offset < i32::MAX as u32,
                "use a valid offset and a limit of 1 to 100"
            );
            &args.target.document_id
        }
        Command::ReadFemResults(args) => {
            validate_run_id(&args.run_id)?;
            validate_frame(args.frame)?;
            ensure!(
                (1..=100).contains(&args.limit) && args.offset < i32::MAX as u32,
                "use a valid offset and a limit of 1 to 100"
            );
            &args.document_id
        }
        Command::ExportFemResults(args) => {
            validate_run_id(&args.run_id)?;
            validate_frame(args.frame)?;
            ensure!(
                absolute_file(&args.path, &["csv"]),
                "use an absolute CSV path"
            );
            &args.document_id
        }
        Command::ExportFemSolverFiles(args) => {
            validate_run_id(&args.target.run_id)?;
            ensure!(
                absolute_file(&args.path, &["zip"]),
                "use an absolute ZIP path"
            );
            &args.target.document_id
        }
        _ => return Ok(()),
    };
    ensure!(valid_id(document_id), "use a valid document ID");
    Ok(())
}

fn positive(value: f64) -> bool {
    value.is_finite() && value > 0.0
}

pub(super) fn validate_run_id(value: &str) -> Result<()> {
    ensure!(
        Uuid::parse_str(value)
            .is_ok_and(|id| id.hyphenated().to_string().eq_ignore_ascii_case(value)),
        "use a hyphenated FEM run UUID"
    );
    Ok(())
}

fn validate_material(material: &ElasticMaterial) -> Result<()> {
    ensure!(
        valid_id(&material.name)
            && material.name.len() <= 80
            && material
                .name
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b' ' | b'-' | b'_' | b'.'))
            && positive(material.density_kg_m3)
            && positive(material.youngs_modulus_mpa)
            && material.poisson_ratio > -1.0
            && material.poisson_ratio < 0.5,
        "use valid elastic properties and a solver-safe material name"
    );
    Ok(())
}

fn validate_multipart(args: &CreateMultipartFemAnalysis) -> Result<()> {
    ensure!(
        (2..=12).contains(&args.regions.len()),
        "use 2 to 12 solid regions"
    );
    ensure!(
        positive(args.max_element_size_mm),
        "use a positive mesh element size"
    );
    let mut ids = HashSet::new();
    for region in &args.regions {
        ensure!(
            valid_id(&region.object_id) && ids.insert(region.object_id.as_str()),
            "use distinct solid object IDs"
        );
        match &region.material {
            RegionMaterial::Values { properties } => validate_material(properties)?,
            RegionMaterial::Card { material_uuid } => ensure!(
                Uuid::parse_str(material_uuid).is_ok_and(|id| id
                    .hyphenated()
                    .to_string()
                    .eq_ignore_ascii_case(material_uuid)),
                "use a hyphenated material UUID"
            ),
        }
    }
    ensure!(
        args.boundaries
            .iter()
            .all(|item| ids.contains(item.object_id.as_str())),
        "use boundaries on the listed solid regions"
    );
    validate_boundaries(
        args.boundaries
            .iter()
            .map(|item| (item.object_id.as_str(), &item.boundary)),
        None,
        true,
        false,
        false,
    )?;
    ensure!(
        (1..=32).contains(&args.interfaces.len()) && args.mesh_regions.len() <= 32,
        "use 1 to 32 interfaces and up to 32 mesh regions"
    );
    let is_face = |target: &ComponentFace| {
        ids.contains(target.object_id.as_str()) && element(&target.face, "Face")
    };
    let mut connections = Vec::new();
    let mut pairs = HashSet::new();
    for interface in &args.interfaces {
        let (dependent, independent) = match interface {
            Interface::Tie {
                dependent,
                independent,
                tolerance_mm,
            } => {
                ensure!(positive(*tolerance_mm), "use a positive tie tolerance");
                (dependent, independent)
            }
            Interface::Contact {
                dependent,
                independent,
                normal_stiffness_mpa_per_mm,
                adjust_mm,
                friction_coefficient,
                tangential_stiffness_mpa_per_mm,
            } => {
                ensure!(
                    positive(*normal_stiffness_mpa_per_mm),
                    "use positive contact normal stiffness"
                );
                ensure!(
                    adjust_mm.is_finite() && *adjust_mm >= 0.0,
                    "use a nonnegative initial contact adjustment"
                );
                ensure!(
                    friction_coefficient.is_some() == tangential_stiffness_mpa_per_mm.is_some()
                        && friction_coefficient.is_none_or(positive)
                        && tangential_stiffness_mpa_per_mm.is_none_or(positive),
                    "supply both positive friction and tangential stiffness or omit both for frictionless contact"
                );
                (dependent, independent)
            }
        };
        ensure!(
            is_face(dependent)
                && is_face(independent)
                && dependent.object_id != independent.object_id,
            "use interface faces on different listed solids"
        );
        let mut pair = [
            (&dependent.object_id, &dependent.face),
            (&independent.object_id, &independent.face),
        ];
        pair.sort_unstable();
        ensure!(pairs.insert(pair), "use each interface face pair once");
        connections.push((dependent.object_id.as_str(), independent.object_id.as_str()));
    }
    let mut connected = HashSet::from([args.regions[0].object_id.as_str()]);
    loop {
        let count = connected.len();
        for &(a, b) in &connections {
            if connected.contains(a) || connected.contains(b) {
                connected.extend([a, b]);
            }
        }
        if connected.len() == count {
            break;
        }
    }
    ensure!(
        connected.len() == ids.len(),
        "connect all listed regions through interface pairs"
    );
    ensure!(
        args.mesh_regions
            .iter()
            .all(|region| is_face(&region.target)
                && positive(region.element_size_mm)
                && region.element_size_mm <= args.max_element_size_mm),
        "use positive local mesh sizes no larger than the global size on listed faces"
    );
    Ok(())
}

fn validate_boundaries<'a>(
    boundaries: impl ExactSizeIterator<Item = (&'a str, &'a Boundary)>,
    geometry: Option<&StructuralGeometry>,
    multipart: bool,
    has_external_load: bool,
    modal: bool,
) -> Result<()> {
    ensure!(
        (1..=32).contains(&boundaries.len()),
        "use 1 to 32 FEM boundaries"
    );
    let planar = matches!(
        geometry,
        Some(StructuralGeometry::Surface {
            model: SurfaceModel::PlaneStress
                | SurfaceModel::PlaneStrain
                | SurfaceModel::Axisymmetric,
            ..
        })
    );
    let mut restraints = HashSet::new();
    let mut has_excitation = has_external_load;
    for (object, boundary) in boundaries {
        let target = match boundary {
            Boundary::Fixed { element } => {
                ensure!(!planar, "use X and Y displacement restraints in 2D");
                ensure!(
                    restraints.insert((object, element)),
                    "use one restraint per element"
                );
                element
            }
            Boundary::Displacement {
                element,
                x_mm,
                y_mm,
                z_mm,
                x_deg,
                y_deg,
                z_deg,
            } => {
                let translations = [*x_mm, *y_mm, *z_mm];
                let rotations = [*x_deg, *y_deg, *z_deg];
                let axes = translations.into_iter().chain(rotations);
                ensure!(
                    axes.clone().any(|value| value.is_some()),
                    "prescribe at least one displacement or rotation axis"
                );
                ensure!(
                    rotations.iter().all(Option::is_none)
                        || matches!(
                            geometry,
                            Some(
                                StructuralGeometry::Beam { .. }
                                    | StructuralGeometry::Surface {
                                        model: SurfaceModel::Shell,
                                        ..
                                    }
                            )
                        ),
                    "use rotational restraints on beams or shells"
                );
                ensure!(
                    z_mm.is_none() || !planar,
                    "use X and Y displacement restraints in 2D"
                );
                ensure!(
                    restraints.insert((object, element)),
                    "use one restraint per element"
                );
                has_excitation |= axes.flatten().any(|value| value != 0.0);
                element
            }
            Boundary::Force {
                element: target,
                force_n,
                direction_element,
                direction_object_id,
                ..
            } => {
                ensure!(positive(*force_n), "use a positive force in newtons");
                ensure!(
                    element(direction_element, "Face") || element(direction_element, "Edge"),
                    "use a numbered direction face or edge"
                );
                ensure!(
                    direction_object_id
                        .as_deref()
                        .is_none_or(|id| !multipart && valid_id(id)),
                    "use a valid direction object ID for a single-source analysis"
                );
                has_excitation = true;
                target
            }
            Boundary::Pressure {
                element: target,
                pressure_mpa,
                ..
            } => {
                ensure!(positive(*pressure_mpa), "use a positive pressure in MPa");
                match geometry {
                    Some(StructuralGeometry::Beam { .. } | StructuralGeometry::Truss { .. }) => {
                        anyhow::bail!("use a force load on a beam or truss")
                    }
                    Some(StructuralGeometry::Surface {
                        model:
                            SurfaceModel::PlaneStress
                            | SurfaceModel::PlaneStrain
                            | SurfaceModel::Axisymmetric,
                        ..
                    }) => ensure!(
                        element(target, "Edge"),
                        "use a numbered edge for 2D pressure"
                    ),
                    _ => ensure!(element(target, "Face"), "use a numbered face for pressure"),
                }
                has_excitation = true;
                target
            }
        };
        let valid_target = match geometry {
            Some(StructuralGeometry::Beam { .. } | StructuralGeometry::Truss { .. }) => {
                element(target, "Vertex") || element(target, "Edge")
            }
            _ => {
                element(target, "Face")
                    || !multipart && (element(target, "Vertex") || element(target, "Edge"))
            }
        };
        ensure!(
            valid_target,
            "choose a numbered subelement supported by the analysis"
        );
    }
    ensure!(
        !restraints.is_empty() && (has_excitation || modal),
        "use at least one restraint and a load or nonzero prescribed displacement"
    );
    ensure!(
        !modal || !has_excitation,
        "use only zero restraints for an unloaded modal study"
    );
    Ok(())
}
