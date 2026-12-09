mod mcp;

use std::error::Error;

use clap::Parser;

#[derive(Parser)]
#[command(name = "cadela", version, about = "FreeCAD MCP server")]
struct Cli {}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn Error + Send + Sync>> {
    Cli::parse();
    mcp::serve_stdio().await
}
