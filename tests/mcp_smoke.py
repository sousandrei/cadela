import sys
from pathlib import Path


def main() -> None:
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tests.mcp_workflows.runner import main as run

    run()


if __name__ == "__main__":
    main()
