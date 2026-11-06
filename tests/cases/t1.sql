-- T1: two buses, slack with a generator, one line, one load. Small enough to check by hand.
INSERT INTO project (id, name, base_mva) VALUES (1, 'T1 two-bus', 100);

INSERT INTO bus (id, name, nominal_kv, is_slack) VALUES
  ('b1', 'Source', 69, 1),
  ('b2', 'Load', 69, 0);

INSERT INTO generator (id, name, bus, v_setpoint_pu) VALUES ('g1', 'Utility', 'b1', 1.0);

INSERT INTO load (id, name, bus, p_mw, power_factor) VALUES ('l1', 'Feeder load', 'b2', 20, 0.9);

INSERT INTO line (id, name, from_bus, to_bus, length_km, r_ohm_per_km, x_ohm_per_km, rating_mva)
  VALUES ('L1', 'Line 1', 'b1', 'b2', 10, 0.1, 0.4, 60);
