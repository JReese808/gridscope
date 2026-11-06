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
    """
    net = pp.create_empty_network(name=project.name, sn_mva=project.base_mva)
    bus = {b.id: pp.create_bus(net, vn_kv=b.nominal_kv, name=b.id) for b in project.buses}
    kv = {b.id: b.nominal_kv for b in project.buses}
    index = {bus_id: ("bus", i) for bus_id, i in bus.items()}

    v_set = {}  # bus id -> setpoint of its first in-service generator
    for g in project.generators:
        if g.in_service:
            v_set.setdefault(g.bus, g.v_setpoint_pu)
    slack_id = next(b.id for b in project.buses if b.is_slack)
    slack_gen = next(g for g in project.generators if g.in_service and g.bus == slack_id)
    for g in project.generators:
        vm_pu = v_set.get(g.bus, g.v_setpoint_pu)
        if g is slack_gen:
            index[g.id] = ("ext_grid", pp.create_ext_grid(net, bus[g.bus], vm_pu=vm_pu,
                                                          name=g.id))
        else:
            index[g.id] = ("gen", pp.create_gen(net, bus[g.bus], p_mw=g.p_mw, vm_pu=vm_pu,
                                                name=g.id, in_service=g.in_service))
    for ld in project.loads:
        q_mvar = ld.p_mw * math.tan(math.acos(ld.power_factor))
        index[ld.id] = ("load", pp.create_load(net, bus[ld.bus], p_mw=ld.p_mw, q_mvar=q_mvar,
                                               name=ld.id, in_service=ld.in_service))
    for ln in project.lines:
        index[ln.id] = ("line", pp.create_line_from_parameters(
            net, bus[ln.from_bus], bus[ln.to_bus], length_km=ln.length_km,
            r_ohm_per_km=ln.r_ohm_per_km, x_ohm_per_km=ln.x_ohm_per_km, c_nf_per_km=0,
            max_i_ka=99, name=ln.id, in_service=ln.in_service))
    for tr in project.transformers:
        index[tr.id] = ("trafo", pp.create_transformer_from_parameters(
            net, bus[tr.hv_bus], bus[tr.lv_bus], sn_mva=tr.rating_mva, vn_hv_kv=kv[tr.hv_bus],
            vn_lv_kv=kv[tr.lv_bus], vk_percent=tr.z_pct,
            vkr_percent=tr.z_pct / math.sqrt(1 + tr.x_r**2), pfe_kw=0, i0_percent=0,
            tap_side="hv", tap_neutral=0, tap_pos=1, tap_step_percent=(1 / tr.tap - 1) * 100,
            tap_changer_type="Ratio", name=tr.id, in_service=tr.in_service))
    net["gridsim_index"] = index
    return net
