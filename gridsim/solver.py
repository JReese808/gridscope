"""Newton-Raphson load flow; returns bus voltages and convergence data."""

from dataclasses import dataclass, field

import numpy as np

from gridsim.network import Network

V_MIN_PU = 0.3  # a voltage below this means the iteration is diverging (Design.md 6.5)


@dataclass
class SolveOptions:
    """Stopping rules; api.solve fills them from the project settings (Design.md 5.1)."""

    tolerance_mw: float = 0.001
    max_iterations: int = 20


@dataclass
class SolveState:
    """Outcome of one solve (Design.md 6.5). Every field is set whether or not it converged."""

    V: np.ndarray  # complex (n,), pu bus voltages; the last finite iterate if not converged
    converged: bool
    iterations: int  # Newton updates applied to V
    max_mismatch_mw: float  # largest |F| x base_mva at V; a Q entry (MVAr) counts as MW
    worst_bus: str  # bus id of that entry
    messages: list[str] = field(default_factory=list)  # why it stopped


def run_newton_raphson(network: Network, ybus: np.ndarray, options: SolveOptions) -> SolveState:
    """Solve the load flow per Design.md 6.4 and 6.5 from a flat start. Never raises on failure.

    F stacks Re dS at the PV and PQ buses, then Im dS at the PQ buses; the unknowns are the
    angles at the PV and PQ buses, then the magnitudes at the PQ buses. Stops not converged at
    the iteration limit, on a singular Jacobian, or when an update would make a voltage
    non-finite or below V_MIN_PU (that update is discarded).
    """
    pv, pq = network.pv, network.pq
    pvpq = np.concatenate([pv, pq])
    rows = np.concatenate([pvpq, pq])  # bus index of each entry of F
    tol = options.tolerance_mw / network.base_mva

    # Flat start: the setpoint at the slack and PV buses, 1.0 pu at PQ buses, all at 0 deg.
    vm = network.v_set.copy()
    vm[pq] = 1.0
    va = np.zeros(len(vm))
    v = vm.astype(complex)
    f = _mismatch(network, ybus, v, pvpq, pq)

    iterations = 0
    converged = False
    while True:
        if np.abs(f).max(initial=0.0) < tol:
            converged = True
            message = f"Converged in {iterations} iterations."
            break
        if iterations == options.max_iterations:
            message = f"Not converged: reached the iteration limit of {options.max_iterations}."
            break
        try:
            dx = np.linalg.solve(_jacobian(ybus, v, pvpq, pq), -f)
        except np.linalg.LinAlgError:
            message = f"Not converged: the Jacobian is singular at iteration {iterations + 1}."
            break
        va_new, vm_new = va.copy(), vm.copy()
        va_new[pvpq] += dx[: len(pvpq)]
        vm_new[pq] += dx[len(pvpq):]
        v_new = vm_new * np.exp(1j * va_new)
        if not (np.isfinite(v_new).all() and (vm_new >= V_MIN_PU).all()):
            message = (f"Not converged: diverging, update {iterations + 1} gave a voltage below "
                       f"{V_MIN_PU} pu or not finite; keeping the voltages from before it.")
            break
        va, vm, v = va_new, vm_new, v_new
        iterations += 1
        f = _mismatch(network, ybus, v, pvpq, pq)

    if f.size:
        k = int(np.argmax(np.abs(f)))
        worst, max_mismatch = rows[k], abs(f[k])
    else:  # only the slack bus: nothing to solve
        worst, max_mismatch = network.slack, 0.0
    return SolveState(
        V=v,
        converged=converged,
        iterations=iterations,
        max_mismatch_mw=float(max_mismatch * network.base_mva),
        worst_bus=network.bus_ids[worst],
        messages=[message],
    )


def _mismatch(network: Network, ybus: np.ndarray, v: np.ndarray, pvpq: np.ndarray,
              pq: np.ndarray) -> np.ndarray:
    """F = [Re dS[pvpq], Im dS[pq]] with dS = V * conj(Ybus V) - S_spec (section 6.4)."""
    ds = v * np.conj(ybus @ v) - network.s_spec
    return np.concatenate([ds[pvpq].real, ds[pq].imag])


def _jacobian(ybus: np.ndarray, v: np.ndarray, pvpq: np.ndarray, pq: np.ndarray) -> np.ndarray:
    """J from the section 6.4 matrix forms of dS/dtheta and dS/d|V|, ordered like F and x."""
    diag_v = np.diag(v)
    diag_i = np.diag(ybus @ v)
    diag_vn = np.diag(v / np.abs(v))
    ds_dva = 1j * diag_v @ np.conj(diag_i - ybus @ diag_v)
    ds_dvm = diag_v @ np.conj(ybus @ diag_vn) + np.conj(diag_i) @ diag_vn
    return np.block([
        [ds_dva[np.ix_(pvpq, pvpq)].real, ds_dvm[np.ix_(pvpq, pq)].real],
        [ds_dva[np.ix_(pq, pvpq)].imag, ds_dvm[np.ix_(pq, pq)].imag],
    ])
