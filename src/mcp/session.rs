use rmcp::{handler::server::wrapper::Json, model::CallToolResult, tool, tool_router};

use crate::freecad::Action;

use super::{CadelaServer, output, tool_result};

#[tool_router(router = session_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Install or update the bundled Cadela add-on in the selected FreeCAD profile.",
        annotations(idempotent_hint = true, open_world_hint = false)
    )]
    async fn install_addon(&self) -> Result<Json<output::AddonChange>, CallToolResult> {
        tool_result(self.options.run(Action::Install).await)
    }

    #[tool(
        description = "Uninstall Cadela's FreeCAD add-on and disable automatic reinstallation.",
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
        description = "Open FreeCAD if needed and wait until the Cadela bridge responds.",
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
