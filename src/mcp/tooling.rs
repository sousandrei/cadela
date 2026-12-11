use std::collections::BTreeSet;

use anyhow::{Context, Result, ensure};
use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::{CallToolResult, Tool},
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::rpc::{
    Command, RunPython,
    operations::{Operation, OperationSummary},
};

use super::{CadelaServer, tool_error, tool_result};

#[derive(Deserialize, Serialize, JsonSchema)]
struct PythonResult {
    succeeded: bool,
    result: Value,
    stdout: String,
    stderr: String,
    output_truncated: bool,
    error: Option<String>,
}

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct InspectOperation {
    operation_id: String,
}

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct RecentOperations {
    #[schemars(range(min = 1, max = 32))]
    limit: Option<usize>,
}

#[derive(Serialize, JsonSchema)]
struct OperationList {
    operations: Vec<OperationSummary>,
}

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct SearchTools {
    #[schemars(
        description = "A tool name or a short task description, such as 'loft profiles' or 'inspect rotary path'."
    )]
    query: String,
    #[schemars(range(min = 1, max = 24))]
    limit: Option<usize>,
}

#[derive(Serialize, JsonSchema)]
struct ToolSummary {
    name: String,
    description: String,
    read_only: bool,
}

#[derive(Serialize, JsonSchema)]
struct ToolMatches {
    tools: Vec<ToolSummary>,
}

#[derive(Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct GetToolSchema {
    name: String,
}

#[derive(Serialize, JsonSchema)]
struct ToolDefinition {
    tool: Tool,
}

fn words(text: &str) -> impl Iterator<Item = &str> {
    text.split(|c: char| !c.is_alphanumeric())
        .filter(|term| !term.is_empty())
}

fn find_tools(query: &str, limit: usize, tools: Vec<Tool>) -> Result<ToolMatches> {
    ensure!(
        query.len() <= 240,
        "Tool search queries must be at most 240 bytes."
    );
    ensure!((1..=24).contains(&limit), "Request 1 to 24 tool matches.");
    let query = query.to_lowercase();
    let terms: BTreeSet<_> = words(&query)
        .filter(|term| {
            !matches!(
                *term,
                "a" | "an"
                    | "the"
                    | "i"
                    | "to"
                    | "and"
                    | "for"
                    | "of"
                    | "in"
                    | "with"
                    | "how"
                    | "can"
            )
        })
        .collect();
    ensure!(!terms.is_empty(), "Supply a tool name or task description.");
    let normalized = words(&query).collect::<Vec<_>>().join("_");
    let mut ranked = Vec::new();
    for tool in tools {
        let name = words(&tool.name).collect::<Vec<_>>();
        let description = tool.description.as_deref().unwrap_or("").to_lowercase();
        let description_words: BTreeSet<_> = words(&description).collect();
        let mut score = i32::from(tool.name == normalized) * 1000;
        for term in &terms {
            score += if name.contains(term) {
                16
            } else if term.len() >= 3 && name.iter().any(|word| word.starts_with(term)) {
                8
            } else if description_words.contains(term) {
                3
            } else {
                -1
            };
        }
        if score > 0 {
            ranked.push((score, tool));
        }
    }
    ranked.sort_unstable_by(|(a, first), (b, second)| b.cmp(a).then(first.name.cmp(&second.name)));
    Ok(ToolMatches {
        tools: ranked
            .into_iter()
            .take(limit)
            .map(|(_, tool)| ToolSummary {
                name: tool.name.into_owned(),
                description: tool
                    .description
                    .map_or_else(String::new, |text| text.into_owned()),
                read_only: tool
                    .annotations
                    .and_then(|hints| hints.read_only_hint)
                    .unwrap_or(false),
            })
            .collect(),
    })
}

#[tool_router(router = tooling_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Run Python on FreeCAD's GUI thread with App, Gui, and doc available. This is native scripting with the FreeCAD process's privileges. Output is bounded. Prefer typed tools for supported tasks. Use inspect_operation if the script outlasts the wait.",
        annotations(destructive_hint = true, open_world_hint = true)
    )]
    async fn run_python(
        &self,
        Parameters(args): Parameters<RunPython>,
    ) -> Result<Json<PythonResult>, CallToolResult> {
        tool_result(self.options.model(Command::RunPython(args)).await)
    }

    #[tool(
        description = "Recover the state and available result of a recent FreeCAD call. Use its operation ID before retrying an edit that timed out. An unknown outcome requires inspecting the document.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn inspect_operation(
        &self,
        Parameters(args): Parameters<InspectOperation>,
    ) -> Result<Json<Operation>, CallToolResult> {
        self.options
            .operations
            .inspect(&args.operation_id)
            .map(Json)
            .map_err(tool_error)
    }

    #[tool(
        description = "List recent FreeCAD operation IDs and states in this Cadela server process, newest first. Use this when the client timed out before it received an ID.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn list_recent_operations(
        &self,
        Parameters(args): Parameters<RecentOperations>,
    ) -> Result<Json<OperationList>, CallToolResult> {
        let limit = args.limit.unwrap_or(10);
        if !(1..=32).contains(&limit) {
            return Err(tool_error(anyhow::anyhow!("Request 1 to 32 operations.")));
        }
        Ok(Json(OperationList {
            operations: self.options.operations.recent(limit),
        }))
    }

    #[tool(
        description = "Find typed Cadela tools by name or task description. Returns short matches. Use get_tool_schema to load the exact schemas for a match.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn search_tools(
        &self,
        Parameters(args): Parameters<SearchTools>,
    ) -> Result<Json<ToolMatches>, CallToolResult> {
        find_tools(
            &args.query,
            args.limit.unwrap_or(8),
            Self::tool_router().list_all(),
        )
        .map(Json)
        .map_err(tool_error)
    }

    #[tool(
        description = "Get a named Cadela tool's exact input and output schemas, description, and annotations from the advertised typed catalog.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn get_tool_schema(
        &self,
        Parameters(args): Parameters<GetToolSchema>,
    ) -> Result<Json<ToolDefinition>, CallToolResult> {
        Self::tool_router()
            .list_all()
            .into_iter()
            .find(|tool| tool.name == args.name)
            .map(|tool| Json(ToolDefinition { tool }))
            .context("Unknown Cadela tool name. Use search_tools to find a match.")
            .map_err(tool_error)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ranks_exact_names_and_keeps_discovery_independent_of_freecad() {
        let catalog = CadelaServer::tool_router().list_all();
        let matches = find_tools("create box", 4, catalog.clone()).unwrap();
        assert_eq!(matches.tools[0].name, "create_box");
        let rotary = find_tools("inspect rotary path", 8, catalog).unwrap();
        assert!(
            rotary
                .tools
                .iter()
                .any(|tool| tool.name == "inspect_cam_path")
        );
    }
}
