"""Time the browser editor and the CLI on the benchmark projects; write results/ui.csv and charts.

Run from the repo root (Windows; .venv/bin/python on Mac and Linux):
    .venv/Scripts/python -m benchmarks.ui_timing
Writes the benchmark projects into projects/ (as `python -m benchmarks.grids` does), starts
`gridsim ui` on them, and drives the editor in headless Chrome (or Edge) with Playwright.
"""

import csv
import shutil
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from benchmarks.grids import PROJECTS_DIR, write_projects  # noqa: E402
from benchmarks.report import AXIS, HERE, INK, INK_2, SERIES, style  # noqa: E402

REDRAWS = 5  # median of this many redraws per project
# Each snippet runs in the editor page, whose functions and state are globals (app.js,
# diagram.js), and waits two animation frames so the time includes layout and paint.
NEXT_FRAME = "new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"
TIMED = {
    # One drag step or click: drawDiagram() rebuilds the whole canvas each time.
    "redraw": f"async () => {{ const t = performance.now(); drawDiagram(); await {NEXT_FRAME};"
              " return performance.now() - t; }",
    # The Solve button: POST, then redraw with result labels and build the results tables.
    "solve": f"async () => {{ const t = performance.now(); await solve(); await {NEXT_FRAME};"
             " if (!lastResult?.converged) throw new Error(document.title);"
             " return performance.now() - t; }",
    # The browser's share of Solve: the same redraw and tables, without the request.
    "results_render": f"async () => {{ const t = performance.now(); render();"
                      f" renderResults(lastResult); await {NEXT_FRAME};"
                      " return performance.now() - t; }",
    # The Save button: PUT the whole project, then redraw.
    "save": f"async () => {{ const t = performance.now(); await save(); await {NEXT_FRAME};"
            " return performance.now() - t; }",
}


def start_server() -> tuple[subprocess.Popen, str]:
    """`python -m gridsim.ui` (the same as `gridsim ui`) on a free port, once it answers."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-m", "gridsim.ui", "--dir", str(PROJECTS_DIR),
                               "--port", str(port)], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(300):
        try:
            urllib.request.urlopen(f"{url}/api/projects")
            return server, url
        except OSError:
            time.sleep(0.1)
    server.kill()
    raise SystemExit("gridsim ui did not start")


def time_editor(browser, url: str, stem: str, n_buses: int) -> dict:
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.set_default_timeout(600_000)
    start = time.perf_counter()
    page.goto(f"{url}/editor.html?project={stem}")
    page.wait_for_function(f"document.querySelectorAll('#canvas g.bus').length === {n_buses}")
    page.evaluate(f"async () => {{ await {NEXT_FRAME}; }}")
    row = {"open_ms": (time.perf_counter() - start) * 1000}
    row["redraw_ms"] = statistics.median(page.evaluate(TIMED["redraw"]) for _ in range(REDRAWS))
    for action in ("solve", "results_render", "save"):
        row[f"{action}_ms"] = page.evaluate(TIMED[action])
    row["dom_nodes"] = page.evaluate("document.getElementsByTagName('*').length")
    page.close()
    return {k: round(v, 1) for k, v in row.items()}


def time_cli(path: Path) -> float:
    """`gridsim solve <file>` with the printed results thrown away, as when sent to a file."""
    gridsim = shutil.which("gridsim", path=str(Path(sys.executable).parent))
    start = time.perf_counter()
    subprocess.run([gridsim, "solve", str(path)], stdout=subprocess.DEVNULL, check=True)
    return round((time.perf_counter() - start) * 1000, 1)


def measure() -> list[dict]:
    projects = write_projects()
    server, url = start_server()
    rows = []
    try:
        with sync_playwright() as p:
            for channel in ("chrome", "msedge"):
                try:
                    browser = p.chromium.launch(channel=channel)
                    break
                except Exception:  # not installed: try the next one
                    continue
            else:
                raise SystemExit("needs Chrome or Edge installed")
            name = f"{channel} {browser.version}"
            time_editor(browser, url, projects[0][0], len(projects[0][1].buses))  # warm-up
            for stem, project, path in projects:
                components = (len(project.generators) + len(project.loads)
                              + len(project.lines) + len(project.transformers))
                row = {"project": stem, "buses": len(project.buses), "components": components}
                row |= time_editor(browser, url, stem, len(project.buses))
                row |= {"cli_solve_ms": time_cli(path), "browser": name}
                rows.append(row)
                print(f"{stem:30} open {row['open_ms']:9,.0f}  redraw {row['redraw_ms']:8,.0f}"
                      f"  solve {row['solve_ms']:9,.0f}  save {row['save_ms']:8,.0f}"
                      f"  cli {row['cli_solve_ms']:8,.0f} ms", flush=True)
            browser.close()
    finally:
        server.kill()
    return rows


def chart(rows: list[dict]) -> None:
    sizes = [r for r in rows if "_x" not in r["project"]]
    x = [r["buses"] for r in sizes]

    def lines(ax, series, budgets):
        for color, (key, label) in zip(SERIES, series.items(), strict=False):
            y = [r[key] / 1000 for r in sizes]
            ax.plot(x, y, color=color, linewidth=2, marker="o", markersize=6,
                    markeredgecolor="white", markeredgewidth=1.5, zorder=3, label=label)
        for value, text in budgets:
            ax.axhline(value, color=AXIS, linewidth=1, linestyle="--", zorder=1)
            ax.annotate(text, (1, value), xycoords=("axes fraction", "data"), xytext=(-4, 3),
                        textcoords="offset points", ha="right", fontsize=8, color=INK_2)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlabel("Buses in the project (about 2.8 components per bus)", color=INK_2,
                      fontsize=9)

    fig, ax = plt.subplots(figsize=(7.5, 4.6), dpi=200)
    style(ax)
    lines(ax, {"open_ms": "Open project", "solve_ms": "Solve (UI, with results tables)",
               "save_ms": "Save", "cli_solve_ms": "gridsim solve (CLI)"},
          [(1, "1 s"), (10, "10 s")])
    ax.set_ylabel("Time (s)", color=INK_2, fontsize=9)
    ax.set_title("Editor actions and the CLI vs project size", loc="left", color=INK,
                 fontsize=11)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK_2, loc="lower right")
    fig.tight_layout()
    fig.savefig(HERE / "charts" / "ui_actions.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 4.0), dpi=200)
    style(ax)
    lines(ax, {"redraw_ms": "Redraw"},
          [(0.03, "30 ms: about two screen frames, the smallest this test measures"),
           (0.1, "100 ms: visible lag")])
    last = sizes[-1]
    ax.annotate(f"{last['redraw_ms'] / 1000:,.1f} s per step", (x[-1], last["redraw_ms"] / 1000),
                xytext=(-8, 0), textcoords="offset points", ha="right", va="center",
                fontsize=9, color=INK)
    ax.set_ylabel("Time per drag step or click (s)", color=INK_2, fontsize=9)
    ax.set_title("Canvas redraw time vs project size", loc="left", color=INK, fontsize=11)
    fig.tight_layout()
    fig.savefig(HERE / "charts" / "ui_redraw.png")
    plt.close(fig)


def main() -> None:
    rows = measure()
    out = HERE / "results" / "ui.csv"
    with out.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {out}")
    chart(rows)


if __name__ == "__main__":
    main()
