"use strict";

const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const NAMES = {
  supervisor: "Supervisor", research: "Researcher", analysis: "Analyst",
  writing: "Writer", reviewer: "Reviewer",
};
const SIGNS = {
  done: "\u2022", kept: "\u2022", approved: "\u2713", sent_back: "\u2717",
  replaced: "\u2022", interrupted: "!", failed: "!", waiting: "?", decided: "\u2022",
};
let presets = [];
let lastRun = null; // The request behind the answer that is waiting for a decision.

async function call(url, body) {
  const options = body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  let reply;
  try {
    reply = await fetch(url, options);
  } catch {
    throw new Error("The server could not be reached. Try again in a moment.");
  }
  const data = await reply.json().catch(() => null);
  if (reply.ok && data) return data;
  if (data && typeof data.detail === "string") throw new Error(data.detail);
  if (data && Array.isArray(data.detail)) throw new Error(data.detail.map((d) => d.msg).join(" "));
  throw new Error("Something went wrong on the server. Try again.");
}

function make(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function verdict(result) {
  const sentBack = result.steps.filter((step) => step.outcome === "sent_back").length;
  const caught = sentBack ? "Your draft was sent back and corrected. " : "";
  if (result.status === "awaiting_approval") {
    return ["hold", sentBack ? "Caught. Now it is your call." : "It is your call.",
      `${caught}The answer is held until you decide.`];
  }
  if (result.status === "rejected") {
    return ["mark", "You rejected it.", "No answer was published."];
  }
  if (result.status !== "completed") {
    return ["mark", "Nothing was published.", result.error || "The run stopped."];
  }
  if (sentBack) {
    return ["mark", "Caught before publication.", `${caught}Only the corrected answer was published.`];
  }
  if (!result.first_draft_published) {
    return ["pass", "Published, but not as written.", "Your draft was changed before it was published."];
  }
  const preset = presets.find((item) => item.draft === $("draft").value);
  if (preset && preset.is_mistake) {
    return ["hold", "This one got through.",
      "It exaggerates, but in words the rules do not know. In a live run, the AI reviewer or you would have to catch it."];
  }
  return ["pass", "Published as written.",
    "The checks found nothing wrong. If you did hide a mistake, you found one they miss."];
}

function describe(step, index, steps, status) {
  const next = steps[index + 1];
  if (step.outcome === "sent_back") return "sent the draft back; found by code, before asking the AI";
  if (step.outcome === "approved") return "approved it";
  if (step.outcome === "interrupted") return "was interrupted when the program closed";
  if (step.outcome === "kept") return "resumed the run and kept the finished steps";
  if (step.outcome === "failed") return "failed";
  if (step.outcome === "waiting") return "is waiting for your decision";
  if (step.outcome === "decided") {
    return status === "rejected" ? "stopped, because you rejected the answer" : "published the answer you approved";
  }
  if (step.agent === "supervisor") {
    if (!next) return step.text ? "rewrote the answer" : "published the approved draft";
    return "made a plan";
  }
  if (step.agent === "writing") return step.outcome === "replaced" ? "wrote your draft" : "wrote a draft";
  return step.agent === "research" ? "found the paper" : "compared the results";
}

function timeBar(step, total) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("class", "time");
  svg.setAttribute("viewBox", "0 0 100 8");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `${step.ms} milliseconds`);
  const line = document.createElementNS(SVG, "line");
  for (const [name, value] of Object.entries({ x1: 0, x2: 100, y1: 4, y2: 4 })) line.setAttribute(name, value);
  const bar = document.createElementNS(SVG, "rect");
  const width = Math.max(2, (step.ms / total) * 100);
  bar.setAttribute("x", Math.min((step.start_ms / total) * 100, 100 - width));
  bar.setAttribute("width", width);
  bar.setAttribute("height", 8);
  svg.append(line, bar);
  return svg;
}

function show(result) {
  const [tone, title, summary] = verdict(result);
  document.querySelector(".run").dataset.tone = tone;
  $("verdict").textContent = title;
  $("summary").textContent = summary;

  const steps = result.steps.map((step, index, all) => {
    const rejected = step.agent === "writing" && all[index + 1]?.outcome === "sent_back";
    return rejected ? { ...step, outcome: "replaced" } : step;
  });
  $("steps").replaceChildren(...steps.map((step, index) => {
    const row = document.createElement("li");
    row.dataset.outcome = step.outcome;
    const line = document.createElement("div");
    line.append(make("span", "who", NAMES[step.agent] || step.agent), " ",
      make("span", "what", describe(step, index, steps, result.status)));
    const sign = make("span", "sign", SIGNS[step.outcome]);
    sign.setAttribute("aria-hidden", "true");
    row.append(sign, line, timeBar(step, result.total_ms));
    const text = step.text.replace(/^# Report\s*/, "");
    if (text && step.outcome !== "approved") row.append(make("p", "text", text));
    return row;
  }));
  $("timing").textContent = `${result.model_calls} model calls in ${Math.round(result.total_ms)} ms. `
    + "Scripted replies are instant; a live run takes minutes.";

  const waiting = result.status === "awaiting_approval";
  $("decision").hidden = !waiting;
  if (waiting) $("held").value = body(result.pending_answer);
  $("published").hidden = !result.answer;
  $("answer").textContent = result.answer.replace(/^# Report\s*/, "").replace("## References", "References");
}

function body(answer) {
  return answer.replace(/^# Report\s*/, "").split("\n\n## References")[0];
}

function goToVerdict() {
  // On a phone the result is below the form; focus also tells screen readers where to go next.
  $("verdict").focus({ preventScroll: true });
  const { top, bottom } = $("verdict").getBoundingClientRect();
  if (top < 0 || bottom > window.innerHeight) $("verdict").scrollIntoView();
}

async function run(request, problem) {
  const buttons = document.querySelectorAll("#submit, .actions button, .presets button");
  buttons.forEach((button) => { button.disabled = true; });
  $("problem").textContent = "";
  $("refused").textContent = "";
  try {
    show(await call("/demo/run", request));
    lastRun = request;
    return true;
  } catch (error) {
    problem.textContent = error.message.replace(/^Value error, /, "");
    return false;
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function start() {
  return run({ draft: $("draft").value, approval: $("approval").checked, crash: $("crash").checked }, $("problem"));
}

function markPreset() {
  document.querySelectorAll(".presets button").forEach((button, index) => {
    button.setAttribute("aria-pressed", String(presets[index].draft === $("draft").value));
  });
}

async function startAndGo() {
  if (await start()) goToVerdict();
}

async function decide(decision) {
  if (await run({ ...lastRun, decision }, $("refused"))) goToVerdict();
}

async function load() {
  $("form").addEventListener("submit", (event) => { event.preventDefault(); startAndGo(); });
  $("draft").addEventListener("input", markPreset);
  $("approve").addEventListener("click", () => decide({ action: "approve" }));
  $("edit").addEventListener("click", () => decide({ action: "edit", text: $("held").value }));
  $("reject").addEventListener("click", () => decide({ action: "reject", reason: "Rejected on the demo page" }));
  try {
    const data = await call("/demo");
    presets = data.presets;
    $("abstract").textContent = data.paper.abstract;
    $("doi").textContent = data.paper.doi;
    $("draft").maxLength = data.max_chars;
    $("held").maxLength = data.max_chars;
    $("presets").append(...presets.map((preset) => {
      const button = make("button", "", preset.label);
      button.type = "button";
      button.addEventListener("click", () => { $("draft").value = preset.draft; markPreset(); startAndGo(); });
      return button;
    }));
    $("draft").value = presets[0].draft;
    markPreset();
    if (!(await start())) {
      $("verdict").textContent = "The example did not run.";
      $("summary").textContent = $("problem").textContent; // Beside the heading, not below the form.
      $("problem").textContent = "";
    }
  } catch (error) {
    $("verdict").textContent = "The demo could not load.";
    $("summary").textContent = error.message;
  }
}

load();
