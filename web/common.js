"use strict";

// Shared by the app and the demo page.

const $ = (id) => document.getElementById(id);
const NAMES = {
  supervisor: "Supervisor", research: "Research", analysis: "Analysis",
  writing: "Writing", reviewer: "Reviewer",
};
function make(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `/static/icons.svg#${name}`);
  svg.append(use);
  return svg;
}

function toast(text) {
  $("toast").textContent = text;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { $("toast").textContent = ""; }, 4000);
}

// One agent's card in the pipeline.
function drawStage(stage) {
  const card = make("li", "stage");
  card.dataset.state = stage.state;
  const head = make("h3", "", NAMES[stage.agent]);
  const lamp = make("span", "lamp");
  lamp.setAttribute("role", "img");
  lamp.setAttribute("aria-label", { done: "Finished", active: "Working", failed: "Failed", waiting: "Waiting" }[stage.state]);
  if (stage.state === "done") lamp.append(icon("check"));
  if (stage.state === "failed") lamp.append(icon("cross"));
  head.append(lamp);
  card.append(head, make("strong", "", stage.title), make("p", "", stage.detail));
  if (stage.agent === "research" && stage.state === "done") card.append(make("span", "chip", "DOI"));
  return card;
}

// The controls around every page: full screen, the sidebar and the dialogs' close buttons.
function wireFrame() {
  $("fullscreen").addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen().catch(() => toast("Full screen is not available here."));
  });
  $("toggle-side").addEventListener("click", () => {
    const narrow = window.matchMedia("(max-width: 48rem)").matches;
    document.body.classList.toggle(narrow ? "side-open" : "side-hidden");
  });
  document.querySelector(".main").addEventListener("click", (event) => {
    if (!event.target.closest("#toggle-side")) document.body.classList.remove("side-open");
  });
  document.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => button.closest("dialog").close());
  });
}
