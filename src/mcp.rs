mod assembly;
mod assembly_workflows;
mod cam;
mod cam_nc;
mod components;
mod documents;
mod fem;
mod fem_mesh;
mod interchange;
mod material;
mod measurement;
mod mechanical;
mod objects;
mod output;
mod part;
mod part_design;
mod session;
mod sketcher;
mod spreadsheet;
mod techdraw;
mod tooling;
mod viewport;

use rmcp::{
    ServerHandler, ServiceExt,
    handler::server::{tool::ToolRouter, wrapper::Json},
    model::{CallToolResult, ContentBlock, Implementation, ServerCapabilities, ServerConfig},
    tool_handler,
    transport::stdio,
};
use serde::de::DeserializeOwned;

use crate::freecad::Options;

struct CadelaServer {
    options: Options,
}

impl CadelaServer {
    fn tool_router() -> ToolRouter<Self> {
        Self::session_tools()
            + Self::documents_tools()
            + Self::component_tools()
            + Self::assembly_tools()
            + Self::assembly_workflow_tools()
            + Self::cam_tools()
            + Self::interchange_tools()
            + Self::material_tools()
            + Self::fem_tools()
            + Self::fem_mesh_tools()
            + Self::objects_tools()
            + Self::viewport_tools()
            + Self::measurement_tools()
            + Self::mechanical_tools()
            + Self::part_tools()
            + Self::sketcher_tools()
            + Self::part_design_tools()
            + Self::spreadsheet_tools()
            + Self::techdraw_tools()
            + Self::tooling_tools()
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
        .map_err(tool_error)
}

fn tool_error(error: anyhow::Error) -> CallToolResult {
    let mut reply = CallToolResult::error(vec![ContentBlock::text(format!("{error:#}"))]);
    if let Some(pending) = error.downcast_ref::<crate::rpc::operations::OperationPending>() {
        let mut meta = rmcp::model::MetaObject::new();
        meta.0.insert(
            "cadela/operation_id".into(),
            serde_json::Value::String(pending.0.clone()),
        );
        reply.meta = Some(meta);
    }
    reply
}

#[tool_handler]
impl ServerHandler for CadelaServer {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(ServerCapabilities::builder().enable_tools().build())
            .with_server_info(Implementation::new("cadela", env!("CARGO_PKG_VERSION")))
            .with_instructions(
                "Use search_tools and get_tool_schema to discover typed tools. Use get_status to check the FreeCAD profile and add-on. If Cadela needs installation or an update, explain that it writes the bundled add-on to the user's FreeCAD profile and get the user's approval before calling install_addon. Installing the MCP server alone does not grant that approval. If install_addon reports restart_required, ask the user to restart FreeCAD before connecting. Check inspect_operation before retrying a timed-out FreeCAD operation. Use list_recent_operations if the client did not receive an ID.",
            )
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

        let create_box = tools.iter().find(|tool| tool.name == "create_box").unwrap();
        for field in ["length_mm", "width_mm", "height_mm"] {
            assert_eq!(
                create_box.input_schema["properties"][field]["exclusiveMinimum"],
                0
            );
        }
    }
}
