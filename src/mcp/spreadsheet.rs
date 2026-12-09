use rmcp::{
    handler::server::wrapper::{Json, Parameters},
    model::CallToolResult,
    schemars::{self, JsonSchema},
    tool, tool_router,
};
use serde::{Deserialize, Serialize};

use crate::rpc::{
    Command,
    spreadsheet::{
        CopyParameterTable, CreateSpreadsheet, ExportSpreadsheetCsv, ImportSpreadsheetCsv,
        ReadSpreadsheetCells, SetSpreadsheetCells,
    },
};

use super::{
    CadelaServer,
    output::{ExportedFile, ObjectIdentity},
    tool_result,
};

#[derive(Deserialize, Serialize, JsonSchema)]
struct SpreadsheetCell {
    address: String,
    alias: Option<String>,
    content: String,
    value: Option<String>,
    truncated: bool,
}

#[derive(Deserialize, Serialize, JsonSchema)]
struct SpreadsheetCells {
    #[serde(flatten)]
    sheet: ObjectIdentity,
    valid: bool,
    status: String,
    cells: Vec<SpreadsheetCell>,
}

#[tool_router(router = spreadsheet_tools, vis = "pub(super)")]
impl CadelaServer {
    #[tool(
        description = "Import a comma-delimited CSV into a new native FreeCAD sheet starting at A1. Use copy_parameter_table when formulas, aliases, and units must be retained.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn import_spreadsheet_csv(
        &self,
        Parameters(args): Parameters<ImportSpreadsheetCsv>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::ImportSpreadsheetCsv(args))
                .await,
        )
    }

    #[tool(
        description = "Write the used rectangle as evaluated cell values, using comma-separated CSV. Formulas, aliases, cell coordinates, formatting, and unit metadata require a native table copy.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn export_spreadsheet_csv(
        &self,
        Parameters(args): Parameters<ExportSpreadsheetCsv>,
    ) -> Result<Json<ExportedFile>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::ExportSpreadsheetCsv(args))
                .await,
        )
    }

    #[tool(
        description = "Copy a self-contained native spreadsheet into an open destination document, preserving cell positions, aliases, formulas, and units. The source sheet must have no object dependencies.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn copy_parameter_table(
        &self,
        Parameters(args): Parameters<CopyParameterTable>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CopyParameterTable(args)).await)
    }
    #[tool(
        description = "Create a native FreeCAD spreadsheet in an open document.",
        annotations(destructive_hint = false, open_world_hint = false)
    )]
    async fn create_spreadsheet(
        &self,
        Parameters(args): Parameters<CreateSpreadsheet>,
    ) -> Result<Json<ObjectIdentity>, CallToolResult> {
        tool_result(self.options.model(Command::CreateSpreadsheet(args)).await)
    }

    #[tool(
        description = "Read 1 to 16 spreadsheet cells by address. Returns aliases, stored inputs or formulas, evaluated display values, and sheet validity.",
        annotations(read_only_hint = true, open_world_hint = false)
    )]
    async fn read_spreadsheet_cells(
        &self,
        Parameters(args): Parameters<ReadSpreadsheetCells>,
    ) -> Result<Json<SpreadsheetCells>, CallToolResult> {
        tool_result(
            self.options
                .model(Command::ReadSpreadsheetCells(args))
                .await,
        )
    }

    #[tool(
        description = "Set cell inputs and aliases in one undoable operation. FreeCAD recomputes formulas and dependent objects. An invalid edit rolls back the batch.",
        annotations(destructive_hint = true, open_world_hint = false)
    )]
    async fn set_spreadsheet_cells(
        &self,
        Parameters(args): Parameters<SetSpreadsheetCells>,
    ) -> Result<Json<SpreadsheetCells>, CallToolResult> {
        tool_result(self.options.model(Command::SetSpreadsheetCells(args)).await)
    }
}
