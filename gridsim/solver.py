"""Run pandapower's Newton-Raphson load flow on a converted net (Design.md 6.4, 6.5)."""

from dataclasses import dataclass, field

import pandapower as pp


@dataclass
class SolveOptions:
    """Stopping rules; api.solve fills them from the project settings (Design.md 5.1)."""

    tolerance_mw: float = 0.001
    max_iterations: int = 20


@dataclass
class SolveState:
    """Outcome of one load flow (Design.md 6.5). The numbers are in the net's res_* tables."""

    converged: bool
    iterations: int  # Newton updates applied
    messages: list[str] = field(default_factory=list)  # why it stopped


def run_load_flow(net: pp.pandapowerNet, options: SolveOptions) -> SolveState:
    """Solve `net` in place from a flat start. Never raises on non-convergence.

    pandapower compares tolerance_mva with the per-unit mismatch, so tolerance_mw / sn_mva is
    the largest bus mismatch allowed, in MW and MVAr. pandapower stops unconverged only at the
    iteration limit, and then writes no results.
    """
    try:
        # numba=False only silences pandapower's "numba not installed" warning.
        pp.runpp(net, algorithm="nr", init="flat", trafo_model="pi",
                 tolerance_mva=options.tolerance_mw / net.sn_mva,
                 max_iteration=options.max_iterations, numba=False)
    except pp.LoadflowNotConverged:
        return SolveState(converged=False, iterations=net._ppc["iterations"], messages=[
            f"Not converged: reached the iteration limit of {options.max_iterations}."])
    iterations = net._ppc["iterations"]
    return SolveState(converged=True, iterations=iterations,
                      messages=[f"Converged in {iterations} iterations."])
