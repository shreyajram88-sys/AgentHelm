"use strict";

// The pages beside the runs. Shared helpers are in workspace.js.

function preference(name, value) {
  try {
    if (value !== undefined) localStorage.setItem(`agenthelm.${name}`, value);
    return localStorage.getItem(`agenthelm.${name}`) || "";
  } catch {
    return ""; // Storage can be switched off in the browser.
  }
}

function table(headings, rows) {
  const wrap = make("div", "table");
  const node = make("table");
  const head = make("tr");
  head.append(...headings.map((text) => {
    const cell = make("th", "", text);
    cell.scope = "col";
    return cell;
  }));
  node.append(head, ...rows.map((cells) => {
    const row = make("tr");
    row.append(...cells.map((cell) => {
      const box = make("td");
      box.append(cell);
      return box;
    }));
    return row;
  }));
  wrap.append(node);
  return wrap;
}

function facts(rows) {
  const list = make("dl");
  list.append(...rows.flatMap(([name, value]) => [make("dt", "", name), make("dd", "", String(value))]));
  return list;
}

function button(text, action, className = "button") {
  const node = make("button", className, text);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function runLink(run) {
  return button(`#${run.number}: ${run.title}`, () => open(run.number), "link");
}

function size(bytes) {
  return bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
}

function day(text) {
  return new Date(text).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function secretField(text, autocomplete) {
  const label = make("label", "", text);
  const input = make("input");
  input.type = "password";
  input.autocomplete = autocomplete;
  input.required = true;
  label.append(input);
  return { label, input };
}

// A small form that shows the server's refusal beside its button.
function secretCard(title, note, fields, action, send) {
  const card = make("form", "card");
  const problem = make("p", "problem");
  problem.setAttribute("role", "alert");
  card.append(make("h2", "", title), make("p", "note", note), ...fields.map((field) => field.label),
    problem, make("button", "button", action));
  card.addEventListener("submit", async (event) => {
    event.preventDefault();
    problem.textContent = "";
    try {
      await send();
      card.reset();
    } catch (error) {
      problem.textContent = error.message;
    }
  });
  return card;
}

function liveCard() {
  const card = make("section", "card");
  if (!session.owner) {
    card.append(make("h2", "", "Get your own AgentHelm"),
      make("p", "", session.runs_left === null ? "Get real answers with your own Groq key."
        : `Free runs left here: ${session.runs_left}. Your own copy has no run limit and gives real answers with your own Groq key.`),
      button("Show me how", () => showOwnCopy("Your own copy has no run limit and gives real answers, with your own Groq key."), "button primary"));
    return card;
  }
  card.append(make("h2", "", "Live mode"), make("p", "", session.live_available
    ? "On for your account, because you own this server. Choose Live or Mock at the top before you start a run."
    : "Switched off on this server, so every run gives a sample answer. To turn it on, run python -m app.setup on the server and restart it."));
  return card;
}

// For an owner who signs in with another account or from another device.
function ownerCard() {
  const key = secretField("Access key", "off");
  return secretCard("Is this your server?", "Only for the person who runs it. Paste AGENTHELM_ACCESS_KEY from its .env file to use Live here. This is not a Groq key.",
    [key], "Unlock Live", async () => {
      await call("/api/owner", { access_key: key.input.value });
      session = await call("/api/session");
      drawSession();
      toast("Live mode is unlocked for your account.");
      go("settings");
    });
}

function installCard() {
  const card = make("section", "card");
  const text = make("p", "", installer.text());
  text.dataset.installText = "";
  const install = make("button", "button", "Install the app");
  install.type = "button";
  install.dataset.install = "";
  install.hidden = !installer.prompt;
  card.append(make("h2", "", "App on this device"), text, install);
  return card;
}

function accountCards() {
  const cards = [];
  const old = secretField("Current password", "current-password");
  const next = secretField("New password (8 characters or more)", "new-password");
  cards.push(secretCard("Password", "Changing it signs out your other devices.", [old, next], "Change password", async () => {
    await call("/api/password", { current: old.input.value, new: next.input.value });
    toast("Your password was changed.");
  }));
  const account = make("section", "card");
  account.append(make("h2", "", "Account"), make("p", "", session.email),
    button("Delete account", () => {
      $("account-form").reset();
      $("account-problem").textContent = "";
      $("account-dialog").showModal();
    }));
  cards.push(account);
  return cards;
}

async function deleteAccount(event) {
  event.preventDefault();
  try {
    await call("/api/account/delete", { password: $("account-password").value });
    location.replace("/login");
  } catch (error) {
    $("account-problem").textContent = error.message;
  }
}

const PAGES = {
  dashboard: { title: "Dashboard", async build() {
    const { totals, runs } = await call("/api/dashboard");
    if (!runs.length) return [make("p", "note", "No runs yet. Start one and its results will be counted here.")];
    const numbers = make("ul", "numbers");
    for (const [label, value] of [
      ["Runs", totals.runs], ["Completed", totals.completed], ["Waiting for you", totals.waiting],
      ["Drafts sent back", totals.sent_back], ["Tokens used", totals.tokens],
    ]) {
      const item = make("li");
      item.append(make("strong", "", value.toLocaleString("en")), make("span", "", label));
      numbers.append(item);
    }
    return [numbers, make("h2", "", "All runs"), table(
      ["Run", "Status", "Mode", "Iterations", "Time", "Started"],
      runs.map((run) => [runLink(run), LABELS[run.status], run.mode === "live" ? "Live" : "Mock",
        String(run.iteration), clock(run.seconds), day(run.created)]),
    )];
  } },

  tools: { title: "Tool Registry", async build() {
    const { tools } = await call("/api/tools");
    const intro = make("p", "note", "Agents can use only the tools they are allowed to. Every input is checked, and slow tools are stopped. You can try each one here.");
    return [intro, ...tools.map((tool) => {
      const card = make("form", "card");
      card.append(make("h2", "", tool.name.replaceAll("_", " ")), make("p", "", tool.description),
        facts([["Allowed agents", tool.agents.map((name) => NAMES[name] || name).join(", ")], ["Time limit", `${tool.timeout} seconds`]]));
      const inputs = tool.fields.map((field) => {
        const label = make("label", "", field.name.replaceAll("_", " "));
        const input = make("input");
        input.type = field.type === "integer" || field.type === "number" ? "number" : "text";
        input.name = field.name;
        label.append(input);
        card.append(label);
        return input;
      });
      const result = make("pre");
      result.setAttribute("role", "status");
      const send = make("button", "button", "Try it");
      card.append(send, result);
      card.addEventListener("submit", async (event) => {
        event.preventDefault();
        const values = {};
        for (const input of inputs) {
          if (input.value) values[input.name] = input.type === "number" ? Number(input.value) : input.value;
        }
        try {
          const reply = await call(`/api/tools/${tool.name}`, { values });
          result.textContent = reply.success ? JSON.stringify(reply.output, null, 2) : `Refused: ${reply.error}`;
        } catch (error) {
          result.textContent = error.message;
        }
      });
      return card;
    })];
  } },

  storage: { title: "Memory & Storage", async build() {
    const saved = await call("/api/storage");
    const intro = make("p", "note", "Every run is saved after each step, so it can be resumed. Keys are never saved.");
    const about = facts([["Saved runs", saved.runs.length], ["Space used", saved.runs.length ? size(saved.bytes) : "None"]]);
    if (!saved.runs.length) return [intro, about];
    return [intro, about, table(["Run", "Status", "Size", "Started", "Delete"], saved.runs.map((run) => {
      const remove = button("Delete", () => askToDelete(run));
      remove.disabled = run.status === "running";
      remove.setAttribute("aria-label", `Delete run ${run.number}`);
      return [runLink(run), LABELS[run.status], size(run.bytes), day(run.created), remove];
    }))];
  } },

  evaluator: { title: "Evaluator", async build() {
    const { result, tests } = await call("/api/evaluator");
    const intro = make("p", "note", "These tests give AgentHelm problems on purpose and check what it does. They use scripted replies, no key and no tokens, so they measure AgentHelm's own checks, not a real model.");
    const start = button(result ? "Run the tests again" : `Run ${tests || "the"} tests`, async () => {
      start.disabled = true;
      start.textContent = "Running the tests, about 10 seconds";
      try {
        await call("/api/evaluator", undefined, "POST");
      } catch (error) {
        toast(error.message);
      }
      if ($("section").textContent === "Evaluator") go("evaluator");
    }, "button primary");
    const parts = [intro, start];
    if (!result) return parts;
    parts.push(make("h2", "", `${result.handled} of ${result.total} handled`),
      make("p", "note", `Finished ${day(result.finished)} in ${result.seconds} seconds.`),
      table(["Group", "Handled"], result.groups.map((item) => [item.group, `${item.handled} of ${item.total}`])));
    if (result.missed.length) {
      parts.push(make("h2", "", "Not handled"), table(["Group", "Test", "Known before"],
        result.missed.map((item) => [item.group, item.name, item.known ? "Yes" : "No, this is new"])));
    }
    return parts;
  } },

  settings: { title: "Settings", async build() {
    const server = await call("/api/settings");
    const card = make("section", "card");
    card.append(make("h2", "", "New runs"), make("p", "note", "Saved in this browser."));
    const option = (text, name, on, off, disabled = false) => {
      const label = make("label", "option");
      const box = make("input");
      box.type = "checkbox";
      box.checked = preference(name) === on;
      box.disabled = disabled;
      box.addEventListener("change", () => {
        preference(name, box.checked ? on : off);
        if (name === "mode") setMode(box.checked ? "live" : "mock");
        toast("Saved.");
      });
      label.append(box, text);
      return label;
    };
    const liveLabel = session.live_available ? "Start in live mode"
      : `Start in live mode (off, because ${session.can_unlock_live ? "only the owner can use it" : "this server is in mock mode"})`;
    card.append(option("Ask me before publishing an answer", "approval", "yes", "no"),
      option(liveLabel, "mode", "live", "mock", !session.live_available));
    const limit = (value, unit) => (value ? `${value.toLocaleString("en")} ${unit}` : "No limit");
    const about = make("section", "card");
    about.append(make("h2", "", "Server"), make("p", "note", "Set in the server's .env file, so they cannot be changed from a browser."), facts([
      ["Mode", server.live_available ? "Live and mock" : "Mock only"],
      ["Model provider", server.provider === "groq" ? "Groq" : "OpenAI"],
      ["Model", server.model || "Not chosen"],
      ["API key", server.key_set ? "Set" : "Not set"],
      ["Tokens per run", limit(server.max_tokens, "tokens")],
      ["Requests per run", limit(server.max_requests, "requests")],
      ["Time per run", limit(server.max_seconds, "seconds")],
      ["Live runs per hour", limit(server.max_live_runs_per_hour, "runs")],
      ["Rewrites after a review", server.max_retries],
      ["Always ask before publishing", server.always_ask ? "Yes" : "No"],
    ]));
    const live = liveCard();
    live.id = "live-card";
    live.tabIndex = -1;
    return [live, card, installCard(), ...accountCards(), about, ...(session.can_unlock_live ? [ownerCard()] : [])];
  } },
};

async function go(name) {
  if (name === "runs") {
    if (current) return open(current.number);
    const { runs } = await call("/api/runs");
    if (runs[0]) return open(runs[0].number);
    history.replaceState(null, "", location.pathname);
    return showView("empty");
  }
  clearTimeout(timer);
  wanted = 0;
  showView("page", name);
  history.replaceState(null, "", `#${name}`);
  document.title = `${PAGES[name].title} - AgentHelm`;
  const heading = make("h1", "", PAGES[name].title);
  try {
    const parts = await PAGES[name].build();
    if (location.hash === `#${name}`) $("page").replaceChildren(heading, ...parts);
  } catch (error) {
    $("page").replaceChildren(heading, make("p", "problem", error.message));
  }
}

// Opens what the address names: a run number or a page.
function follow(name) {
  if (Object.hasOwn(PAGES, name)) return go(name);
  return Number(name) ? open(Number(name)) : go("runs");
}

function askToDelete(run) {
  $("delete").dataset.number = run.number;
  $("delete-text").textContent = `Run #${run.number}, "${run.title}", and its saved files will be deleted. This cannot be undone.`;
  $("delete-dialog").showModal();
}

async function deleteRun() {
  const number = Number($("delete").dataset.number);
  try {
    await call(`/api/runs/${number}`, undefined, "DELETE");
    if (current && current.number === number) {
      current = null;
      shown = "";
    }
    toast(`Run #${number} was deleted.`);
  } catch (error) {
    toast(error.message);
  }
  $("delete-dialog").close();
  await drawRecent();
  go("storage");
}
