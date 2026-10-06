// gridsim editor: holds the whole project in memory and saves it with PUT /api/project.
// Columns, field types, and new-row defaults come from the pydantic schema (/api/schema).
// Every edit goes through edit() or markDirty(); markDirty() also clears #results (chunk 9b).
"use strict";

const ID_PREFIX = { buses: "b", generators: "g", loads: "l", lines: "ln", transformers: "t" };
const BUS_REFS = new Set(["bus", "from_bus", "to_bus", "hv_bus", "lv_bus"]);
const HIDDEN = new Set(["x", "y"]); // bus canvas position: not shown, but kept when saving
// Units by field-name suffix; the first match wins, so _ohm_per_km comes before _km.
const UNIT_SUFFIXES = [
  ["_ohm_per_km", "Ω/km"], ["_km", "km"], ["_kv", "kV"], ["_mw", "MW"],
  ["_mva", "MVA"], ["_pu", "pu"], ["_pct", "%"],
];
const OTHER_UNITS = {
  power_factor: "ratio", x_r: "ratio", tap: "ratio", tap_min: "ratio", tap_max: "ratio",
  max_iterations: "count",
};

let schema; // Project JSON schema
let project; // the project being edited, as plain JSON
let issues = []; // validation issues from the last load or successful save
let saveErrors = []; // [{where, msg}] from the last rejected (422) save
let errorsByObject = new Map(); // project or row object -> {field, or "" for the object: msg}
let dirty = false; // unsaved edits; chunk 9b's Solve runs on the saved file, so it needs this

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
  document.getElementById("results").replaceChildren();
  setStatus("Unsaved changes", "dirty");
}

function edit(obj, field, value) {
  obj[field] = value;
  if (field === "id" && project.buses.includes(obj)) refreshBusSelects();
  markDirty();
}

// An input bound to obj[field]. Empty number inputs send null.
function fieldInput(obj, field, prop) {
  const type = fieldType(prop);
  if (BUS_REFS.has(field)) {
    const select = el("select", { "data-busref": "", "aria-label": field });
    fillBusOptions(select, obj[field]);
    select.addEventListener("input", () => {
      edit(obj, field, select.value);
      fillBusOptions(select, select.value);
    });
    return select;
  }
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

// Options are the current bus ids, saved or not. A value that is not one of them stays
// selected, labelled "(missing)", so a dangling reference is never silently changed.
function fillBusOptions(select, value) {
  const ids = [...new Set(project.buses.map((b) => b.id).filter((id) => id))];
  const options = ids.map((id) => el("option", { value: id }, id));
  const known = ids.includes(value);
  if (!known) {
    options.unshift(el("option", { value: value ?? "" }, value ? `${value} (missing)` : "(none)"));
  }
  select.replaceChildren(...options);
  select.value = value ?? "";
  select.classList.toggle("missing", !known);
}

function refreshBusSelects() {
  for (const select of document.querySelectorAll("select[data-busref]")) {
    fillBusOptions(select, select.value);
  }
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

// New rows take the model defaults; required fields without one start empty.
function addRow(list) {
  const row = {};
  for (const [field, prop] of Object.entries(modelFor(list).properties)) {
    row[field] = "default" in prop ? prop.default : fieldType(prop) === "string" ? "" : null;
  }
  row.id = newId(ID_PREFIX[list]);
  project[list].push(row);
  markDirty();
  render();
}

function deleteRow(list, row) {
  project[list].splice(project[list].indexOf(row), 1);
  markDirty();
  render();
}

// ---- Rendering ----

function render() {
  renderMessages();
  renderSettings();
  document.getElementById("tables").replaceChildren(...componentLists().map(renderTable));
}

function renderMessages() {
  const parts = [];
  if (saveErrors.length) {
    parts.push(
      el("p", { class: "error" }, `Not saved: ${saveErrors.length} invalid value(s), marked below.`),
      el("ul", {}, ...saveErrors.map((e) =>
        el("li", { class: "error" }, el("strong", {}, e.where), `: ${e.msg}`))),
    );
  }
  const errors = issues.filter((i) => i.severity === "error").length;
  const warnings = issues.length - errors;
  parts.push(el("p", {}, "Validation (last saved project): ", issues.length
    ? `${errors} error(s), ${warnings} warning(s). Errors block solving, not saving.`
    : "no issues."));
  if (issues.length) {
    parts.push(el("ul", {}, ...issues.map((i) => el("li", { class: i.severity },
      el("span", { class: `badge ${i.severity}` }, i.severity), ` ${i.message} `,
      el("code", {}, i.code)))));
  }
  document.getElementById("messages").replaceChildren(...parts);
}

function renderSettings() {
  const errors = errorsByObject.get(project) || {};
  const fields = settingsFields().map((field) => {
    const input = fieldInput(project, field, schema.properties[field]);
    const item = el("label", {}, el("span", {}, ...label(field)), input);
    if (field in errors) {
      item.classList.add("invalid");
      item.title = errors[field];
    }
    return item;
  });
  document.getElementById("settings-fields").replaceChildren(...fields);
  const section = document.getElementById("settings"); // project-level errors, e.g. v_min >= v_max
  section.classList.toggle("invalid", "" in errors);
  section.title = errors[""] || "";
}

function renderTable(list) {
  const model = modelFor(list);
  const fields = Object.keys(model.properties).filter((f) => !HIDDEN.has(f));
  const head = el("tr", {}, el("th"), ...fields.map((f) => el("th", {}, ...label(f))), el("th"));
  const rows = project[list].map((row) => renderRow(list, row, fields, model));
  return el("section", {},
    el("h2", {}, schema.properties[list].title),
    el("div", { class: "scroll" }, el("table", {}, el("thead", {}, head), el("tbody", {}, ...rows))),
    el("button", { type: "button", onclick: () => addRow(list) }, `Add ${model.title.toLowerCase()}`),
  );
}

function renderRow(list, row, fields, model) {
  const errors = errorsByObject.get(row) || {};
  const rowIssues = issues.filter((i) => i.element === row.id);
  const rowErrors = rowIssues.filter((i) => i.severity === "error").map((i) => i.message);
  if ("" in errors) rowErrors.unshift(errors[""]); // object-level 422, e.g. tap outside its range
  const rowWarnings = rowIssues.filter((i) => i.severity === "warning").map((i) => i.message);

  const mark = el("td", { class: "mark" }); // badges, with the messages as a tooltip
  for (const [severity, messages] of [["error", rowErrors], ["warning", rowWarnings]]) {
    if (messages.length) {
      mark.append(el("span", { class: `badge ${severity}`, title: messages.join("\n") }, severity));
    }
  }

  const tr = el("tr", {}, mark);
  if (rowErrors.length) tr.classList.add("has-error");
  else if (rowWarnings.length) tr.classList.add("has-warning");
  for (const field of fields) {
    const td = el("td", {}, fieldInput(row, field, model.properties[field]));
    if (field in errors) {
      td.classList.add("invalid");
      td.title = errors[field];
    }
    tr.append(td);
  }
  const onclick = () => deleteRow(list, row);
  tr.append(el("td", {}, el("button", { type: "button", class: "delete", onclick }, "Delete")));
  return tr;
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
  return `${list} row ${index + 1}${id ? ` (${id})` : ""}${field ? `, ${field}` : ""}`;
}

async function save() {
  let res;
  try {
    res = await fetch("/api/project", {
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
    saveErrors = detail.map((e) => ({ where: describe(e.loc), msg: e.msg }));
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

async function init() {
  try {
    const [schemaRes, projectRes] = await Promise.all([fetch("/api/schema"), fetch("/api/project")]);
    if (!schemaRes.ok || !projectRes.ok) {
      throw new Error(`HTTP ${projectRes.status}, see the server log`);
    }
    schema = await schemaRes.json();
    ({ project, issues } = await projectRes.json());
  } catch (err) {
    document.getElementById("messages").replaceChildren(
      el("p", { class: "error" }, `Could not load the project: ${err.message}`));
    return;
  }
  document.getElementById("save").addEventListener("click", save);
  setStatus("All changes saved", "");
  render();
}

init();
