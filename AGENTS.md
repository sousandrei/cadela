# Repository instructions

- Use Conventional Commits.
- Add documentation only when explicitly requested. Keep the README focused on the project and quick setup.
- Comment only where the code is difficult to understand on its own.
- Keep local agent skills out of Git.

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
