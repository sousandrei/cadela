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
}

impl SetCamDressups {
    pub(super) fn validate(&self) -> Result<()> {
        ensure!(valid_id(&self.operation_id), "use a valid CAM operation ID");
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
        Ok(())
    }
}

fn positive_length(value: f64) -> bool {
    value > 0.0 && value <= 1e6
}
