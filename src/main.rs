mod freecad;
mod mcp;
mod rpc;

use std::path::PathBuf;

use clap::Parser;
use freecad::{Action, Options};

#[derive(Parser)]
#[command(name = "cadela", version, about = "FreeCAD MCP server")]
struct Cli {
    /// Path to the FreeCAD GUI executable.
    #[arg(long, global = true, env = "CADELA_FREECAD")]
    freecad: Option<PathBuf>,
    /// FreeCAD user data directory, as reported by App.getUserAppDataDir().
    #[arg(long, global = true, env = "CADELA_FREECAD_PROFILE")]
    profile: Option<PathBuf>,
    #[command(subcommand)]
    action: Option<Action>,
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> anyhow::Result<()> {
    let cli = Cli::parse();
    let options = Options {
        executable: cli.freecad,
        profile: cli.profile,
    };
    match cli.action {
        Some(action) => println!(
            "{}",
            serde_json::to_string_pretty(&options.run(action).await?)?
        ),
        None => {
            if let Err(error) = options.provision().await {
                eprintln!("Cadela could not automatically install the add-on: {error:#}");
            }
            mcp::serve_stdio(options).await?;
        }
    }
    Ok(())
}
