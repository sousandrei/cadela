use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::validation::valid_id;

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Lead {
    #[serde(skip_serializing_if = "Option::is_none")]
    in_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    out_mm: Option<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Tabs {
    width_mm: f64,
    height_mm: f64,
    #[schemars(
        length(min = 1, max = 16),
        description = "XY positions on the final cutter centerline in setup coordinates."
    )]
    positions_xy_mm: Vec<[f64; 2]>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum BoneStyle {
    Dogbone,
    TboneHorizontal,
    TboneVertical,
    TboneLongEdge,
    TboneShortEdge,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Side {
    Left,
    Right,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Dogbone {
    style: BoneStyle,
    #[serde(skip_serializing_if = "Option::is_none")]
    side: Option<Side>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Array {
    #[schemars(
        range(min = 2, max = 64),
        description = "Total occurrences including the original path."
    )]
    count: u8,
    #[schemars(description = "XY step between each occurrence, in setup millimeters.")]
    step_xy_mm: [f64; 2],
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum MirrorAxis {
    X,
    Y,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Mirror {
    #[schemars(description = "Coordinate to reflect about the supplied center line.")]
    axis: MirrorAxis,
    center_mm: f64,
    #[serde(default)]
    keep_original: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct ProbeMap {
    #[schemars(
        length(min = 2, max = 32),
        description = "Increasing probe grid X coordinates in millimeters."
    )]
    x_mm: Vec<f64>,
    #[schemars(
        length(min = 2, max = 32),
        description = "Increasing probe grid Y coordinates in millimeters."
    )]
    y_mm: Vec<f64>,
    #[schemars(
        length(min = 4, max = 1024),
        description = "Measured Z offsets from the nominal surface, row-major with X varying fastest."
    )]
    offsets_mm: Vec<f64>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct DragKnife {
    #[schemars(range(min = 0.01, max = 10))]
    blade_offset_mm: f64,
    #[schemars(range(min = 0.01, max = 10))]
    pivot_lift_mm: f64,
    #[schemars(range(min = 1, max = 179))]
    corner_angle_deg: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetCamDressups {
    pub(super) document_id: String,
    pub(super) job_id: String,
    operation_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 0.1, max = 89.9))]
    ramp_angle_deg: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    lead: Option<Lead>,
    #[serde(skip_serializing_if = "Option::is_none")]
    tabs: Option<Tabs>,
    #[serde(skip_serializing_if = "Option::is_none")]
    dogbone: Option<Dogbone>,
    #[serde(skip_serializing_if = "Option::is_none")]
    array: Option<Array>,
    #[serde(skip_serializing_if = "Option::is_none")]
    mirror: Option<Mirror>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Solid object whose outline limits the final tool-center path.")]
    boundary_object_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        range(min = 0.1, max = 1000),
        description = "Distance between individual plunges along the contour in millimeters."
    )]
    plunge_step_mm: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    probe_map: Option<ProbeMap>,
    #[serde(skip_serializing_if = "Option::is_none")]
    drag_knife: Option<DragKnife>,
}

impl SetCamDressups {
    pub(super) fn validate(&self) -> Result<()> {
        ensure!(valid_id(&self.operation_id), "use a valid CAM operation ID");
        if let Some(knife) = &self.drag_knife {
            ensure!(
                (0.01..=10.0).contains(&knife.blade_offset_mm)
                    && (0.01..=10.0).contains(&knife.pivot_lift_mm)
                    && (1.0..=179.0).contains(&knife.corner_angle_deg),
                "use blade offset and pivot lift from 0.01 to 10 mm and a corner angle from 1 to 179 degrees"
            );
            ensure!(
                self.ramp_angle_deg.is_none()
                    && self.lead.is_none()
                    && self.tabs.is_none()
                    && self.dogbone.is_none()
                    && self.array.is_none()
                    && self.mirror.is_none()
                    && self.boundary_object_id.is_none()
                    && self.plunge_step_mm.is_none()
                    && self.probe_map.is_none(),
                "configure the drag knife without other dress-ups"
            );
        }
        ensure!(
            self.ramp_angle_deg
                .is_none_or(|angle| (0.1..=89.9).contains(&angle)),
            "use a ramp angle from 0.1 to 89.9 degrees"
        );
        if let Some(lead) = &self.lead {
            ensure!(
                (lead.in_mm.is_some() || lead.out_mm.is_some())
                    && lead.in_mm.is_none_or(positive_length)
                    && lead.out_mm.is_none_or(positive_length),
                "use at least one positive lead distance"
            );
        }
        if let Some(tabs) = &self.tabs {
            let mut seen = HashSet::new();
            ensure!(
                positive_length(tabs.width_mm)
                    && positive_length(tabs.height_mm)
                    && (1..=16).contains(&tabs.positions_xy_mm.len())
                    && tabs.positions_xy_mm.iter().all(|[x, y]| {
                        x.abs() <= 1e6
                            && y.abs() <= 1e6
                            && seen.insert((
                                if *x == 0.0 { 0 } else { x.to_bits() },
                                if *y == 0.0 { 0 } else { y.to_bits() },
                            ))
                    }),
                "use positive tab dimensions and up to 16 distinct finite positions"
            );
        }
        if let Some(array) = &self.array {
            let [x, y] = array.step_xy_mm;
            ensure!(
                (2..=64).contains(&array.count)
                    && x.abs() <= 1e6
                    && y.abs() <= 1e6
                    && x.hypot(y) > 1e-5,
                "use 2 to 64 array occurrences and a nonzero finite XY step"
            );
        }
        ensure!(
            self.mirror
                .as_ref()
                .is_none_or(|mirror| mirror.center_mm.abs() <= 1e6),
            "use a finite mirror center"
        );
        ensure!(
            self.boundary_object_id.as_deref().is_none_or(valid_id),
            "use a valid boundary object ID"
        );
        ensure!(
            self.plunge_step_mm
                .is_none_or(|step| (0.1..=1000.0).contains(&step)),
            "use a plunge step from 0.1 to 1000 mm"
        );
        if let Some(map) = &self.probe_map {
            let axis = |values: &[f64]| {
                (2..=32).contains(&values.len())
                    && values.iter().all(|value| value.abs() <= 1e6)
                    && values.windows(2).all(|pair| pair[1] - pair[0] > 1e-5)
            };
            ensure!(
                axis(&map.x_mm)
                    && axis(&map.y_mm)
                    && map.offsets_mm.len() == map.x_mm.len() * map.y_mm.len()
                    && map.offsets_mm.iter().all(|value| value.abs() <= 25.0),
                "use increasing probe coordinates and a complete grid of Z offsets within ±25 mm"
            );
        }
        Ok(())
    }
}

fn positive_length(value: f64) -> bool {
    value > 0.0 && value <= 1e6
}
