use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    Command, Translation,
    validation::{absolute_file, valid_id},
};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum MotionDrive {
    Angular { delta_deg: f64 },
    Linear { delta_mm: f64 },
}

impl MotionDrive {
    fn validate(&self, samples: u32) -> Result<()> {
        let amount = match *self {
            Self::Angular { delta_deg } => {
                ensure!(
                    delta_deg.abs() <= 90.0 * f64::from(samples - 1),
                    "use no more than 90 degrees between adjacent motion samples"
                );
                delta_deg
            }
            Self::Linear { delta_mm } => delta_mm,
        };
        ensure!(
            amount.is_finite() && amount.abs() >= 1e-6,
            "use a finite nonzero drive displacement"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ClearancePair {
    #[schemars(length(min = 1))]
    first_component_id: String,
    #[schemars(length(min = 1))]
    second_component_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SampleAssemblyMotion {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(
        description = "Revolute or cylindrical joint for an angular drive, or slider or cylindrical for a linear drive.",
        length(min = 1)
    )]
    driver_joint_id: String,
    #[schemars(description = "Drive distance or angle relative to the current assembled pose.")]
    drive: MotionDrive,
    #[schemars(range(min = 2, max = 21))]
    samples: u32,
    #[schemars(
        length(max = 12),
        description = "Additional guide joints to measure at each pose."
    )]
    #[serde(default)]
    track_joint_ids: Vec<String>,
    #[schemars(length(max = 8))]
    #[serde(default)]
    clearance_pairs: Vec<ClearancePair>,
    #[schemars(
        description = "Commit the final pose in one Undo step. By default the assembly returns to its starting pose."
    )]
    #[serde(default)]
    apply_final_pose: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct SimulationDriver {
    #[schemars(length(min = 1))]
    joint_id: String,
    #[schemars(description = "Drive distance or angle relative to the starting assembly pose.")]
    drive: MotionDrive,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateAssemblySimulation {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
    #[schemars(range(min = 0.01, max = 300))]
    duration_s: f64,
    #[schemars(
        range(min = 2, max = 121),
        description = "Requested evenly spaced samples including the start and end."
    )]
    samples: u32,
    #[schemars(length(min = 1, max = 8))]
    drivers: Vec<SimulationDriver>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectAssemblySimulation {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    simulation_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct RunAssemblySimulation {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1))]
    simulation_id: String,
    #[schemars(
        length(max = 12),
        description = "Additional connected guide joints to measure in each native frame."
    )]
    #[serde(default)]
    track_joint_ids: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateAssemblySnapshot {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AssemblyArtifactTarget {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1, max = 128))]
    artifact_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ExplodedMove {
    #[schemars(length(min = 1))]
    component_id: String,
    #[schemars(description = "Offset in assembly coordinates, in millimeters.")]
    translation_mm: Translation,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateAssemblyExplodedView {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(length(min = 1, max = 24))]
    moves: Vec<ExplodedMove>,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectAssemblyBom {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[serde(default)]
    #[schemars(range(max = 2147483647))]
    offset: u32,
    #[schemars(range(min = 1, max = 50))]
    #[serde(skip_serializing_if = "Option::is_none")]
    limit: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportAssemblyBom {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    assembly_id: String,
    #[schemars(description = "New absolute .csv path.")]
    path: String,
}

fn label(value: Option<&str>) -> Result<()> {
    ensure!(
        value.is_none_or(|value| valid_id(value) && value.chars().count() <= 128),
        "use a label of 1 to 128 characters"
    );
    Ok(())
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let (document, assembly) = match command {
        Command::SampleAssemblyMotion(args) => {
            ensure!(
                (2..=21).contains(&args.samples),
                "supply 2 to 21 motion samples"
            );
            args.drive.validate(args.samples)?;
            let mut ids = HashSet::from([args.driver_joint_id.as_str()]);
            ensure!(
                valid_id(&args.driver_joint_id)
                    && args.track_joint_ids.len() <= 12
                    && args
                        .track_joint_ids
                        .iter()
                        .all(|id| valid_id(id) && ids.insert(id)),
                "use a driver and at most 12 distinct additional joint IDs"
            );
            let mut pairs = HashSet::new();
            ensure!(
                args.clearance_pairs.len() <= 8
                    && args.clearance_pairs.iter().all(|pair| {
                        let first = pair.first_component_id.as_str();
                        let second = pair.second_component_id.as_str();
                        valid_id(first)
                            && valid_id(second)
                            && first != second
                            && pairs.insert((first.min(second), first.max(second)))
                    }),
                "use at most eight distinct pairs of different components"
            );
            (&args.document_id, &args.assembly_id)
        }
        Command::CreateAssemblySimulation(args) => {
            label(args.label.as_deref())?;
            ensure!(
                (0.01..=300.0).contains(&args.duration_s),
                "use a duration from 0.01 to 300 seconds"
            );
            ensure!(
                (2..=121).contains(&args.samples),
                "supply 2 to 121 simulation samples"
            );
            let mut ids = HashSet::new();
            ensure!(
                (1..=8).contains(&args.drivers.len())
                    && args
                        .drivers
                        .iter()
                        .all(|driver| valid_id(&driver.joint_id) && ids.insert(&driver.joint_id)),
                "use 1 to 8 distinct driver joint IDs"
            );
            for driver in &args.drivers {
                driver.drive.validate(args.samples)?;
                if let MotionDrive::Linear { delta_mm } = driver.drive {
                    ensure!(
                        (delta_mm / args.duration_s).is_finite(),
                        "use a finite simulation drive rate"
                    );
                }
            }
            (&args.document_id, &args.assembly_id)
        }
        Command::InspectAssemblySimulation(args) => {
            ensure!(
                valid_id(&args.simulation_id),
                "use a nonempty simulation ID"
            );
            (&args.document_id, &args.assembly_id)
        }
        Command::RunAssemblySimulation(args) => {
            ensure!(
                valid_id(&args.simulation_id),
                "use a nonempty simulation ID"
            );
            let mut ids = HashSet::new();
            ensure!(
                args.track_joint_ids.len() <= 12
                    && args
                        .track_joint_ids
                        .iter()
                        .all(|id| valid_id(id) && ids.insert(id)),
                "use at most 12 distinct additional joint IDs"
            );
            (&args.document_id, &args.assembly_id)
        }
        Command::CreateAssemblySnapshot(args) => {
            label(args.label.as_deref())?;
            (&args.document_id, &args.assembly_id)
        }
        Command::RestoreAssemblySnapshot(args) | Command::MaterializeAssemblyExplodedView(args) => {
            ensure!(
                valid_id(&args.artifact_id),
                "use a nonempty snapshot or exploded view ID"
            );
            (&args.document_id, &args.assembly_id)
        }
        Command::CreateAssemblyExplodedView(args) => {
            label(args.label.as_deref())?;
            let mut ids = HashSet::new();
            ensure!(
                (1..=24).contains(&args.moves.len())
                    && args.moves.iter().all(|step| {
                        let xyz = &step.translation_mm;
                        valid_id(&step.component_id)
                            && ids.insert(&step.component_id)
                            && [xyz.x, xyz.y, xyz.z].iter().any(|value| *value != 0.0)
                    }),
                "use 1 to 24 different components with nonzero offsets"
            );
            (&args.document_id, &args.assembly_id)
        }
        Command::InspectAssemblyBom(args) => {
            ensure!(
                args.offset <= i32::MAX as u32
                    && args.limit.is_none_or(|limit| (1..=50).contains(&limit)),
                "use a valid BOM offset and a limit of 1 to 50"
            );
            (&args.document_id, &args.assembly_id)
        }
        Command::ExportAssemblyBom(args) => {
            ensure!(
                absolute_file(&args.path, &["csv"]),
                "use an absolute .csv path"
            );
            (&args.document_id, &args.assembly_id)
        }
        _ => return Ok(()),
    };
    ensure!(
        valid_id(document) && valid_id(assembly),
        "use nonempty document and assembly IDs"
    );
    Ok(())
}
