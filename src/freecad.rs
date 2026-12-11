mod addon;
mod diagnostics;
mod discovery;

use std::{path::Path, time::Duration};

use anyhow::{Context, Result, bail, ensure};
use clap::Subcommand;
use serde_json::{Value, json};
use tokio::time::{Instant, sleep};

use crate::rpc::{self, Connection};
use addon::{Addon, State};
pub(crate) use diagnostics::{FreeCadDiagnostics, ReadDiagnostics};
pub(crate) use discovery::Options;

#[derive(Clone, Copy, Subcommand)]
pub(crate) enum Action {
    /// Install or update the bundled Cadela add-on.
    Install,
    /// Remove the Cadela add-on.
    Uninstall,
    /// Report the FreeCAD profile, add-on, and bridge state.
    Status,
    /// Open FreeCAD if needed and wait for its bridge.
    Open,
    /// Connect to the bridge in a running FreeCAD session.
    Connect,
    /// Request a normal FreeCAD quit through the main window.
    Close,
}

impl Options {
    pub(crate) async fn model(&self, command: rpc::Command) -> Result<Value> {
        rpc::assembly::validate(&command)?;
        rpc::assembly_workflows::validate(&command)?;
        rpc::sketcher::validate(&command)?;
        rpc::advanced_design::validate(&command)?;
        rpc::spreadsheet::validate(&command)?;
        rpc::material::validate(&command)?;
        rpc::fem::validate(&command)?;
        rpc::fem_post::validate(&command)?;
        rpc::fem_mesh::validate(&command)?;
        rpc::cam::validate(&command)?;
        rpc::techdraw::validate(&command)?;
        let executable = discovery::executable(self.executable.as_deref())?;
        let profile = discovery::profile(self, executable.as_deref()).await?;
        let addon = Addon::new(&profile);
        required_connection(&addon)
            .await?
            .model(command, &self.operations)
            .await
    }

    pub(crate) async fn read_diagnostics(
        &self,
        args: ReadDiagnostics,
    ) -> Result<FreeCadDiagnostics> {
        let executable = discovery::executable(self.executable.as_deref())?;
        let profile = discovery::profile(self, executable.as_deref()).await?;
        let addon = Addon::new(&profile);
        let session = required_connection(&addon).await?.session;
        ensure!(
            session.native_diagnostics,
            "Install the current Cadela add-on and restart FreeCAD to read session diagnostics."
        );
        diagnostics::read(session.freecad_log, args).await
    }

    pub(crate) async fn run(&self, action: Action) -> Result<Value> {
        let executable = discovery::executable(self.executable.as_deref())?;
        if matches!(action, Action::Status) && executable.is_none() && self.profile.is_none() {
            return Ok(
                json!({ "executable": null, "profile": null, "addon_path": null, "addon": "unknown", "running": false, "sessions": [] }),
            );
        }
        let profile = discovery::profile(self, executable.as_deref()).await?;
        let addon = Addon::new(&profile);
        let executable = executable.as_deref();
        match action {
            Action::Install | Action::Uninstall => {
                let _lock = addon.lock().await?;
                let changed = match action {
                    Action::Install => addon.install()?,
                    _ => addon.uninstall()?,
                };
                Ok(json!({
                    "addon": addon.state()?,
                    "path": addon.root,
                    "changed": changed,
                    "restart_required": changed && running(executable).await?,
                }))
            }
            Action::Status => {
                let sessions: Vec<_> = connections(&addon)
                    .await?
                    .into_iter()
                    .map(|connection| connection.session)
                    .collect();
                Ok(json!({
                    "executable": executable,
                    "profile": profile,
                    "addon_path": addon.root,
                    "addon": addon.state()?,
                    "running": !sessions.is_empty() || running(executable).await?,
                    "sessions": sessions,
                }))
            }
            Action::Open => {
                require_installed(&addon)?;
                let _lock = addon.lock().await?;
                require_installed(&addon)?;
                if let Some(connection) = connection(&addon).await? {
                    return Ok(json!({ "launched": false, "session": connection.session }));
                }
                let executable = executable
                    .context("FreeCAD was not found. Set CADELA_FREECAD or use --freecad.")?;
                ensure!(
                    !discovery::running(executable).await?,
                    "FreeCAD is already running without a reachable Cadela bridge. Restart FreeCAD to load the add-on, then connect."
                );
                let log_path = addon.runtime.join("FreeCAD.log");
                let mut child =
                    discovery::launch(executable, &profile, self.profile.is_some(), &log_path)?;
                let deadline = Instant::now() + Duration::from_secs(30);
                loop {
                    if let Some(connection) = connection(&addon).await? {
                        return Ok(json!({ "launched": true, "session": connection.session }));
                    }
                    if let Some(status) = child.try_wait()? {
                        bail!("FreeCAD exited before the Cadela bridge was ready ({status})");
                    }
                    ensure!(
                        Instant::now() < deadline,
                        "FreeCAD launched, but the Cadela bridge did not respond. Check FreeCAD for startup dialogs or add-on errors."
                    );
                    sleep(Duration::from_millis(200)).await;
                }
            }
            Action::Connect => {
                let connection = required_connection(&addon).await?;
                Ok(json!({ "connected": true, "session": connection.session }))
            }
            Action::Close => {
                let _lock = addon.lock().await?;
                let Some(connection) = connection(&addon).await? else {
                    ensure!(
                        !running(executable).await?,
                        "FreeCAD is running without a reachable Cadela bridge. Close it in FreeCAD."
                    );
                    return Ok(json!({ "state": "not_running" }));
                };
                let session = connection.close().await?;
                let deadline = Instant::now() + Duration::from_secs(2);
                loop {
                    if !discovery::pid_running(session.pid).await? {
                        return Ok(json!({ "state": "closed", "pid": session.pid }));
                    }
                    if Instant::now() >= deadline {
                        return Ok(json!({ "state": "close_requested", "pid": session.pid }));
                    }
                    sleep(Duration::from_millis(100)).await;
                }
            }
        }
    }
}

fn require_installed(addon: &Addon) -> Result<()> {
    match addon.state()? {
        State::Installed | State::UpdateAvailable => Ok(()),
        State::Missing | State::Disabled => bail!(
            "The Cadela add-on is not installed. Ask the user before calling install_addon, or run cadela install to install it directly."
        ),
        State::Unmanaged => bail!(
            "Cadela cannot manage the add-on at {}. Check the existing add-on before continuing.",
            addon.root.display()
        ),
    }
}

async fn required_connection(addon: &Addon) -> Result<Connection> {
    if let Some(connection) = connection(addon).await? {
        return Ok(connection);
    }
    require_installed(addon)?;
    bail!("No Cadela bridge is reachable. Run cadela open or call open_session to start FreeCAD.")
}

async fn running(executable: Option<&Path>) -> Result<bool> {
    match executable {
        Some(executable) => discovery::running(executable).await,
        None => Ok(false),
    }
}

async fn connections(addon: &Addon) -> Result<Vec<Connection>> {
    match addon.generation() {
        Some(generation) => rpc::connections(&addon.runtime, &generation).await,
        None => Ok(Vec::new()),
    }
}

async fn connection(addon: &Addon) -> Result<Option<Connection>> {
    let mut connections = connections(addon).await?;
    ensure!(
        connections.len() <= 1,
        "Multiple FreeCAD sessions are connected to this profile. Close the other sessions in FreeCAD before continuing."
    );
    Ok(connections.pop())
}
