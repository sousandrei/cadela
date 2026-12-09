# Cadela

Cadela lets you create and edit FreeCAD models from an MCP client.

## Quick setup

1. Install FreeCAD and Rust.
2. Build Cadela with `cargo build --release`.
3. Add `target/release/cadela` (`cadela.exe` on Windows) to your MCP client as a stdio server.
4. Ask your agent to install the Cadela add-on in FreeCAD, or run `cadela install` from a terminal.

Ask your agent to open FreeCAD and create a 30 × 20 × 5 mm box. From a terminal, use `cadela open` to start FreeCAD or `cadela status` to check the connection.
