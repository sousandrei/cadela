mod output;

use rmcp::{
    ServerHandler, ServiceExt,
    handler::server::{
        tool::schema_for_output,
        wrapper::{Json, Parameters},
    },
    model::{CallToolResult, ContentBlock, Implementation, ServerCapabilities, ServerConfig},
    tool, tool_handler, tool_router,
    transport::stdio,
};
use serde::de::DeserializeOwned;

use crate::{
    freecad::{Action, Options},
    rpc::{
        CaptureView, Command, CreateBody, CreateBox, CreateCircleSketch, CreateDocument, CreatePad,
        CreateRectangleSketch, GetSelection, InspectObject, ListObjects, MeasureObject,
        OpenDocument, PocketThroughAll, SaveDocument, SaveDocumentAs, SetProperty,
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
    async fn freecad_install(&self) -> Result<Json<output::AddonChange>, CallToolResult> {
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
    async fn freecad_uninstall(&self) -> Result<Json<output::AddonChange>, CallToolResult> {
        tool_result(self.options.run(Action::Uninstall).await)
    }

    #[tool(
        description = "Report the FreeCAD installation, active profile, add-on state, and reachable bridge sessions.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_status(&self) -> Result<Json<output::Status>, CallToolResult> {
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
    async fn freecad_open(&self) -> Result<Json<output::OpenSession>, CallToolResult> {
        tool_result(self.options.run(Action::Open).await)
    }

    #[tool(
        description = "Connect to the Cadela bridge in an already running FreeCAD session.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_connect(&self) -> Result<Json<output::ConnectedSession>, CallToolResult> {
        tool_result(self.options.run(Action::Connect).await)
    }

    #[tool(
        description = "Request normal FreeCAD shutdown. FreeCAD may prompt the user to save changes.",
        annotations(idempotent_hint = true, open_world_hint = false)
    )]
    async fn freecad_close(&self) -> Result<Json<output::CloseSession>, CallToolResult> {
        tool_result(self.options.run(Action::Close).await)
    }

    #[tool(
        description = "List open FreeCAD documents and their internal IDs.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_list_documents(&self) -> Result<Json<output::DocumentList>, CallToolResult> {
        tool_result(self.options.model(Command::ListDocuments).await)
    }

    #[tool(
        description = "Create an unsaved FreeCAD document and return its internal ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_create_document(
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
    async fn freecad_open_document(
        &self,
        Parameters(args): Parameters<OpenDocument>,
    ) -> Result<Json<output::Document>, CallToolResult> {
        tool_result(self.options.model(Command::OpenDocument(args)).await)
    }

    #[tool(
        description = "Save an open FreeCAD document to its current .FCStd file. Use freecad_save_document_as when the document has no filename.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn freecad_save_document(
        &self,
        Parameters(args): Parameters<SaveDocument>,
    ) -> Result<Json<output::Document>, CallToolResult> {
        tool_result(self.options.model(Command::SaveDocument(args)).await)
    }

    #[tool(
        description = "Save an open FreeCAD document under a new absolute .FCStd path. The document adopts the new path and existing files are rejected.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_save_document_as(
        &self,
        Parameters(args): Parameters<SaveDocumentAs>,
    ) -> Result<Json<output::Document>, CallToolResult> {
        tool_result(self.options.model(Command::SaveDocumentAs(args)).await)
    }

    #[tool(
        description = "Add an editable parametric box to a FreeCAD document in one undo step. Specify all three dimensions in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_create_box(
        &self,
        Parameters(args): Parameters<CreateBox>,
    ) -> Result<Json<output::Object>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBox(args)).await)
    }

    #[tool(
        description = "Read a FreeCAD object's identity and box dimensions. Supply property_names for specific scalar properties and their units and editability, or omit it for a bounded preview.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_inspect_object(
        &self,
        Parameters(args): Parameters<InspectObject>,
    ) -> Result<Json<output::Inspection>, CallToolResult> {
        tool_result(self.options.model(Command::InspectObject(args)).await)
    }

    #[tool(
        description = "List a page of objects in an open FreeCAD document. Pass next_cursor as cursor to continue, or stop when next_cursor is null.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_list_objects(
        &self,
        Parameters(args): Parameters<ListObjects>,
    ) -> Result<Json<output::ObjectPage>, CallToolResult> {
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
    ) -> Result<Json<output::PropertyChange>, CallToolResult> {
        tool_result(self.options.model(Command::SetProperty(args)).await)
    }

    #[tool(
        description = "Capture a PNG of the document's current 3D view without changing its camera. The image is returned as MCP image content.",
        output_schema = schema_for_output::<output::CaptureMetadata>(),
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_capture_view(
        &self,
        Parameters(args): Parameters<CaptureView>,
    ) -> CallToolResult {
        let captured = match tool_result::<output::CapturedView>(
            self.options.model(Command::CaptureView(args)).await,
        ) {
            Ok(Json(captured)) => captured,
            Err(error) => return error,
        };
        match serde_json::to_value(captured.metadata) {
            Ok(metadata) => {
                let mut result = CallToolResult::structured(metadata);
                result
                    .content
                    .push(ContentBlock::image(captured.image_base64, "image/png"));
                result
            }
            Err(error) => CallToolResult::error(vec![ContentBlock::text(format!(
                "Could not encode viewport metadata: {error}"
            ))]),
        }
    }

    #[tool(
        description = "Measure an object's axis-aligned bounding box in millimeters and its solid volume in cubic millimeters. The volume is null for shapes without solids.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_measure_object(
        &self,
        Parameters(args): Parameters<MeasureObject>,
    ) -> Result<Json<output::Measurement>, CallToolResult> {
        tool_result(self.options.model(Command::MeasureObject(args)).await)
    }

    #[tool(
        description = "Read the current selection in a FreeCAD document, including selected faces, edges, and vertices. Omit the document ID for the active document.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn freecad_get_selection(
        &self,
        Parameters(args): Parameters<GetSelection>,
    ) -> Result<Json<output::Selection>, CallToolResult> {
        tool_result(self.options.model(Command::GetSelection(args)).await)
    }

    #[tool(
        description = "Create a Part Design body in an open document and return its object ID.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_create_body(
        &self,
        Parameters(args): Parameters<CreateBody>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBody(args)).await)
    }

    #[tool(
        description = "Create a fully constrained rectangle on a Part Design body's XY plane, anchored at the origin with named Width and Height dimensions in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_create_rectangle_sketch(
        &self,
        Parameters(args): Parameters<CreateRectangleSketch>,
    ) -> Result<Json<output::RectangleSketch>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::CreateRectangleSketch(args))
                .await,
        )
    }

    #[tool(
        description = "Pad a closed sketch in its Part Design body along the sketch normal in one Undo step. The new Pad's Length property controls thickness.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_pad_sketch(
        &self,
        Parameters(args): Parameters<CreatePad>,
    ) -> Result<Json<output::Pad>, CallToolResult> {
        tool_result(self.options.model(Command::CreatePad(args)).await)
    }

    #[tool(
        description = "Create a fully constrained circle on a Part Design body's XY plane with an explicit center and diameter in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn freecad_create_circle_sketch(
        &self,
        Parameters(args): Parameters<CreateCircleSketch>,
    ) -> Result<Json<output::CircleSketch>, CallToolResult> {
        tool_result(self.options.model(Command::CreateCircleSketch(args)).await)
    }

    #[tool(
        description = "Cut a Pocket through all material in one undoable step using a closed sketch in the same Part Design body.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn freecad_pocket_through_all(
        &self,
        Parameters(args): Parameters<PocketThroughAll>,
    ) -> Result<Json<output::Pocket>, CallToolResult> {
        tool_result(self.options.model(Command::PocketThroughAll(args)).await)
    }
}

fn tool_result<T: DeserializeOwned>(
    result: anyhow::Result<serde_json::Value>,
) -> Result<Json<T>, CallToolResult> {
    result
        .and_then(|value| {
            serde_json::from_value(value)
                .map(Json)
                .map_err(|error| anyhow::anyhow!("FreeCAD returned an invalid result: {error}"))
        })
        .map_err(|error| CallToolResult::error(vec![ContentBlock::text(format!("{error:#}"))]))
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tools_advertise_object_outputs_and_box_ranges() {
        let tools = CadelaServer::tool_router().list_all();
        for tool in &tools {
            let schema = tool.output_schema.as_ref().expect(&tool.name);
            assert_eq!(schema["type"], "object", "{}", tool.name);
        }

        let create_box = tools
            .iter()
            .find(|tool| tool.name == "freecad_create_box")
            .unwrap();
        for field in ["length_mm", "width_mm", "height_mm"] {
            assert_eq!(
                create_box.input_schema["properties"][field]["exclusiveMinimum"],
                0
            );
        }
    }
}
