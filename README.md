# gridsim

Steady-state power grid load-flow simulator. The specification is [Design.md](Design.md).

## Quick start

### Setting up environment

```sh
python3 -m venv .venv

### For Mac and Linux
source .venv/bin/activate
pip install -r requirements.txt

### For Windows
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Activating virtual environment

```sh
### For Mac and Linux
source .venv/bin/activate

### For Windows
.venv\Scripts\Activate.ps1
```

### Starting project
```sh
### For Mac and Linux
gridsim ui --dir path/to/projects

### For Windows
gridsim ui --dir path/to/projects
```

Open the printed URL (`http://127.0.0.1:8000/`) in a browser. The start page lists the project
files (`.db`) in the folder and creates new ones. Without `--dir` it uses the current folder.
Stop the server with Ctrl+C.

From the command line: `gridsim check <project.db>` lists validation issues, and
`gridsim solve <project.db>` solves and prints the results.
