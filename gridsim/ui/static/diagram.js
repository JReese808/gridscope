// gridsim one-line diagram (Design.md sections 10.6 and 10.7). Loaded before app.js and shares its
// globals (project, markDirty, render, newRow, ...). Positions live only on buses (bus.x, bus.y,
// in canvas px); every other shape is drawn relative to its buses. The user never places a bus:
// dropping equipment creates its buses, and releasing a bus dot on another dot merges the two.
"use strict";

const SVG_NS = "http://www.w3.org/2000/svg";
const TERMINALS = {
  generators: ["bus"], loads: ["bus"], lines: ["from_bus", "to_bus"],
  transformers: ["hv_bus", "lv_bus"],
};
const TERMINAL_TITLES = {
  bus: "Bus", from_bus: "From bus", to_bus: "To bus", hv_bus: "HV bus", lv_bus: "LV bus",
};
const DROP_OFFSETS = { // px from the drop point to each new terminal bus, in TERMINALS order
  generators: [[0, 0]], loads: [[0, 0]], lines: [[0, 0], [150, 0]],
  transformers: [[0, 0], [0, 100]],
};
const SNAP = 12; // px: a bus dot released this close to another dot merges into it
const CLICK = 3; // px: a press that moves less than this is a click, which selects
const STUB = 50; // px from a bus dot to its generator or load symbol
const SPREAD = 40; // px between generators (or loads) side by side on one bus
const GRID = { x0: 100, y0: 100, dx: 180, dy: 160, columns: 6 }; // buses with no position yet

let selected = null; // the selected bus or component object
let calc = null; // the last Solve's numbers by element id while drawing (resultLabels), or null
let drag = null; // {target, start, origins, moved} while the pointer is down on a shape

// ---- Topology ----

function busById(id) {
  return project.buses.find((b) => b.id === id);
}

function newBus(x, y) {
  const bus = newRow("buses");
  Object.assign(bus, { x, y });
  project.buses.push(bus);
  return bus;
}

// [list, row, field] for every terminal attached to `bus`.
function attachedTo(bus) {
  const attached = [];
  for (const [list, fields] of Object.entries(TERMINALS)) {
    for (const row of project[list]) {
      for (const field of fields) if (row[field] === bus.id) attached.push([list, row, field]);
    }
  }
  return attached;
}

function renameBus(bus, id) {
  for (const [, row, field] of attachedTo(bus)) row[field] = id;
  bus.id = id;
}

function busAt(x, y, except) {
  return project.buses.find((b) => b !== except && b.x !== null && b.y !== null &&
    Math.hypot(b.x - x, b.y - y) <= SNAP);
}

// Merge bus `from` into bus `into`: every reference moves to `into` and `from` is deleted. `into`
// keeps its id, name, and kV, takes `from`'s kV if it has none, and is slack if either was.
// Returns false, changing nothing, if a branch would end up with both ends on one bus.
function mergeBuses(from, into) {
  for (const list of ["lines", "transformers"]) {
    for (const row of project[list]) {
      const [a, b] = TERMINALS[list].map((field) => row[field]);
      const [a2, b2] = [a, b].map((id) => (id === from.id ? into.id : id));
      if (a !== b && a2 === b2) return false;
    }
  }
  for (const [, row, field] of attachedTo(from)) row[field] = into.id;
  if (into.nominal_kv === null) into.nominal_kv = from.nominal_kv;
  into.is_slack = into.is_slack || from.is_slack;
  project.buses.splice(project.buses.indexOf(from), 1);
  fillLineKv();
  return true;
}

// A line never changes voltage, so a line end with no kV takes the kV of its other end.
function fillLineKv() {
  for (const line of project.lines) {
    const [a, b] = [busById(line.from_bus), busById(line.to_bus)];
    if (!a || !b) continue;
    if (a.nominal_kv === null) a.nominal_kv = b.nominal_kv;
    else if (b.nominal_kv === null) b.nominal_kv = a.nominal_kv;
  }
}

// Palette drop: the component plus one new bus per terminal; a new bus that lands on an
// existing dot merges into it. The new component is selected.
function dropEquipment(list, x, y) {
  const row = newRow(list);
  project[list].push(row);
  const buses = DROP_OFFSETS[list].map(([dx, dy]) => newBus(x + dx, y + dy));
  TERMINALS[list].forEach((field, i) => { row[field] = buses[i].id; });
  for (const bus of buses) {
    const other = busAt(bus.x, bus.y, bus);
    if (other) mergeBuses(bus, other);
  }
  selected = row;
  markDirty();
  render();
}

// Delete a component, then any of its buses that nothing refers to anymore; or delete a bus
// (the panel offers that only for a bus with nothing attached).
function deleteItem(obj) {
  const list = listOf(obj);
  const buses = list === "buses" ? [] : TERMINALS[list].map((f) => busById(obj[f]));
  project[list].splice(project[list].indexOf(obj), 1);
  for (const bus of new Set(buses)) {
    if (bus && !attachedTo(bus).length) project.buses.splice(project.buses.indexOf(bus), 1);
  }
  selected = null;
  markDirty();
  render();
}

// Move one terminal to a new bus 40 px away with a copy of the old bus's kV. A terminal whose bus
// is missing gets a new bus next to its other terminal's bus.
function disconnect(row, field) {
  const old = busById(row[field]);
  const anchor = old || TERMINALS[listOf(row)].map((f) => busById(row[f])).find(Boolean) ||
    { x: GRID.x0, y: GRID.y0 };
  const bus = newBus(anchor.x + 40, anchor.y + 40);
  if (old) bus.nominal_kv = old.nominal_kv;
  row[field] = bus.id;
  markDirty();
  render();
}

function select(obj) {
  selected = obj;
  drawDiagram();
  renderPanel();
}

// Buses without a position (files built from SQL or with the table editor) go on a grid in list
// order. Not an edit: the positions are saved with the next Save.
function placeUnplacedBuses() {
  project.buses.forEach((bus, i) => {
    if (bus.x === null || bus.y === null) {
      bus.x = GRID.x0 + (i % GRID.columns) * GRID.dx;
      bus.y = GRID.y0 + Math.floor(i / GRID.columns) * GRID.dy;
    }
  });
}

// ---- Drawing ----

function svgEl(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

// Calculated labels (Design.md 10.10): bus voltages, branch loading, and violations of the last
// Solve, by element id. A non-converged result has none.
function resultLabels() {
  if (!lastResult) return null;
  return {
    buses: new Map(lastResult.buses.map((b) => [b.id, b])),
    branches: new Map(lastResult.branches.map((b) => [b.id, b])),
    violations: new Set(lastResult.violations.map((v) => v.element)),
  };
}

// A calculated value: its own colour, text only, never an input.
function resultText(x, y, text) {
  return svgEl("text", { x, y, class: "result" }, text);
}

// The branch's loading label, or nothing for an unrated branch or when there is no result.
function loadingText(branch, x, y) {
  const r = calc?.branches.get(branch.id);
  return r && r.loading_pct !== null ? [resultText(x, y, `${fmt(r.loading_pct, "%")} %`)] : [];
}

// "error" for a rejected (422) value or a validation error on obj, "warning" for a warning only.
function issueSeverity(obj) {
  const mine = issues.filter((i) => i.element === obj.id);
  if (errorsByObject.has(obj) || mine.some((i) => i.severity === "error")) return "error";
  return mine.length ? "warning" : null;
}

// A shape group: classes for its type, out-of-service, issue, and selection state, and a press
// handler.
function shape(kind, obj, target, ...children) {
  const classes = [kind];
  if (obj.in_service === false) classes.push("out");
  const severity = issueSeverity(obj);
  if (severity) classes.push(`has-${severity}`);
  if (calc?.violations.has(obj.id)) classes.push("violation");
  if (obj === selected) classes.push("selected");
  const g = svgEl("g", { class: classes.join(" "), "data-id": obj.id }, ...children);
  g.addEventListener("pointerdown", (event) => startDrag(event, { obj, ...target }));
  return g;
}

function drawDiagram() {
  const svg = document.getElementById("canvas");
  if (!project) return;
  calc = resultLabels();
  const branches = [];
  const injections = [];
  for (const line of project.lines) {
    const [a, b] = [busById(line.from_bus), busById(line.to_bus)];
    if (a && b) branches.push(drawLine(line, a, b));
  }
  for (const tr of project.transformers) {
    const [hv, lv] = [busById(tr.hv_bus), busById(tr.lv_bus)];
    if (hv && lv) branches.push(drawTransformer(tr, hv, lv));
  }
  for (const bus of project.buses) {
    for (const [list, side] of [["generators", -1], ["loads", 1]]) {
      const rows = project[list].filter((row) => row.bus === bus.id);
      rows.forEach((row, i) => {
        const x = bus.x + (i - (rows.length - 1) / 2) * SPREAD;
        injections.push(list === "generators"
          ? drawGenerator(row, bus, x, bus.y - STUB) : drawLoad(row, bus, x, bus.y + STUB));
      });
    }
  }
  const snapTo = drag?.moved && drag.target.merge &&
    busAt(drag.target.merge.x, drag.target.merge.y, drag.target.merge);
  const buses = project.buses.map((bus) => drawBus(bus, bus === snapTo));
  svg.replaceChildren(...branches, ...injections, ...buses);
}

function drawBus(bus, snap) {
  const kv = bus.nominal_kv === null ? "no kV" : `${bus.nominal_kv} kV`;
  const r = calc?.buses.get(bus.id); // the voltage goes under the name, both above the dot
  const voltage = r
    ? [resultText(bus.x + 10, bus.y - 8, `${fmt(r.v_pu, "pu")} pu · ${fmt(r.v_kv, "kV")} kV`)]
    : [];
  const g = shape("bus", bus, { buses: [bus], merge: bus },
    svgEl("circle", { cx: bus.x, cy: bus.y, r: 6, class: bus.nominal_kv === null ? "hollow" : "" }),
    svgEl("text", { x: bus.x + 10, y: bus.y - (r ? 22 : 8) }, `${bus.name || bus.id} · ${kv}`),
    ...voltage);
  if (snap) g.classList.add("snap");
  return g;
}

function drawGenerator(gen, bus, x, y) {
  return shape("generator", gen, { buses: [bus], merge: bus },
    svgEl("line", { x1: bus.x, y1: bus.y, x2: x, y2: y + 12, class: "stub" }),
    svgEl("circle", { cx: x, cy: y, r: 12, fill: "none", stroke: "currentColor", "stroke-width": "2" }),
    svgEl("text", { x, y: y + 5, "text-anchor": "middle", class: "symbol", "font-family": "sans-serif", "font-size": "14", "font-weight": "bold", fill: "currentColor" }, "G"),
    svgEl("text", { x: x + 18, y: y - 10 }, gen.name || gen.id));
}

function drawLoad(load, bus, x, y) {
  return shape("load", load, { buses: [bus], merge: bus },
    svgEl("line", { x1: bus.x, y1: bus.y, x2: x, y2: y - 13, class: "stub" }),
    svgEl("polyline", { 
      points: `${x},${y-13} ${x},${y-10} ${x-8},${y-7} ${x+8},${y-4} ${x-8},${y-1} ${x+8},${y+2} ${x-8},${y+5} ${x+8},${y+8} ${x},${y+10} ${x},${y+13}`,
      fill: "none", stroke: "currentColor", "stroke-width": "2", "stroke-linejoin": "round" 
    }),
    svgEl("text", { x: x + 16, y: y + 14 }, load.name || load.id));
}

function drawTransformer(tr, hv, lv) {
  const [mx, my] = [(hv.x + lv.x) / 2, (hv.y + lv.y) / 2];
  const length = Math.hypot(lv.x - hv.x, lv.y - hv.y) || 1;
  const angle = Math.atan2(lv.y - hv.y, lv.x - hv.x) * (180 / Math.PI);
  const [ux, uy] = [(lv.x - hv.x) / length * 9, (lv.y - hv.y) / length * 9]; // edge offset
  
  return shape("transformer", tr, { buses: hv === lv ? [hv] : [hv, lv], merge: null },
    svgEl("line", { x1: hv.x, y1: hv.y, x2: mx - ux, y2: my - uy, class: "stub" }),
    svgEl("line", { x1: mx + ux, y1: my + uy, x2: lv.x, y2: lv.y, class: "stub" }),
    svgEl("g", { transform: `translate(${mx}, ${my}) rotate(${angle})` },
      svgEl("path", { d: "M -9,-2 C -9,-10 -3,-10 -3,-2 C -3,-10 3,-10 3,-2 C 3,-10 9,-10 9,-2", fill: "none", stroke: "currentColor", "stroke-width": "2" }),
      svgEl("path", { d: "M -9,2 C -9,10 -3,10 -3,2 C -3,10 3,10 3,2 C 3,10 9,10 9,2", fill: "none", stroke: "currentColor", "stroke-width": "2" })
    ),
    svgEl("text", { x: mx + 20, y: my - 4 }, tr.name || tr.id),
    ...loadingText(tr, mx + 20, my + 10));
}

function drawLine(line, a, b) {
  const attrs = { x1: a.x, y1: a.y, x2: b.x, y2: b.y };
  return shape("line", line, { buses: a === b ? [a] : [a, b], merge: null },
    svgEl("line", { ...attrs, class: "hit" }), // wide and transparent: an easier click target
    svgEl("line", attrs),
    svgEl("text", { x: (a.x + b.x) / 2 + 6, y: (a.y + b.y) / 2 + 16 }, line.name || line.id),
    ...loadingText(line, (a.x + b.x) / 2 + 6, (a.y + b.y) / 2 + 30));
}

// ---- Pointer and palette ----

function svgPoint(event) {
  const svg = document.getElementById("canvas");
  const p = new DOMPoint(event.clientX, event.clientY)
    .matrixTransform(svg.getScreenCTM().inverse());
  return { x: p.x, y: p.y };
}

// target: {obj, buses (moved together), merge (the bus that may merge on release, or null)}
function startDrag(event, target) {
  event.stopPropagation();
  event.preventDefault();
  const origins = target.buses.map((b) => [b.x, b.y]);
  drag = { target, start: svgPoint(event), origins, moved: false };
  window.addEventListener("pointermove", onDragMove);
  window.addEventListener("pointerup", onDragEnd, { once: true });
}

function onDragMove(event) {
  const p = svgPoint(event);
  const [dx, dy] = [p.x - drag.start.x, p.y - drag.start.y];
  if (!drag.moved && Math.hypot(dx, dy) < CLICK) return;
  drag.moved = true;
  drag.target.buses.forEach((bus, i) => {
    bus.x = Math.round(drag.origins[i][0] + dx);
    bus.y = Math.round(drag.origins[i][1] + dy);
  });
  drawDiagram();
}

function onDragEnd() {
  window.removeEventListener("pointermove", onDragMove);
  const { target, origins, moved } = drag;
  drag = null;
  if (!moved) {
    select(target.obj);
    return;
  }
  const from = target.merge;
  const into = from && busAt(from.x, from.y, from);
  if (into && !mergeBuses(from, into)) { // refused: back to where the drag started
    target.buses.forEach((bus, i) => { [bus.x, bus.y] = origins[i]; });
  }
  markDirty();
  render();
}

function setupDiagram() {
  placeUnplacedBuses();
  const svg = document.getElementById("canvas");
  svg.addEventListener("pointerdown", () => select(null)); // empty canvas: shapes stop the event
  for (const item of document.querySelectorAll("#palette [data-list]")) {
    item.addEventListener("dragstart", (event) => {
      event.dataTransfer.setData("text/plain", item.dataset.list);
    });
  }
  svg.addEventListener("dragover", (event) => event.preventDefault());
  svg.addEventListener("drop", (event) => {
    event.preventDefault();
    const list = event.dataTransfer.getData("text/plain");
    if (!(list in TERMINALS)) return;
    const p = svgPoint(event);
    dropEquipment(list, Math.round(p.x), Math.round(p.y));
  });
}