"""Command-line interface: `gridsim check`, `gridsim solve`, and `gridsim ui`."""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from gridsim.api import (
    Issue,
    Project,
    ProjectFileError,
    ProjectInvalidError,
    Result,
    load_project,
    save_result,
    solve,
    validate,
)

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_NOT_CONVERGED = 3  # argparse uses 2 for usage errors

EXIT_CODES_HELP = """\
exit codes:
  0  OK (warnings and limit violations still exit 0)
  1  project file unreadable or invalid (validation errors), or --out not writable
  2  usage error
  3  solve did not converge: the printed numbers are unreliable
"""

# Display rounding, shared with the UI so both show the same numbers: pu 4 decimals, kV 3,
# angle 2, MW and MVAr 3, A 1, % 1. Result values themselves are never rounded.
# Violation kind -> (decimals, unit) of its value and limit.
VIOLATION_FORMAT = {
    "voltage_low": (4, "pu"),
    "voltage_high": (4, "pu"),
    "overload": (1, "%"),
    "gen_p_low": (3, "MW"),
    "gen_p_high": (3, "MW"),
}


def main(argv: list[str] | None = None) -> int:
    """Run one command and return its exit code (EXIT_CODES_HELP)."""
    parser = argparse.ArgumentParser(
        prog="gridsim", description="Steady-state power grid load flow.",
        epilog=EXIT_CODES_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser(
        "check", help="print the project's validation issues", epilog=EXIT_CODES_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    check.add_argument("project", help="project file (.db)")
    solve_cmd = commands.add_parser(
        "solve", help="validate and solve one snapshot, then print the results",
        epilog=EXIT_CODES_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    solve_cmd.add_argument("project", help="project file (.db)")
    solve_cmd.add_argument("--out", metavar="RESULT_JSON",
                           help="also write the result as JSON, even when not converged")
    ui = commands.add_parser(
        "ui", help="serve the projects in a folder to the browser editor (http://127.0.0.1)")
    ui.add_argument("--dir", default=".",
                    help="folder of project .db files (default: the current folder)")
    ui.add_argument("--port", type=int, default=8000, help="default: 8000")
    args = parser.parse_args(argv)

    if args.command == "ui":
        if not Path(args.dir).is_dir():
            return _error(f"not a folder: {args.dir}")
        from gridsim.ui.__main__ import serve  # imported here so check and solve skip FastAPI

        serve(args.dir, args.port)
        return EXIT_OK

    try:
        project = load_project(args.project)
    except ProjectFileError as exc:
        return _error(str(exc))
    except ValidationError as exc:
        bad = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']} (got {e['input']!r})"
                        for e in exc.errors())
        return _error(f"{args.project}: bad value in project file: {bad}")

    if args.command == "check":
        return _check(project)
    return _solve(project, args.out)


def _check(project: Project) -> int:
    issues = validate(project)
    _print_issues(issues)
    return EXIT_INVALID if any(i.severity == "error" for i in issues) else EXIT_OK


def _solve(project: Project, out: str | None) -> int:
    try:
        result = solve(project)
    except ProjectInvalidError as exc:
        _print_issues(exc.issues)
        errors = sum(i.severity == "error" for i in exc.issues)
        return _error(f"project has {errors} validation error(s); not solved")
    _print_result(result)
    if out is not None:
        try:
            save_result(result, out)
        except OSError as exc:
            return _error(f"cannot write result file: {exc}")
    return EXIT_OK if result.converged else EXIT_NOT_CONVERGED


def _error(message: str) -> int:
    sys.stdout.flush()  # keep the message after anything already printed, even when piped
    print(f"gridsim: error: {message}", file=sys.stderr)
    return EXIT_INVALID


def _print_issues(issues: list[Issue]) -> None:
    if not issues:
        print("No issues.")
        return
    _table(["severity", "code", "element", "message"],
           [[i.severity, i.code, i.element or "-", i.message] for i in issues], text_columns=4)


def _print_result(r: Result) -> None:
    mismatch = f"max mismatch {r.max_mismatch_mw:.2e} MW at bus {r.worst_mismatch_bus}"
    if r.converged:
        print(f"Converged in {r.iterations} iterations; {mismatch}.")
    else:
        print("NOT CONVERGED: results unreliable")
        print(f"Stopped after {r.iterations} iterations; {mismatch}.")
        for message in r.messages:
            print(message)
        print("The numbers below come from the last iteration, not a solution. Do not use them.")

    _section("Buses")
    _table(["id", "V (pu)", "V (kV)", "angle (deg)"],
           [[b.id, f"{b.v_pu:.4f}", f"{b.v_kv:.3f}", f"{b.angle_deg:.2f}"] for b in r.buses])

    _section("Branches")
    _table(["id", "kind", "P from (MW)", "Q from (MVAr)", "P to (MW)", "Q to (MVAr)",
            "loss (MW)", "I from (A)", "I to (A)", "loading (%)"],
           [[br.id, br.kind, f"{br.p_from_mw:.3f}", f"{br.q_from_mvar:.3f}",
             f"{br.p_to_mw:.3f}", f"{br.q_to_mvar:.3f}", f"{br.loss_mw:.3f}",
             f"{br.i_from_a:.1f}", f"{br.i_to_a:.1f}",
             "unrated" if br.loading_pct is None else f"{br.loading_pct:.1f}"]
            for br in r.branches], text_columns=2)

    _section("Generators")
    _table(["id", "P (MW)", "Q (MVAr)"],
           [[g.id, f"{g.p_mw:.3f}", f"{g.q_mvar:.3f}"] for g in r.generators])

    if r.converged:  # not converged: the NOT CONVERGED block stands in place of the totals
        t = r.totals
        _section("Totals")
        _table(["total", "P (MW)", "Q (MVAr)"],
               [["generation", f"{t.gen_mw:.3f}", f"{t.gen_mvar:.3f}"],
                ["load", f"{t.load_mw:.3f}", f"{t.load_mvar:.3f}"],
                ["losses", f"{t.loss_mw:.3f}", f"{t.loss_mvar:.3f}"]])

    print()
    if r.violations:
        print("Violations")
        rows = []
        for v in r.violations:
            decimals, unit = VIOLATION_FORMAT[v.kind]
            rows.append([v.kind, v.element, f"{v.value:.{decimals}f} {unit}",
                         f"{v.limit:.{decimals}f} {unit}"])
        _table(["kind", "element", "value", "limit"], rows, text_columns=2)
    else:
        print("Violations: none")

    print()
    print(f"Unchecked branches (no rating): {', '.join(r.unchecked) or 'none'}")

    print()
    if r.issues:
        print("Warnings")
        _print_issues(r.issues)
    else:
        print("Warnings: none")


def _section(title: str) -> None:
    print()
    print(title)


def _table(headers: list[str], rows: list[list[str]], text_columns: int = 1) -> None:
    """Print a compact table: the first `text_columns` columns left-aligned, the rest right."""
    widths = [max(map(len, column)) for column in zip(headers, *rows, strict=True)]
    for row in [headers, ["-" * w for w in widths], *rows]:
        cells = [cell.ljust(w) if k < text_columns else cell.rjust(w)
                 for k, (cell, w) in enumerate(zip(row, widths, strict=True))]
        print("  ".join(cells).rstrip())
