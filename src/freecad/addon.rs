use std::{
    fs::{self, File, OpenOptions, TryLockError},
    io::ErrorKind,
    path::{Path, PathBuf},
    time::Duration,
};

use anyhow::{Context, Result, bail, ensure};
use serde::Serialize;
use tempfile::tempdir_in;
use tokio::time::{Instant, sleep};
use uuid::Uuid;

const MARKER: &str = ".cadela-installation";
const FILES: &[(&str, &[u8])] = &[
    (
        "freecad/cadela/specialty_design.py",
        include_bytes!("../../addon/freecad/cadela/specialty_design.py"),
    ),
    (
        "freecad/cadela/protocol/part_design_specialty.py",
        include_bytes!("../../addon/freecad/cadela/protocol/part_design_specialty.py"),
    ),
    (
        "freecad/cadela/feature_options.py",
        include_bytes!("../../addon/freecad/cadela/feature_options.py"),
    ),
    (
        "freecad/cadela/body.py",
        include_bytes!("../../addon/freecad/cadela/body.py"),
    ),
    (
        "freecad/cadela/protocol/body.py",
        include_bytes!("../../addon/freecad/cadela/protocol/body.py"),
    ),
    (
        "freecad/cadela/assembly_simulation.py",
        include_bytes!("../../addon/freecad/cadela/assembly_simulation.py"),
    ),
    (
        "freecad/cadela/assembly_workflows.py",
        include_bytes!("../../addon/freecad/cadela/assembly_workflows.py"),
    ),
    (
        "freecad/cadela/protocol/assembly_workflows.py",
        include_bytes!("../../addon/freecad/cadela/protocol/assembly_workflows.py"),
    ),
    (
        "freecad/cadela/techdraw.py",
        include_bytes!("../../addon/freecad/cadela/techdraw.py"),
    ),
    (
        "freecad/cadela/protocol/techdraw.py",
        include_bytes!("../../addon/freecad/cadela/protocol/techdraw.py"),
    ),
    (
        "freecad/cadela/material.py",
        include_bytes!("../../addon/freecad/cadela/material.py"),
    ),
    (
        "freecad/cadela/fem_meshing.py",
        include_bytes!("../../addon/freecad/cadela/fem_meshing.py"),
    ),
    (
        "freecad/cadela/fem_netgen_worker.py",
        include_bytes!("../../addon/freecad/cadela/fem_netgen_worker.py"),
    ),
    (
        "freecad/cadela/fem_mesh.py",
        include_bytes!("../../addon/freecad/cadela/fem_mesh.py"),
    ),
    (
        "freecad/cadela/protocol/fem_mesh.py",
        include_bytes!("../../addon/freecad/cadela/protocol/fem_mesh.py"),
    ),
    (
        "freecad/cadela/fem_results.py",
        include_bytes!("../../addon/freecad/cadela/fem_results.py"),
    ),
    (
        "freecad/cadela/fem_post.py",
        include_bytes!("../../addon/freecad/cadela/fem_post.py"),
    ),
    (
        "freecad/cadela/fem_post_data.py",
        include_bytes!("../../addon/freecad/cadela/fem_post_data.py"),
    ),
    (
        "freecad/cadela/protocol/fem_post.py",
        include_bytes!("../../addon/freecad/cadela/protocol/fem_post.py"),
    ),
    (
        "freecad/cadela/fem_frames.py",
        include_bytes!("../../addon/freecad/cadela/fem_frames.py"),
    ),
    (
        "freecad/cadela/fem_structural.py",
        include_bytes!("../../addon/freecad/cadela/fem_structural.py"),
    ),
    (
        "freecad/cadela/fem_studies.py",
        include_bytes!("../../addon/freecad/cadela/fem_studies.py"),
    ),
    (
        "freecad/cadela/fem_elmer.py",
        include_bytes!("../../addon/freecad/cadela/fem_elmer.py"),
    ),
    (
        "freecad/cadela/fem.py",
        include_bytes!("../../addon/freecad/cadela/fem.py"),
    ),
    (
        "freecad/cadela/fem_assembly.py",
        include_bytes!("../../addon/freecad/cadela/fem_assembly.py"),
    ),
    (
        "freecad/cadela/cam.py",
        include_bytes!("../../addon/freecad/cadela/cam.py"),
    ),
    (
        "freecad/cadela/cam_machine.py",
        include_bytes!("../../addon/freecad/cadela/cam_machine.py"),
    ),
    (
        "freecad/cadela/cam_rotary.py",
        include_bytes!("../../addon/freecad/cadela/cam_rotary.py"),
    ),
    (
        "freecad/cadela/cam_rotary_motion.py",
        include_bytes!("../../addon/freecad/cadela/cam_rotary_motion.py"),
    ),
    (
        "freecad/cadela/cam_rotary_surface.py",
        include_bytes!("../../addon/freecad/cadela/cam_rotary_surface.py"),
    ),
    (
        "freecad/cadela/protocol/cam_machine.py",
        include_bytes!("../../addon/freecad/cadela/protocol/cam_machine.py"),
    ),
    (
        "freecad/cadela/cam_post.py",
        include_bytes!("../../addon/freecad/cadela/cam_post.py"),
    ),
    (
        "freecad/cadela/cam_3d.py",
        include_bytes!("../../addon/freecad/cadela/cam_3d.py"),
    ),
    (
        "freecad/cadela/cam_dressup.py",
        include_bytes!("../../addon/freecad/cadela/cam_dressup.py"),
    ),
    (
        "freecad/cadela/cam_drag_knife.py",
        include_bytes!("../../addon/freecad/cadela/cam_drag_knife.py"),
    ),
    (
        "freecad/cadela/cam_revision.py",
        include_bytes!("../../addon/freecad/cadela/cam_revision.py"),
    ),
    (
        "freecad/cadela/cam_review.py",
        include_bytes!("../../addon/freecad/cadela/cam_review.py"),
    ),
    (
        "freecad/cadela/protocol/cam_review.py",
        include_bytes!("../../addon/freecad/cadela/protocol/cam_review.py"),
    ),
    (
        "freecad/cadela/protocol/cam_dressup.py",
        include_bytes!("../../addon/freecad/cadela/protocol/cam_dressup.py"),
    ),
    (
        "freecad/cadela/cam_stock.py",
        include_bytes!("../../addon/freecad/cadela/cam_stock.py"),
    ),
    (
        "freecad/cadela/cam_probe_map.py",
        include_bytes!("../../addon/freecad/cadela/cam_probe_map.py"),
    ),
    (
        "freecad/cadela/cam_library.py",
        include_bytes!("../../addon/freecad/cadela/cam_library.py"),
    ),
    (
        "freecad/cadela/protocol/cam.py",
        include_bytes!("../../addon/freecad/cadela/protocol/cam.py"),
    ),
    (
        "freecad/cadela/protocol/fem.py",
        include_bytes!("../../addon/freecad/cadela/protocol/fem.py"),
    ),
    (
        "freecad/cadela/protocol/material.py",
        include_bytes!("../../addon/freecad/cadela/protocol/material.py"),
    ),
    (
        "freecad/cadela/spreadsheet.py",
        include_bytes!("../../addon/freecad/cadela/spreadsheet.py"),
    ),
    (
        "freecad/cadela/protocol/spreadsheet.py",
        include_bytes!("../../addon/freecad/cadela/protocol/spreadsheet.py"),
    ),
    (
        "freecad/cadela/advanced_design.py",
        include_bytes!("../../addon/freecad/cadela/advanced_design.py"),
    ),
    (
        "freecad/cadela/protocol/advanced_design.py",
        include_bytes!("../../addon/freecad/cadela/protocol/advanced_design.py"),
    ),
    (
        "freecad/cadela/assembly.py",
        include_bytes!("../../addon/freecad/cadela/assembly.py"),
    ),
    (
        "freecad/cadela/protocol/assembly.py",
        include_bytes!("../../addon/freecad/cadela/protocol/assembly.py"),
    ),
    (
        "freecad/cadela/part.py",
        include_bytes!("../../addon/freecad/cadela/part.py"),
    ),
    (
        "freecad/cadela/protocol/part.py",
        include_bytes!("../../addon/freecad/cadela/protocol/part.py"),
    ),
    (
        "freecad/cadela/mechanical.py",
        include_bytes!("../../addon/freecad/cadela/mechanical.py"),
    ),
    (
        "freecad/cadela/protocol/mechanical.py",
        include_bytes!("../../addon/freecad/cadela/protocol/mechanical.py"),
    ),
    ("package.xml", include_bytes!("../../addon/package.xml")),
    ("LICENSE", include_bytes!("../../LICENSE")),
    (
        "freecad/cadela/__init__.py",
        include_bytes!("../../addon/freecad/cadela/__init__.py"),
    ),
    (
        "freecad/cadela/init_gui.py",
        include_bytes!("../../addon/freecad/cadela/init_gui.py"),
    ),
    (
        "freecad/cadela/components.py",
        include_bytes!("../../addon/freecad/cadela/components.py"),
    ),
    (
        "freecad/cadela/protocol/components.py",
        include_bytes!("../../addon/freecad/cadela/protocol/components.py"),
    ),
    (
        "freecad/cadela/bridge.py",
        include_bytes!("../../addon/freecad/cadela/bridge.py"),
    ),
    (
        "freecad/cadela/protocol/__init__.py",
        include_bytes!("../../addon/freecad/cadela/protocol/__init__.py"),
    ),
    (
        "freecad/cadela/protocol/arguments.py",
        include_bytes!("../../addon/freecad/cadela/protocol/arguments.py"),
    ),
    (
        "freecad/cadela/protocol/scripting.py",
        include_bytes!("../../addon/freecad/cadela/protocol/scripting.py"),
    ),
    (
        "freecad/cadela/protocol/documents.py",
        include_bytes!("../../addon/freecad/cadela/protocol/documents.py"),
    ),
    (
        "freecad/cadela/protocol/measurement.py",
        include_bytes!("../../addon/freecad/cadela/protocol/measurement.py"),
    ),
    (
        "freecad/cadela/protocol/objects.py",
        include_bytes!("../../addon/freecad/cadela/protocol/objects.py"),
    ),
    (
        "freecad/cadela/protocol/part_design.py",
        include_bytes!("../../addon/freecad/cadela/protocol/part_design.py"),
    ),
    (
        "freecad/cadela/protocol/sketcher.py",
        include_bytes!("../../addon/freecad/cadela/protocol/sketcher.py"),
    ),
    (
        "freecad/cadela/protocol/viewport.py",
        include_bytes!("../../addon/freecad/cadela/protocol/viewport.py"),
    ),
    (
        "freecad/cadela/native.py",
        include_bytes!("../../addon/freecad/cadela/native.py"),
    ),
    (
        "freecad/cadela/objects.py",
        include_bytes!("../../addon/freecad/cadela/objects.py"),
    ),
    (
        "freecad/cadela/measurement.py",
        include_bytes!("../../addon/freecad/cadela/measurement.py"),
    ),
    (
        "freecad/cadela/sketcher.py",
        include_bytes!("../../addon/freecad/cadela/sketcher.py"),
    ),
    (
        "freecad/cadela/model.py",
        include_bytes!("../../addon/freecad/cadela/model.py"),
    ),
    (
        "freecad/cadela/scripting.py",
        include_bytes!("../../addon/freecad/cadela/scripting.py"),
    ),
    (
        "freecad/cadela/properties.py",
        include_bytes!("../../addon/freecad/cadela/properties.py"),
    ),
    (
        "freecad/cadela/protocol/interchange.py",
        include_bytes!("../../addon/freecad/cadela/protocol/interchange.py"),
    ),
    (
        "freecad/cadela/interchange.py",
        include_bytes!("../../addon/freecad/cadela/interchange.py"),
    ),
    (
        "freecad/cadela/document_files.py",
        include_bytes!("../../addon/freecad/cadela/document_files.py"),
    ),
    (
        "freecad/cadela/view.py",
        include_bytes!("../../addon/freecad/cadela/view.py"),
    ),
    (
        "freecad/cadela/part_design.py",
        include_bytes!("../../addon/freecad/cadela/part_design.py"),
    ),
];

#[derive(Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum State {
    Missing,
    Disabled,
    Installed,
    UpdateAvailable,
    Unmanaged,
}

pub(super) struct Addon {
    pub(super) root: PathBuf,
    pub(super) runtime: PathBuf,
}

impl Addon {
    pub(super) fn new(profile: &Path) -> Self {
        Self {
            root: profile.join("Mod").join("Cadela"),
            runtime: profile.join("Cadela"),
        }
    }

    fn disabled(&self) -> PathBuf {
        self.runtime.join("disabled")
    }

    pub(super) fn generation(&self) -> Option<String> {
        let value = fs::read_to_string(self.root.join(MARKER)).ok()?;
        Uuid::parse_str(value.strip_prefix("cadela:")?).ok()?;
        Some(value)
    }

    pub(super) fn state(&self) -> Result<State> {
        let metadata = match self.root.symlink_metadata() {
            Ok(metadata) => metadata,
            Err(error) if error.kind() == ErrorKind::NotFound => {
                return Ok(if self.disabled().try_exists()? {
                    State::Disabled
                } else {
                    State::Missing
                });
            }
            Err(error) => return Err(error.into()),
        };
        if !metadata.is_dir() || metadata.is_symlink() || self.generation().is_none() {
            return Ok(State::Unmanaged);
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if metadata.file_attributes() & 0x400 != 0 {
                return Ok(State::Unmanaged);
            }
        }
        Ok(
            if FILES.iter().all(|(name, bytes)| {
                fs::read(self.root.join(name)).is_ok_and(|content| content == *bytes)
            }) {
                State::Installed
            } else {
                State::UpdateAvailable
            },
        )
    }

    pub(super) async fn lock(&self) -> Result<File> {
        let mut builder = fs::DirBuilder::new();
        builder.recursive(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.create(&self.runtime)?;
        let lock = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(false)
            .open(self.runtime.join("lifecycle.lock"))?;
        let deadline = Instant::now() + Duration::from_secs(30);
        loop {
            match lock.try_lock() {
                Ok(()) => return Ok(lock),
                Err(TryLockError::WouldBlock) => {
                    ensure!(
                        Instant::now() < deadline,
                        "Another Cadela operation is still in progress"
                    );
                    sleep(Duration::from_millis(100)).await;
                }
                Err(TryLockError::Error(error)) => return Err(error.into()),
            }
        }
    }

    pub(super) fn install(&self) -> Result<bool> {
        let state = self.state()?;
        match state {
            State::Installed => return Ok(false),
            State::Unmanaged => bail!(
                "Cadela did not install {} and cannot replace it",
                self.root.display()
            ),
            _ => {}
        }
        let modules = self
            .root
            .parent()
            .context("Missing FreeCAD module directory")?;
        fs::create_dir_all(modules)?;
        let stage = tempdir_in(modules)?;
        let next = stage.path().join("next");
        for &(name, bytes) in FILES {
            let file = next.join(name);
            fs::create_dir_all(file.parent().context("Missing add-on file parent")?)?;
            fs::write(file, bytes)?;
        }
        fs::write(next.join(MARKER), format!("cadela:{}", Uuid::new_v4()))?;

        let backup = stage.path().join("previous");
        if state == State::UpdateAvailable {
            fs::rename(&self.root, &backup)?;
        }
        if let Err(error) = fs::rename(next, &self.root) {
            if state == State::UpdateAvailable && fs::rename(&backup, &self.root).is_err() {
                let recovery = stage.keep();
                bail!(
                    "Could not install Cadela: {error}. Previous installation: {}",
                    recovery.join("previous").display()
                );
            }
            return Err(error.into());
        }
        remove_if_present(self.disabled())?;
        Ok(true)
    }

    pub(super) fn uninstall(&self) -> Result<bool> {
        let state = self.state()?;
        ensure!(
            state != State::Unmanaged,
            "Cadela did not install {} and cannot remove it",
            self.root.display()
        );
        if !matches!(state, State::Installed | State::UpdateAvailable) {
            self.disable()?;
            return Ok(false);
        }
        let modules = self
            .root
            .parent()
            .context("Missing FreeCAD module directory")?;
        let stage = tempdir_in(modules)?;
        let newly_disabled = self.disable()?;
        if let Err(error) = fs::rename(&self.root, stage.path().join("previous")) {
            if newly_disabled {
                remove_if_present(self.disabled())?;
            }
            return Err(error.into());
        }
        Ok(true)
    }

    fn disable(&self) -> Result<bool> {
        match File::create_new(self.disabled()) {
            Ok(_) => Ok(true),
            Err(error) if error.kind() == ErrorKind::AlreadyExists => Ok(false),
            Err(error) => Err(error.into()),
        }
    }
}

fn remove_if_present(path: PathBuf) -> Result<()> {
    match fs::remove_file(path) {
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
        result => Ok(result?),
    }
}
