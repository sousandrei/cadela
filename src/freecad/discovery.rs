use std::{
    env, fs,
    path::{Path, PathBuf},
    process::Stdio,
    time::Duration,
};

use anyhow::{Context, Result, bail, ensure};
use sysinfo::{Pid, ProcessRefreshKind, ProcessesToUpdate, System, UpdateKind};
use tokio::{process::Command, time::timeout};

#[derive(Clone, Debug)]
pub(crate) struct Options {
    pub(crate) executable: Option<PathBuf>,
    pub(crate) profile: Option<PathBuf>,
    pub(crate) operations: crate::rpc::operations::Operations,
}

pub(super) fn executable(explicit: Option<&Path>) -> Result<Option<PathBuf>> {
    if let Some(path) = explicit {
        ensure!(
            path.is_file(),
            "FreeCAD executable does not exist: {}",
            path.display()
        );
        return Ok(Some(fs::canonicalize(path)?));
    }

    let names = if cfg!(windows) {
        &["FreeCAD.exe"][..]
    } else {
        &["FreeCAD", "freecad"][..]
    };
    if let Some(path) = env::var_os("PATH")
        .into_iter()
        .flat_map(|paths| env::split_paths(&paths).collect::<Vec<_>>())
        .flat_map(|dir| names.iter().map(move |name| dir.join(name)))
        .find(|path| path.is_file())
    {
        return Ok(Some(fs::canonicalize(path)?));
    }

    let mut candidates = Vec::new();
    if cfg!(windows) {
        for root in ["ProgramFiles", "ProgramW6432"]
            .into_iter()
            .filter_map(env::var_os)
        {
            for entry in fs::read_dir(root).into_iter().flatten().flatten() {
                if entry
                    .file_name()
                    .to_string_lossy()
                    .to_ascii_lowercase()
                    .starts_with("freecad")
                {
                    let executable = entry.path().join("bin").join("FreeCAD.exe");
                    if executable.is_file() {
                        candidates.push(fs::canonicalize(executable)?);
                    }
                }
            }
        }
    } else if cfg!(target_os = "macos") {
        let executable = PathBuf::from("/Applications/FreeCAD.app/Contents/MacOS/FreeCAD");
        if executable.is_file() {
            candidates.push(fs::canonicalize(executable)?);
        }
    }
    candidates.sort();
    candidates.dedup();
    ensure!(
        candidates.len() <= 1,
        "Multiple FreeCAD installations found. Set CADELA_FREECAD or use --freecad."
    );
    Ok(candidates.pop())
}

pub(super) async fn profile(options: &Options, executable: Option<&Path>) -> Result<PathBuf> {
    if let Some(profile) = &options.profile {
        return Ok(std::path::absolute(profile)?);
    }
    let executable =
        executable.context("FreeCAD was not found. Set CADELA_FREECAD or use --freecad.")?;
    let console = ["freecadcmd.exe", "freecadcmd", "freecad-cli", "FreeCADCmd"]
        .map(|name| executable.with_file_name(name))
        .into_iter()
        .find(|path| path.is_file());
    let console = console.context("FreeCAD's console executable was not found. Set CADELA_FREECAD_PROFILE or use --profile with the path from App.getUserAppDataDir().")?;
    let output = timeout(
        Duration::from_secs(5),
        Command::new(console)
            .args(["--get-config", "UserAppData"])
            .stdin(Stdio::null())
            .kill_on_drop(true)
            .output(),
    )
    .await
    .context("FreeCAD timed out while reporting its profile")??;
    ensure!(
        output.status.success(),
        "FreeCAD could not report its profile. Use --profile to select it."
    );
    let path = PathBuf::from(std::str::from_utf8(&output.stdout)?.trim());
    ensure!(
        path.is_absolute(),
        "FreeCAD returned an invalid profile path. Use --profile to select it."
    );
    Ok(path)
}

pub(super) async fn running(executable: &Path) -> Result<bool> {
    let executable = executable.to_path_buf();
    tokio::task::spawn_blocking(move || {
        let mut system = System::new().context("could not initialize process discovery")?;
        system.refresh_processes_specifics(
            ProcessesToUpdate::All,
            true,
            ProcessRefreshKind::nothing().with_exe(UpdateKind::Always),
        );
        Ok(system.processes().values().any(|process| {
            process.exe().is_some_and(|path| {
                path.file_name()
                    .zip(executable.file_name())
                    .is_some_and(|(a, b)| a.eq_ignore_ascii_case(b))
                    && fs::canonicalize(path).is_ok_and(|path| path == executable)
            })
        }))
    })
    .await?
}

pub(super) async fn pid_running(pid: u32) -> Result<bool> {
    tokio::task::spawn_blocking(move || {
        let pid = Pid::from_u32(pid);
        let mut system = System::new().context("could not initialize process discovery")?;
        system.refresh_processes_specifics(
            ProcessesToUpdate::Some(&[pid]),
            true,
            ProcessRefreshKind::nothing(),
        );
        Ok(system.process(pid).is_some())
    })
    .await?
}

pub(super) fn launch(
    executable: &Path,
    profile: &Path,
    explicit_profile: bool,
    log_path: &Path,
) -> Result<tokio::process::Child> {
    let mut command = Command::new(executable);
    command
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    if explicit_profile {
        command
            .env("FREECAD_USER_HOME", profile)
            .env("FREECAD_USER_DATA", profile);
    }
    command.arg("--log-file").arg(log_path);
    match command.spawn() {
        Ok(child) => Ok(child),
        Err(error) => bail!("Could not launch {}: {error}", executable.display()),
    }
}
