-- T2: the section 3.3 four-bus example in full. b1-b2-b3 form a 230 kV loop (lines A, B, C);
-- t1 steps b3 down to b4 at 69 kV. g1, lB, t1 and l4 use the section 5.8 values.
-- Sized so T2 converges comfortably but T4 (every load x 5) is past voltage collapse
-- (pandapower nose point at roughly 3.6 x these loads).
INSERT INTO project (id, name, base_mva) VALUES (1, 'T2 four-bus example', 100);

INSERT INTO bus (id, name, nominal_kv, is_slack) VALUES
  ('b1', 'Bus 1', 230, 1),
  ('b2', 'Bus 2', 230, 0),
  ('b3', 'Bus 3', 230, 0),
  ('b4', 'Bus 4', 69, 0);

INSERT INTO generator (id, name, bus, v_setpoint_pu) VALUES ('g1', 'Plant', 'b1', 1.02);

INSERT INTO load (id, name, bus, p_mw, power_factor) VALUES
  ('l2', 'Industrial park', 'b2', 150, 0.9),
  ('l4', 'Town', 'b4', 40, 0.9);

INSERT INTO line (id, name, from_bus, to_bus, length_km, r_ohm_per_km, x_ohm_per_km, rating_mva)
  VALUES
  ('lA', 'Line A', 'b1', 'b2', 100, 0.05, 0.4, 200),
  ('lB', 'Line B', 'b1', 'b3', 80, 0.05, 0.4, 200),
  ('lC', 'Line C', 'b2', 'b3', 80, 0.05, 0.4, 200);

INSERT INTO transformer (id, name, hv_bus, lv_bus, rating_mva, z_pct, x_r)
  VALUES ('t1', 'Sub 230/69', 'b3', 'b4', 100, 10, 20);
