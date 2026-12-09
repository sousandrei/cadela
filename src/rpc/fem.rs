use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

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
        face: String,
    },
    Displacement {
        face: String,
        #[schemars(description = "Prescribed X displacement in mm. Omit to leave this axis free.")]
        x_mm: Option<f64>,
        #[schemars(description = "Prescribed Y displacement in mm. Omit to leave this axis free.")]
        y_mm: Option<f64>,
        #[schemars(description = "Prescribed Z displacement in mm. Omit to leave this axis free.")]
        z_mm: Option<f64>,
    },
    Force {
        face: String,
        #[schemars(
            extend("exclusiveMinimum" = 0),
            description = "Total force in newtons across the face."
        )]
        force_n: f64,
        #[schemars(description = "An oriented straight edge or planar face on the same solid.")]
        direction_element: String,
        #[serde(default)]
        reversed: bool,
    },
    Pressure {
        face: String,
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
    #[schemars(description = "Object ID of one valid solid in the document.")]
    object_id: String,
    material: ElasticMaterial,
    #[schemars(extend("exclusiveMinimum" = 0))]
    max_element_size_mm: f64,
    #[schemars(length(min = 2, max = 32))]
    boundaries: Vec<Boundary>,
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
pub(crate) struct FemRunTarget {
    document_id: String,
    #[schemars(pattern("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"))]
    run_id: String,
}

fn default_limit() -> u32 {
    25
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
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportFemResults {
    document_id: String,
    #[schemars(pattern("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"))]
    run_id: String,
    #[schemars(
        description = "Absolute path for a new CSV file with nodal displacements and von Mises stress."
    )]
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
            | Command::StartFemAnalysis(_)
            | Command::InspectFemRun(_)
            | Command::CancelFemRun(_)
            | Command::ReadFemResults(_)
            | Command::ExportFemResults(_)
    )
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let document_id = match command {
        Command::CreateFemAnalysis(args) => {
            ensure!(valid_id(&args.object_id), "use a valid solid object ID");
            let material = &args.material;
            ensure!(
                valid_id(&material.name)
                    && material.name.chars().count() <= 80
                    && material
                        .name
                        .chars()
                        .all(|c| c.is_ascii_alphanumeric() || matches!(c, ' ' | '-' | '_' | '.'))
                    && positive(material.density_kg_m3)
                    && positive(material.youngs_modulus_mpa)
                    && material.poisson_ratio > -1.0
                    && material.poisson_ratio < 0.5,
                "use valid elastic material properties and a solver-safe material name"
            );
            ensure!(
                positive(args.max_element_size_mm),
                "use a positive mesh element size"
            );
            validate_boundaries(&args.boundaries)?;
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
        Command::InspectFemRun(args) | Command::CancelFemRun(args) => {
            validate_run_id(&args.run_id)?;
            &args.document_id
        }
        Command::ReadFemResults(args) => {
            validate_run_id(&args.run_id)?;
            ensure!(
                (1..=100).contains(&args.limit) && args.offset < i32::MAX as u32,
                "use a valid offset and a limit of 1 to 100"
            );
            &args.document_id
        }
        Command::ExportFemResults(args) => {
            validate_run_id(&args.run_id)?;
            ensure!(
                absolute_file(&args.path, &["csv"]),
                "use an absolute CSV path"
            );
            &args.document_id
        }
        _ => return Ok(()),
    };
    ensure!(valid_id(document_id), "use a valid document ID");
    Ok(())
}

fn positive(value: f64) -> bool {
    value.is_finite() && value > 0.0
}

fn validate_run_id(value: &str) -> Result<()> {
    ensure!(
        Uuid::parse_str(value)
            .is_ok_and(|id| id.hyphenated().to_string().eq_ignore_ascii_case(value)),
        "use a hyphenated FEM run UUID"
    );
    Ok(())
}

fn validate_boundaries(boundaries: &[Boundary]) -> Result<()> {
    ensure!(
        (2..=32).contains(&boundaries.len()),
        "use 2 to 32 FEM boundaries"
    );
    let mut restraints = HashSet::new();
    let mut has_excitation = false;
    for boundary in boundaries {
        let face = match boundary {
            Boundary::Fixed { face } => {
                ensure!(restraints.insert(face), "use one restraint per face");
                face
            }
            Boundary::Displacement {
                face,
                x_mm,
                y_mm,
                z_mm,
            } => {
                let axes = [*x_mm, *y_mm, *z_mm];
                ensure!(
                    axes.iter().any(Option::is_some),
                    "prescribe at least one displacement axis"
                );
                ensure!(restraints.insert(face), "use one restraint per face");
                has_excitation |= axes.into_iter().flatten().any(|value| value != 0.0);
                face
            }
            Boundary::Force {
                face,
                force_n,
                direction_element,
                ..
            } => {
                ensure!(positive(*force_n), "use a positive force in newtons");
                ensure!(
                    element(direction_element, "Face") || element(direction_element, "Edge"),
                    "use a numbered direction face or edge"
                );
                has_excitation = true;
                face
            }
            Boundary::Pressure {
                face, pressure_mpa, ..
            } => {
                ensure!(positive(*pressure_mpa), "use a positive pressure in MPa");
                has_excitation = true;
                face
            }
        };
        ensure!(element(face, "Face"), "use a numbered boundary face");
    }
    ensure!(
        !restraints.is_empty() && has_excitation,
        "use at least one restraint and a load or nonzero prescribed displacement"
    );
    Ok(())
}
