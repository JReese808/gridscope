"""Launch the editor: python -m gridsim.ui <project.db> [--port 8000]."""

import argparse

import uvicorn

from gridsim.api import ProjectFileError
from gridsim.ui.server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m gridsim.ui", description="Edit a gridsim project in the browser."
    )
    parser.add_argument("project", help="project .db file; created if missing")
    parser.add_argument("--port", type=int, default=8000, help="default: 8000")
    args = parser.parse_args()
    try:
        app = create_app(args.project)
    except ProjectFileError as exc:
        parser.exit(1, f"error: {exc}\n")
    print(f"Editing {args.project} at http://127.0.0.1:{args.port}/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
