use rmcp::{
    ServerHandler, ServiceExt,
    model::{CallToolResult, ContentBlock, Implementation, ServerCapabilities, ServerConfig},
    tool, tool_handler, tool_router,
    transport::stdio,
};

use crate::freecad::{Action, Options};

struct CadelaServer {
    options: Options,
}

#[tool_router]
impl CadelaServer {
    #[tool(
        description = "Install or update the bundled Cadela add-on in the selected FreeCAD profile.",
        annotations(idempotent_hint = true, open_world_hint = false)
    )]
    async fn freecad_install(&self) -> CallToolResult {
        self.run(Action::Install).await
    }

    #[tool(
        description = "Uninstall Cadela's FreeCAD add-on and disable automatic reinstallation.",
        annotations(
            destructive_hint = true,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn freecad_uninstall(&self) -> CallToolResult {
        self.run(Action::Uninstall).await
    }

    #[tool(
        description = "Report the FreeCAD installation, active profile, add-on state, and reachable bridge sessions.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_status(&self) -> CallToolResult {
        self.run(Action::Status).await
    }

    #[tool(
        description = "Open FreeCAD if needed and wait until the Cadela bridge responds.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn freecad_open(&self) -> CallToolResult {
        self.run(Action::Open).await
    }

    #[tool(
        description = "Connect to the Cadela bridge in an already running FreeCAD session.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_connect(&self) -> CallToolResult {
        self.run(Action::Connect).await
    }

    #[tool(
        description = "Request normal FreeCAD shutdown. FreeCAD may prompt the user to save changes.",
        annotations(idempotent_hint = true, open_world_hint = false)
    )]
    async fn freecad_close(&self) -> CallToolResult {
        self.run(Action::Close).await
    }

    async fn run(&self, action: Action) -> CallToolResult {
        match self.options.run(action).await {
            Ok(value) => CallToolResult::structured(value),
            Err(error) => CallToolResult::error(vec![ContentBlock::text(format!("{error:#}"))]),
        }
    }
}

#[tool_handler]
impl ServerHandler for CadelaServer {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(ServerCapabilities::builder().enable_tools().build())
            .with_server_info(Implementation::new("cadela", env!("CARGO_PKG_VERSION")))
    }
}

pub(crate) async fn serve_stdio(options: Options) -> anyhow::Result<()> {
    CadelaServer { options }
        .serve(stdio())
        .await?
        .waiting()
        .await?;
    Ok(())
}
