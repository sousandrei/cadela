use std::collections::HashSet;

use anyhow::{Result, ensure};
use rmcp::schemars::{self, JsonSchema};
use serde::{Deserialize, Serialize};

use super::{Command, validation};

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CreateSpreadsheet {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ReadSpreadsheetCells {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sheet_id: String,
    #[schemars(
        length(min = 1, max = 16),
        description = "Uppercase cell addresses from A1 through ZZ16384."
    )]
    addresses: Vec<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct SetSpreadsheetCells {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sheet_id: String,
    #[schemars(length(min = 1, max = 16))]
    cells: Vec<CellEdit>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct CellEdit {
    #[schemars(pattern("^[A-Z]{1,2}[1-9][0-9]{0,4}$"))]
    address: String,
    #[schemars(
        length(max = 256),
        description = "FreeCAD cell input. Use = to enter a formula, a leading apostrophe for literal text, or an empty string to clear the cell. Clearing removes its alias."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    content: Option<String>,
    #[schemars(
        pattern("^([A-Za-z_][A-Za-z0-9_]{0,63})?$"),
        description = "Alias to set. An empty string removes the alias."
    )]
    #[serde(skip_serializing_if = "Option::is_none")]
    alias: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ImportSpreadsheetCsv {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(description = "Absolute path to a comma-delimited CSV file.")]
    path: String,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct ExportSpreadsheetCsv {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sheet_id: String,
    #[schemars(description = "New absolute .csv path.")]
    path: String,
}

#[derive(Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub(crate) struct CopyParameterTable {
    #[schemars(length(min = 1))]
    document_id: String,
    #[schemars(length(min = 1))]
    sheet_id: String,
    #[schemars(length(min = 1))]
    destination_document_id: String,
    #[schemars(length(min = 1, max = 128))]
    #[serde(skip_serializing_if = "Option::is_none")]
    label: Option<String>,
}

fn validate_label(label: Option<&str>) -> Result<()> {
    ensure!(
        label
            .is_none_or(|value| validation::valid_id(value) && value.trim().chars().count() <= 128),
        "use a spreadsheet label of 1 to 128 characters"
    );
    Ok(())
}

fn cell_address(address: &str) -> bool {
    let columns = address.bytes().take_while(u8::is_ascii_uppercase).count();
    let row = &address[columns..];
    (1..=2).contains(&columns)
        && !row.starts_with('0')
        && row.bytes().all(|byte| byte.is_ascii_digit())
        && row
            .parse::<u16>()
            .is_ok_and(|row| (1..=16384).contains(&row))
}

fn addresses<'a>(items: impl ExactSizeIterator<Item = &'a str>) -> Result<()> {
    ensure!(
        (1..=16).contains(&items.len()),
        "supply 1 to 16 cell addresses"
    );
    let mut seen = HashSet::new();
    for address in items {
        ensure!(
            cell_address(address),
            "use a cell address from A1 through ZZ16384"
        );
        ensure!(seen.insert(address), "use each cell address once");
    }
    Ok(())
}

pub(crate) fn validate(command: &Command) -> Result<()> {
    let (document, sheet) = match command {
        Command::BindParameter(args) => {
            let property = args
                .property_name
                .strip_prefix("Constraints.")
                .unwrap_or(&args.property_name);
            ensure!(
                validation::valid_id(&args.object_id)
                    && validation::identifier(property)
                    && validation::identifier(&args.alias),
                "use a valid object ID, property path, and alias"
            );
            (&args.document_id, args.sheet_id.as_ref())
        }
        Command::CreateSpreadsheet(args) => {
            validate_label(args.label.as_deref())?;
            (&args.document_id, None)
        }
        Command::ImportSpreadsheetCsv(args) => {
            validate_label(args.label.as_deref())?;
            ensure!(
                validation::absolute_file(&args.path, &["csv"]),
                "use an absolute .csv path"
            );
            (&args.document_id, None)
        }
        Command::ExportSpreadsheetCsv(args) => {
            ensure!(
                validation::absolute_file(&args.path, &["csv"]),
                "use an absolute .csv path"
            );
            (&args.document_id, Some(&args.sheet_id))
        }
        Command::CopyParameterTable(args) => {
            validate_label(args.label.as_deref())?;
            ensure!(
                validation::valid_id(&args.destination_document_id),
                "use a nonempty destination document ID"
            );
            (&args.document_id, Some(&args.sheet_id))
        }
        Command::ReadSpreadsheetCells(args) => {
            addresses(args.addresses.iter().map(String::as_str))?;
            (&args.document_id, Some(&args.sheet_id))
        }
        Command::SetSpreadsheetCells(args) => {
            addresses(args.cells.iter().map(|cell| cell.address.as_str()))?;
            let mut aliases = HashSet::new();
            for cell in &args.cells {
                ensure!(
                    cell.content.is_some() || cell.alias.is_some(),
                    "supply content or an alias for each cell"
                );
                if let Some(content) = &cell.content {
                    ensure!(
                        content.chars().count() <= 256 && !content.contains('\0'),
                        "use at most 256 characters of cell content without null bytes"
                    );
                    ensure!(
                        !content.is_empty() || cell.alias.as_deref().is_none_or(str::is_empty),
                        "an empty cell cannot have a new alias"
                    );
                }
                if let Some(alias) = &cell.alias {
                    ensure!(
                        alias.is_empty()
                            || (validation::identifier(alias)
                                && !cell_address(alias)
                                && aliases.insert(alias)),
                        "use distinct alias identifiers that are not cell addresses"
                    );
                }
            }
            (&args.document_id, Some(&args.sheet_id))
        }
        _ => return Ok(()),
    };
    ensure!(
        validation::valid_id(document) && sheet.is_none_or(|id| validation::valid_id(id)),
        "use nonempty document and spreadsheet IDs"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_cell_address_bounds_and_unique_batches() {
        assert!(addresses(["A1", "ZZ16384"].into_iter()).is_ok());
        for invalid in ["A0", "A01", "ZZ16385", "AAA1", "A$1", "Á1"] {
            assert!(!cell_address(invalid));
        }
        assert!(addresses(["A1", "A1"].into_iter()).is_err());
    }
}
