"""Launch the UI: python -m gridsim.ui [--dir DIR] [--port 8000], the same as `gridsim ui`."""

import sys
from pathlib import Path

import uvicorn

from gridsim import cli
from gridsim.ui.server import create_app


def serve(projects_dir: str, port: int) -> None:
    """Serve the projects in `projects_dir` at http://127.0.0.1:<port>/ until Ctrl+C."""
    app = create_app(projects_dir)
    print(f"gridsim UI: open http://127.0.0.1:{port}/ in your browser "
          f"(projects in {Path(projects_dir).resolve()}). Press Ctrl+C to stop.", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    sys.exit(cli.main(["ui", *sys.argv[1:]]))
