"""Charts and key-metric tables from results/<label>.csv files.

Run from the repo root (Windows; .venv/bin/python on Mac and Linux):
    .venv/Scripts/python -m benchmarks.report before after
Writes charts/solve_time.png and charts/where_time_goes.png, and prints markdown tables.
"""

import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
STAGES = {"validate": "Validate", "convert": "Convert to pandapower",
          "load_flow": "Newton-Raphson", "results": "Read results"}
FIT_MAX_BUSES = 1200  # fit on grids up to the components sweep's size; larger ones test it
BUDGETS_S = (1, 10)

# Reference palette, light mode (dataviz skill): categorical slots in fixed order, chart ink.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
INK, INK_2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def read(label: str) -> list[dict]:
    with (HERE / "results" / f"{label}.csv").open() as f:
        return [{k: v if k in ("sweep", "python", "pandapower", "cpu") else float(v)
                 for k, v in row.items()} for row in csv.DictReader(f)]


def fit(rows: list[dict]) -> np.ndarray:
    """Least squares solve_ms ~ fixed + per_bus * buses + per_component * components."""
    used = [r for r in rows if r["buses"] <= FIT_MAX_BUSES]
    a = np.array([[1, r["buses"], r["components"]] for r in used])
    return np.linalg.lstsq(a, np.array([r["solve_ms"] for r in used]), rcond=None)[0]


def predict(coef: np.ndarray, row: dict) -> float:
    return coef[0] + coef[1] * row["buses"] + coef[2] * row["components"]


def largest_within(rows: list[dict], budget_ms: float) -> str:
    """Largest standard-mix grid (buses sweep) that solves in budget, log-log interpolated."""
    sweep = [r for r in rows if r["sweep"] == "buses"]
    if sweep[-1]["solve_ms"] <= budget_ms:
        return f"> {sweep[-1]['buses']:,.0f} buses (largest measured)"
    x = np.log([r["buses"] for r in sweep])
    y = np.log([r["solve_ms"] for r in sweep])
    buses = float(np.exp(np.interp(np.log(budget_ms), y, x)))
    return f"about {buses:,.0f} buses"


def style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=9)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def chart_solve_time(data: dict[str, list[dict]]) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 4.6), dpi=200)
    style(ax)
    for color, (label, rows) in zip(SERIES, data.items(), strict=False):
        sweep = [r for r in rows if r["sweep"] == "buses"]
        x = [r["buses"] for r in sweep]
        y = [r["solve_ms"] / 1000 for r in sweep]
        ax.plot(x, y, color=color, linewidth=2, marker="o", markersize=6,
                markeredgecolor="white", markeredgewidth=1.5, zorder=3)
        ax.annotate(f"{label.capitalize()}  {y[-1]:,.1f} s", (x[-1], y[-1]), xytext=(8, 0),
                    textcoords="offset points", va="center", fontsize=9, color=INK)
    for budget in BUDGETS_S:
        ax.axhline(budget, color=AXIS, linewidth=1, linestyle="--", zorder=1)
        ax.annotate(f"{budget} s", (1, budget), xycoords=("axes fraction", "data"),
                    xytext=(-2, 3), textcoords="offset points", ha="right", fontsize=8,
                    color=INK_2)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Buses in the grid (about 2.8 components per bus)", color=INK_2, fontsize=9)
    ax.set_ylabel("Solve time, api.solve (s)", color=INK_2, fontsize=9)
    ax.set_title("Solve time vs grid size", loc="left", color=INK, fontsize=11)
    ax.margins(x=0.05)
    ax.set_xlim(right=ax.get_xlim()[1] * 3)  # room for the end labels
    fig.tight_layout()
    fig.savefig(HERE / "charts" / "solve_time.png")
    plt.close(fig)


def chart_where_time_goes(data: dict[str, list[dict]]) -> None:
    """Share of api.solve per stage at the components sweep's base grid (split 1)."""
    fig, ax = plt.subplots(figsize=(7.5, 2.6), dpi=200)
    labels = list(data)
    for y, label in enumerate(labels):
        row = next(r for r in data[label] if r["sweep"] == "components" and r["split"] == 1)
        total = sum(row[f"{s}_ms"] for s in STAGES)
        left = 0.0
        for color, stage in zip(SERIES, STAGES, strict=False):
            share = row[f"{stage}_ms"] / total * 100
            ax.barh(y, share, left=left, color=color, height=0.55, edgecolor="white",
                    linewidth=2, label=STAGES[stage] if y == 0 else None)
            if share >= 8:
                ax.text(left + share / 2, y, f"{share:.0f}%", ha="center", va="center",
                        fontsize=8, color="#0b0b0b" if color == SERIES[3] else "white")
            left += share
        ax.text(101, y, f"{total:,.0f} ms", va="center", fontsize=9, color=INK)
    buses = int(next(r["buses"] for r in data[labels[0]] if r["sweep"] == "components"))
    ax.set_yticks(range(len(labels)), [s.capitalize() for s in labels], color=INK, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlim(0, 112)
    ax.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=9, left=False)
    ax.set_title(f"Where the solve time goes, {buses:,} buses", loc="left", color=INK,
                 fontsize=11)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=4, frameon=False,
              fontsize=8, labelcolor=INK_2)
    fig.tight_layout()
    fig.savefig(HERE / "charts" / "where_time_goes.png")
    plt.close(fig)


def tables(data: dict[str, list[dict]]) -> None:
    labels = list(data)
    print("\n### Buses sweep (ms, median)\n")
    print("| Buses | Components | " + " | ".join(
        f"{lb.capitalize()} solve | {lb.capitalize()} UI solve" for lb in labels) + " |")
    print("|---" * (2 + 2 * len(labels)) + "|")
    for i, row in enumerate(r for r in data[labels[0]] if r["sweep"] == "buses"):
        others = [[r for r in data[lb] if r["sweep"] == "buses"][i] for lb in labels]
        cells = " | ".join(f"{o['solve_ms']:,.1f} | {o['ui_solve_ms']:,.1f}" for o in others)
        print(f"| {row['buses']:,.0f} | {row['components']:,.0f} | {cells} |")
    for lb in labels:
        rows = data[lb]
        print(f"\n### {lb.capitalize()}: stages (ms, median)\n")
        print("| Sweep | Buses | Components | Iterations | " + " | ".join(STAGES)
              + " | solve | save | load | ui_solve |")
        print("|---" * (8 + len(STAGES)) + "|")
        for r in rows:
            cells = " | ".join(f"{r[f'{s}_ms']:,.1f}" for s in (*STAGES, "solve", "save",
                                                                   "load", "ui_solve"))
            print(f"| {r['sweep']} | {r['buses']:,.0f} | {r['components']:,.0f} | "
                  f"{r['iterations']:.0f} | {cells} |")
        coef = fit(rows)
        print(f"\n{lb}: solve ~ {coef[0]:,.1f} ms + {coef[1]:.4f} ms/bus "
              f"+ {coef[2]:.4f} ms/component (fit on <= {FIT_MAX_BUSES:,} buses)")
        for r in rows:
            if r["buses"] > FIT_MAX_BUSES:
                p = predict(coef, r)
                print(f"  projection check {r['buses']:,.0f} buses: predicted {p:,.0f} ms, "
                      f"measured {r['solve_ms']:,.0f} ms ({(p / r['solve_ms'] - 1):+.0%})")
        for budget in BUDGETS_S:
            print(f"  largest grid within {budget} s: {largest_within(rows, budget * 1000)}")
        print(f"  machine: {rows[0]['cpu']}, Python {rows[0]['python']}, "
              f"pandapower {rows[0]['pandapower']}")


def main() -> None:
    labels = sys.argv[1:] or ["before", "after"]
    data = {label: read(label) for label in labels}
    (HERE / "charts").mkdir(exist_ok=True)
    chart_solve_time(data)
    chart_where_time_goes(data)
    tables(data)


if __name__ == "__main__":
    main()
