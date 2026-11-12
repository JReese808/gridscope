// gridsim editor: holds the whole project in memory and saves it with PUT /api/projects/<name>.
// The project name comes from the page URL (editor.html?project=<name>). The diagram (diagram.js)
// and the property panel edit it; fields, field types, and new-item defaults come from the
// pydantic schema (/api/schema).
// Every edit goes through edit() or markDirty(); markDirty() also clears the results of the last
// Solve (#results), so stale numbers never show.
"use strict";

const COMPONENT_DESCRIPTIONS = {
  generators: {
    title: "Synchronous Generator (IEEE Std 315)",
    desc: "Acts as an active power source supplying real power (MW) and regulating node voltage via reactive power limits."
  },
  loads: {
    title: "Power Load (Active / Reactive)",
    desc: "Represents electrical power consumption drawing active (MW) and reactive (MVAR) power away from the grid node."
  },
  transformers: {
    title: "Power Transformer",
    desc: "Steps voltage levels up or down between differing nominal kV zones while preserving apparent power transfer."
  },
  lines: {
    title: "Transmission Line",
    desc: "Conducts power between network buses, modeled by length, series resistance (r), and inductive reactance (x)."
  },
  buses: {
    title: "Electrical Bus Node",
    desc: "A common electrical junction point connecting transmission branches and equipment, defined by its nominal operating voltage (kV)."
  }
};

const PROJECT_NAME = new URLSearchParams(location.search).get("project");
const PROJECT_URL = `/api/projects/${encodeURIComponent(PROJECT_NAME)}`;

const ID_PREFIX = { buses: "b", generators: "g", loads: "l", lines: "ln", transformers: "t" };
const BUS_REFS = new Set(["bus", "from_bus", "to_bus", "hv_bus", "lv_bus"]);
const HIDDEN = new Set(["x", "y"]); // bus canvas position: not shown, but kept when saving
// Units by field-name suffix; the first match wins, so _ohm_per_km comes before _km.
// _mvar, _deg and _a only occur in results.
const UNIT_SUFFIXES = [
  ["_ohm_per_km", "Ω/km"], ["_km", "km"], ["_kv", "kV"], ["_mw", "MW"], ["_mvar", "MVAr"],
  ["_mva", "MVA"], ["_pu", "pu"], ["_pct", "%"], ["_deg", "deg"], ["_a", "A"],
];
const OTHER_UNITS = {
  power_factor: "ratio", x_r: "ratio", tap: "ratio", tap_min: "ratio", tap_max: "ratio",
  max_iterations: "count",
};
// Decimals for result numbers by unit, shared with the CLI so the two show the same numbers.
const DECIMALS = { pu: 4, kV: 3, deg: 2, MW: 3, MVAr: 3, A: 1, "%": 1 };
const VIOLATION_UNITS = {
  voltage_low: "pu", voltage_high: "pu", overload: "%", gen_p_low: "MW", gen_p_high: "MW",
};
const BRANCH_COLUMNS = [
  "id", "kind", "p_from_mw", "q_from_mvar", "p_to_mw", "q_to_mvar", "loss_mw", "loss_mvar",
  "i_from_a", "i_to_a", "loading_pct",
];
const TOTALS_COLUMNS = ["gen_mw", "gen_mvar", "load_mw", "load_mvar", "loss_mw", "loss_mvar"];

let schema; // Project JSON schema
let project; // the project being edited, as plain JSON
let issues = []; // issues from the last load, successful save, or solve
let saveErrors = []; // [{where, msg, obj}] from the last rejected (422) save
let errorsByObject = new Map(); // project or row object -> {field, or "" for the object: msg}
let dirty = false; // unsaved edits; Solve runs on the saved file, so it saves these first
let lastResult = null; // the last Solve's result, also drawn on the canvas, until the next edit

// ---- Schema helpers ----

function componentLists() {
  return Object.keys(schema.properties).filter((f) => schema.properties[f].type === "array");
}

function settingsFields() {
  return Object.keys(schema.properties).filter((f) => schema.properties[f].type !== "array");
}

function modelFor(list) {
  return schema.$defs[schema.properties[list].items.$ref.split("/").pop()];
}

// "string", "number", "integer" or "boolean"; optional fields are anyOf [type, null].
function fieldType(prop) {
  return prop.type || prop.anyOf.find((t) => t.type !== "null").type;
}

function unitFor(field) {
  const match = UNIT_SUFFIXES.find(([suffix]) => field.endsWith(suffix));
  return match ? match[1] : OTHER_UNITS[field] || "";
}

// ---- DOM helpers ----

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  node.append(...children);
  return node;
}

function label(field) {
  const unit = unitFor(field);
  return unit ? [field, " ", el("span", { class: "unit" }, `(${unit})`)] : [field];
}

function setStatus(text, className) {
  const status = document.getElementById("status");
  status.textContent = text;
  status.className = className;
}

// ---- Editing ----

// Every edit comes through here: flag unsaved changes and drop results that no longer apply.
function markDirty() {
  dirty = true;
  lastResult = null;
  document.getElementById("results").replaceChildren();
  setStatus("Unsaved changes", "dirty");
  drawDiagram();
}

function edit(obj, field, value) {
  obj[field] = value;
  markDirty();
}

// An input bound to obj[field]. Empty number inputs send null.
function fieldInput(obj, field, prop) {
  const type = fieldType(prop);
  if (type === "boolean") {
    const box = el("input", { type: "checkbox", "aria-label": field });
    box.checked = obj[field];
    box.addEventListener("input", () => edit(obj, field, box.checked));
    return box;
  }
  const isNumber = type === "number" || type === "integer";
  const input = isNumber
    ? el("input", { type: "number", step: type === "integer" ? "1" : "any", "aria-label": field })
    : el("input", { type: "text", "aria-label": field });
  input.value = obj[field] ?? "";
  input.addEventListener("input", () => {
    const empty = input.value === "";
    edit(obj, field, isNumber ? (empty ? null : Number(input.value)) : input.value);
  });
  return input;
}

// A bus id edit renames every reference to the bus too, so it applies on change (Enter or
// leaving the field), not per keystroke, and is refused if empty or used by another bus.
function busIdInput(bus) {
  const input = el("input", { type: "text", "aria-label": "id" });
  input.value = bus.id;
  input.addEventListener("change", () => {
    const id = input.value.trim();
    if (!id || project.buses.some((b) => b !== bus && b.id === id)) {
      setStatus(`Bus id "${id}" is empty or used by another bus: not renamed`, "error");
      input.value = bus.id;
      return;
    }
    renameBus(bus, id);
    markDirty();
    render();
  });
  return input;
}

// Smallest unused prefix + n. Bus references count as used, so a new bus never picks up a
// dangling reference by accident.
function newId(prefix) {
  const used = new Set();
  for (const list of componentLists()) {
    for (const row of project[list]) {
      for (const [field, value] of Object.entries(row)) {
        if (field === "id" || BUS_REFS.has(field)) used.add(value);
      }
    }
  }
  let n = 1;
  while (used.has(prefix + n)) n++;
  return prefix + n;
}

// New rows take the model defaults; required fields without one start empty. The name starts
// as the id.
function newRow(list) {
  const row = {};
  for (const [field, prop] of Object.entries(modelFor(list).properties)) {
    row[field] = "default" in prop ? prop.default : fieldType(prop) === "string" ? "" : null;
  }
  row.id = newId(ID_PREFIX[list]);
  row.name = row.id;
  return row;
}

// The project list ("buses", "lines", ...) holding obj, or undefined.
function listOf(obj) {
  return componentLists().find((list) => project[list].includes(obj));
}

function findById(id) {
  for (const list of componentLists()) {
    const row = project[list].find((r) => r.id === id);
    if (row) return row;
  }
  return undefined;
}

// ---- Rendering ----

function render() {
  renderMessages();
  renderSettings();
  renderPanel();
  drawDiagram();
}

// A list item about a bus or component selects it when clicked.
function clickToSelect(node, obj) {
  if (!obj || obj === project) return node;
  node.classList.add("clickable");
  node.addEventListener("click", () => select(obj));
  return node;
}

function renderMessages() {
  const parts = [];
  if (saveErrors.length) {
    parts.push(
      el("p", { class: "error" },
        `Not saved: ${saveErrors.length} invalid value(s). Click one to show it.`),
      el("ul", {}, ...saveErrors.map((e) => clickToSelect(
        el("li", { class: "error" }, el("strong", {}, e.where), `: ${e.msg}`), e.obj))),
    );
  }
  const errors = issues.filter((i) => i.severity === "error").length;
  const warnings = issues.length - errors;
  parts.push(el("p", {}, "Validation (last saved project): ", issues.length
    ? `${errors} error(s), ${warnings} warning(s). Errors block solving, not saving.`
    : "no issues."));
  if (issues.length) {
    parts.push(el("ul", {}, ...issues.map((i) => clickToSelect(el("li", { class: i.severity },
      el("span", { class: `badge ${i.severity}` }, i.severity), ` ${i.message} `,
      el("code", {}, i.code)), findById(i.element)))));
  }
  document.getElementById("messages").replaceChildren(...parts);
}

// Labelled inputs for obj's `fields`. A rejected (422) value is marked, with its message.
function fieldItems(obj, props, fields) {
  const errors = errorsByObject.get(obj) || {};
  return fields.map((field) => {
    const input = field === "id" && project.buses.includes(obj)
      ? busIdInput(obj) : fieldInput(obj, field, props[field]);
    const item = el("label", {}, el("span", {}, ...label(field)), input);
    if (field in errors) {
      item.classList.add("invalid");
      item.append(el("small", { class: "error" }, errors[field]));
    }
    return item;
  });
}

function renderSettings() {
  const errors = errorsByObject.get(project) || {};
  document.getElementById("settings-fields").replaceChildren(
    ...fieldItems(project, schema.properties, settingsFields()));
  const section = document.getElementById("settings"); // project-level errors, e.g. v_min >= v_max
  section.classList.toggle("invalid", "" in errors);
  section.title = errors[""] || "";
}

// The selected bus or component (Design.md 10.8): its issues, its own fields, then a section per
// terminal with that bus's fields, or for a bus, what is attached to it.
function renderPanel() {
  const panel = document.getElementById("panel");
  const list = selected && listOf(selected);
  if (!list) {
    selected = null;
    panel.replaceChildren(el("p", { class: "hint" },
      "Click a bus or a piece of equipment to edit it. Drag equipment in from the palette."));
    return;
  }
  const model = modelFor(list);
  const errors = errorsByObject.get(selected) || {};
  const notes = issues.filter((i) => i.element === selected.id)
    .map((i) => el("p", { class: i.severity }, i.message));
  if ("" in errors) notes.unshift(el("p", { class: "error" }, errors[""])); // e.g. tap range
  const fields = Object.keys(model.properties).filter((f) => !BUS_REFS.has(f) && !HIDDEN.has(f));
  
  const parts = [];

  // Add IEEE Component Description Help Box at the top of the panel
  const info = COMPONENT_DESCRIPTIONS[list];
  if (info) {
    parts.push(el("div", { class: "component-help" },
      el("strong", {}, info.title),
      document.createTextNode(info.desc)
    ));
  }

  parts.push(
    el("h2", {}, `${model.title} ${selected.id}`), 
    ...notes,
    el("div", { class: "fields" }, ...fieldItems(selected, model.properties, fields))
  );

  if (list === "buses") {
    parts.push(...busAttachments(selected));
  } else {
    parts.push(...TERMINALS[list].map((field) => terminalSection(selected, field)));
  }
  if (list !== "buses" || !attachedTo(selected).length) {
    const item = selected;
    parts.push(el("button", { type: "button", class: "delete", onclick: () => deleteItem(item) },
      "Delete"));
  }
  panel.replaceChildren(...parts);
}

function terminalSection(row, field) {
  const bus = busById(row[field]);
  const title = TERMINAL_TITLES[field];
  const section = el("fieldset", { class: "terminal" }, el("legend", {},
    bus ? `${title}: ${bus.id}` : `${title}: ${row[field] || "none"} (missing)`));
  if (bus) {
    section.append(el("div", { class: "fields" },
      ...fieldItems(bus, modelFor("buses").properties, ["name", "nominal_kv", "is_slack"])));
  }
  const button = el("button", { type: "button", onclick: () => disconnect(row, field) },
    bus ? "Disconnect" : "Connect to a new bus");
  button.disabled = bus !== undefined && attachedTo(bus).length < 2; // nothing else on the bus
  section.append(button);
  return section;
}

function busAttachments(bus) {
  const attached = attachedTo(bus);
  if (!attached.length) return [el("p", { class: "hint" }, "Nothing is attached to this bus.")];
  return [
    el("h3", {}, "Attached"),
    el("ul", { class: "attached" }, ...attached.map(([list, row, field]) => clickToSelect(
      el("li", {}, `${modelFor(list).title} ${row.id}`,
        TERMINALS[list].length > 1 ? ` (${TERMINAL_TITLES[field]})` : ""), row))),
    el("p", { class: "hint" }, "The bus goes when the last equipment on it is deleted."),
  ];
}

// ---- Results (read-only) ----

// Calculated values are text, never inputs. A non-converged result has no numbers: only a red
// banner with the reason.
function renderResults(result) {
  const parts = [el("h2", {}, "Calculated (read-only)")];
  if (!result.converged) {
    parts.push(el("div", { class: "banner" },
      el("strong", {}, "NOT CONVERGED: no results"),
      el("p", {}, `Stopped after ${result.iterations} iterations.`),
      ...result.messages.map((m) => el("p", {}, m))));
    document.getElementById("results").replaceChildren(...parts);
    return;
  }
  const flagged = new Set(result.violations.map((v) => v.element));
  parts.push(
    el("p", {}, `Converged in ${result.iterations} iterations.`),
    ...resultTable("Buses", ["id", "v_pu", "v_kv", "angle_deg"], result.buses, flagged),
    ...resultTable("Branches", BRANCH_COLUMNS, result.branches, flagged),
    ...resultTable("Generators", ["id", "p_mw", "q_mvar"], result.generators, flagged),
    ...resultTable("Totals", TOTALS_COLUMNS, [result.totals]),
    ...resultTable("Violations", ["kind", "element", "value", "limit"],
      result.violations.map(violationRow)),
    ...resultTable("Unchecked branches (no rating)", ["id"],
      result.unchecked.map((id) => ({ id }))),
  );
  document.getElementById("results").replaceChildren(...parts);
}

// A heading and a table, or "None." when there are no rows. Rows whose id has a violation
// are highlighted.
function resultTable(title, columns, rows, flagged = new Set()) {
  const heading = el("h3", {}, title);
  if (!rows.length) return [heading, el("p", {}, "None.")];
  const head = el("tr", {}, ...columns.map((c) => el("th", unitFor(c) ? { class: "num" } : {},
    ...label(c))));
  const body = rows.map((row) => el("tr", flagged.has(row.id) ? { class: "violation" } : {},
    ...columns.map((c) => resultCell(row, c))));
  const table = el("table", {}, el("thead", {}, head), el("tbody", {}, ...body));
  return [heading, el("div", { class: "scroll" }, table)];
}

// Value and limit are shown with their unit, which depends on the kind.
function violationRow(v) {
  const unit = VIOLATION_UNITS[v.kind];
  return { ...v, value: `${fmt(v.value, unit)} ${unit}`, limit: `${fmt(v.limit, unit)} ${unit}` };
}

// Columns with a unit are numbers; the only null among them is an unrated branch's loading.
function resultCell(row, field) {
  const unit = unitFor(field);
  if (!unit) return el("td", {}, row[field]);
  return el("td", { class: "num" }, row[field] === null ? "unrated" : fmt(row[field], unit));
}

function fmt(value, unit) {
  return value.toFixed(DECIMALS[unit]);
}

// ---- Server ----

// A 422 loc is relative to the project: [] or [field] is the settings, [list, i, field?] a row.
function errorTarget(loc) {
  return loc.length < 2 ? [project, loc[0] ?? ""] : [project[loc[0]][loc[1]], loc[2] ?? ""];
}

function describe(loc) {
  if (loc.length < 2) return loc[0] ?? "settings";
  const [list, index, field] = loc;
  const id = project[list][index].id;
  return `${modelFor(list).title} ${id || `#${index + 1}`}${field ? `, ${field}` : ""}`;
}

async function save() {
  let res;
  try {
    res = await fetch(PROJECT_URL, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(project),
    });
  } catch (err) {
    setStatus(`Save failed: ${err.message}`, "error");
    return;
  }
  if (res.status === 422) {
    const detail = (await res.json()).detail;
    saveErrors = detail.map((e) => ({
      where: describe(e.loc), msg: e.msg, obj: errorTarget(e.loc)[0] }));
    errorsByObject = new Map();
    for (const { loc, msg } of detail) {
      const [obj, field] = errorTarget(loc);
      const errors = errorsByObject.get(obj) || {};
      errors[field] = errors[field] ? `${errors[field]}\n${msg}` : msg;
      errorsByObject.set(obj, errors);
    }
    setStatus("Not saved: fix the marked values", "error");
  } else if (res.ok) {
    issues = (await res.json()).issues;
    saveErrors = [];
    errorsByObject = new Map();
    dirty = false;
    setStatus("All changes saved", "");
  } else {
    setStatus(`Save failed: HTTP ${res.status}, see the server log`, "error");
    return;
  }
  render();
}

// Solve runs on the saved file: unsaved edits are saved first, and a failed save stops it.
async function solve() {
  if (dirty) {
    await save();
    if (dirty) return;
  }
  let body;
  try {
    const res = await fetch(`${PROJECT_URL}/solve`, { method: "POST" });
    if (!res.ok) throw new Error(`HTTP ${res.status}, see the server log`);
    body = await res.json();
  } catch (err) {
    setStatus(`Solve failed: ${err.message}`, "error");
    return;
  }
  if (dirty) return; // edited while solving: this result is already stale
  issues = body.issues;
  lastResult = body.result;
  render();
  if (!body.result) {
    document.getElementById("results").replaceChildren();
    setStatus("Not solved: fix the validation errors", "error");
  } else if (body.result.converged) {
    renderResults(body.result);
    setStatus("Solved: results below", "");
  } else {
    renderResults(body.result);
    setStatus("NOT CONVERGED: no results", "error");
  }
}

async function init() {
  if (!PROJECT_NAME) {
    document.getElementById("messages").replaceChildren(el("p", { class: "error" },
      "No project chosen: ", el("a", { href: "/" }, "pick one on the Projects page"), "."));
    return;
  }
  document.getElementById("title").textContent = PROJECT_NAME;
  document.title = `${PROJECT_NAME} - gridsim`;
  try {
    const [schemaRes, projectRes] = await Promise.all([fetch("/api/schema"), fetch(PROJECT_URL)]);
    if (!schemaRes.ok || !projectRes.ok) {
      const { detail } = await projectRes.json().catch(() => ({})); // 404 or 400: why
      throw new Error(detail || `HTTP ${projectRes.status}, see the server log`);
    }
    schema = await schemaRes.json();
    ({ project, issues } = await projectRes.json());
  } catch (err) {
    document.getElementById("messages").replaceChildren(
      el("p", { class: "error" }, `Could not load the project: ${err.message}`));
    return;
  }
  document.getElementById("save").addEventListener("click", save);
  document.getElementById("solve").addEventListener("click", solve);
  // Leaving (the Projects link, reload, closing the tab) with unsaved edits asks first.
  window.addEventListener("beforeunload", (event) => {
    if (dirty) event.preventDefault();
  });
  setStatus("All changes saved", "");
  setupDiagram();
  render();
}

init();