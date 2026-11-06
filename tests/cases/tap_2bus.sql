-- Two-bus tap case: a 69 kV slack feeds a 13.8 kV load through one transformer on tap 0.95.
-- Small enough to solve the section 6.2 tap model in closed form (tests/test_reference.py).
INSERT INTO project (id, name, base_mva) VALUES (1, 'Two-bus transformer tap', 100);

INSERT INTO bus (id, name, nominal_kv, is_slack) VALUES
  ('b1', 'Utility 69 kV', 69, 1),
  ('b2', 'Plant 13.8 kV', 13.8, 0);

INSERT INTO generator (id, name, bus, v_setpoint_pu) VALUES ('g1', 'Utility', 'b1', 1.03);

INSERT INTO load (id, name, bus, p_mw, power_factor) VALUES ('l2', 'Plant load', 'b2', 12, 0.9);

INSERT INTO transformer (id, name, hv_bus, lv_bus, rating_mva, z_pct, x_r, tap)
  VALUES ('t1', 'Main 69/13.8 kV', 'b1', 'b2', 20, 8, 12, 0.95);
