use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{element, positive};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum Study {
    Modal {
        #[schemars(range(min = 1, max = 20))]
        modes: u8,
    },
    Buckling {
        #[schemars(range(min = 1, max = 20))]
        modes: u8,
    },
    Thermal {
        material: ThermalMaterial,
        initial_temperature_k: f64,
        #[schemars(length(min = 1, max = 32))]
        conditions: Vec<ThermalCondition>,
        #[serde(default)]
        coupling: Coupling,
        #[serde(skip_serializing_if = "Option::is_none")]
        transient: Option<Increments>,
    },
    Nonlinear {
        #[serde(default)]
        geometric_nonlinearity: bool,
        #[serde(skip_serializing_if = "Option::is_none")]
        plasticity: Option<Plasticity>,
        increments: Increments,
    },
}

#[derive(Clone, Copy, Default, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub(super) enum Coupling {
    #[default]
    HeatTransfer,
    Coupled,
    Uncoupled,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct ThermalMaterial {
    conductivity_w_m_k: f64,
    specific_heat_j_kg_k: f64,
    expansion_per_k: f64,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum ThermalCondition {
    Temperature {
        face: String,
        temperature_k: f64,
    },
    Flux {
        face: String,
        inward_w_m2: f64,
    },
    Convection {
        face: String,
        ambient_temperature_k: f64,
        coefficient_w_m2_k: f64,
    },
    Radiation {
        face: String,
        ambient_temperature_k: f64,
        emissivity: f64,
    },
    BodyHeat {
        total_power_w: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct Increments {
    duration_s: f64,
    initial_increment_s: f64,
    min_increment_s: f64,
    max_increment_s: f64,
    #[schemars(range(min = 1, max = 2000))]
    max_increments: u16,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Hardening {
    Isotropic,
    Kinematic,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(super) struct Plasticity {
    hardening: Hardening,
    #[schemars(length(min = 2, max = 64))]
    points: Vec<YieldPoint>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct YieldPoint {
    stress_mpa: f64,
    plastic_strain: f64,
}

impl Study {
    pub(super) fn validate(&self) -> Result<()> {
        match self {
            Self::Modal { modes } | Self::Buckling { modes } => {
                ensure!((1..=20).contains(modes), "request 1 to 20 modes")
            }
            Self::Thermal {
                material,
                initial_temperature_k,
                conditions,
                transient,
                ..
            } => {
                ensure!(
                    positive(*initial_temperature_k)
                        && positive(material.conductivity_w_m_k)
                        && positive(material.specific_heat_j_kg_k)
                        && material.expansion_per_k.is_finite(),
                    "use positive absolute temperature, conductivity and heat capacity and a finite expansion coefficient"
                );
                if let Some(increments) = transient {
                    increments.validate()?;
                }
                validate_thermal_conditions(conditions, transient.is_some())?;
            }
            Self::Nonlinear {
                geometric_nonlinearity,
                plasticity,
                increments,
            } => {
                ensure!(
                    *geometric_nonlinearity || plasticity.is_some(),
                    "enable geometric nonlinearity or supply a plasticity curve"
                );
                increments.validate()?;
                if let Some(curve) = plasticity {
                    ensure!(
                        (2..=64).contains(&curve.points.len())
                            && curve.points[0].plastic_strain == 0.0
                            && curve.points.iter().all(|point| positive(point.stress_mpa))
                            && curve.points.windows(2).all(|pair| {
                                pair[1].plastic_strain.is_finite()
                                    && pair[1].plastic_strain > pair[0].plastic_strain
                                    && pair[1].stress_mpa >= pair[0].stress_mpa
                            }),
                        "use 2 to 64 yield points with increasing plastic strain starting at zero and nondecreasing positive stress"
                    );
                }
            }
        }
        Ok(())
    }
}

impl Increments {
    fn validate(&self) -> Result<()> {
        ensure!(
            positive(self.min_increment_s)
                && self.min_increment_s <= self.initial_increment_s
                && self.initial_increment_s <= self.max_increment_s
                && self.max_increment_s <= self.duration_s
                && self.duration_s.is_finite()
                && (1..=2000).contains(&self.max_increments),
            "use ordered positive minimum, initial and maximum increments within a finite duration and 1 to 2000 increments"
        );
        Ok(())
    }
}

fn validate_thermal_conditions(conditions: &[ThermalCondition], transient: bool) -> Result<()> {
    ensure!(
        (1..=32).contains(&conditions.len()),
        "use 1 to 32 thermal conditions"
    );
    let mut temperatures = HashSet::new();
    let mut sink = false;
    let mut body_heat = false;
    for condition in conditions {
        let face = match condition {
            ThermalCondition::Temperature {
                face,
                temperature_k,
            } => {
                ensure!(
                    positive(*temperature_k) && temperatures.insert(face),
                    "use one positive prescribed temperature per face"
                );
                sink = true;
                face
            }
            ThermalCondition::Flux { face, inward_w_m2 } => {
                ensure!(
                    inward_w_m2.is_finite() && *inward_w_m2 != 0.0,
                    "use a finite nonzero inward or outward heat flux"
                );
                face
            }
            ThermalCondition::Convection {
                face,
                ambient_temperature_k,
                coefficient_w_m2_k,
            } => {
                ensure!(
                    positive(*ambient_temperature_k) && positive(*coefficient_w_m2_k),
                    "use positive ambient temperature and film coefficient"
                );
                sink = true;
                face
            }
            ThermalCondition::Radiation {
                face,
                ambient_temperature_k,
                emissivity,
            } => {
                ensure!(
                    positive(*ambient_temperature_k) && positive(*emissivity) && *emissivity <= 1.0,
                    "use positive ambient temperature and emissivity greater than zero and at most one"
                );
                sink = true;
                face
            }
            ThermalCondition::BodyHeat { total_power_w } => {
                ensure!(
                    !body_heat && positive(*total_power_w),
                    "use one positive total body heat source"
                );
                body_heat = true;
                continue;
            }
        };
        ensure!(
            element(face, "Face"),
            "use a numbered face for the thermal condition"
        );
    }
    ensure!(
        transient || sink,
        "steady heat transfer requires a prescribed temperature, convection, or radiation"
    );
    Ok(())
}
