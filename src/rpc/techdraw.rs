use std::collections::{BTreeMap, HashSet};

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    Command, positive_dimension,
    validation::{self, valid_id},
};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SheetSize {
    A4,
    A3,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateDrawingPage {
    #[schemars(length(min = 1))]
    document_id: String,
    size: SheetSize,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct DrawingPageTarget {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    page_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetDrawingTitleBlock {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    page_id: String,
    #[schemars(
        description = "Editable field names and text. Discover the keys with inspect_drawing_page."
    )]
    fields: BTreeMap<String, String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Point2 {
    x: f64,
    y: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Point3 {
    x: f64,
    y: f64,
    z: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Orientation {
    Front,
    Top,
    Right,
    Isometric,
}

#[derive(Deserialize, Serialize, JsonSchema, Eq, PartialEq, Hash)]
#[serde(rename_all = "snake_case")]
enum AdditionalProjection {
    Top,
    Bottom,
    Left,
    Right,
    Rear,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum SectionDirection {
    Right,
    Left,
    Up,
    Down,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum DrawingView {
    Projection {
        #[schemars(length(min = 1))]
        object_id: String,
        orientation: Orientation,
    },
    ProjectionGroup {
        #[schemars(length(min = 1))]
        object_id: String,
        #[schemars(
            length(min = 1, max = 5),
            description = "Views in addition to the front anchor."
        )]
        projections: Vec<AdditionalProjection>,
        #[serde(default)]
        first_angle: bool,
    },
    Section {
        #[schemars(length(min = 1))]
        base_view_id: String,
        #[schemars(description = "Point on the section plane in document coordinates.")]
        origin_mm: Point3,
        direction: SectionDirection,
        #[schemars(length(min = 1, max = 12))]
        mark: String,
    },
    Detail {
        #[schemars(length(min = 1))]
        base_view_id: String,
        #[schemars(
            description = "Detail center relative to the center of the base projection, in model millimeters."
        )]
        center_mm: Point2,
        #[serde(deserialize_with = "validation::positive")]
        #[schemars(transform = positive_dimension)]
        radius_mm: f64,
        #[schemars(length(min = 1, max = 12))]
        mark: String,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateDrawingView {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    page_id: String,
    #[schemars(description = "Position on the drawing page measured from its lower-left corner.")]
    position_mm: Point2,
    #[serde(
        default,
        deserialize_with = "validation::optional_positive",
        skip_serializing_if = "Option::is_none"
    )]
    #[schemars(transform = positive_dimension)]
    scale: Option<f64>,
    view: DrawingView,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum DimensionKind {
    ExtentX,
    ExtentY,
    Distance,
    Horizontal,
    Vertical,
    Radius,
    Diameter,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AddDrawingDimension {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    page_id: String,
    #[schemars(length(min = 1))]
    view_id: String,
    kind: DimensionKind,
    #[schemars(
        length(max = 2),
        description = "Projected Edge or Vertex names. Leave empty for whole-view extents."
    )]
    #[serde(default)]
    references: Vec<String>,
    position_mm: Point2,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct AddDrawingAnnotation {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    page_id: String,
    #[schemars(length(min = 1, max = 256))]
    text: String,
    position_mm: Point2,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct InspectDrawingView {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    view_id: String,
    #[serde(default)]
    offset: u32,
    #[schemars(range(min = 1, max = 30))]
    #[serde(skip_serializing_if = "Option::is_none")]
    limit: Option<u32>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportDrawing {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    page_id: String,
    #[schemars(description = "New absolute .svg or .pdf path.")]
    path: String,
}

fn reference(name: &str, kind: &str) -> bool {
    name.strip_prefix(kind).is_some_and(|index| {
        !index.is_empty()
            && index.bytes().all(|byte| byte.is_ascii_digit())
            && (index == "0" || !index.starts_with('0'))
            && index.parse::<i32>().is_ok()
    })
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let (document, target) = match command {
        Command::CreateDrawingPage(args) => {
            ensure!(
                args.label
                    .as_deref()
                    .is_none_or(|value| valid_id(value) && value.chars().count() <= 128),
                "use a page label of 1 to 128 characters"
            );
            (&args.document_id, None)
        }
        Command::InspectDrawingPage(args) => (&args.document_id, Some(&args.page_id)),
        Command::SetDrawingTitleBlock(args) => {
            ensure!(
                (1..=24).contains(&args.fields.len())
                    && args.fields.iter().all(|(key, value)| valid_id(key)
                        && key.chars().count() <= 64
                        && !value.contains('\0')
                        && value.chars().count() <= 120),
                "use 1 to 24 editable fields with up to 120 characters per value"
            );
            (&args.document_id, Some(&args.page_id))
        }
        Command::CreateDrawingView(args) => {
            match &args.view {
                DrawingView::Projection { object_id, .. } => {
                    ensure!(valid_id(object_id), "use a nonempty source object ID")
                }
                DrawingView::ProjectionGroup {
                    object_id,
                    projections,
                    ..
                } => {
                    ensure!(
                        valid_id(object_id)
                            && (1..=5).contains(&projections.len())
                            && projections.iter().collect::<HashSet<_>>().len()
                                == projections.len(),
                        "use a source object ID and 1 to 5 distinct projections"
                    );
                }
                DrawingView::Section {
                    base_view_id, mark, ..
                }
                | DrawingView::Detail {
                    base_view_id, mark, ..
                } => {
                    ensure!(
                        valid_id(base_view_id) && valid_id(mark) && mark.chars().count() <= 12,
                        "use a base view ID and a mark of up to 12 characters"
                    );
                }
            }
            (&args.document_id, Some(&args.page_id))
        }
        Command::AddDrawingDimension(args) => {
            let valid = match args.references.as_slice() {
                [] => matches!(args.kind, DimensionKind::ExtentX | DimensionKind::ExtentY),
                [edge] => {
                    reference(edge, "Edge")
                        && !matches!(args.kind, DimensionKind::ExtentX | DimensionKind::ExtentY)
                }
                [first, second] => {
                    first != second
                        && reference(first, "Vertex")
                        && reference(second, "Vertex")
                        && matches!(
                            args.kind,
                            DimensionKind::Distance
                                | DimensionKind::Horizontal
                                | DimensionKind::Vertical
                        )
                }
                _ => false,
            };
            ensure!(
                valid_id(&args.view_id) && valid,
                "supply a view ID and the projected references required by the dimension type"
            );
            (&args.document_id, Some(&args.page_id))
        }
        Command::AddDrawingAnnotation(args) => {
            ensure!(
                valid_id(&args.text) && args.text.chars().count() <= 256,
                "use annotation text of 1 to 256 characters"
            );
            (&args.document_id, Some(&args.page_id))
        }
        Command::InspectDrawingView(args) => {
            ensure!(
                args.offset <= i32::MAX as u32
                    && args.limit.is_none_or(|limit| (1..=30).contains(&limit)),
                "use a valid projected edge offset and a limit of 1 to 30"
            );
            (&args.document_id, Some(&args.view_id))
        }
        Command::ExportDrawing(args) => {
            ensure!(
                validation::absolute_file(&args.path, &["svg", "pdf"]),
                "use an absolute .svg or .pdf path"
            );
            (&args.document_id, Some(&args.page_id))
        }
        _ => return Ok(()),
    };
    ensure!(
        valid_id(document) && target.is_none_or(|id| valid_id(id)),
        "use nonempty document and drawing IDs"
    );
    Ok(())
}
