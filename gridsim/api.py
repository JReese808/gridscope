"""Public entry points: load_project, save_project, validate, solve."""

from gridsim.io import ProjectFileError, load_project, save_project, save_result
from gridsim.model import Bus, Generator, Line, Load, Project, Transformer
from gridsim.network import compile_network
from gridsim.results import Result, build_result
from gridsim.solver import SolveOptions, run_newton_raphson
from gridsim.validate import Issue, validate
from gridsim.ybus import build_ybus

__all__ = [
    "Bus",
    "Generator",
    "Issue",
    "Line",
    "Load",
    "Project",
    "ProjectFileError",
    "ProjectInvalidError",
    "Result",
    "SolveOptions",
    "Transformer",
    "load_project",
    "save_project",
    "save_result",
    "solve",
    "validate",
]


class ProjectInvalidError(Exception):
    """validate() found errors, so solve() stopped before compiling anything.

    `issues` is the full validate() list, errors and warnings.
    """

    def __init__(self, issues: list[Issue]):
        self.issues = issues
        errors = [i.message for i in issues if i.severity == "error"]
        super().__init__(f"Project has {len(errors)} validation error(s): {'; '.join(errors)}")


def solve(project: Project, options: SolveOptions | None = None) -> Result:
    """Validate, compile, and solve one snapshot; options=None uses the project's settings.

    Raises ProjectInvalidError on any validation error, so a Result always means a solve ran;
    check Result.converged before trusting its numbers. Validation warnings are in
    Result.issues.
    """
    issues = validate(project)
    if any(i.severity == "error" for i in issues):
        raise ProjectInvalidError(issues)
    if options is None:
        options = SolveOptions(tolerance_mw=project.tolerance_mw,
                               max_iterations=project.max_iterations)
    network = compile_network(project)
    ybus = build_ybus(network)
    state = run_newton_raphson(network, ybus[0], options)
    return build_result(project, network, ybus, state, issues)
