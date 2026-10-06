"""Build the bus admittance matrix and branch-end matrices from a Network."""

import numpy as np

from gridsim.network import Network


def build_ybus(network: Network) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (Ybus, Yf, Yt) per Design.md 6.2, dense complex: Ybus (n, n), Yf and Yt (m, n).

    Branch k has series admittance y = 1/z and tap a, an ideal ratio on its f side. The
    currents entering it at each end are I_f = a^2 y V_f - a y V_t and I_t = -a y V_f + y V_t,
    so I_f = Yf @ V and I_t = Yt @ V. Ybus adds those rows into buses f and t, plus y_sh.
    """
    n, m = len(network.bus_ids), len(network.f)
    f, t, a = network.f, network.t, network.tap
    y = 1 / network.z
    k = np.arange(m)

    yf = np.zeros((m, n), dtype=complex)
    yf[k, f] = a**2 * y
    yf[k, t] = -a * y
    yt = np.zeros((m, n), dtype=complex)
    yt[k, f] = -a * y
    yt[k, t] = y

    # np.add.at accumulates repeated (row, col) pairs, so parallel branches add up.
    ybus = np.diag(network.y_sh.astype(complex))
    np.add.at(ybus, (f, f), a**2 * y)
    np.add.at(ybus, (t, t), y)
    np.add.at(ybus, (f, t), -a * y)
    np.add.at(ybus, (t, f), -a * y)
    return ybus, yf, yt
