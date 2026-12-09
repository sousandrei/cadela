use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    tool, tool_router,
};

use crate::rpc::{
    Command, CreateBox, InspectObject, ListObjects, ObjectTarget, SetObjectPlacement,
    SetObjectVisibility, SetProperty,
};

use super::{CadelaServer, output, tool_result};

#[tool_router(router = objects_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Read a page of objects and their outgoing FreeCAD dependencies, including external document IDs. Returns up to 24 nodes and 24 dependencies per node.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_document_dependencies(
        &self,
        Parameters(args): Parameters<ListObjects>,
    ) -> Result<Json<output::DocumentDependencies>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::InspectDocumentDependencies(args))
                .await,
        )
    }
    #[tool(
        description = "Add an editable parametric box to a FreeCAD document in one undo step. Specify all three dimensions in millimeters.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_box(
        &self,
        Parameters(args): Parameters<CreateBox>,
    ) -> Result<Json<output::Object>, CallToolResult> {
        tool_result(self.options.model(Command::CreateBox(args)).await)
    }

    #[tool(
        description = "Read a FreeCAD object's identity, box dimensions, parent-relative placement, and visibility. Supply property_names for specific scalar properties and their units and editability, or omit it for a bounded preview.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_object(
        &self,
        Parameters(args): Parameters<InspectObject>,
    ) -> Result<Json<output::Inspection>, CallToolResult> {
        tool_result(self.options.model(Command::InspectObject(args)).await)
    }

    #[tool(
        description = "List a page of objects in an open FreeCAD document. Pass next_cursor as cursor to continue, or stop when next_cursor is null.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_objects(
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
    async fn set_property(
        &self,
        Parameters(args): Parameters<SetProperty>,
    ) -> Result<Json<output::PropertyChange>, CallToolResult> {
        tool_result(self.options.model(Command::SetProperty(args)).await)
    }

    #[tool(
        description = "Read up to 50 direct dependencies and 50 direct dependents of an object, including document IDs for links across documents.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn get_object_dependencies(
        &self,
        Parameters(args): Parameters<ObjectTarget>,
    ) -> Result<Json<output::ObjectDependencies>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::GetObjectDependencies(args))
                .await,
        )
    }

    #[tool(
        description = "Set a FreeCAD object's parent-relative position, rotation, or both in one Undo step. Inspect the object for its current placement.",
        annotations(
            destructive_hint = true,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn set_object_placement(
        &self,
        Parameters(args): Parameters<SetObjectPlacement>,
    ) -> Result<Json<output::PlacementChange>, CallToolResult> {
        tool_result(self.options.model(Command::SetObjectPlacement(args)).await)
    }

    #[tool(
        description = "Show or hide an object in its document's 3D view. A hidden parent can still obscure the object.",
        annotations(
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn set_object_visibility(
        &self,
        Parameters(args): Parameters<SetObjectVisibility>,
    ) -> Result<Json<output::VisibilityChange>, CallToolResult> {
        tool_result(self.options.model(Command::SetObjectVisibility(args)).await)
    }

    #[tool(
        description = "Delete one object in an undoable transaction. Objects with dependent features and containers with members are rejected. Inspect dependencies before deleting.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn delete_object(
        &self,
        Parameters(args): Parameters<ObjectTarget>,
    ) -> Result<Json<output::ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::DeleteObject(args)).await)
    }
}
