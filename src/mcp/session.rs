use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::freecad::{Action, FreeCadDiagnostics, ReadDiagnostics};
use crate::rpc::Command;

use super::{CadelaServer, output, tool_result};

#[tool_router(router = session_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Install or update the bundled Cadela add-on in the selected FreeCAD profile. Call only after the user explicitly approves the add-on installation or update.",
        annotations(idempotent_hint = true, open_world_hint = false)
    )]
    async fn install_addon(&self) -> Result<Json<output::AddonChange>, CallToolResult> {
        tool_result(self.options.run(Action::Install).await)
    }

    #[tool(
        description = "Remove Cadela's FreeCAD add-on. Call only when the user explicitly asks to remove it.",
        annotations(
            destructive_hint = true,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn uninstall_addon(&self) -> Result<Json<output::AddonChange>, CallToolResult> {
        tool_result(self.options.run(Action::Uninstall).await)
    }

    #[tool(
        description = "Report the FreeCAD installation, active profile, add-on state, and reachable bridge sessions.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn get_status(&self) -> Result<Json<output::Status>, CallToolResult> {
        tool_result(self.options.run(Action::Status).await)
    }

    #[tool(
        description = "Inspect the running FreeCAD build, discoverable modeling modules and external solver or mesher executables. Use get_status to read Cadela feature flags.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_capabilities(&self) -> Result<Json<output::Capabilities>, CallToolResult> {
        tool_result(self.options.model(Command::InspectCapabilities).await)
    }

    #[tool(
        description = "Open FreeCAD if needed and wait for the Cadela bridge. Requires the Cadela add-on to have been installed explicitly.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn open_session(&self) -> Result<Json<output::OpenSession>, CallToolResult> {
        tool_result(self.options.run(Action::Open).await)
    }

    #[tool(
        description = "Read recent native FreeCAD warnings and errors from the active session. Logging starts automatically when Cadela launches FreeCAD.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn read_freecad_diagnostics(
        &self,
        Parameters(args): Parameters<ReadDiagnostics>,
    ) -> Result<Json<FreeCadDiagnostics>, CallToolResult> {
        self.options
            .read_diagnostics(args)
            .await
            .map(Json)
            .map_err(super::tool_error)
    }

    #[tool(
        description = "Connect to the Cadela bridge in an already running FreeCAD session.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn connect_session(&self) -> Result<Json<output::ConnectedSession>, CallToolResult> {
        tool_result(self.options.run(Action::Connect).await)
    }

    #[tool(
        description = "Request normal FreeCAD shutdown. FreeCAD may prompt the user to save changes.",
        annotations(idempotent_hint = true, open_world_hint = false)
    )]
    async fn close_session(&self) -> Result<Json<output::CloseSession>, CallToolResult> {
        tool_result(self.options.run(Action::Close).await)
    }
}
