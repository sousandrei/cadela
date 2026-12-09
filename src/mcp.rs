use rmcp::{
    ServerHandler, ServiceExt,
    handler::server::wrapper::Parameters,
    model::{CallToolResult, ContentBlock, Implementation, ServerCapabilities, ServerConfig},
    tool, tool_handler, tool_router,
    transport::stdio,
};

use crate::{
    freecad::{Action, Options},
    rpc::{
        Command, CreateBox, CreateDocument, InspectObject, ListObjects, OpenDocument, SaveDocument,
        SaveDocumentAs, SetProperty,
    },
};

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

    #[tool(
        description = "List open FreeCAD documents and their internal IDs.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_list_documents(&self) -> CallToolResult {
        tool_result(self.options.model(Command::ListDocuments).await)
    }

    #[tool(
        description = "Create an unsaved FreeCAD document and return its internal ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_create_document(
        &self,
        Parameters(args): Parameters<CreateDocument>,
    ) -> CallToolResult {
        tool_result(self.options.model(Command::CreateDocument(args)).await)
    }

    #[tool(
        description = "Open a local .FCStd file and return its document ID and path. Reuse an already open document for the same file.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn freecad_open_document(
        &self,
        Parameters(args): Parameters<OpenDocument>,
    ) -> CallToolResult {
        tool_result(self.options.model(Command::OpenDocument(args)).await)
    }

    #[tool(
        description = "Save an open FreeCAD document to its current .FCStd file. Use freecad_save_document_as when the document has no filename.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn freecad_save_document(
        &self,
        Parameters(args): Parameters<SaveDocument>,
    ) -> CallToolResult {
        tool_result(self.options.model(Command::SaveDocument(args)).await)
    }

    #[tool(
        description = "Save an open FreeCAD document under a new absolute .FCStd path. The document adopts the new path and existing files are rejected.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_save_document_as(
        &self,
        Parameters(args): Parameters<SaveDocumentAs>,
    ) -> CallToolResult {
        tool_result(self.options.model(Command::SaveDocumentAs(args)).await)
    }

    #[tool(
        description = "Add an editable parametric box to a FreeCAD document in one undo step. Specify all three dimensions in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_create_box(&self, Parameters(args): Parameters<CreateBox>) -> CallToolResult {
        tool_result(self.options.model(Command::CreateBox(args)).await)
    }

    #[tool(
        description = "Read a FreeCAD object's identity, scalar properties, units, and which properties can be edited. Includes box dimensions when applicable.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_inspect_object(
        &self,
        Parameters(args): Parameters<InspectObject>,
    ) -> CallToolResult {
        tool_result(self.options.model(Command::InspectObject(args)).await)
    }

    #[tool(
        description = "List objects in an open FreeCAD document with their internal object IDs, labels, and types.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_list_objects(
        &self,
        Parameters(args): Parameters<ListObjects>,
    ) -> CallToolResult {
        tool_result(self.options.model(Command::ListObjects(args)).await)
    }

    #[tool(
        description = "Set one editable scalar FreeCAD property in an undoable transaction. Inspect the object for property names, types, and units first.",
        annotations(
            destructive_hint = true,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn freecad_set_property(
        &self,
        Parameters(args): Parameters<SetProperty>,
    ) -> CallToolResult {
        tool_result(self.options.model(Command::SetProperty(args)).await)
    }

    async fn run(&self, action: Action) -> CallToolResult {
        tool_result(self.options.run(action).await)
    }
}

fn tool_result(result: anyhow::Result<serde_json::Value>) -> CallToolResult {
    match result {
        Ok(value) => CallToolResult::structured(value),
        Err(error) => CallToolResult::error(vec![ContentBlock::text(format!("{error:#}"))]),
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
