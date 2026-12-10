use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    Command, fem,
    validation::{absolute_file, identifier, valid_id},
};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum MeshSource {
    Run { run_id: String },
    Object { mesh_id: String },
}

#[derive(Default, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Mesher {
    #[default]
    Gmsh,
    Netgen,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct GeometryGroupDefinition {
    #[schemars(pattern("^[A-Za-z_][A-Za-z0-9_]{0,47}$"))]
    name: String,
    #[schemars(length(min = 1, max = 32))]
    elements: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct BoundaryLayer {
    #[schemars(
        length(min = 1, max = 16),
        description = "Distinct edges on one planar Gmsh surface."
    )]
    edges: Vec<String>,
    #[schemars(range(min = 1, max = 32))]
    layers: u32,
    #[schemars(extend("exclusiveMinimum" = 0))]
    first_thickness_mm: f64,
    #[schemars(range(min = 1))]
    growth_ratio: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct StartFemMesh {
    document_id: String,
    #[schemars(description = "Solid or partitioned solid to mesh.")]
    object_id: String,
    #[serde(default)]
    mesher: Mesher,
    #[schemars(extend("exclusiveMinimum" = 0))]
    max_element_size_mm: f64,
    #[serde(default = "first_order")]
    #[schemars(range(min = 1, max = 2))]
    element_order: u8,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        range(min = 1, max = 32),
        description = "Uniform divisions per edge for first-order Gmsh transfinite hexahedra."
    )]
    hex_divisions: Option<u32>,
    #[serde(default)]
    #[schemars(length(max = 16), description = "Named geometry groups for Gmsh.")]
    groups: Vec<GeometryGroupDefinition>,
    #[serde(skip_serializing_if = "Option::is_none")]
    boundary_layer: Option<BoundaryLayer>,
}

fn first_order() -> u8 {
    1
}

impl MeshSource {
    fn validate(&self) -> Result<()> {
        match self {
            Self::Run { run_id } => fem::validate_run_id(run_id),
            Self::Object { mesh_id } => {
                ensure!(valid_id(mesh_id), "use a valid native FEM mesh ID");
                Ok(())
            }
        }
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectFemMesh {
    document_id: String,
    source: MeshSource,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadFemMeshGroup {
    document_id: String,
    source: MeshSource,
    group_id: u32,
    #[serde(default)]
    offset: u32,
    #[serde(default = "page_size")]
    #[schemars(range(min = 1, max = 50))]
    limit: u32,
}

fn page_size() -> u32 {
    25
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImportFemMesh {
    document_id: String,
    #[schemars(description = "Absolute path to a UNV FEM mesh file.")]
    path: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportFemMesh {
    document_id: String,
    source: MeshSource,
    #[schemars(description = "New absolute .unv path.")]
    path: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetFemMeshGroup {
    document_id: String,
    analysis_id: String,
    #[schemars(pattern("^[A-Za-z_][A-Za-z0-9_]{0,47}$"))]
    name: String,
    #[schemars(
        length(min = 1, max = 32),
        description = "Distinct Vertex, Edge, Face or Solid names of one kind on the analysis source."
    )]
    elements: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    group_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum EntityKind {
    Node,
    Edge,
    Face,
    Volume,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AddFemMeshSet {
    document_id: String,
    mesh_id: String,
    #[schemars(pattern("^[A-Za-z_][A-Za-z0-9_]{0,47}$"))]
    name: String,
    kind: EntityKind,
    #[schemars(length(min = 1, max = 2048))]
    entity_ids: Vec<u32>,
}

fn group_name(name: &str) -> bool {
    name.len() <= 48 && identifier(name)
}

fn geometry_kind(name: &str) -> Option<&'static str> {
    ["Vertex", "Edge", "Face", "Solid"]
        .into_iter()
        .find(|kind| {
            name.strip_prefix(*kind).is_some_and(|number| {
                (1..=9).contains(&number.len())
                    && !number.starts_with('0')
                    && number.bytes().all(|byte| byte.is_ascii_digit())
            })
        })
}

fn validate_geometry_group(name: &str, elements: &[String]) -> Result<()> {
    ensure!(
        group_name(name) && geometry_kind(name).is_none(),
        "use an identifier that is not a numbered geometry name"
    );
    let kind = elements.first().and_then(|item| geometry_kind(item));
    let mut ids = HashSet::new();
    ensure!(
        kind.is_some()
            && elements.len() <= 32
            && elements
                .iter()
                .all(|item| geometry_kind(item) == kind && ids.insert(item)),
        "select 1 to 32 distinct numbered elements of one geometry kind"
    );
    Ok(())
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let document_id = match command {
        Command::StartFemMesh(args) => {
            ensure!(
                valid_id(&args.object_id)
                    && args.max_element_size_mm.is_finite()
                    && args.max_element_size_mm > 0.0
                    && matches!(args.element_order, 1 | 2),
                "use a valid solid ID, a positive mesh size, and element order 1 or 2"
            );
            ensure!(
                args.hex_divisions
                    .is_none_or(|divisions| (1..=32).contains(&divisions)
                        && matches!(args.mesher, Mesher::Gmsh)
                        && args.element_order == 1),
                "use 1 to 32 divisions for first-order Gmsh hexahedra"
            );
            ensure!(
                args.groups.len() <= 16
                    && (args.groups.is_empty() || matches!(args.mesher, Mesher::Gmsh)),
                "use up to 16 named groups with Gmsh"
            );
            let mut names = HashSet::new();
            for group in &args.groups {
                validate_geometry_group(&group.name, &group.elements)?;
                ensure!(
                    names.insert(group.name.to_ascii_lowercase()),
                    "use distinct mesh group names"
                );
            }
            if let Some(layer) = &args.boundary_layer {
                let mut edges = HashSet::new();
                ensure!(
                    matches!(args.mesher, Mesher::Gmsh)
                        && args.hex_divisions.is_none()
                        && (1..=16).contains(&layer.edges.len())
                        && layer
                            .edges
                            .iter()
                            .all(|edge| geometry_kind(edge) == Some("Edge") && edges.insert(edge))
                        && (1..=32).contains(&layer.layers)
                        && layer.first_thickness_mm.is_finite()
                        && layer.first_thickness_mm > 0.0
                        && layer.growth_ratio.is_finite()
                        && layer.growth_ratio >= 1.0,
                    "use Gmsh with distinct surface edges, 1 to 32 layers, positive first thickness, and growth ratio of at least one"
                );
                let thickness: f64 = (0..layer.layers)
                    .map(|index| layer.first_thickness_mm * layer.growth_ratio.powi(index as i32))
                    .sum();
                ensure!(
                    thickness.is_finite(),
                    "use a finite total boundary layer thickness"
                );
            }
            &args.document_id
        }
        Command::InspectFemMesh(args) => {
            args.source.validate()?;
            &args.document_id
        }
        Command::ReadFemMeshGroup(args) => {
            args.source.validate()?;
            ensure!(
                args.group_id <= i32::MAX as u32
                    && args.offset <= i32::MAX as u32
                    && (1..=50).contains(&args.limit),
                "use a valid mesh group ID and a limit of 1 to 50"
            );
            &args.document_id
        }
        Command::ImportFemMesh(args) => {
            ensure!(
                absolute_file(&args.path, &["unv"]),
                "use an absolute .unv path"
            );
            &args.document_id
        }
        Command::ExportFemMesh(args) => {
            args.source.validate()?;
            ensure!(
                absolute_file(&args.path, &["unv"]),
                "use an absolute .unv path"
            );
            &args.document_id
        }
        Command::SetFemMeshGroup(args) => {
            ensure!(
                valid_id(&args.analysis_id) && args.group_id.as_deref().is_none_or(valid_id),
                "use valid analysis and group IDs"
            );
            validate_geometry_group(&args.name, &args.elements)?;
            &args.document_id
        }
        Command::AddFemMeshSet(args) => {
            ensure!(
                valid_id(&args.mesh_id) && group_name(&args.name),
                "use a valid mesh ID and a set name of up to 48 letters, digits or underscores"
            );
            let mut ids = HashSet::new();
            ensure!(
                (1..=2048).contains(&args.entity_ids.len())
                    && args
                        .entity_ids
                        .iter()
                        .all(|&id| (1..=i32::MAX as u32).contains(&id) && ids.insert(id)),
                "use 1 to 2048 distinct positive mesh entity IDs"
            );
            &args.document_id
        }
        _ => return Ok(()),
    };
    ensure!(valid_id(document_id), "use a valid document ID");
    Ok(())
}
