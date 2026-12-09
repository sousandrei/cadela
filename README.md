# Cadela

Cadela connects MCP clients to the FreeCAD desktop app through a bundled add-on.

## Quick setup

Build from source with `cargo build --release`, then configure your MCP client to launch the resulting `target/release/cadela` binary (`cadela.exe` on Windows) over stdio.

Use `cadela open` or the `freecad_open` MCP tool to open FreeCAD and connect. Cadela installs its add-on on first use. If FreeCAD was already open before installation, restart it once to load the bridge.

Use `cadela status` to check the connection, `cadela close` to request a normal quit, and `cadela uninstall` to remove the add-on. If automatic discovery misses your installation, set `CADELA_FREECAD` to the GUI executable and `CADELA_FREECAD_PROFILE` to the path reported by `App.getUserAppDataDir()`.
