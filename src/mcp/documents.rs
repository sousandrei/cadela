use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{
    Command, CreateDocument, DocumentTarget, GetDocument, OpenDocument, SaveDocument,
    SaveDocumentAs,
};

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
        description = "Read a FreeCAD document's active status, unsaved changes, and available Undo and Redo steps. Omit document_id to inspect the active document.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn get_document(
        &self,
        Parameters(args): Parameters<GetDocument>,
    ) -> Result<Json<output::DocumentState>, CallToolResult> {
        tool_result(self.options.model(Command::GetDocument(args)).await)
    }

    #[tool(
        description = "Bring the named FreeCAD document to the front and return its current state.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn activate_document(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::DocumentState>, CallToolResult> {
        tool_result(self.options.model(Command::ActivateDocument(args)).await)
    }

    #[tool(
        description = "Request normal closure of the named FreeCAD document. FreeCAD may ask the user to save changes or cancel. Use list_documents to confirm closure.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn close_document(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::DocumentClose>, CallToolResult> {
        tool_result(self.options.model(Command::CloseDocument(args)).await)
    }

    #[tool(
        description = "Close one named FreeCAD document immediately and discard all its unsaved changes. Use only when the user explicitly authorizes discarding that document. Use close_document for the normal save prompt.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn discard_document(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::DiscardedDocument>, CallToolResult> {
        tool_result(self.options.model(Command::DiscardDocument(args)).await)
    }

    #[tool(
        description = "Undo the most recent transaction in the named FreeCAD document and report remaining Undo and Redo steps. The active document stays selected.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn undo_document(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::DocumentState>, CallToolResult> {
        tool_result(self.options.model(Command::UndoDocument(args)).await)
    }

    #[tool(
        description = "Redo one previously undone transaction in the named FreeCAD document and report remaining Undo and Redo steps. The active document stays selected.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn redo_document(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::DocumentState>, CallToolResult> {
        tool_result(self.options.model(Command::RedoDocument(args)).await)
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

    #[tool(
        description = "Recompute the named FreeCAD document and report which objects are invalid, including their FreeCAD status messages.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn recompute_document(
        &self,
        Parameters(args): Parameters<DocumentTarget>,
    ) -> Result<Json<output::RecomputeReport>, CallToolResult> {
        tool_result(self.options.model(Command::RecomputeDocument(args)).await)
    }
}
