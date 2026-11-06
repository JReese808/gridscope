-- T3: radial plant grid. 69 kV utility slack, 10 MVA 69/13.8 kV main transformer, 13.8 kV gas
-- turbine (PV bus), short 13.8 kV cable to a 5 MVA 13.8/4.16 kV unit substation, loads at 0.85 pf.
INSERT INTO project (id, name, base_mva) VALUES (1, 'T3 plant grid', 100);

INSERT INTO bus (id, name, nominal_kv, is_slack) VALUES
  ('b1', 'Utility 69 kV', 69, 1),
  ('b2', 'Main switchgear 13.8 kV', 13.8, 0),
  ('b3', 'Process switchgear 13.8 kV', 13.8, 0),
  ('b4', 'MCC 4.16 kV', 4.16, 0);

INSERT INTO generator (id, name, bus, p_mw, v_setpoint_pu, p_min_mw, p_max_mw) VALUES
  ('g1', 'Utility', 'b1', 0, 1.0, NULL, NULL),
  ('g2', 'Gas turbine', 'b2', 4, 1.0, 1, 5);

INSERT INTO load (id, name, bus, p_mw, power_factor) VALUES
  ('l1', 'Process loads 13.8 kV', 'b2', 3, 0.85),
  ('l2', 'Motors 4.16 kV', 'b4', 3.4, 0.85);

INSERT INTO line (id, name, from_bus, to_bus, length_km, r_ohm_per_km, x_ohm_per_km, rating_mva)
  VALUES ('c1', 'Cable to process switchgear', 'b2', 'b3', 0.8, 0.13, 0.13, 7.5);

INSERT INTO transformer (id, name, hv_bus, lv_bus, rating_mva, z_pct, x_r) VALUES
  ('t1', 'Main 69/13.8 kV', 'b1', 'b2', 10, 7.5, 15),
  ('t2', 'Unit sub 13.8/4.16 kV', 'b3', 'b4', 5, 6.0, 11);
