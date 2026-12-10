use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    Command,
    validation::{absolute_file, valid_id},
};

#[derive(Clone, Copy, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Field {
    Displacement,
    ModeShape,
    VonMises,
    Temperature,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Plane {
    origin_mm: [f64; 3],
    normal: [f64; 3],
    #[schemars(description = "Cut a section or keep one side of the plane.")]
    mode: PlaneMode,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum PlaneMode {
    Section,
    ClipPositive,
    ClipNegative,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct Create {
    document_id: String,
    #[schemars(length(min = 1, max = 24))]
    result_ids: Vec<String>,
    field: Field,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Multiplier for the native displacement or mode vector before clipping."
    )]
    warp_scale: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    plane: Option<Plane>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Keep scalar values at or above this threshold in K or MPa.")]
    scalar_minimum: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct Target {
    document_id: String,
    pipeline_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetFrame {
    #[serde(flatten)]
    target: Target,
    #[schemars(range(min = 0, max = 23))]
    index: u8,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 200, max = 5000))]
    playback_interval_ms: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 500, max = 5000))]
    mode_period_ms: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct Query {
    #[serde(flatten)]
    target: Target,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[schemars(length(max = 32))]
    points_mm: Vec<[f64; 3]>,
    #[serde(default)]
    integrate: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Compare the field at the requested points against this pipeline.")]
    reference_pipeline_id: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct Export {
    #[serde(flatten)]
    target: Target,
    #[schemars(description = "Absolute path for a new VTU file.")]
    path: String,
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let target = match command {
        Command::CreateFemResultPipeline(args) => {
            ensure!(valid_id(&args.document_id), "use a valid document ID");
            let mut ids = std::collections::HashSet::new();
            ensure!(
                (1..=24).contains(&args.result_ids.len())
                    && args
                        .result_ids
                        .iter()
                        .all(|id| valid_id(id) && ids.insert(id)),
                "use 1 to 24 distinct saved result IDs"
            );
            ensure!(
                args.warp_scale
                    .is_none_or(|value| (-1e6..=1e6).contains(&value)),
                "use a warp scale between -1000000 and 1000000"
            );
            if let Some(plane) = &args.plane {
                ensure!(
                    plane.origin_mm.iter().all(|value| value.abs() <= 1e9)
                        && plane.normal.iter().all(|value| value.abs() <= 1e9)
                        && plane.normal.iter().any(|value| value.abs() > 1e-12),
                    "use a finite plane origin and a nonzero normal"
                );
            }
            if let Some(minimum) = args.scalar_minimum {
                ensure!(
                    minimum.is_finite()
                        && matches!(args.field, Field::VonMises | Field::Temperature),
                    "scalar clipping requires a finite von Mises stress or temperature threshold"
                );
            }
            return Ok(());
        }
        Command::InspectFemResultPipeline(args) => args,
        Command::SetFemResultFrame(args) => {
            ensure!(args.index < 24, "use a pipeline frame index below 24");
            ensure!(
                args.playback_interval_ms
                    .is_none_or(|value| (200..=5000).contains(&value)),
                "use a playback interval from 200 to 5000 ms"
            );
            ensure!(
                args.mode_period_ms
                    .is_none_or(|value| (500..=5000).contains(&value)
                        && args.playback_interval_ms.is_none()),
                "use a modal period from 500 to 5000 ms without frame playback"
            );
            &args.target
        }
        Command::QueryFemResultPipeline(args) => {
            ensure!(
                args.points_mm.len() <= 32
                    && args
                        .points_mm
                        .iter()
                        .flatten()
                        .all(|value| value.abs() <= 1e9),
                "use up to 32 finite sampling points in millimeters"
            );
            ensure!(
                args.reference_pipeline_id.as_ref().is_none_or(|id| {
                    valid_id(id) && *id != args.target.pipeline_id && !args.points_mm.is_empty()
                }),
                "choose a different reference pipeline and specify sampling points"
            );
            &args.target
        }
        Command::ExportFemResultPipeline(args) => {
            ensure!(
                absolute_file(&args.path, &["vtu"]),
                "use an absolute VTU path"
            );
            &args.target
        }
        _ => return Ok(()),
    };
    ensure!(
        valid_id(&target.document_id) && valid_id(&target.pipeline_id),
        "use valid document and pipeline IDs"
    );
    Ok(())
}
