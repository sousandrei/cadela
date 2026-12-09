use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{Command, CreateDocument, OpenDocument, SaveDocument, SaveDocumentAs};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = documents_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "List open FreeCAD documents and their internal IDs.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_documents(&self) -> Result<Json<output::DocumentList>, CallToolResult> {
        tool_result(self.options.model(Command::ListDocuments).await)
    }

    #[tool(
        description = "Create an unsaved FreeCAD document and return its internal ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_document(
        &self,
        Parameters(args): Parameters<CreateDocument>,
    ) -> Result<Json<output::Document>, CallToolResult> {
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
    async fn open_document(
        &self,
        Parameters(args): Parameters<OpenDocument>,
    ) -> Result<Json<output::Document>, CallToolResult> {
        tool_result(self.options.model(Command::OpenDocument(args)).await)
    }

    #[tool(
        description = "Save an open FreeCAD document to its current .FCStd file. Use save_document_as when the document has no filename.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn save_document(
        &self,
        Parameters(args): Parameters<SaveDocument>,
    ) -> Result<Json<output::Document>, CallToolResult> {
        tool_result(self.options.model(Command::SaveDocument(args)).await)
    }

    #[tool(
        description = "Save an open FreeCAD document under a new absolute .FCStd path. The document adopts the new path and existing files are rejected.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn save_document_as(
        &self,
        Parameters(args): Parameters<SaveDocumentAs>,
    ) -> Result<Json<output::Document>, CallToolResult> {
        tool_result(self.options.model(Command::SaveDocumentAs(args)).await)
    }
}
