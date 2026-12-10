use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{element, positive};
use crate::rpc::{Rotation, Translation, validation::valid_id};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum BeamSection {
    Rectangular {
        width_mm: f64,
        height_mm: f64,
    },
    Circular {
        diameter_mm: f64,
    },
    Elliptical {
        axis1_mm: f64,
        axis2_mm: f64,
    },
    Pipe {
        diameter_mm: f64,
        thickness_mm: f64,
    },
    Box {
        width_mm: f64,
        height_mm: f64,
        thickness_mm: f64,
    },
}

#[derive(Clone, Copy, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub(super) enum SurfaceModel {
    Shell,
    PlaneStress,
    PlaneStrain,
    Axisymmetric,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum StructuralGeometry {
    Beam {
        section: BeamSection,
        #[serde(default)]
        rotation_deg: f64,
    },
    Truss {
        area_mm2: f64,
    },
    Surface {
        model: SurfaceModel,
        thickness_mm: f64,
    },
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum MechanicalCondition {
    Gravity {
        acceleration_m_per_s2: f64,
        direction: Translation,
    },
    Centrifugal {
        frequency_hz: f64,
        axis_object_id: String,
        axis_edge: String,
    },
    RectangularTransform {
        element: String,
        rotation_deg: Rotation,
    },
    CylindricalTransform {
        element: String,
        origin_mm: Translation,
        axis: Translation,
    },
    RigidBodyLoad {
        element: String,
        reference_point_mm: Translation,
        force_n: Translation,
        moment_n_mm: Translation,
    },
    SectionOutput {
        #[schemars(
            description = "Solid face on which to integrate force, moment about the origin, and area."
        )]
        element: String,
    },
    CyclicSymmetry {
        dependent_face: String,
        independent_face: String,
        origin_mm: Translation,
        axis: Translation,
        #[schemars(range(min = 2, max = 360))]
        sectors: u32,
        tolerance_mm: f64,
    },
    Spring {
        face: String,
        #[schemars(
            extend("exclusiveMinimum" = 0),
            description = "Normal traction per unit displacement in N/m³, integrated over the face."
        )]
        normal_stiffness_n_m3: f64,
    },
}

pub(super) fn validate_mechanical_conditions(
    conditions: &[MechanicalCondition],
    geometry: Option<&StructuralGeometry>,
    elmer: bool,
) -> Result<bool> {
    ensure!(
        conditions.len() <= 32,
        "use at most 32 additional mechanical conditions"
    );
    let vector = |value: &Translation| [value.x, value.y, value.z];
    let finite = |value: &Translation| vector(value).into_iter().all(f64::is_finite);
    let direction = |value: &Translation| {
        let length = value.x.hypot(value.y).hypot(value.z);
        length.is_finite() && length > 0.0
    };
    let valid_target =
        |name| element(name, "Vertex") || element(name, "Edge") || element(name, "Face");
    let mut gravity = false;
    let mut additional_load = false;
    let mut transforms = HashSet::new();
    let mut springs = HashSet::new();
    for condition in conditions {
        match condition {
            MechanicalCondition::Gravity {
                acceleration_m_per_s2,
                direction: axis,
            } => {
                ensure!(
                    !gravity
                        && positive(*acceleration_m_per_s2)
                        && (acceleration_m_per_s2 * 1000.0).is_finite()
                        && direction(axis),
                    "use one positive gravity acceleration and a finite nonzero direction"
                );
                gravity = true;
                additional_load = true;
            }
            MechanicalCondition::Centrifugal {
                frequency_hz,
                axis_object_id,
                axis_edge,
            } => {
                ensure!(
                    geometry.is_none()
                        && positive(*frequency_hz)
                        && (std::f64::consts::TAU * frequency_hz).powi(2).is_finite()
                        && valid_id(axis_object_id)
                        && element(axis_edge, "Edge"),
                    "use a solid analysis, positive finite angular speed, and a straight axis edge for centrifugal loading"
                );
                additional_load = true;
            }
            MechanicalCondition::RectangularTransform {
                element: target,
                rotation_deg,
            } => {
                ensure!(
                    valid_target(target)
                        && transforms.insert(target)
                        && [rotation_deg.yaw, rotation_deg.pitch, rotation_deg.roll]
                            .into_iter()
                            .all(f64::is_finite),
                    "use one local transform per numbered subelement and finite Euler angles"
                );
            }
            MechanicalCondition::CylindricalTransform {
                element: target,
                origin_mm,
                axis,
            } => {
                ensure!(
                    valid_target(target)
                        && transforms.insert(target)
                        && finite(origin_mm)
                        && direction(axis),
                    "use one local transform per numbered subelement and a finite point and nonzero cylindrical axis"
                );
            }
            MechanicalCondition::RigidBodyLoad {
                element: target,
                reference_point_mm,
                force_n,
                moment_n_mm,
            } => {
                ensure!(
                    geometry.is_none()
                        && (element(target, "Edge") || element(target, "Face"))
                        && finite(reference_point_mm)
                        && finite(force_n)
                        && finite(moment_n_mm)
                        && vector(force_n)
                            .into_iter()
                            .chain(vector(moment_n_mm))
                            .any(|value| value != 0.0),
                    "use a solid analysis, edge or face, finite reference point, and nonzero force or moment for a rigid body load"
                );
                additional_load = true;
            }
            MechanicalCondition::SectionOutput { element: target } => ensure!(
                geometry.is_none() && element(target, "Face"),
                "use a numbered solid face for section output"
            ),
            MechanicalCondition::CyclicSymmetry {
                dependent_face,
                independent_face,
                origin_mm,
                axis,
                sectors,
                tolerance_mm,
            } => ensure!(
                geometry.is_none()
                    && element(dependent_face, "Face")
                    && element(independent_face, "Face")
                    && independent_face != dependent_face
                    && finite(origin_mm)
                    && direction(axis)
                    && (2..=360).contains(sectors)
                    && positive(*tolerance_mm),
                "use two distinct solid faces, a finite axis, 2 to 360 sectors and a positive tolerance"
            ),
            MechanicalCondition::Spring {
                face,
                normal_stiffness_n_m3,
            } => ensure!(
                elmer
                    && element(face, "Face")
                    && springs.insert(face)
                    && positive(*normal_stiffness_n_m3),
                "use Elmer with one positive normal spring stiffness per numbered face"
            ),
        }
    }
    Ok(additional_load)
}

pub(super) fn validate_structural_geometry(geometry: &StructuralGeometry) -> Result<()> {
    match geometry {
        StructuralGeometry::Beam {
            section,
            rotation_deg,
        } => {
            ensure!(rotation_deg.is_finite(), "use a finite beam rotation");
            let valid = match *section {
                BeamSection::Rectangular {
                    width_mm,
                    height_mm,
                } => positive(width_mm) && positive(height_mm),
                BeamSection::Circular { diameter_mm } => positive(diameter_mm),
                BeamSection::Elliptical { axis1_mm, axis2_mm } => {
                    positive(axis1_mm) && positive(axis2_mm)
                }
                BeamSection::Pipe {
                    diameter_mm,
                    thickness_mm,
                } => {
                    positive(diameter_mm)
                        && positive(thickness_mm)
                        && thickness_mm < diameter_mm / 2.0
                }
                BeamSection::Box {
                    width_mm,
                    height_mm,
                    thickness_mm,
                } => {
                    positive(width_mm)
                        && positive(height_mm)
                        && positive(thickness_mm)
                        && thickness_mm < width_mm.min(height_mm) / 2.0
                }
            };
            ensure!(
                valid,
                "use positive section dimensions and a nonzero hollow interior"
            );
        }
        StructuralGeometry::Truss { area_mm2 } => {
            ensure!(positive(*area_mm2), "use a positive truss area")
        }
        StructuralGeometry::Surface { thickness_mm, .. } => {
            ensure!(positive(*thickness_mm), "use a positive surface thickness")
        }
    }
    Ok(())
}
