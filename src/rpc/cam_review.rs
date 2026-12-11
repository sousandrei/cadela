use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Travel {
    #[schemars(description = "Minimum machine X, Y, Z in millimeters.")]
    minimum_mm: [f64; 3],
    #[schemars(description = "Maximum machine X, Y, Z in millimeters.")]
    maximum_mm: [f64; 3],
    #[schemars(
        description = "Machine X, Y, Z of this setup's G54–G59 zero. Use the actual machine offset, not the CAD origin."
    )]
    work_origin_machine_mm: [f64; 3],
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Holder {
    diameter_mm: f64,
    length_mm: f64,
    #[schemars(description = "Distance from the cutter tip to the lower face of the holder.")]
    tip_to_holder_mm: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReviewCamJob {
    pub(super) document_id: String,
    pub(super) job_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    travel: Option<Travel>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Optional cylindrical holder envelope applied to each reviewed tool."
    )]
    holder: Option<Holder>,
}

impl ReviewCamJob {
    pub(super) fn validate(&self) -> Result<()> {
        if let Some(travel) = &self.travel {
            ensure!(
                travel
                    .minimum_mm
                    .into_iter()
                    .zip(travel.maximum_mm)
                    .all(|(min, max)| { min.abs() <= 1e9 && max.abs() <= 1e9 && min < max })
                    && travel
                        .work_origin_machine_mm
                        .iter()
                        .all(|value| value.abs() <= 1e9),
                "use finite machine coordinates and an increasing travel range on every axis"
            );
        }
        if let Some(holder) = &self.holder {
            ensure!(
                [
                    holder.diameter_mm,
                    holder.length_mm,
                    holder.tip_to_holder_mm
                ]
                .into_iter()
                .all(|value| (0.01..=1000.0).contains(&value)),
                "use finite holder dimensions between 0.01 and 1000 mm"
            );
        }
        Ok(())
    }
}
