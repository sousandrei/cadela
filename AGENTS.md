# Repository instructions

- Use Conventional Commits.
- Add documentation only when explicitly requested. Keep the README focused on the project and quick setup.
- Comment only where the code is difficult to understand on its own.
- Keep local agent skills out of Git.
- Rust owns MCP schemas, wire formats, and public input validation. Keep Python lean and compatible with FreeCAD's embedded runtime. Decode bridge requests defensively and keep modeling and live document checks on FreeCAD's GUI thread.

Run all checks from the repository root before every commit. Resolve any failures before committing and report the results.

```text
cargo fmt --all -- --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked ty check
uv run --locked python -m unittest discover -s tests/python
```
