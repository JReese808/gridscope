"""Convert a project into a pandapower net (Design.md 6.1)."""

import math

import pandapower as pp

from gridsim.model import Project


def to_pandapower(project: Project) -> pp.pandapowerNet:
    """Convert a project that has passed validate() with no errors, per the section 6.1 table.

    Every element is named after its id, and net["gridsim_index"] maps each id to its
    (pandapower table, index). The slack generator (the first in-service generator on the slack
    bus) becomes the ext_grid; every other generator becomes a gen. Every generator takes the
    setpoint of the first in-service generator on its bus (section 6.3), since pandapower refuses
    different setpoints on one bus. Out-of-service elements are created with in_service=False.

    Taps follow the 6.1 table: tap_side="hv", tap_pos=1, tap_neutral=0,
    tap_step_percent=(1/tap - 1) x 100, and tap_changer_type="Ratio", without which pandapower 3
    ignores the tap. An HV-side tap changes only the ratio, matching our section 6.2 model; an
    LV-side tap would also scale the series impedance by tap^2 (see gridsim/CLAUDE.md).

    Each table is filled with one batch call (create_buses, create_gens, ...). pandapower's
    one-element create_* calls cost about 1.5 ms each, which made this conversion about 98% of
    the solve time (benchmarks/PERFORMANCE.md).
    """
    net = pp.create_empty_network(name=project.name, sn_mva=project.base_mva)
    index = {}

    def add(table, items, rows):
        """Record the pandapower row of each item, in the order the batch call created them."""
        index.update({x.id: (table, i) for x, i in zip(items, rows.tolist(), strict=True)})

    buses = project.buses
    add("bus", buses, pp.create_buses(net, len(buses), vn_kv=[b.nominal_kv for b in buses],
                                      name=[b.id for b in buses]))
    bus = {b.id: index[b.id][1] for b in buses}
    kv = {b.id: b.nominal_kv for b in buses}

    v_set = {}  # bus id -> setpoint of its first in-service generator
    for g in project.generators:
        if g.in_service:
            v_set.setdefault(g.bus, g.v_setpoint_pu)
    slack_id = next(b.id for b in buses if b.is_slack)
    slack_gen = next(g for g in project.generators if g.in_service and g.bus == slack_id)
    index[slack_gen.id] = ("ext_grid", pp.create_ext_grid(
        net, bus[slack_gen.bus], vm_pu=v_set[slack_gen.bus], name=slack_gen.id))
    gens = [g for g in project.generators if g is not slack_gen]
    add("gen", gens, pp.create_gens(
        net, [bus[g.bus] for g in gens], p_mw=[g.p_mw for g in gens],
        vm_pu=[v_set.get(g.bus, g.v_setpoint_pu) for g in gens], name=[g.id for g in gens],
        in_service=[g.in_service for g in gens]))

    loads = project.loads
    add("load", loads, pp.create_loads(
        net, [bus[ld.bus] for ld in loads], p_mw=[ld.p_mw for ld in loads],
        q_mvar=[ld.p_mw * math.tan(math.acos(ld.power_factor)) for ld in loads],
        name=[ld.id for ld in loads], in_service=[ld.in_service for ld in loads]))

    lines = project.lines
    add("line", lines, pp.create_lines_from_parameters(
        net, [bus[ln.from_bus] for ln in lines], [bus[ln.to_bus] for ln in lines],
        length_km=[ln.length_km for ln in lines], r_ohm_per_km=[ln.r_ohm_per_km for ln in lines],
        x_ohm_per_km=[ln.x_ohm_per_km for ln in lines], c_nf_per_km=0, max_i_ka=99,
        name=[ln.id for ln in lines], in_service=[ln.in_service for ln in lines]))

    trs = project.transformers
    add("trafo", trs, pp.create_transformers_from_parameters(
        net, [bus[tr.hv_bus] for tr in trs], [bus[tr.lv_bus] for tr in trs],
        sn_mva=[tr.rating_mva for tr in trs], vn_hv_kv=[kv[tr.hv_bus] for tr in trs],
        vn_lv_kv=[kv[tr.lv_bus] for tr in trs], vk_percent=[tr.z_pct for tr in trs],
        vkr_percent=[tr.z_pct / math.sqrt(1 + tr.x_r**2) for tr in trs], pfe_kw=0,
        i0_percent=0, tap_side="hv", tap_neutral=0, tap_pos=1,
        tap_step_percent=[(1 / tr.tap - 1) * 100 for tr in trs], tap_changer_type="Ratio",
        name=[tr.id for tr in trs], in_service=[tr.in_service for tr in trs]))
    net["gridsim_index"] = index
    return net
