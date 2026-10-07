// gridsim start page: list the project files in the served folder, open one, or create one.
"use strict";

function editorUrl(name) {
  return `editor.html?project=${encodeURIComponent(name)}`;
}

function item(className, ...children) {
  const li = document.createElement("li");
  if (className) li.className = className;
  li.append(...children);
  return li;
}

async function listProjects() {
  const list = document.getElementById("projects");
  let projects;
  try {
    const res = await fetch("/api/projects");
    if (!res.ok) throw new Error(`HTTP ${res.status}, see the server log`);
    ({ projects } = await res.json());
  } catch (err) {
    list.replaceChildren(item("error", `Could not list the projects: ${err.message}`));
    return;
  }
  if (!projects.length) {
    list.replaceChildren(item("muted", "No projects in this folder yet."));
    return;
  }
  list.replaceChildren(...projects.map(({ name, modified }) => {
    const link = document.createElement("a");
    link.href = editorUrl(name);
    link.textContent = name;
    const when = document.createElement("span");
    when.className = "muted";
    when.textContent = ` saved ${modified.replace("T", " ")}`;
    return item("", link, when);
  }));
}

// Create <name>.db and open it; a taken or invalid name is reported beside the field.
async function createProject(event) {
  event.preventDefault();
  const name = document.getElementById("new-name").value.trim();
  const error = document.getElementById("new-error");
  error.textContent = "";
  let res;
  try {
    res = await fetch("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
  } catch (err) {
    error.textContent = `Not created: ${err.message}`;
    return;
  }
  if (res.status === 201) {
    location.href = editorUrl(name);
    return;
  }
  const { detail } = await res.json().catch(() => ({}));
  error.textContent = typeof detail === "string" ? detail : `Not created: HTTP ${res.status}`;
}

document.getElementById("new-project").addEventListener("submit", createProject);
listProjects();
