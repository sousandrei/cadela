use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{
    cam::Post,
    validation::{absolute_file, valid_id},
};

#[derive(Clone, Copy, Deserialize, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Toolhead {
    Spindle,
    DragKnife,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct MachineProfile {
    #[schemars(length(min = 1, max = 80))]
    label: String,
    postprocessor: Post,
    toolhead: Toolhead,
    minimum_mm: [f64; 3],
    maximum_mm: [f64; 3],
    #[serde(skip_serializing_if = "Option::is_none")]
    max_spindle_rpm: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    min_spindle_rpm: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 3, max = 6))]
    axis_precision: Option<u8>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(range(min = 3, max = 6))]
    feed_precision: Option<u8>,
    #[serde(skip_serializing_if = "Option::is_none")]
    tool_length_compensation: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    expand_drill_cycles: Option<bool>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetCamMachine {
    document_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    machine_id: Option<String>,
    profile: MachineProfile,
}

impl SetCamMachine {
    pub(crate) fn validate(&self) -> Result<()> {
        ensure!(
            valid_id(&self.document_id) && self.machine_id.as_deref().is_none_or(valid_id),
            "use valid CAM document and machine IDs"
        );
        let profile = &self.profile;
        ensure!(
            !profile.label.trim().is_empty()
                && profile.label.len() <= 80
                && profile.label.bytes().all(|byte| {
                    (b' '..=b'~').contains(&byte) && !matches!(byte, b'(' | b')' | b';')
                }),
            "use an ASCII machine label without NC comment delimiters"
        );
        ensure!(
            profile
                .minimum_mm
                .into_iter()
                .zip(profile.maximum_mm)
                .all(|(min, max)| { min.abs() <= 1e6 && max.abs() <= 1e6 && min < max }),
            "use increasing finite machine travel limits for XYZ"
        );
        ensure!(
            match profile.toolhead {
                Toolhead::Spindle => profile.max_spindle_rpm.is_some_and(|rpm| {
                    rpm > 0 && profile.min_spindle_rpm.is_none_or(|minimum| minimum <= rpm)
                }),
                Toolhead::DragKnife =>
                    profile.max_spindle_rpm.is_none()
                        && profile.min_spindle_rpm.is_none()
                        && profile.tool_length_compensation != Some(true),
            },
            "set increasing spindle RPM limits, or omit RPM and tool length compensation for a drag knife"
        );
        ensure!(
            profile
                .axis_precision
                .is_none_or(|value| (3..=6).contains(&value))
                && profile
                    .feed_precision
                    .is_none_or(|value| (3..=6).contains(&value)),
            "use 3 to 6 digits for axis and feed precision"
        );
        ensure!(
            !profile.postprocessor.is_drawing(),
            "select a machine controller, not a drawing format"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SelectCamMachine {
    document_id: String,
    job_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(
        description = "Machine profile from list_cam_machines. Omit to detach the current profile."
    )]
    machine_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Actual machine XYZ of the job's G54–G59 zero, in millimeters.")]
    work_origin_machine_mm: Option<[f64; 3]>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ListCamMachines {
    pub(super) document_id: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportCamMachine {
    document_id: String,
    machine_id: String,
    path: String,
}

impl ExportCamMachine {
    pub(super) fn validate(&self) -> Result<()> {
        ensure!(
            valid_id(&self.document_id)
                && valid_id(&self.machine_id)
                && absolute_file(&self.path, &["fcm"]),
            "use valid CAM IDs and an absolute .fcm destination"
        );
        Ok(())
    }
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImportCamMachine {
    document_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    path: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    native_name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    #[schemars(description = "Override a missing or unsuitable native spindle speed limit.")]
    max_spindle_rpm: Option<u32>,
}

impl ImportCamMachine {
    pub(super) fn validate(&self) -> Result<()> {
        ensure!(valid_id(&self.document_id), "use a valid CAM document ID");
        ensure!(
            match (&self.path, &self.native_name) {
                (Some(path), None) => absolute_file(path, &["fcm"]),
                (None, Some(name)) =>
                    !name.trim().is_empty()
                        && name.len() <= 160
                        && !name.chars().any(char::is_control),
                _ => false,
            } && self.max_spindle_rpm.is_none_or(|rpm| rpm > 0),
            "use one absolute .fcm path or native machine name, with an optional positive spindle limit"
        );
        Ok(())
    }
}

impl SelectCamMachine {
    pub(crate) fn validate(&self) -> Result<()> {
        ensure!(
            valid_id(&self.document_id) && valid_id(&self.job_id),
            "use valid CAM document and job IDs"
        );
        ensure!(
            match (&self.machine_id, self.work_origin_machine_mm) {
                (Some(id), Some(origin)) =>
                    valid_id(id) && origin.iter().all(|value| value.abs() <= 1e6),
                (None, None) => true,
                _ => false,
            },
            "select a machine profile and provide the actual work offset, or omit both to detach"
        );
        Ok(())
    }
}
