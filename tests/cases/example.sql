INSERT INTO project (id, name, base_mva) VALUES (1, 'Four-bus example', 100);

INSERT INTO bus (id, name, nominal_kv, is_slack) VALUES
  ('b1', 'Bus 1', 230, 1),
  ('b3', 'Bus 3', 230, 0),
  ('b4', 'Bus 4', 69, 0);

INSERT INTO generator (id, name, bus, v_setpoint_pu) VALUES ('g1', 'Plant', 'b1', 1.02);

INSERT INTO load (id, name, bus, p_mw, power_factor) VALUES ('l4', 'Town', 'b4', 40, 0.9);

INSERT INTO line (id, name, from_bus, to_bus, length_km, r_ohm_per_km, x_ohm_per_km, rating_mva)
  VALUES ('lB', 'Line B', 'b1', 'b3', 80, 0.05, 0.4, 200);

INSERT INTO transformer (id, name, hv_bus, lv_bus, rating_mva, z_pct, x_r)
  VALUES ('t1', 'Sub 230/69', 'b3', 'b4', 100, 10, 20);
