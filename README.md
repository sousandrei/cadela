<img src="assets/cadela.svg" alt="Cadela, a caramel dog with a blue CAD dimension line" width="128">

# Cadela

[![CI](https://github.com/sousandrei/cadela/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sousandrei/cadela/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/sousandrei/cadela?label=release)](https://github.com/sousandrei/cadela/releases)

Cadela is a local Model Context Protocol (MCP) server that lets an agent create, edit, and inspect models in [FreeCAD](https://www.freecad.org/).

## Quick setup

Cadela ships as a single executable (`cadela.exe` on Windows). Put it wherever you normally keep local tools.

1. Install the FreeCAD desktop app.
2. Open [GitHub Releases](https://github.com/sousandrei/cadela/releases) and extract the archive for your platform. Release builds target Windows x86-64, Linux x86-64, and Apple Silicon macOS. If no matching archive is available, [build from source](#build-from-source).
3. Point your MCP client or agent harness at the executable. Use its absolute path as the command for a local **stdio** server, with no arguments.
4. Check the FreeCAD add-on with `get_status` or `cadela status`. If it needs installation or an update, run `cadela install` or call `install_addon` with user approval. Restart FreeCAD if the result reports `restart_required`.
5. Start FreeCAD with `open_session` or `cadela open`. To verify the setup over MCP, call `create_document`, then use `create_box` to make a **30 × 20 × 5 mm** box.

## Tool categories

| Category | Examples |
| --- | --- |
| Sessions and documents | Open FreeCAD, check add-on status, and create, open, or save documents |
| Sketching and modeling | Constrain sketches, create Part solids, build Part Design features, and bind parameters |
| Components and assemblies | Insert components, apply joints, simulate motion, and create exploded views and bills of materials |
| Inspection and exchange | Inspect geometry, measure clearances, capture the viewport, import or export STEP, and export STL |
| Drawings and spreadsheets | Create TechDraw pages, views, and dimensions, and edit spreadsheet cells |
| Materials and simulation | Assign materials, configure FEM meshes, run analyses, and compare results |
| Manufacturing | Configure CAM jobs, tools, and machines, generate toolpaths, simulate stock removal, and postprocess G-code |
| Tool discovery and scripting | Search tools, inspect input schemas, check pending operations, and run FreeCAD Python |

Agents can use `search_tools` to find tools for a task and `get_tool_schema` to check their inputs.

## Build from source

Install stable Rust, then run:

```sh
git clone https://github.com/sousandrei/cadela.git
cd cadela
cargo build --release --locked
```

Use the absolute path to `target/release/cadela` (`target/release/cadela.exe` on Windows) in step 3 of [Quick setup](#quick-setup).

## The name

*Cadela* means “female dog” in Portuguese and starts with **CAD**. The logo takes its cues from Brazil’s *vira-lata caramelo*, the familiar caramel-colored mixed-breed street dog.
