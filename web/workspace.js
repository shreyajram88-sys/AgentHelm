"use strict";

const LABELS = {
  running: "In progress", paused: "Paused", awaiting_approval: "Waiting for you",
  completed: "Completed", rejected: "Rejected", failed: "Failed",
};
let session = { owner: false, runs_left: null, live_available: false, can_unlock_live: false };
let mode = "mock";
let current = null; // The run on the screen.
let shown = ""; // Its last drawn content, so nothing is redrawn while a person reads or types.
let timer = 0;
let wanted = 0; // The run that should be on the screen; 0 on other pages.

async function call(url, body, method = body ? "POST" : "GET") {
  const options = { method };
  if (body) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  let reply;
  try {
    reply = await fetch(url, options);
  } catch {
    throw new Error("The server could not be reached.");
  }
  const data = await reply.json().catch(() => null);
  if (reply.ok && data) return data;
  if (reply.status === 401) {
    location.replace("/login");
    throw new Error("Please sign in.");
  }
  const detail = data && data.detail;
  if (Array.isArray(detail)) throw new Error(detail.map((item) => item.msg).join(" "));
  throw new Error(typeof detail === "string" ? detail : "Something went wrong on the server.");
}

function clock(seconds) {
  const two = (value) => String(value).padStart(2, "0");
  return `${two(Math.floor(seconds / 60))}:${two(seconds % 60)}`;
}

// Turns the few Markdown marks the agents use into elements; everything else stays text.
function formatted(text) {
  const nodes = [];
  let list = null;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const heading = line.match(/^(#{1,6})\s+(.*)/);
    const item = line.match(/^[-*]\s+(.*)/);
    if (!item) list = null;
    if (!line) continue;
    const node = make(item ? "li" : heading ? (heading[1].length === 1 ? "h3" : "h4") : "p");
    const content = item ? item[1] : heading ? heading[2] : line;
    content.split(/\*\*(.+?)\*\*/).forEach((part, index) => {
      node.append(index % 2 ? make("strong", "", part) : part);
    });
    if (item) {
      if (!list) nodes.push(list = make("ul"));
      list.append(node);
    } else {
      nodes.push(node);
    }
  }
  return nodes;
}

function outputTitle(run) {
  const { kind, version } = run.output;
  if (run.status === "awaiting_approval") return "Answer (waiting for your approval)";
  if (kind === "answer") return run.mode === "mock" ? "Sample answer" : "Published answer";
  const working = run.status === "running" ? "In progress" : LABELS[run.status];
  if (kind === "writing") return `Generated draft (v${version}, ${working.toLowerCase()})`;
  if (kind === "analysis") return "Comparison, before the draft is written";
  if (kind === "research") return "Research notes, before the draft is written";
  return "Nothing written yet";
}

function drawTimes(run) {
  $("elapsed").textContent = `${clock(run.seconds)} elapsed`;
}

function draw(run) {
  current = run;
  drawTimes(run);
  const content = JSON.stringify({ ...run, seconds: 0 });
  if (content === shown) return;
  shown = content;

  $("crumb").textContent = `#${run.number} \u00b7 ${run.title}`;
  $("title").textContent = `Run #${run.number}: ${run.title}`;
  $("status").textContent = LABELS[run.status] + (run.iteration > 1 ? ` \u00b7 Iteration ${run.iteration}` : "");
  $("status").dataset.status = run.status;
  $("tokens").textContent = run.mode === "mock" ? "Mock \u00b7 no tokens used" : `${run.tokens.toLocaleString("en")} tokens \u00b7 ${run.model || "live"}`;
  $("problem").textContent = run.status === "failed" ? run.error || "The run failed." : "";

  const canResume = run.status === "paused" || run.status === "failed";
  $("pause").hidden = !canResume && run.status !== "running";
  $("pause-text").textContent = canResume ? "Resume" : "Pause";
  $("pause-icon").setAttribute("href", `/static/icons.svg#${canResume ? "play" : "pause"}`);

  $("pipeline").replaceChildren(...run.stages.map(drawStage));
  const back = run.sent_back || [];
  $("sent-back").hidden = !back.length;
  $("sent-back").replaceChildren(make("strong", "", "Reviewer sent the work back: "), back[back.length - 1] || "");

  const held = run.status === "awaiting_approval";
  const text = run.output.text.split("\n\n## References")[0];
  $("output-title").textContent = outputTitle(run);
  const used = Math.round((run.tokens / run.limits.tokens) * 100);
  $("budget").textContent = run.mode === "mock" ? "Mock mode"
    : run.limits.tokens ? `${run.tokens.toLocaleString("en")} / ${run.limits.tokens.toLocaleString("en")} tokens used (${used}%)` : "";
  $("sample").hidden = run.mode !== "mock";
  $("document").hidden = held;
  $("document").replaceChildren(...formatted(text || "The agents' work appears here as they finish each step."));
  if (held && $("decision").hidden) $("held").value = text;
  $("decision").hidden = !held;

  $("sources").hidden = !run.citations.length;
  $("sources-title").textContent = run.mode === "mock" ? "Grounding citations (invented sample paper)" : "Grounding citations (retrieved from Crossref)";
  $("citations").replaceChildren(...run.citations.map((paper, index) => {
    const item = make("li");
    const label = `[${index + 1}] doi:${paper.doi}${paper.authors ? ` \u00b7 ${paper.authors}` : ""}`;
    if (run.mode === "mock") {
      item.textContent = label;
    } else {
      const link = make("a", "", label);
      link.href = `https://doi.org/${encodeURI(paper.doi)}`;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(link);
    }
    item.title = paper.title;
    return item;
  }));
}

async function drawRecent() {
  const { runs } = await call("/api/runs");
  $("recent").replaceChildren(...runs.slice(0, 8).map((run) => {
    const item = make("li");
    const button = make("button");
    button.type = "button";
    if (current && run.number === current.number) button.setAttribute("aria-current", "true");
    const dot = make("span", "dot");
    dot.dataset.status = run.status;
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", LABELS[run.status]);
    button.append(dot, make("span", "", `#${run.number}: ${run.title}`));
    button.title = run.title;
    button.addEventListener("click", () => { document.body.classList.remove("side-open"); open(run.number); });
    item.append(button);
    return item;
  }));
  return runs;
}

// Shows one of the three screens: a run, another page, or the invitation to start.
function showView(name, page = "runs") {
  for (const id of ["run", "page", "empty"]) $(id).hidden = id !== name;
  document.querySelectorAll("[data-page]").forEach((button) => {
    if (button.dataset.page === page) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  document.body.classList.remove("side-open");
  $("section").textContent = page === "runs" ? "Runs" : PAGES[page].title;
  $("slash").hidden = $("crumb").hidden = page !== "runs";
  document.querySelectorAll(".fact").forEach((fact) => { fact.hidden = name !== "run"; });
}

async function open(number) {
  clearTimeout(timer);
  wanted = number;
  if (!current || current.number !== number) $("decision").hidden = true;
  try {
    const run = await call(`/api/runs/${number}`);
    if (wanted !== number) return; // The person has moved on while this was loading.
    const changed = !current || current.number !== number || current.status !== run.status;
    draw(run);
    showView("run");
    document.title = `#${run.number} ${run.title} - AgentHelm`;
    history.replaceState(null, "", `#${number}`);
    if (changed) await drawRecent();
    if (run.status === "running") timer = setTimeout(() => open(number), 400);
  } catch (error) {
    toast(error.message);
    if (wanted === number && current && current.number === number && current.status === "running") timer = setTimeout(() => open(number), 3000);
  }
}

async function act(path, body) {
  const { number } = current;
  try {
    await call(`/api/runs/${number}/${path}`, body, "POST");
    await open(number);
  } catch (error) {
    $("problem").textContent = error.message;
  }
}

// Visitors cannot use Live or more than their free runs here, so they are shown how to go on.
function showOwnCopy(why) {
  document.body.classList.remove("side-open");
  $("own-why").textContent = why;
  $("own-dialog").showModal();
}

// Leads to the Live card in Settings, or tells a visitor how to get Live.
async function askForLive() {
  if (!session.owner) {
    showOwnCopy("Live gives real answers with real AI. It runs on your own copy, with your own Groq key.");
    return;
  }
  await go("settings");
  const card = $("live-card");
  if (!card) return;
  card.scrollIntoView({ block: "center" });
  card.focus();
}

function setMode(next) {
  if (next === "live" && !session.live_available) {
    askForLive();
    return;
  }
  mode = next;
  $("mode-live").setAttribute("aria-pressed", String(mode === "live"));
  $("mode-mock").setAttribute("aria-pressed", String(mode === "mock"));
}

function askForRun() {
  document.body.classList.remove("side-open");
  if (session.runs_left === 0) {
    showOwnCopy("You have used your free runs. Your own copy has no run limit and gives real answers.");
    return;
  }
  $("runs-left").textContent = session.runs_left === null ? ""
    : `You have ${session.runs_left} free ${session.runs_left === 1 ? "run" : "runs"} left.`;
  $("new-problem").textContent = "";
  $("approval").checked = preference("approval") === "yes";
  $("sample-note").hidden = mode === "live";
  $("mode-note").hidden = mode !== "live";
  $("mode-note").textContent = "Live: real AI answers from research papers found on Crossref. It cannot see news or prices. This uses the server owner's model allowance.";
  $("new-dialog").showModal();
}

async function startRun(event) {
  event.preventDefault();
  $("start").disabled = true;
  try {
    const run = await call("/api/runs", { task: $("task").value, mode, require_approval: $("approval").checked });
    $("new-dialog").close();
    $("task").value = "";
    await open(run.number);
    session = await call("/api/session");
    drawSession();
  } catch (error) {
    $("new-problem").textContent = error.message;
  } finally {
    $("start").disabled = false;
  }
}

function showSettings() {
  const live = current.mode === "live";
  const limit = (value, unit) => (live && value ? `${value.toLocaleString("en")} ${unit}` : "No limit");
  const rows = [
    ["Question", current.request],
    ["Mode", live ? "Live" : "Mock, with sample replies"],
    ["Ask before publishing", current.approval_required ? "Yes" : "No"],
    ["Token limit", limit(current.limits.tokens, "tokens")],
    ["Request limit", limit(current.limits.requests, "requests")],
    ["Time limit", limit(current.limits.seconds, "seconds")],
  ];
  $("settings-list").replaceChildren(...rows.flatMap(([name, value]) => [make("dt", "", name), make("dd", "", value)]));
  $("settings-dialog").showModal();
}

async function leave() {
  try {
    await call("/api/sign-out", undefined, "POST");
    location.replace("/login");
  } catch (error) {
    toast(error.message);
  }
}

function drawSession() {
  $("version").textContent = `v${session.version}`;
  $("who").textContent = $("who").title = session.email;
  $("mode-live").setAttribute("aria-disabled", String(!session.live_available));
  const how = session.live_available ? "For a real answer, choose Live at the top and start a new run."
    : session.owner ? "Live is switched off on this server." : "For real answers:";
  document.querySelectorAll(".get-own").forEach((node) => { node.hidden = session.owner; });
  document.querySelectorAll(".how-live").forEach((node) => { node.textContent = how; });
}

async function load() {
  wireFrame();
  $("sign-out").addEventListener("click", leave);
  $("account-form").addEventListener("submit", deleteAccount);
  $("new-run").addEventListener("click", askForRun);
  $("first-run").addEventListener("click", askForRun);
  document.querySelectorAll(".get-own").forEach((node) => {
    node.addEventListener("click", () => showOwnCopy("Your own copy has no run limit and gives real answers, with your own Groq key."));
  });
  $("new-form").addEventListener("submit", startRun);
  $("open-settings").addEventListener("click", showSettings);
  $("pause").addEventListener("click", () => act(current.status === "running" ? "pause" : "resume"));
  $("approve").addEventListener("click", () => act("decision", { action: "approve" }));
  $("edit").addEventListener("click", () => act("decision", { action: "edit", text: $("held").value }));
  $("reject").addEventListener("click", () => act("decision", { action: "reject", reason: "Rejected on the app screen" }));
  $("mode-live").addEventListener("click", () => setMode("live"));
  $("mode-mock").addEventListener("click", () => setMode("mock"));
  document.querySelectorAll("[data-page]").forEach((button) => {
    button.addEventListener("click", () => go(button.dataset.page));
  });
  $("delete").addEventListener("click", deleteRun);
  window.addEventListener("hashchange", () => follow(location.hash.slice(1)));
  try {
    session = await call("/api/session");
    drawSession();
    const runs = await drawRecent();
    setMode(preference("mode") === "live" && session.live_available ? "live" : "mock");
    if (location.hash) await follow(location.hash.slice(1));
    else if (runs[0]) await open(runs[0].number);
    else showView("empty");
  } catch (error) {
    showView("empty");
    toast(error.message);
  }
}

document.addEventListener("DOMContentLoaded", load);
