"use strict";

// The demo page: visitors write the first draft. Shared helpers are in common.js.

let presets = [];
let lastRun = null; // The request behind what is on the screen.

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

function verdict(result) {
  const sentBack = result.steps.filter((step) => step.outcome === "sent_back").length;
  const caught = sentBack ? "Your draft was sent back and corrected. " : "";
  if (result.status === "awaiting_approval") {
    return ["hold", sentBack ? "Caught. Now it is your call" : "It is your call",
      `${caught}The answer is held until you decide.`];
  }
  if (result.status === "rejected") {
    return ["mark", "You rejected it", "No answer was published."];
  }
  if (result.status !== "completed") {
    return ["mark", "Nothing was published", result.error || "The run stopped."];
  }
  if (sentBack) {
    return ["mark", "Caught before publication", `${caught}Only the corrected answer was published.`];
  }
  if (!result.first_draft_published) {
    return ["pass", "Published, but not as written", "Your draft was changed before it was published."];
  }
  const preset = presets.find((item) => item.draft === lastRun.draft);
  if (preset && preset.is_mistake) {
    return ["hold", "This one got through",
      "It exaggerates, but in words the rules do not know. In a live run, the AI reviewer or you would have to catch it."];
  }
  return ["pass", "Published as written",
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

function plain(answer) {
  return answer.replace(/^# Report\s*/, "").split("\n\n## References")[0];
}

// Sums up the steps as the five cards of the pipeline.
function stages(result) {
  const { steps, status } = result;
  const of = (agent) => steps.filter((step) => step.agent === agent);
  const count = (agent, outcome) => of(agent).filter((step) => step.outcome === outcome).length;
  const ending = {
    completed: "Published the answer", awaiting_approval: "Waiting for your approval",
    rejected: "Stopped, because you rejected it",
  }[status] || "Stopped";
  const drafts = of("writing").filter((step) => step.outcome === "done").length;
  const crashed = steps.some((step) => step.outcome === "interrupted");
  const back = count("reviewer", "sent_back");
  const cards = [
    ["supervisor", "Plan with 3 steps", ending],
    ["research", "1 sample paper found", "Read its abstract"],
    ["analysis", "Results compared", "Kept the numbers and the DOI"],
    ["writing", `Draft v${drafts}`, crashed ? "Resumed after the program closed" : back ? "Your draft was replaced" : "Your draft, as written"],
    ["reviewer", `${count("reviewer", "approved")} approved${back ? `, ${back} sent back` : ""}`, "Numbers, citations and wording"],
  ];
  return cards.map(([agent, title, detail]) => {
    const reached = of(agent).length > 0;
    const failed = count(agent, "failed") > 0;
    const waiting = agent === "supervisor" && status === "awaiting_approval";
    return {
      agent, title: reached ? title : "Not started", detail: reached ? detail : "",
      state: failed ? "failed" : waiting ? "active" : reached ? "done" : "waiting",
    };
  });
}

function show(result) {
  const [tone, title, summary] = verdict(result);
  $("verdict").textContent = title;
  $("verdict").dataset.tone = tone;
  $("summary").textContent = summary;
  const example = presets.find((item) => item.draft === lastRun.draft);
  $("crumb").textContent = example ? example.label : "Your own draft";
  $("elapsed").textContent = `${Math.round(result.total_ms)} ms`;
  $("tokens").textContent = `${result.model_calls} scripted replies \u00b7 no tokens used`;
  $("pipeline").replaceChildren(...stages(result).map(drawStage));

  const back = result.steps.filter((step) => step.outcome === "sent_back");
  $("sent-back").hidden = !back.length;
  $("sent-back").replaceChildren(make("strong", "", "Reviewer sent the work back: "), back.length ? back[back.length - 1].text : "");

  const waiting = result.status === "awaiting_approval";
  $("compare").hidden = false;
  $("yours").textContent = lastRun.draft;
  $("answer-title").textContent = result.answer ? "Published answer" : "Not published";
  $("answer").textContent = result.answer ? plain(result.answer) : waiting ? "Waiting for your decision below." : "Nothing was published.";
  $("decision").hidden = !waiting;
  if (waiting) $("held").value = plain(result.pending_answer);

  $("steps").replaceChildren(...result.steps.map((raw, index, all) => {
    const replaced = raw.agent === "writing" && all[index + 1]?.outcome === "sent_back";
    const step = replaced ? { ...raw, outcome: "replaced" } : raw;
    const what = make("td", "", describe(step, index, all, result.status));
    const text = step.text.replace(/^# Report\s*/, "");
    if (text && step.outcome !== "approved") what.append(make("p", "said", text));
    const row = make("tr");
    row.append(make("td", "", NAMES[step.agent]), what, make("td", "", `${step.ms} ms`));
    return row;
  }));
}

async function run(request, problem) {
  const buttons = document.querySelectorAll("#submit, #decision button, #presets button, #examples button");
  buttons.forEach((button) => { button.disabled = true; });
  $("problem").textContent = $("refused").textContent = "";
  try {
    const result = await call("/demo/run", request);
    lastRun = request;
    show(result);
    markExample();
    return true;
  } catch (error) {
    problem(error.message.replace(/^Value error, /, ""));
    return false;
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function markExample() {
  document.querySelectorAll("#examples button").forEach((button, index) => {
    if (presets[index].draft === lastRun.draft) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  });
}

function runExample(draft) {
  document.body.classList.remove("side-open");
  return run({ draft }, toast);
}

function openDraft() {
  document.body.classList.remove("side-open");
  $("problem").textContent = "";
  $("draft-dialog").showModal();
}

async function submitDraft(event) {
  event.preventDefault();
  const request = { draft: $("draft").value, approval: $("approval").checked, crash: $("crash").checked };
  if (!(await run(request, (text) => { $("problem").textContent = text; }))) return;
  $("draft-dialog").close();
  $("verdict").focus({ preventScroll: true }); // Tells screen readers where the result is.
  window.scrollTo(0, 0);
}

function decide(decision) {
  return run({ ...lastRun, decision }, (text) => { $("refused").textContent = text; });
}

async function load() {
  wireFrame();
  $("new-run").addEventListener("click", openDraft);
  $("write").addEventListener("click", openDraft);
  $("form").addEventListener("submit", submitDraft);
  $("approve").addEventListener("click", () => decide({ action: "approve" }));
  $("edit").addEventListener("click", () => decide({ action: "edit", text: $("held").value }));
  $("reject").addEventListener("click", () => decide({ action: "reject", reason: "Rejected on the demo page" }));
  let failure = "";
  try {
    const data = await call("/demo");
    presets = data.presets;
    document.querySelectorAll("[data-account]").forEach((node) => { node.hidden = !data.accounts; });
    $("abstract").textContent = data.paper.abstract;
    $("doi").textContent = data.paper.doi;
    $("citations").append(make("li", "", `[1] doi:${data.paper.doi}`));
    $("draft").maxLength = $("held").maxLength = data.max_chars;
    $("draft").value = presets[0].draft;
    for (const preset of presets) {
      const item = make("li");
      const example = make("button");
      example.type = "button";
      example.append(make("span", "dot"), make("span", "", preset.label));
      example.addEventListener("click", () => runExample(preset.draft));
      item.append(example);
      $("examples").append(item);
      const chip = make("button", "button", preset.label);
      chip.type = "button";
      chip.addEventListener("click", () => { $("draft").value = preset.draft; });
      $("presets").append(chip);
    }
    if (await run({ draft: presets[0].draft }, (text) => { failure = text; })) return;
  } catch (error) {
    failure = error.message;
  }
  $("verdict").textContent = "The example did not run";
  $("summary").textContent = failure;
  $("crumb").textContent = "Not loaded";
}

load();
