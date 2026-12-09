use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    Command,
    validation::{absolute_file, valid_id},
};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateCamJob {
    document_id: String,
    object_id: String,
    #[schemars(description = "G54 origin in document coordinates, in millimeters, as [X, Y, Z].")]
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
    Drill,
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
    spindle_rpm: u32,
}

#[derive(Clone, Copy, Deserialize, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum OperationKind {
    Face,
    Drill,
    Pocket,
    Profile,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetCamOperation {
    document_id: String,
    job_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Supply an existing operation ID to replace its settings.")]
    operation_id: Option<String>,
    tool_id: String,
    kind: OperationKind,
    #[serde(default)]
    #[schemars(
        length(max = 64),
        description = "Source face names from list_subelements. Use cylindrical hole faces for drilling, planar floors for pockets, one planar face for profiling, and omit for stock facing."
    )]
    faces: Vec<String>,
    #[schemars(description = "Start Z in the job coordinate system, in millimeters.")]
    start_z_mm: f64,
    #[schemars(description = "Final Z in the job coordinate system, below the start Z.")]
    final_z_mm: f64,
    #[schemars(
        description = "Depth per pass in millimeters. Supply for facing, pocketing and profiling."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    step_down_mm: Option<f64>,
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

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Post {
    Linuxcnc,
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
    postprocessor: Post,
    units: Units,
    #[schemars(description = "Absolute path for a new .ngc or .nc file.")]
    path: String,
}

fn positive(v: f64) -> bool {
    v.is_finite() && v > 0.0
}

fn face_name(v: &str) -> bool {
    v.strip_prefix("Face").is_some_and(|number| {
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
            | Command::InspectCamJob(_)
            | Command::AddCamTool(_)
            | Command::SetCamOperation(_)
            | Command::OrderCamOperations(_)
            | Command::GenerateCamPaths(_)
            | Command::InspectCamPath(_)
            | Command::PostprocessCamJob(_)
    )
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let (doc, target) = match command {
        Command::CreateCamJob(args) => {
            ensure!(
                args.origin_mm.iter().all(|v| v.is_finite())
                    && (-180.0..=180.0).contains(&args.rotation_deg)
                    && [args.stock_side_mm, args.stock_top_mm]
                        .iter()
                        .all(|v| v.is_finite() && *v >= 0.0),
                "use finite setup coordinates and nonnegative stock allowances"
            );
            ensure!(
                positive(args.safe_above_stock_mm)
                    && args.clearance_above_stock_mm.is_finite()
                    && args.clearance_above_stock_mm > args.safe_above_stock_mm,
                "place clearance above the safe plane and the safe plane above the stock"
            );
            (&args.document_id, &args.object_id)
        }
        Command::AddCamTool(args) => {
            ensure!(
                (1..=999).contains(&args.tool_number)
                    && args.spindle_rpm > 0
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
                    && args.cut_length_mm <= args.length_mm,
                "use valid positive tool dimensions, spindle speed and feeds"
            );
            (&args.document_id, &args.job_id)
        }
        Command::SetCamOperation(args) => {
            ensure!(
                valid_id(&args.tool_id) && args.operation_id.as_deref().is_none_or(valid_id),
                "use valid tool and operation IDs"
            );
            ensure!(
                args.start_z_mm.is_finite()
                    && args.final_z_mm.is_finite()
                    && args.start_z_mm > args.final_z_mm,
                "use finite depths with start Z above final Z"
            );
            let mut seen = HashSet::new();
            ensure!(
                args.faces.len() <= 64 && args.faces.iter().all(|f| face_name(f) && seen.insert(f)),
                "use up to 64 distinct numbered faces"
            );
            let count = args.faces.len();
            match args.kind {
                OperationKind::Face => ensure!(
                    count == 0,
                    "facing uses the rectangular stock and takes no faces"
                ),
                OperationKind::Drill | OperationKind::Pocket => {
                    ensure!(count > 0, "select at least one source face")
                }
                OperationKind::Profile => {
                    ensure!(count == 1, "select a single planar outline face")
                }
            }
            ensure!(
                if args.kind == OperationKind::Drill {
                    args.step_down_mm.is_none()
                } else {
                    args.step_down_mm.is_some_and(positive)
                },
                "provide a positive step down for milling and omit it for drilling"
            );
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
                absolute_file(&args.path, &["ngc", "nc"]),
                "use an absolute .ngc or .nc path"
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
