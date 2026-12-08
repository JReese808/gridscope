# gridsim

Steady-state power grid load-flow simulator. The specification is [Design.md](Design.md).

## Quick start

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
---For Windows--- .venv/Scripts/pip install -r requirements.txt
.venv/bin/gridsim ui --dir path/to/projects
```

Open the printed URL (`http://127.0.0.1:8000/`) in a browser. The start page lists the project
files (`.db`) in the folder and creates new ones. Without `--dir` it uses the current folder.
Stop the server with Ctrl+C.

From the command line: `gridsim check <project.db>` lists validation issues, and
`gridsim solve <project.db>` solves and prints the results.
